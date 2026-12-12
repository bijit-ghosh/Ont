"""Disposable real-Docker verifier lifecycle check; no model or repository service."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ont.integrations.delivery import command, verify


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', help='Locally available Python verifier image pinned by digest')
    args = parser.parse_args()
    outcomes = {}
    with tempfile.TemporaryDirectory(prefix='ont-cleanup-smoke-') as directory:
        root = Path(directory)
        command(['git', 'init', '-b', 'main'], root)
        (root / 'fixture').write_text('committed evidence\n')
        command(['git', 'add', '.'], root)
        command(['git', '-c', 'user.name=Ont test', '-c', 'user.email=test@localhost',
                 'commit', '-m', 'disposable fixture'], root)
        commit = command(['git', 'rev-parse', 'HEAD'], root)
        cases = [
            ('success', ['python', '-c', "assert open('fixture').read() == 'committed evidence\\n'"], None, 20),
            ('failed_check', ['python', '-c', 'raise SystemExit(7)'], subprocess.CalledProcessError, 20),
            ('noisy_check', ['python', '-c', 'import sys; sys.stdout.write("x" * 8388608); sys.stderr.write("y" * 8388608)'], None, 20),
            ('timeout', ['python', '-c', 'import time; time.sleep(60)'], subprocess.TimeoutExpired, 2),
        ]
        for label, argv, expected, timeout in cases:
            identifier = uuid.uuid4()
            name = 'ont-verify-' + identifier.hex
            try:
                with patch('ont.integrations.delivery.uuid.uuid4', return_value=identifier):
                    try:
                        evidence = verify(root, commit, args.image, argv, timeout=timeout)
                    except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as error:
                        if expected is None or not isinstance(error, expected): raise
                    else:
                        if expected is not None: raise AssertionError('Expected verifier failure')
                        assert evidence['passed'] and evidence['commit'] == commit
                # Exact-name filtering checks absence without relying on inspect's generic error status.
                remaining = command(['docker', 'ps', '-aq', '--filter', 'name=^/' + name + '$'])
                if remaining: raise AssertionError('Verifier container still exists')
                outcomes[label] = True
            finally:
                subprocess.run(['docker', 'rm', '-f', name], capture_output=True, timeout=15)
    print(json.dumps({'real_docker': True, 'checks': outcomes}))


if __name__ == '__main__':
    main()
