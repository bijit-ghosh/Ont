"""Local admission accounting with fake model execution; no paid calls."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from ont.integrations.model import BudgetLedger,BudgetedModelClient

class BudgetedModelTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'ledger.db'
        self.ledger=BudgetLedger(self.path);self.calls=0;self.lock=threading.Lock()
        owner=self
        class Model:
            def propose(self,*args,**kwargs):
                with owner.lock:owner.calls+=1
                return {'patch':'fixture','summary':'fixture','usage':{'cost':1}}
        self.model=Model()
    def tearDown(self):self.tmp.cleanup()
    def adapter(self,key='attempt',ceiling=2,limit=2,cost=None):
        return BudgetedModelClient(self.model,self.ledger,key,ceiling,limit,cost or (lambda usage:usage['cost']))
    def rows(self):
        with closing(sqlite3.connect(self.path)) as db:return db.execute('SELECT id,actual,state FROM reservations').fetchall()
    def test_exhaustion_blocks_model_before_invocation(self):
        self.ledger.reserve('existing',2,2)
        with self.assertRaises(ValueError):self.adapter().propose('task','context')
        self.assertEqual(self.calls,0)
    def test_success_settles_once_and_retry_cannot_invoke_again(self):
        adapter=self.adapter();adapter.propose('task','context')
        self.assertEqual(self.rows(),[('attempt',1.0,'settled')])
        with self.assertRaises(ValueError):adapter.propose('task','context')
        self.assertEqual(self.calls,1)
    def test_model_and_reconciliation_failures_retain_reservations(self):
        class Broken:
            def propose(self,*args,**kwargs):raise RuntimeError('uncertain provider outcome')
        adapter=BudgetedModelClient(Broken(),self.ledger,'broken',1,3,lambda usage:0)
        with self.assertRaises(RuntimeError):adapter.propose('task','context')
        with self.assertRaises(ValueError):self.adapter('invalid',ceiling=1,limit=3,cost=lambda usage:float('nan')).propose('task','context')
        self.assertTrue(all(row[1] is None and row[2]=='reserved' for row in self.rows()))
    def test_concurrent_admission_respects_total_limit(self):
        def invoke(i):
            try:self.adapter(str(i)).propose('task','context');return True
            except ValueError:return False
        with ThreadPoolExecutor(max_workers=8) as pool:results=list(pool.map(invoke,range(8)))
        self.assertEqual(sum(results),1);self.assertEqual(self.calls,1)
    def test_overrun_is_recorded_and_result_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'overrun recorded'):
            self.adapter(cost=lambda usage:3).propose('task','context')
        self.assertEqual(self.rows(),[('attempt',3.0,'settled')])
        with self.assertRaises(ValueError):self.adapter('next').propose('task','context')
        self.assertEqual(self.calls,1)
