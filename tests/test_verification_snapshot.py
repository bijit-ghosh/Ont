"""Real Git snapshots with a mocked Docker boundary; not live sandbox evidence."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from ont.integrations.delivery import command, verify

IMAGE = 'verifier@sha256:' + 'a' * 64

class VerificationSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        command(['git', 'init', '-b', 'main'], self.root)
        (self.root / 'check.txt').write_text('committed\n')
        self.commit()

    def tearDown(self):
        self.tmp.cleanup()

    def commit(self):
        command(['git', 'add', '.'], self.root)
        command(['git', '-c', 'user.name=Test', '-c', 'user.email=test@localhost',
                 'commit', '-m', 'fixture'], self.root)
        self.sha = command(['git', 'rev-parse', 'HEAD'], self.root)

    def test_docker_receives_snapshot_not_mutable_checkout(self):
        script = self.root / 'script.sh'
        script.write_bytes(b'echo $Format:%H$\n')
        script.chmod(0o755)
        self.commit()
        (self.root / '.git/info/attributes').write_text(
            'check.txt export-ignore\nscript.sh export-subst\n'
        )
        real_run = subprocess.run
        observed = []
        def run(argv, **kwargs):
            if argv[0] != 'docker':
                return real_run(argv, **kwargs)
            if argv[1] == 'rm':
                self.assertTrue(observed[0].exists())
                return subprocess.CompletedProcess(argv, 0)
            mount = argv[argv.index('--mount') + 1]
            snapshot = Path(mount.split('source=', 1)[1].split(',target=', 1)[0])
            observed.append(snapshot)
            (self.root / 'check.txt').write_text('changed after export\n')
            self.assertNotEqual(snapshot, self.root)
            self.assertEqual((snapshot / 'check.txt').read_text(), 'committed\n')
            self.assertEqual((snapshot / 'script.sh').read_bytes(), script.read_bytes())
            self.assertEqual((snapshot / 'script.sh').stat().st_mode & 0o777, 0o755)
            self.assertFalse((snapshot / '.git').exists())
            self.assertIn('readonly', mount)
            self.assertIn('--network=none', argv)
            return subprocess.CompletedProcess(argv, 0)
        with patch('ont.integrations.delivery.subprocess.run', side_effect=run):
            result = verify(self.root, self.sha, IMAGE, ['check'])
        self.assertEqual(result['commit'], self.sha)
        self.assertEqual(result['source'], 'git-tree')
        self.assertTrue(result['passed'])
        self.assertFalse(observed[0].exists())

    def test_failed_check_cleans_snapshot_and_returns_no_evidence(self):
        real_run = subprocess.run
        observed = []
        def run(argv, **kwargs):
            if argv[0] != 'docker': return real_run(argv, **kwargs)
            if argv[1] == 'rm':
                self.assertTrue(observed[0].exists())
                return subprocess.CompletedProcess(argv, 0)
            mount = argv[argv.index('--mount') + 1]
            observed.append(Path(mount.split('source=', 1)[1].split(',target=', 1)[0]))
            raise subprocess.CalledProcessError(1, argv)
        with patch('ont.integrations.delivery.subprocess.run', side_effect=run):
            with self.assertRaises(subprocess.CalledProcessError):
                verify(self.root, self.sha, IMAGE, ['false'])
        self.assertFalse(observed[0].exists())

    def test_symlink_snapshot_is_rejected_before_docker(self):
        (self.root / 'link').symlink_to('check.txt')
        self.commit()
        real_run = subprocess.run
        def run(argv, **kwargs):
            self.assertNotEqual(argv[0], 'docker')
            return real_run(argv, **kwargs)
        with patch('ont.integrations.delivery.subprocess.run', side_effect=run):
            with self.assertRaisesRegex(ValueError, 'regular files'):
                verify(self.root, self.sha, IMAGE, ['check'])

    def test_command_must_be_an_argument_sequence(self):
        for invalid in ('true', {'true': 1}, iter(['true'])):
            with self.subTest(kind=type(invalid)), patch('ont.integrations.delivery.command',
                    side_effect=[self.sha, '']), patch('ont.integrations.delivery.subprocess.run') as run:
                with self.assertRaisesRegex(ValueError, 'command array'):
                    verify(self.root, self.sha, IMAGE, invalid)
                run.assert_not_called()

    def test_dirty_checkout_is_rejected(self):
        (self.root / 'check.txt').write_text('dirty\n')
        with self.assertRaisesRegex(ValueError, 'clean committed'):
            verify(self.root, self.sha, IMAGE, ['check'])
