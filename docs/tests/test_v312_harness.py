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



# ---------------- round 2 (Gemini Neon) ----------------

def _baseline_arg(root: str, files: list[str]) -> str:
  import hashlib
  d = {}
  for f in files:
    p = os.path.realpath(os.path.join(root, f))
    d[p] = hashlib.sha256(Path(p).read_bytes()).hexdigest()[:16]
  return "PLE_BASELINE:" + json.dumps(d)


def status_script_base(hints: list[str], root: str, base: str | None) -> str:
  args = [sys.executable, "-c", H.STATUS_SCRIPT, json.dumps(hints), root]
  if base is not None:
    args.append(base)
  r = subprocess.run(args, capture_output=True, text=True, timeout=120)
  return r.stdout + r.stderr


BROKEN_IFC = "ISO-10303-21;\nHEADER;\nENDSEC;\n#1=IFCPROJECT(\nEND-ISO-10303-21;\n"


# 10. (a) read-only input files in the workdir root are not inspected; delivered root files still are
def test_10_root_inputs_ignored() -> None:
  with tempfile.TemporaryDirectory() as td:
    inp = Path(td, "background_site.ifc")
    inp.write_text(BROKEN_IFC)
    os.chmod(inp, 0o444)
    Path(td, "task.md").write_text("# Task\nDeliver Memo_final.docx\n")
    base = _baseline_arg(td, ["background_site.ifc", "task.md"])
    legacy = status_script_base([], td, None)
    out = status_script_base([], td, base)
    assert "background_site.ifc" in legacy, legacy  # the v3.12 behaviour Gemini flagged
    assert "background_site.ifc" not in out, out
    assert "task.md" not in out, out
    assert not H.has_det_error(out), out
    # new root deliverable is still inspected
    Path(td, "Memo_final.docx").write_bytes(b"PK\x05\x06" + b"\0" * 18)
    out2 = status_script_base([], td, base)
    assert "Memo_final.docx" in out2 and "background_site.ifc" not in out2, out2
    # modified root file (was a template) is inspected
    os.chmod(inp, 0o644)
    inp.write_text(BROKEN_IFC + "\n#2=IFCSITE();\n")
    out3 = status_script_base([], td, base)
    assert "background_site.ifc" in out3, out3
  print("[PASS] 10 broken read-only root input .ifc ignored with baseline; new/modified root deliverables still inspected")


async def test_10b_deliverable_status_passes_baseline() -> None:
  with tempfile.TemporaryDirectory() as td:
    Path(td, "background_site.ifc").write_text(BROKEN_IFC)

    class S:
      workdir = td
      cancelled = asyncio.Event()
      async def exec(self, cmd, timeout_sec=120):
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout_sec)
        return {"exit_code": r.returncode, "output": r.stdout + r.stderr}
    s = S()
    rc = H.Recon()
    rc.baseline = await H.snapshot(s, rc.hints)
    rc.baseline_ok = True
    assert rc.baseline, rc.baseline
    bpath = str(Path(td, "..", "baseline_10b.json"))
    Path(bpath).write_text(json.dumps({p: i.get("h") for p, i in rc.baseline.items()}))
    rc.baseline_path = bpath
    st = await H.deliverable_status(s, rc)
    assert "background_site.ifc" not in st, st
    Path(td, "result.ifc").write_text(BROKEN_IFC)
    st2 = await H.deliverable_status(s, rc)
    assert "result.ifc" in st2 and "background_site.ifc" not in st2, st2
    assert H.has_det_error(st2), st2
  print("[PASS] 10b deliverable_status passes the recon baseline; broken input ignored, broken new root deliverable flagged")


# 11. (b) touching stacked buildings: decision recorded; DCSM DH_P1/RET touching pair stays flagged
def _no_placement(t: str) -> str:
  # _site_ifc puts the z offset both on the object placement and on the extrusion position, which the
  # checker (correctly) composes, doubling z; drop the object placement so z is applied once, as in DCSM.
  return t.replace("'BLD_A',$,$,#12,", "'BLD_A',$,$,$,").replace("'BLD_B',$,$,#42,", "'BLD_B',$,$,$,")


def test_11_touching_kept() -> None:
  touching = _diags(_no_placement(_site_ifc(0, 10, 10, 40, utm=False)))  # podium [0,10], tower [10,50]
  assert any("IFC OVERLAP WARNING:" in x for x in touching), touching
  gap = _diags(_no_placement(_site_ifc(0, 10, 12, 40, utm=False)))
  assert not any("IFC OVERLAP WARNING:" in x for x in gap), gap
  print("[PASS] 11 podium [0,10] + tower [10,50] (touching) stays flagged; a vertical gap is not flagged")


# 12. (d) PATH_RE leading dots
def test_12_leading_dots() -> None:
  h = H.deliverable_hints("Deliver the memo as ...report.pdf now")
  assert h == ["report.pdf"], h
  h2 = H.deliverable_hints("Write output/site.v2.ifc and Memo.PDF; deliver ./out/model.ifc")
  assert "output/site.v2.ifc" in h2 and "Memo.PDF" in h2 and "./out/model.ifc" in h2, h2
  print("[PASS] 12 PATH_RE drops ellipsis dots, keeps multi-dot and ./ names:", h2)


# 13. (e) MCP fixed tools precede bound tools; prefix stable across binds
def test_13_mcp_prefix_stable() -> None:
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
  assert "mcp_bind_tools" in before, before
  assert before.index("mcp_bind_tools") < before.index("tool_z"), before
  assert after[: len(before)] == before, (before, after)
  assert after[len(before):] == ["spillway_extra"], after
  print("[PASS] 13 MCP_CALL/MCP_SCHEMA/MCP_BIND precede bound tools; binding appends only at the tail")


# 14. (f) fix prompt consistent with advisory unit-scale status; (i) docstring
def test_14_fix_prompt_and_docstring() -> None:
  assert "errors, unit-scale warnings, or geometry overlap warnings" not in SRC
  assert "A UNIT SCALE WARNING is only a heuristic hint" in SRC
  assert "branch v3.12-gate-fixes, not merged" not in SRC
  print("[PASS] 14 fix prompt treats unit-scale as advisory; branch note removed from docstring")


# 15. (g) contract PASS stdout is not scanned for det tokens; contract ERROR still blocks
def test_15_contract_stdout() -> None:
  ok = "CONTRACT VERIFICATION PASS: /tmp/ple_verify_all.py exited 0\nAll checks: no SYNTAX ERROR: found; FORMULA ERROR: none; IFC OVERLAP WARNING: none"
  assert not H.has_det_error(ok), H.det_error_hits(ok)
  bad = "CONTRACT VERIFICATION ERROR: /tmp/ple_verify_all.py exited 1\nSYNTAX ERROR: x"
  assert H.has_det_error(bad)
  mixed = "HYGIENE: SYNTAX ERROR: /w/a.json: invalid JSON\n" + ok
  assert H.det_error_hits(mixed) == ["SYNTAX ERROR:"], H.det_error_hits(mixed)
  print("[PASS] 15 tokens quoted in passing contract stdout ignored; real hygiene/contract errors still counted")


# 16. (h) aggressive compaction does not create consecutive user messages
def test_16_aggressive_merge() -> None:
  msgs = [{"role": "system", "content": "S"}, {"role": "user", "content": "TASK"}]
  for i in range(8):
    msgs.append({"role": "assistant", "content": f"a{i}", "tool_calls": [{"id": f"c{i}"}]})
    msgs.append({"role": "tool", "tool_call_id": f"c{i}", "content": "r" * 500})
  H._compact_aggressive(msgs)
  roles = [m["role"] for m in msgs]
  assert not any(roles[i] == "user" and roles[i + 1] == "user" for i in range(len(roles) - 1)), roles
  assert "earlier conversation turns were dropped" in msgs[1]["content"], msgs[1]
  assert msgs[2]["role"] != "tool", roles
  print("[PASS] 16 aggressive compaction merges the drop notice into the initial user message:", roles)


# 17. (c) compaction hysteresis
async def _drive(prompt_seq, char_pad=0, steps=None):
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
      async def log(self, m):
        self.logs.append(m)
      def time_left(self):
        return None
    s = S()
    s.logs = []
    rc = H.Recon()
    tools = H.Tools(s, rc)
    budget = H.Budget()
    async def fake_read(path, *a, **k):
      return big.read_text()
    tools.read = fake_read
    turn = {"n": 0}
    n_steps = steps or len(prompt_seq)

    class M:
      async def chat(self, messages, specs, deadline):
        turn["n"] += 1
        n = turn["n"]
        budget.add({"prompt_tokens": prompt_seq[min(n, len(prompt_seq)) - 1], "completion_tokens": 5})
        if n < n_steps:
          return {"content": f"s{n}", "tool_calls": [{"id": f"c{n}", "type": "function", "function": {"name": "read_file", "arguments": json.dumps({"path": str(big), "start_line": n})}}], "finish": "tool_calls"}
        return {"content": "done", "tool_calls": [], "finish": "stop"}
    agent = H.Agent(s, M(), tools, budget)
    await agent.run([{"role": "system", "content": "S"}, {"role": "user", "content": "T"}], True, None, "work")
    return s.logs


async def test_17_token_floor_post_compaction() -> None:
  orig = (H.PROMPT_TOKEN_COMPACT_THRESHOLD, H.CONTEXT_CHARS, H.TOK_COMPACT_CEILING)
  try:
    H.CONTEXT_CHARS = 50_000_000
    H.PROMPT_TOKEN_COMPACT_THRESHOLD = 820_000
    # Phase A: prompt reaches 905K and stays there. Compaction happens once it has old tool results to shrink;
    # afterwards the floor is the post-compaction prompt (905K), ceiling min(1005K, 950K) = 950K, so no repeats.
    seq = [100_000] + [905_000] * 14
    logs = await _drive(seq)
    comp = [l for l in logs if "proactively compacted context (prompt_tokens=" in l]
    assert len(comp) == 1, comp
    # Phase B: the prompt then climbs to 960K (> 950K ceiling, below floor+100K = 1005K): must compact again.
    seq = [100_000] + [905_000] * 14 + [960_000] * 2
    logs = await _drive(seq)
    comp = [l for l in logs if "proactively compacted context (prompt_tokens=" in l]
    assert any("prompt_tokens=960000" in l for l in comp), comp
    assert H.TOK_COMPACT_CEILING <= 950_000
    print(f"[PASS] 17 token hysteresis: floor taken from the post-compaction prompt; ceiling capped at 950K ({len(comp)} compactions in phase B)")
  finally:
    H.PROMPT_TOKEN_COMPACT_THRESHOLD, H.CONTEXT_CHARS, H.TOK_COMPACT_CEILING = orig


async def test_18_char_hysteresis() -> None:
  orig = (H.PROMPT_TOKEN_COMPACT_THRESHOLD, H.CONTEXT_CHARS, H.CHAR_COMPACT_HYSTERESIS)
  try:
    H.PROMPT_TOKEN_COMPACT_THRESHOLD = 0
    H.CONTEXT_CHARS = 10_000
    H.CHAR_COMPACT_HYSTERESIS = 250_000
    logs = await _drive([100] * 30, steps=30)
    comp = [l for l in logs if "proactively compacted context (chars=" in l]
    assert 1 <= len(comp) <= 2, comp
    H.CHAR_COMPACT_HYSTERESIS = 0
    logs0 = await _drive([100] * 30, steps=30)
    comp0 = [l for l in logs0 if "proactively compacted context (chars=" in l]
    assert len(comp0) > len(comp), (comp, comp0)
    print(f"[PASS] 18 char hysteresis: {len(comp)} char-triggered compaction(s) over 30 steps above CONTEXT_CHARS (without hysteresis: {len(comp0)})")
  finally:
    H.PROMPT_TOKEN_COMPACT_THRESHOLD, H.CONTEXT_CHARS, H.CHAR_COMPACT_HYSTERESIS = orig


# 19. (j) hygiene: per-file isolation keeps other files' findings when one check is slow
def test_19_hygiene_isolation() -> None:
  with tempfile.TemporaryDirectory() as td:
    slow = Path(td, "slow.json")
    slow.write_text('{"a": 1}' + " " * 100000)
    Path(td, "bad.json").write_text('{"a":')
    Path(td, "bad.xlsx").write_bytes(b"not a zip")
    script = H.HYGIENE_SCRIPT.replace("def scan_file(label, name, data):", "def scan_file(label, name, data):\n    import time as _t\n    if 'slow.json' in label:\n        _t.sleep(30)", 1)
    env = dict(os.environ, PLE_HYGIENE_BUDGET_SEC="6", PLE_HYGIENE_FILE_SEC="6")
    r = subprocess.run([sys.executable, "-c", script, json.dumps([str(slow), str(Path(td, "bad.json")), str(Path(td, "bad.xlsx"))]), td], capture_output=True, text=True, timeout=60, env=env)
    out = r.stdout
    assert "SYNTAX ERROR" in out and "bad.json" in out, out
    assert "CORRUPT FILE ERROR" in out and "bad.xlsx" in out, out
    assert "slow.json: hygiene check timed out" in out, out
  print("[PASS] 19 hygiene: a slow file check is cut per file; other files' errors still reported")


# ---------------- round 3 (Gemini Neon final check) ----------------

def _status_args(root: str, extra: list[str]) -> str:
  r = subprocess.run([sys.executable, "-c", H.STATUS_SCRIPT, json.dumps([]), root] + extra, capture_output=True, text=True, timeout=120)
  return r.stdout + r.stderr


# 20. PLE_BASELINE via file: 5,000-file baseline; untrusted baseline skips root fallback
def test_20_baseline_file() -> None:
  with tempfile.TemporaryDirectory() as td:
    big = {f"/workspace/inputs/dir_{i // 100}/background_file_{i:05d}.xlsx": "0123456789abcdef" for i in range(5000)}
    inp = Path(td, "background_site.ifc")
    inp.write_text(BROKEN_IFC)
    big[os.path.realpath(str(inp))] = __import__("hashlib").sha256(inp.read_bytes()).hexdigest()[:16]
    bf = Path(td, "baseline.json")
    bf.write_text(json.dumps(big))
    assert bf.stat().st_size > 131072, bf.stat().st_size
    out = _status_args(td, ["PLE_BASELINE_FILE:" + str(bf)])
    assert "background_site.ifc" not in out and not H.has_det_error(out), out
    Path(td, "result.ifc").write_text(BROKEN_IFC)
    out2 = _status_args(td, ["PLE_BASELINE_FILE:" + str(bf)])
    assert "result.ifc" in out2 and "background_site.ifc" not in out2 and H.has_det_error(out2), out2
    # untrusted baseline: root fallback skipped entirely (v3.9 behaviour)
    skip = _status_args(td, ["PLE_BASELINE_SKIP"])
    assert "result.ifc" not in skip and "background_site.ifc" not in skip, skip
    # missing baseline file: treated as untrusted
    miss = _status_args(td, ["PLE_BASELINE_FILE:" + str(Path(td, "nope.json"))])
    assert "result.ifc" not in miss, miss
  print("[PASS] 20 baseline passed by file (5,000 entries, >128 KiB); SKIP / missing file disables the root fallback")


async def test_21_recon_writes_baseline_once() -> None:
  with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as tmpd:
    Path(td, "background_site.ifc").write_text(BROKEN_IFC)
    bfile = str(Path(tmpd, "ple_baseline.json"))

    class S:
      workdir = td
      cancelled = asyncio.Event()
      calls = 0
      async def exec(self, cmd, timeout_sec=120):
        if "hashlib" in cmd:
          self.calls += 1
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout_sec)
        return {"exit_code": r.returncode, "output": r.stdout + r.stderr}
      async def write_bytes(self, path, data, append=False):
        Path(bfile).write_bytes(data)
        return {"ok": True}
    s = S()
    orig = H.BASELINE_FILE
    H.BASELINE_FILE = bfile
    try:
      rc = H.Recon()
      rc.baseline, ok = await H.snapshot_ex(s, rc.hints)
      rc.baseline_ok = ok
      assert ok and rc.baseline
      w = await s.write_bytes(bfile, json.dumps({p: i.get("h") for p, i in rc.baseline.items()}).encode())
      rc.baseline_path = bfile
      st = await H.deliverable_status(s, rc)
      assert "background_site.ifc" not in st, st
      Path(td, "result.ifc").write_text(BROKEN_IFC)
      st2 = await H.deliverable_status(s, rc)
      assert "result.ifc" in st2 and "background_site.ifc" not in st2, st2
      rc.baseline_ok = False
      st3 = await H.deliverable_status(s, rc)
      assert "result.ifc" not in st3, st3
      # failed snapshot -> ok False
      class F(S):
        async def exec(self, cmd, timeout_sec=120):
          return {"exit_code": -1, "output": "", "timed_out": True}
      d, ok2 = await H.snapshot_ex(F(), [])
      assert d == {} and ok2 is False
      _, ok3 = await H.snapshot_ex(s, [])
      assert ok3 is True
    finally:
      H.BASELINE_FILE = orig
  src = SRC
  assert "snapshot_works" not in src
  assert "r.baseline, snap_ok = await snapshot_ex(session, r.hints)" in src
  print("[PASS] 21 recon stores the baseline in a file; deliverable_status reads it; untrusted baseline skips root; failed snapshot flagged without a rerun")


# 22. symlink key mismatch
def test_22_symlink_key() -> None:
  with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as other:
    target = Path(other, "real_input.ifc")
    target.write_text(BROKEN_IFC)
    link = Path(td, "background_link.ifc")
    os.symlink(target, link)
    import hashlib
    key = os.path.join(os.path.realpath(td), "background_link.ifc")
    bf = Path(other, "b.json")
    bf.write_text(json.dumps({key: hashlib.sha256(target.read_bytes()).hexdigest()[:16]}))
    out = _status_args(td, ["PLE_BASELINE_FILE:" + str(bf)])
    assert "background_link.ifc" not in out, out
  print("[PASS] 22 unchanged symlinked root input matched by its snapshot key (not the resolved target)")


# 23. hygiene wrapper for a single file; crashed child reported as advisory
def test_23_hygiene_single_and_crash() -> None:
  with tempfile.TemporaryDirectory() as td:
    slow = Path(td, "slow.json")
    slow.write_text('{"a": 1}' + " " * 100000)
    script = H.HYGIENE_SCRIPT.replace("def scan_file(label, name, data):", "def scan_file(label, name, data):\n    import time as _t\n    if 'slow.json' in label:\n        _t.sleep(30)", 1)
    env = dict(os.environ, PLE_HYGIENE_BUDGET_SEC="5", PLE_HYGIENE_FILE_SEC="5")
    t0 = __import__("time").monotonic()
    r = subprocess.run([sys.executable, "-c", script, json.dumps([str(slow)]), td], capture_output=True, text=True, timeout=60, env=env)
    assert "slow.json: hygiene check timed out" in r.stdout, r.stdout + r.stderr
    assert __import__("time").monotonic() - t0 < 20
    crash = H.HYGIENE_SCRIPT.replace("def scan_file(label, name, data):", "def scan_file(label, name, data):\n    import os as _o\n    if 'crash.json' in label:\n        _o._exit(137)", 1)
    Path(td, "crash.json").write_text('{"a": 1}')
    Path(td, "bad.json").write_text('{"a":')
    r2 = subprocess.run([sys.executable, "-c", crash, json.dumps([str(Path(td, "crash.json")), str(Path(td, "bad.json"))]), td], capture_output=True, text=True, timeout=60)
    assert "crash.json: hygiene check crashed (exit 137)" in r2.stdout, r2.stdout
    assert "SYNTAX ERROR" in r2.stdout and "bad.json" in r2.stdout, r2.stdout
    assert not H.has_det_error("HYGIENE: x/crash.json: hygiene check crashed (exit 137); inspect this file manually")
  print("[PASS] 23 single-file hygiene uses the per-file budget; crashed child reported with an advisory (non-blocking) line")


# 24. aggressive compaction when the tail starts with a user message
def test_24_tail_user() -> None:
  msgs = [{"role": "system", "content": "S"}, {"role": "user", "content": "TASK"}]
  for i in range(8):
    msgs.append({"role": "assistant", "content": f"a{i}", "tool_calls": [{"id": f"c{i}"}]})
    msgs.append({"role": "tool", "tool_call_id": f"c{i}", "content": "r" * 500})
  msgs.append({"role": "user", "content": "directive"})
  msgs.append({"role": "assistant", "content": "a9"})
  msgs.append({"role": "user", "content": "fix prompt"})
  H._compact_aggressive(msgs)
  roles = [m["role"] for m in msgs]
  assert not any(roles[i] == "user" and roles[i + 1] == "user" for i in range(len(roles) - 1)), roles
  print("[PASS] 24 aggressive compaction: no consecutive user turns when the tail starts with a user message:", roles)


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
  test_10_root_inputs_ignored()
  asyncio.run(test_10b_deliverable_status_passes_baseline())
  test_11_touching_kept()
  test_12_leading_dots()
  test_13_mcp_prefix_stable()
  test_14_fix_prompt_and_docstring()
  test_15_contract_stdout()
  test_16_aggressive_merge()
  asyncio.run(test_17_token_floor_post_compaction())
  asyncio.run(test_18_char_hysteresis())
  test_19_hygiene_isolation()
  test_20_baseline_file()
  asyncio.run(test_21_recon_writes_baseline_once())
  test_22_symlink_key()
  test_23_hygiene_single_and_crash()
  test_24_tail_user()
  print("V3.12 SUITE: all passed")


if __name__ == "__main__":
  main()
