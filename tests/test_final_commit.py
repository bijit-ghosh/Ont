"""Final reconciliation remains bound to the verified delivery commit."""
import unittest
from unittest.mock import patch
from ont.integrations.delivery import GitHubDelivery
from ont.integrations.coding import publish_draft
from tests.test_delivery_preflight import SHA, URL

class FinalCommitTests(unittest.TestCase):
    def test_final_reconciliation_rejects_intervening_head_change(self):
        import json
        for changed in [{'url':URL,'state':'OPEN','headRefOid':'b'*40}, {'url':URL,'state':'OPEN'}]:
            events=[]
            def github(argv):
                events.append(argv[2])
                if argv[2]!='list':raise AssertionError('Unexpected PR creation')
                return json.dumps([] if events.count('list')==1 else [changed])
            adapter=GitHubDelivery('o/r',['o/r'],github)
            result={'commit':SHA,'checkout':'/trusted','summary':'change','verification':{'passed':True,'commit':SHA}}
            with patch('ont.integrations.coding.command',side_effect=['',SHA,'https://github.com/o/r.git','']),patch('ont.integrations.coding.GitHubDelivery',return_value=adapter):
                with self.assertRaisesRegex(ValueError,'different commit'):
                    publish_draft(result,'o/r',['o/r'],'ont/task','main','body')
            self.assertEqual(events,['list','list'])

    def test_exact_commit_reuse_is_preserved(self):
        delivery=GitHubDelivery('o/r',['o/r'],lambda args:'unused')
        result={'url':URL,'state':'open','created':False}
        with patch.object(delivery,'reconcile',return_value=result) as reconcile:
            self.assertEqual(delivery.draft_pr('ont/task','main','title','body',expected_commit=SHA),result)
            reconcile.assert_called_once_with('ont/task','main',expected_commit=SHA)

    def test_publish_carries_verified_commit_after_preflight_and_push(self):
        result={'commit':SHA,'checkout':'/trusted','summary':'change','verification':{'passed':True,'commit':SHA}}
        with patch('ont.integrations.coding.command',side_effect=['',SHA,'https://github.com/o/r.git','']),patch('ont.integrations.coding.GitHubDelivery.reconcile',return_value=None),patch('ont.integrations.coding.GitHubDelivery.draft_pr',return_value={'created':True}) as final:
            publish_draft(result,'o/r',['o/r'],'ont/task','main','body')
            self.assertEqual(final.call_args.kwargs,{'expected_commit':SHA})
