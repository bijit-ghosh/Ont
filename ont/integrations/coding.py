"""Review-first coding workflow. Provider and executor remain explicitly configured."""
import json
import os
from pathlib import Path
import tempfile
from .delivery import checkout,command,verify,GitHubDelivery,SHA


def build_change(repository,source_commit,destination,allowed_repositories,model,brief,context,
                 verifier_image,test_argv,allowed_paths=('src/','tests/','web/')):
    """Create a tested local commit. Does not push, merge, or deploy."""
    checkout(repository,source_commit,destination,allowed_repositories)
    root=Path(destination)
    proposal=model.propose(brief,context)
    if len(proposal['patch'])>500000:raise ValueError('Patch too large')
    # git apply forbids traversal and .git paths; post-apply allowlist restricts scope further.
    with tempfile.NamedTemporaryFile(mode='w',suffix='.patch') as patch:
        patch.write(proposal['patch']);patch.flush()
        command(['git','apply','--check',patch.name],root)
        command(['git','apply',patch.name],root)
    command(['git','add','--intent-to-add','--all'],root)
    paths=command(['git','diff','--name-only'],root).splitlines()
    if not paths or any(not any(p.startswith(prefix) for prefix in allowed_paths) for p in paths):raise ValueError('Patch outside authorized paths')
    for p in paths:
        path=root/p
        if path.is_symlink():raise ValueError('Symlink changes require separate review')
    command(['git','add','--',*paths],root)
    command(['git','-c','user.name=Ont','-c','user.email=ont@localhost','-c','core.hooksPath=/dev/null','commit','-m','Ont proposed change'],root)
    commit=command(['git','rev-parse','HEAD'],root)
    evidence=verify(root,commit,verifier_image,test_argv)
    return {'summary':proposal['summary'],'commit':commit,'verification':evidence,'usage':proposal['usage'],'checkout':str(root)}


def _claim_delivery(path, identity, checkout_path):
    """Claim a trusted, per-operation file before any remote write."""
    path = Path(path)
    if path.resolve().is_relative_to(Path(checkout_path).resolve()):
        raise ValueError('Delivery journal must be outside the checkout')
    payload = json.dumps(identity, sort_keys=True).encode()
    try:
        stream = path.open('xb')
    except FileExistsError:
        if path.is_symlink() or path.read_bytes() != payload:
            raise ValueError('Delivery journal mismatch or incomplete record')
        return False
    with stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    if os.name == 'posix':
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    return True


def publish_draft(result,repository,allowed_repositories,branch,base,body_path,*,journal=None):
    """After review, publish once or reconcile an interrupted journaled attempt.

    Assign one stable file per operation in a private, persistent host directory
    outside the checkout. Reuse that path after restart. An unresolved claim
    requires operator reconciliation, even if interrupted before the first push.
    Omitting journal retains legacy behavior without restart protection.
    """
    delivery=GitHubDelivery(repository,allowed_repositories)
    evidence=result.get('verification',{})
    commit=result.get('commit','')
    if not SHA.fullmatch(commit) or evidence.get('passed') is not True or evidence.get('commit')!=commit:
        raise ValueError('Delivery requires passing verification for the exact commit')
    if not branch.startswith('ont/'):raise ValueError('Ont delivery branches must start with ont/')
    # Validate branch with Git before a remote write.
    command(['git','check-ref-format','--branch',branch])
    if command(['git','rev-parse','HEAD'],result['checkout'])!=result['commit']:raise ValueError('Delivery commit changed')
    expected='https://github.com/'+repository+'.git'
    remote=command(['git','remote','get-url','--push','origin'],result['checkout'])
    if remote not in (expected,expected.removesuffix('.git')):
        raise ValueError('Delivery remote does not match authorized repository')
    # Resolve existing delivery before mutating a remote branch. Reusing an open
    # or merged PR is allowed only for this exact verified commit.
    claimed = True
    if journal is not None:
        identity = dict(version=1, repository=repository, branch=branch, base=base, commit=commit)
        claimed = _claim_delivery(journal, identity, result['checkout'])
    existing=delivery.reconcile(branch,base,expected_commit=commit)
    if existing is not None:return existing
    if not claimed:
        raise RuntimeError('Delivery unresolved; reconcile journal before retrying')
    command(['git','push',expected,result['commit']+':refs/heads/'+branch],result['checkout'])
    return delivery.draft_pr(branch,base,'Ont: '+result['summary'][:150],body_path,expected_commit=commit)
