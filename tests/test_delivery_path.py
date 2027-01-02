import json
import multiprocessing
import os
import tempfile
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from ont.integrations.coding import build_change, publish_draft
from ont.integrations.model import BudgetLedger
from ont.integrations.delivery import GitHubDelivery, command

def _delivery_worker(work, result, visible):
    """Keep only the local Git remote, journal and fake provider state across exits."""
    remote = work / 'remote.git'
    record = work / 'draft.json'
    repository = 'owner/repo'

    def note(event):
        with (work / 'events').open('a') as log:
            log.write(event + '\n')

    def local_git(argv, cwd=None):
        if argv[:2] == ['git', 'push']:
            note('push')
            return command(['git', 'push', str(remote), *argv[3:]], cwd)
        return command(argv, cwd)

    def github(argv):
        if argv[2] == 'list':
            return json.dumps([json.loads(record.read_text())] if visible else [])
        if argv[2] != 'create' or '--draft' not in argv:
            raise AssertionError(argv)
        note('create')
        head = command(['git', 'rev-parse', 'refs/heads/ont/task'], remote)
        record.write_text(json.dumps({'url': 'https://github.com/owner/repo/pull/1',
                                      'state': 'OPEN', 'headRefOid': head}))
        os._exit(42)  # Provider accepted the draft. No response or cleanup runs.

    adapter = GitHubDelivery(repository, [repository], github)
    with patch('ont.integrations.coding.command', side_effect=local_git), \
         patch('ont.integrations.coding.GitHubDelivery', return_value=adapter):
        try:
            response = publish_draft(result, repository, [repository], 'ont/task',
                                     'main', 'body.md', journal=work / 'claim')
        except RuntimeError as exc:
            if 'unresolved' not in str(exc):
                raise
            note('unresolved')
        else:
            (work / 'result').write_text(json.dumps(response))


class DeliveryPathTests(unittest.TestCase):
    def fixture(self,root):
        command(['git','init','-b','main'],root)
        (root/'src').mkdir();(root/'src/app.txt').write_text('before\n')
        command(['git','add','.'],root)
        command(['git','-c','user.name=Test','-c','user.email=test@localhost','commit','-m','base'],root)
        return command(['git','rev-parse','HEAD'],root)
    def test_real_git_patch_commit_and_verification_handoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);commit=self.fixture(root)
            class Model:
                def propose(self,*args):return {'patch':'diff --git a/src/app.txt b/src/app.txt\n--- a/src/app.txt\n+++ b/src/app.txt\n@@ -1 +1 @@\n-before\n+after\n','summary':'Update app','usage':{}}
            def verifier(path,sha,*args):
                self.assertEqual(command(['git','status','--porcelain'],path),'')
                self.assertNotEqual(sha,commit)
                self.assertEqual((root/'src/app.txt').read_text(),'after\n')
                return {'passed':True,'commit':sha}
            with patch('ont.integrations.coding.checkout'),patch('ont.integrations.coding.verify',side_effect=verifier):
                r=build_change('owner/repo',commit,root,['owner/repo'],Model(),'task','context','pinned-image',['test'])
            self.assertEqual(r['commit'],r['verification']['commit'])
            self.check_delivery_after_lost_response(root, r)

    def check_delivery_after_lost_response(self, root, result):
        """Use a local bare remote and a simulated GitHub response loss."""
        repository = 'owner/repo'
        origin = 'https://github.com/owner/repo.git'
        command(['git', 'remote', 'add', 'origin', origin], root)
        with tempfile.TemporaryDirectory() as tmp:
            remote = Path(tmp) / 'remote.git'
            command(['git', 'init', '--bare', str(remote)])
            records = []
            writes = []

            def local_git(argv, cwd=None):
                if argv[:2] == ['git', 'push']:
                    self.assertEqual(argv[2], origin)
                    writes.append('push')
                    return command(['git', 'push', str(remote), *argv[3:]], cwd)
                return command(argv, cwd)

            def github(argv):
                if argv[2] == 'list':
                    return json.dumps(records)
                self.assertEqual(argv[2], 'create')
                self.assertIn('--draft', argv)
                writes.append('create')
                head = command(['git', 'rev-parse', 'refs/heads/ont/task'], remote)
                self.assertEqual(head, result['verification']['commit'])
                records.append({'url': 'https://github.com/owner/repo/pull/1',
                                'state': 'OPEN', 'headRefOid': head})
                return ''  # The draft exists, but the caller received no URL.

            journal = Path(tmp) / 'delivery.json'
            args = (result, repository, [repository], 'ont/task', 'main', 'body.md')
            with patch('ont.integrations.coding.command', side_effect=local_git), \
                 patch('ont.integrations.coding.GitHubDelivery',
                       side_effect=lambda *a: GitHubDelivery(repository, [repository], github)):
                with self.assertRaisesRegex(RuntimeError, 'reconcile before retrying'):
                    publish_draft(*args, journal=journal)
                # A fresh adapter can't yet see the created PR. No second write.
                prior = records.pop()
                with self.assertRaisesRegex(RuntimeError, 'unresolved'):
                    publish_draft(*args, journal=journal)
                records.append(prior)
                recovered = publish_draft(*args, journal=journal)
                with self.assertRaisesRegex(ValueError, 'journal'):
                    publish_draft(*args, journal=root / 'unsafe.json')
                command(['git', '-c', 'user.name=Test', '-c', 'user.email=test@localhost',
                         'commit', '--allow-empty', '-m', 'changed'], root)
                changed = command(['git', 'rev-parse', 'HEAD'], root)
                result.update(commit=changed, verification={'passed': True, 'commit': changed})
                records.clear()
                with self.assertRaisesRegex(ValueError, 'journal'):
                    publish_draft(*args, journal=journal)
                journal.write_bytes(b'{')
                with self.assertRaisesRegex(ValueError, 'journal'):
                    publish_draft(*args, journal=journal)
            self.assertFalse(recovered['created'])
            self.assertEqual(recovered['url'], prior['url'])
            self.assertEqual(writes, ['push', 'create'])

    def test_worker_restart_after_draft_acceptance(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            checkout = work / 'checkout'
            checkout.mkdir()
            sha = self.fixture(checkout)
            command(['git', 'remote', 'add', 'origin', 'https://github.com/owner/repo.git'], checkout)
            command(['git', 'init', '--bare', str(work / 'remote.git')])
            result = {'checkout': str(checkout), 'commit': sha, 'summary': 'fixture',
                      'verification': {'commit': sha, 'passed': True}}
            ctx = multiprocessing.get_context('spawn')
            for visible, expected in [(False, 42), (False, 0), (True, 0)]:
                worker = ctx.Process(target=_delivery_worker, args=(work, result, visible))
                worker.start()
                worker.join(20)
                if worker.is_alive():
                    worker.kill()
                    worker.join()
                    self.fail('Delivery worker timed out')
                self.assertEqual(worker.exitcode, expected)
                worker.close()
            self.assertEqual((work / 'events').read_text().splitlines(),
                             ['push', 'create', 'unresolved'])
            draft = json.loads((work / 'draft.json').read_text())
            self.assertEqual(draft['headRefOid'], sha)
            self.assertEqual(json.loads((work / 'result').read_text()),
                             {'url': draft['url'], 'state': 'open', 'created': False})

    def test_unauthorized_new_file_is_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);commit=self.fixture(root)
            class Model:
                def propose(self,*args):return {'patch':'diff --git a/secrets.txt b/secrets.txt\nnew file mode 100644\n--- /dev/null\n+++ b/secrets.txt\n@@ -0,0 +1 @@\n+unauthorized\n','summary':'bad','usage':{}}
            with patch('ont.integrations.coding.checkout'),patch('ont.integrations.coding.verify') as verify,self.assertRaises(ValueError):
                build_change('o/r',commit,root,['o/r'],Model(),'task','context','image',['test'])
            verify.assert_not_called()
    def test_only_one_concurrent_budget_settlement_succeeds(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger=BudgetLedger(Path(tmp)/'ledger.db');ledger.reserve('same',5,5)
            def settle(_):
                try:ledger.settle('same',2);return True
                except ValueError:return False
            with ThreadPoolExecutor(max_workers=8) as pool:results=list(pool.map(settle,range(8)))
            self.assertEqual(sum(results),1)
