"""Plan -> Execute -> Verify harness for Physical-Engineering's Last Exam.

v3.11 adds: harness-side automatic findings capture from every tool result (unit quantities,
table rows, threshold comparisons, compliance verdicts, cross-source discrepancies), merged
into the findings ledger shown to the reviewer (top 25 by salience, deduped); coverage gaps
split into hard COVERAGE GAP (computed values, comparisons, discrepancies) and soft
COVERAGE HINT (other auto-captured values); the requirement checklist is marked internal and
hygiene flags a deliverable that copies the internal R1..Rn register; the work phase stops at
a model-call limit so review and fix always get calls.

Flow for each task:

v3.10 adds: findings ledger (record_finding tool, append-only /tmp/ple_findings_ledger.jsonl
that survives compaction), a deterministic requirement checklist extracted from the task
prompt (questions, memo/letter elements such as signature, thresholds), and a
pre-finalization coverage gate that reports COVERAGE GAP items in the hygiene status
and review/fix prompts so omitted findings and conclusions are added before issue.

v3.9 adds: dynamic native MCP tool-set projection for >40-tool servers (top-N
task-relevant tools by TF-IDF overlap with the task prompt are bound natively
with sanitized schemas; mcp_bind_tools binds more mid-run, capped at 40 native
MCP tools), and an anti-confirmation-bias reviewer that inspects the original
prompt, raw deliverables, hygiene report and /tmp/ple_verify_all.py first and
audits the contract script's coverage of the prompt's hard constraints.

v3.8 adds: explicit OOM (exit 137 / SIGKILL) diagnostic hint in shell tool,
configurable long-thinking stream idle timeout (STREAM_IDLE_TIMEOUT, default
900s) alongside wall-clock REQUEST_TIMEOUT, deep-merged verbatim preservation
of thought_signature / extra_content / provider_specific_fields per tool call,
API prompt_tokens-driven proactive cache-preserving compaction (default 820k
tokens), and deterministic execution of optional /tmp/ple_verify_all.py
constraint contracts in the Hygiene Gate and Post-Fix Re-Check.

v3.7 adds: fault-tolerant model streaming & JSON parsing (wall-clock stream
deadline enforcement, RFC 7231 HTTP-date Retry-After, retryable empty-choices
and malformed-200-JSON handling, multi-stage context-length recovery including
HTTP 413/422), strict tool-call JSON & argument-type validation (no raw-JSON
shell execution), consecutive identical tool-call loop detection/breaking, and
defensive recon/status guards.

v3.6 adds: deterministic IFC REPRESENTATION ERROR check (IfcShapeRepresentation
RepresentationType vs Items consistency using ifcopenshell), deterministic
IFC EMPTY GEOMETRY ERROR check (catches stub/0-geometry IFC files), and
deterministic FORMULA ERROR check (Excel #REF!/#DIV/0!/#VALUE!/#NAME?/#N/A/#NUM!
in .xlsx formulas, cached values, and .csv/.tsv), all wired into DET_ERROR_TOKENS.

v3.5 adds: frontier-model step caps (25/220/35/60), cache-preserving context &
output budgets (1.8M chars / 65536 output / 24k tool clip), targeted edit_file
tool, native MCP tool exposure (<=40 tools with schema sanitization), parallel
read-only tool execution (capped at 8 inflight, serialized writes), shell 600s
solver timeout docs, and tightened <10-row sparse-register warning.

v3.4 adds: deterministic HEADER-ONLY SHEET ERROR for multi-sheet workbooks and
IFC EXPRESS ERROR (IfcProject Name + ifcopenshell.validate) in package hygiene,
a post-fix hygiene re-check logged to serve.log, and catalogue-ID grounding /
exhaustive requirement-register guidance.

v3 adds: deterministic structured-file & physical-unit verification
(STEP/IFC reference & unit-scale checks + ifcopenshell validation),
automatic recon discovery of task-provided validator/oracle scripts,
and anti-self-deception independent review with deterministic error gating.

v2 adds: a recon baseline of deliverable-candidate hashes with stub
detection, code-enforced early-delivery directives, independent
execution-based review, MCP-first guidance for world apps, and compaction
that keeps deliverable paths, hard constraints and baseline hashes.

1. Recon (no model call): index the project folder inside the task container
   (file tree with sizes, deliverable hints from the instruction, installed
   tools and Python libraries) and connect to any task MCP servers, exposing a
   compact tool catalogue instead of a ~500 KB raw listing.
2. Plan: a short read-only model phase that writes a plan: deliverables with
   exact paths and formats, governing documents, hard constraints, checks.
3. Execute: the worker gets the plan plus the index and works with shell,
   file, image and MCP tools. It is pushed to write a complete first version
   of every deliverable early, then improve it in place.
4. Verify: deterministic checks (deliverables exist, non-empty, open cleanly,
   scripts compile, zips intact) plus an independent reviewer pass. Gaps go
   back to the worker for bounded fix rounds while time and tokens remain.

Budgeting: wall-clock phases are fractions of limits.agent_timeout_sec; token
use is tracked against the 100M per-task cap; old tool output is compacted;
Claude prompt caching is marked explicitly.
"""

from __future__ import annotations

import asyncio
import base64
from datetime import datetime, timezone
import email.utils
import json
import math
import os
import re
import shlex
import time
from typing import Any

import httpx

from protocol import Cancelled, Session, TaskError


def _env_float(name: str, default: float) -> float:
  try:
    return float(os.environ.get(name, "") or default)
  except ValueError:
    return default


def _env_int(name: str, default: int) -> int:
  try:
    return int(os.environ.get(name, "") or default)
  except ValueError:
    return default


MODEL = os.environ.get("MODEL_NAME") or os.environ.get("PLE_MODEL") or ""
BASE_URL = (os.environ.get("MODEL_BASE_URL") or os.environ.get("OPENAI_BASE_URL") or "").rstrip("/")
API_KEY = os.environ.get("MODEL_API_KEY") or os.environ.get("OPENAI_API_KEY") or ""

TOKEN_CAP = _env_int("PLE_TOKEN_CAP", 100_000_000)
TOKEN_SOFT = _env_float("PLE_TOKEN_SOFT_SHARE", 0.80)
MAX_OUTPUT_TOKENS = _env_int("PLE_MAX_OUTPUT_TOKENS", 65536)
CONTEXT_CHARS = _env_int("PLE_CONTEXT_CHARS", 1_800_000)
TOOL_RESULT_CHARS = _env_int("PLE_TOOL_RESULT_CHARS", 24_000)
MAX_STEPS = _env_int("PLE_MAX_STEPS", 400)
PLAN_MAX_STEPS = _env_int("PLE_PLAN_MAX_STEPS", 25)
WORK_MAX_STEPS = _env_int("PLE_WORK_MAX_STEPS", 220)
REVIEW_MAX_STEPS = _env_int("PLE_REVIEW_MAX_STEPS", 35)
FIX_MAX_STEPS = _env_int("PLE_FIX_MAX_STEPS", 60)
MCP_DIRECT_MAX_TOOLS = _env_int("PLE_MCP_DIRECT_MAX_TOOLS", 40)
PARALLEL_TOOL_MAX_INFLIGHT = _env_int("PLE_PARALLEL_TOOL_MAX_INFLIGHT", 8)
MAX_FIX_ROUNDS = _env_int("PLE_MAX_FIX_ROUNDS", 2)
PLAN_SHARE = _env_float("PLE_PLAN_SHARE", 0.08)
RESERVE_SHARE = _env_float("PLE_RESERVE_SHARE", 0.22)
WRAP_UP_SEC = _env_float("PLE_WRAP_UP_SEC", 150)
REQUEST_TIMEOUT = _env_float("PLE_REQUEST_TIMEOUT", 1700)
STREAM_IDLE_TIMEOUT = _env_float("PLE_STREAM_IDLE_TIMEOUT", 900)
PROMPT_TOKEN_COMPACT_THRESHOLD = _env_int("PLE_PROMPT_TOKEN_COMPACT_THRESHOLD", 820_000)
MCP_PROJECT_TOP_N = _env_int("PLE_MCP_PROJECT_TOP_N", 30)
MCP_NATIVE_CAP = _env_int("PLE_MCP_NATIVE_CAP", 40)
CONTRACT_VERIFY_PATH = "/tmp/ple_verify_all.py"
CONTRACT_VERIFY_TIMEOUT = _env_int("PLE_CONTRACT_VERIFY_TIMEOUT", 60)
IMAGE_MAX_BYTES = 4_500_000
EARLY_SHARE = _env_float("PLE_EARLY_DELIVERY_SHARE", 0.28)
SECOND_SHARE = _env_float("PLE_SECOND_DELIVERY_SHARE", 0.50)

IS_CLAUDE = "claude" in MODEL.lower()


def default_effort() -> str:
  override = os.environ.get("PLE_REASONING_EFFORT") or os.environ.get("REASONING_EFFORT")
  if override:
    return override
  name = MODEL.lower()
  if any(k in name for k in ("claude", "glm")):
    return "max"
  if any(k in name for k in ("neon", "hydrogen", "helium")):
    return "xhigh"
  return "high"


EFFORT = default_effort()

SYSTEM = """You are a senior professional engineer (structural, civil, mechanical or electrical) working as an autonomous agent on a real engineering deliverable. You act inside a Linux task container through tools; the container has no internet access. Your work is graded on the deliverable files on disk when the run ends and on your final message.

Operating rules:
- Read the task instruction closely and literally: exact output paths, file names, formats, templates, units, sign conventions, dates and scope. Put every deliverable exactly where and in the format asked. If the instruction names a template, fill that template.
- Deliver early. Write a complete first version of every deliverable as soon as you understand the task (roughly within the first quarter of your effort), then improve it in place. A run that ends with no deliverable scores zero; an imperfect early deliverable earns partial credit. A shipped stub, placeholder or unchanged template does not count as a deliverable.
- Do the engineering with code, not mental arithmetic. Write Python (numpy, scipy, sympy, pandas are usually available) for every calculation, and print intermediate values with units. Re-derive critical numbers a second way when feasible.
- Hard constraints first. Safety, code and feasibility constraints are gates: on constraint/objective tasks any failed hard constraint caps the score (s = 0.4*p + 0.6*G*O'). Satisfy every hard constraint with margin before optimising cost or other objectives. Optionally write a standalone, fast Python verification script at /tmp/ple_verify_all.py (outside the deliverable workspace so it never pollutes deliverables) asserting the prompt's hard numerical, unit, tolerance, conservation-law, and schema constraints against the output files on disk (exit 0 on pass, non-zero with clear error lines on failure); the harness executes it automatically in deterministic hygiene gates.
- Task-provided validators and oracles: if the workspace ships a validator, verifier, or oracle client script, you MUST inspect and run it against your final deliverable and resolve every failure it reports before finishing.
- Watch for superseded or cancelled documents, addenda, revisions and documents written for a different project or structure; identify the governing revision explicitly.
- Respect deliverable contracts exactly (required file names inside zips, exact JSON/YAML keys and unit suffixes like _in/_mm/_usd, CSV/XLSX column headers, live spreadsheet formulas when requested, IFC entity classes, PredefinedType and ObjectType values, property-set names, spreadsheet sheet names, document headings). Search the project files and task statement for the contract before guessing; if a contract detail is genuinely missing, follow the closest stated example and standard practice.
- Applications: when MCP application tools are listed, call them directly as tools (or via mcp_call) rather than raw REST/HTTP calls to the same apps, especially if a REST call returns 401, 403 or Unauthenticated. Look for app credentials in project docs only if the MCP tools cannot do the action. Required app side effects are graded too.
- Work efficiently in batches: read related files together, prefer edit_file for targeted edits to existing files (saving output tokens and avoiding truncation), make cohesive multi-part edits in one edit/write/script instead of 1-line micro-edits, run one comprehensive build-and-verify script per iteration, and avoid re-reading unchanged files.
- Keep tool output small: filter with grep/head, extract text from PDFs with pdftotext -layout, and avoid dumping whole manuals.
- Verbatim catalogue/spec grounding: never invent component, material, product, or code IDs (or combinations of them). Every referenced ID must be copied verbatim from the task's provided reference tables, catalogues or specifications, and cross-checked against those sources in code before you write it.
- Exhaustive requirement register: when the deliverables include a requirement/constraint register, enumerate every hard requirement from the specification with its exact values, units and source clause, rather than filing a partial sample.
- Never modify or delete project input files. Stop background processes you started before finishing.
- Findings ledger: whenever you establish a key value (computed or read from a record), a discrepancy between sources or records, a compliance result against a stated threshold or criterion, or a conclusion on a question the task asks, record it immediately with record_finding (kind, finding with units, source). The ledger at /tmp/ple_findings_ledger.jsonl survives context compaction. Before finishing, confirm every ledger entry and every item of the requirements checklist (below / in /tmp/ple_requirements_checklist.json) is stated explicitly in the deliverable file itself, including an explicit answer to each question asked and required document elements such as a signature/sign-off block for memos and letters.
- When finished, reply with a concise final summary: each deliverable path, what it contains, key results and assumptions, and the checks you ran and their outcomes. The graders read this summary."""

PLANNER = """You are the planning engineer. Inspect the task instruction and the project files (read-only: do not create, modify or delete anything) and produce a concise plan for the engineer who will do the work. Use as few tool calls as you need; the file index below already lists the project.

Your plan (plain text, under ~900 words) must state:
1. Deliverables: every required output file with its exact path, format, template and naming, and any side effects required in applications (case tracking, email, document store).
2. Governing sources: which documents govern, and which are superseded, cancelled or irrelevant.
3. Requirements and hard constraints: the explicit acceptance criteria, safety/code limits, and gates that zero the score.
4. Method: the calculation or review procedure, tools/libraries to use, and how to check the result deterministically (including any task-provided validator, verifier, or oracle script discovered in the workspace, plus an optional /tmp/ple_verify_all.py constraint-contract script).
5. Risks: likely failure modes for this task and how to avoid them.
6. Early-delivery target: what a complete first version contains."""

REVIEWER = """You are an independent senior reviewer checking another engineer's deliverables before issue. Project files are read-only for you: do not modify or delete them. You may run checks and write your own scratch scripts and outputs under /tmp.

Anti-confirmation-bias procedure: treat the worker's final summary as untrusted claims, not evidence. BEFORE forming any verdict, inspect in this order: (a) the original task prompt (# Task) and its exact requirements; (b) the raw deliverables on disk, opened and parsed yourself; (c) the deterministic hygiene report (deliverable status); (d) /tmp/ple_verify_all.py if it exists. Only then compare against the worker's summary, and treat any claim in it that you did not verify yourself as unverified.
Contract-script audit: if /tmp/ple_verify_all.py exists, read its code and audit whether it actually covers every hard constraint stated in the prompt (units and unit conversions, tolerances, conservation laws and balance checks, schema/register completeness, exact paths and formats). Run it yourself. A missing, weak, hardcoded, or partial assertion for any prompt hard constraint is a FAIL item for the Fix stage, even if the script exits 0; name the uncovered constraint precisely. If the hygiene report shows CONTRACT VERIFICATION ERROR, that is a FAIL item.

Check against the task instruction and the governing documents:
- Every required deliverable exists at the exact required path, opens cleanly, and uses the required format/template with all required sections, sheets or files. An unchanged shipped stub, placeholder (.keep), or empty template is NOT a deliverable.
- Values, units, signs, dates, identifiers and references are correct and consistent with the sources; recompute key numbers yourself with Python.
- Verbatim catalogue/spec grounding: check in code that every component, material, product, or code ID (and combination) used in the deliverables appears verbatim in the task's provided reference tables, catalogues or specifications; flag any invented or altered ID.
- Exhaustive requirement register: when the deliverables include a requirement/constraint register, confirm it enumerates every hard requirement from the specification with exact values, not a partial sample.
- Every hard safety/feasibility/code constraint is satisfied; flag violations precisely.

Verify independently and by execution. Do not trust the worker's own checker or summary:
0. Contract verification: if the deterministic status contains CONTRACT VERIFICATION ERROR (from /tmp/ple_verify_all.py), NEVER reply PASS; report the failing assertions as fix items.
1. Deterministic deliverable diagnostics: ALWAYS inspect the deliverable_status output (including STEP/IFC integrity, ifcopenshell schema validation, UNIT SCALE WARNINGs, IFC OVERLAP WARNINGs, SYNTAX ERRORs in JSON/YAML/CSV/fenced Markdown blocks, SPREADSHEET WARNINGs, SPARSE REGISTER WARNINGs, archive integrity, py_compile, and hygiene warnings). NEVER reply PASS if any deterministic error, ZERO-BYTE FILE ERROR, CORRUPT FILE ERROR, HEADER-ONLY SHEET ERROR, FORMULA ERROR, IFC EXPRESS ERROR, IFC REPRESENTATION ERROR, IFC EMPTY GEOMETRY ERROR, SYNTAX ERROR, UNIT SCALE WARNING, or IFC OVERLAP WARNING is present.
2. Task-provided validators / oracles: if the workspace ships a validator, verifier, or oracle client script, run it independently against the deliverable during review and confirm every check passes.
3. Anti-self-deception: NEVER trust a self-written checker's "0 errors", "0 clashes", or "PASS" printout without reading the checker script's code to confirm no checks are hardcoded, stubbed, skipped, or returning constant zeros. Always verify physical coordinate ranges, bounding boxes, and unit consistency directly on the generated deliverable file itself.
4. Script deliverables: run each script exactly as the task's CLI contract specifies (same arguments, working directory and inputs), then open and inspect the artifact it generates.
5. Write your OWN verification script under /tmp, derived directly from the task's written constraints and from any contract, worked-example or template documents (e.g. under docs/ or templates/). Use it to test geometry/clash/schema rules (e.g. intersections over all relevant element pairs, including background elements), formula and numeric validity, and exact contract diffs against the example or template where applicable.
6. Coverage gate (findings ledger + requirements checklist): read /tmp/ple_requirements_checklist.json and /tmp/ple_findings_ledger.jsonl (also quoted below when available) and open the deliverable files yourself. Every question in the checklist needs an explicit answer or conclusion in the deliverable; every ledger entry (key value, discrepancy, compliance result against a threshold, conclusion) must be stated explicitly in the deliverable with units and source; required document elements (e.g. a signature/sign-off block for memos and letters) must be present. Also check /tmp/ple_coverage_report.txt. If the status or report contains COVERAGE GAP, NEVER reply PASS; list each gap as a fix item. If the ledger is empty, reconstruct the key findings from the source records yourself and check they are carried into the deliverable.
7. Package hygiene: scan CSV/JSON/XLSX deliverables for placeholder strings (TBD, TODO, NaN, XXX, and N/A in numeric columns). If a constraint register is required, confirm it covers every hard governing requirement and cites no superseded document. If a zip archive is a deliverable, confirm it was rebuilt after the final edit and is not older than the loose files it packages.
8. If task application (MCP) tools are available: read the applications back and confirm every required side effect actually happened (e.g. filed documents, updated cases or work packages, logged records), and confirm each named deliverable file exists at the exact requested path and opens cleanly.

Be efficient: combine your checks into one comprehensive verification script under /tmp rather than many tiny shell probes, and finish as soon as you have verified all deliverables.

Reply with exactly PASS on the first line if the deliverables are ready to issue. Otherwise reply with a numbered list of concrete, fixable gaps, most important first (at most 12), each naming the file and what is wrong. Do not list stylistic preferences."""


class Budget:
  def __init__(self) -> None:
    self.input = 0
    self.output = 0
    self.cached = 0
    self.calls = 0
    self.last_prompt_tokens = 0

  @property
  def total(self) -> int:
    return self.input + self.output

  def add(self, usage: dict[str, Any]) -> tuple[int, int, int]:
    prompt = int(usage.get("prompt_tokens") or 0)
    completion = int(usage.get("completion_tokens") or 0)
    details = usage.get("prompt_tokens_details") or {}
    cached = int(details.get("cached_tokens") or usage.get("cache_read_input_tokens") or 0)
    if prompt > 0:
      self.last_prompt_tokens = prompt
    self.input += prompt
    self.output += completion
    self.cached += cached
    self.calls += 1
    return prompt, completion, cached


class ModelError(Exception):
  retryable = False
  context_full = False
  retry_after: float | None = None


def _mark_cache(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
  """Claude caches only explicitly marked prefixes: mark system + newest message."""
  if not IS_CLAUDE:
    return messages
  out = [dict(m) for m in messages]
  for i in {0, len(out) - 1}:
    m = out[i]
    if m.get("role") == "tool":
      continue
    content = m.get("content")
    if isinstance(content, str) and content:
      out[i] = {**m, "content": [{"type": "text", "text": content, "cache_control": {"type": "ephemeral"}}]}
    elif isinstance(content, list) and content:
      blocks = [dict(b) for b in content]
      blocks[-1]["cache_control"] = {"type": "ephemeral"}
      out[i] = {**m, "content": blocks}
  return out


class Model:
  """Streamed OpenAI Chat Completions client with retries and parameter fallbacks."""

  def __init__(self, session: Session, budget: Budget):
    self.session = session
    self.budget = budget
    self.client = httpx.AsyncClient(timeout=httpx.Timeout(REQUEST_TIMEOUT, connect=60))
    self.effort = EFFORT
    self.use_max_completion = True
    self.send_effort = True
    self.send_stream_options = True

  async def close(self) -> None:
    await self.client.aclose()

  async def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None, deadline: float | None) -> dict[str, Any]:
    waits = [3, 10, 25, 60, 120, 180]
    attempt = 0
    while True:
      try:
        return await self._once(messages, tools, deadline)
      except ModelError as exc:
        if not exc.retryable or attempt >= len(waits):
          raise
        wait = float(waits[attempt])
        if exc.retry_after is not None:
          wait = min(180.0, max(wait, exc.retry_after))
        attempt += 1
        if deadline is not None and time.monotonic() + wait > deadline:
          raise
        await self.session.log(f"model retry {attempt} in {wait:.1f}s: {str(exc)[:300]}")
        await asyncio.sleep(wait)

  @staticmethod
  def _merge_extra(existing: Any, incoming: Any) -> Any:
    if incoming is None:
      return existing
    if isinstance(existing, dict) and isinstance(incoming, dict):
      merged = dict(existing)
      for k, v in incoming.items():
        if k in merged and isinstance(merged[k], dict) and isinstance(v, dict):
          merged[k] = Model._merge_extra(merged[k], v)
        else:
          merged[k] = v
      return merged
    return incoming

  @staticmethod
  def _parse_json_reply(data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
      err = ModelError("empty choices in model response")
      err.retryable = True
      raise err
    choice = choices[0]
    msg = choice.get("message") if isinstance(choice.get("message"), dict) else {}
    c = msg.get("content")
    if isinstance(c, str):
      text = c
    elif isinstance(c, list):
      text = "".join(p["text"] for p in c if isinstance(p, dict) and isinstance(p.get("text"), str))
    else:
      text = ""
    tool_calls: list[dict[str, Any]] = []
    for i, tc in enumerate(msg.get("tool_calls") or []):
      if not isinstance(tc, dict):
        continue
      f = tc.get("function")
      if not isinstance(f, dict):
        continue
      name = f.get("name") or ""
      if not name:
        continue
      raw_args = f.get("arguments")
      args = raw_args if isinstance(raw_args, str) else (json.dumps(raw_args) if raw_args is not None else "{}")
      call: dict[str, Any] = {
          "id": tc.get("id") or f"call_{i}_{int(time.time() * 1000)}",
          "type": "function",
          "function": {"name": name, "arguments": args or "{}"},
      }
      if tc.get("extra_content") is not None:
        call["extra_content"] = tc["extra_content"]
      if tc.get("provider_specific_fields") is not None:
        call["provider_specific_fields"] = tc["provider_specific_fields"]
      if tc.get("thought_signature") is not None:
        call["thought_signature"] = tc["thought_signature"]
      tool_calls.append(call)
    reply: dict[str, Any] = {
        "content": text,
        "tool_calls": tool_calls,
        "finish": choice.get("finish_reason") or "stop",
    }
    if msg.get("extra_content") is not None:
      reply["extra_content"] = msg["extra_content"]
    if msg.get("provider_specific_fields") is not None:
      reply["provider_specific_fields"] = msg["provider_specific_fields"]
    if msg.get("thought_signature") is not None:
      reply["thought_signature"] = msg["thought_signature"]
    return reply, usage

  async def _once(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None, deadline: float | None) -> dict[str, Any]:
    body: dict[str, Any] = {"model": MODEL, "messages": _mark_cache(messages), "stream": True}
    if self.send_stream_options:
      body["stream_options"] = {"include_usage": True}
    body["max_completion_tokens" if self.use_max_completion else "max_tokens"] = MAX_OUTPUT_TOKENS
    if tools:
      body["tools"] = tools
      body["tool_choice"] = "auto"
    if self.send_effort and self.effort:
      body["reasoning_effort"] = self.effort
    headers = {"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"}
    timeout = REQUEST_TIMEOUT
    if deadline is not None:
      remaining = deadline - time.monotonic()
      if remaining <= 1.0:
        raise ModelError("phase deadline reached")
      timeout = max(5.0, min(timeout, remaining))
    idle_timeout = min(timeout, max(0.1, STREAM_IDLE_TIMEOUT))
    req_timeout = httpx.Timeout(timeout, connect=min(60.0, timeout), read=idle_timeout)
    stream_end = time.monotonic() + timeout
    content: list[str] = []
    calls: dict[int, dict[str, Any]] = {}
    last_idx: int | None = None
    msg_extra: Any = None
    msg_psf: Any = None
    msg_tsig: Any = None
    finish = None
    usage: dict[str, Any] = {}
    try:
      async with self.client.stream("POST", f"{BASE_URL}/chat/completions", json=body, headers=headers, timeout=req_timeout) as resp:
        if resp.status_code != 200:
          text = (await asyncio.wait_for(resp.aread(), timeout=max(2.0, stream_end - time.monotonic()))).decode("utf-8", "replace")
          return await self._http_error(resp.status_code, text, resp.headers, messages, tools, deadline)
        ctype = (resp.headers.get("content-type") or "").lower()
        if "application/json" in ctype:
          raw = (await asyncio.wait_for(resp.aread(), timeout=max(2.0, stream_end - time.monotonic()))).decode("utf-8", "replace")
          try:
            data = json.loads(raw)
          except ValueError as exc:
            err = ModelError(f"invalid JSON in model response: {exc}")
            err.retryable = True
            raise err from None
          if not isinstance(data, dict):
            err = ModelError(f"non-object JSON in model response: {type(data).__name__}")
            err.retryable = True
            raise err
          if data.get("error"):
            err = ModelError(f"response error: {json.dumps(data['error'])[:300]}")
            err.retryable = True
            raise err
          reply, usage = self._parse_json_reply(data)
          if usage:
            p, c, cached = self.budget.add(usage)
            await self.session.usage(MODEL or "model", p, c, cached)
          return reply
        line_iter = resp.aiter_lines()
        while True:
          left_sec = stream_end - time.monotonic()
          if left_sec <= 0:
            err = ModelError("stream exceeded wall-clock timeout")
            err.retryable = True
            raise err
          step_timeout = min(left_sec, idle_timeout)
          try:
            line = await asyncio.wait_for(line_iter.__anext__(), timeout=step_timeout)
          except StopAsyncIteration:
            break
          except asyncio.TimeoutError:
            if stream_end - time.monotonic() <= 0:
              err = ModelError("stream exceeded wall-clock timeout")
            else:
              err = ModelError(f"stream idle timeout ({idle_timeout:.1f}s without data)")
            err.retryable = True
            raise err from None
          if not line.startswith("data:"):
            continue
          data = line[5:].strip()
          if data == "[DONE]":
            break
          try:
            chunk = json.loads(data)
          except ValueError:
            continue
          if not isinstance(chunk, dict):
            continue
          if isinstance(chunk.get("usage"), dict):
            usage = chunk["usage"]
          if chunk.get("error"):
            err = ModelError(f"stream error: {json.dumps(chunk['error'])[:300]}")
            err.retryable = True
            raise err
          for choice in chunk.get("choices") or []:
            if not isinstance(choice, dict):
              continue
            delta = choice.get("delta")
            if not isinstance(delta, dict):
              delta = {}
            if delta.get("extra_content") is not None:
              msg_extra = self._merge_extra(msg_extra, delta["extra_content"])
            if delta.get("provider_specific_fields") is not None:
              msg_psf = self._merge_extra(msg_psf, delta["provider_specific_fields"])
            if delta.get("thought_signature") is not None:
              msg_tsig = delta["thought_signature"]
            c = delta.get("content")
            if isinstance(c, str):
              content.append(c)
            elif isinstance(c, list):
              content += [p["text"] for p in c if isinstance(p, dict) and isinstance(p.get("text"), str)]
            for tc in delta.get("tool_calls") or []:
              if not isinstance(tc, dict):
                continue
              f = tc.get("function")
              if not isinstance(f, dict):
                f = {}
              raw_index = tc.get("index")
              idx_parsed: int | None = None
              if raw_index is not None:
                try:
                  idx_parsed = int(raw_index)
                except (TypeError, ValueError):
                  idx_parsed = None
              if idx_parsed is not None:
                idx = idx_parsed
              else:
                # Some OpenAI-compatible endpoints (e.g. Gemini) omit "index" on
                # streamed tool_calls. Open a new slot when a new non-empty id
                # arrives (or a new function name arrives after an already-named slot).
                tc_id = tc.get("id") or ""
                f_name = f.get("name") or ""
                if last_idx is None:
                  idx = 0
                elif tc_id and calls[last_idx]["id"] and tc_id != calls[last_idx]["id"]:
                  idx = max(calls) + 1
                elif tc_id and not calls[last_idx]["id"] and calls[last_idx]["name"]:
                  idx = max(calls) + 1
                elif not tc_id and f_name and calls[last_idx]["name"]:
                  idx = max(calls) + 1
                else:
                  idx = last_idx
              last_idx = idx
              slot = calls.setdefault(idx, {"id": "", "name": "", "arguments": "", "extra": None, "psf": None, "tsig": None})
              if tc.get("id"):
                slot["id"] = tc["id"]
              # Gemini (OpenAI-compatible / LiteLLM) attaches thought_signature in extra_content or
              # provider_specific_fields; preserve verbatim on this slot only (never copy across siblings).
              if tc.get("extra_content") is not None:
                slot["extra"] = self._merge_extra(slot["extra"], tc["extra_content"])
              if tc.get("provider_specific_fields") is not None:
                slot["psf"] = self._merge_extra(slot["psf"], tc["provider_specific_fields"])
              if tc.get("thought_signature") is not None:
                slot["tsig"] = tc["thought_signature"]
              if f.get("name") and not slot["name"]:
                slot["name"] = f["name"]
              if f.get("arguments"):
                slot["arguments"] += f["arguments"] if isinstance(f["arguments"], str) else json.dumps(f["arguments"])
            if choice.get("finish_reason"):
              finish = choice["finish_reason"]
    except (httpx.TransportError, httpx.TimeoutException, asyncio.TimeoutError) as exc:
      err = ModelError(f"{type(exc).__name__}: {exc}")
      err.retryable = True
      raise err from None
    if finish is None:
      # stream ended without a finish reason: discard the partial turn
      err = ModelError("stream ended without a finish reason")
      err.retryable = True
      raise err
    if usage:
      p, c, cached = self.budget.add(usage)
      await self.session.usage(MODEL or "model", p, c, cached)
    tool_calls = []
    for i in sorted(calls):
      slot = calls[i]
      if not slot["name"]:
        continue
      call: dict[str, Any] = {
          "id": slot["id"] or f"call_{i}_{int(time.time() * 1000)}",
          "type": "function",
          "function": {"name": slot["name"], "arguments": slot["arguments"] or "{}"},
      }
      if slot.get("extra") is not None:
        call["extra_content"] = slot["extra"]
      if slot.get("psf") is not None:
        call["provider_specific_fields"] = slot["psf"]
      if slot.get("tsig") is not None:
        call["thought_signature"] = slot["tsig"]
      tool_calls.append(call)
    reply = {"content": "".join(content), "tool_calls": tool_calls, "finish": finish}
    if msg_extra is not None:
      reply["extra_content"] = msg_extra
    if msg_psf is not None:
      reply["provider_specific_fields"] = msg_psf
    if msg_tsig is not None:
      reply["thought_signature"] = msg_tsig
    return reply

  @staticmethod
  def _parse_retry_after(headers: Any, text: str) -> float | None:
    if headers:
      ra = headers.get("retry-after") or headers.get("Retry-After")
      if ra:
        try:
          val = float(ra)
          if val > 0:
            return val
        except ValueError:
          try:
            dt = email.utils.parsedate_to_datetime(str(ra))
            if dt is not None:
              if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
              delta = (dt - datetime.now(timezone.utc)).total_seconds()
              if delta > 0:
                return delta
          except (TypeError, ValueError):
            pass
    m = re.search(r'retry\s+in\s+(\d+(?:\.\d+)?)s|"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', text, re.I)
    if m:
      try:
        val = float(m.group(1) or m.group(2))
        if val > 0:
          return val
      except ValueError:
        pass
    return None

  async def _http_error(self, status: int, text: str, headers: Any, messages, tools, deadline) -> dict[str, Any]:
    low = text.lower()
    if status == 400 and self.use_max_completion and "max_completion_tokens" in low:
      self.use_max_completion = False
      return await self._once(messages, tools, deadline)
    if status == 400 and self.send_effort and "reasoning" in low:
      self.send_effort = False
      return await self._once(messages, tools, deadline)
    if status == 400 and self.send_stream_options and "stream_options" in low:
      self.send_stream_options = False
      return await self._once(messages, tools, deadline)
    err = ModelError(f"HTTP {status}: {text[:500]}")
    if status == 429:
      daily_exhausted = bool(
          re.search(r"requestsperday|per\s*day|perday|daily.{0,24}(quota|limit)|\brpd\b", low)
      ) and not bool(re.search(r"per\s*minute|perminute|\brpm\b|\btpm\b", low))
      err.retryable = not daily_exhausted
    else:
      err.retryable = status in (408, 409, 425) or status >= 500
    if err.retryable:
      err.retry_after = self._parse_retry_after(headers, text)
    err.context_full = status in (400, 413, 422) and bool(
        re.search(r"context.?(length|window)|prompt is too long|maximum prompt|too many tokens|token.?limit|input.{0,24}too long|exceed", low)
    )
    raise err

class MCP:
  """Minimal Streamable-HTTP MCP client tunnelled through Session.http."""

  def __init__(self, session: Session, name: str, url: str):
    self.session, self.name, self.url = session, name, url
    self.headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    self.n = 0
    self.tools: list[dict[str, Any]] = []

  @staticmethod
  def _messages(body: str) -> list[dict[str, Any]]:
    text = body.strip()
    if text.startswith(("{", "[")):
      chunks = [text]
    else:
      chunks = [
          "\n".join(l[5:].lstrip() for l in block.splitlines() if l.startswith("data:"))
          for block in re.split(r"\r?\n\r?\n", text)
      ]
    found: list[dict[str, Any]] = []
    for chunk in filter(None, chunks):
      try:
        data = json.loads(chunk)
      except ValueError:
        continue
      found += [m for m in (data if isinstance(data, list) else [data]) if isinstance(m, dict)]
    return found

  async def rpc(self, method: str, params: dict[str, Any] | None = None, notify: bool = False) -> Any:
    msg: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
    if params is not None:
      msg["params"] = params
    if not notify:
      self.n += 1
      msg["id"] = self.n
    reply = await self.session.http(self.url, dict(self.headers), json.dumps(msg).encode(), timeout_sec=300)
    for k, v in reply["headers"].items():
      if k.lower() == "mcp-session-id":
        self.headers["Mcp-Session-Id"] = v
    if notify:
      return None
    body = reply["body"].decode("utf-8", "replace")
    if (reply.get("status") or 0) >= 400:
      raise TaskError(f"MCP {method}: HTTP {reply.get('status')}: {body[:300]}")
    for answer in self._messages(body):
      if answer.get("id") == msg["id"]:
        if "error" in answer:
          raise TaskError(f"MCP {method}: {json.dumps(answer['error'])[:500]}")
        return answer.get("result")
    raise TaskError(f"MCP {method}: no response in {body[:300]!r}")

  async def connect(self) -> None:
    result = await self.rpc("initialize", {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "ple-harness", "version": "1.0"},
    })
    version = result.get("protocolVersion") if isinstance(result, dict) else None
    self.headers["MCP-Protocol-Version"] = version if isinstance(version, str) and version else "2025-06-18"
    await self.rpc("notifications/initialized", notify=True)
    cursor = None
    for _ in range(50):
      page = await self.rpc("tools/list", {"cursor": cursor} if cursor else {})
      page = page if isinstance(page, dict) else {}
      self.tools += [t for t in page.get("tools") or [] if isinstance(t, dict) and t.get("name")]
      cursor = page.get("nextCursor")
      if not cursor:
        break

  async def call(self, tool: str, arguments: dict[str, Any]) -> str:
    result = await self.rpc("tools/call", {"name": tool, "arguments": arguments})
    if not isinstance(result, dict):
      return json.dumps(result)[:TOOL_RESULT_CHARS]
    parts = []
    for c in result.get("content") or []:
      if isinstance(c, dict):
        parts.append(c["text"] if isinstance(c.get("text"), str) else json.dumps(c)[:2000])
    if not parts and "structuredContent" in result:
      parts.append(json.dumps(result["structuredContent"]))
    text = "\n".join(parts)
    return ("MCP tool error: " + text) if result.get("isError") else text


INDEX_SCRIPT = r'''
import os, sys
roots = sys.argv[1:]
skip = {".git", "__pycache__", "node_modules", ".cache", "site-packages"}
rows, seen = [], set()
for root in roots:
    root = os.path.realpath(root)
    if not os.path.isdir(root) or root in seen:
        continue
    seen.add(root)
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x not in skip)
        for f in sorted(files):
            p = os.path.join(d, f)
            try:
                s = os.path.getsize(p)
            except OSError:
                s = -1
            rows.append((p, s))
        if len(rows) > 3000:
            break
print("FILES", len(rows))
for p, s in rows[:1500]:
    print("%10d  %s" % (s, p))
if len(rows) > 1500:
    print("... %d more files" % (len(rows) - 1500))
'''

TOOLS_SCRIPT = r'''
import importlib, shutil
print("commands:", " ".join(c for c in ["pdftotext", "pdfinfo", "pdftoppm", "libreoffice", "soffice", "pandoc", "unzip", "zip", "tesseract", "convert", "dwg2dxf", "qpdf"] if shutil.which(c)))
mods = []
for m in ["numpy", "scipy", "sympy", "pandas", "openpyxl", "docx", "pptx", "fitz", "pdfplumber", "pypdf", "PIL", "ezdxf", "ifcopenshell", "matplotlib", "shapely", "lxml", "xlrd", "yaml", "cv2", "networkx", "pulp", "reportlab"]:
    try:
        importlib.import_module(m)
        mods.append(m)
    except Exception:
        pass
print("python modules:", " ".join(mods))
'''


SNAPSHOT_SCRIPT = r'''
import os, sys, json, hashlib, re
hints = json.loads(sys.argv[1])
roots = sys.argv[2:]
skip = {".git", "__pycache__", "node_modules", ".cache", "site-packages", ".venv", "venv", ".tox"}
deliver_dirs = {"output", "outputs", "deliverable", "deliverables", "submission", "submissions"}
exts = (".zip", ".docx", ".xlsx", ".pptx", ".pdf", ".md", ".txt", ".csv", ".json", ".py", ".ifc", ".dxf", ".eml", ".doc", ".xls")
scratch_exts = (".py", ".txt", ".md", ".json")
placeholders = {".keep", ".gitkeep", ".placeholder"}

def stub_reason(path, size):
    low = os.path.basename(path).lower()
    if low in placeholders or low.endswith(".keep"):
        return "placeholder"
    if size == 0:
        return "empty"
    try:
        if low.endswith((".py", ".sh")) and size <= 2500:
            text = open(path, "r", errors="replace").read()
            if re.search(r"NotImplementedError|raise\s+NotImplemented\b|sys\.exit\(\s*[\"'](?:stub|not implemented)|TODO:?\s*implement", text, re.I):
                body = [l for l in text.splitlines() if l.strip() and not l.strip().startswith("#")]
                if len(body) <= 40:
                    return "stub-script"
        if low.endswith((".txt", ".md", ".json", ".csv", ".ifc", ".dxf")) and size <= 4000:
            text = open(path, "r", errors="replace").read().strip()
            if not text:
                return "empty"
            if len(text) < 120 and re.search(r"\b(TODO|TBD|PLACEHOLDER|STUB|TEMPLATE)\b", text, re.I):
                return "empty-template"
    except OSError:
        pass
    return ""

def hinted(path):
    base = os.path.basename(path)
    for h in hints:
        h = str(h or "")
        if h and (path == h or path.endswith("/" + h.lstrip("./")) or base == os.path.basename(h)):
            return True
    return False

def in_deliver_location(path):
    if path.startswith("/filesystem/"):
        return True
    return any(part.lower() in deliver_dirs for part in path.split("/")[:-1])

rows, seen_roots = {}, set()
for root in roots:
    root = os.path.realpath(root)
    if not os.path.isdir(root) or root in seen_roots:
        continue
    seen_roots.add(root)
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x not in skip)
        for f in files:
            p = os.path.join(d, f)
            try:
                size = os.path.getsize(p)
            except OSError:
                continue
            loc = in_deliver_location(p) or hinted(p)
            ext = f.lower().endswith(exts)
            if not (loc or (ext and size > 0)):
                continue
            try:
                h = hashlib.sha256()
                with open(p, "rb") as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        h.update(chunk)
                digest = h.hexdigest()[:16]
                mtime = os.path.getmtime(p)
            except OSError:
                continue
            rows[p] = {"h": digest, "size": size, "stub": stub_reason(p, size), "loc": bool(loc),
                       "scratch_ext": f.lower().endswith(scratch_exts), "mtime": mtime}
print(json.dumps(rows))
'''


def clip(text: str, limit: int) -> str:
  if len(text) <= limit:
    return text
  head = int(limit * 0.6)
  tail = limit - head
  return text[:head] + f"\n... [{len(text) - limit} characters omitted] ...\n" + text[-tail:]


PATH_RE = re.compile(r"(/?(?:[\w.\-]+/)*[\w\-]+\.(?:zip|docx|xlsx|pptx|pdf|md|txt|csv|json|py|ifc|dxf|eml))\b")
DELIVER_WORDS = re.compile(r"deliver|output|write|save|submit|return|produce|named|file[d]? |create|issue", re.I)


def deliverable_hints(instruction: str) -> list[str]:
  """File names that the instruction asks to produce (heuristic, for status checks)."""
  found: list[str] = []
  for m in PATH_RE.finditer(instruction):
    p = m.group(1)
    line_start = instruction.rfind("\n", 0, m.start()) + 1
    context = instruction[max(line_start, m.start() - 160) : m.end() + 40]
    looks_output = "output" in p.lower() or "deliver" in p.lower() or DELIVER_WORDS.search(context)
    if looks_output and p not in found and not p.lower().endswith("task.md"):
      found.append(p)
  return found[:30]


HYGIENE_SCRIPT = r'''
import os, sys, json, re, zipfile, csv, io
paths = json.loads(sys.argv[1])
roots = [os.path.realpath(r) for r in sys.argv[2:] if os.path.isdir(r)]
TOK = re.compile(r"^(TBD|TODO|NaN|XXX+|\?\?\?|PLACEHOLDER|<[^>]*>|FILL[_ ]?IN)$", re.I)
XL_ERR = re.compile(r"^#(REF!|DIV/0!|VALUE!|NAME\?|N/A|NUM!|NULL!|CALC!|SPILL!)$", re.I)
NA = re.compile(r"^(N/A|NA|null|none|-)$", re.I)
NUM = re.compile(r"^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?\s*[%a-zA-Z/°]*$")
issues = []

def numlike(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) or (isinstance(v, str) and bool(NUM.match(v.strip())) and any(c.isdigit() for c in v))

def scan_rows(label, rows):
    rows = [list(r) for r in rows][:5000]
    if not rows:
        return
    width = max(len(r) for r in rows)
    numeric_col = []
    for c in range(width):
        vals = [r[c] for r in rows[1:] if c < len(r) and str(r[c]).strip() != ""]
        numeric_col.append(bool(vals) and sum(numlike(v) for v in vals) >= 0.6 * len(vals))
    xl_errs = []
    for ri, r in enumerate(rows):
        for c, v in enumerate(r):
            s = str(v).strip()
            if not s:
                continue
            if XL_ERR.match(s):
                xl_errs.append("%r at R%dC%d" % (s, ri + 1, c + 1))
            elif TOK.match(s):
                issues.append("%s: placeholder %r at row %d col %d" % (label, s, ri + 1, c + 1))
            elif NA.match(s) and numeric_col[c]:
                issues.append("%s: %r in numeric column at row %d col %d" % (label, s, ri + 1, c + 1))
            if len(issues) > 60:
                break
        if len(issues) > 60:
            break
    if xl_errs:
        issues.append("FORMULA ERROR: %s: %d Excel error cell(s) (%s)" % (label, len(xl_errs), ", ".join(xl_errs[:5])))

def scan_json(label, obj, path="$"):
    if isinstance(obj, dict):
        for k, v in obj.items():
            scan_json(label, v, path + "." + str(k))
    elif isinstance(obj, list):
        for n, v in enumerate(obj):
            scan_json(label, v, "%s[%d]" % (path, n))
    elif isinstance(obj, str) and (TOK.match(obj.strip()) or obj.strip().lower() == "nan"):
        issues.append("%s: placeholder %r at %s" % (label, obj, path))
    elif isinstance(obj, float) and obj != obj:
        issues.append("%s: NaN at %s" % (label, path))

def _check_sparse_register(label, rows):
    low = label.lower()
    if "register" not in low and "constraint" not in low:
        return
    non_empty = [r for r in rows if any(str(v).strip() not in ("", "None") for v in r)]
    data_rows = max(0, len(non_empty) - 1)
    if data_rows < 10:
        issues.append("SPARSE REGISTER WARNING: %s has only %d data row(s) — verify all governing requirements are recorded" % (label, data_rows))

def _scan_fenced_blocks(label, text):
    # Check both properly closed and truncated/unclosed fenced json/yaml blocks
    pos = 0
    block_idx = 0
    open_re = re.compile(r"(?m)^\s*```\s*(json|yaml|yml)\b[^\n]*\n", re.I)
    close_re = re.compile(r"(?m)^\s*```\s*$")
    while True:
        m = open_re.search(text, pos)
        if not m:
            break
        block_idx += 1
        lang = m.group(1).lower()
        body_start = m.end()
        mc = close_re.search(text, body_start)
        if not mc:
            issues.append("SYNTAX ERROR: %s: unclosed/truncated fenced %s block #%d" % (label, lang, block_idx))
            break
        body = text[body_start:mc.start()]
        pos = mc.end()
        if lang == "json":
            try:
                obj = json.loads(body)
                scan_json("%s[fenced-json#%d]" % (label, block_idx), obj)
            except ValueError as ve:
                issues.append("SYNTAX ERROR: %s: fenced json block #%d failed to parse: %s" % (label, block_idx, str(ve)[:140]))
        elif lang in ("yaml", "yml"):
            try:
                import yaml
                try:
                    obj = yaml.safe_load(body)
                    if obj is not None:
                        scan_json("%s[fenced-yaml#%d]" % (label, block_idx), obj)
                except Exception as ye:
                    issues.append("SYNTAX ERROR: %s: fenced yaml block #%d failed to parse: %s" % (label, block_idx, str(ye)[:140]))
            except ImportError:
                pass

def _nonempty_rows(rows):
    return sum(1 for r in rows if any(v is not None and str(v).strip() not in ("", "None") for v in r))

def _check_header_only_sheets(label, sheet_rows):
    # sheet_rows: list of (sheet_name, rows). Multi-sheet workbook with >= 4 sheets.
    n = len(sheet_rows)
    if n < 4:
        return
    counts = [(name, _nonempty_rows(rows)) for name, rows in sheet_rows]
    header_only = [name for name, c in counts if c <= 1]
    populated = [name for name, c in counts if c >= 2]
    k = len(header_only)
    if populated and (k * 2 >= n or k >= 3):
        issues.append("HEADER-ONLY SHEET ERROR: %s has %d/%d header-only sheets (%s)" % (label, k, n, ", ".join(header_only[:20])))

def _split_step_args_h(s):
    args, buf, depth, instr = [], [], 0, False
    i = 0
    while i < len(s):
        c = s[i]
        if instr:
            buf.append(c)
            if c == "'":
                if i + 1 < len(s) and s[i + 1] == "'":
                    buf.append("'")
                    i += 2
                    continue
                instr = False
        elif c == "'":
            instr = True
            buf.append(c)
        elif c == "(":
            depth += 1
            buf.append(c)
        elif c == ")":
            depth -= 1
            buf.append(c)
        elif c == "," and depth == 0:
            args.append("".join(buf).strip())
            buf = []
        else:
            buf.append(c)
        i += 1
    args.append("".join(buf).strip())
    return args

def _ifc_project_arg_strings(text):
    out = []
    up = text.upper()
    pos = 0
    while True:
        k = up.find("IFCPROJECT", pos)
        if k < 0:
            break
        j = k + len("IFCPROJECT")
        while j < len(text) and text[j] in " \t\r\n":
            j += 1
        if j >= len(text) or text[j] != "(":
            pos = k + 1
            continue
        # find matching close paren, respecting strings
        depth, instr, m = 0, False, j
        while m < len(text):
            c = text[m]
            if instr:
                if c == "'":
                    if m + 1 < len(text) and text[m + 1] == "'":
                        m += 2
                        continue
                    instr = False
            elif c == "'":
                instr = True
            elif c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    break
            m += 1
        out.append(text[j + 1:m])
        pos = m + 1
    return out

def _name_missing(tok):
    t = tok.strip()
    if t in ("$", "", "*"):
        return True
    if t.startswith("'") and t.endswith("'") and len(t) >= 2:
        return t[1:-1].replace("''", "'").strip() == ""
    return False


_IFC_REP_ALLOWED = {
    "SweptSolid": ("IfcSweptAreaSolid", "IfcSweptDiskSolid"),
    "CSG": ("IfcBooleanResult", "IfcCsgSolid", "IfcCsgPrimitive3D"),
    "Clipping": ("IfcBooleanResult", "IfcBooleanClippingResult"),
    "Brep": ("IfcFacetedBrep",),
    "AdvancedBrep": ("IfcAdvancedBrep",),
    "Tessellation": ("IfcTessellatedItem",),
    "SurfaceModel": ("IfcFaceBasedSurfaceModel", "IfcShellBasedSurfaceModel"),
    "BoundingBox": ("IfcBoundingBox",),
    "MappedRepresentation": ("IfcMappedItem",),
    "Curve2D": ("IfcCurve",),
    "Curve3D": ("IfcCurve",),
    "Curve": ("IfcCurve",),
    "GeometricCurveSet": ("IfcGeometricCurveSet", "IfcGeometricSet", "IfcCurve", "IfcPoint"),
    "GeometricSet": ("IfcGeometricSet", "IfcCurve", "IfcPoint", "IfcSurface"),
    "Point": ("IfcPoint",),
    "PointCloud": ("IfcCartesianPointList",),
    "SectionedSpine": ("IfcSectionedSpine",),
    "SolidModel": ("IfcSolidModel",),
}

def _suggest_ifc_rep_type(it):
    if not hasattr(it, "is_a"):
        return "valid IFC geometry entity"
    if it.is_a("IfcBooleanClippingResult"):
        return "'Clipping' or 'CSG'"
    if it.is_a("IfcBooleanResult") or it.is_a("IfcCsgSolid") or it.is_a("IfcCsgPrimitive3D"):
        return "'CSG'"
    if it.is_a("IfcSweptAreaSolid") or it.is_a("IfcSweptDiskSolid"):
        return "'SweptSolid'"
    if it.is_a("IfcFacetedBrep"):
        return "'Brep'"
    if it.is_a("IfcAdvancedBrep"):
        return "'AdvancedBrep'"
    if it.is_a("IfcTessellatedItem"):
        return "'Tessellation'"
    if it.is_a("IfcFaceBasedSurfaceModel") or it.is_a("IfcShellBasedSurfaceModel"):
        return "'SurfaceModel'"
    if it.is_a("IfcBoundingBox"):
        return "'BoundingBox'"
    if it.is_a("IfcMappedItem"):
        return "'MappedRepresentation'"
    if it.is_a("IfcCurve"):
        return "'Curve3D'/'Curve2D'"
    return "matching IFC RepresentationType"

def _check_ifc_representations(label, model):
    mismatches = []
    reps = list(model.by_type("IfcShapeRepresentation"))
    non_empty_reps = 0
    for rep in reps:
        rt = getattr(rep, "RepresentationType", None)
        raw_items = getattr(rep, "Items", None) or ()
        if raw_items:
            non_empty_reps += 1
        rid = rep.id() if hasattr(rep, "id") else 0
        if raw_items and (rt is None or str(rt).strip() == ""):
            mismatches.append("#%d missing RepresentationType" % rid)
            continue
        allowed = _IFC_REP_ALLOWED.get(rt)
        for it in raw_items:
            if not hasattr(it, "is_a"):
                mismatches.append("#%d RepresentationType=%r has non-entity item %r" % (rid, rt, it))
                continue
            if allowed is not None and not any(it.is_a(cls) for cls in allowed):
                mismatches.append(
                    "#%d RepresentationType=%r has %s (expected %s)"
                    % (rid, rt, it.is_a(), _suggest_ifc_rep_type(it))
                )
    if mismatches:
        issues.append(
            "IFC REPRESENTATION ERROR: %s: %d IfcShapeRepresentation mismatch(es) (e.g. %s)"
            % (label, len(mismatches), " | ".join(mismatches[:3]))
        )
    prods_with_geom = [p for p in model.by_type("IfcProduct") if getattr(p, "Representation", None) is not None]
    if non_empty_reps == 0 or len(prods_with_geom) == 0:
        issues.append(
            "IFC EMPTY GEOMETRY ERROR: %s: IFC contains %d non-empty IfcShapeRepresentation(s) and %d IfcProduct(s) with geometry (stub/empty model)"
            % (label, non_empty_reps, len(prods_with_geom))
        )
    return bool(mismatches)

def _check_ifc_express(label, data):
    text = data.decode("utf-8", "replace") if isinstance(data, (bytes, bytearray)) else str(data)
    missing_name = False
    checked_with_ifc = False
    model = None
    ifc = None
    try:
        import ifcopenshell as ifc
    except Exception:
        ifc = None
    tmp_path = None
    if ifc is not None:
        try:
            import tempfile
            fd, tmp_path = tempfile.mkstemp(suffix=".ifc")
            with os.fdopen(fd, "wb") as fh:
                fh.write(data if isinstance(data, (bytes, bytearray)) else text.encode("utf-8"))
            model = ifc.open(tmp_path)
            checked_with_ifc = True
            for proj in model.by_type("IfcProject"):
                nm = getattr(proj, "Name", None)
                if nm is None or str(nm).strip() == "":
                    missing_name = True
        except Exception:
            model = None
    if not checked_with_ifc:
        for argstr in _ifc_project_arg_strings(text):
            args = _split_step_args_h(argstr)
            if len(args) < 3 or _name_missing(args[2]):
                missing_name = True
        up_text = text.upper()
        if "IFCSHAPEREPRESENTATION(" not in up_text and "IFCSHAPEREPRESENTATION (" not in up_text:
            issues.append("IFC EMPTY GEOMETRY ERROR: %s: IFC contains 0 IfcShapeRepresentation entities (stub/empty model)" % label)
    if missing_name:
        issues.append("IFC EXPRESS ERROR: %s: IfcProject missing required Name" % label)
    if model is not None:
        rep_err_emitted = False
        try:
            rep_err_emitted = _check_ifc_representations(label, model)
        except Exception:
            pass
        try:
            import ifcopenshell.validate as _iv
            logger = _iv.json_logger()
            _iv.validate(model, logger)
            stmts = list(getattr(logger, "statements", None) or [])
            try:
                _iv.validate(model, logger, express_rules=True)
                allt = list(getattr(logger, "statements", None) or [])
                # High-signal WHERE-rule violations enforced by graders
                for st in allt[len(stmts):]:
                    msg = str(st.get("message") if isinstance(st, dict) else st)
                    if "IfcProject" in msg and "exists(self.Name)" in msg and not missing_name:
                        issues.append("IFC EXPRESS ERROR: %s: IfcProject missing required Name" % label)
                        missing_name = True
                    elif "IfcShapeRepresentationTypes" in msg and not rep_err_emitted:
                        issues.append("IFC REPRESENTATION ERROR: %s: %s" % (label, " ".join(msg.split())[:160]))
                        rep_err_emitted = True
            except Exception:
                pass
            if stmts:
                sample = [" ".join(str(st.get("message") if isinstance(st, dict) else st).split())[:160] for st in stmts[:3]]
                issues.append("IFC EXPRESS ERROR: %s: %d schema violation(s): %s" % (label, len(stmts), " | ".join(sample)))
        except Exception:
            pass
    if tmp_path:
        try:
            os.remove(tmp_path)
        except OSError:
            pass

def scan_file(label, name, data):
    low = name.lower()
    try:
        if low.endswith((".csv", ".tsv")):
            text = data.decode("utf-8", "replace")
            try:
                rows = list(csv.reader(io.StringIO(text), delimiter="\t" if low.endswith(".tsv") else ","))
            except csv.Error as ce:
                issues.append("SYNTAX ERROR: %s: invalid CSV: %s" % (label, ce))
                return
            if not rows or not any(str(v).strip() for v in rows[0]):
                issues.append("SYNTAX ERROR: %s: empty CSV or missing header row" % label)
                return
            scan_rows(label, rows)
            _check_sparse_register(label, rows)
        elif low.endswith(".json"):
            text = data.decode("utf-8", "replace")
            try:
                scan_json(label, json.loads(text))
            except ValueError as ve:
                issues.append("SYNTAX ERROR: %s: invalid JSON: %s" % (label, str(ve)[:140]))
        elif low.endswith((".md", ".txt")):
            text = data.decode("utf-8", "replace")
            _scan_fenced_blocks(label, text)
        elif low.endswith(".ifc"):
            if data:
                _check_ifc_express(label, data)
        elif low.endswith(".xlsx"):
            if not data:
                issues.append("ZERO-BYTE FILE ERROR: %s is 0 bytes" % label)
                return
            if not zipfile.is_zipfile(io.BytesIO(data)):
                issues.append("CORRUPT FILE ERROR: %s is not a valid .xlsx (zip) archive" % label)
                return
            try:
                import openpyxl
                try:
                    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=False)
                except Exception as xe:
                    issues.append("CORRUPT FILE ERROR: %s failed to open with openpyxl: %s: %s" % (label, type(xe).__name__, str(xe)[:140]))
                    return
                formula_cells = 0
                numeric_cells = 0
                sheet_rows = []
                for ws in wb.worksheets:
                    rows = [list(r) for r in ws.iter_rows(values_only=True)][:5000]
                    sheet_rows.append((ws.title, rows))
                    scan_rows(label + "[" + ws.title + "]", rows)
                    _check_sparse_register(label + "[" + ws.title + "]", rows)
                    for r in rows:
                        for v in r:
                            if isinstance(v, str) and v.startswith("="):
                                formula_cells += 1
                            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                                numeric_cells += 1
                if len(wb.worksheets) >= 2:
                    _check_header_only_sheets(label, sheet_rows)
                if len(wb.worksheets) >= 2 and numeric_cells >= 15 and formula_cells == 0:
                    issues.append("SPREADSHEET WARNING: %s has 0 Excel formulas across %d numeric cells — verify whether live formulas are required" % (label, numeric_cells))
                try:
                    wb_val = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
                    cached_errs = []
                    for ws_v in wb_val.worksheets:
                        for ri, r in enumerate(ws_v.iter_rows(values_only=True)):
                            if ri >= 5000:
                                break
                            for ci, v in enumerate(r):
                                if isinstance(v, str) and XL_ERR.match(v.strip()):
                                    cached_errs.append("%s!R%dC%d=%r" % (ws_v.title, ri + 1, ci + 1, v.strip()))
                                    if len(cached_errs) >= 10:
                                        break
                            if len(cached_errs) >= 10:
                                break
                    if cached_errs:
                        issues.append("FORMULA ERROR: %s: %d cached Excel error cell(s) (%s)" % (label, len(cached_errs), ", ".join(cached_errs[:5])))
                except Exception:
                    pass
            except ImportError:
                try:
                    z = zipfile.ZipFile(io.BytesIO(data))
                    bad_x = z.testzip()
                    if bad_x is not None:
                        issues.append("CORRUPT FILE ERROR: %s has corrupt xlsx entry %s" % (label, bad_x))
                        return
                    blob = " ".join(z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith(".xml"))
                    for m in re.finditer(r">\s*(TBD|TODO|NaN|XXX+)\s*<", blob, re.I):
                        issues.append("%s: placeholder %r" % (label, m.group(1)))
                except Exception as ze:
                    issues.append("CORRUPT FILE ERROR: %s cannot be read as xlsx: %s" % (label, str(ze)[:140]))
    except Exception as e:
        issues.append("%s: hygiene scan error %s: %s" % (label, type(e).__name__, e))

def find_loose(member, zip_path):
    base = os.path.basename(member)
    if not base:
        return []
    hits = []
    zdir = os.path.dirname(zip_path)
    for start in {zdir, os.path.dirname(zdir)}:
        cand = os.path.join(start, member)
        if os.path.isfile(cand):
            hits.append(cand)
    if not hits:
        for r in roots + [zdir]:
            for d, dirs, files in os.walk(r):
                dirs[:] = [x for x in dirs if x not in (".git", "__pycache__", "node_modules")]
                if base in files and os.path.realpath(os.path.join(d, base)) != os.path.realpath(zip_path):
                    hits.append(os.path.join(d, base))
    return hits

checked = []
for p in paths:
    if not os.path.isfile(p):
        continue
    checked.append(p)
    try:
        fsize = os.path.getsize(p)
    except OSError:
        fsize = -1
    if fsize == 0:
        issues.append("ZERO-BYTE FILE ERROR: %s is 0 bytes" % p)
        continue
    low = p.lower()
    if low.endswith(".zip"):
        try:
            z = zipfile.ZipFile(p)
            bad_member = z.testzip()
            if bad_member is not None:
                issues.append("CORRUPT FILE ERROR: %s: zip CRC failure on member %s" % (p, bad_member))
            zm = os.path.getmtime(p)
            for zi in z.infolist():
                if zi.is_dir():
                    continue
                if zi.file_size == 0:
                    issues.append("ZERO-BYTE FILE ERROR: %s!%s is 0 bytes" % (p, zi.filename))
                    continue
                data = z.read(zi)
                scan_file(p + "!" + zi.filename, zi.filename, data)
                for loose in find_loose(zi.filename, p):
                    if os.path.getmtime(loose) > zm + 2:
                        issues.append("%s: STALE ARCHIVE - %s is newer than the zip; re-zip after the final edit" % (p, loose))
                        break
                    try:
                        if open(loose, "rb").read() != data and os.path.basename(os.path.dirname(loose)) == os.path.basename(os.path.dirname(p)):
                            issues.append("%s: archived %s differs from loose file %s; re-zip after the final edit" % (p, zi.filename, loose))
                    except OSError:
                        pass
        except Exception as e:
            issues.append("CORRUPT FILE ERROR: %s: cannot inspect zip: %s" % (p, e))
    else:
        try:
            scan_file(p, p, open(p, "rb").read())
        except OSError:
            pass
print("hygiene checked: " + (", ".join(checked) if checked else "(no tabular/zip deliverables yet)"))
seen = []
for i in issues:
    if i not in seen:
        seen.append(i)
for i in seen[:40]:
    print("HYGIENE: " + i)
if not seen:
    print("hygiene: no placeholder or stale-archive issues found")
'''


async def snapshot(session: Session, hints: list[str]) -> dict[str, dict[str, Any]]:
  """Hash deliverable-candidate files in the task container (baseline at recon, compared later)."""
  wd = session.workdir
  roots = [wd] + [p for p in ("/filesystem", "/app") if p != wd]
  cmd = (
      "python3 -c " + shlex.quote(SNAPSHOT_SCRIPT) + " " + shlex.quote(json.dumps(hints))
      + " " + " ".join(shlex.quote(x) for x in roots)
  )
  try:
    res = await session.exec(cmd + " 2>/dev/null", timeout_sec=180)
    data = json.loads(str(res.get("output") or "").strip() or "{}")
    return data if isinstance(data, dict) else {}
  except Cancelled:
    raise
  except Exception:
    return {}


def baseline_summary(baseline: dict[str, dict[str, Any]]) -> str:
  """Compact, stable description of shipped deliverable candidates and their hashes."""
  located = sorted((p, i) for p, i in baseline.items() if i.get("loc"))
  lines = []
  for p, i in located[:60]:
    tag = f"  [{i['stub'].upper()} - shipped stub/placeholder, not a deliverable until replaced]" if i.get("stub") else ""
    lines.append(f"{i.get('h')}  {i.get('size')} bytes  {p}{tag}")
  if len(located) > 60:
    lines.append(f"... {len(located) - 60} more")
  others = len(baseline) - len(located)
  head = (
      f"Hashed {len(baseline)} existing candidate files at recon ({len(located)} in deliverable locations"
      f" or named in the instruction, {others} other files with deliverable-type extensions)."
  )
  if not lines:
    lines.append("(no files in deliverable locations at start)")
  return head + "\n" + "\n".join(lines)


def real_deliveries(baseline: dict[str, dict[str, Any]], current: dict[str, dict[str, Any]]) -> list[str]:
  """New or modified files that look like real deliverables (stubs/placeholders excluded)."""
  out = []
  for p, info in sorted(current.items()):
    if info.get("stub"):
      continue
    prev = baseline.get(p)
    if prev is not None and prev.get("h") == info.get("h"):
      continue
    if info.get("loc") or (prev is not None and prev.get("stub")):
      out.append(p)
    elif prev is None and info.get("size", 0) > 0 and not info.get("scratch_ext"):
      # New non-scratch deliverable-type file (e.g. .docx/.xlsx/.zip/.pdf/.ifc) elsewhere in the project.
      out.append(p)
  return out


VALIDATOR_NAME_RE = re.compile(r"(oracle|validat|check|verify|verif|grader|lint)", re.I)
VALIDATOR_SKIP_PARTS = frozenset({".git", "__pycache__", "node_modules", ".cache", "site-packages", ".venv", "venv", ".tox", "dist-packages"})


def discover_validators(index_text: str) -> list[str]:
  """Find shipped validator/verifier/oracle scripts from the recon file index."""
  found: list[str] = []
  for line in index_text.splitlines():
    m = re.match(r"^\s*\d+\s+(\S.*)$", line)
    if not m:
      continue
    path = m.group(1).strip()
    parts = path.split("/")
    if any(p in VALIDATOR_SKIP_PARTS for p in parts):
      continue
    base = parts[-1]
    low = base.lower()
    if not low.endswith((".py", ".sh", ".bash")):
      continue
    if VALIDATOR_NAME_RE.search(base) and path not in found:
      found.append(path)
  return found[:20]


class Recon:
  def __init__(self) -> None:
    self.index = ""
    self.tools = ""
    self.hints: list[str] = []
    self.validators: list[str] = []
    self.mcp: dict[str, MCP] = {}
    self.mcp_catalog = ""
    self.baseline: dict[str, dict[str, Any]] = {}
    self.baseline_summary = ""


async def recon(session: Session) -> Recon:
  r = Recon()
  wd = session.workdir
  roots = [wd] + [p for p in ("/filesystem", "/app") if p != wd]
  cmd = "python3 -c " + shlex.quote(INDEX_SCRIPT) + " " + " ".join(shlex.quote(x) for x in roots)
  res = await session.exec(cmd + " 2>&1; echo; ls -la " + shlex.quote(wd), timeout_sec=120)
  r.index = clip(str(res.get("output") or ""), 24_000)
  res = await session.exec("python3 -c " + shlex.quote(TOOLS_SCRIPT) + " 2>&1", timeout_sec=120)
  r.tools = clip(str(res.get("output") or ""), 3_000)
  r.hints = deliverable_hints(session.instruction)
  r.validators = discover_validators(r.index)
  r.baseline = await snapshot(session, r.hints)
  r.baseline_summary = baseline_summary(r.baseline)
  catalog = []
  for s in session.mcp_servers:
    name, url = str(s.get("name") or "apps"), str(s.get("url") or "")
    if not url:
      continue
    client = MCP(session, name, url)
    try:
      await client.connect()
    except Cancelled:
      raise
    except Exception as exc:
      await session.log(f"mcp {name}: connect failed: {exc}")
      continue
    r.mcp[name] = client
    lines = [f"MCP server '{name}': {len(client.tools)} tools"]
    for t in client.tools:
      desc = " ".join(str(t.get("description") or "").split())[:160]
      schema = t.get("inputSchema") if isinstance(t.get("inputSchema"), dict) else {}
      props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
      req = set(schema.get("required") or []) if isinstance(schema.get("required"), list) else set()
      args = ", ".join(f"{k}{'' if k in req else '?'}" for k in list(props)[:12])
      lines.append(f"- {t['name']}({args}): {desc}")
    catalog.append("\n".join(lines))
  r.mcp_catalog = clip("\n\n".join(catalog), 40_000)
  await session.log(f"recon: index {len(r.index)} chars, mcp {list(r.mcp)}, deliverable hints {r.hints}, validators {r.validators}; baseline files {len(r.baseline)}")
  return r


def fn(name: str, desc: str, props: dict[str, Any], required: list[str]) -> dict[str, Any]:
  return {"type": "function", "function": {"name": name, "description": desc, "parameters": {"type": "object", "properties": props, "required": required}}}


SHELL = fn(
    "shell",
    "Run a bash command in the task container (starts in the working directory; cd and env do not persist). Returns exit code and combined output. Set timeout_sec up to 600 for long engineering solvers, FEM, or CAD scripts (default 120).",
    {"command": {"type": "string"}, "timeout_sec": {"type": "integer", "description": "Timeout in seconds: default 120, up to 600 for long engineering solvers/FEM/CAD scripts"}},
    ["command"],
)
READ = fn("read_file", "Read a text file from the task container. For PDF/DOCX/XLSX use shell with pdftotext or python instead.", {"path": {"type": "string"}, "start_line": {"type": "integer"}, "max_lines": {"type": "integer"}}, ["path"])
WRITE = fn("write_file", "Write text content to a file in the task container (parent folders are created).", {"path": {"type": "string"}, "content": {"type": "string"}, "append": {"type": "boolean"}}, ["path", "content"])
EDIT = fn(
    "edit_file",
    "Replace an exact unique substring in an existing text file. Fails if the file does not exist, old_string is not found, or old_string appears more than once (include more surrounding context). Prefer edit_file over write_file for targeted edits to existing files to save output tokens and avoid truncation.",
    {"path": {"type": "string"}, "old_string": {"type": "string"}, "new_string": {"type": "string"}},
    ["path", "old_string", "new_string"],
)
IMAGE = fn("view_image", "Look at an image file (PNG/JPG drawing, plot, scan) in the task container. For PDF pages, render with pdftoppm first.", {"path": {"type": "string"}}, ["path"])
MCP_CALL = fn("mcp_call", "Call a tool on one of the task's MCP servers. 'arguments' is an object matching the tool's schema.", {"server": {"type": "string"}, "tool": {"type": "string"}, "arguments": {"type": "object"}}, ["tool"])
MCP_SCHEMA = fn("mcp_describe", "Show the full input schema of one MCP tool.", {"server": {"type": "string"}, "tool": {"type": "string"}}, ["tool"])
STATUS = fn("deliverable_status", "List deliverable files currently present (paths, sizes), compare them with the recon baseline hashes (unchanged shipped stubs are flagged as not delivered), and run quick integrity and package-hygiene checks (zip integrity and freshness, python compile, office/pdf/ifc open, placeholder tokens).", {}, [])

WORK_TOOLS = [SHELL, READ, WRITE, EDIT, IMAGE, STATUS]  # v3.10 appends RECORD_FINDING below
READ_ONLY_TOOLS = [SHELL, READ, IMAGE, STATUS]

BUILTIN_TOOL_NAMES = frozenset({
    "shell", "read_file", "read", "write_file", "write", "edit_file", "edit",
    "list_files", "view_image", "deliverable_status", "record_finding", "mcp_call", "mcp_describe", "mcp_bind_tools",
})
READ_ONLY_PARALLEL_TOOLS = frozenset({"read_file", "read", "list_files", "mcp_describe"})
_MCP_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


def _sanitize_schema_node(node: Any, depth: int = 0) -> dict[str, Any]:
  if not isinstance(node, dict) or depth > 8:
    return {"type": "string"}
  out: dict[str, Any] = {}
  desc = node.get("description")
  if isinstance(desc, str) and desc.strip():
    out["description"] = desc.strip()[:512]
  raw_type = node.get("type")
  if isinstance(raw_type, list):
    non_null = [t for t in raw_type if isinstance(t, str) and t != "null"]
    raw_type = non_null[0] if non_null else "string"
  if not isinstance(raw_type, str) or raw_type not in ("object", "array", "string", "number", "integer", "boolean"):
    for union_key in ("anyOf", "oneOf"):
      branches = node.get(union_key)
      if isinstance(branches, list):
        for b in branches:
          if isinstance(b, dict) and b.get("type") != "null":
            merged = _sanitize_schema_node(b, depth + 1)
            if "description" in out and "description" not in merged:
              merged["description"] = out["description"]
            return merged
    raw_type = "object" if isinstance(node.get("properties"), dict) else "string"
  out["type"] = raw_type
  if isinstance(node.get("enum"), list) and node["enum"]:
    enums = [e for e in node["enum"] if isinstance(e, (str, int, float, bool))]
    if enums:
      out["enum"] = enums[:64]
  if raw_type == "array":
    items = node.get("items")
    out["items"] = _sanitize_schema_node(items, depth + 1) if isinstance(items, dict) else {"type": "string"}
  elif raw_type == "object":
    raw_props = node.get("properties")
    if isinstance(raw_props, dict):
      props: dict[str, Any] = {}
      for k, v in raw_props.items():
        if isinstance(k, str) and k:
          props[k] = _sanitize_schema_node(v, depth + 1)
      out["properties"] = props
      raw_req = node.get("required")
      if isinstance(raw_req, list):
        req = [r for r in raw_req if isinstance(r, str) and r in props]
        if req:
          out["required"] = req
  return out


def _mcp_tool_spec(tool: dict[str, Any]) -> dict[str, Any] | None:
  name = str(tool.get("name") or "")
  if not name or name in BUILTIN_TOOL_NAMES or not _MCP_NAME_RE.match(name):
    return None
  desc = " ".join(str(tool.get("description") or f"MCP tool {name}").split())[:512]
  raw_schema = tool.get("inputSchema")
  sanitized = _sanitize_schema_node(raw_schema if isinstance(raw_schema, dict) else {"type": "object", "properties": {}})
  if sanitized.get("type") != "object":
    sanitized = {"type": "object", "properties": {}}
  sanitized.setdefault("properties", {})
  sanitized.setdefault("required", [])
  return {"type": "function", "function": {"name": name, "description": desc, "parameters": sanitized}}


STATUS_SCRIPT = r'''
import os, sys, zipfile, subprocess, json, re
hints = json.loads(sys.argv[1])
roots = [os.path.realpath(r) for r in sys.argv[2:] if os.path.isdir(r)]
seen = []

def _split_step_args(s):
    args, cur, depth, in_str = [], [], 0, False
    i, n = 0, len(s)
    while i < n:
        ch = s[i]
        if in_str:
            cur.append(ch)
            if ch == "'":
                if i + 1 < n and s[i + 1] == "'":
                    cur.append("'")
                    i += 2
                    continue
                in_str = False
        else:
            if ch == "'":
                in_str = True
                cur.append(ch)
            elif ch == "(":
                depth += 1
                cur.append(ch)
            elif ch == ")":
                depth = max(0, depth - 1)
                cur.append(ch)
            elif ch == "," and depth == 0:
                args.append("".join(cur).strip())
                cur = []
            else:
                cur.append(ch)
        i += 1
    if cur or args:
        args.append("".join(cur).strip())
    return args

def _strip_step_strings(s):
    out, in_str, i, n = [], False, 0, len(s)
    while i < n:
        ch = s[i]
        if in_str:
            if ch == "'":
                if i + 1 < n and s[i + 1] == "'":
                    i += 2
                    continue
                in_str = False
        else:
            if ch == "'":
                in_str = True
            else:
                out.append(ch)
        i += 1
    return "".join(out)

def _split_step_stmts(data_body):
    stmts, cur, in_str = [], [], False
    i, n = 0, len(data_body)
    while i < n:
        ch = data_body[i]
        if in_str:
            cur.append(ch)
            if ch == "'":
                if i + 1 < n and data_body[i + 1] == "'":
                    cur.append("'")
                    i += 2
                    continue
                in_str = False
        else:
            if ch == "'":
                in_str = True
                cur.append(ch)
            elif ch == ";":
                stmt = "".join(cur).strip()
                if stmt:
                    stmts.append(stmt)
                cur = []
            else:
                cur.append(ch)
        i += 1
    return stmts

def _median(vals):
    s = sorted(vals)
    m = len(s)
    return s[m // 2] if m % 2 else 0.5 * (s[m // 2 - 1] + s[m // 2])

def _parse_float(tok):
    try:
        return float(tok)
    except Exception:
        return None

def _check_ifc(p, size):
    diags = []
    header_ok = b"ISO-10303-21" in open(p, "rb").read(200)
    summary = "ifc header: " + ("ok" if header_ok else "BAD")
    if not header_ok:
        diags.append("IFC STEP ERROR: missing ISO-10303-21 header in " + p)
        return summary, diags
    if size <= 30_000_000:
        text = open(p, "r", errors="replace").read()
        m_data = re.search(r"\bDATA\s*;(.*?)\bENDSEC\s*;", text, re.S | re.I)
        if not m_data:
            diags.append("IFC STEP ERROR: missing DATA; ... ENDSEC; section in " + p)
        else:
            stmts = _split_step_stmts(m_data.group(1))
            ent_re = re.compile(r"^#(\d+)\s*=\s*([A-Za-z0-9_]+)\s*\((.*)\)\s*$", re.S)
            entities = {}
            for st in stmts:
                m = ent_re.match(st)
                if m:
                    entities[m.group(1)] = (m.group(2).upper(), m.group(3))
            defined_ids = set(entities.keys())
            bare_errs = []
            dangling = []
            ref_list_pos = {
                "IFCSHAPEREPRESENTATION": (3,),
                "IFCPRODUCTDEFINITIONSHAPE": (2,),
                "IFCPOLYLOOP": (0,),
                "IFCPOLYLINE": (0,),
            }
            single_ref_pos = {
                "IFCSHAPEREPRESENTATION": (0,),
                "IFCLOCALPLACEMENT": (0, 1),
                "IFCAXIS2PLACEMENT3D": (0, 1, 2),
                "IFCAXIS2PLACEMENT2D": (0, 1),
                "IFCEXTRUDEDAREASOLID": (0, 1, 2),
            }
            unit = None
            has_building = False
            points3d = {}
            axis3d_loc = {}
            local_placements = []
            elem_dims = []
            for eid, (etype, args_str) in entities.items():
                if etype in ("IFCBUILDING", "IFCBUILDINGSTOREY"):
                    has_building = True
                args = _split_step_args(args_str)
                # Bare integer checks in entity-reference list positions
                if etype in ref_list_pos:
                    for idx in ref_list_pos[etype]:
                        if idx < len(args) and args[idx].startswith("(") and args[idx].endswith(")"):
                            for item in _split_step_args(args[idx][1:-1]):
                                if re.match(r"^\d+$", item):
                                    bare_errs.append("#%s %s arg[%d]=(%s) instead of (#%s)" % (eid, etype, idx, item, item))
                if etype.startswith("IFCREL"):
                    for idx, a in enumerate(args):
                        if a.startswith("(") and a.endswith(")"):
                            for item in _split_step_args(a[1:-1]):
                                if re.match(r"^\d+$", item):
                                    bare_errs.append("#%s %s arg[%d]=(%s) instead of (#%s)" % (eid, etype, idx, item, item))
                if etype in single_ref_pos:
                    for idx in single_ref_pos[etype]:
                        if idx < len(args) and re.match(r"^\d+$", args[idx]):
                            bare_errs.append("#%s %s arg[%d]=%s instead of #%s" % (eid, etype, idx, args[idx], args[idx]))
                # Dangling #id references
                for ref in re.findall(r"#(\d+)", _strip_step_strings(args_str)):
                    if ref not in defined_ids:
                        dangling.append("#%s referenced by #%s=%s" % (ref, eid, etype))
                # Unit & geometry extraction
                if etype == "IFCSIUNIT" and len(args) >= 4 and args[1].upper() == ".LENGTHUNIT." and args[3].upper() == ".METRE.":
                    pref = args[2].upper()
                    if pref == ".MILLI.":
                        unit = "mm"
                    elif pref == ".CENTI.":
                        unit = "cm"
                    elif pref == "$":
                        unit = "m"
                elif etype == "IFCCARTESIANPOINT" and len(args) >= 1 and args[0].startswith("(") and args[0].endswith(")"):
                    coords = [_parse_float(c) for c in _split_step_args(args[0][1:-1])]
                    if len(coords) >= 3 and all(c is not None for c in coords[:3]):
                        points3d[eid] = (coords[0], coords[1], coords[2])
                elif etype == "IFCAXIS2PLACEMENT3D" and len(args) >= 1 and args[0].startswith("#"):
                    axis3d_loc[eid] = args[0][1:]
                elif etype == "IFCLOCALPLACEMENT" and len(args) >= 2 and args[1].startswith("#"):
                    local_placements.append(args[1][1:])
                elif etype == "IFCRECTANGLEPROFILEDEF" and len(args) >= 5:
                    for tok in args[-2:]:
                        v = _parse_float(tok)
                        if v is not None and v > 0:
                            elem_dims.append(v)
                elif etype == "IFCCIRCLEPROFILEDEF" and len(args) >= 4:
                    v = _parse_float(args[-1])
                    if v is not None and v > 0:
                        elem_dims.append(2.0 * v)
                elif etype == "IFCEXTRUDEDAREASOLID" and len(args) >= 4:
                    v = _parse_float(args[3])
                    if v is not None and v > 0:
                        elem_dims.append(v)
                elif etype == "IFCBOUNDINGBOX" and len(args) >= 4:
                    for tok in args[1:4]:
                        v = _parse_float(tok)
                        if v is not None and v > 0:
                            elem_dims.append(v)
            summary += "  step_entities=%d" % len(entities)
            if unit:
                summary += "  length_unit=%s" % unit
            if bare_errs:
                diags.append("IFC STEP ERROR: %d bare integer(s) instead of #id reference(s) (e.g. %s)" % (len(bare_errs), "; ".join(bare_errs[:5])))
            if dangling:
                diags.append("IFC STEP ERROR: %d dangling #id reference(s) (e.g. %s)" % (len(dangling), "; ".join(dangling[:5])))
            placement_mags = []
            for ax_id in local_placements:
                pt_id = axis3d_loc.get(ax_id)
                if pt_id and pt_id in points3d:
                    x, y, z = points3d[pt_id]
                    mag = max(abs(x), abs(y), abs(z))
                    if mag > 1e-9:
                        placement_mags.append(mag)
            if unit == "mm" and placement_mags and elem_dims:
                p_med, p_max = _median(placement_mags), max(placement_mags)
                d_med, d_max = _median(elem_dims), max(elem_dims)
                if (d_max > 400 or d_med > 150) and p_med < 80 and p_max < 250 and (d_max / max(p_med, 1e-6) > 15 or d_med / max(p_med, 1e-6) > 15):
                    diags.append(
                        "UNIT SCALE WARNING: declared unit is mm, element sizes are ~%.1f..%.1f (looks like mm) "
                        "but placement coordinates are ~%.2f..%.2f (looks like meters — >15x scale mismatch!)"
                        % (d_med, d_max, p_med, p_max)
                    )
                elif p_max > 5000 and p_med > 500 and d_max < 50 and (p_med / max(d_med, 1e-6) > 20):
                    diags.append(
                        "UNIT SCALE WARNING: declared unit is mm, placement coordinates are ~%.1f..%.1f (looks like mm) "
                        "but element sizes are ~%.2f..%.2f (looks like meters — >20x scale mismatch!)"
                        % (p_med, p_max, d_med, d_max)
                    )
                elif has_building and p_max < 200 and d_max < 100:
                    diags.append(
                        "UNIT SCALE WARNING: declared unit is mm for a building model, but all placement coordinates "
                        "(max %.2f) and element dimensions (max %.2f) look like meters!"
                        % (p_max, d_max)
                    )
            elif unit == "m" and placement_mags and elem_dims:
                p_med, p_max = _median(placement_mags), max(placement_mags)
                d_med, d_max = _median(elem_dims), max(elem_dims)
                if (d_max > 400 or d_med > 150) and p_med < 80 and p_max < 250 and (d_max / max(p_med, 1e-6) > 15):
                    diags.append(
                        "UNIT SCALE WARNING: declared unit is m, placement coordinates are ~%.2f..%.2f (looks like m) "
                        "but element sizes are ~%.1f..%.1f (looks like mm — >15x scale mismatch!)"
                        % (p_med, p_max, d_med, d_max)
                    )
                elif p_max > 5000 and p_med > 500 and d_max < 50 and (p_med / max(d_med, 1e-6) > 20):
                    diags.append(
                        "UNIT SCALE WARNING: declared unit is m, element sizes are ~%.2f..%.2f (looks like m) "
                        "but placement coordinates are ~%.1f..%.1f (looks like mm — >20x scale mismatch!)"
                        % (d_med, d_max, p_med, p_max)
                    )
            # General-purpose IfcBuilding 2D/3D AABB overlap check
            def _ent_args(eid_ref):
                if not eid_ref or not eid_ref.startswith("#"):
                    return None, []
                rec = entities.get(eid_ref[1:])
                if not rec:
                    return None, []
                return rec[0], _split_step_args(rec[1])

            def _parse_tuple_floats(tok):
                if not tok or not (tok.startswith("(") and tok.endswith(")")):
                    return None
                vals = [_parse_float(c) for c in _split_step_args(tok[1:-1])]
                return vals if vals and all(v is not None for v in vals) else None

            def _axis2_xy(ax_ref):
                at, aa = _ent_args(ax_ref)
                ox, oy, oz, ux, uy = 0.0, 0.0, 0.0, 1.0, 0.0
                if at in ("IFCAXIS2PLACEMENT3D", "IFCAXIS2PLACEMENT2D") and aa:
                    pt_t, pt_a = _ent_args(aa[0])
                    if pt_t == "IFCCARTESIANPOINT" and pt_a:
                        c = _parse_tuple_floats(pt_a[0])
                        if c:
                            ox = c[0]
                            oy = c[1] if len(c) > 1 else 0.0
                            oz = c[2] if len(c) > 2 else 0.0
                    ref_idx = 2 if at == "IFCAXIS2PLACEMENT3D" else 1
                    if len(aa) > ref_idx and aa[ref_idx].startswith("#"):
                        dt, da = _ent_args(aa[ref_idx])
                        if dt == "IFCDIRECTION" and da:
                            d = _parse_tuple_floats(da[0])
                            if d and len(d) >= 2:
                                norm = (d[0] * d[0] + d[1] * d[1]) ** 0.5
                                if norm > 1e-9:
                                    ux, uy = d[0] / norm, d[1] / norm
                return ox, oy, oz, ux, uy

            def _apply_xy(pts, ox, oy, ux, uy):
                vx, vy = -uy, ux
                return [(ox + x * ux + y * vx, oy + x * uy + y * vy) for x, y in pts]

            def _placement_chain(lp_ref):
                chain = []
                cur = lp_ref
                for _ in range(10):
                    lt, la = _ent_args(cur)
                    if lt != "IFCLOCALPLACEMENT" or len(la) < 2:
                        break
                    chain.append(_axis2_xy(la[1]))
                    cur = la[0]
                return chain

            def _profile_pts_2d(prof_ref):
                pt, pa = _ent_args(prof_ref)
                if pt == "IFCARBITRARYCLOSEDPROFILEDEF" and len(pa) >= 3:
                    ct, ca = _ent_args(pa[2])
                    if ct == "IFCINDEXEDPOLYCURVE" and ca:
                        lt, la = _ent_args(ca[0])
                        if lt in ("IFCCARTESIANPOINTLIST2D", "IFCCARTESIANPOINTLIST3D") and la:
                            raw = la[0]
                            if raw.startswith("(") and raw.endswith(")"):
                                pts = []
                                for item in _split_step_args(raw[1:-1]):
                                    c = _parse_tuple_floats(item)
                                    if c and len(c) >= 2:
                                        pts.append((c[0], c[1]))
                                return pts
                    elif ct == "IFCPOLYLINE" and ca and ca[0].startswith("(") and ca[0].endswith(")"):
                        pts = []
                        for pref in _split_step_args(ca[0][1:-1]):
                            ptt, pta = _ent_args(pref)
                            if ptt == "IFCCARTESIANPOINT" and pta:
                                c = _parse_tuple_floats(pta[0])
                                if c and len(c) >= 2:
                                    pts.append((c[0], c[1]))
                        return pts
                elif pt == "IFCRECTANGLEPROFILEDEF" and len(pa) >= 5:
                    xd, yd = _parse_float(pa[3]), _parse_float(pa[4])
                    if xd and yd and xd > 0 and yd > 0:
                        hx, hy = 0.5 * xd, 0.5 * yd
                        pts = [(-hx, -hy), (hx, -hy), (hx, hy), (-hx, hy)]
                        if pa[2].startswith("#"):
                            ox, oy, _, ux, uy = _axis2_xy(pa[2])
                            pts = _apply_xy(pts, ox, oy, ux, uy)
                        return pts
                elif pt == "IFCCIRCLEPROFILEDEF" and len(pa) >= 4:
                    r = _parse_float(pa[3])
                    if r and r > 0:
                        pts = [(-r, -r), (r, -r), (r, r), (-r, r)]
                        if pa[2].startswith("#"):
                            ox, oy, _, ux, uy = _axis2_xy(pa[2])
                            pts = _apply_xy(pts, ox, oy, ux, uy)
                        return pts
                return []

            bldg_boxes = []
            for eid, (etype, args_str) in entities.items():
                if etype != "IFCBUILDING":
                    continue
                ba = _split_step_args(args_str)
                if len(ba) < 7 or not ba[6].startswith("#"):
                    continue
                bname = ba[2].strip().strip("'") if len(ba) > 2 and ba[2] != "$" else ("#" + eid)
                chain = _placement_chain(ba[5]) if ba[5].startswith("#") else []
                pds_t, pds_a = _ent_args(ba[6])
                if pds_t != "IFCPRODUCTDEFINITIONSHAPE" or len(pds_a) < 3:
                    continue
                reps_tok = pds_a[2]
                if not (reps_tok.startswith("(") and reps_tok.endswith(")")):
                    continue
                all_pts = []
                z_lo, z_hi = None, None
                for rref in _split_step_args(reps_tok[1:-1]):
                    rt, ra = _ent_args(rref)
                    if rt != "IFCSHAPEREPRESENTATION" or len(ra) < 4:
                        continue
                    items_tok = ra[3]
                    if not (items_tok.startswith("(") and items_tok.endswith(")")):
                        continue
                    for iref in _split_step_args(items_tok[1:-1]):
                        it, ia = _ent_args(iref)
                        if it == "IFCEXTRUDEDAREASOLID" and len(ia) >= 4:
                            pts = _profile_pts_2d(ia[0])
                            if not pts:
                                continue
                            ox, oy, oz, ux, uy = _axis2_xy(ia[1]) if ia[1].startswith("#") else (0.0, 0.0, 0.0, 1.0, 0.0)
                            pts = _apply_xy(pts, ox, oy, ux, uy)
                            depth = _parse_float(ia[3]) or 0.0
                            z0, z1 = min(oz, oz + depth), max(oz, oz + depth)
                            for cox, coy, coz, cux, cuy in chain:
                                pts = _apply_xy(pts, cox, coy, cux, cuy)
                                z0 += coz
                                z1 += coz
                            all_pts.extend(pts)
                            z_lo = z0 if z_lo is None else min(z_lo, z0)
                            z_hi = z1 if z_hi is None else max(z_hi, z1)
                if len(all_pts) >= 3:
                    xs = [p0[0] for p0 in all_pts]
                    ys = [p0[1] for p0 in all_pts]
                    bldg_boxes.append((bname, min(xs), min(ys), max(xs), max(ys), z_lo, z_hi))
            if len(bldg_boxes) >= 2:
                eps = 1.0 if unit == "mm" else 1e-3
                overlaps = []
                for i_b in range(len(bldg_boxes)):
                    na, ax0, ay0, ax1, ay1, az0, az1 = bldg_boxes[i_b]
                    for j_b in range(i_b + 1, len(bldg_boxes)):
                        nb, bx0, by0, bx1, by1, bz0, bz1 = bldg_boxes[j_b]
                        ox = min(ax1, bx1) - max(ax0, bx0)
                        oy = min(ay1, by1) - max(ay0, by0)
                        if ox > eps and oy > eps:
                            overlaps.append("%s vs %s (dx=%.2f, dy=%.2f)" % (na, nb, ox, oy))
                if overlaps:
                    diags.append(
                        "IFC OVERLAP WARNING: %d pair(s) of IfcBuilding footprints overlap (%s)"
                        % (len(overlaps), "; ".join(overlaps[:5]))
                    )
    try:
        import ifcopenshell
        try:
            m = ifcopenshell.open(p)
            n_ent = len(list(m))
            n_prod = len(m.by_type("IfcProduct"))
            summary += "  ifcopenshell: schema=%s entities=%d products=%d" % (m.schema, n_ent, n_prod)
            try:
                import ifcopenshell.validate as _iv
                logger = _iv.json_logger()
                _iv.validate(m, logger)
                stmts = getattr(logger, "statements", None) or []
                if stmts:
                    sample = [str(s.get("message") if isinstance(s, dict) else s)[:160] for s in stmts[:5]]
                    diags.append("IFC VALIDATE ERROR: %d schema error(s): %s" % (len(stmts), " | ".join(sample)))
                else:
                    summary += " validate=ok"
            except Exception as ve:
                summary += " validate_skip=%s" % type(ve).__name__
        except Exception as oe:
            diags.append("IFC OPEN ERROR: %s: %s" % (type(oe).__name__, oe))
    except ImportError:
        pass
    return summary, diags

def show(p):
    if p in seen or not os.path.exists(p):
        return
    seen.append(p)
    st = os.stat(p)
    info = "%s  %d bytes" % (p, st.st_size)
    extra_lines = []
    low = p.lower()
    try:
        if low.endswith((".zip", ".docx", ".xlsx", ".pptx")):
            z = zipfile.ZipFile(p)
            bad = z.testzip()
            info += "  archive: " + ("CORRUPT " + str(bad) if bad else "ok")
            if low.endswith(".zip"):
                info += " contents=" + ",".join(z.namelist()[:40])
        elif low.endswith(".py"):
            rr = subprocess.run([sys.executable, "-m", "py_compile", p], capture_output=True, text=True)
            info += "  py_compile: " + ("ok" if rr.returncode == 0 else "FAIL " + rr.stderr[-300:])
        elif low.endswith(".pdf"):
            info += "  pdf header: " + ("ok" if open(p, "rb").read(5) == b"%PDF-" else "BAD")
        elif low.endswith(".ifc"):
            ifc_sum, ifc_diags = _check_ifc(p, st.st_size)
            info += "  " + ifc_sum
            extra_lines.extend(ifc_diags)
    except Exception as e:
        info += "  check error: %s: %s" % (type(e).__name__, e)
    if st.st_size == 0:
        info += "  EMPTY"
    print(info)
    for dl in extra_lines:
        print("  " + dl)
for h in hints:
    cands = [h] if h.startswith("/") else [os.path.join(r, h) for r in roots] + [os.path.join(r, "output", h) for r in roots]
    hit = False
    for c in cands:
        if os.path.exists(c):
            show(c)
            hit = True
    if not hit:
        base = os.path.basename(h)
        found = []
        for r in roots:
            for d, dirs, files in os.walk(r):
                if base in files:
                    found.append(os.path.join(d, base))
        if found:
            for f in found[:5]:
                show(f)
        else:
            print("MISSING: " + h)
for r in roots:
    for d, dirs, files in os.walk(r):
        if os.path.basename(d).lower() in ("output", "outputs", "deliverables", "submission"):
            for f in sorted(files):
                show(os.path.join(d, f))
for f in sorted(os.listdir(roots[0])) if roots else []:
    p = os.path.join(roots[0], f)
    if os.path.isfile(p) and f.lower().endswith((".docx", ".xlsx", ".pdf", ".zip", ".ifc", ".md", ".csv")) and p not in seen:
        pass
if not seen:
    print("(no deliverable files found yet)")
'''


async def deliverable_status(session: Session, rc: Recon) -> str:
  wd = session.workdir
  roots = [wd] + [p for p in ("/filesystem", "/app") if p != wd]
  cmd = (
      "python3 -c " + shlex.quote(STATUS_SCRIPT) + " " + shlex.quote(json.dumps(rc.hints))
      + " " + " ".join(shlex.quote(x) for x in roots)
  )
  res = await session.exec(cmd + " 2>&1", timeout_sec=120)
  return clip(str(res.get("output") or ""), 8000)


async def delivery_report(session: Session, rc: Recon) -> tuple[str, list[str]]:
  """Compare current candidate files with the recon baseline; add package-hygiene checks."""
  current = await snapshot(session, rc.hints)
  delivered = real_deliveries(rc.baseline, current)
  lines = []
  if delivered:
    lines.append("New or modified real deliverable files since recon: " + ", ".join(delivered[:30]))
  else:
    lines.append("NO new or modified real deliverable file since recon (shipped stubs/placeholders do not count).")
  unchanged_stubs = [
      p for p, i in sorted(rc.baseline.items())
      if i.get("stub") and p in current and current[p].get("h") == i.get("h")
  ]
  if unchanged_stubs:
    lines.append("Still unchanged shipped stubs/placeholders: " + ", ".join(unchanged_stubs[:20]))
  targets = list(delivered)
  for p, i in current.items():
    if i.get("loc") and p not in targets and not i.get("stub"):
      targets.append(p)
  wd = session.workdir
  roots = [wd] + [p for p in ("/filesystem", "/app") if p != wd]
  cmd = (
      "python3 -c " + shlex.quote(HYGIENE_SCRIPT) + " " + shlex.quote(json.dumps(targets[:80]))
      + " " + " ".join(shlex.quote(x) for x in roots)
  )
  try:
    res = await session.exec(cmd + " 2>&1", timeout_sec=180)
    lines.append(clip(str(res.get("output") or "").strip(), 4000))
  except Cancelled:
    raise
  except Exception as exc:
    lines.append(f"hygiene check error: {exc}")
  try:
    contract_line = await run_contract_verifier(session)
    if contract_line:
      lines.append(contract_line)
  except Cancelled:
    raise
  except Exception as exc:
    lines.append(f"CONTRACT VERIFICATION ERROR: runner exception: {exc}")
  if delivered:
    cov = await run_coverage_gate(session, delivered)
    if cov:
      lines.append(cov)
  return "\n".join(lines), delivered


async def run_contract_verifier(session: Session) -> str | None:
  """Execute /tmp/ple_verify_all.py if present. Returns None when absent (zero false positives)."""
  path = CONTRACT_VERIFY_PATH
  timeout = max(1, int(CONTRACT_VERIFY_TIMEOUT))
  cmd = (
      f"if [ ! -f {shlex.quote(path)} ]; then "
      "printf '__PLE_NO_CONTRACT__\\n'; "
      f"else python3 {shlex.quote(path)} 2>&1; fi"
  )
  res = await session.exec(cmd, timeout_sec=timeout)
  out = str(res.get("output") or "").strip()
  rc_code = res.get("exit_code")
  if not res.get("timed_out") and rc_code == 0 and out == "__PLE_NO_CONTRACT__":
    return None
  if res.get("timed_out"):
    return f"CONTRACT VERIFICATION ERROR: {path} timed out after {timeout}s" + (f"\n{clip(out, 2000)}" if out else "")
  if rc_code != 0:
    return f"CONTRACT VERIFICATION ERROR: {path} exited {rc_code}" + (f"\n{clip(out, 2000)}" if out else "")
  return f"CONTRACT VERIFICATION PASS: {path} exited 0" + (f"\n{clip(out, 1000)}" if out else "")


MCP_BIND = fn(
    "mcp_bind_tools",
    "Bind additional MCP application tools natively (full schemas, callable directly by name) for the rest of this run. Use it when a needed MCP tool is only reachable via mcp_call. At most 40 MCP tools are bound natively; the least recently used bound tools are evicted if needed.",
    {"names": {"type": "array", "items": {"type": "string"}, "description": "MCP tool names to bind natively"}},
    ["names"],
)
_MCP_TOKEN_RE = re.compile(r"[a-z0-9]+")
_MCP_STOP = frozenset(
    "the a an and or of to in for on with by is are be as at from that this it its into your you all any each "
    "must shall should will can may not no if then than so do does use using used file files".split()
)


def _mcp_tokens(text: str) -> list[str]:
  text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text or "")
  out = []
  for tok in _MCP_TOKEN_RE.findall(text.lower()):
    if len(tok) < 2 or tok in _MCP_STOP:
      continue
    if len(tok) > 4 and tok.endswith("s") and not tok.endswith("ss"):
      tok = tok[:-1]
    out.append(tok)
  return out


def _mcp_param_names(schema: Any, depth: int = 0) -> list[str]:
  names: list[str] = []
  if not isinstance(schema, dict) or depth > 4:
    return names
  props = schema.get("properties")
  if isinstance(props, dict):
    for k, v in props.items():
      names.append(str(k))
      names.extend(_mcp_param_names(v, depth + 1))
  if isinstance(schema.get("items"), dict):
    names.extend(_mcp_param_names(schema["items"], depth + 1))
  return names


def _mcp_relevance_rank(prompt: str, entries: list[tuple[str, dict[str, Any]]]) -> list[str]:
  """Rank MCP tool names by TF-IDF cosine overlap with the task prompt (deterministic; ties keep discovery order)."""
  docs: list[list[str]] = []
  for name, tool in entries:
    docs.append(_mcp_tokens(name) * 3 + _mcp_tokens(str(tool.get("description") or "")) + _mcp_tokens(" ".join(_mcp_param_names(tool.get("inputSchema")))))
  n = len(docs)
  df: dict[str, int] = {}
  for d in docs:
    for t in set(d):
      df[t] = df.get(t, 0) + 1
  idf = {t: math.log((n + 1) / (c + 0.5)) for t, c in df.items()}
  q: dict[str, int] = {}
  for t in _mcp_tokens(prompt):
    q[t] = q.get(t, 0) + 1
  scored = []
  for i, ((name, _), d) in enumerate(zip(entries, docs)):
    tf: dict[str, int] = {}
    for t in d:
      tf[t] = tf.get(t, 0) + 1
    vec = {t: (1 + math.log(c)) * idf.get(t, 0.0) for t, c in tf.items()}
    norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
    score = sum(vec[t] * (1 + math.log(c)) for t, c in q.items() if t in vec) / norm
    scored.append((-score, i, name))
  scored.sort()
  return [name for _, _, name in scored]


class Tools:
  def __init__(self, session: Session, rc: Recon):
    self.s = session
    self.rc = rc
    self.pending_images: list[dict[str, Any]] = []
    self.mcp_native: dict[str, dict[str, Any]] = {}  # eligible name -> spec (projected mode only)
    self.mcp_bound: list[str] = []  # bound native MCP names, bind order
    self.mcp_last_used: dict[str, int] = {}
    self.mcp_tick = 0
    self.mcp_projected = False
    self._init_projection()

  def _init_projection(self) -> None:
    if not self.rc.mcp:
      return
    total_mcp = sum(len(c.tools) for c in self.rc.mcp.values())
    if not total_mcp > MCP_DIRECT_MAX_TOOLS:
      return
    entries: list[tuple[str, dict[str, Any]]] = []
    seen: set[str] = set(BUILTIN_TOOL_NAMES) | {"mcp_bind_tools"}
    for client in self.rc.mcp.values():
      for t in client.tools:
        spec = _mcp_tool_spec(t)
        if spec is None or spec["function"]["name"] in seen:
          continue
        seen.add(spec["function"]["name"])
        self.mcp_native[spec["function"]["name"]] = spec
        entries.append((spec["function"]["name"], t))
    if not entries:
      return
    self.mcp_projected = True
    top_n = max(0, min(MCP_PROJECT_TOP_N, self._native_cap()))
    ranked = _mcp_relevance_rank(str(getattr(self.s, "instruction", "") or ""), entries)
    for name in ranked[:top_n]:
      self._bind_one(name)

  @staticmethod
  def _native_cap() -> int:
    return max(1, min(MCP_NATIVE_CAP, MCP_DIRECT_MAX_TOOLS))

  def _bind_one(self, name: str) -> None:
    self.mcp_tick += 1
    self.mcp_bound.append(name)
    self.mcp_last_used[name] = self.mcp_tick

  def mcp_bind_tools(self, args: dict[str, Any]) -> str:
    if not self.mcp_projected:
      return "error: mcp_bind_tools is only available when the MCP servers expose more than " + str(MCP_DIRECT_MAX_TOOLS) + " tools; otherwise MCP tools are already native or called via mcp_call"
    raw = args.get("names")
    if isinstance(raw, str):
      try:
        parsed = json.loads(raw)
        raw = parsed if isinstance(parsed, list) else [x.strip() for x in raw.split(",")]
      except ValueError:
        raw = [x.strip() for x in raw.split(",")]
    if not isinstance(raw, list):
      return "error: 'names' must be a list of MCP tool names"
    names = [str(x).strip() for x in raw if isinstance(x, (str, int)) and str(x).strip()]
    if not names:
      return "error: 'names' must contain at least one MCP tool name"
    cap = self._native_cap()
    bound, already, unknown, evicted, refused = [], [], [], [], []
    requested = set(names)
    for name in names:
      if name not in self.mcp_native:
        unknown.append(name)
        continue
      if name in self.mcp_bound:
        self.mcp_tick += 1
        self.mcp_last_used[name] = self.mcp_tick
        already.append(name)
        continue
      if len(self.mcp_bound) >= cap:
        victims = [b for b in self.mcp_bound if b not in requested]
        if not victims:
          refused.append(name)
          continue
        victim = min(victims, key=lambda b: (self.mcp_last_used.get(b, 0), self.mcp_bound.index(b)))
        self.mcp_bound.remove(victim)
        self.mcp_last_used.pop(victim, None)
        evicted.append(victim)
      self._bind_one(name)
      bound.append(name)
    parts = [f"bound natively: {bound or 'none'}"]
    if already:
      parts.append(f"already bound: {already}")
    if evicted:
      parts.append(f"evicted (least recently used): {evicted}")
    if refused:
      parts.append(f"not bound (cap {cap} reached): {refused}")
    if unknown:
      parts.append(f"unknown MCP tool names: {unknown} (use mcp_describe / the MCP catalogue for exact names)")
    parts.append(f"currently native MCP tools ({len(self.mcp_bound)}/{cap}): {sorted(self.mcp_bound)}")
    return "; ".join(parts)

  def specs(self, read_only: bool) -> list[dict[str, Any]]:
    tools = list(READ_ONLY_TOOLS if read_only else WORK_TOOLS)
    if self.rc.mcp:
      total_mcp = sum(len(c.tools) for c in self.rc.mcp.values())
      if self.mcp_projected:
        tools += [self.mcp_native[n] for n in sorted(self.mcp_bound)]
        tools += [MCP_CALL, MCP_SCHEMA, MCP_BIND]
      elif 0 < total_mcp <= MCP_DIRECT_MAX_TOOLS:
        seen_names: set[str] = set(BUILTIN_TOOL_NAMES)
        for client in self.rc.mcp.values():
          for t in client.tools:
            spec = _mcp_tool_spec(t)
            if spec is None:
              continue
            tname = spec["function"]["name"]
            if tname in seen_names:
              continue
            seen_names.add(tname)
            tools.append(spec)
        tools += [MCP_CALL, MCP_SCHEMA]
      else:
        tools += [MCP_CALL, MCP_SCHEMA]
    return tools

  async def run(self, name: str, args: dict[str, Any], read_only: bool) -> str:
    try:
      if name == "shell":
        cmd = args.get("command")
        if not isinstance(cmd, str) or not cmd.strip():
          return "error: 'command' must be a non-empty string"
        return await self.shell(cmd, args.get("timeout_sec") if args.get("timeout_sec") is not None else 120)
      if name in ("read_file", "read"):
        p = args.get("path")
        if not isinstance(p, str) or not p.strip():
          return "error: 'path' must be a non-empty string"
        return await self.read(p, args.get("start_line"), args.get("max_lines"))
      if name in ("write_file", "write"):
        if read_only:
          return "error: this phase is read-only; do not write files"
        p = args.get("path")
        if not isinstance(p, str) or not p.strip():
          return "error: 'path' must be a non-empty string"
        return await self.write(p, args.get("content"), bool(args.get("append")))
      if name in ("edit_file", "edit"):
        if read_only:
          return "error: this phase is read-only; do not edit files"
        p = args.get("path")
        if not isinstance(p, str) or not p.strip():
          return "error: 'path' must be a non-empty string"
        return await self.edit(p, args.get("old_string"), args.get("new_string"))
      if name == "view_image":
        p = args.get("path")
        if not isinstance(p, str) or not p.strip():
          return "error: 'path' must be a non-empty string"
        return await self.image(p)
      if name == "mcp_call":
        return await self.mcp_call(args)
      if name == "mcp_describe":
        return self.mcp_describe(args)
      if name == "mcp_bind_tools":
        return self.mcp_bind_tools(args)
      if name == "deliverable_status":
        base = await deliverable_status(self.s, self.rc)
        report, _ = await delivery_report(self.s, self.rc)
        return base + "\n" + report
      if name == "record_finding":
        if read_only:
          return "error: this phase is read-only; findings can be recorded during work/fix phases"
        return await self.record_finding(args)
      for client in self.rc.mcp.values():
        if any(t.get("name") == name for t in client.tools):
          if name in self.mcp_bound:
            self.mcp_tick += 1
            self.mcp_last_used[name] = self.mcp_tick
          return clip(await client.call(name, args), TOOL_RESULT_CHARS)
      return f"error: unknown tool {name}"
    except Cancelled:
      raise
    except Exception as exc:
      return f"error: {type(exc).__name__}: {exc}"

  async def shell(self, command: str, timeout: Any) -> str:
    if not command.strip():
      return "error: empty command"
    try:
      timeout = max(1, min(600, int(timeout)))
    except (TypeError, ValueError):
      timeout = 120
    res = await self.s.exec(command, timeout)
    out = str(res.get("output") or "")
    exit_code = res.get("exit_code")
    oom_killed = (not res.get("timed_out")) and (exit_code in (137, -9))
    flags = []
    if res.get("timed_out"):
      flags.append("timed out")
    if res.get("truncated"):
      flags.append("output truncated by evaluator")
    if oom_killed:
      flags.append("OOM/SIGKILL")
    head = f"exit_code={exit_code}" + (f" ({', '.join(flags)})" if flags else "")
    text = head + "\n" + clip(out, TOOL_RESULT_CHARS)
    if oom_killed:
      text += (
          "\n[OOM KILLED (exit 137): process exceeded the 4 GB RAM container limit — "
          "coarsen meshes, chunk data, or use sparse/out-of-core solvers instead of retrying unchanged]"
      )
    if self.rc.mcp and AUTH_FAIL_RE.search(out) and HTTP_CALL_RE.search(command):
      text += (
          "\n[harness] This HTTP/REST request appears unauthenticated or forbidden. "
          "Use the task's MCP application tools (mcp_call / mcp_describe) for this app instead of raw REST. "
          "Only if the MCP tools cannot do it, look for documented credentials or a client in the project files."
      )
    return text

  async def read(self, path: str, start: Any, max_lines: Any) -> str:
    data, res = await self.s.read_bytes(path)
    if data is None:
      return f"error: cannot read {path}: {res.get('error')}"
    if data[:4] == b"\x89PNG" or data[:3] == b"\xff\xd8\xff":
      return await self.image(path)
    if b"\x00" in data[:4096]:
      return f"{path} is binary ({len(data)} bytes). Use view_image for images, or convert with shell tools (pdftotext, python-docx, openpyxl)."
    lines = data.decode("utf-8", "replace").splitlines()
    try:
      s0 = max(1, int(start)) if start else 1
    except (TypeError, ValueError):
      s0 = 1
    try:
      n = max(0, int(max_lines)) if max_lines else 0
    except (TypeError, ValueError):
      n = 0
    sel = lines[s0 - 1 : (s0 - 1 + n) if n else None]
    return clip("\n".join(sel), TOOL_RESULT_CHARS) + f"\n[{path}: lines {s0}-{s0 + len(sel) - 1} of {len(lines)}]"

  async def record_finding(self, args: dict[str, Any]) -> str:
    finding = args.get("finding")
    if not isinstance(finding, str) or not finding.strip():
      return "error: 'finding' must be a non-empty string"
    kind = str(args.get("kind") or "other").strip().lower()
    if kind not in FINDING_KINDS:
      kind = "other"
    source = args.get("source")
    source = source.strip() if isinstance(source, str) else ""
    entry = {"kind": kind, "finding": " ".join(finding.split())[:600], "source": " ".join(source.split())[:240]}
    res = await self.s.write_bytes(FINDINGS_LEDGER_PATH, (json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8"), True)
    if not res.get("ok"):
      return f"error: could not append to findings ledger: {res.get('error')}"
    data, _ = await self.s.read_bytes(FINDINGS_LEDGER_PATH)
    n = len(parse_ledger(data.decode("utf-8", "replace") if data else ""))
    return f"recorded F{n} [{kind}] in findings ledger ({n} entries). Make sure it is stated explicitly in the deliverable."

  async def write(self, path: str, content: Any, append: bool) -> str:
    if not path:
      return "error: empty path"
    if not isinstance(content, str):
      content = json.dumps(content) if content is not None else ""
    res = await self.s.write_bytes(path, content.encode("utf-8"), append)
    if not res.get("ok"):
      return f"error: write failed: {res.get('error')}"
    return f"wrote {path} ({res.get('size')} bytes)"

  async def edit(self, path: str, old_string: Any, new_string: Any) -> str:
    if not path:
      return "error: empty path"
    if not isinstance(old_string, str) or old_string == "":
      return "error: old_string must be a non-empty string"
    if not isinstance(new_string, str):
      return "error: new_string must be a string"
    data, res = await self.s.read_bytes(path)
    if data is None:
      return f"error: cannot read {path}: {res.get('error') or 'file does not exist'}"
    if b"\x00" in data[:4096]:
      return f"error: {path} is a binary file; edit_file only supports text files"
    text = data.decode("utf-8", "replace")
    count = text.count(old_string)
    if count == 0:
      return f"error: old_string not found in {path}; verify the exact text (including whitespace and indentation) with read_file"
    if count > 1:
      return f"error: old_string appears {count} times in {path}; include more surrounding context so it matches exactly once"
    updated = text.replace(old_string, new_string, 1)
    wres = await self.s.write_bytes(path, updated.encode("utf-8"), False)
    if not wres.get("ok"):
      return f"error: write failed for {path}: {wres.get('error')}"
    return f"edited {path} (replaced 1 occurrence, {wres.get('size')} bytes)"

  async def image(self, path: str) -> str:
    data, res = await self.s.read_bytes(path)
    if data is None:
      return f"error: cannot read {path}: {res.get('error')}"
    if data[:4] == b"\x89PNG":
      mime = "image/png"
    elif data[:3] == b"\xff\xd8\xff":
      mime = "image/jpeg"
    elif data[:4] == b"GIF8":
      mime = "image/gif"
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
      mime = "image/webp"
    else:
      return f"error: {path} is not a supported image; render PDF pages with: pdftoppm -png -r 100 file.pdf /tmp/page"
    note = ""
    if len(data) > IMAGE_MAX_BYTES:
      out = f"/tmp/ple_view_{abs(hash(path)) % 10**8}.jpg"
      script = "import sys\nfrom PIL import Image\nim=Image.open(sys.argv[1]).convert('RGB'); im.thumbnail((2200,2200)); im.save(sys.argv[2], quality=85)"
      rr = await self.s.exec(f"python3 -c {shlex.quote(script)} {shlex.quote(path)} {out} && echo ok", 120)
      if "ok" in str(rr.get("output")):
        d2, _ = await self.s.read_bytes(out)
        if d2:
          data, mime, note = d2, "image/jpeg", " (downscaled)"
    if len(data) > IMAGE_MAX_BYTES:
      return f"error: image {path} is too large ({len(data)} bytes) to view"
    self.pending_images.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{base64.b64encode(data).decode()}"}})
    return f"image {path}{note} attached below ({len(data)} bytes)"

  def _client(self, server: str, tool: str) -> MCP | None:
    if server and server in self.rc.mcp:
      return self.rc.mcp[server]
    for c in self.rc.mcp.values():
      if any(t.get("name") == tool for t in c.tools):
        return c
    if len(self.rc.mcp) == 1:
      return next(iter(self.rc.mcp.values()))
    return None

  async def mcp_call(self, args: dict[str, Any]) -> str:
    raw_tool = args.get("tool")
    if not isinstance(raw_tool, str) or not raw_tool.strip():
      return "error: 'tool' must be a non-empty string"
    tool = raw_tool.strip()
    raw_server = args.get("server")
    server = raw_server.strip() if isinstance(raw_server, str) else ""
    client = self._client(server, tool)
    if client is None:
      return f"error: no MCP server for tool {tool}; servers: {list(self.rc.mcp)}"
    raw_args = args.get("arguments")
    if raw_args is None:
      arguments: dict[str, Any] = {}
    elif isinstance(raw_args, dict):
      arguments = raw_args
    elif isinstance(raw_args, str):
      try:
        parsed = json.loads(raw_args)
      except ValueError as exc:
        return f"error: 'arguments' string is not valid JSON: {exc}"
      if not isinstance(parsed, dict):
        return "error: 'arguments' must be a JSON object"
      arguments = parsed
    else:
      return f"error: 'arguments' must be a JSON object, got {type(raw_args).__name__}"
    return clip(await client.call(tool, arguments), TOOL_RESULT_CHARS)

  def mcp_describe(self, args: dict[str, Any]) -> str:
    tool = str(args.get("tool") or "")
    for c in self.rc.mcp.values():
      for t in c.tools:
        if t.get("name") == tool:
          return clip(json.dumps({"name": tool, "description": t.get("description"), "inputSchema": t.get("inputSchema")}, indent=1), TOOL_RESULT_CHARS)
    return f"error: no MCP tool named {tool}"


AUTH_FAIL_RE = re.compile(r"\b(401|403)\b|unauthenticated|unauthorized|forbidden|invalid credentials|not authenticated", re.I)
HTTP_CALL_RE = re.compile(r"\b(curl|wget|httpie|https?://|requests\.|urllib|httpx|fetch\()", re.I)


KEEP_LINE_RE = re.compile(
    r"deliver|output|submission|/filesystem/|baseline|sha256|stub|constraint|shall|must|required|governing|supersed|MISSING|HYGIENE|IFC STEP ERROR|IFC OPEN ERROR|IFC VALIDATE ERROR|UNIT SCALE WARNING|oracle|validat|hard ",
    re.I,
)
PATH_LINE_RE = re.compile(r"(^|\s)/?[\w.\-]+(/[\w.\-]+)+|\b[\w\-]+\.(zip|docx|xlsx|pptx|pdf|md|txt|csv|json|py|ifc|dxf|eml)\b", re.I)


def preserved_lines(text: str, body: str, limit: int = 1800) -> str:
  """Lines from a dropped tool result that carry deliverable paths, hard constraints or baseline hashes."""
  kept: list[str] = []
  size = 0
  for line in text.splitlines():
    line = line.strip()
    if not line or len(line) > 300 or line in body or line in kept:
      continue
    if KEEP_LINE_RE.search(line) or PATH_LINE_RE.search(line):
      kept.append(line)
      size += len(line) + 1
      if size > limit:
        break
  return ("\n[preserved] " + "\n".join(kept)) if kept else ""


def compact(messages: list[dict[str, Any]], keep_recent: int = 8, cut: int = 700) -> int:
  """Shrink old tool results and drop old images in place. Returns chars removed.

  Lines naming deliverable paths, hard constraints or baseline hashes are preserved."""
  removed = 0
  tool_idx = [i for i, m in enumerate(messages) if m.get("role") == "tool"]
  for i in tool_idx[:-keep_recent] if len(tool_idx) > keep_recent else []:
    c = messages[i].get("content")
    if isinstance(c, str) and len(c) > cut + 200 and not c.startswith("[compacted]"):
      new = "[compacted] " + c[:cut] + f" ... [{len(c) - cut} chars dropped]"
      new += preserved_lines(c[cut:], new)
      removed += len(c) - len(new)
      messages[i]["content"] = new
  img_idx = [i for i, m in enumerate(messages) if m.get("role") == "user" and isinstance(m.get("content"), list)]
  for i in img_idx[:-2] if len(img_idx) > 2 else []:
    blocks = messages[i]["content"]
    if any(isinstance(b, dict) and b.get("type") == "image_url" for b in blocks):
      kept = [b for b in blocks if not (isinstance(b, dict) and b.get("type") == "image_url")]
      removed += sum(len(json.dumps(b)) for b in blocks) - sum(len(json.dumps(b)) for b in kept)
      messages[i]["content"] = kept + [{"type": "text", "text": "[earlier image removed from context; call view_image again if needed]"}]
  return removed


def _compact_aggressive(messages: list[dict[str, Any]]) -> int:
  """Aggressive compaction for context-length-exceeded recovery: shrink tools + drop middle turns safely."""
  removed = compact(messages, keep_recent=2, cut=150)
  if len(messages) <= 8:
    return removed
  head = messages[:2]  # system + initial user task
  # Find a safe tail cut point that does not orphan role=="tool" messages
  tail_start = max(2, len(messages) - 4)
  while tail_start > 2 and messages[tail_start].get("role") == "tool":
    tail_start -= 1
  if tail_start > 2:
    dropped = messages[2:tail_start]
    dropped_chars = size_of(dropped)
    notice = {"role": "user", "content": f"[harness] {len(dropped)} earlier conversation turns were dropped to stay within the model context window. Continue from the current workspace state."}
    messages[2:tail_start] = [notice]
    removed += max(0, dropped_chars - len(notice["content"]))
  return removed


def size_of(messages: list[dict[str, Any]]) -> int:
  return sum(len(m.get("content")) if isinstance(m.get("content"), str) else len(json.dumps(m.get("content"))) for m in messages)


EARLY_DIRECTIVE = (
    "HARNESS DIRECTIVE (early delivery): about {pct}% of the budget is used and no new or modified real "
    "deliverable file has been written yet (unchanged shipped stubs or placeholders do not count). "
    "Stop exploring now. Write a complete, runnable first version of every required deliverable to its exact "
    "required path immediately, then verify it and iterate in place."
)


class DeliveryWatch:
  """Code-enforced early delivery: nudges the worker if nothing real has been delivered by ~28% and ~50% of budget."""

  def __init__(self, session: Session, rc: Recon, total: float | None):
    self.s = session
    self.rc = rc
    self.total = total
    self.sent: set[float] = set()
    self.delivered = False
    self.last_check_step = -10
    self.files: list[str] = []

  def progress(self, steps: int) -> float:
    fracs = [steps / max(1, MAX_STEPS)]
    if self.total:
      fracs.append(self.s.elapsed() / self.total)
    return max(fracs)

  async def refresh(self) -> list[str]:
    current = await snapshot(self.s, self.rc.hints)
    self.files = real_deliveries(self.rc.baseline, current)
    self.delivered = bool(self.files)
    return self.files

  async def check(self, steps: int) -> str:
    if self.delivered or len(self.sent) >= 2:
      return ""
    prog = self.progress(steps)
    due = [share for share in (EARLY_SHARE, SECOND_SHARE) if prog >= share and share not in self.sent]
    if not due or steps - self.last_check_step < 2:
      return ""
    self.last_check_step = steps
    await self.refresh()
    if self.delivered:
      return ""
    share = max(due)
    self.sent.update(due)
    await self.s.log(f"early-delivery directive at {prog:.0%} of budget (threshold {share:.0%}); delivered files: none")
    return EARLY_DIRECTIVE.format(pct=int(prog * 100))


class Agent:
  def __init__(self, session: Session, model: Model, tools: Tools, budget: Budget):
    self.s = session
    self.model = model
    self.tools = tools
    self.budget = budget
    self.steps = 0
    self.last_error: str | None = None

  @staticmethod
  def before(until: float | None, margin: float = 0) -> bool:
    return until is None or time.monotonic() < until - margin

  @staticmethod
  def _parse_call(call: dict[str, Any]) -> tuple[str, dict[str, Any], str | None]:
    name = call["function"]["name"]
    raw = call["function"].get("arguments")
    if raw is None or (isinstance(raw, str) and not raw.strip()):
      return name, {}, None
    if isinstance(raw, dict):
      return name, raw, None
    try:
      args = json.loads(raw)
    except ValueError as exc:
      return name, {}, f"error: malformed tool-call arguments JSON for {name}: {exc}. Re-emit the tool call with valid JSON object arguments."
    if not isinstance(args, dict):
      return name, {}, f"error: malformed tool-call arguments JSON for {name}: expected JSON object, got {type(args).__name__}. Re-emit with a JSON object."
    return name, args, None

  async def _execute_calls(self, calls: list[dict[str, Any]], read_only: bool, label: str) -> list[dict[str, Any]]:
    """Run consecutive read-only calls concurrently (up to PARALLEL_TOOL_MAX_INFLIGHT) while keeping writes serialized and preserving exact tool_call_id order."""
    parsed = [(call, *self._parse_call(call)) for call in calls]
    results: list[dict[str, Any]] = []
    sem = asyncio.Semaphore(max(1, PARALLEL_TOOL_MAX_INFLIGHT))

    async def run_one(call: dict[str, Any], name: str, args: dict[str, Any], err: str | None) -> dict[str, Any]:
      if err is not None:
        res = err
      else:
        async with sem:
          res = await self.tools.run(name, args, read_only)
      await self.s.log(f"{label} step {self.steps}: {name} {json.dumps(args)[:300]} -> {res[:200]!r}")
      self._capture_auto(name, args, res)
      return {"role": "tool", "tool_call_id": call["id"], "content": res or "(no output)"}

    i = 0
    n = len(parsed)
    while i < n:
      call, name, args, err = parsed[i]
      if err is None and name in READ_ONLY_PARALLEL_TOOLS:
        j = i + 1
        while j < n and parsed[j][3] is None and parsed[j][1] in READ_ONLY_PARALLEL_TOOLS:
          j += 1
        if j - i > 1:
          batch = await asyncio.gather(*(run_one(c, nm, ar, er) for c, nm, ar, er in parsed[i:j]))
          results.extend(batch)
        else:
          results.append(await run_one(call, name, args, err))
        i = j
      else:
        res = err if err is not None else await self.tools.run(name, args, read_only)
        await self.s.log(f"{label} step {self.steps}: {name} {json.dumps(args)[:300]} -> {res[:200]!r}")
        self._capture_auto(name, args, res)
        results.append({"role": "tool", "tool_call_id": call["id"], "content": res or "(no output)"})
        i += 1
    return results

  def _capture_auto(self, name: str, args: dict[str, Any], res: Any) -> None:
    """v3.11: deterministic findings capture from a tool result; never alters the tool message."""
    store = getattr(self.tools, "auto_store", None)
    if store is None or not isinstance(res, str) or name in ("record_finding", "deliverable_status"):
      return
    try:
      cmd = name + " " + json.dumps(args or {}, ensure_ascii=False)
      merge_auto_findings(store, extract_auto_findings(res[:AUTO_LEDGER_TEXT_CAP], cmd, getattr(self.tools, "prompt_terms", None)))
    except Exception:
      pass

  async def run(self, messages: list[dict[str, Any]], read_only: bool, until: float | None, label: str, final: bool = False, watch: "DeliveryWatch | None" = None, phase_steps: int | None = None) -> str:
    """Tool loop until the model replies without tool calls, or time/steps run out."""
    specs = self.tools.specs(read_only)
    last_text = ""
    nudges = 0
    warned = False
    last_call_sig = ""
    dup_streak = 0
    self.last_error = None
    phase_start = self.steps
    last_tok_compact_call = self.budget.calls
    while True:
      if self.s.cancelled.is_set():
        raise Cancelled()
      phase_used = self.steps - phase_start
      if not self.before(until, 20) or self.steps >= MAX_STEPS or (phase_steps is not None and phase_used >= phase_steps):
        await self.s.log(f"{label}: stopping loop (time or step limit; phase_steps={phase_used}/{phase_steps})")
        break
      if self.budget.total > TOKEN_CAP * TOKEN_SOFT and label != "wrap":
        await self.s.log(f"{label}: token soft limit reached ({self.budget.total})")
        break
      if label.startswith("work") and WORK_CALL_LIMIT > 0 and self.budget.calls >= WORK_CALL_LIMIT:
        await self.s.log(f"{label}: stopping work at model-call limit ({self.budget.calls}/{WORK_CALL_LIMIT}) to reserve calls for review and fix")
        break
      need_char_compact = size_of(messages) > CONTEXT_CHARS
      need_tok_compact = (
          PROMPT_TOKEN_COMPACT_THRESHOLD > 0
          and self.budget.last_prompt_tokens >= PROMPT_TOKEN_COMPACT_THRESHOLD
          and self.budget.calls > last_tok_compact_call
      )
      if need_char_compact or need_tok_compact:
        removed = compact(messages)
        if removed == 0 and (need_tok_compact or size_of(messages) > CONTEXT_CHARS):
          removed = compact(messages, keep_recent=2, cut=400)
        if need_tok_compact:
          last_tok_compact_call = self.budget.calls
        if removed > 0:
          reason = f"prompt_tokens={self.budget.last_prompt_tokens}" if need_tok_compact else f"chars={size_of(messages)}"
          await self.s.log(f"{label}: proactively compacted context ({reason}), removed {removed} chars")
      if watch is not None and not read_only:
        directive = await watch.check(self.steps)
        if directive:
          messages.append({"role": "user", "content": directive})
      near_time = until is not None and time.monotonic() > until - WRAP_UP_SEC
      near_steps = phase_steps is not None and phase_steps >= 6 and phase_used >= phase_steps - 3
      if not warned and (near_time or near_steps):
        warned = True
        messages.append({"role": "user", "content": "Time or step budget for this phase is nearly up. Make sure every deliverable is written in its final form now, then reply with your summary."})
      try:
        reply = await self.model.chat(messages, specs, until)
      except ModelError as exc:
        if exc.context_full:
          removed1 = compact(messages, keep_recent=4, cut=300)
          await self.s.log(f"{label}: context full; compacted {removed1} chars and retrying")
          try:
            reply = await self.model.chat(messages, specs, until)
          except ModelError as exc2:
            if exc2.context_full:
              removed2 = _compact_aggressive(messages)
              await self.s.log(f"{label}: context still full; aggressive compaction removed {removed2} chars and retrying")
              try:
                reply = await self.model.chat(messages, specs, until)
              except ModelError as exc3:
                self.last_error = str(exc3)
                await self.s.log(f"{label}: model failed after aggressive compaction: {exc3}")
                break
            else:
              self.last_error = str(exc2)
              await self.s.log(f"{label}: model failed: {exc2}")
              break
        else:
          self.last_error = str(exc)
          await self.s.log(f"{label}: model failed: {exc}")
          break
      self.steps += 1
      text = reply["content"] or ""
      calls = reply["tool_calls"]
      assistant: dict[str, Any] = {"role": "assistant", "content": text}
      if calls:
        assistant["tool_calls"] = calls
      if reply.get("extra_content") is not None:
        assistant["extra_content"] = reply["extra_content"]
      if reply.get("provider_specific_fields") is not None:
        assistant["provider_specific_fields"] = reply["provider_specific_fields"]
      if reply.get("thought_signature") is not None:
        assistant["thought_signature"] = reply["thought_signature"]
      messages.append(assistant)
      if text.strip():
        last_text = text.strip()
        if final:
          self.s.final_message = last_text
      if not calls:
        if reply.get("finish") == "length" and nudges < 3:
          nudges += 1
          messages.append({"role": "user", "content": "Your reply was cut off. Continue, using tools if needed."})
          continue
        if not text.strip() and nudges < 3:
          nudges += 1
          messages.append({"role": "user", "content": "Please continue with the task, or reply with your summary if it is complete."})
          continue
        return last_text
      call_sig = json.dumps(
          [(c.get("function", {}).get("name"), c.get("function", {}).get("arguments")) for c in calls],
          sort_keys=True,
      )
      if call_sig == last_call_sig:
        dup_streak += 1
      else:
        last_call_sig = call_sig
        dup_streak = 1
      self.tools.pending_images = []
      tool_msgs = await self._execute_calls(calls, read_only, label)
      if dup_streak >= 3 and tool_msgs:
        tool_msgs[-1]["content"] += (
            f"\n[harness] Loop detected: you repeated the exact same tool call(s) {dup_streak} times in a row. "
            "Do NOT repeat identical calls again; change your approach, write your deliverables, or finish and summarize."
        )
        await self.s.log(f"{label}: loop detected (identical tool-call streak={dup_streak})")
      messages.extend(tool_msgs)
      if getattr(self.tools, "mcp_projected", False):
        specs = self.tools.specs(read_only)
      if self.tools.pending_images:
        messages.append({"role": "user", "content": [{"type": "text", "text": "Requested image(s):"}] + self.tools.pending_images})
        self.tools.pending_images = []
      if dup_streak >= 5:
        await self.s.log(f"{label}: breaking loop after {dup_streak} identical consecutive tool-call turns")
        break
    # Phase ended by time/budget: ask for a summary without tools if there is still a little time.
    hard_end = None if until is None else until + WRAP_UP_SEC
    if self.last_error is None and self.before(hard_end, 30) and not self.s.cancelled.is_set():
      messages.append({"role": "user", "content": "Stop using tools and reply with your summary of the current state and deliverables."})
      try:
        reply = await self.model.chat(messages, None, hard_end)
        if reply["content"].strip():
          last_text = reply["content"].strip()
          messages.append({"role": "assistant", "content": last_text})
          if final:
            self.s.final_message = last_text
      except (ModelError, Cancelled):
        pass
    return last_text


def context_block(session: Session, rc: Recon) -> str:
  parts = [
      f"Working directory: {session.workdir}",
      "## Project file index (size in bytes, path)\n" + rc.index,
      "## Available tools in the container\n" + rc.tools,
  ]
  reqs = getattr(rc, "requirements", None)
  if reqs:
    parts.append(
        "## Requirements checklist extracted from the task prompt (also in " + REQUIREMENTS_PATH + ")\n"
        + format_requirements(reqs)
        + "\nEvery item must be explicitly addressed in the deliverable file (each question answered with an explicit conclusion, each element present, each threshold compared with a compliance verdict)."
        + "\nINTERNAL USE ONLY: this checklist (and the findings ledger) is a harness aid. Never copy the checklist, its R1..Rn item ids, or a 'requirement register' of it into the deliverable; address each item in the deliverable's own natural structure and wording."
    )
  if rc.hints:
    parts.append("## File names in the instruction that look like deliverables (verify against the instruction)\n" + "\n".join(rc.hints))
  if rc.validators:
    parts.append(
        "## Task-provided validator / verifier / oracle scripts discovered in the workspace\n"
        + "\n".join(f"- {v}" for v in rc.validators)
        + "\nMANDATORY: If the workspace ships a validator, verifier, or oracle client, you MUST inspect and run it against your final deliverable and resolve every failure it reports before finishing."
    )
  if rc.baseline_summary:
    parts.append("## Baseline of existing candidate deliverable files at start (sha256 prefix, size, path)\n" + rc.baseline_summary)
  if rc.mcp_catalog:
    total_mcp = sum(len(c.tools) for c in rc.mcp.values())
    if 0 < total_mcp <= MCP_DIRECT_MAX_TOOLS:
      mcp_hint = "\nCall them directly as tools (or with mcp_call); use mcp_describe for a tool's full schema."
    else:
      mcp_hint = (
          "\nThe most task-relevant of these tools are exposed directly as native tools (full schemas); call them directly. "
          "Any other tool can be called with mcp_call (use mcp_describe for its full schema), or bound natively for the rest of the run with mcp_bind_tools(names=[...])."
      )
    parts.append("## Task application tools (MCP)\n" + rc.mcp_catalog + mcp_hint)
  left = session.time_left()
  if left is not None:
    parts.append(f"Time limit for this task: about {int(left // 60)} minutes remaining.")
  return "\n\n".join(parts)


def _postfix_failure_summary(label: str, status: str) -> str:
  """Explicitly surface contract-verification and deterministic hygiene failures after Fix."""
  hits = [tok for tok in DET_ERROR_TOKENS if tok in status]
  lines = [ln.strip() for ln in status.splitlines() if "CONTRACT VERIFICATION ERROR" in ln or any(tok in ln for tok in DET_ERROR_TOKENS)]
  if not hits:
    return f"{label}: PASS (no CONTRACT VERIFICATION ERROR or deterministic error tokens)"
  detail = " | ".join(dict.fromkeys(lines))
  return f"{label}: FAILURE surfaced: tokens={hits}; " + clip(detail, 1500)



# ---------------------------------------------------------------------------
# v3.10: findings ledger, requirement checklist, pre-finalization coverage gate
# ---------------------------------------------------------------------------
FINDINGS_LEDGER_PATH = "/tmp/ple_findings_ledger.jsonl"
REQUIREMENTS_PATH = "/tmp/ple_requirements_checklist.json"
COVERAGE_REPORT_PATH = "/tmp/ple_coverage_report.txt"
FINDING_KINDS = ("number", "discrepancy", "compliance", "conclusion", "requirement", "other")
LEDGER_MAX_ENTRIES = 80
LEDGER_MAX_CHARS = 7000

RECORD_FINDING = fn(
    "record_finding",
    "Append one key finding to the run's findings ledger (/tmp/ple_findings_ledger.jsonl, outside the deliverables). "
    "Call it as soon as you establish a key computed or read value, a discrepancy between sources, a compliance result "
    "against a stated threshold, or a conclusion on a question the task asks. The ledger survives context compaction and "
    "is checked against the deliverable before issue. Append-only: to correct an entry, append a corrected one.",
    {
        "kind": {"type": "string", "enum": list(FINDING_KINDS), "description": "Type of finding"},
        "finding": {"type": "string", "description": "The finding as it should appear in the deliverable: value(s) with units, the discrepancy, the compliance verdict, or the conclusion"},
        "source": {"type": "string", "description": "Where it comes from: document/sheet/table/clause or the computation"},
    },
    ["kind", "finding"],
)
WORK_TOOLS.append(RECORD_FINDING)

_REQ_STOP = frozenset(
    "the a an and or of to in for on with by is are be as at from that this it its into your you all any each must shall "
    "should will can may not no if then than so do does use using used file files what which who whom whose where when why "
    "how whether tell me my our we us i it they them their there here about also please put save make sure every one".split()
)
_INTERROGATIVE_RE = re.compile(r"^(?:whether|what|which|who|whom|whose|where|when|why|how|if)\b", re.I)
_CLAUSE_SPLIT_RE = re.compile(r"(?<=[.?!;])\s+|\n+|,\s+(?:and\s+|or\s+)?(?=(?:whether|what|which|where|when|why|how)\b)|\s+and\s+(?=(?:whether|what|which|where|when|why|how)\b)", re.I)
_DOC_FORM_RE = re.compile(r"\b(memo|memorandum|letter|report|narrative|transmittal)\b", re.I)
_THRESHOLD_RE = re.compile(
    r"\b(minimum|maximum|at least|at most|no more than|no less than|not exceed|shall not|must not|limit|threshold|tolerance|"
    r"within|criteria|criterion|allowable|required)\b|[<>=]\s*\d|\d\s*%",
    re.I,
)
_ELEMENT_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bsignature|\bsign[- ]?off|\bsigned\b|\bseal(?:ed)?\b|\bstamp(?:ed)?\b", re.I),
     "signature / sign-off block (name, role/firm, date, signature line)"),
    (re.compile(r"\bdated\b|\bdate[d]?\s+(?:it|the)", re.I), "date line as specified"),
    (re.compile(r"\bunits?\b", re.I), "units on every value"),
    (re.compile(r"\b(cite|citation|reference|name the record|source)\b", re.I), "source/record cited for each value or claim"),
    (re.compile(r"\bassumptions?\b", re.I), "assumptions stated"),
    (re.compile(r"\brecommend", re.I), "explicit recommendation"),
    (re.compile(r"\bexecutive summary\b", re.I), "executive summary"),
]


def _req_keywords(text: str, limit: int = 6) -> list[str]:
  out: list[str] = []
  for w in re.findall(r"[A-Za-z][A-Za-z0-9'\-]{2,}", text or ""):
    lw = w.lower().strip("'-")
    if len(lw) < 4 or lw in _REQ_STOP or lw in out:
      continue
    out.append(lw)
    if len(out) >= limit:
      break
  return out


def extract_requirements(instruction: str) -> list[dict[str, Any]]:
  """Deterministic requirement checklist built from the task prompt.

  Captures every question / interrogative clause the task asks, deliverable elements
  (signature or sign-off for memo/letter-type documents, dates, units, citations), and
  thresholds or limits stated in the prompt."""
  text = str(instruction or "")
  items: list[dict[str, Any]] = []
  seen: set[str] = set()

  def add(kind: str, body: str, check: str, **extra: Any) -> None:
    key = kind + "|" + " ".join(body.lower().split())
    if key in seen or len(items) >= 40:
      return
    seen.add(key)
    item = {"id": f"R{len(items) + 1}", "kind": kind, "text": " ".join(body.split())[:260], "check": check}
    item.update(extra)
    items.append(item)

  for raw in _CLAUSE_SPLIT_RE.split(text):
    clause = (raw or "").strip(" \t-*•")
    if len(clause) < 8:
      continue
    is_q = clause.endswith("?")
    m = _INTERROGATIVE_RE.match(clause)
    inner = None if (is_q or m) else re.search(r"\b(whether|what|which|where|when|why|how)\b", clause, re.I)
    if is_q or m or inner:
      if m and m.group(0).lower() == "if" and not is_q:
        continue
      if inner:
        clause = clause[inner.start():]
      add("question", clause, "explicit answer/conclusion", keywords=_req_keywords(clause))
  doc_form = _DOC_FORM_RE.search(text)
  if doc_form and not any(p.search(text) for p, _ in _ELEMENT_PATTERNS[:1]):
    add("element", f"{doc_form.group(1).lower()} deliverable: include a signature / sign-off block", "signature", element="signature")
  for pat, label in _ELEMENT_PATTERNS:
    if pat.search(text):
      element = "signature" if "signature" in label else ""
      add("element", label, element or "presence", **({"element": element} if element else {"keywords": _req_keywords(label)}))
  for sent in re.split(r"(?<=[.?!;])\s+|\n+", text):
    s = (sent or "").strip()
    if len(s) >= 8 and _THRESHOLD_RE.search(s) and re.search(r"\d", s):
      add("threshold", s, "value compared against the threshold with a compliance verdict", keywords=_req_keywords(s))
  return items


def format_requirements(items: list[dict[str, Any]]) -> str:
  if not items:
    return "(no explicit questions, elements or thresholds extracted; still answer every request in the task explicitly)"
  return "\n".join(f"- {it['id']} [{it['kind']}] {it['text']}" for it in items)


def parse_ledger(text: str) -> list[dict[str, Any]]:
  entries: list[dict[str, Any]] = []
  for line in (text or "").splitlines():
    line = line.strip()
    if not line:
      continue
    try:
      obj = json.loads(line)
    except ValueError:
      obj = {"kind": "other", "finding": line}
    if isinstance(obj, dict) and str(obj.get("finding") or "").strip():
      entries.append(obj)
  return entries


def format_ledger(entries: list[dict[str, Any]], limit: int = LEDGER_MAX_CHARS) -> str:
  if not entries:
    return "(findings ledger is empty: no findings were recorded with record_finding)"
  lines = []
  for i, e in enumerate(entries[-LEDGER_MAX_ENTRIES:], 1):
    src = str(e.get("source") or "").strip()
    lines.append(f"- F{i} [{e.get('kind') or 'other'}] {' '.join(str(e.get('finding')).split())}" + (f" (source: {' '.join(src.split())})" if src else ""))
  return clip("\n".join(lines), limit)


COVERAGE_SCRIPT = r'''
import os, sys, json, re, zipfile, subprocess
ledger_path, req_path, report_path = sys.argv[1], sys.argv[2], sys.argv[3]
paths = json.loads(sys.argv[4])
auto_path = sys.argv[5] if len(sys.argv) > 5 else ""
STOP = set("the a an and or of to in for on with by is are be as at from that this it its into your you all any each must shall should will can may not no if then than so do does use using used file files what which who whom whose where when why how whether tell me my our we us they them their there here about also please put save make sure every one source".split())

def read(p):
    try:
        with open(p, "r", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""

def xml_text(data):
    s = data.decode("utf-8", "replace")
    s = re.sub(r"</w:p>|</a:p>|</si>|</row>|</text:p>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    return s.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'")

def file_text(p, depth=0):
    low = p.lower()
    try:
        if low.endswith((".docx", ".xlsx", ".pptx", ".docm", ".xlsm")):
            out = []
            with zipfile.ZipFile(p) as z:
                for n in sorted(z.namelist()):
                    if n.endswith(".xml") and (n.startswith(("word/", "xl/", "ppt/slides/")) ):
                        out.append(xml_text(z.read(n)))
            return "\n".join(out)
        if low.endswith(".pdf"):
            r = subprocess.run(["pdftotext", "-layout", p, "-"], capture_output=True, timeout=60)
            return r.stdout.decode("utf-8", "replace")
        if low.endswith(".zip") and depth < 2:
            out = []
            with zipfile.ZipFile(p) as z:
                for n in sorted(z.namelist())[:200]:
                    if n.endswith("/"):
                        continue
                    data = z.read(n)
                    if n.lower().endswith((".docx", ".xlsx", ".pptx", ".pdf", ".zip")):
                        import tempfile
                        with tempfile.NamedTemporaryFile(suffix=os.path.splitext(n)[1], delete=False) as tf:
                            tf.write(data)
                            tmp = tf.name
                        try:
                            out.append(file_text(tmp, depth + 1))
                        finally:
                            os.unlink(tmp)
                    elif b"\x00" not in data[:2048]:
                        out.append(data.decode("utf-8", "replace"))
            return "\n".join(out)
        with open(p, "rb") as fh:
            data = fh.read(8_000_000)
        if b"\x00" in data[:4096]:
            return ""
        return data.decode("utf-8", "replace")
    except Exception as exc:
        return ""

texts = {}
for p in paths:
    if os.path.isfile(p):
        texts[p] = file_text(p)
blob = "\n".join(texts.values())
norm = blob.lower().replace("\u2032", "'").replace("\u2019", "'")
norm_nocomma = re.sub(r"(?<=\d),(?=\d{3}\b)", "", norm)
words = set(re.findall(r"[a-z][a-z0-9'\-]{2,}", norm))

def numbers(s):
    s = re.sub(r"(?<=\d),(?=\d{3}\b)", "", s or "")
    out = []
    for m in re.findall(r"(?<![\w.])\d+(?:\.\d+)?", s):
        if m not in out:
            out.append(m)
    return out

def has_number(n):
    cands = {n}
    if "." in n:
        cands.add(n.rstrip("0").rstrip("."))
    else:
        cands.add(n + ".0")
    for c in cands:
        if c and re.search(r"(?<![\d.])" + re.escape(c) + r"(?!\d)", norm_nocomma):
            return True
    return False

def kw_cov(kws):
    kws = [k for k in (kws or []) if k]
    if not kws:
        return 1.0, []
    missing = [k for k in kws if k not in words and k.rstrip("s") not in words]
    return 1.0 - len(missing) / len(kws), missing

SIG = re.compile(r"signature|signed by|sign[- ]?off|\bsigned\b|prepared by|respectfully|sincerely|_{4,}|\bseal\b|\bstamp\b|approved by|submitted by", re.I)
NONCOMP = re.compile(r"non[- ]?complian\w*|not compliant|does not meet|do not meet|fails? to meet|violat\w*|deficient|inadequate|insufficient|not satisfied|exceeds the (?:maximum|limit|allowable)|below the (?:minimum|required)", re.I)
NEG = re.compile(r"\b(no|not|none|never|cannot|noncomplian\w*|violat\w*|exceed\w*|fails?|deficient|inadequate|insufficient)\b", re.I)
NEG_DOC = re.compile(r"\b(no|not|none|never|cannot|noncomplian\w*|violat\w*|fails?|deficient|inadequate|insufficient)\b|does not|do not", re.I)
COMPLY = re.compile(r"compl|noncompl|satisf|not meet|meets|exceed|violat|adequate|inadequate|deficient|insufficient|sufficient|below the|above the|within|pass|fail|short of|less than the (?:minimum|required)|does not", re.I)

ledger = []
for line in read(ledger_path).splitlines():
    line = line.strip()
    if not line:
        continue
    try:
        obj = json.loads(line)
    except ValueError:
        obj = {"kind": "other", "finding": line}
    if isinstance(obj, dict) and str(obj.get("finding") or "").strip():
        ledger.append(obj)
try:
    reqs = json.loads(read(req_path) or "[]")
except ValueError:
    reqs = []

gaps, checked = [], 0
lines = []
if not texts:
    lines.append("COVERAGE: no delivered files to check yet")
else:
    for i, e in enumerate(ledger[-80:], 1):
        checked += 1
        f = " ".join(str(e.get("finding")).split())
        kind = str(e.get("kind") or "other")
        nums = numbers(f)
        missing_nums = [n for n in nums if not has_number(n)]
        kws = [w for w in re.findall(r"[a-z][a-z0-9'\-]{3,}", f.lower()) if w not in STOP][:8]
        cov, miss = kw_cov(kws)
        why = ""
        if missing_nums:
            why = "value(s) " + ", ".join(missing_nums) + " not found in the deliverable"
        elif not nums and cov < (0.6 if kind in ("conclusion", "discrepancy", "compliance") else 0.5):
            why = "finding not stated (missing terms: " + ", ".join(miss[:6]) + ")"
        elif kind == "compliance" and NONCOMP.search(f) and not NONCOMP.search(norm):
            why = "the finding is a noncompliance verdict, but the deliverable never states a noncompliance"
        elif kind in ("compliance", "conclusion") and NEG.search(f) and not NEG_DOC.search(norm):
            why = "the finding is a negative/noncompliance verdict, but the deliverable has no such verdict language"
        if why:
            gaps.append(f"COVERAGE GAP: ledger F{i} [{kind}] \"{f[:200]}\" - {why}")
    for it in reqs if isinstance(reqs, list) else []:
        checked += 1
        kind = it.get("kind")
        txt = str(it.get("text") or "")
        if it.get("element") == "signature":
            if not SIG.search(blob):
                gaps.append(f"COVERAGE GAP: checklist {it.get('id')} [element] {txt} - no signature/sign-off block found in the deliverable")
            continue
        if kind == "question":
            cov, miss = kw_cov(it.get("keywords"))
            if cov < 0.5:
                gaps.append(f"COVERAGE GAP: checklist {it.get('id')} [question] \"{txt[:200]}\" - not explicitly addressed (missing terms: " + ", ".join(miss[:6]) + ")")
        elif kind == "threshold":
            nums = numbers(txt)
            missing_nums = [n for n in nums if not has_number(n)]
            if missing_nums:
                gaps.append(f"COVERAGE GAP: checklist {it.get('id')} [threshold] \"{txt[:200]}\" - threshold value(s) " + ", ".join(missing_nums) + " not compared in the deliverable")
    lines.append(f"COVERAGE CHECK: {checked} item(s) checked ({len(ledger)} ledger entries, {len(reqs) if isinstance(reqs, list) else 0} checklist items) against {len(texts)} delivered file(s)")
    if not ledger:
        lines.append("FINDINGS LEDGER EMPTY: no findings were recorded with record_finding; the reviewer must reconstruct key findings from the sources.")
    # v3.11: automatically captured findings
    auto = []
    try:
        auto = json.loads(read(auto_path) or "[]") if auto_path else []
    except ValueError:
        auto = []
    hints = []
    doc_nums = set()
    for m in re.findall(r"(?<![\w.])\d[\d,]*(?:\.\d+)?", blob):
        try:
            doc_nums.add(round(float(m.replace(",", "")), 6))
        except ValueError:
            pass
    for i, e in enumerate(auto if isinstance(auto, list) else [], 1):
        checked += 1
        vals = [str(v) for v in (e.get("values") or [])]
        ftxt = str(e.get("finding") or "")
        keyed = []
        for v in vals:
            m = re.match(r"\s*(-?\d+(?:\.\d+)?)", v.replace(",", ""))
            if not m:
                continue
            num = m.group(1)
            # station labels such as 19+75.62 are not measured values
            if re.search(r"\d\+" + re.escape(num) + r"(?!\d)", ftxt.replace(",", "")):
                continue
            keyed.append((v, num))
        if e.get("kind") == "compliance":
            # only the values tied to the verdict/threshold decide a hard gap
            near = []
            for v, num in keyed:
                for mm in re.finditer(r"(?<![\d.])" + re.escape(num) + r"(?!\d)", ftxt.replace(",", "")):
                    w = ftxt[max(0, mm.start() - 30): mm.end() + 30]
                    if re.search(r"minimum|maximum|at least|at most|require|criteri|threshold|limit|allowable|[<>=]|\u2265|\u2264", w, re.I) or re.search(r"\b(meets?|meeting|satisf\w*|compl\w*|non-?compliant|exceeds|fails?|failing|violat\w*|inadequate|deficient|insufficient|adequate)\b", w, re.I):
                        near.append((v, num))
                        break
            if near:
                keyed = near
        miss = []
        present = 0
        for v, num in keyed:
            try:
                fv = round(float(num), 6)
            except ValueError:
                continue
            if fv in doc_nums:
                present += 1
            else:
                miss.append(v)
        if e.get("kind") == "discrepancy" and present:
            miss = []  # a discrepancy is covered once the deliverable states one of the conflicting values and the conflict
            if not re.search(r"discrepan|conflict|inconsist|differ|mismatch|versus|\bvs\.?\b", blob, re.I):
                miss = [v for v, _ in keyed]
        if not miss:
            continue
        hard = e.get("kind") in ("discrepancy", "compliance", "computed")
        if e.get("kind") == "compliance" and re.search(r"\['|=[A-Z]+\d", ftxt):
            hard = False  # serialized spreadsheet rows: verdict belongs to a table cell, treat as hint
        f = " ".join(str(e.get("finding")).split())
        if hard:
            gaps.append(f"COVERAGE GAP: auto A{i} [{e.get('kind')}] \"{f[:200]}\" - value(s) " + ", ".join(miss) + " not found in the deliverable")
        else:
            hints.append(f"COVERAGE HINT: auto A{i} [{e.get('kind')}] \"{f[:200]}\" - value(s) " + ", ".join(miss) + " not found in the deliverable (low salience; reviewer hint only)")
    # v3.11: internal checklist copied into the deliverable
    leak = re.search(r"requirement register\s*\(\s*R\d|(?:^|\n)\s*(?:#+\s*)?(?:internal\s+)?requirements? checklist\b|\bR\d{1,2}\s*(?:\||\[)\s*(?:question|element|threshold|date|unit|citation)", blob, re.I)
    if leak:
        lines.append("INTERNAL CHECKLIST LEAK: the deliverable contains the internal requirements checklist/register (" + " ".join(leak.group(0).split())[:80] + "); remove it and state the content in the deliverable's own structure")
    lines.extend(gaps[:20])
    lines.extend(hints[:8])
    if not gaps:
        lines.append("COVERAGE OK: every ledger and checklist item checked is addressed in the deliverable" + (" (soft hints above are optional)" if hints else ""))
report = "\n".join(lines)
try:
    with open(report_path, "w") as fh:
        fh.write(report + "\n")
except OSError:
    pass
print(report)
'''


async def run_coverage_gate(session: Session, delivered: list[str]) -> str:
  """Pre-finalization coverage gate: ledger + requirement checklist vs delivered files."""
  try:
    if getattr(session, "ple_tools", None) is not None:
      await write_auto_ledger(session, session.ple_tools)
    cmd = (
        "python3 -c " + shlex.quote(COVERAGE_SCRIPT) + " " + shlex.quote(FINDINGS_LEDGER_PATH) + " "
        + shlex.quote(REQUIREMENTS_PATH) + " " + shlex.quote(COVERAGE_REPORT_PATH) + " "
        + shlex.quote(json.dumps(list(delivered)[:40])) + " " + shlex.quote(AUTO_LEDGER_PATH)
    )
    res = await session.exec(cmd + " 2>&1", timeout_sec=120)
    return clip(str(res.get("output") or "").strip(), 5000)
  except Cancelled:
    raise
  except Exception as exc:
    return f"(coverage gate error: {exc})"


async def read_ledger_text(session: Session) -> str:
  try:
    data, _ = await session.read_bytes(FINDINGS_LEDGER_PATH)
    return format_ledger(parse_ledger(data.decode("utf-8", "replace") if data else ""))
  except Cancelled:
    raise
  except Exception:
    return "(findings ledger unavailable)"



# ---------------------------------------------------------------------------
# v3.11: automatic findings capture, soft/hard coverage gaps, internal checklist guard
# ---------------------------------------------------------------------------
AUTO_LEDGER_CAP = _env_int("PLE_AUTO_LEDGER_CAP", 25)
AUTO_LEDGER_TEXT_CAP = _env_int("PLE_AUTO_LEDGER_TEXT_CAP", 60_000)
AUTO_HIGH_SALIENCE = _env_float("PLE_AUTO_HIGH_SALIENCE", 5.0)
AUTO_LEDGER_PATH = "/tmp/ple_auto_findings.json"
# Model-call reserve: work (including the no-delivery retry) stops once this many model calls
# have been made in the run, leaving calls for at least one review and one fix.
WORK_CALL_LIMIT = _env_int("PLE_WORK_CALL_LIMIT", 34)
REVIEW_FIX_CALL_RESERVE = _env_int("PLE_REVIEW_FIX_CALL_RESERVE", 6)

_AUTO_UNIT = (
  r"(?:acre-feet|acre-feet|ac-ft|ac\.ft|cfs|gpm|mgd|cfm|fps|mph|psi|psf|ksi|ksf|kpa|mpa|gpa|pcf|kcf|"
  r"feet|foot|ft|inches|inch|in|mm|cm|km|lf|sf|sy|cy|lbs|lb|kips|kip|tons|ton|kn|kv|kva|kw|mw|hz|"
  r"percent|%|acres|acre|gallons|gal|degrees|deg|hours|hrs|hr|days|minutes|min)"
)
_AUTO_NUM = r"[-+]?\d[\d,]*(?:\.\d+)?"
_AUTO_QTY_RE = re.compile(
  r"(?<![\w.])(" + _AUTO_NUM + r")\s*(" + _AUTO_UNIT + r")(?![a-z])(?!\s*[a-z]{3,}\s*\()",
  re.I,
)
_AUTO_HEADER_UNIT_RE = re.compile(r"[\(\[]\s*(" + _AUTO_UNIT + r")\s*[\)\]]|\b(" + _AUTO_UNIT + r")\s*$", re.I)
_AUTO_BARE_NUM_RE = re.compile(r"^\s*(" + _AUTO_NUM + r")\s*$")
_AUTO_CMP_RE = re.compile(
  r"\b(minimum|maximum|min\.|max\.|at least|at most|no more than|no less than|not exceed|shall not exceed|"
  r"requirement|required|criterion|criteria|threshold|limit|allowable|desired|tolerance)\b|[<>=]=?\s*\d|≥|≤",
  re.I,
)
_AUTO_CMP_NUM_RE = re.compile(
  r"(?:minimum|maximum|min\.|max\.|at least|at most|no more than|no less than|not exceed|requirement|required|criterion|criteria|threshold|limit|allowable|desired|tolerance|[<>=≥≤])[^.;]{0,40}?\d"
  r"|\d[^.;]{0,30}?(?:minimum|maximum|at least|at most|required|allowable|limit|threshold)",
  re.I,
)
_AUTO_COMPLY_RE = re.compile(
  r"\b(meets?|meeting|satisf(?:y|ies|ying)|complies|comply|compliant|non-?compliant|exceeds|"
  r"fails?|failing|violat\w*|inadequate|deficient|insufficient|adequate)\b",
  re.I,
)
_AUTO_REL_RE = re.compile(
  r"(?<![\w.])(" + _AUTO_NUM + r")\s*(" + _AUTO_UNIT + r")\s+(above|below|over|under)\s+(?:the\s+)?([^.;,()\n]{3,60})",
  re.I,
)
_AUTO_FILE_RE = re.compile(r"([\w\-. ()]+\.(?:pdf|xlsx|xls|docx|csv|txt|eml))", re.I)
_AUTO_STOP = frozenset("the a an and or of to in for on with by is are be as at from that this".split())


def _auto_norm_unit(u: str) -> str:
  u = (u or "").lower().strip()
  return {"feet": "ft", "foot": "ft", "inches": "in", "inch": "in", "percent": "%", "'": "ft"}.get(u, u)


def _auto_norm_num(n: str) -> str:
  n = (n or "").replace(",", "").lstrip("+")
  try:
    v = float(n)
  except ValueError:
    return n
  if abs(v) >= 100 and v == int(v):
    return str(int(v))
  return ("%.4f" % v).rstrip("0").rstrip(".")


def _auto_clean(line: str) -> str:
  line = line.replace("\u2032", " ft").replace("\u2033", " in")
  line = re.sub(r"(\d)\s*'(?!\w)", r"\1 ft", line)
  line = re.sub(r"(\d)\s*\"(?![\w,:}\]])", r"\1 in", line)
  line = re.sub(r"^.*?\.[\w]+:\d+(?:[-:])\s*", "", line.strip())  # grep "file:lineno:" prefix
  return " ".join(line.split())


def _auto_source(command: str, line: str) -> str:
  m = re.match(r"^\.?/?([\w\-. /()]+\.(?:pdf|xlsx|xls|docx|csv|txt|eml))", line.strip(), re.I)
  if m:
    return m.group(1).strip()[:120]
  files = _AUTO_FILE_RE.findall(command or "")
  if files:
    return ", ".join(dict.fromkeys(f.strip() for f in files))[:160]
  return "tool output"


_AUTO_PFX_RE = re.compile(r"^\s*\.?/?[\w\-. /()]+\.(?:pdf|xlsx|xls|docx|csv|txt|eml)[:\- ]\d+(?:[-:]\d+)?[:\- ]\s*", re.I)


def _auto_join_wrapped(raw: list[str]) -> list[str]:
  """Join a line that was wrapped by a text extractor right after a number (e.g. '... 1.' / '29 ft')."""
  out: list[str] = []
  pfx = re.compile(r"^(\s*\.?/?[\w\-. /()]+\.(?:pdf|xlsx|xls|docx|csv|txt|eml)[:\- ]\d+(?:[-:]\d+)?[:\- ]\s*)", re.I)
  for ln in raw:
    prev = out[-1].rstrip() if out else ""
    cur = ln.lstrip()
    mp, mc = pfx.match(out[-1]) if out else None, pfx.match(ln)
    if mp and mc and mp.group(1).strip() == mc.group(1).strip():
      cur = ln[mc.end():].lstrip()  # same grep "file:page" prefix on the continuation line
    if prev and cur and re.search(r"(?<![\d,.])\d{1,3}\.$", prev) and re.match(r"\d", cur) and not re.search(r"(?:^|\s)\d+\.$", prev):
      out[-1] = prev + cur
      continue
    if prev and cur and re.search(r"(?<![\d,.])\d{1,3}\.$", prev) and re.match(r"\d+\s*(?:" + _AUTO_UNIT + r")\b", cur, re.I):
      out[-1] = prev + cur
      continue
    out.append(ln)
  return out


def extract_auto_findings(text: str, command: str = "", prompt_terms: set[str] | None = None) -> list[dict[str, Any]]:
  """Deterministically extract candidate key findings from one tool result (general-purpose)."""
  prompt_terms = prompt_terms or set()
  raw_lines = _auto_join_wrapped((text or "").splitlines())
  lines = [_auto_clean(ln) for ln in raw_lines]
  computed = bool(re.search(r"\bpython[0-9.]*\b|\bnode\b|\bbc\b|awk\b", command or "")) and bool(re.search(r"print\s*\(|\bcalc|comput|verif", command or "", re.I)) and not re.search(r"=[A-Z]+\(|openpyxl|load_workbook", text or "") and not re.search(
      r"openpyxl|load_workbook|pdftotext|PdfReader|fitz|docx\.Document|\.read\(\)|\.read_text|cat\b", command or ""
  )
  out: list[dict[str, Any]] = []

  def ctx(i: int, span: int = 1) -> str:
    lo = max(0, i - span)
    hi = min(len(lines), i + span + 1)
    parts = [lines[j] for j in range(lo, hi) if lines[j]]
    return " / ".join(parts)[:260]

  def relevance(s: str) -> float:
    words = {w for w in re.findall(r"[a-z]{4,}", s.lower()) if w not in _AUTO_STOP}
    return float(len(words & prompt_terms))

  # vertical tables: a block of short header lines (at least two carrying units) followed by
  # rows of bare numbers; rows are delimited by the non-numeric label line that follows them.
  i = 0
  n = len(lines)
  while i < n:
    headers: list[tuple[str, str, bool]] = []
    j = i
    while j < n and lines[j] and len(lines[j]) <= 60 and not _AUTO_BARE_NUM_RE.match(lines[j]) and not _AUTO_QTY_RE.search(lines[j]):
      hm = _AUTO_HEADER_UNIT_RE.search(lines[j])
      headers.append((lines[j], _auto_norm_unit(hm.group(1) or hm.group(2)) if hm else "", bool(hm)))
      j += 1
    while headers and not headers[-1][2]:
      headers.pop()  # trailing label column (e.g. "Condition") carries no unit
    unit_headers = sum(1 for h in headers if h[2])
    if unit_headers >= 2 and j < n and _AUTO_BARE_NUM_RE.match(lines[j]):
      rows: list[tuple[list[str | None], str]] = []
      k = j
      cur: list[str | None] = []
      while k < n and k - j <= 400:
        ln = lines[k]
        if _AUTO_BARE_NUM_RE.match(ln):
          cur.append(_auto_norm_num(_AUTO_BARE_NUM_RE.match(ln).group(1)))
        elif ln in ("\u2014", "-", "--", "n/a", "N/A"):
          cur.append(None)
        elif not ln:
          pass
        else:
          if cur:
            rows.append((cur, ln[:80]))
            cur = []
          else:
            break
          if k + 1 < n and not (_AUTO_BARE_NUM_RE.match(lines[k + 1]) or not lines[k + 1]):
            break
        k += 1
      if cur:
        rows.append((cur, ""))
      widths = [len(r[0]) for r in rows if r[0]]
      if rows and widths:
        width = max(set(widths), key=widths.count)
        if width <= len(headers):
          cols = headers[-width:]
        else:
          cols = [("column %d" % (c + 1), "", False) for c in range(width - len(headers))] + headers
        for vals_row, label in rows:
          if len(vals_row) != len(cols):
            continue
          cells = [(cols[c][0], v, cols[c][1]) for c, v in enumerate(vals_row) if v is not None and cols[c][2]]
          if not cells:
            continue
          body = "; ".join(f"{h}: {v} {u}" for h, v, u in cells)
          finding = "table row" + (f" ({label})" if label else "") + ": " + body
          names = " ".join(h for h, _, _ in cells)
          sal = 2.0 + relevance(names + " " + label) * 1.5 + (1.5 if label else 0.0)
          out.append({"kind": "number", "finding": finding, "source": _auto_source(command, raw_lines[min(k - 1, n - 1)]),
                      "salience": sal, "auto": True, "table": True,
                      "key": "tbl|" + "|".join(f"{v}|{u}" for _, v, u in cells) + "|" + label.lower()[:40],
                      "values": [f"{v} {u}" for _, v, u in cells]})
      i = max(k, j + 1)
      continue
    i = j + 1 if j > i else i + 1

  for idx, line in enumerate(lines):
    if not line or len(line) > 600:
      continue
    window = ctx(idx, 1)
    src = _auto_source(command, raw_lines[idx])
    frag = 0
    body = _AUTO_PFX_RE.sub("", line)
    prev_body = _AUTO_PFX_RE.sub("", lines[idx - 1]) if idx > 0 else ""
    if prev_body and re.search(r"\d\.$", prev_body) and re.match(r"\d", body):
      frag = len(line) - len(body) + len(re.match(r"[\d.,]+", body).group(0))  # tail of a decimal split across lines
    qtys = [(_auto_norm_num(m.group(1)), _auto_norm_unit(m.group(2))) for m in _AUTO_QTY_RE.finditer(line) if m.start(1) >= frag]
    # discrepancies: "<v> <unit> above/below <reference>"
    for m in _AUTO_REL_RE.finditer(line):
      val, unit, rel, ref = _auto_norm_num(m.group(1)), _auto_norm_unit(m.group(2)), m.group(3).lower(), " ".join(m.group(4).split())
      ref_key = " ".join(w for w in re.findall(r"[a-z0-9\-]+", ref.lower()) if w not in _AUTO_STOP)[:60]
      out.append({"kind": "offset", "finding": f"{val} {unit} {rel} {ref}: {line[:200]}", "source": src,
                  "salience": 3.0 + relevance(line), "auto": True, "key": f"off|{val}|{unit}|{rel}|{ref_key}",
                  "values": [f"{val} {unit}"], "rel": f"{unit}|{rel}|{ref_key}", "val": val})
    if not qtys:
      continue
    cmp_hit = _AUTO_CMP_RE.search(window)
    comp_hit = _AUTO_COMPLY_RE.search(window)
    vals = [f"{v} {u}" for v, u in qtys[:4]]
    if cmp_hit and comp_hit:
      out.append({"kind": "compliance", "finding": f"comparison against threshold: {window[:240]}", "source": src,
                  "salience": 6.0 + relevance(window), "auto": True, "key": "cmp|" + "|".join(vals), "values": vals})
    elif cmp_hit and _AUTO_CMP_NUM_RE.search(window):
      out.append({"kind": "threshold", "finding": f"stated threshold/criterion: {window[:240]}", "source": src,
                  "salience": 4.5 + relevance(window), "auto": True, "key": "thr|" + "|".join(vals), "values": vals})
    elif computed:
      label = line[:200]
      out.append({"kind": "computed", "finding": f"computed: {label}", "source": "computation: " + " ".join((command or "").split())[:120],
                  "salience": 5.0 + relevance(line), "auto": True, "key": "calc|" + "|".join(vals), "values": vals})
    else:
      for v, u in qtys[:3]:
        out.append({"kind": "number", "finding": f"{v} {u}: {line[:180]}", "source": src,
                    "salience": 1.0 + relevance(line), "auto": True, "key": f"num|{v}|{u}", "values": [f"{v} {u}"]})
  return out


def merge_auto_findings(store: dict[str, dict[str, Any]], found: list[dict[str, Any]]) -> None:
  for f in found:
    k = f["key"]
    if k in store:
      store[k]["count"] = store[k].get("count", 1) + 1
      store[k]["salience"] = max(store[k]["salience"], f["salience"])
      if len(f["finding"]) > len(store[k]["finding"]) and f["kind"] != "number":
        store[k]["finding"] = f["finding"]
    else:
      f = dict(f)
      f["count"] = 1
      store[k] = f
  # discrepancies: same relation phrase with different values
  groups: dict[str, list[dict[str, Any]]] = {}
  for e in store.values():
    if e.get("kind") == "offset":
      groups.setdefault(e["rel"], []).append(e)
  for rel, items in groups.items():
    vals = sorted({it["val"] for it in items}, key=lambda s: float(s) if re.fullmatch(r"-?\d+(?:\.\d+)?", s) else 0.0)
    if len(vals) < 2:
      continue
    unit, _, ref = rel.split("|", 2)
    key = "disc|" + rel
    srcs = "; ".join(dict.fromkeys(it["source"] for it in items))[:200]
    finding = (
        f"discrepancy: values " + " vs ".join(f"{v} {unit}" for v in vals)
        + f" stated for '{ref}' ({items[0]['finding'].split(': ', 1)[-1][:120]})"
    )
    sal = 7.0 + max(it["salience"] for it in items) / 2
    store[key] = {"kind": "discrepancy", "finding": finding, "source": srcs, "salience": sal, "auto": True,
                  "key": key, "values": [f"{v} {unit}" for v in vals], "count": len(items)}


def _auto_sig(e: dict[str, Any]) -> set[str]:
  return {w for w in re.findall(r"[a-z0-9.]+", str(e.get("finding", "")).lower()) if len(w) > 1}


def _auto_near_dup(e: dict[str, Any], chosen: list[dict[str, Any]]) -> bool:
  if e.get("table"):
    return False  # rows of one table share column names but carry different values
  sig = _auto_sig(e)
  if not sig:
    return False
  for c in chosen:
    other = _auto_sig(c)
    if c.get("table"):
      continue
    if other and len(sig & other) / max(1, min(len(sig), len(other))) >= 0.75:
      return True
  return False


def select_auto_findings(store: dict[str, dict[str, Any]], cap: int = AUTO_LEDGER_CAP) -> list[dict[str, Any]]:
  """Pick up to cap findings, reserving room for each kind so one noisy kind cannot crowd out the rest."""
  items = [e for e in store.values() if e.get("kind") != "offset"]
  items.sort(key=lambda e: (-float(e.get("salience", 0)), e.get("key", "")))
  quotas = [("discrepancy", 4), ("compliance", 6), ("computed", 4), ("table", 7), ("threshold", 3)]
  chosen: list[dict[str, Any]] = []
  taken: set[str] = set()

  def group(e: dict[str, Any]) -> str:
    if e.get("table"):
      return "table"
    return str(e.get("kind"))

  for name, quota in quotas:
    n = 0
    for e in items:
      if n >= quota or len(chosen) >= cap:
        break
      if group(e) != name or e["key"] in taken or _auto_near_dup(e, chosen):
        continue
      chosen.append(e)
      taken.add(e["key"])
      n += 1
  for e in items:
    if len(chosen) >= cap:
      break
    if e["key"] in taken or _auto_near_dup(e, chosen):
      continue
    chosen.append(e)
    taken.add(e["key"])
  chosen.sort(key=lambda e: (-float(e.get("salience", 0)), e.get("key", "")))
  return chosen


def format_auto_ledger(entries: list[dict[str, Any]], limit: int = 5000) -> str:
  if not entries:
    return "(no automatically captured findings)"
  lines = []
  for i, e in enumerate(entries, 1):
    tier = "high" if float(e.get("salience", 0)) >= AUTO_HIGH_SALIENCE or e.get("kind") in ("discrepancy", "compliance", "computed") else "low"
    lines.append(f"- A{i} [{e.get('kind')}, {tier}] {' '.join(str(e.get('finding')).split())[:300]} (source: {e.get('source')})")
  return clip("\n".join(lines), limit)


_INTERNAL_REGISTER_RE = re.compile(r"requirements? checklist|requirement register \(R\d|\bR\d{1,2}\s*\|\s*(?:question|element|threshold)", re.I)


def auto_prompt_terms(instruction: str) -> set[str]:
  return {w for w in re.findall(r"[a-z]{4,}", (instruction or "").lower()) if w not in _AUTO_STOP}


def auto_is_hard(e: dict[str, Any]) -> bool:
  """High-salience auto findings: computed by the model, or part of a comparison or discrepancy."""
  return e.get("kind") in ("discrepancy", "compliance", "computed")


async def write_auto_ledger(session: Session, tools: Any) -> list[dict[str, Any]]:
  store = getattr(tools, "auto_store", None) or {}
  sel = select_auto_findings(store)
  try:
    await session.write_bytes(AUTO_LEDGER_PATH, json.dumps(sel, ensure_ascii=False).encode("utf-8"), False)
  except Cancelled:
    raise
  except Exception:
    pass
  return sel


def format_auto_ledger_for_review(entries: list[dict[str, Any]]) -> str:
  if not entries:
    return "(no automatically captured findings)"
  lines = []
  for i, e in enumerate(entries, 1):
    tier = "high" if auto_is_hard(e) else "low"
    lines.append(f"- A{i} [{e.get('kind')}, {tier}] {' '.join(str(e.get('finding')).split())[:260]} (source: {e.get('source')})")
  return clip("\n".join(lines), 6000)


DET_ERROR_TOKENS = ("IFC STEP ERROR:", "IFC OPEN ERROR:", "IFC VALIDATE ERROR:", "UNIT SCALE WARNING:", "IFC OVERLAP WARNING:", "SYNTAX ERROR:", "ZERO-BYTE FILE ERROR:", "CORRUPT FILE ERROR:", "HEADER-ONLY SHEET ERROR:", "FORMULA ERROR:", "IFC EXPRESS ERROR:", "IFC REPRESENTATION ERROR:", "IFC EMPTY GEOMETRY ERROR:", "CONTRACT VERIFICATION ERROR:", "COVERAGE GAP:", "INTERNAL CHECKLIST LEAK:", "CORRUPT ", "py_compile: FAIL")


async def solve(session: Session) -> str:
  budget = Budget()
  model = Model(session, budget)
  try:
    return await _solve(session, model, budget)
  except Cancelled:
    return session.final_message or "(stopped: cancelled)"
  finally:
    await model.close()
    await session.log(f"usage: calls={budget.calls} input={budget.input} cached={budget.cached} output={budget.output}")


async def _solve(session: Session, model: Model, budget: Budget) -> str:
  if not BASE_URL or not MODEL:
    await session.log("MODEL_BASE_URL / MODEL_NAME not set; cannot call a model")
    return "(no model configured)"
  rc = await recon(session)
  tools = Tools(session, rc)
  tools.auto_store = {}
  session.ple_tools = tools
  agent = Agent(session, model, tools, budget)
  task = session.instruction
  tools.prompt_terms = auto_prompt_terms(task)
  try:
    rc.requirements = extract_requirements(task)
    await session.write_bytes(REQUIREMENTS_PATH, json.dumps(rc.requirements, indent=1).encode("utf-8"), False)
    await session.log(f"v3.10 requirements checklist: {len(rc.requirements)} item(s) extracted from the task prompt")
  except Cancelled:
    raise
  except Exception as exc:
    rc.requirements = []
    await session.log(f"requirements checklist error: {exc}")
  ctx = context_block(session, rc)
  total = (session.deadline - session.started) if session.deadline else None
  long_task = total is None or total > 900

  plan = ""
  if long_task:
    plan_until = None if total is None else session.started + total * PLAN_SHARE
    plan_msgs = [
        {"role": "system", "content": SYSTEM + "\n\n" + PLANNER},
        {"role": "user", "content": f"# Task\n{task}\n\n{ctx}"},
    ]
    plan = await agent.run(plan_msgs, True, plan_until, "plan", phase_steps=PLAN_MAX_STEPS)
    await session.log(f"plan ({budget.total} tokens so far): {plan[:1500]}")

  reserve = RESERVE_SHARE if long_task else 0.15
  work_until = None if session.deadline is None else session.deadline - total * reserve
  work = [
      {"role": "system", "content": SYSTEM},
      {"role": "user", "content": (
          f"# Task\n{task}\n\n{ctx}"
          + (f"\n\n# Plan from the planning engineer\n{plan}" if plan else "")
          + "\n\nStart by confirming the deliverables and their exact paths, then produce a complete first version early. If helpful, write a fast standalone constraint checker at /tmp/ple_verify_all.py (exit 0 on pass, non-zero on failure) — the harness runs it automatically in deterministic hygiene gates."
      )},
  ]
  watch = DeliveryWatch(session, rc, total)
  summary = await agent.run(work, False, work_until, "work", final=True, watch=watch, phase_steps=WORK_MAX_STEPS)
  delivered = await watch.refresh()
  # The worker stopped on its own without delivering: push it once more while execution time remains.
  if (not delivered and agent.last_error is None and agent.before(work_until, 120) and budget.total <= TOKEN_CAP * TOKEN_SOFT
      and (WORK_CALL_LIMIT <= 0 or budget.calls < WORK_CALL_LIMIT)):
    await session.log("work ended with no real deliverable; injecting early-delivery directive")
    work.append({"role": "user", "content": EARLY_DIRECTIVE.format(pct=int(watch.progress(agent.steps) * 100)) + " Do not finish until they exist."})
    summary = await agent.run(work, False, work_until, "work-deliver", final=True, watch=watch, phase_steps=FIX_MAX_STEPS) or summary
    delivered = await watch.refresh()
  try:
    status = await deliverable_status(session, rc)
    report, delivered = await delivery_report(session, rc)
    status = status + "\n" + report
  except Cancelled:
    raise
  except Exception as exc:
    await session.log(f"after-work status check error: {exc}")
    status = f"(status check error: {exc})"
  await session.log(f"after work: tokens={budget.total}; delivered={delivered}; status: {status[:800]}")

  rounds = 0
  while long_task and rounds < MAX_FIX_ROUNDS:
    left = session.time_left()
    if left is not None and left < max(240.0, total * 0.04):
      break
    if budget.total > TOKEN_CAP * TOKEN_SOFT:
      break
    rounds += 1
    review_until = None
    if session.deadline is not None:
      review_until = time.monotonic() + max(60.0, (session.time_left() or 0) * 0.45)
    review = [
        {"role": "system", "content": SYSTEM + "\n\n" + REVIEWER},
        {"role": "user", "content": (
            f"# Task\n{task}\n\n{ctx}\n\n# Engineer's final summary\n{summary}"
            f"\n\n# Deterministic deliverable status (including baseline comparison and package hygiene)\n{status}"
            "\n\n# Review procedure: the engineer's summary above is an untrusted claim. First inspect the original task, the raw deliverables on disk, the deterministic status, and /tmp/ple_verify_all.py (if present: audit whether it covers every hard constraint in the task)."
            + "\n\n# Requirements checklist (from the task prompt)\n" + format_requirements(getattr(rc, "requirements", None) or [])
            + "\n\n# Findings ledger recorded by the engineer (" + FINDINGS_LEDGER_PATH + ")\n" + await read_ledger_text(session)
            + "\n\n# Findings captured automatically by the harness from tool outputs (high = computed/comparison/discrepancy)\n" + format_auto_ledger_for_review(await write_auto_ledger(session, tools))
            + "\n\nThe requirements checklist and ledgers are internal aids: if the deliverable reproduces the checklist or its R1..Rn register headings, that is a defect to fix."
            + (
                "\n\n# Task application tools are available: read the applications back with the MCP tools and confirm "
                "every required side effect happened, and that each named deliverable file exists at its exact path and opens."
                if rc.mcp else ""
            )
        )},
    ]
    verdict = await agent.run(review, True, review_until, f"review{rounds}", phase_steps=REVIEW_MAX_STEPS)
    review_err = agent.last_error
    if review_err:
      verdict = f"REVIEW_ERROR: {review_err}"
    first = verdict.strip().splitlines()[0].strip("*_ .#").upper() if verdict.strip() else ""
    missing = "MISSING:" in status or "no deliverable files found" in status or not delivered
    det_error = any(tok in status for tok in DET_ERROR_TOKENS)
    await session.log(f"review {rounds}: {verdict[:1200]}")
    if review_err:
      if not missing and not det_error:
        break
    elif not verdict.strip() or (first == "PASS" and not missing and not det_error):
      break
    left = session.time_left()
    if left is not None and left < 180:
      break
    fix_until = None if session.deadline is None else session.deadline - 90
    if review_err:
      note = "The independent review could not complete due to a model error, but deterministic checks flagged issues below that must be resolved.\n\n"
    else:
      note = f"An independent reviewer checked your deliverables and found these gaps:\n{verdict}\n\n"
    if missing:
      note += "Some required deliverables appear to be missing or are still unchanged shipped stubs/placeholders. Write every required deliverable to its exact path now.\n\n"
    if det_error:
      note += "Deterministic deliverable checks flagged one or more errors, unit-scale warnings, or geometry overlap warnings in the status below. You MUST fix every deterministic error and warning before finishing.\n\n"
    ledger_txt = await read_ledger_text(session) + "\n\n# Findings captured automatically by the harness\n" + format_auto_ledger_for_review(await write_auto_ledger(session, tools))
    work.append({"role": "user", "content": note + f"Deterministic deliverable status:\n{status}\n\n# Findings ledger\n{ledger_txt}\n\nIf the status lists COVERAGE GAP items, add each missing finding, conclusion, discrepancy, compliance verdict or document element explicitly to the deliverable file. Also make sure every findings-ledger entry and requirements-checklist item is stated explicitly in the deliverable, in the deliverable's own structure: never copy the internal checklist, its R1..Rn ids, or the ledger itself into the deliverable.\n\nFix every gap cohesively in as few iterations as possible (prefer edit_file for targeted edits to existing files, batch related edits, and run one comprehensive build-and-verify script per pass), re-run your checks, and make sure each deliverable is written to its required path. Then reply with your updated summary."})
    summary = await agent.run(work, False, fix_until, f"fix{rounds}", final=True, watch=watch, phase_steps=FIX_MAX_STEPS) or summary
    if agent.last_error:
      break
    status = await deliverable_status(session, rc)
    report, delivered = await delivery_report(session, rc)
    status = status + "\n" + report

  # Post-fix hygiene: always re-run the deterministic hygiene checks after the final fix round
  # so any post-fix regression is recorded in serve.log.
  try:
    post_status = await deliverable_status(session, rc)
    post_report, post_delivered = await delivery_report(session, rc)
    post = post_status + "\n" + post_report
    post_missing = "MISSING:" in post or "no deliverable files found" in post or not post_delivered
    post_det = any(tok in post for tok in DET_ERROR_TOKENS)
    prev_det = any(tok in status for tok in DET_ERROR_TOKENS)
    await session.log(
        f"post-fix hygiene (fix rounds used={rounds}/{MAX_FIX_ROUNDS}): det_error={post_det} (before={prev_det}); "
        f"delivered={post_delivered}; status: {post[:1500]}"
    )
    await session.log(_postfix_failure_summary("post-fix hygiene", post))
    status, delivered = post, post_delivered
    left = session.time_left()
    if (
        post_det and rounds < MAX_FIX_ROUNDS and agent.last_error is None
        and (left is None or left >= 180)
        and budget.total <= TOKEN_CAP * TOKEN_SOFT
    ):
      rounds += 1
      await session.log(f"post-fix hygiene found deterministic errors; running fast repair step (fix{rounds}) within fix cap")
      fix_until = None if session.deadline is None else session.deadline - 90
      work.append({"role": "user", "content": (
          "Final deterministic deliverable checks (including package hygiene) flagged errors that must be fixed before issue. "
          "Fix every deterministic error below in as few iterations as possible (prefer edit_file for targeted edits to existing files), re-run the checks, and make sure each deliverable is written to its required path."
          + (" Some required deliverables appear to be missing." if post_missing else "")
          + f"\n\nDeterministic deliverable status:\n{post}\n\n# Findings ledger\n{await read_ledger_text(session)}"
          + "\n\nIf the status lists COVERAGE GAP items, add each missing item explicitly to the deliverable file."
          + "\n\nThen reply with your updated summary."
      )})
      summary = await agent.run(work, False, fix_until, f"fix{rounds}", final=True, watch=watch, phase_steps=FIX_MAX_STEPS) or summary
      rep_status = await deliverable_status(session, rc)
      rep_report, delivered = await delivery_report(session, rc)
      status = rep_status + "\n" + rep_report
      await session.log(f"after post-fix repair: det_error={any(tok in status for tok in DET_ERROR_TOKENS)}; status: {status[:1500]}")
      await session.log(_postfix_failure_summary("after post-fix repair", status))
  except Cancelled:
    raise
  except Exception as exc:
    await session.log(f"post-fix hygiene error: {exc}")

  final = summary or session.final_message or ("Deliverable status:\n" + status)
  session.final_message = final
  return final
