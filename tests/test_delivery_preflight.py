"""Publishing preflight with fake GitHub/Git processes; no remote writes."""
import json
import unittest
from unittest.mock import patch
from ont.integrations.coding import publish_draft
from ont.integrations.delivery import GitHubDelivery

SHA='a'*40
URL='https://github.com/o/r/pull/1'

class DeliveryPreflightTests(unittest.TestCase):
    def invoke(self,records,events,fail_lookup=False,create_output=URL):
        def github(argv):
            events.append('lookup' if argv[2]=='list' else 'create')
            if fail_lookup:raise RuntimeError('lookup failed')
            return json.dumps(records) if argv[2]=='list' else create_output
        def git(argv,*args):
            if argv[1]=='rev-parse':return SHA
            if argv[1]=='remote':return 'https://github.com/o/r.git'
            if argv[1]=='push':events.append('push')
            return ''
        adapter=GitHubDelivery('o/r',['o/r'],github)
        result={'commit':SHA,'checkout':'/trusted','summary':'change','verification':{'passed':True,'commit':SHA}}
        with patch('ont.integrations.coding.command',side_effect=git),patch('ont.integrations.coding.GitHubDelivery',return_value=adapter):
            return publish_draft(result,'o/r',['o/r'],'ont/task','main','body.md')

    def test_closed_unmerged_is_blocked_before_push(self):
        events=[]
        with self.assertRaises(ValueError):self.invoke([{'url':URL,'state':'CLOSED','headRefOid':SHA}],events)
        self.assertEqual(events,['lookup'])

    def test_merged_exact_commit_returns_without_push(self):
        events=[]
        self.assertEqual(self.invoke([{'url':URL,'state':'MERGED','headRefOid':SHA}],events)['state'],'merged')
        self.assertEqual(events,['lookup'])

    def test_open_exact_commit_is_reused_without_push(self):
        events=[]
        for _ in range(2):self.assertFalse(self.invoke([{'url':URL,'state':'OPEN','headRefOid':SHA}],events)['created'])
        self.assertEqual(events,['lookup','lookup'])

    def test_lookup_failure_and_different_commit_block_writes(self):
        for state in ['OPEN','MERGED']:
            events=[]
            with self.assertRaises(ValueError):self.invoke([{'url':URL,'state':state,'headRefOid':'b'*40}],events)
            self.assertEqual(events,['lookup'])
        events=[]
        with self.assertRaises(RuntimeError):self.invoke([],events,True)
        self.assertEqual(events,['lookup'])

    def test_new_branch_preflight_precedes_push_and_create(self):
        events=[]
        self.assertTrue(self.invoke([],events)['created'])
        self.assertEqual(events,['lookup','push','lookup','create'])

    def test_unconfirmed_creation_does_not_retry_or_report_success(self):
        for output in ('', None, URL + '/files', 'https://github.com/o/other/pull/1'):
            with self.subTest(output=output):
                events = []
                with self.assertRaisesRegex(RuntimeError, 'reconcile before retrying'):
                    self.invoke([], events, create_output=output)
                self.assertEqual(events, ['lookup', 'push', 'lookup', 'create'])
                prior = {'url': URL, 'state': 'OPEN', 'headRefOid': SHA}
                self.assertFalse(self.invoke([prior], events)['created'])
                self.assertEqual(events[-1], 'lookup')
                self.assertEqual(events.count('create'), 1)
