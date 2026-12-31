#!/usr/bin/env python3
"""v3.12 regression suite (gate false-positive fixes + advisory reviewer coverage instruction). Zero model API calls.

Set HARNESS_DIR to the entry directory under test (default: the v3.12 worktree).
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ENTRY_DIR = Path(os.environ.get("HARNESS_DIR", "/workspace/kaggle-agent-harness/v312-work/wt"))
sys.path.insert(0, str(ENTRY_DIR))
import harness as H  # noqa: E402

SRC = (ENTRY_DIR / "harness.py").read_text()
_i0 = SRC.index("def _split_step_args(s):")
_i1 = SRC.index("\ndef show(p):")
_ns: dict[str, Any] = {"re": re, "os": os}
exec(SRC[_i0:_i1], _ns)
check_ifc = _ns["_check_ifc"]


def status_script(hints: list[str], root: str) -> str:
  r = subprocess.run([sys.executable, "-c", H.STATUS_SCRIPT, json.dumps(hints), root], capture_output=True, text=True, timeout=120)
  return r.stdout + r.stderr


# 1. STATUS_SCRIPT inspects root-level deliverables (dead "pass" loop fixed)
def test_1_root_deliverables() -> None:
  with tempfile.TemporaryDirectory() as td:
    Path(td, "Memo_final.docx").write_bytes(b"PK\x05\x06" + b"\0" * 18)  # minimal empty zip = valid docx container
    out = status_script([], td)
    assert "Memo_final.docx" in out, out
    assert "no deliverable files found" not in out, out
  with tempfile.TemporaryDirectory() as td:
    out = status_script([], td)
    assert "no deliverable files found" in out, out
  print("[PASS] 1 root-level deliverables are inspected by STATUS_SCRIPT")


# 2. PATH_RE: uppercase extensions and multi-dot names
def test_2_path_re() -> None:
  h = H.deliverable_hints("Deliver the memo as Memo_to_Client.PDF and the model as output/site.v2.ifc.")
  assert "Memo_to_Client.PDF" in h, h
  assert "output/site.v2.ifc" in h, h
  assert H.deliverable_hints("Write the results to submission/model.ifc") == ["submission/model.ifc"]
  print("[PASS] 2 PATH_RE handles uppercase extensions and multi-dot file names:", h)


def _site_ifc(z_a: float, d_a: float, z_b: float, d_b: float, utm: bool) -> str:
  ox, oy = (500000.0, 4100000.0) if utm else (0.0, 0.0)
  def b(n: int, name: str, cx: float, cy: float, z: float, sx: float, sy: float, depth: float) -> str:
    return f"""#{n}=IFCCARTESIANPOINT(({ox + cx},{oy + cy},{z}));
#{n+1}=IFCAXIS2PLACEMENT3D(#{n},$,$);
#{n+2}=IFCLOCALPLACEMENT($,#{n+1});
#{n+5}=IFCCARTESIANPOINT((0.,0.));
#{n+6}=IFCAXIS2PLACEMENT2D(#{n+5},$);
#{n+7}=IFCRECTANGLEPROFILEDEF(.AREA.,$,#{n+6},{sx},{sy});
#{n+8}=IFCEXTRUDEDAREASOLID(#{n+7},#{n+1},$,{depth});
#{n+9}=IFCSHAPEREPRESENTATION(#900,'Body','SweptSolid',(#{n+8}));
#{n+10}=IFCPRODUCTDEFINITIONSHAPE($,$,(#{n+9}));
#{n+11}=IFCBUILDING('{name}xxxxxxxxxxxxxxxxxxxxxx',$,'{name}',$,$,#{n+2},#{n+10},$,$,$,$,$);
"""
  head = ("ISO-10303-21;\nHEADER;\nFILE_SCHEMA(('IFC4'));\nENDSEC;\nDATA;\n"
          "#1=IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.);\n"
          "#900=IFCGEOMETRICREPRESENTATIONCONTEXT($,'Model',3,1.E-05,#901,$);\n"
          "#901=IFCAXIS2PLACEMENT3D(#902,$,$);\n#902=IFCCARTESIANPOINT((0.,0.,0.));\n")
  return head + b(10, "BLD_A", 10, 10, z_a, 20, 20, d_a) + b(40, "BLD_B", 12, 12, z_b, 20, 20, d_b) + "ENDSEC;\nEND-ISO-10303-21;\n"


def _diags(text: str) -> list[str]:
  with tempfile.NamedTemporaryFile("w", suffix=".ifc", delete=False) as tf:
    tf.write(text)
  try:
    return check_ifc(tf.name, os.path.getsize(tf.name))[1]
  finally:
    os.unlink(tf.name)


# 3. UNIT SCALE WARNING still emitted (visible) but advisory (not a hard blocker)
def test_3_unit_scale_advisory() -> None:
  d = _diags(_site_ifc(0, 9, 0, 9, utm=True))
  assert any("UNIT SCALE WARNING:" in x for x in d), d
  status = "site.ifc  1234 bytes  ifc header: ok\n  " + [x for x in d if "UNIT SCALE" in x][0]
  assert not H.has_det_error(status), H.det_error_hits(status)
  assert "UNIT SCALE WARNING:" not in H.DET_ERROR_TOKENS
  assert "UNIT SCALE WARNING" in H.REVIEWER  # still shown to the reviewer
  print("[PASS] 3 UNIT SCALE WARNING on a valid metric site model in UTM coordinates is advisory, not blocking")


# 4. IFC overlap: vertically stacked buildings are not flagged; same-level overlap still is
def test_4_overlap_z() -> None:
  stacked = _diags(_site_ifc(0, 5, 10, 5, utm=False))
  assert not any("IFC OVERLAP WARNING:" in x for x in stacked), stacked
  same = _diags(_site_ifc(0, 5, 0, 5, utm=False))
  assert any("IFC OVERLAP WARNING:" in x for x in same), same
  bad = "/workspace/kaggle-agent-harness/runs/live-v3-dcsm-g35fl/artifacts/data-center-site-model/files/app/files/frontier__DCBim__p6_002/submission/model.ifc"
  if os.path.exists(bad):
    d = check_ifc(bad, os.path.getsize(bad))[1]
    assert any("IFC OVERLAP WARNING:" in x and "DH_P1" in x and "RET" in x for x in d), d
  print("[PASS] 4 overlap check requires Z overlap; real DCSM DH_P1/RET overlap still flagged")


# 5. "CORRUPT " / "py_compile: FAIL" anchored to STATUS_SCRIPT lines
def test_5_anchor() -> None:
  contract_ok = ("CONTRACT VERIFICATION PASS: /tmp/ple_verify_all.py exited 0\n"
                 "Checked CORRUPT archives: 0\npy_compile: FAIL count = 0 (all scripts compile)")
  assert not H.has_det_error(contract_ok), H.det_error_hits(contract_ok)
  real_zip = "/filesystem/submission.zip  123 bytes  archive: CORRUPT bad.txt"
  real_py = "/filesystem/run.py  99 bytes  py_compile: FAIL   File ...SyntaxError"
  assert H.has_det_error(real_zip) and "CORRUPT " in H.det_error_hits(real_zip)
  assert H.has_det_error(real_py) and "py_compile: FAIL" in H.det_error_hits(real_py)
  assert H.has_det_error("HYGIENE: CORRUPT FILE ERROR: x.xlsx is not a valid .xlsx (zip) archive")
  assert "FAILURE surfaced" in H._postfix_failure_summary("post-fix hygiene", real_zip)
  assert "PASS" in H._postfix_failure_summary("post-fix hygiene", contract_ok)
  print("[PASS] 5 archive CORRUPT / py_compile FAIL anchored to status lines; contract stdout cannot trigger them")


# 6. MCP projection keeps bind order (newly bound tool appended, existing prefix unchanged)
def test_6_mcp_bind_order() -> None:
  class S:
    workdir = "/tmp"
    instruction = "spillway gate reservoir flood routing"
    mcp_servers: list = []
  rc = H.Recon()
  rc.mcp = {"srv": type("C", (), {"tools": []})()}
  t = H.Tools(S(), rc)
  t.mcp_projected = True
  names = [f"tool_{c}" for c in "zyxwvutsrqponmlkjihgfedcba"] + ["spillway_extra"]
  for n in names:
    t.mcp_native[n] = {"type": "function", "function": {"name": n, "parameters": {"type": "object"}}}
  for n in names[:24]:
    t._bind_one(n)
  before = [s["function"]["name"] for s in t.specs(False)]
  t.mcp_bind_tools({"names": ["spillway_extra"]})
  after = [s["function"]["name"] for s in t.specs(False)]
  native_before = [n for n in before if n.startswith("tool_")]
  native_after = [n for n in after if n.startswith("tool_") or n == "spillway_extra"]
  assert native_after == native_before + ["spillway_extra"], (native_before, native_after)
  assert "spillway_extra" in after
  print("[PASS] 6 newly bound MCP tool is appended; previously bound tool order unchanged")


# 7. Reviewer prompt: explicit coverage instruction (advisory, no new hard gate)
def test_7_reviewer_instruction() -> None:
  assert "Explicit coverage:" in H.REVIEWER
  for w in ("every explicit question", "threshold", "signature/sign-off block"):
    assert w in H.REVIEWER, w
  assert "COVERAGE GAP:" not in H.DET_ERROR_TOKENS
  assert "WORK_CALL_LIMIT" not in SRC
  print("[PASS] 7 reviewer gets explicit-coverage instruction; no regex coverage hard gate, no work call cap")


# 8. Post-fix repair guard allows one repair when rounds == MAX_FIX_ROUNDS
def test_8_postfix_guard() -> None:
  assert "post_det and rounds <= MAX_FIX_ROUNDS and agent.last_error is None" in SRC
  print("[PASS] 8 post-fix deterministic repair allowed after the last fix round")


# 9. Compaction hysteresis: prompt just above threshold does not recompact every step
async def test_9_compaction_hysteresis() -> None:
  orig_t, orig_c = H.PROMPT_TOKEN_COMPACT_THRESHOLD, H.CONTEXT_CHARS
  try:
    H.PROMPT_TOKEN_COMPACT_THRESHOLD = 500
    H.CONTEXT_CHARS = 50_000_000
    with tempfile.TemporaryDirectory() as td:
      big = Path(td) / "big.txt"
      big.write_text("deliverable_path=/tmp/out.csv\n" + ("X" * 2000 + "\n") * 2)

      class S:
        workdir = td
        instruction = ""
        cancelled = asyncio.Event()
        deadline = None
        final_message = ""
        logs: list[str] = []
        async def log(self, m: str) -> None:
          self.logs.append(m)
        def time_left(self):
          return None
        async def read_bytes(self, path: str):
          return Path(path).read_bytes(), {"ok": True}
      s = S()
      s.logs = []
      rc = H.Recon()
      tools = H.Tools(s, rc)
      budget = H.Budget()
      turn = {"n": 0}
      async def fake_read(path, *a, **k):
        return big.read_text()
      tools.read = fake_read  # type: ignore[assignment]

      class M:
        async def chat(self, messages, specs, deadline):
          turn["n"] += 1
          n = turn["n"]
          budget.add({"prompt_tokens": 100 * n if n < 4 else 600 + 1000 * (n - 4), "completion_tokens": 5})
          if n <= 14:
            return {"content": f"s{n}", "tool_calls": [{"id": f"c{n}", "type": "function", "function": {"name": "read_file", "arguments": json.dumps({"path": str(big)})}}], "finish": "tool_calls"}
          return {"content": "done", "tool_calls": [], "finish": "stop"}
      agent = H.Agent(s, M(), tools, budget)
      await agent.run([{"role": "system", "content": "S"}, {"role": "user", "content": "T"}], True, None, "work")
      comp = [lg for lg in s.logs if "proactively compacted context (prompt_tokens=" in lg]
      assert comp, s.logs
      assert len(comp) <= 2, comp
      print(f"[PASS] 9 compaction hysteresis: {len(comp)} token-triggered compaction(s) over ~11 steps above threshold")
  finally:
    H.PROMPT_TOKEN_COMPACT_THRESHOLD, H.CONTEXT_CHARS = orig_t, orig_c


def main() -> None:
  test_1_root_deliverables()
  test_2_path_re()
  test_3_unit_scale_advisory()
  test_4_overlap_z()
  test_5_anchor()
  test_6_mcp_bind_order()
  test_7_reviewer_instruction()
  test_8_postfix_guard()
  asyncio.run(test_9_compaction_hysteresis())
  print("V3.12 SUITE: all passed")


if __name__ == "__main__":
  main()
