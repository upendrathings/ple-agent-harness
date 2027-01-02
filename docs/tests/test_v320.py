"""Self-contained archive and observation-loop controls. No private task files."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import harness as h
from test_v312_ablation import FakeSession


class Contracts(unittest.TestCase):
    def check_list(self, brief, names, root=False):
        rule = h.archive_contract(brief)
        self.assertEqual(sorted(rule.get("members", {})), sorted(names))
        self.assertEqual(rule.get("root_only", False), root)

    def test_archive_shapes(self):
        self.check_list("Hand back `run.zip` containing\n\n- `report.md`\n- `a.csv`\n\nRead `input.pdf`.",
                        ["report.md", "a.csv"])
        self.check_list("## What you must deliver\nWrite **`run.zip`** containing:\n"
                        "**1. `new.pdf`**\n**2. `daily.v2.xlsx`**\n## Inputs\n1. `old.pdf`",
                        ["new.pdf", "daily.v2.xlsx"])
        self.check_list("## Deliverables\nA single file `run.zip` (at most 4 MB) containing "
                        "two files at the top level:\n1. `one.md`\n2. `two.md`", ["one.md", "two.md"], True)
        self.check_list("## What you are asked to produce\nWrite two files, then zip them (no enclosing folder) to `run.zip`:"
                        "\n| file | what it is |\n|---|---|\n| `p.json` | data |\n| `p.pdf` | plan |",
                        ["p.json", "p.pdf"], True)
        self.check_list("## Deliverables\n### 1. `b.md`\n### 2. `c.md`\n# Part B submission requirements\n"
                        "Write `run.zip` containing the two files above and the appendix below.\n### 3. `s.csv`",
                        ["b.md","c.md","s.csv"])

    def test_finite_sets(self):
        self.check_list("## Deliverable\nProduce `pack.zip` containing, for each zone Z in {EAST, WEST}:"
                        "\n1. `ZONE_Z.csv`\n2. `Z-map.pdf`\n\nOnce for the package:\n3. `basis.md`",
                        ["ZONE_EAST.csv","ZONE_WEST.csv","EAST-map.pdf","WEST-map.pdf","basis.md"])
        self.check_list("## Deliverable\nProduce `pack.zip` containing, for each zone Z in {A,,B}:"
                        "\n1. `m_Z.csv`", [])

    def test_negative_controls(self):
        for brief in [
            "## Input\nRead `pack.zip` containing\n- `old.md`",
            "## Deliverable\nWrite `pack.zip` containing either `a.md` or `b.md`",
            "## Deliverable\nWrite `pack.zip` containing\n1. `optional.docx` (optional)",
            "## Deliverable\nWrite `pack.zip` containing\n1. `memo.docx` if needed",
            "## Deliverable\nWrite `pack.zip` containing\n- `a.csv` or `b.csv`",
            "## Deliverable\nWrite `pack.zip` containing\n1. `a.md`\nSubmit `extra.zip`",
            "## Deliverable\nWrite `pack.zip` containing\n1. `../a.md`",
            "## Deliverable\nWrite `pack.zip` containing\n1. `*.md`",
            "## Deliverable\nWrite `pack.zip` containing\n1. `x.md` may be omitted",
        ]:
            with self.subTest(brief=brief):
                self.check_list(brief, [])
        self.assertEqual(h.deliverable_hints("Review old.docx against costs.xlsx. Return a file named final.docx"),["final.docx"])


class ObservationLoop(unittest.IsolatedAsyncioTestCase):
    async def simulate(self, name="shell", args=None, change=False, read_only=False, bare=False):
        calls, shown = [], []
        if args is None:
            args = {"command":"ls -la /app/files"}
        with tempfile.TemporaryDirectory() as d:
            session = FakeSession(d)
            tools = h.Tools(session,h.Recon())
            async def fake_tool(n, a, ro):
                calls.append(n)
                self.assertEqual(ro, read_only)
                return str(len(calls)) if change else "unchanged"
            tools.run = fake_tool

            class Model:
                async def chat(self, messages, specs, until):
                    available = [t["function"]["name"] for t in (specs or [])]
                    shown.append(available)
                    if not specs or len(shown)>4:
                        return dict(content="done",tool_calls=[])
                    next_name = name if name in available else ("read_file" if read_only else "write_file")
                    return dict(content="",tool_calls=[dict(id=str(len(shown)),type="function",
                         function=dict(name=next_name,arguments=json.dumps(args if next_name==name else {"path":"report.md"})))])
            msgs=[dict(role="system",content="s"),dict(role="user",content="u")]
            with patch.object(h,"ABLATION_BARE",bare):
                await h.Agent(session,Model(),tools,h.Budget()).run(msgs,read_only,None,"plan" if read_only else "work")
            self.assertEqual([m["tool_call_id"] for m in msgs if m["role"]=="tool"],["1","2","3","4"])
            self.assertEqual(shown[4],shown[0])
            return calls,shown

    async def test_recovery(self):
        for tool, args in [("shell", {"command":"ls -la /app/files"}), ("deliverable_status",{}),
                           ("read_file",{"path":"plan.md"})]:
            with self.subTest(tool=tool):
                calls,shown=await self.simulate(tool,args)
                self.assertEqual(calls,[tool]*3+["write_file"])
                self.assertNotIn(tool,shown[3])
        calls,shown=await self.simulate(read_only=True)
        self.assertEqual(calls[-1],"read_file")
        self.assertTrue(all("write_file" not in tools for tools in shown))

    async def test_no_intervention(self):
        for kw in [dict(change=True),dict(bare=True),dict(args={"command":"python solve.py"}),
                   dict(args={"command":"ls; run"}),dict(name="write_file",args={"path":"plan.md","content":"x"}),
                   dict(name="shell",args={"command":"tail -f task.log"})]:
            with self.subTest(kw=kw):
                _,shown=await self.simulate(**kw)
                self.assertEqual(shown[0],shown[3])


if __name__ == "__main__":
    unittest.main(verbosity=2)
