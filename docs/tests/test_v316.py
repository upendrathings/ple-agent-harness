"""Unit and end-to-end checks for inventory changes and duplicate IFC blocks."""
import asyncio
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import harness as H
from replay_v314 import ReplaySession
from geometry_replay_v316 import FOLDER, sources


def inventory(n, omitted=0, label="unit"):
    rows = [["IfcX", label, n]] if n else []
    return f"IFC inventory (class, object type, count): {json.dumps(rows)} groups omitted: {omitted}"


class Inventory(unittest.TestCase):
    def setUp(self):
        self.rc = H.Recon()

    def delta(self, digest, report, path="x"):
        return H.inventory_delta(self.rc, (path, digest), report)

    def test_switch_back_and_repeat(self):
        self.assertEqual(self.delta("a", inventory(6)), inventory(6))
        self.assertFalse(H.spatial_review(self.delta("b", inventory(7))))
        warning = self.delta("a", inventory(6))
        self.assertIn('"unit", 7, 6', warning)
        self.assertEqual(self.delta("a", inventory(6)), warning)
        self.assertTrue(H.spatial_review(warning))
        self.assertFalse(H.has_det_error(warning))
        self.assertFalse(H.spatial_review(self.delta("b", inventory(7))))

    def test_incomplete_inventory_and_separate_files(self):
        self.delta("a", inventory(3))
        for invalid in (inventory(0, 3), inventory(0)[:-1], "timeout", "Unrelated"):
            self.assertEqual(self.delta("b", invalid), invalid)
        self.assertFalse(H.spatial_review(self.delta("z", inventory(0), "other")))
        self.assertIn('"unit", 3, 0', self.delta("c", inventory(0)))

    def test_no_partial_name_match(self):
        self.delta("a", inventory(3))
        note = self.delta("b", inventory(3, label="units"))
        self.assertIn('"unit", 3, 0', note)
        self.assertIn("Reclassification", H.spatial_review(note))
        self.assertFalse(H.has_det_error(note))


class Product(unittest.TestCase):
    def test_cached_product_diagnostics(self):
        async def replay():
            prompt = json.loads((FOLDER / "trajectory.json").read_text())["steps"][0]["message"]
            session, rc = ReplaySession(prompt), H.Recon()
            rc.baseline_ok = True
            reports = {}
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp, "output", "solution.py")
                path.parent.mkdir()
                for name, source in sources().items():
                    # Two controlled changes make all three programs schema-valid.
                    fixed = source.replace('RepresentationType="SweptSolid"', 'RepresentationType="CSG"')
                    fixed = fixed.replace('    building = api.run(',
                                          '    api.run("aggregate.assign_object", model, products=[site], '
                                          'relating_object=project)\n    building = api.run(')
                    path.write_text(fixed)
                    digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
                    args = (session, rc, [str(path)], {str(path): {"h": digest}})
                    text = await H.replay_ifc(*args)
                    self.assertEqual(text, await H.replay_ifc(*args))
                    self.assertIn("Strict IFC check: 0 errors", text)
                    self.assertFalse(H.has_det_error(text))
                    reports[name] = text
                self.assertEqual(session.calls, 3)
            self.assertFalse(H.spatial_review(reports["earlier"]))
            self.assertIn('"CRAH", 6, 0', reports["final"])
            self.assertIn('"PDU", 6, 0', reports["final"])
            self.assertNotIn("IFC COINCIDENT BLOCKS:", reports["final"])
            self.assertIn("IFC COINCIDENT BLOCKS: 6 pair(s)", reports["restore_only"])
            self.assertNotIn("COUNT DROP", reports["restore_only"])
            self.assertIn("collisions", H.spatial_review(reports["restore_only"]))
        asyncio.run(replay())


if __name__ == "__main__":
    unittest.main(verbosity=2)
