#!/usr/bin/env python3
"""Dev-only PLE_ABLATION=bare switch: default path unchanged, bare path skips plan/gates/review/fix. Zero model API calls.

Runs harness.solve end to end against a scripted fake model and a fake session.
HARNESS_DIR: entry directory under test (default: the v3.12 worktree).
BASE_HARNESS: optional harness.py of the pre-switch commit; the default path is compared against it.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ENTRY_DIR = Path(os.environ.get("HARNESS_DIR", "/workspace/kaggle-agent-harness/v312-work/wt"))
BASE_HARNESS = os.environ.get("BASE_HARNESS", "")
sys.path.insert(0, str(ENTRY_DIR))
import harness as H  # noqa: E402


def load(path: str, name: str):
  spec = importlib.util.spec_from_file_location(name, path)
  mod = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(mod)  # type: ignore[union-attr]
  return mod


class FakeSession:
  def __init__(self, td: str) -> None:
    self.workdir = td
    self.instruction = "Write the memo to output/memo.md. It must include a conclusion."
    self.cancelled = asyncio.Event()
    self.started = time.monotonic()
    self.deadline = self.started + 3600
    self.final_message = ""
    self.mcp_servers: list = []
    self.logs: list[str] = []
    self.execs: list[str] = []

  async def log(self, m: str) -> None:
    self.logs.append(m)

  def time_left(self):
    return self.deadline - time.monotonic()

  def elapsed(self):
    return time.monotonic() - self.started

  async def exec(self, cmd: str, timeout_sec: float | None = None):
    self.execs.append(cmd)
    p = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, cwd=self.workdir, timeout=120)
    return {"output": p.stdout + p.stderr, "exit_code": p.returncode, "timed_out": False}

  async def read_bytes(self, path: str):
    try:
      return Path(path).read_bytes(), {"ok": True}
    except OSError as exc:
      return None, {"ok": False, "error": str(exc)}

  async def write_bytes(self, path: str, data: bytes, *a, **k):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(data)
    return {"ok": True, "size": len(data)}


async def run_solve(module, ablation: str | None) -> dict:
  saved = os.environ.get("PLE_ABLATION")
  if ablation is None:
    os.environ.pop("PLE_ABLATION", None)
  else:
    os.environ["PLE_ABLATION"] = ablation
  if hasattr(module, "ABLATION_BARE"):
    module.ABLATION_BARE = (os.environ.get("PLE_ABLATION") or "").strip().lower() == "bare"
  try:
    with tempfile.TemporaryDirectory() as td:
      Path(td, "output").mkdir()
      s = FakeSession(td)
      calls: list[str] = []
      orig_chat, orig_close = module.Model.chat, module.Model.close

      async def chat(self, messages, specs, deadline):
        sysmsg = messages[0]["content"]
        phase = "plan" if module.PLANNER[:60] in sysmsg else ("review" if module.REVIEWER[:60] in sysmsg else "work")
        calls.append(phase)
        self.budget.add({"prompt_tokens": 1000, "completion_tokens": 20})
        memo = Path(td, "output", "memo.md")
        if phase == "work" and not memo.exists():
          return {"content": "", "tool_calls": [{"id": f"c{len(calls)}", "type": "function", "function": {"name": "write_file", "arguments": json.dumps({"path": str(memo), "content": "Memo\n\nConclusion: ok.\n"})}}], "finish": "tool_calls"}
        reply = {"plan": "Plan: write memo.", "review": "PASS", "work": "Done. Memo written."}[phase]
        return {"content": reply, "tool_calls": [], "finish": "stop"}

      async def close(self):
        pass

      module.Model.chat, module.Model.close = chat, close
      old_base, old_model = module.BASE_URL, module.MODEL
      module.BASE_URL, module.MODEL = "http://fake.invalid", "fake"
      try:
        out = await module.solve(s)
      finally:
        module.Model.chat, module.Model.close = orig_chat, orig_close
        module.BASE_URL, module.MODEL = old_base, old_model
      logs = [lg.replace(td, "/WS") for lg in s.logs]
      execs = [c.replace(td, "/WS") for c in s.execs]
      return {"calls": calls, "logs": logs, "execs": execs, "out": out}
  finally:
    if saved is None:
      os.environ.pop("PLE_ABLATION", None)
    else:
      os.environ["PLE_ABLATION"] = saved


def phases(logs: list[str]) -> list[str]:
  out = []
  for lg in logs:
    m = re.search(r"^(plan|work|work-deliver|review\d|fix\d) ", lg)
    if m and m.group(1).split()[0] not in out:
      out.append(m.group(1))
  return out


def gate_execs(execs: list[str]) -> int:
  return sum(1 for c in execs if "HYGIENE" in c or "hygiene" in c or "baseline" in c or "MISSING" in c)


def main() -> None:
  assert hasattr(H, "ABLATION_BARE"), "switch missing"
  default = asyncio.run(run_solve(H, None))
  print("default phases:", phases(default["logs"]), "calls:", default["calls"])
  assert "plan" in default["calls"] and "review" in default["calls"], default["logs"]
  assert not any("ablation" in lg for lg in default["logs"])
  for v in ("", "off", "0", "full", "BARE_"):
    other = asyncio.run(run_solve(H, v))
    assert other["logs"] == default["logs"] and other["calls"] == default["calls"], (v, other["logs"])
  print("[PASS] 1 unset / empty / other PLE_ABLATION values give the same default trace (plan + review present)")

  if BASE_HARNESS:
    B = load(BASE_HARNESS, "harness_base")
    base = asyncio.run(run_solve(B, None))
    assert base["logs"] == default["logs"], ("logs differ from pre-switch harness", base["logs"], default["logs"])
    assert base["calls"] == default["calls"] and base["execs"] == default["execs"] and base["out"] == default["out"]
    bare_on_base = asyncio.run(run_solve(B, "bare"))
    assert bare_on_base["logs"] == base["logs"], "pre-switch harness must ignore PLE_ABLATION"
    print("[PASS] 2 default path identical to pre-switch harness", BASE_HARNESS, "(logs, model calls, execs, final message)")

  bare = asyncio.run(run_solve(H, "bare"))
  ph = phases(bare["logs"])
  print("bare phases:", ph, "calls:", bare["calls"])
  assert "plan" not in bare["calls"] and "review" not in bare["calls"], bare["calls"]
  assert set(bare["calls"]) == {"work"}, bare["calls"]
  assert any("ablation: PLE_ABLATION=bare" in lg for lg in bare["logs"])
  assert not any(lg.startswith("after work: tokens") or "review 1:" in lg or "post-fix hygiene" in lg for lg in bare["logs"]), bare["logs"]
  assert len(bare["execs"]) < len(default["execs"]), (len(bare["execs"]), len(default["execs"]))
  assert Path  # keep import
  print(f"[PASS] 3 PLE_ABLATION=bare: phases {ph}, execs {len(bare['execs'])} vs default {len(default['execs'])}, no status/review/post-fix logs")

  for y in (ENTRY_DIR / "submission.yaml", Path("/workspace/kaggle-agent-harness/entry/submission.yaml"), Path("/workspace/kaggle-agent-harness/devrun-entry/submission.yaml")):
    if y.exists():
      assert "PLE_ABLATION" not in y.read_text(), y
  print("[PASS] 4 PLE_ABLATION absent from submission.yaml files")
  print("ABLATION SUITE: all passed")


if __name__ == "__main__":
  main()
