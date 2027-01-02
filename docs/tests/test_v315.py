"""Local v3.15 regression tests. No API, cloud services or private data."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import harness as H
from test_v312_ablation import FakeSession


def archived_brief(name):
    trajectory = (ROOT / "artifacts" / name / "trajectory.json").read_text()
    return json.loads(trajectory)["steps"][0]["message"]


class Archives(unittest.IsolatedAsyncioTestCase):
    def test_archived_briefs(self):
        for name, count, at_root in [
            ("roof-deck-design", 4, True),
            ("foundation-strategy", 6, True),
            ("frame-extension-method", 6, False),
            ("mv-conveyance-study", 1, True),
        ]:
            task = archived_brief(name)
            rule = H.archive_contract(task)
            self.assertEqual(len(rule["members"]), count)
            self.assertEqual(rule["root_only"], at_root)
            self.assertFalse(set(rule["members"]) & set(H.deliverable_hints(task)))
        self.assertFalse(H.archive_contract(archived_brief("data-hall-mep-routing")))

    def test_ambiguous_requirements(self):
        intro = "## Deliverables\nWrite `output/a.zip` containing at its root:\n"
        for task in [intro + "1. `opt.csv` (optional)", intro + "1. `x.pdf` or `y.docx`",
                     intro + "1. `x.csv`\nWrite `output/b.zip` too.",
                     "## Inputs\nRead `a.zip` containing `x.csv`.",
                     "## Deliverable\nWrite `a.zip` containing either `x.csv` or `y.csv`."]:
            self.assertFalse(H.archive_contract(task))

    async def report(self, task, files):
        with tempfile.TemporaryDirectory() as tmp:
            s = FakeSession(tmp)
            s.instruction = task
            path = Path(tmp, "output", "submission.zip")
            path.parent.mkdir()
            with zipfile.ZipFile(path, "w") as z:
                for name, content in files.items():
                    z.writestr(name, content)
            snap = {str(path): {"h": "new", "loc": True}}
            r = H.Recon()
            r.baseline_ok = True
            with patch.object(H, "snapshot", AsyncMock(return_value=snap)), \
                 patch.object(H, "run_contract_verifier", AsyncMock(return_value=None)):
                report, _ = await H.delivery_report(s, r)
            self.assertIn("hygiene checked:", report)
            return report

    async def test_csv_columns(self):
        task = archived_brief("frame-extension-method")
        items = H.archive_contract(task)["members"]
        files = {name: ",".join(keys) + "\n1,2\n" if keys else "ok" for name, keys in items.items()}
        name = "stability_check.csv"
        files[name] = files[name].replace("stage_id", "Stage ID")
        self.assertNotIn("ARCHIVE CONTRACT ERROR:", await self.report(task, files))
        files[name] = files[name].replace("demand_lb", "other")
        report = await self.report(task, files)
        self.assertIn("missing CSV columns: demand_lb", report)
        self.assertIn("ARCHIVE CONTRACT ERROR:", H.det_error_hits(report))

    async def test_required_root(self):
        task = archived_brief("mv-conveyance-study")
        name = "conveyance_study.xlsx"
        # The workbook content here is deliberately invalid. Check the member rule in isolation.
        self.assertNotIn("ARCHIVE CONTRACT ERROR:", await self.report(task, {name: "x"}))
        self.assertIn("missing required member at ZIP root", await self.report(task, {"extra/"+name: "x"}))

    def test_bad_container(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "issue.docx")
            path.write_bytes(b"unreadable")
            report = subprocess.check_output(
                [sys.executable, "-c", H.STATUS_SCRIPT, json.dumps([str(path)]), tmp], text=True)
        self.assertIn("CORRUPT ", H.det_error_hits(report))


class Review(unittest.IsolatedAsyncioTestCase):
    status = 'IFC inventory (class, object type, count): [["IfcX","AHU",3]] groups omitted: 0'

    def test_unavailable_oracle(self):
        index = "24 /app/oracle_client.py\n13 /app/check.py\n"
        self.assertEqual(H.available_validators("Use the oracle.", index), H.discover_validators(index))
        for task in ["No oracle is served.", "The oracle is disabled.", archived_brief("data-center-site-model")]:
            self.assertEqual(H.available_validators(task, index), ["/app/check.py"])

    async def scripted(self, summary, repair, status=None):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            session = FakeSession(tmp)

            async def act(agent, messages, read_only, until, label, **kwargs):
                calls.append(label)
                agent.last_error = None
                if label.startswith("fix"):
                    self.assertIn("Do not invent positions", messages[-1]["content"])
                    return repair
                return summary if label == "work" else "PASS"

            with patch.multiple(H, MODEL="simulated", BASE_URL="http://unused.invalid", ABLATION_BARE=False,
                                recon=AsyncMock(return_value=H.Recon()),
                                delivery_report=AsyncMock(return_value=("OK", ["result"])),
                                deliverable_status=AsyncMock(return_value=status or self.status)), \
                 patch.object(H.Agent, "run", act), \
                 patch.object(H.DeliveryWatch, "refresh", AsyncMock(return_value=["result"])):
                result = await H._solve(session, None, H.Budget())
            self.assertEqual(session.final_message, result)
            return calls, result

    async def test_false_pass(self):
        calls, result = await self.scripted("Installed 5 AHUs", "Verified 3 AHUs")
        self.assertEqual(calls, ["plan", "work", "review1", "fix1", "review2"])
        self.assertEqual(result, "Verified 3 AHUs")

    async def test_no_loop_for_unresolved_alias(self):
        calls, result = await self.scripted("Installed 4 AHUs", "Installed 4 AHUs")
        self.assertEqual([x for x in calls if x.startswith("fix")], ["fix1"])
        self.assertIn("Unverified equipment counts", result)
        self.assertIn("4 AHUs claimed, 3 matching", result)
        self.assertFalse(H.has_det_error(result))

    async def test_no_extra_turn_without_evidence(self):
        for summary, status in [("Installed 3 AHUs", None), ("Review complete", None),
                                ("Missing 4 AHUs", None), ("4 AHUs were not found", None),
                                ("Installed 4 AHUs", "replay incomplete")]:
            calls, result = await self.scripted(summary, "unexpected", status)
            self.assertEqual(calls, ["plan", "work", "review1"])
            self.assertEqual(result, summary)


if __name__ == "__main__":
    unittest.main(verbosity=2)
