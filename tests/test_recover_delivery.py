import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ont.integrations.coding import _claim_delivery
from scripts.recover_delivery import recover


class RecoveryTests(unittest.TestCase):
    def test_unconfirmed_then_visible(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'claim'
            identity = dict(version=1, repository='o/r', branch='ont/task',
                            base='main', commit='a'*40)
            _claim_delivery(path, identity, Path(root) / 'checkout')
            original = path.read_bytes()
            with patch('scripts.recover_delivery.GitHubDelivery') as adapter:
                lookup = adapter.return_value.reconcile
                lookup.side_effect = [None, dict(url='https://github.com/o/r/pull/9',
                                                 state='open', created=False)]
                with self.assertRaises(RuntimeError):
                    recover(path, 'o/r', 'a'*40)
                result = recover(path, 'o/r', 'a'*40)
                self.assertEqual(result['url'], 'https://github.com/o/r/pull/9')
                lookup.assert_called_with('ont/task', 'main', expected_commit='a'*40)
                adapter.return_value.draft_pr.assert_not_called()
            self.assertEqual(path.read_bytes(), original)

    def test_invalid_claim_blocks_lookup(self):
        with tempfile.TemporaryDirectory() as root, patch('scripts.recover_delivery.GitHubDelivery') as adapter:
            path = Path(root) / 'claim'
            for change in [dict(version=True), dict(repository='o/other'), dict(commit='b'*40)]:
                record = dict(version=1, repository='o/r', branch='ont/task',
                              base='main', commit='a'*40)
                record.update(change)
                path.write_text(json.dumps(record))
                with self.assertRaises(ValueError):
                    recover(path, 'o/r', 'a'*40)
            adapter.assert_not_called()
