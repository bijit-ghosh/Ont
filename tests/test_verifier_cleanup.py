"""Cleanup contracts with real Git fixtures and a simulated Docker process."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from ont.integrations.delivery import command, verify

IMAGE = 'verifier@sha256:' + 'a' * 64


class VerifierCleanupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        command(['git', 'init', '-b', 'main'], self.root)
        (self.root / 'fixture').write_text('verified bytes')
        command(['git', 'add', '.'], self.root)
        command(['git', '-c', 'user.name=Test', '-c', 'user.email=test@localhost',
                 'commit', '-m', 'fixture'], self.root)
        self.sha = command(['git', 'rev-parse', 'HEAD'], self.root)

    def simulate(self, failure=None, cleanup_failure=None):
        real_run = subprocess.run
        self.docker = []
        def run(argv, **kwargs):
            if argv[0] != 'docker':
                return real_run(argv, **kwargs)
            self.docker.append((argv, kwargs))
            if argv[1] == 'run' and failure:
                raise failure
            if argv[1] == 'rm' and cleanup_failure:
                raise cleanup_failure
            return subprocess.CompletedProcess(argv, 0, stdout=b'', stderr=b'')
        return patch('ont.integrations.delivery.subprocess.run', side_effect=run)

    def assert_cleanup(self):
        self.assertEqual(len(self.docker), 2)
        start, cleanup = self.docker
        name = start[0][start[0].index('--name') + 1]
        self.assertTrue(name.startswith('ont-verify-'))
        self.assertEqual(cleanup[0], ['docker', 'rm', '-f', name])
        self.assertEqual(cleanup[1]['timeout'], 15)
        self.assertTrue(cleanup[1]['check'])

    def test_timeout_removes_container_before_snapshot(self):
        with self.simulate(subprocess.TimeoutExpired('docker', 1)):
            with self.assertRaises(subprocess.TimeoutExpired):
                verify(self.root, self.sha, IMAGE, ['sleep', '60'], timeout=1)
        self.assert_cleanup()
        mount = self.docker[0][0][self.docker[0][0].index('--mount') + 1]
        self.assertFalse(Path(mount.split('source=')[1].split(',target=')[0]).exists())

    def test_interrupt_removes_container(self):
        with self.simulate(KeyboardInterrupt()):
            with self.assertRaises(KeyboardInterrupt):
                verify(self.root, self.sha, IMAGE, ['check'])
        self.assert_cleanup()

    def test_failed_check_removes_container(self):
        with self.simulate(subprocess.CalledProcessError(1, 'docker')):
            with self.assertRaises(subprocess.CalledProcessError):
                verify(self.root, self.sha, IMAGE, ['false'])
        self.assert_cleanup()

    def test_success_requires_cleanup_and_preserves_commit(self):
        with self.simulate():
            evidence = verify(self.root, self.sha, IMAGE, ['check'])
        self.assert_cleanup()
        self.assertTrue(evidence['passed'])
        self.assertEqual(evidence['commit'], self.sha)

    def test_cleanup_failure_blocks_success_evidence(self):
        for failure in [subprocess.CalledProcessError(1, 'docker', stderr=b'daemon unavailable'),
                        subprocess.TimeoutExpired('docker', 15)]:
            with self.subTest(failure=type(failure).__name__), self.simulate(cleanup_failure=failure):
                with self.assertRaisesRegex(RuntimeError, 'cleanup'):
                    verify(self.root, self.sha, IMAGE, ['check'])

    def test_already_absent_container_is_safe(self):
        real_run = subprocess.run
        def run(argv, **kwargs):
            if argv[0] != 'docker': return real_run(argv, **kwargs)
            if argv[1] == 'rm':
                raise subprocess.CalledProcessError(1, argv,
                    stderr=('Error response from daemon: No such container: ' + argv[-1]).encode())
            return subprocess.CompletedProcess(argv, 0)
        with patch('ont.integrations.delivery.subprocess.run', side_effect=run):
            self.assertTrue(verify(self.root, self.sha, IMAGE, ['check'])['passed'])

    def test_verifier_output_is_discarded_instead_of_buffered(self):
        with self.simulate():
            evidence = verify(self.root, self.sha, IMAGE, ['noisy-check'])
        options = self.docker[0][1]
        self.assertEqual(options.get('stdout'), subprocess.DEVNULL)
        self.assertEqual(options.get('stderr'), subprocess.DEVNULL)
        self.assertFalse(options.get('capture_output', False))
        self.assertNotIn('stdout', evidence)
        self.assertNotIn('stderr', evidence)
        self.assert_cleanup()

    def test_failed_verifier_preserves_status_without_retaining_output(self):
        real_run = subprocess.run
        def run(argv, **kwargs):
            if argv[0] != 'docker': return real_run(argv, **kwargs)
            if argv[1] == 'run':
                output = b'fixture-sensitive-output' if kwargs.get('capture_output') else None
                raise subprocess.CalledProcessError(7, argv, output=output, stderr=output)
            return subprocess.CompletedProcess(argv, 0)
        with patch('ont.integrations.delivery.subprocess.run', side_effect=run):
            with self.assertRaises(subprocess.CalledProcessError) as failure:
                verify(self.root, self.sha, IMAGE, ['failed-noisy-check'])
        self.assertEqual(failure.exception.returncode, 7)
        self.assertIsNone(failure.exception.stdout)
        self.assertIsNone(failure.exception.stderr)
