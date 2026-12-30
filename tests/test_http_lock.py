"""Release lock policy, runnable before installing third-party dependencies."""
from pathlib import Path
import re
import unittest


def check_http_pair(lock):
    pins = {}
    for line in lock.splitlines():
        line = line.partition('#')[0].strip().lower()
        if not re.match(r'^(httpx2|httpcore2)\b', line):
            continue
        match = re.fullmatch(r'(httpx2|httpcore2)==(\d+\.\d+\.\d+)', line)
        if not match or match[1] in pins:
            raise ValueError('Expected one exact release pin per HTTP package')
        pins[match[1]] = match[2]
    if len(pins) != 2 or pins['httpx2'] != pins['httpcore2']:
        raise ValueError('Update httpx2 and httpcore2 together in requirements.lock.txt')


class HttpLockTests(unittest.TestCase):
    def test_release_lock(self):
        lock = Path(__file__).resolve().parents[1] / 'requirements.lock.txt'
        check_http_pair(lock.read_text(encoding='utf-8'))

    def test_transport_only_update(self):
        with self.assertRaisesRegex(ValueError, 'together'):
            check_http_pair('httpx2==2.16.2\nhttpcore2==2.17.0')

    def test_missing_duplicate_or_unpinned(self):
        for extra in ['', 'httpcore2>=2.17.0', 'httpcore2==2.17.0\nhttpcore2==2.17.0']:
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                check_http_pair('httpx2==2.17.0\n' + extra)
