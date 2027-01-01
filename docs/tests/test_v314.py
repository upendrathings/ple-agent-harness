"""No network or model API. Run from the project root with Python 3.12."""
import asyncio
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import harness as H
from test_v312_ablation import FakeSession


class Checks(unittest.IsolatedAsyncioTestCase):
    path = "/project/output/make.py"
    task = "Deliver one self-contained program output/make.py writing IFC4 to sys.argv[1] (default output/test.ifc)."

    def test_contract_scope(self):
        self.assertEqual(H.ifc_generator(self.task,[self.path]), self.path)
        for task in [self.task.replace("IFC4","PDF").replace("test.ifc","test.pdf"), self.task.replace("self-contained",""),
                     self.task.replace("sys.argv[1]", "sys.argv[2]"), self.task+" Read sys.argv[10]",
                     self.task+" and output/alternative.py"]:
            self.assertIsNone(H.ifc_generator(task,[self.path]))
        self.assertIsNone(H.ifc_generator(self.task,[self.path, "/other/output/make.py"]))
        self.assertIsNone(H.ifc_generator(self.task,["/project/notoutput/make.py"]))

    def test_hints(self):
        self.assertEqual(H.deliverable_hints(self.task + "\nOptional side file: output/notes.json"),["output/make.py"])
        self.assertIn("output/test.ifc",H.deliverable_hints("Write output/test.ifc."))

    async def test_only_changed_content_replayed(self):
        session = FakeSession('/unused')
        session.instruction = self.task
        session.exec = AsyncMock(return_value={"exit_code":0,"output":"IFC REPLAY ERROR: bad geometry"})
        r = H.Recon()
        current={self.path: {"h":"a"}}
        async def replay():
            return await H.replay_ifc(session, r, [self.path], current)
        self.assertFalse(await replay())
        r.baseline_ok=True
        r.baseline={self.path: {"h":"a"}}
        self.assertFalse(await replay())
        session.exec.assert_not_called()
        current[self.path]["h"]="b"
        self.assertTrue(H.has_det_error(await replay()))
        self.assertTrue(H.has_det_error(await replay()))
        self.assertEqual(session.exec.call_count,1)
        current[self.path]["h"]="c"
        self.assertTrue(H.has_det_error(await replay()))
        self.assertEqual(session.exec.call_count,2)
        current[self.path]["h"]="d"
        session.exec.return_value={"timed_out":True,"exit_code":1,"output":""}
        self.assertIn("incomplete",await replay())
        self.assertFalse(r.preview_cache.get((self.path,"d")))
        session.time_left=lambda: 40
        self.assertIn("insufficient time",await replay())
        self.assertEqual(session.exec.call_count,3)

    def test_inventory_review(self):
        data = 'IFC inventory (class, object type, count): [["IfcX","AHU",1],["IfcY","AHU",3]] groups omitted: 0'
        self.assertFalse(H.inventory_claims("4 AHUs", data))
        note = H.inventory_claims("5 AHUs and 2 VFDs", data)
        self.assertIn("5 AHUs claimed, 4", note)
        self.assertIn("2 VFDs claimed, 0", note)
        self.assertFalse(H.has_det_error(note))
        self.assertFalse(H.inventory_claims("5 AHUs",data[:58]))

    async def test_unchanged_input_excluded(self):
        rc = H.Recon()
        path = "/filesystem/original.csv"
        rc.baseline={path:dict(h="source",loc=True)}
        session = FakeSession('/unused')
        session.exec=AsyncMock(return_value={"exit_code":0,"output":""})
        with patch.object(H,"snapshot",AsyncMock(return_value=rc.baseline)), patch.object(H,"run_contract_verifier",AsyncMock(return_value=None)):
            await H.delivery_report(session,rc)
        self.assertNotIn(path,session.exec.await_args.args[0])

    def test_late_hard_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "many.csv")
            path.write_text("name,count\n"+"TBD,2\n"*100)
            broken = Path(tmp, "large.json")
            broken.write_text("{"+"x"*3000)
            out = subprocess.check_output([sys.executable,"-c",H.HYGIENE_SCRIPT,
                                            json.dumps([str(path),str(broken)]),tmp],text=True)
            self.assertIn("SYNTAX ERROR:", H.det_error_hits(out))

    async def test_empty_verdict_does_not_erase_hard_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            session = FakeSession(tmp)
            calls = []
            async def scripted(_,messages, ro, until, label, **kwargs):
                calls.append(label)
                _.last_error = None
                return '' if label == 'review1' else 'PASS'
            status=AsyncMock(side_effect=['IFC REPLAY ERROR: invalid','OK','OK'])
            report=AsyncMock(return_value=('OK',['result']))
            r = H.Recon()
            with patch.multiple(H, MODEL='synthetic', BASE_URL='http://unused.invalid', ABLATION_BARE=False,
                                recon=AsyncMock(return_value=r), delivery_report=report, deliverable_status=status), \
                 patch.object(H.Agent, 'run', scripted), patch.object(H.DeliveryWatch,'refresh',AsyncMock(return_value=['result'])):
                await H._solve(session,None,H.Budget())
            self.assertEqual(calls,['plan','work','review1','fix1','review2'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
