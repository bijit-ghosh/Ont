"""Checkout, isolated verification, and idempotent GitHub draft-PR adapters."""
import json
import os
import tempfile
from pathlib import Path
import re
import subprocess
import uuid

REPO=re.compile(r'^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$')
SHA=re.compile(r'^[0-9a-f]{40}$')

def command(args,cwd=None,timeout=120):
    return subprocess.run(args,cwd=cwd,check=True,capture_output=True,text=True,timeout=timeout).stdout.strip()

def checkout(repository,commit,destination,allowed):
    if repository not in allowed or not REPO.fullmatch(repository) or not SHA.fullmatch(commit):
        raise ValueError('Repository or immutable commit is not allowed')
    destination=Path(destination)
    if destination.exists():raise ValueError('Checkout destination must be new')
    command(['git','-c','protocol.file.allow=never','clone','--no-checkout','--no-recurse-submodules','https://github.com/'+repository+'.git',str(destination)])
    command(['git','checkout','--detach',commit],destination)
    actual=command(['git','rev-parse','HEAD'],destination)
    if actual!=commit:raise ValueError('Checkout commit mismatch')
    return actual

def verify(checkout_path,commit,image,test_argv,timeout=120):
    """Run operator-selected checks without shell expansion in a no-network container."""
    root=Path(checkout_path).resolve()
    if not SHA.fullmatch(commit) or command(['git','rev-parse','HEAD'],root)!=commit:raise ValueError('Verification commit mismatch')
    if command(['git','status','--porcelain','--untracked-files=all'],root):raise ValueError('Verification requires a clean committed checkout')
    if not re.fullmatch(r'[A-Za-z0-9._:/-]+@sha256:[a-f0-9]{64}',image) or not isinstance(test_argv, (list, tuple)) or not test_argv or any(not isinstance(s,str) or not s for s in test_argv):raise ValueError('Pinned image and command array required')
    # Materialize the committed blobs directly, independent of archive attributes.
    git = ['git', '--no-replace-objects']
    entries = subprocess.run([*git, 'ls-tree', '-r', '-z', commit], cwd=root,
                             check=True, capture_output=True, timeout=timeout).stdout
    with tempfile.TemporaryDirectory(prefix='ont-verify-') as directory:
        snapshot = Path(directory)
        for entry in entries.split(b'\0')[:-1]:
            metadata, filename = entry.split(b'\t', 1)
            mode, kind, oid = metadata.decode('ascii').split()
            if kind != 'blob' or mode not in {'100644', '100755'}:
                raise ValueError('Verification snapshot requires regular files and directories')
            relative = Path(os.fsdecode(filename))
            if relative.anchor or '..' in relative.parts:
                raise ValueError('Invalid verification snapshot path')
            path = snapshot / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('xb') as output:
                subprocess.run([*git, 'cat-file', 'blob', oid], cwd=root,
                               check=True, stdout=output, timeout=timeout)
            path.chmod(0o755 if mode == '100755' else 0o644)
        # The non-root verifier needs traversal regardless of the host's umask.
        snapshot.chmod(0o755)
        for path in snapshot.rglob('*'):
            if path.is_dir():
                path.chmod(0o755)
        name = 'ont-verify-' + uuid.uuid4().hex
        try:
            subprocess.run(['docker','run','--name',name,'--network=none','--read-only','--user=65534:65534','--cap-drop=ALL','--security-opt=no-new-privileges',
                '--memory=2g','--cpus=2','--pids-limit=128','--tmpfs=/tmp:rw,nosuid,size=256m','--mount',f'type=bind,source={snapshot},target=/src,readonly','--workdir=/src',image,*test_argv],check=True,timeout=timeout,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        finally:
            # Terminating the Docker client does not stop its daemon-owned container.
            # Remove it before releasing the snapshot, including on interruption.
            try:
                subprocess.run(['docker', 'rm', '-f', name], check=True,
                               timeout=15, capture_output=True)
            except subprocess.CalledProcessError as error:
                missing = ('Error response from daemon: No such container: ' + name).encode()
                if error.stderr is None or error.stderr.strip() != missing:
                    raise RuntimeError('Verifier cleanup failed; operator reconciliation required') from error
            except (OSError, subprocess.TimeoutExpired) as error:
                raise RuntimeError('Verifier cleanup failed; operator reconciliation required') from error
    return {'passed':True,'commit':commit,'command':json.dumps(test_argv),'image':image,'independent':True,
            'source':'git-tree'}

class GitHubDelivery:
    def __init__(self,repository,allowed,runner=command):
        if repository not in allowed or not REPO.fullmatch(repository):raise ValueError('Repository not allowed')
        self.repository=repository;self.run=runner
    def _valid_pr_url(self, url):
        return isinstance(url, str) and re.fullmatch(r'https://github\.com/'+re.escape(self.repository)+r'/pull/[1-9][0-9]*',url)

    def reconcile(self,head,base,expected_commit=None):
        """Read PR state without remote mutation; optionally bind reuse to a commit."""
        if expected_commit is not None and not SHA.fullmatch(expected_commit):
            raise ValueError('Immutable delivery commit required')
        for branch in (head,base):
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_./-]{0,150}',branch) or '..' in branch:raise ValueError('Invalid branch')
        existing=json.loads(self.run(['gh','pr','list','--repo',self.repository,'--head',head,'--base',base,'--state','all','--json','url,state,headRefOid']))
        if not isinstance(existing,list) or len(existing)>1:
            raise ValueError('Ambiguous pull request reconciliation; operator review required')
        if existing:
            prior=existing[0]
            if (not isinstance(prior,dict) or prior.get('state') not in {'OPEN','MERGED','CLOSED'}
                    or not self._valid_pr_url(prior.get('url'))):
                raise ValueError('Invalid pull request reconciliation result')
            if prior['state']=='CLOSED':
                raise ValueError('Matching pull request is closed and unmerged; operator review required')
            if expected_commit is not None and prior.get('headRefOid')!=expected_commit:
                raise ValueError('Matching pull request has a different commit; operator review required')
            return {'url':prior['url'],'created':False,'state':prior['state'].lower()}
        return None

    def draft_pr(self,head,base,title,body_path,*,expected_commit=None):
        existing=self.reconcile(head,base,expected_commit=expected_commit)
        if existing is not None:return existing
        url=self.run(['gh','pr','create','--repo',self.repository,'--head',head,'--base',base,'--title',title,'--body-file',str(body_path),'--draft'])
        if not self._valid_pr_url(url):
            # Creation may have succeeded remotely. Never issue a second create here.
            raise RuntimeError('Unconfirmed draft PR creation; reconcile before retrying')
        return {'url':url,'created':True,'state':'open'}
