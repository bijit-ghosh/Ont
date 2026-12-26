"""Contract tests with a fake GitHub command runner; no remote writes."""
import json
import unittest
from ont.integrations.delivery import GitHubDelivery

URL='https://github.com/o/r/pull/1'

class PRReconciliationTests(unittest.TestCase):
    def delivery(self,records):
        calls=[]
        def run(argv):
            calls.append(argv)
            if argv[:3]==['gh','pr','list']:return json.dumps(records)
            raise AssertionError('Unexpected remote mutation')
        return GitHubDelivery('o/r',['o/r'],run),calls

    def test_open_is_reused_without_creation(self):
        delivery,calls=self.delivery([{'url':URL,'state':'OPEN'}])
        result=delivery.draft_pr('ont/task','main','title','body.md')
        self.assertEqual(result,{'url':URL,'created':False,'state':'open'})
        self.assertEqual(len(calls),1)

    def test_merged_is_explicit_without_creation(self):
        delivery,calls=self.delivery([{'url':URL,'state':'MERGED'}])
        self.assertEqual(delivery.draft_pr('ont/task','main','title','body.md')['state'],'merged')
        self.assertEqual(len(calls),1)

    def test_closed_unmerged_requires_operator_decision(self):
        delivery,calls=self.delivery([{'url':URL,'state':'CLOSED'}])
        with self.assertRaisesRegex(ValueError,'closed.*unmerged'):
            delivery.draft_pr('ont/task','main','title','body.md')
        self.assertEqual(len(calls),1)

    def test_repeated_open_reconciliation_has_no_writes(self):
        delivery,calls=self.delivery([{'url':URL,'state':'OPEN'}])
        for _ in range(3):self.assertFalse(delivery.draft_pr('ont/task','main','title','body.md')['created'])
        self.assertEqual(len(calls),3)

    def test_unknown_malformed_and_ambiguous_results_fail_closed(self):
        for records in [[{'url':URL}], [{'url':URL,'state':'UNKNOWN'}],
                        [{'url':URL,'state':'OPEN'},{'url':URL,'state':'CLOSED'}],{},[None]]:
            delivery,calls=self.delivery(records)
            with self.assertRaises(ValueError):delivery.draft_pr('ont/task','main','title','body.md')
            self.assertEqual(len(calls),1)

    def test_create_is_explicit_and_failure_propagates(self):
        calls=[]
        def runner(argv):
            calls.append(argv)
            return '[]' if argv[2]=='list' else URL
        delivery=GitHubDelivery('o/r',['o/r'],runner)
        self.assertEqual(delivery.draft_pr('ont/task','main','title','body.md'),{'url':URL,'created':True,'state':'open'})
        self.assertEqual(len(calls),2)
        def failing(argv):raise RuntimeError('unavailable')
        with self.assertRaises(RuntimeError):GitHubDelivery('o/r',['o/r'],failing).draft_pr('ont/task','main','title','body.md')
