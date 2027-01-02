"""Plan -> Execute -> Verify harness for Physical-Engineering's Last Exam.

Flow for each task:

v3.20 handles more explicit ZIP lists, expands finite filename templates,
and redirects repeated unchanged observations for one turn.
v3.19 checks rectangular IFC extrusions in world coordinates.
v3.18 adds constrained block displacement and interval coverage solvers.
v3.17 checks partial overlaps between world-aligned single blocks.

v3.16 compares complete inventories across observed generator revisions and
checks world corners of simple IFC block bodies for coincidences.

v3.15 adds a bounded quantity reconciliation, explicit checks on requested
archive contents and guidance for tasks that disable external validation.

v3.14 adds: replay an explicitly requested self-contained IFC generator on a
fresh output path, inspect its element inventory and check strict schema rules.
Restrict hygiene checks to changed files and prioritize hard findings.

v3.13 adds: preserve detected hard-error types and missing-file signals when
status text is clipped for reviewer context, with zero additional model calls.

v3.12 adds: STATUS_SCRIPT inspects root-level
deliverables (dead pass loop), PATH_RE case-insensitive and multi-dot names,
UNIT SCALE WARNING demoted to advisory (false-positives on metric site models in
survey/UTM coordinates), IFC overlap ignores pairs separated vertically,
"CORRUPT "/"py_compile: FAIL" anchored to STATUS_SCRIPT lines, one post-fix
deterministic repair allowed after the last fix round, MCP projection keeps bind
order, prompt-token compaction hysteresis (+100K tokens), and an advisory
reviewer instruction on explicit questions, thresholds and document elements.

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
# Dev-only ablation switch (never set in submission.yaml). PLE_ABLATION=bare disables the plan phase,
# the deterministic status/hygiene gates and the review/fix rounds, leaving recon plus a single work loop
# with the same tools and token cap. Unset or any other value: unchanged default path.
ABLATION_BARE = (os.environ.get("PLE_ABLATION") or "").strip().lower() == "bare"
WRAP_UP_SEC = _env_float("PLE_WRAP_UP_SEC", 150)
REQUEST_TIMEOUT = _env_float("PLE_REQUEST_TIMEOUT", 1700)
STREAM_IDLE_TIMEOUT = _env_float("PLE_STREAM_IDLE_TIMEOUT", 900)
PROMPT_TOKEN_COMPACT_THRESHOLD = _env_int("PLE_PROMPT_TOKEN_COMPACT_THRESHOLD", 820_000)
# v3.12 r2: hysteresis ceiling never exceeds 950K prompt tokens (model window 1,048,576)
TOK_COMPACT_CEILING = _env_int("PLE_TOK_COMPACT_CEILING", 950_000)
# v3.12 r2: after a char-triggered compaction, compact again only once the context grew by this many chars
CHAR_COMPACT_HYSTERESIS = _env_int("PLE_CHAR_COMPACT_HYSTERESIS", 250_000)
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
- Use the task's working local validators. Follow the brief if it says the external verifier or oracle is unavailable. In that case check the stated requirements independently from the issued documents. Do not try to reach unavailable services or infer a score.
- Watch for superseded or cancelled documents, addenda, revisions and documents written for a different project or structure; identify the governing revision explicitly.
- Respect deliverable contracts exactly (required file names inside zips, exact JSON/YAML keys and unit suffixes like _in/_mm/_usd, CSV/XLSX column headers, live spreadsheet formulas when requested, IFC entity classes, PredefinedType and ObjectType values, property-set names, spreadsheet sheet names, document headings). Search the project files and task statement for the contract before guessing; if a contract detail is genuinely missing, follow the closest stated example and standard practice.
- Applications: when MCP application tools are listed, call them directly as tools (or via mcp_call) rather than raw REST/HTTP calls to the same apps, especially if a REST call returns 401, 403 or Unauthenticated. Look for app credentials in project docs only if the MCP tools cannot do the action. Required app side effects are graded too.
- Work efficiently in batches: read related files together, prefer edit_file for targeted edits to existing files (saving output tokens and avoiding truncation), make cohesive multi-part edits in one edit/write/script instead of 1-line micro-edits, run one comprehensive build-and-verify script per iteration, and avoid re-reading unchanged files.
- Keep tool output small: filter with grep/head, extract text from PDFs with pdftotext -layout, and avoid dumping whole manuals.
- Verbatim catalogue/spec grounding: never invent component, material, product, or code IDs (or combinations of them). Every referenced ID must be copied verbatim from the task's provided reference tables, catalogues or specifications, and cross-checked against those sources in code before you write it.
- Exhaustive requirement register: when the deliverables include a requirement/constraint register, enumerate every hard requirement from the specification with its exact values, units and source clause, rather than filing a partial sample.
- For generated deliverables, verify the final product after each rewrite. Reconcile expected and observed quantities, required IDs and endpoints against the inputs. Reopen IFC files and run strict validation with ifcopenshell.validate.validate(model, logger, express_rules=True). A successful shell exit alone does not establish completeness. Never claim checks or counts without evidence.
- Never modify or delete project input files. Stop background processes you started before finishing.
- When finished, reply with a concise final summary: each deliverable path, what it contains, key results and assumptions, and the checks you ran and their outcomes. The graders read this summary."""

PLANNER = """You are the planning engineer. Inspect the task instruction and the project files (read-only: do not create, modify or delete anything) and produce a concise plan for the engineer who will do the work. Use as few tool calls as you need; the file index below already lists the project.

Your plan (plain text, under ~900 words) must state:
1. Deliverables: every required output file with its exact path, format, template and naming, and any side effects required in applications (case tracking, email, document store).
2. Governing sources: which documents govern, and which are superseded, cancelled or irrelevant.
3. Requirements and hard constraints: the explicit acceptance criteria, safety/code limits, and gates that zero the score.
4. Method: the calculation or review procedure, tools/libraries to use, and how to check the result deterministically (including available task-provided validators that the brief permits, plus an optional /tmp/ple_verify_all.py constraint-contract script).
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
- Explicit coverage: check that every explicit question, every threshold or criterion comparison, and every required document element in # Task (for example a signature/sign-off block when a memo or letter is requested) is explicitly addressed in the deliverable itself, with the computed values and the conclusion stated; a value that appears only in tool output or the engineer's summary does not count.

Verify independently and by execution. Do not trust the worker's own checker or summary:
0. Contract verification: if the deterministic status contains CONTRACT VERIFICATION ERROR (from /tmp/ple_verify_all.py), NEVER reply PASS; report the failing assertions as fix items.
1. Deterministic deliverable diagnostics: ALWAYS inspect the deliverable_status output (including STEP/IFC integrity, ifcopenshell schema validation, UNIT SCALE WARNINGs, IFC OVERLAP WARNINGs, SYNTAX ERRORs in JSON/YAML/CSV/fenced Markdown blocks, SPREADSHEET WARNINGs, SPARSE REGISTER WARNINGs, archive integrity, py_compile, and hygiene warnings). NEVER reply PASS if any deterministic error, ZERO-BYTE FILE ERROR, CORRUPT FILE ERROR, HEADER-ONLY SHEET ERROR, FORMULA ERROR, IFC EXPRESS ERROR, IFC REPRESENTATION ERROR, IFC EMPTY GEOMETRY ERROR, SYNTAX ERROR, or IFC OVERLAP WARNING is present. A UNIT SCALE WARNING is a heuristic hint, not proof: check the actual coordinates and element sizes on the file (site models in metres placed in survey/UTM/state-plane coordinates legitimately have very large coordinates) and flag it only if the geometry is really mis-scaled.
2. Task-provided validators: independently run the checks the brief permits and the workspace provides. In a blind task, check the stated constraints directly. Skip unavailable or forbidden oracle clients.
3. Anti-self-deception: NEVER trust a self-written checker's "0 errors", "0 clashes", or "PASS" printout without reading the checker script's code to confirm no checks are hardcoded, stubbed, skipped, or returning constant zeros. Always verify physical coordinate ranges, bounding boxes, and unit consistency directly on the generated deliverable file itself.
4. Script deliverables: run the final revision with the exact CLI contract and inspect its generated product. Reconcile required, measured and claimed quantities by class and ID after the last edit. For IFC, use ifcopenshell.validate.validate(model, logger, express_rules=True), then separately check inventory, connectivity and clearances. A failed check command leaves that check unresolved. Report missing evidence rather than inferring success.
5. Write your OWN verification script under /tmp, derived directly from the task's written constraints and from any contract, worked-example or template documents (e.g. under docs/ or templates/). Use it to test geometry/clash/schema rules (e.g. intersections over all relevant element pairs, including background elements), formula and numeric validity, and exact contract diffs against the example or template where applicable.
6. Package hygiene: scan CSV/JSON/XLSX deliverables for placeholder strings (TBD, TODO, NaN, XXX, and N/A in numeric columns). If a constraint register is required, confirm it covers every hard governing requirement and cites no superseded document. If a zip archive is a deliverable, confirm it was rebuilt after the final edit and is not older than the loose files it packages.
7. If task application (MCP) tools are available: read the applications back and confirm every required side effect actually happened (e.g. filed documents, updated cases or work packages, logged records), and confirm each named deliverable file exists at the exact requested path and opens cleanly.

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


PATH_RE = re.compile(r"((?:\./)?/?(?:[\w.\-]+/)*(?!\.)[\w.\-]*[\w\-]\.(?:zip|docx|xlsx|pptx|pdf|md|txt|csv|json|py|ifc|dxf|eml))\b", re.I)
DELIVER_WORDS = re.compile(r"deliver|output|write|save|submit|return|produce|named|file[d]? |create|issue", re.I)


def archive_contract(instruction: str) -> dict:
  """Accept explicit ZIP requirements only. Never guess from referenced inputs."""
  archives = {os.path.basename(s) for s in PATH_RE.findall(instruction) if s.lower().endswith(".zip")}
  if len(archives) != 1:
    return {}
  archive, = archives
  name = re.escape(archive)
  if not re.search(r"(?im)^.{0,160}\b(?:write|submit|package|deliver|produce|hand back|single file)\b.{0,150}" + name, instruction):
    return {}
  members = {}
  root_only = False
  # Scope filename rules to a delivery section, never the whole brief.
  # A new section can explicitly package the preceding numbered items.
  scoped = re.sub(r"(?im)^# [^\n]{1,100}\bsubmission requirements[ \t]*\n(?=\s*write [^\n]{1,170}\bcontaining the \w+ files above\b)", "\n", instruction)
  sections = [m[1] for m in re.finditer(
      r"(?ims)^##[ \t]+(?:deliverables?|deliverable format|what (?:you must |to )deliver|what you are asked to produce)[ \t]*\n(.*?)(?=^##?\s|\Z)", scoped)]
  # An imperative list may have no Markdown heading. Stop at the first paragraph break after the list.
  handoff = re.search(r"(?im)^hand back[ \t]+`?[\w./-]*" + name + r"`? containing[ :\t]*\n", instruction)
  if handoff:
    sections.append(handoff[0] + instruction[handoff.end():].lstrip().split("\n\n", 1)[0])
  for section in sections:
    intro = section[:700]
    if re.search(r"\b(?:choose|optional files|examples only|either)\b", intro.split("\n\n")[0], re.I):
      continue
    anchor = re.search(name + r"[`* ,]*(?:\(at most [^()\n]{1,90}\)\s*)?containing\b", section, re.I)
    backwards = bool(anchor and re.match(r"\s+the \w+ files above\b", section[anchor.end():], re.I))
    if anchor and not backwards and anchor.start() > 700:
      continue
    table = re.search(r"(?im)^\|\s*file\s*\|\s*(required columns|what it is)\s*\|\s*$", section)
    if not anchor and not (table and re.search(r"\b(?:package|zip) them\b", instruction, re.I)):
      continue
    if anchor:
      listing = section if backwards else section[anchor.start():]
      header = section[anchor.start():anchor.end()+200]
      if re.search(r"\b(?:optional|either|choose|examples only)\b", header.split("\n\n")[0], re.I):
        continue
    else:
      header, listing = intro, section
    root_only |= bool(re.search(r"\bat (?:its |the (?:zip |archive )?)?(?:root|top level)\b|\bno enclosing folder\b", header, re.I))
    # Expand only an explicit finite variable, as a separate filename token.
    enum = re.search(r"\bfor [*]*each[*]* [^\n{}]{0,70}?\b([A-Z]) in \{([\w, -]{1,160})\}",header)
    variants = [v.strip() for v in enum[2].split(",")] if enum else []
    if enum and (len(variants) > 20 or any(not re.fullmatch(r"[\w-]{1,40}",v) for v in variants)):
      continue
    in_table = False
    for raw in listing.splitlines():
      line = raw.strip()
      if table and line == table[0].strip():
        in_table = True
        continue
      if not line.startswith("|"):
        in_table = False
      if re.match(r"^#{1,6}\s+(?!\d+[.)])", line):
        break
      columns = []
      if in_table:
        row = re.fullmatch(r"\|\s*`([\w.-]+)`\s*\|([^|]+)\|", line)
        if row and table[1].lower() == "required columns" and row[1].lower().endswith(".csv") and re.fullmatch(r"\s*`[\w -]+`(?:\s*,\s*`[\w -]+`)*\s*", row[2]):
          columns = re.findall(r"`([\w -]+)`", row[2])[:80]
      elif anchor:
        row = re.match(r"(?:###\s+)?\**(?:\d+[.)]|[-+*])\s+\**`([\w.-]+)`", line)
        if not row:
          row = re.search(name + r"[`* ,]*containing\s+`([\w.-]+)`", line, re.I)
      else:
        continue
      if not row or not PATH_RE.fullmatch(row[1]) or row[1] == archive:
        continue
      if re.search(r"\b(?:optional|alternative|example|instead|or|may be(?! split)|if applicable|if needed)\b", line, re.I):
        continue
      names = [row[1]]
      if enum:
        token = r"(?<![a-zA-Z0-9])" + enum[1] + r"(?![a-zA-Z0-9])"
        if re.search(token,row[1]):
          names = [re.sub(token,v,row[1]) for v in variants]
      for member in names:
        members[member] = columns
  if not members or len(members) > 40 or len(json.dumps(members)) > 8192:
    return {}
  return dict(archive=archive, root_only=root_only, members=members)


def deliverable_hints(instruction: str) -> list[str]:
  """File names that the instruction asks to produce (heuristic, for status checks)."""
  found: list[str] = []
  for m in PATH_RE.finditer(instruction):
    p = m.group(1)
    line_start = instruction.rfind("\n", 0, m.start()) + 1
    context = instruction[max(line_start, m.start() - 160) : m.end() + 40]
    if re.search(r"(?i)\b(?:review|against|read|consult)\s+[`* ]*$", instruction[max(line_start,m.start()-45):m.start()]) and "output/" not in p.lower():
      continue
    looks_output = "output" in p.lower() or "deliver" in p.lower() or DELIVER_WORDS.search(context)
    # A generator's optional preview and a named optional sidecar are not extra deliverables.
    nearby = instruction[max(0, m.start()-115):m.start()]
    if re.search(r"\boptional(?: side file)?\)?[ \t*—:-]*(?:You may write\s+)?[ \t`]*$", nearby, re.I):
      continue
    if re.search(r"sys\.argv\[1\].{0,24}\bdefault[ \t:`]*$", nearby, re.I):
      continue
    if looks_output and p not in found and not p.lower().endswith("task.md"):
      found.append(p)
  contract = archive_contract(instruction)
  if contract:
    # Archive internals are checked inside their ZIP, never as loose files.
    found = [p for p in found if p not in contract["members"] and not p.lower().startswith("templates/")]
  return found[:30]


HYGIENE_SCRIPT = r'''
import os, sys, json, re, zipfile, csv, io
# v3.12 r2: the parent process checks each target in its own child process with a per-file time limit, so a
# slow check on one huge file (e.g. ifcopenshell express validation) cannot swallow the findings of the
# other files when the outer exec timeout kills the script. No check is skipped.
if os.environ.get("PLE_HYGIENE_CHILD") != "1" and len(json.loads(sys.argv[1])) >= 1:
    import subprocess, time
    _paths = json.loads(sys.argv[1])
    def _sz(_q):
        try:
            return os.path.getsize(_q)
        except OSError:
            return 0
    _paths = sorted(_paths, key=_sz)  # cheap files first, so a huge slow file cannot use up their time
    _src = None
    try:
        _cmd = open("/proc/%d/cmdline" % os.getpid(), "rb").read().split(b"\0")
        if b"-c" in _cmd:
            _src = _cmd[_cmd.index(b"-c") + 1].decode("utf-8")
    except Exception:
        _src = None
    if _src:
        _budget = float(os.environ.get("PLE_HYGIENE_BUDGET_SEC", "165"))
        _per = float(os.environ.get("PLE_HYGIENE_FILE_SEC", "165"))
        _t0 = time.monotonic()
        _checked, _hyg, _tail = [], [], []
        _env = dict(os.environ, PLE_HYGIENE_CHILD="1")
        for _p in _paths:
            _left = _budget - (time.monotonic() - _t0)
            if _left <= 2:
                _hyg.append("HYGIENE: %s: hygiene check not run (time budget exhausted); inspect manually" % _p)
                continue
            try:
                _r = subprocess.run(
                    [sys.executable, "-c", _src, json.dumps([_p])] + sys.argv[2:],
                    capture_output=True, text=True, timeout=max(2.0, min(_per, _left)), env=_env,
                )
                _out = (_r.stdout or "") + (_r.stderr or "")
            except subprocess.TimeoutExpired as _te:
                _part = _te.stdout or b""
                if isinstance(_part, bytes):
                    _part = _part.decode("utf-8", "replace")
                for _ln in _part.splitlines():
                    if _ln.startswith("HYGIENE: ") and _ln not in _hyg:
                        _hyg.append(_ln)
                _hyg.append("HYGIENE: %s: hygiene check timed out (partial output above, if any); inspect this file manually" % _p)
                continue
            except Exception as _e:
                _hyg.append("HYGIENE: %s: hygiene check error %s: %s" % (_p, type(_e).__name__, _e))
                continue
            if _r.returncode != 0:
                # advisory only: a crashed hygiene child (e.g. OOM) must not become a hard deterministic failure
                _hyg.append("HYGIENE: %s: hygiene check crashed (exit %d); inspect this file manually" % (_p, _r.returncode))
            for _ln in _out.splitlines():
                if _ln.startswith("hygiene checked: "):
                    _v = _ln[len("hygiene checked: "):]
                    if _v != "(no tabular/zip deliverables yet)":
                        _checked.append(_v)
                elif _ln.startswith("HYGIENE: "):
                    if _ln not in _hyg:
                        _hyg.append(_ln)
                elif _ln.strip() and not _ln.startswith("hygiene: no placeholder"):
                    _tail.append(_ln)
        print("hygiene checked: " + (", ".join(_checked) if _checked else "(no tabular/zip deliverables yet)"))
        # Preserve late hard findings even when a preceding file produced many advisories.
        _hyg.sort(key=lambda line: "ERROR:" not in line)
        for _ln in _hyg[:40]:
            print(_ln)
        if not _hyg:
            print("hygiene: no placeholder or stale-archive issues found")
        for _ln in _tail[:10]:
            print(_ln)
        sys.exit(0)
paths = json.loads(sys.argv[1])
roots = [os.path.realpath(r) for r in sys.argv[2:] if os.path.isdir(r)]
TOK = re.compile(r"^(TBD|TODO|NaN|XXX+|\?\?\?|PLACEHOLDER|<[^>]*>|FILL[_ ]?IN)$", re.I)
XL_ERR = re.compile(r"^#(REF!|DIV/0!|VALUE!|NAME\?|N/A|NUM!|NULL!|CALC!|SPILL!)$", re.I)
NA = re.compile(r"^(N/A|NA|null|none|-)$", re.I)
NUM = re.compile(r"^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?\s*[%a-zA-Z/°]*$")
class _IssueList(list):
    # v3.12 r2: echo each finding immediately (flushed) so that if this check is killed by a timeout,
    # the findings made so far are still in the captured output.
    def append(self, x):
        list.append(self, x)
        try:
            if os.environ.get("PLE_HYGIENE_CHILD") == "1":
                print("HYGIENE: " + str(x), flush=True)
        except Exception:
            pass

issues = _IssueList()

archive_contract = {}
if sys.argv[-1].startswith("PLE_ARCHIVE:"):
    archive_contract = json.loads(sys.argv.pop()[len("PLE_ARCHIVE:"):])

def check_members(path, archive):
    if path != archive_contract.get("path"):
        return
    names = [e.filename for e in archive.infolist() if not e.is_dir()]
    for name, columns in archive_contract["members"].items():
        matches = [s for s in names if s == name or
                   (not archive_contract["root_only"] and os.path.basename(s) == name)]
        label = "ARCHIVE CONTRACT ERROR: %s!%s" % (path, name)
        if not matches:
            issues.append(label + " missing required member" + (" at ZIP root" if archive_contract["root_only"] else ""))
        elif len(matches) != 1:
            if len(set(matches)) == 1:
                issues.append(label + " duplicate entries")
            else:
                issues.append("%s: ambiguous archive member %s, check paths" % (path, name))
        elif columns:
            try:
                with archive.open(matches[0]) as f:
                    raw = f.readline(65537)
                if len(raw) > 65536:
                    raise ValueError("large CSV header")
                fields = next(csv.reader([raw.decode("utf-8-sig")], strict=True))
                norm = lambda s: re.sub(r"[\W_]+", "", s.casefold())
                found = {norm(field) for field in fields}
                missing = [col for col in columns if norm(col) not in found]
                if missing:
                    issues.append(label + " missing CSV columns: " + ", ".join(missing))
            except (ValueError, csv.Error, StopIteration):
                issues.append("%s: inspect CSV header manually" % name)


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
                # Preserve other strict WHERE rules (including spatial hierarchy errors).
                import collections
                strict = collections.Counter(
                    str(st.get("attribute")) for st in allt[len(stmts):]
                    if isinstance(st, dict) and st.get("attribute") and
                    str(st.get("level", "error")).lower() == "error" and
                    st.get("attribute") != "IfcShapeRepresentation.CorrectItemsForType"
                )
                if strict:
                    issues.append("IFC EXPRESS ERROR: %s: strict rules: %s" % (label, strict.most_common(6)))
                # High-signal WHERE-rule violations enforced by graders
                for st in allt[len(stmts):]:
                    msg = str(st.get("message") if isinstance(st, dict) else st)
                    if "IfcProject" in msg and "exists(self.Name)" in msg and not missing_name:
                        issues.append("IFC EXPRESS ERROR: %s: IfcProject missing required Name" % label)
                        missing_name = True
                    elif "IfcShapeRepresentationTypes" in msg and not rep_err_emitted:
                        issues.append("IFC REPRESENTATION ERROR: %s: %s" % (label, " ".join(msg.split())[:160]))
                        rep_err_emitted = True
            except Exception as exc:
                issues.append("%s: strict IFC check incomplete (%s). Verify manually." % (label, type(exc).__name__))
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
            check_members(p, z)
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
seen.sort(key=lambda line: "ERROR:" not in line)
for i in seen[:40]:
    print("HYGIENE: " + i)
if not seen:
    print("hygiene: no placeholder or stale-archive issues found")
'''


BASELINE_FILE = "/tmp/ple_baseline.json"


async def snapshot_ex(session: Session, hints: list[str]) -> tuple[dict[str, dict[str, Any]], bool]:
  """Like snapshot(), plus a flag telling whether the snapshot actually ran and printed a JSON object."""
  wd = session.workdir
  roots = [wd] + [p for p in ("/filesystem", "/app") if p != wd]
  cmd = (
      "python3 -c " + shlex.quote(SNAPSHOT_SCRIPT) + " " + shlex.quote(json.dumps(hints))
      + " " + " ".join(shlex.quote(x) for x in roots)
  )
  try:
    res = await session.exec(cmd + " 2>/dev/null", timeout_sec=180)
    if res.get("timed_out") or res.get("exit_code") not in (0, None):
      return {}, False
    data = json.loads(str(res.get("output") or "").strip() or "null")
    if isinstance(data, dict):
      return data, True
    return {}, False
  except Cancelled:
    raise
  except Exception:
    return {}, False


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


def available_validators(instruction: str, index: str) -> list[str]:
  """Do not promote an explicitly unavailable oracle to a mandatory tool."""
  scripts = discover_validators(index)
  if re.search(r"\bno oracle (?:is |will be )?(?:served|available)\b|"
               r"\boracle\b.{0,60}\b(?:unusable|disabled|not available|cannot connect)\b|"
               r"\bno verifier,? oracle\b", instruction, re.I):
    scripts = [p for p in scripts if "oracle" not in os.path.basename(p).lower()]
  return scripts


class Recon:
  def __init__(self) -> None:
    self.preview_cache: dict[tuple[str, str], str] = {}
    self.last_inventory: dict[str, tuple[str, dict, str]] = {}
    self.index = ""
    self.tools = ""
    self.hints: list[str] = []
    self.validators: list[str] = []
    self.mcp: dict[str, MCP] = {}
    self.mcp_catalog = ""
    self.baseline: dict[str, dict[str, Any]] = {}
    self.baseline_ok = False
    self.baseline_path = ""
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
  r.validators = available_validators(session.instruction, r.index)
  r.baseline, snap_ok = await snapshot_ex(session, r.hints)
  # v3.12 r3: the snapshot's own success flag decides; no second snapshot run (which could time out again).
  r.baseline_ok = snap_ok
  if snap_ok:
    try:
      payload = json.dumps({p: i.get("h") for p, i in r.baseline.items()}).encode("utf-8")
      w = await session.write_bytes(BASELINE_FILE, payload)
      if isinstance(w, dict) and w.get("ok") is False:
        r.baseline_ok = False
      else:
        r.baseline_path = BASELINE_FILE
    except Cancelled:
      raise
    except Exception:
      r.baseline_ok = False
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

def geometry_plan(data):
  """Bounded integer-grid optimizers. Never write into the task workspace."""
  def integer(n):
    if type(n) is not int or abs(n) > 10**12:
      raise ValueError("use bounded integer coordinates in one consistent unit")
    return n

  def rows(key, width, limit):
    raw = data[key]
    if not isinstance(raw, list) or len(raw) > limit:
      raise ValueError(f"{key} must be a list of at most {limit} rows")
    out = []
    for row in raw:
      if not isinstance(row, list) or len(row) != width:
        raise ValueError(f"{key} needs {width} numbers per row")
      row = tuple(map(integer, row))
      if (width == 2 and row[0] > row[1]) or (width == 6 and any(row[i] >= row[i+3] for i in range(3))):
        raise ValueError("inverted interval or non-positive box size")
      out.append(row)
    return out

  if not isinstance(data, dict):
    raise ValueError("expected an object")
  if data.get("mode") == "cover":
    if set(data) != {"mode", "windows", "allowed"}:
      raise ValueError("cover requires windows and allowed")
    # Earliest deadline first. Replacing any feasible first hit by the
    # rightmost allowed hit in this window preserves every later window it hit.
    from bisect import bisect_right
    allowed = sorted(rows("allowed", 2, 5000))
    union = []
    for left, right in allowed:
      if union and left <= union[-1][1] + 1:
        union[-1] = (union[-1][0], max(right, union[-1][1]))
      else:
        union.append((left, right))
    starts = [l for l, r in union]
    hits = []
    windows = rows("windows", 2, 5000)
    for idx, (left, right) in sorted(enumerate(windows), key=lambda r:r[1][1]):
      if hits and hits[-1] >= left:
        continue
      pos = bisect_right(starts, right) - 1
      if pos < 0 or union[pos][1] < left:
        return {"feasible": False, "unreachable_window_index": idx}
      hits.append(min(right, union[pos][1]))
    return {"feasible": True, "centers": hits, "count": len(hits),
            "scope": "One-dimensional coverage only. Check full run lengths, connections and clearances."}
  if data.get("mode") != "shift" or set(data) != {"mode","moving","fixed","axis","bounds","gap"}:
    raise ValueError("shift requires moving, fixed, axis, bounds and gap")
  moving, fixed = rows("moving", 6, 300), rows("fixed", 6, 5000)
  if not moving or len(moving) * len(fixed) > 100000:
    raise ValueError("provide a moving group and at most 100000 cross-group pairs")
  axis, gap = integer(data["axis"]), integer(data["gap"])
  bounds = data["bounds"]
  if axis not in (0,1,2) or gap < 0 or not isinstance(bounds,list) or len(bounds) != 2:
    raise ValueError("bad axis, gap or displacement bounds")
  lo, hi = map(integer, bounds)
  if lo > hi:
    raise ValueError("displacement bounds reversed")
  cross = [i for i in range(3) if i != axis]
  # A fixed box forbids an open interval of shifts when there is
  # insufficient separation on both other axes. Endpoints are legal.
  bad = []
  for a in moving:
    for b in fixed:
      if any(a[i+3] + gap <= b[i] or b[i+3] + gap <= a[i] for i in cross):
        continue
      l = max(lo, b[axis] - gap - a[axis+3] + 1)
      r = min(hi, b[axis+3] + gap - a[axis] - 1)
      if l <= r:
        bad.append((l,r))
  free = []
  start = lo
  for left, right in sorted(bad):
    if left > start:
      free.append((start,left-1))
    start = max(start, right+1)
  if start <= hi:
    free.append((start,hi))
  if not free:
    return {"feasible": False, "reason": "No allowed translation on this axis."}
  best = min((max(l, min(0,r)) for l,r in free), key=lambda d:(abs(d),d))
  return {"feasible": True, "axis": axis, "shift": best, "segments": len(free),
          "scope": "Moving versus fixed only. Verify internal clashes, boundaries, schedule and connectivity."}


GEOMETRY = fn("geometry_plan",
    "Read-only integer grid optimizer. Supply JSON text or a JSON file path, one consistent unit. "
    'For movable items only: {"mode":"shift","moving":[[xmin,ymin,zmin,xmax,ymax,zmax]],'
    '"fixed":[...],"axis":1,"bounds":[minShift,maxShift],"gap":0}. '
    "Returns nearest feasible common displacement on X=0,Y=1,Z=2 versus fixed boxes. "
    "Derive bounds from permitted travel. Never move fixed drawing locations. "
    'For parallel routes: {"mode":"cover","windows":[[lo,hi],...],"allowed":[[lo,hi],...]}. '
    "Returns fewest center positions hitting every inclusive window within allowed ranges. "
    "Verify final solids, constraints and connectivity independently.",
    {"problem": {"type": "string", "description": "JSON object as text or path"}}, ["problem"])


WORK_TOOLS = [SHELL, READ, WRITE, EDIT, IMAGE, STATUS]
READ_ONLY_TOOLS = [SHELL, READ, IMAGE, STATUS]

BUILTIN_TOOL_NAMES = frozenset({
    "shell", "read_file", "read", "write_file", "write", "edit_file", "edit",
    "list_files", "view_image", "geometry_plan", "deliverable_status", "mcp_call", "mcp_describe", "mcp_bind_tools",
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
                            # v3.12: buildings stacked vertically (e.g. podium + tower) share a footprint but do not clash
                            if None not in (az0, az1, bz0, bz1) and (min(az1, bz1) - max(az0, bz0)) < -eps:
                                continue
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
    except zipfile.BadZipFile as e:
        info += "  archive: CORRUPT " + str(e)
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
# v3.12 r2: root-level files are inspected only if they are delivered, i.e. new or modified since the
# recon baseline (passed as a trailing "PLE_BASELINE:<json {realpath: sha256[:16]}>" argument). Read-only
# inputs shipped in the workdir root (task files, background IFCs, templates) are skipped, so a broken
# input can never block PASS. Without a baseline argument every root file is inspected (legacy call).
# v3.12 r3: the baseline is passed as "PLE_BASELINE_FILE:<path>" (a JSON file written once by recon), so a
# large baseline cannot exceed the per-argument limit (MAX_ARG_STRLEN, 128 KiB). "PLE_BASELINE_SKIP" disables
# the root fallback (untrusted baseline: v3.9 behaviour). "PLE_BASELINE:<json>" is still accepted.
_baseline = None
_root_skip = False
for _a in sys.argv[1:]:
    if _a == "PLE_BASELINE_SKIP":
        _root_skip = True
    elif _a.startswith("PLE_BASELINE_FILE:"):
        try:
            with open(_a[len("PLE_BASELINE_FILE:"):]) as _fh:
                _baseline = json.load(_fh)
        except Exception:
            _root_skip = True
    elif _a.startswith("PLE_BASELINE:"):
        try:
            _baseline = json.loads(_a[len("PLE_BASELINE:"):])
        except Exception:
            _root_skip = True

def _root_delivered(p):
    if _root_skip:
        return False
    if not isinstance(_baseline, dict):
        return True
    # snapshot keys are <realpath(root)>/<name>, so a symlinked file keeps its own name
    _k = os.path.join(os.path.realpath(os.path.dirname(p)), os.path.basename(p))
    if _k in _baseline:
        prev = _baseline[_k]
    elif p in _baseline:
        prev = _baseline[p]
    else:
        prev = _baseline.get(os.path.realpath(p))
    if prev is None:
        return True
    try:
        import hashlib
        h = hashlib.sha256()
        with open(p, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()[:16] != prev
    except OSError:
        return False

for f in sorted(os.listdir(roots[0])) if roots else []:
    p = os.path.join(roots[0], f)
    if os.path.isfile(p) and f.lower().endswith((".docx", ".xlsx", ".pdf", ".zip", ".ifc", ".md", ".csv")) and p not in seen:
        if _root_delivered(p):
            show(p)
if not seen:
    print("(no deliverable files found yet)")
'''


async def deliverable_status(session: Session, rc: Recon) -> str:
  wd = session.workdir
  roots = [wd] + [p for p in ("/filesystem", "/app") if p != wd]
  # v3.12 r3: untrusted baseline -> skip the root fallback (v3.9 behaviour) instead of scanning all root inputs
  base_arg = " " + shlex.quote("PLE_BASELINE_FILE:" + rc.baseline_path if rc.baseline_ok and rc.baseline_path else "PLE_BASELINE_SKIP")
  cmd = (
      "python3 -c " + shlex.quote(STATUS_SCRIPT) + " " + shlex.quote(json.dumps(rc.hints))
      + " " + " ".join(shlex.quote(x) for x in roots) + base_arg
  )
  res = await session.exec(cmd + " 2>&1", timeout_sec=120)
  return _clip_diagnostics(str(res.get("output") or ""), 8000)


# Only for newly produced, self-contained IFC programs with an explicit one-path CLI.
# Like other tools this runs in the isolated task container, never in the model server.
IFC_REPLAY_SCRIPT = r"""
import collections, hashlib, json, os, pathlib, subprocess, sys, tempfile
src = pathlib.Path(sys.argv[1])
if src.is_symlink() or not src.is_file() or src.stat().st_size > 4*1024*1024:
    sys.exit("Cannot verify generator path or size")
data = src.read_bytes()
if hashlib.sha256(data).hexdigest()[:16] != sys.argv[2]:
    sys.exit("Generator changed after snapshot")
import ifcopenshell
from ifcopenshell import validate
with tempfile.TemporaryDirectory(prefix="ple-ifc-") as tmp:
    script = pathlib.Path(tmp, "generate.py")
    script.write_bytes(data)
    dest = pathlib.Path(tmp, "result.ifc")
    # No shell, absolute output path, no extra files in the submission.
    try:
        run = subprocess.run([sys.executable, "-B", str(script), str(dest)], cwd=tmp,
                             timeout=60, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        sys.exit("Generation exceeded replay budget")
    if run.returncode:
        sys.exit("Generator exited %s in scratch. Check the specified CLI in the project." % run.returncode)
    if dest.is_symlink() or not dest.is_file() or not dest.stat().st_size:
        print("IFC REPLAY ERROR: the single-output command produced no nonempty IFC at argv[1]")
        sys.exit(0)
    if dest.stat().st_size > 64*1024*1024:
        sys.exit("IFC exceeds preview size limit")
    try:
        model = ifcopenshell.open(str(dest))
    except Exception as exc:
        print("IFC REPLAY ERROR: could not reopen generated IFC:", str(exc)[:240])
        sys.exit(0)
    elements = model.by_type("IfcElement")
    counts = collections.Counter((x.is_a(), " ".join(str(x.ObjectType or "-").split())[:64])
                                 for x in elements)
    inventory = [[kind, role, n] for (kind,role),n in counts.most_common(32)]
    print("IFC inventory (class, object type, count):", json.dumps(inventory),
          "groups omitted:", max(0,len(counts)-32), flush=True)
    # Exact occupied solids, not just equal axis-aligned bounding boxes. Limit the
    # check to a single block in the body, and compare in the same world context.
    # Nested assemblies can intentionally reuse a solid, so this is advisory.
    try:
        import itertools
        import numpy as np
        from ifcopenshell.util.placement import get_local_placement, get_axis2placement
        groups = {}
        boxes = collections.defaultdict(list)
        checked = 0
        for item in elements[:4000]:
            try:
                bodies = [rep for rep in item.Representation.Representations
                          if str(rep.RepresentationIdentifier).lower() == "body"]
                if len(bodies) != 1 or len(bodies[0].Items) != 1:
                    continue
                rep = bodies[0]
                block = rep.Items[0]
                if not item.ObjectPlacement.is_a("IfcLocalPlacement"):
                    continue
                matrix = get_local_placement(item.ObjectPlacement)
                if block.is_a("IfcBlock"):
                    sizes = (block.XLength, block.YLength, block.ZLength)
                    if not all(np.isfinite(x) and x > 0 for x in sizes):
                        continue
                    matrix = matrix @ get_axis2placement(block.Position)
                    local = np.array([(*xyz, 1.) for xyz in itertools.product(*[(0., x) for x in sizes])])
                elif block.is_a() == "IfcExtrudedAreaSolid":
                    # Exact rectangular prisms only. Rounded, hollow and tapered
                    # profiles or non-normal sweeps have different occupied volumes.
                    profile = block.SweptArea
                    if profile.is_a() != "IfcRectangleProfileDef" or profile.ProfileType != "AREA":
                        continue
                    dx, dy, depth = profile.XDim, profile.YDim, block.Depth
                    direction = np.array(block.ExtrudedDirection.DirectionRatios)
                    if (not all(np.isfinite(x) and x > 0 for x in (dx, dy, depth))
                            or direction.shape != (3,) or not np.isfinite(direction).all()
                            or np.any(direction[:2] != 0) or direction[2] == 0):
                        continue
                    if block.Position is not None:
                        matrix = matrix @ get_axis2placement(block.Position)
                    if profile.Position is not None:
                        matrix = matrix @ get_axis2placement(profile.Position)
                    local = np.array([(x, y, z, 1.) for x, y, z in itertools.product(
                        (-dx/2, dx/2), (-dy/2, dy/2), (0., np.sign(direction[2])*depth))])
                else:
                    continue
                points = (local @ matrix.T)[:, :3]
                if not np.all(np.isfinite(points)):
                    continue
                corners = frozenset(map(tuple, np.round(points, 6)))
                if len(corners) != 8:
                    continue
                key = (rep.ContextOfItems.id(), corners)
                groups.setdefault(key, []).append(item.id())
                checked += 1
                # A world-aligned solid has all eight combinations of two
                # coordinates per axis. Do not treat a rotated envelope as solid.
                if all(len({p[i] for p in corners}) == 2 for i in range(3)):
                    boxes[key[0]].append((points.min(0), points.max(0), item.id(), corners))
            except Exception:
                continue
        shared = [ids for ids in groups.values() if len(ids) > 1]
        if shared:
            pairs = sum(len(g)*(len(g)-1)//2 for g in shared)
            print("IFC COINCIDENT BLOCKS:", pairs, "pair(s) with matching world corners.",
                  "Example STEP IDs:", [ids[:4] for ids in shared[:6]], flush=True)
        if checked:
            print("Checked exact block and rectangular prism coincidences for %d of %d elements." %
                  (checked, len(elements)), flush=True)
        # Count only positive penetration beyond rounding/context precision.
        # Distinct assembly components may deliberately share material.
        hits, examples = 0, []
        for context, records in boxes.items():
            if len(records) < 2:
                continue
            eps = max(1e-6, float(getattr(model.by_id(context), "Precision", None) or 0))
            records.sort(key=lambda row: row[0][0])
            lo = np.array([row[0] for row in records])
            hi = np.array([row[1] for row in records])
            ends = np.searchsorted(lo[:, 0], hi[:, 0] - eps)
            labels = {}
            gid = np.array([labels.setdefault(row[3], len(labels)) for row in records])
            for i, stop in enumerate(ends):
                if stop <= i + 1:
                    continue
                window = slice(i + 1, stop)
                depths = np.minimum(hi[i], hi[window]) - np.maximum(lo[i], lo[window])
                match = np.flatnonzero((gid[window] != gid[i]) & (depths > eps).all(axis=1))
                hits += len(match)
                for offset in match[:6-len(examples)]:
                    j = i + 1 + offset
                    examples.append([records[i][2], records[j][2], depths[offset].round(6).tolist()])
        if hits:
            print("IFC BLOCK OVERLAPS:", hits, "pair(s) excluding coincidences.",
                  "STEP IDs and XYZ intersection sizes in model units:", examples, flush=True)
        if boxes:
            print("Checked %d world-axis-aligned blocks for additional overlaps. "
                  "Check other shapes, clearances and connections separately." %
                  sum(map(len, boxes.values())), flush=True)
    except Exception:
        print("Single-solid check unavailable. Inspect geometry separately.", flush=True)
    log = validate.json_logger()
    validate.validate(model, log, express_rules=True)
    errors = [s for s in log.statements if str(s.get("level","error")).lower() == "error"]
    if errors:
        rules = collections.Counter(str(s.get("attribute") or "schema") for s in errors)
        print("IFC REPLAY ERROR: %d strict validation errors" % len(errors), rules.most_common(8))
        for rule,_ in rules.most_common(4):
            s = next(s for s in errors if str(s.get("attribute") or "schema")==rule)
            print(rule, " ".join(s.get("message","").split())[:300])
    else:
        print("Strict IFC check: 0 errors. Independently reconcile quantities, clearances and connectivity.")
"""


def ifc_generator(instruction: str, paths: list[str]) -> str | None:
  """Recognize a narrow explicit contract. Never guess a CLI from a filename."""
  if not re.search(r"\bself[- ]contained\b", instruction, re.I):
    return None
  if not re.search(r"\bIFC(?:2X3|4\w*)?\b", instruction, re.I):
    return None
  if not re.search(r"sys\.argv\[1\]", instruction) or re.search(r"argv\[(?:[2-9]|\d{2,})\]", instruction):
    return None
  names = {s for s in PATH_RE.findall(instruction) if s.lower().endswith(".py")}
  if len(names) != 1:
    return None
  name = os.path.normpath(names.pop())
  matches = [p for p in paths if p == name or (not os.path.isabs(name) and p.endswith("/" + name))]
  return matches[0] if len(matches) == 1 else None


def inventory_delta(rc: Recon, key: tuple[str, str], report: str) -> str:
  """Compare consecutive complete snapshots of one generator, including cache hits."""
  path, digest = key
  prefix = "IFC inventory (class, object type, count): "
  line = next((s for s in report.splitlines() if s.startswith(prefix)), "")
  if not line.endswith(" groups omitted: 0"):
    return report
  try:
    rows = json.loads(line[len(prefix):-len(" groups omitted: 0")])
    if not isinstance(rows, list):
      return report
    counts = {(kind, label): int(n) for kind, label, n in rows}
  except (TypeError, ValueError):
    return report
  prev, old, note = rc.last_inventory.get(path, (None, {}, ""))
  if digest != prev:
    lost = [[kind, label, n, counts.get((kind, label), 0)] for (kind,label), n in old.items()
            if counts.get((kind, label), 0) < n]
    note = ("\nIFC COUNT DROP (class, type, previous, current): " +
            json.dumps(lost[:8]) if lost else "")
    rc.last_inventory[path] = (digest, counts, note)
  return report + note


def spatial_review(status: str) -> str:
  """One bounded review can cover both lost types and duplicate solids."""
  clues = [line[:600] for line in status.splitlines()
           if line.startswith(("IFC COUNT DROP (", "IFC COINCIDENT BLOCKS:", "IFC BLOCK OVERLAPS:"))]
  if not clues:
    return ""
  return ("\n" + "\n".join(clues[:3]) +
          "\nCheck changed types against the issued schedule and inspect the world coordinates. "
          "Reclassification and shared assembly geometry can be intentional. "
          "Do not copy coordinates from an earlier layout without checking for collisions. "
          "Resolve confirmed issues and identify any remaining uncertainty.")


async def replay_ifc(session: Session, rc: Recon, delivered: list[str], current: dict) -> str:
  if not rc.baseline_ok:
    return ""
  source = ifc_generator(session.instruction, delivered)
  if not source:
    return ""
  digest = current.get(source, {}).get("h")
  if not digest or rc.baseline.get(source, {}).get("h") == digest:
    return ""
  key = (source, digest)
  if key in rc.preview_cache:
    return inventory_delta(rc, key, rc.preview_cache[key])
  left = session.time_left()
  if left is not None and left < 120:
    return "IFC replay incomplete: insufficient time. Verify manually."
  cmd = shlex.join(["python3", "-c", IFC_REPLAY_SCRIPT, source, digest])
  res = await session.exec(cmd + " 2>&1", timeout_sec=100)
  out = str(res.get("output") or "").strip()
  if res.get("timed_out") or res.get("exit_code") != 0 or not out:
    return "IFC replay incomplete. Check the exact CLI and strict schema manually. " + clip(out, 900)
  report = _clip_diagnostics(out, 3800)
  rc.preview_cache[key] = report
  return inventory_delta(rc, key, report)


def inventory_discrepancies(summary: str, status: str) -> str:
  """Point the reviewer to quantity claims. Labels can differ, so never gate on a name alone."""
  if "IFC inventory (class, object type, count):" not in status:
    return ""
  claims = []
  for match in re.finditer(r"\b[1-9]\d{0,5}[ \t]+[A-Z][A-Z0-9]{1,14}s\b", summary):
    left = summary[max(0, match.start()-48):match.start()]
    right = summary[match.end():match.end()+40]
    # Common explicit denials should not themselves trigger another correction.
    if re.search(r"\b(?:missing|omitted|lack|unverified|could not verify|unable to confirm)[: *]*$", left, re.I):
      continue
    if re.match(r"^(?:\s+(?:are|were))?\s+(?:absent|unverified|missing|not (?:found|verified|included))\b", right, re.I):
      continue
    claims.append(match[0])
  if not claims:
    return ""
  line = next((ln for ln in status.splitlines() if ln.startswith("IFC inventory (class, object type, count):")), "")
  try:
    rows, _ = json.JSONDecoder().raw_decode(line.split(": ", 1)[1])
    counts = {}
    for _, label, n in rows:
      counts[label.upper()] = counts.get(label.upper(), 0) + int(n)
  except (ValueError, TypeError, IndexError, AttributeError):
    return ""
  notes = []
  for claim in dict.fromkeys(claims[:12]):
    qty, plural = claim.split()
    count = counts.get(plural[:-1], 0)
    if count != int(qty):
      notes.append(f"{claim} claimed, {count} matching elements in displayed ObjectTypes")
  return " | ".join(notes)


def inventory_claims(summary: str, status: str) -> str:
  detail = inventory_discrepancies(summary, status)
  if not detail:
    return ""
  return ("\nInventory review required: " + detail +
          ". An alias or omitted group can explain a difference. Inspect the IFC and source "
          "schedule. Resolve discrepancies before PASS or correct the unsupported claims.")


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
  # Include changed empty/stub outputs, but never block on defects in unchanged source files.
  for p, i in current.items():
    if i.get("loc") and p not in targets and rc.baseline.get(p, {}).get("h") != i.get("h"):
      targets.append(p)
  try:
    replay = await replay_ifc(session, rc, delivered, current)
    if replay:
      lines.append(replay)
  except Cancelled:
    raise
  except Exception as exc:
    lines.append(f"IFC replay incomplete: {exc}. Review manually.")
  wd = session.workdir
  roots = [wd] + [p for p in ("/filesystem", "/app") if p != wd]
  cmd = (
      "python3 -c " + shlex.quote(HYGIENE_SCRIPT) + " " + shlex.quote(json.dumps(targets[:80]))
      + " " + " ".join(shlex.quote(x) for x in roots)
  )
  if any(path.lower().endswith(".zip") for path in targets):
    contract = archive_contract(session.instruction)
    matches = [p for p in targets[:80] if os.path.basename(p) == contract.get("archive")]
    if len(matches) == 1:
      cmd += " " + shlex.quote("PLE_ARCHIVE:" + json.dumps(dict(contract, path=matches[0])))
  try:
    res = await session.exec(cmd + " 2>&1", timeout_sec=180)
    lines.append(_clip_diagnostics(str(res.get("output") or "").strip(), 4000))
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
    if re.search(r"\b(?:IFC(?:4\w*)?|routing|route|clearances?|layout|clashes|clash|spacing|placement)\b",
                 str(getattr(self.s, "instruction", "")), re.I):
      tools.append(GEOMETRY)
    if self.rc.mcp:
      total_mcp = sum(len(c.tools) for c in self.rc.mcp.values())
      if self.mcp_projected:
        # v3.12 r2: fixed MCP tools first, bound tools appended after them, so binding a new tool only
        # extends the tail of the tools array and the cached prompt prefix stays stable.
        tools += [MCP_CALL, MCP_SCHEMA, MCP_BIND]
        tools += [self.mcp_native[n] for n in self.mcp_bound]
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
      if name == "geometry_plan":
        raw = args.get("problem")
        if not isinstance(raw, str) or not raw.strip():
          return "error: provide problem JSON or a path"
        if not raw.lstrip().startswith("{"):
          blob, _ = await self.s.read_bytes(raw)
          if not blob or len(blob) > 512000:
            return "error: expected a readable JSON file of at most 512000 bytes"
          raw = blob.decode("utf-8")
        if len(raw) > 512000:
          return "error: problem too large"
        result = await asyncio.to_thread(geometry_plan, json.loads(raw))
        if result.get("count",0) > 1000:
          return "error: more than 1000 positions needed, solve in task code"
        return json.dumps(result)
      if name == "deliverable_status":
        base = await deliverable_status(self.s, self.rc)
        report, _ = await delivery_report(self.s, self.rc)
        return base + "\n" + report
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
  # v3.12 r3: also step back over user turns so the kept tail never starts with a user message right after messages[1]
  while tail_start > 2 and messages[tail_start].get("role") in ("tool", "user"):
    tail_start -= 1
  if tail_start > 2:
    dropped = messages[2:tail_start]
    dropped_chars = size_of(dropped)
    notice_text = f"[harness] {len(dropped)} earlier conversation turns were dropped to stay within the model context window. Continue from the current workspace state."
    # v3.12 r2: merge the notice into the initial user task message instead of inserting a second
    # consecutive user message after it.
    first = head[1] if len(head) > 1 else None
    if first is not None and first.get("role") == "user" and isinstance(first.get("content"), str):
      if notice_text not in first["content"]:
        first["content"] = first["content"] + "\n\n" + notice_text
      messages[2:tail_start] = []
    elif first is not None and first.get("role") == "user" and isinstance(first.get("content"), list):
      if not any(isinstance(b, dict) and b.get("text") == notice_text for b in first["content"]):
        first["content"] = list(first["content"]) + [{"type": "text", "text": notice_text}]
      messages[2:tail_start] = []
    else:
      messages[2:tail_start] = [{"role": "user", "content": notice_text}]
    removed += max(0, dropped_chars - len(notice_text))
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


def stagnant_observation(calls, results):
  """Only static inspections can trigger a one-turn change of tools."""
  if len(calls) != 1 or len(results) != 1:
    return None
  name, args, error = Agent._parse_call(calls[0])
  if error or name not in {"shell", "read_file", "deliverable_status"}:
    return None
  if name == "shell":
    command = args.get("command")
    if not isinstance(command, str) or not re.fullmatch(
        r"[ \t]*(?:pwd|ls(?:[ \t]+[\w./-]+)*)[ \t]*", command):
      return None
  return (name, json.dumps(args, sort_keys=True), results[0]["content"])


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
        results.append({"role": "tool", "tool_call_id": call["id"], "content": res or "(no output)"})
        i += 1
    return results

  async def run(self, messages: list[dict[str, Any]], read_only: bool, until: float | None, label: str, final: bool = False, watch: "DeliveryWatch | None" = None, phase_steps: int | None = None) -> str:
    """Tool loop until the model replies without tool calls, or time/steps run out."""
    specs = self.tools.specs(read_only)
    last_text = ""
    nudges = 0
    warned = False
    last_observation = None
    same_observation = 0
    pause_once = None
    redirects = 0
    last_call_sig = ""
    dup_streak = 0
    self.last_error = None
    phase_start = self.steps
    last_tok_compact_call = self.budget.calls
    tok_compact_floor: int | None = None  # v3.12: prompt_tokens level after the last effective token-triggered compaction
    tok_floor_pending = False  # v3.12 r2: capture the floor from the first prompt AFTER the compaction
    char_compact_floor: int | None = None  # v3.12 r2: char size after the last effective char-triggered compaction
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
      if tok_floor_pending:
        # last_prompt_tokens now reflects the prompt sent after the compaction
        tok_floor_pending = False
        tok_compact_floor = self.budget.last_prompt_tokens if self.budget.last_prompt_tokens >= PROMPT_TOKEN_COMPACT_THRESHOLD else None
      cur_chars = size_of(messages)
      need_char_compact = cur_chars > CONTEXT_CHARS and (
          char_compact_floor is None or cur_chars >= char_compact_floor + CHAR_COMPACT_HYSTERESIS
      )
      if cur_chars <= CONTEXT_CHARS:
        char_compact_floor = None
      need_tok_compact = (
          PROMPT_TOKEN_COMPACT_THRESHOLD > 0
          and self.budget.last_prompt_tokens >= PROMPT_TOKEN_COMPACT_THRESHOLD
          and self.budget.calls > last_tok_compact_call
          # hysteresis: after an effective compaction, wait until the prompt grew by another 100K tokens,
          # so a prompt that stays just above the threshold does not rewrite history on every step
          and (
              tok_compact_floor is None
              or self.budget.last_prompt_tokens >= min(tok_compact_floor + 100_000, TOK_COMPACT_CEILING)
          )
      )
      if need_char_compact or need_tok_compact:
        removed = compact(messages)
        if removed == 0 and (need_tok_compact or size_of(messages) > CONTEXT_CHARS):
          removed = compact(messages, keep_recent=2, cut=400)
        if need_tok_compact:
          last_tok_compact_call = self.budget.calls
          if removed > 0:
            tok_floor_pending = True  # captured at the top of the next iteration, after the next chat
          # removed == 0 (nothing compactable yet): keep the previous floor; retried on the next call
        if need_char_compact:
          char_compact_floor = size_of(messages) if removed > 0 else cur_chars
        if removed > 0:
          reason = f"prompt_tokens={self.budget.last_prompt_tokens}" if need_tok_compact else f"chars={size_of(messages)}"
          await self.s.log(f"{label}: proactively compacted context ({reason}), removed {removed} chars")
      if watch is not None and not read_only and not ABLATION_BARE:
        directive = await watch.check(self.steps)
        if directive:
          messages.append({"role": "user", "content": directive})
      near_time = until is not None and time.monotonic() > until - WRAP_UP_SEC
      near_steps = phase_steps is not None and phase_steps >= 6 and phase_used >= phase_steps - 3
      if not warned and (near_time or near_steps):
        warned = True
        messages.append({"role": "user", "content": "Time or step budget for this phase is nearly up. Make sure every deliverable is written in its final form now, then reply with your summary."})
      offered = specs
      if pause_once:
        offered = [t for t in specs if t.get("function", {}).get("name") != pause_once] or specs
        pause_once = None
      try:
        reply = await self.model.chat(messages, offered, until)
      except ModelError as exc:
        if exc.context_full:
          removed1 = compact(messages, keep_recent=4, cut=300)
          await self.s.log(f"{label}: context full; compacted {removed1} chars and retrying")
          try:
            reply = await self.model.chat(messages, offered, until)
          except ModelError as exc2:
            if exc2.context_full:
              removed2 = _compact_aggressive(messages)
              await self.s.log(f"{label}: context still full; aggressive compaction removed {removed2} chars and retrying")
              try:
                reply = await self.model.chat(messages, offered, until)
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
      observation = stagnant_observation(calls, tool_msgs)
      same_observation = same_observation + 1 if observation and last_observation == observation else 1
      last_observation = observation
      if same_observation == 3 and redirects < 2 and not ABLATION_BARE and len(specs) > 1:
        pause_once = observation[0]
        redirects += 1
        suggestion = ("Use the evidence already gathered to finish the plan or review, or examine a different source."
                      if read_only else
                      "Read the governing input directly, write the requested artifact, or fix a specific defect. "
                      "If blocked, explain exactly what is missing.")
        tool_msgs[-1]["content"] += (
            f"\n[harness] Three identical {pause_once} observations. This tool is paused for one turn. " + suggestion)
        await self.s.log(f"{label}: paused {pause_once} for one turn after three unchanged observations")
      elif dup_streak >= 3 and tool_msgs:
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
  if rc.hints:
    parts.append("## File names in the instruction that look like deliverables (verify against the instruction)\n" + "\n".join(rc.hints))
  package = archive_contract(getattr(session, "instruction", ""))
  if package:
    location = " at the archive root" if package["root_only"] else ""
    parts.append("## Required files identified inside " + package["archive"] + location +
                 " (check the brief for further deliverables and formats)\n" + ", ".join(package["members"]))
  if rc.validators:
    parts.append(
        "## Task-provided validator / verifier / oracle scripts discovered in the workspace\n"
        + "\n".join(f"- {v}" for v in rc.validators)
        + "\nInspect relevant local validators before use. Run the checks the task permits, then resolve their findings. Respect the brief's limits on verifier access."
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
  hits = det_error_hits(status)
  lines = [
      ln.strip() for ln in status.splitlines()
      if "CONTRACT VERIFICATION ERROR" in ln or any(tok in ln for tok in DET_ERROR_TOKENS)
      or any(rx.search(ln) for rx in DET_LINE_RES)
  ]
  if not hits:
    return f"{label}: PASS (no CONTRACT VERIFICATION ERROR or deterministic error tokens)"
  detail = " | ".join(dict.fromkeys(lines))
  return f"{label}: FAILURE surfaced: tokens={hits}; " + clip(detail, 1500)


# v3.12: "UNIT SCALE WARNING:" is advisory (it fires on valid metric site models placed in survey/UTM
# coordinates); it is still shown to the reviewer, but no longer blocks PASS by itself.
DET_ERROR_TOKENS = ("ARCHIVE CONTRACT ERROR:", "IFC REPLAY ERROR:", "IFC STEP ERROR:", "IFC OPEN ERROR:", "IFC VALIDATE ERROR:", "IFC OVERLAP WARNING:", "SYNTAX ERROR:", "ZERO-BYTE FILE ERROR:", "CORRUPT FILE ERROR:", "HEADER-ONLY SHEET ERROR:", "FORMULA ERROR:", "IFC EXPRESS ERROR:", "IFC REPRESENTATION ERROR:", "IFC EMPTY GEOMETRY ERROR:", "CONTRACT VERIFICATION ERROR:")
# Only STATUS_SCRIPT prints these, on its "<path>  <n> bytes ..." lines; anchoring keeps free text such as
# /tmp/ple_verify_all.py stdout (e.g. "Checked CORRUPT archives: 0") from counting as a deterministic error.
DET_LINE_RES = (
    re.compile(r"^.+?\s{2}\d+ bytes\b.*\barchive: CORRUPT\b"),
    re.compile(r"^.+?\s{2}\d+ bytes\b.*\bpy_compile: FAIL\b"),
)


def det_error_hits(status: str) -> list[str]:
  """Deterministic error tokens present in a deliverable status (hard blockers only)."""
  # v3.12 r2: stdout of a passing /tmp/ple_verify_all.py run is the contract's own report and may quote
  # token-like words; it is not scanned. Output after CONTRACT VERIFICATION ERROR/timeout still counts.
  scan_lines = []
  in_pass_stdout = False
  for ln in status.splitlines():
    if ln.startswith("CONTRACT VERIFICATION PASS:"):
      in_pass_stdout = True
      continue
    if ln.startswith(("CONTRACT VERIFICATION ERROR:", "hygiene checked:", "New or modified real deliverable", "NO new or modified real deliverable")):
      in_pass_stdout = False
    if not in_pass_stdout:
      scan_lines.append(ln)
  scanned = "\n".join(scan_lines)
  hits = [tok for tok in DET_ERROR_TOKENS if tok in scanned]
  # Only this harness emits the compact marker after classifying untruncated
  # diagnostic text. The contract pass-stdout exclusion above still applies.
  for ln in scan_lines:
    if ln.startswith("PLE_CLIPPED_DIAGNOSTICS: "):
      try:
        preserved = json.loads(ln.split(": ", 1)[1])
      except ValueError:
        continue
      if isinstance(preserved, list):
        for tok in DET_ERROR_TOKENS + ("CORRUPT ", "py_compile: FAIL"):
          if tok in preserved and tok not in hits:
            hits.append(tok)
  for ln in scan_lines:
    for rx, label in zip(DET_LINE_RES, ("CORRUPT ", "py_compile: FAIL")):
      if rx.search(ln) and label not in hits:
        hits.append(label)
  return hits


def has_det_error(status: str) -> bool:
  return bool(det_error_hits(status))


def _clip_diagnostics(text: str, limit: int) -> str:
  """Keep gate decisions invariant when textual diagnostics are shortened."""
  if len(text) <= limit:
    return text
  # Classify before clipping: a diagnostic can otherwise disappear from the
  # middle of several thousand characters of file listings or advisory output.
  report = clip(text, limit)
  hits = det_error_hits(text)
  clipped_hits = set(det_error_hits(report))
  lost = [tok for tok in hits if tok not in clipped_hits]
  if lost:
    report += "\nPLE_CLIPPED_DIAGNOSTICS: " + json.dumps(lost)
  # Preserve the missing-deliverable trigger even if its details were clipped.
  if ("MISSING:" in text and "MISSING:" not in report):
    report += "\nMISSING: one or more required-path diagnostics omitted by clipping; rerun status for details"
  if "no deliverable files found" in text and "no deliverable files found" not in report:
    report += "\n(no deliverable files found yet)"
  return report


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
  agent = Agent(session, model, tools, budget)
  task = session.instruction
  ctx = context_block(session, rc)
  total = (session.deadline - session.started) if session.deadline else None
  long_task = total is None or total > 900

  if ABLATION_BARE:
    await session.log("ablation: PLE_ABLATION=bare (dev-only): plan, deterministic gates and review/fix disabled")

  plan = ""
  if long_task and not ABLATION_BARE:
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
          + ("\nFor drawings, read all governing sheets with view_image and record identifiers, dimensions, "
             "units, orientation and sheet references before placing objects. Keep issued locations fixed. "
             "Use geometry_plan for permitted translations or parallel branch coverage. Test the final "
             "output for intersections, end-to-end connections and full required coverage."
             if GEOMETRY in tools.specs(False) else "")
          + (f"\n\n# Plan from the planning engineer\n{plan}" if plan else "")
          + "\n\nStart by confirming the deliverables and their exact paths, then produce a complete first version early. If helpful, write a fast standalone constraint checker at /tmp/ple_verify_all.py (exit 0 on pass, non-zero on failure) — the harness runs it automatically in deterministic hygiene gates."
      )},
  ]
  watch = DeliveryWatch(session, rc, total)
  summary = await agent.run(work, False, work_until, "work", final=True, watch=watch, phase_steps=WORK_MAX_STEPS)
  delivered = await watch.refresh()
  if ABLATION_BARE:
    # Bare loop: no early-delivery push, no status/hygiene gates, no review or fix rounds.
    final = summary or session.final_message or "(bare ablation: work loop ended)"
    session.final_message = final
    await session.log(f"after work (ablation bare): tokens={budget.total}; delivered={delivered}")
    return final
  # The worker stopped on its own without delivering: push it once more while execution time remains.
  if not delivered and agent.last_error is None and agent.before(work_until, 120) and budget.total <= TOKEN_CAP * TOKEN_SOFT:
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
  reconciled = False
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
    claim_note = inventory_claims(summary, status) + spatial_review(status)
    review = [
        {"role": "system", "content": SYSTEM + "\n\n" + REVIEWER},
        {"role": "user", "content": (
            f"# Task\n{task}\n\n{ctx}\n\n# Engineer's final summary\n{summary}"
            f"\n\n# Deterministic deliverable status (including baseline comparison and package hygiene)\n{status}"
            "\n\n# Review procedure: the engineer's summary above is an untrusted claim. First inspect the original task, the raw deliverables on disk, the deterministic status, and /tmp/ple_verify_all.py (if present: audit whether it covers every hard constraint in the task)."
            + claim_note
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
    det_error = has_det_error(status)
    await session.log(f"review {rounds}: {verdict[:1200]}")
    # A reviewer can approve an unsupported count even with the inventory
    # visible. Request one reconciliation when there is no other repair due.
    # Name mismatches can be aliases. Never fabricate geometry to match a claim.
    no_review_fixes = bool(review_err) or not verdict.strip() or first == "PASS"
    reconcile = bool(claim_note and not reconciled and not missing and not det_error and not review_err)
    if no_review_fixes and not missing and not det_error and not reconcile:
      break
    left = session.time_left()
    if left is not None and left < 180:
      break
    fix_until = None if session.deadline is None else session.deadline - 90
    if reconcile and no_review_fixes:
      await session.log("inventory: one bounded reconciliation after review")
      note = ("Check the latest generated product against the original schedule. Identify matching "
              "entities by ID and class, including aliases. Correct the generator only for defects "
              "established from the brief. When evidence is incomplete, withdraw unsupported counts "
              "from the summary. Do not invent positions or add objects merely to make counts match.\n")
    elif no_review_fixes:
      note = "The independent review left unresolved deterministic findings. Resolve them before finishing.\n\n"
    else:
      note = f"An independent reviewer checked your deliverables and found these gaps:\n{verdict}\n\n"
    if claim_note:
      note += claim_note + "\n"
      if not missing and not det_error:
        reconciled = True
    if missing:
      note += "Some required deliverables appear to be missing or are still unchanged shipped stubs/placeholders. Write every required deliverable to its exact path now.\n\n"
    if det_error:
      note += "Deterministic deliverable checks flagged one or more errors or geometry overlap warnings in the status below. You MUST fix every deterministic error and warning before finishing. A UNIT SCALE WARNING is only a heuristic hint: fix scaling only if the geometry is really mis-scaled (metric site models in survey/UTM coordinates legitimately have large coordinates).\n\n"
    work.append({"role": "user", "content": note + f"Deterministic deliverable status:\n{status}\n\nFix every gap cohesively in as few iterations as possible (prefer edit_file for targeted edits to existing files, batch related edits, and run one comprehensive build-and-verify script per pass), re-run your checks, and make sure each deliverable is written to its required path. Then reply with your updated summary."})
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
    post_det = has_det_error(post)
    prev_det = has_det_error(status)
    await session.log(
        f"post-fix hygiene (fix rounds used={rounds}/{MAX_FIX_ROUNDS}): det_error={post_det} (before={prev_det}); "
        f"delivered={post_delivered}; status: {post[:1500]}"
    )
    await session.log(_postfix_failure_summary("post-fix hygiene", post))
    status, delivered = post, post_delivered
    left = session.time_left()
    if (
        post_det and rounds <= MAX_FIX_ROUNDS and agent.last_error is None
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
          + f"\n\nDeterministic deliverable status:\n{post}\n\nThen reply with your updated summary."
      )})
      summary = await agent.run(work, False, fix_until, f"fix{rounds}", final=True, watch=watch, phase_steps=FIX_MAX_STEPS) or summary
      rep_status = await deliverable_status(session, rc)
      rep_report, delivered = await delivery_report(session, rc)
      status = rep_status + "\n" + rep_report
      await session.log(f"after post-fix repair: det_error={has_det_error(status)}; status: {status[:1500]}")
      await session.log(_postfix_failure_summary("after post-fix repair", status))
  except Cancelled:
    raise
  except Exception as exc:
    await session.log(f"post-fix hygiene error: {exc}")

  final = summary or session.final_message or ("Deliverable status:\n" + status)
  if any(s.startswith(("IFC COINCIDENT BLOCKS:", "IFC BLOCK OVERLAPS:")) for s in status.splitlines()):
    final = ("Some generated block bodies share the same space. Confirm whether the shared geometry "
             "is intentional before relying on the layout.\n\n" + final)
  detail = inventory_discrepancies(final, status)
  if detail:
    final = ("Unverified equipment counts in the following report. " + detail +
             ". An alias or omitted group may explain the difference. The schedule still needs checking.\n\n" + final)
  session.final_message = final
  return final
