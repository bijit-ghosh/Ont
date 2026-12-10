"""Worker image admission tests with controlled API and Docker processes."""
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch
from ont import worker

IMAGE='registry.example/runner@sha256:'+'a'*64

class WorkerImageTests(unittest.TestCase):
    def test_mutable_and_malformed_images_never_claim(self):
        for image in ['runner:latest','runner','runner@sha256:bad','runner@sha256:'+'A'*64,'x\n@sha256:'+'a'*64]:
            with patch.object(worker,'IMAGE',image),patch.object(worker,'api') as api,patch.object(worker.subprocess,'run') as docker:
                with self.assertRaises(ValueError):worker.run_one()
                api.assert_not_called();docker.assert_not_called()
    def test_unavailable_digest_never_claims(self):
        error=subprocess.CalledProcessError(1,['docker','image','inspect'])
        with patch.object(worker,'IMAGE',IMAGE),patch.object(worker,'api') as api,patch.object(worker.subprocess,'run',side_effect=error):
            with self.assertRaises(subprocess.CalledProcessError):worker.run_one()
            api.assert_not_called()
    def test_valid_digest_is_inspected_before_claim(self):
        events=[]
        def docker(argv,**kwargs):events.append(('inspect',argv));return subprocess.CompletedProcess(argv,0)
        def api(path,payload):events.append(('claim',path));return {'run':None}
        with patch.object(worker,'IMAGE',IMAGE),patch.object(worker,'api',side_effect=api),patch.object(worker.subprocess,'run',side_effect=docker):
            self.assertFalse(worker.run_one())
        self.assertEqual(events[0][1],['docker','image','inspect',IMAGE]);self.assertEqual(events[1],('claim','claim'))
    def test_execution_uses_validated_digest(self):
        seen=[]
        def spawn(argv,**kwargs):
            seen.append(argv)
            mount=argv[argv.index('--mount')+1]
            root=Path(mount.split('source=',1)[1].split(',target=',1)[0])
            (root/'result.json').write_text(json.dumps({'success':False,'summary':'fixture','cost':0,'artifacts':[]}))
            class Process:
                returncode=0
                def poll(self):return 0
            return Process()
        def api(path,payload):
            if path=='claim':return {'run':{'id':'run','config':{'repository':'o/r'},'brief':'fixture'},'lease':'fixture','remaining_budget':1}
            return {}
        with patch.object(worker,'IMAGE',IMAGE),patch.object(worker,'REPO','o/r'),patch.object(worker,'api',side_effect=api),patch.object(worker.subprocess,'run'),patch.object(worker.subprocess,'Popen',side_effect=spawn):
            self.assertTrue(worker.run_one())
        self.assertEqual(seen[0][-1],IMAGE);self.assertIn('--pull=never',seen[0]);self.assertIn('--network=none',seen[0]);self.assertIn('--read-only',seen[0])
    def test_main_rejects_tag_before_docker_or_claim(self):
        with patch.object(worker,'IMAGE','runner:latest'),patch.object(worker,'TOKEN','fixture'),patch.object(worker,'REPO','o/r'),patch('sys.argv',['worker','--once']),patch.object(worker,'api') as api,patch.object(worker.subprocess,'run') as docker:
            with self.assertRaises(SystemExit):worker.main()
            docker.assert_not_called();api.assert_not_called()
