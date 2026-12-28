"""Plan -> Execute -> Verify harness for Physical-Engineering's Last Exam.

Flow for each task:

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
import json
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
MAX_OUTPUT_TOKENS = _env_int("PLE_MAX_OUTPUT_TOKENS", 32000)
CONTEXT_CHARS = _env_int("PLE_CONTEXT_CHARS", 600_000)
TOOL_RESULT_CHARS = _env_int("PLE_TOOL_RESULT_CHARS", 16_000)
MAX_STEPS = _env_int("PLE_MAX_STEPS", 400)
MAX_FIX_ROUNDS = _env_int("PLE_MAX_FIX_ROUNDS", 2)
PLAN_SHARE = _env_float("PLE_PLAN_SHARE", 0.08)
RESERVE_SHARE = _env_float("PLE_RESERVE_SHARE", 0.22)
WRAP_UP_SEC = _env_float("PLE_WRAP_UP_SEC", 150)
REQUEST_TIMEOUT = _env_float("PLE_REQUEST_TIMEOUT", 1700)
IMAGE_MAX_BYTES = 4_500_000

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
- Deliver early. Write a complete first version of every deliverable as soon as you understand the task (roughly within the first quarter of your effort), then improve it in place. A run that ends with no deliverable scores zero; an imperfect early deliverable earns partial credit.
- Do the engineering with code, not mental arithmetic. Write Python (numpy, scipy, sympy, pandas are usually available) for every calculation, and print intermediate values with units. Re-derive critical numbers a second way when feasible.
- Hard constraints first. Safety, code and feasibility constraints are gates: on constraint/objective tasks any failed hard constraint caps the score (s = 0.4*p + 0.6*G*O'). Satisfy every hard constraint with margin before optimising cost or other objectives. Build your own checker script that evaluates each constraint from the governing documents and run it on your deliverable.
- Watch for superseded or cancelled documents, addenda, revisions and documents written for a different project or structure; identify the governing revision explicitly.
- Respect deliverable contracts exactly (required file names inside zips, IFC entity classes, PredefinedType and ObjectType values, property-set names, spreadsheet sheet names, document headings). Search the project files and task statement for the contract before guessing; if a contract detail is genuinely missing, follow the closest stated example and standard practice.
- Use the task's applications (MCP tools) when the task involves document stores, case tracking, email, spreadsheets or CAD; credentials are usually in the project files. If an application API refuses unauthenticated requests, look for credentials or a documented client in the project files or environment instead of giving up.
- Keep tool output small: filter with grep/head, extract text from PDFs with pdftotext -layout, and avoid dumping whole manuals.
- Never modify or delete project input files. Stop background processes you started before finishing.
- When finished, reply with a concise final summary: each deliverable path, what it contains, key results and assumptions, and the checks you ran and their outcomes. The graders read this summary."""

PLANNER = """You are the planning engineer. Inspect the task instruction and the project files (read-only: do not create, modify or delete anything) and produce a concise plan for the engineer who will do the work. Use as few tool calls as you need; the file index below already lists the project.

Your plan (plain text, under ~900 words) must state:
1. Deliverables: every required output file with its exact path, format, template and naming, and any side effects required in applications (case tracking, email, document store).
2. Governing sources: which documents govern, and which are superseded, cancelled or irrelevant.
3. Requirements and hard constraints: the explicit acceptance criteria, safety/code limits, and gates that zero the score.
4. Method: the calculation or review procedure, tools/libraries to use, and how to check the result deterministically (a checker script).
5. Risks: likely failure modes for this task and how to avoid them.
6. Early-delivery target: what a complete first version contains."""

REVIEWER = """You are an independent senior reviewer checking another engineer's deliverables before issue. You are read-only: do not create, modify or delete any project file (you may run scripts that only read, or write scratch files under /tmp).

Check, against the task instruction and governing documents:
- Every required deliverable exists at the exact required path, opens, and is in the required format/template, with all required sections, sheets or files.
- Values, units, signs, dates, identifiers and references are correct and consistent with the source documents; recompute key numbers yourself with Python where practical.
- Every hard safety/feasibility/code constraint is satisfied; flag any violation precisely.
- Required application actions (records, status changes, emails) were actually performed.
- Nothing required is missing, placeholder, or contradicted by the final summary.

Reply with exactly PASS on the first line if the deliverables are ready to issue. Otherwise reply with a numbered list of concrete, fixable gaps, most important first (at most 12), each naming the file and what is wrong. Do not list stylistic preferences."""


class Budget:
  def __init__(self) -> None:
    self.input = 0
    self.output = 0
    self.cached = 0
    self.calls = 0

  @property
  def total(self) -> int:
    return self.input + self.output

  def add(self, usage: dict[str, Any]) -> tuple[int, int, int]:
    prompt = int(usage.get("prompt_tokens") or 0)
    completion = int(usage.get("completion_tokens") or 0)
    details = usage.get("prompt_tokens_details") or {}
    cached = int(details.get("cached_tokens") or usage.get("cache_read_input_tokens") or 0)
    self.input += prompt
    self.output += completion
    self.cached += cached
    self.calls += 1
    return prompt, completion, cached


class ModelError(Exception):
  retryable = False
  context_full = False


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
        wait = waits[attempt]
        attempt += 1
        if deadline is not None and time.monotonic() + wait > deadline:
          raise
        await self.session.log(f"model retry {attempt} in {wait}s: {str(exc)[:300]}")
        await asyncio.sleep(wait)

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
      timeout = max(30.0, min(timeout, deadline - time.monotonic() + 60))
    content: list[str] = []
    calls: dict[int, dict[str, Any]] = {}
    finish = None
    usage: dict[str, Any] = {}
    try:
      async with self.client.stream("POST", f"{BASE_URL}/chat/completions", json=body, headers=headers, timeout=timeout) as resp:
        if resp.status_code != 200:
          text = (await resp.aread()).decode("utf-8", "replace")
          return await self._http_error(resp.status_code, text, messages, tools, deadline)
        async for line in resp.aiter_lines():
          if not line.startswith("data:"):
            continue
          data = line[5:].strip()
          if data == "[DONE]":
            break
          try:
            chunk = json.loads(data)
          except ValueError:
            continue
          if chunk.get("usage"):
            usage = chunk["usage"]
          if chunk.get("error"):
            err = ModelError(f"stream error: {json.dumps(chunk['error'])[:300]}")
            err.retryable = True
            raise err
          for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            c = delta.get("content")
            if isinstance(c, str):
              content.append(c)
            elif isinstance(c, list):
              content += [p["text"] for p in c if isinstance(p, dict) and isinstance(p.get("text"), str)]
            for tc in delta.get("tool_calls") or []:
              slot = calls.setdefault(tc.get("index", 0), {"id": "", "name": "", "arguments": ""})
              if tc.get("id"):
                slot["id"] = tc["id"]
              f = tc.get("function") or {}
              if f.get("name") and not slot["name"]:
                slot["name"] = f["name"]
              if f.get("arguments"):
                slot["arguments"] += f["arguments"]
            if choice.get("finish_reason"):
              finish = choice["finish_reason"]
    except (httpx.TransportError, httpx.TimeoutException) as exc:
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
      tool_calls.append({
          "id": slot["id"] or f"call_{i}_{int(time.time() * 1000)}",
          "type": "function",
          "function": {"name": slot["name"], "arguments": slot["arguments"] or "{}"},
      })
    return {"content": "".join(content), "tool_calls": tool_calls, "finish": finish}

  async def _http_error(self, status: int, text: str, messages, tools, deadline) -> dict[str, Any]:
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
    err.retryable = status in (408, 409, 425, 429) or status >= 500
    err.context_full = status == 400 and bool(
        re.search(r"context.?(length|window)|prompt is too long|maximum prompt|too many tokens|exceed", low)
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


class Recon:
  def __init__(self) -> None:
    self.index = ""
    self.tools = ""
    self.hints: list[str] = []
    self.mcp: dict[str, MCP] = {}
    self.mcp_catalog = ""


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
      schema = t.get("inputSchema") or {}
      props = schema.get("properties") or {}
      req = set(schema.get("required") or [])
      args = ", ".join(f"{k}{'' if k in req else '?'}" for k in list(props)[:12])
      lines.append(f"- {t['name']}({args}): {desc}")
    catalog.append("\n".join(lines))
  r.mcp_catalog = clip("\n\n".join(catalog), 40_000)
  await session.log(f"recon: index {len(r.index)} chars, mcp {list(r.mcp)}, deliverable hints {r.hints}")
  return r


def fn(name: str, desc: str, props: dict[str, Any], required: list[str]) -> dict[str, Any]:
  return {"type": "function", "function": {"name": name, "description": desc, "parameters": {"type": "object", "properties": props, "required": required}}}


SHELL = fn("shell", "Run a bash command in the task container (starts in the working directory; cd and env do not persist). Returns exit code and combined output.", {"command": {"type": "string"}, "timeout_sec": {"type": "integer", "description": "default 120, max 600"}}, ["command"])
READ = fn("read_file", "Read a text file from the task container. For PDF/DOCX/XLSX use shell with pdftotext or python instead.", {"path": {"type": "string"}, "start_line": {"type": "integer"}, "max_lines": {"type": "integer"}}, ["path"])
WRITE = fn("write_file", "Write text content to a file in the task container (parent folders are created).", {"path": {"type": "string"}, "content": {"type": "string"}, "append": {"type": "boolean"}}, ["path", "content"])
IMAGE = fn("view_image", "Look at an image file (PNG/JPG drawing, plot, scan) in the task container. For PDF pages, render with pdftoppm first.", {"path": {"type": "string"}}, ["path"])
MCP_CALL = fn("mcp_call", "Call a tool on one of the task's MCP servers. 'arguments' is an object matching the tool's schema.", {"server": {"type": "string"}, "tool": {"type": "string"}, "arguments": {"type": "object"}}, ["tool"])
MCP_SCHEMA = fn("mcp_describe", "Show the full input schema of one MCP tool.", {"server": {"type": "string"}, "tool": {"type": "string"}}, ["tool"])
STATUS = fn("deliverable_status", "List deliverable files currently present (paths, sizes) and run quick integrity checks (zip integrity, python compile, office/pdf/ifc open).", {}, [])

WORK_TOOLS = [SHELL, READ, WRITE, IMAGE, STATUS]
READ_ONLY_TOOLS = [SHELL, READ, IMAGE, STATUS]


STATUS_SCRIPT = r'''
import os, sys, zipfile, subprocess, json
hints = json.loads(sys.argv[1])
roots = [os.path.realpath(r) for r in sys.argv[2:] if os.path.isdir(r)]
seen = []
def show(p):
    if p in seen or not os.path.exists(p):
        return
    seen.append(p)
    st = os.stat(p)
    info = "%s  %d bytes" % (p, st.st_size)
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
            info += "  ifc header: " + ("ok" if b"ISO-10303-21" in open(p, "rb").read(100) else "BAD")
    except Exception as e:
        info += "  check error: %s: %s" % (type(e).__name__, e)
    if st.st_size == 0:
        info += "  EMPTY"
    print(info)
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


class Tools:
  def __init__(self, session: Session, rc: Recon):
    self.s = session
    self.rc = rc
    self.pending_images: list[dict[str, Any]] = []

  def specs(self, read_only: bool) -> list[dict[str, Any]]:
    tools = list(READ_ONLY_TOOLS if read_only else WORK_TOOLS)
    if self.rc.mcp:
      tools += [MCP_CALL, MCP_SCHEMA] if not read_only else [MCP_CALL, MCP_SCHEMA]
    return tools

  async def run(self, name: str, args: dict[str, Any], read_only: bool) -> str:
    try:
      if name == "shell":
        return await self.shell(str(args.get("command") or ""), args.get("timeout_sec") or 120)
      if name in ("read_file", "read"):
        return await self.read(str(args.get("path") or ""), args.get("start_line"), args.get("max_lines"))
      if name in ("write_file", "write"):
        if read_only:
          return "error: this phase is read-only; do not write files"
        return await self.write(str(args.get("path") or ""), args.get("content"), bool(args.get("append")))
      if name == "view_image":
        return await self.image(str(args.get("path") or ""))
      if name == "mcp_call":
        return await self.mcp_call(args)
      if name == "mcp_describe":
        return self.mcp_describe(args)
      if name == "deliverable_status":
        return await deliverable_status(self.s, self.rc)
      for client in self.rc.mcp.values():
        if any(t.get("name") == name for t in client.tools):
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
      timeout = int(timeout)
    except (TypeError, ValueError):
      timeout = 120
    res = await self.s.exec(command, timeout)
    out = str(res.get("output") or "")
    flags = []
    if res.get("timed_out"):
      flags.append("timed out")
    if res.get("truncated"):
      flags.append("output truncated by evaluator")
    head = f"exit_code={res.get('exit_code')}" + (f" ({', '.join(flags)})" if flags else "")
    return head + "\n" + clip(out, TOOL_RESULT_CHARS)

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
      n = int(max_lines) if max_lines else 0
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
    tool = str(args.get("tool") or "")
    client = self._client(str(args.get("server") or ""), tool)
    if client is None:
      return f"error: no MCP server for tool {tool}; servers: {list(self.rc.mcp)}"
    arguments = args.get("arguments") or {}
    if isinstance(arguments, str):
      try:
        arguments = json.loads(arguments)
      except ValueError:
        arguments = {}
    return clip(await client.call(tool, arguments if isinstance(arguments, dict) else {}), TOOL_RESULT_CHARS)

  def mcp_describe(self, args: dict[str, Any]) -> str:
    tool = str(args.get("tool") or "")
    for c in self.rc.mcp.values():
      for t in c.tools:
        if t.get("name") == tool:
          return clip(json.dumps({"name": tool, "description": t.get("description"), "inputSchema": t.get("inputSchema")}, indent=1), TOOL_RESULT_CHARS)
    return f"error: no MCP tool named {tool}"


def compact(messages: list[dict[str, Any]], keep_recent: int = 8, cut: int = 700) -> int:
  """Shrink old tool results and drop old images in place. Returns chars removed."""
  removed = 0
  tool_idx = [i for i, m in enumerate(messages) if m.get("role") == "tool"]
  for i in tool_idx[:-keep_recent] if len(tool_idx) > keep_recent else []:
    c = messages[i].get("content")
    if isinstance(c, str) and len(c) > cut + 200 and not c.startswith("[compacted]"):
      new = "[compacted] " + c[:cut] + f" ... [{len(c) - cut} chars dropped]"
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


def size_of(messages: list[dict[str, Any]]) -> int:
  return sum(len(m.get("content")) if isinstance(m.get("content"), str) else len(json.dumps(m.get("content"))) for m in messages)


class Agent:
  def __init__(self, session: Session, model: Model, tools: Tools, budget: Budget):
    self.s = session
    self.model = model
    self.tools = tools
    self.budget = budget
    self.steps = 0

  @staticmethod
  def before(until: float | None, margin: float = 0) -> bool:
    return until is None or time.monotonic() < until - margin

  async def run(self, messages: list[dict[str, Any]], read_only: bool, until: float | None, label: str, final: bool = False) -> str:
    """Tool loop until the model replies without tool calls, or time/steps run out."""
    specs = self.tools.specs(read_only)
    last_text = ""
    nudges = 0
    warned = False
    while True:
      if self.s.cancelled.is_set():
        raise Cancelled()
      if not self.before(until, 20) or self.steps >= MAX_STEPS:
        await self.s.log(f"{label}: stopping loop (time or step limit)")
        break
      if self.budget.total > TOKEN_CAP * TOKEN_SOFT and label != "wrap":
        await self.s.log(f"{label}: token soft limit reached ({self.budget.total})")
        break
      if size_of(messages) > CONTEXT_CHARS:
        await self.s.log(f"{label}: compacted context, removed {compact(messages)} chars")
      if until is not None and not warned and time.monotonic() > until - WRAP_UP_SEC:
        warned = True
        messages.append({"role": "user", "content": "Time for this phase is nearly up. Make sure every deliverable is written in its final form now, then reply with your summary."})
      try:
        reply = await self.model.chat(messages, specs, until)
      except ModelError as exc:
        if exc.context_full:
          compact(messages, keep_recent=4, cut=300)
          try:
            reply = await self.model.chat(messages, specs, until)
          except ModelError as exc2:
            await self.s.log(f"{label}: model failed: {exc2}")
            break
        else:
          await self.s.log(f"{label}: model failed: {exc}")
          break
      self.steps += 1
      text = reply["content"] or ""
      calls = reply["tool_calls"]
      assistant: dict[str, Any] = {"role": "assistant", "content": text}
      if calls:
        assistant["tool_calls"] = calls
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
      self.tools.pending_images = []
      for call in calls:
        name = call["function"]["name"]
        raw = call["function"].get("arguments") or "{}"
        try:
          args = json.loads(raw)
          if not isinstance(args, dict):
            args = {}
        except ValueError:
          args = {"command": raw} if name == "shell" else {}
        result = await self.tools.run(name, args, read_only)
        await self.s.log(f"{label} step {self.steps}: {name} {json.dumps(args)[:300]} -> {result[:200]!r}")
        messages.append({"role": "tool", "tool_call_id": call["id"], "content": result or "(no output)"})
      if self.tools.pending_images:
        messages.append({"role": "user", "content": [{"type": "text", "text": "Requested image(s):"}] + self.tools.pending_images})
        self.tools.pending_images = []
    # Phase ended by time/budget: ask for a summary without tools if there is still a little time.
    hard_end = None if until is None else until + WRAP_UP_SEC
    if self.before(hard_end, 30) and not self.s.cancelled.is_set():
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
  if rc.mcp_catalog:
    parts.append("## Task application tools (MCP)\n" + rc.mcp_catalog + "\nCall them with mcp_call; use mcp_describe for a tool's full schema.")
  left = session.time_left()
  if left is not None:
    parts.append(f"Time limit for this task: about {int(left // 60)} minutes remaining.")
  return "\n\n".join(parts)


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

  plan = ""
  if long_task:
    plan_until = None if total is None else session.started + total * PLAN_SHARE
    plan_msgs = [
        {"role": "system", "content": SYSTEM + "\n\n" + PLANNER},
        {"role": "user", "content": f"# Task\n{task}\n\n{ctx}"},
    ]
    plan = await agent.run(plan_msgs, True, plan_until, "plan")
    await session.log(f"plan ({budget.total} tokens so far): {plan[:1500]}")

  reserve = RESERVE_SHARE if long_task else 0.15
  work_until = None if session.deadline is None else session.deadline - total * reserve
  work = [
      {"role": "system", "content": SYSTEM},
      {"role": "user", "content": (
          f"# Task\n{task}\n\n{ctx}"
          + (f"\n\n# Plan from the planning engineer\n{plan}" if plan else "")
          + "\n\nStart by confirming the deliverables and their exact paths, then produce a complete first version early."
      )},
  ]
  summary = await agent.run(work, False, work_until, "work", final=True)
  status = await deliverable_status(session, rc)
  await session.log(f"after work: tokens={budget.total}; status: {status[:800]}")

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
            f"\n\n# Deterministic deliverable status\n{status}"
        )},
    ]
    verdict = await agent.run(review, True, review_until, f"review{rounds}")
    first = verdict.strip().splitlines()[0].strip("*_ .#").upper() if verdict.strip() else ""
    missing = "MISSING:" in status or "no deliverable files found" in status
    await session.log(f"review {rounds}: {verdict[:1200]}")
    if not verdict.strip() or (first == "PASS" and not missing):
      break
    left = session.time_left()
    if left is not None and left < 180:
      break
    fix_until = None if session.deadline is None else session.deadline - 90
    note = f"An independent reviewer checked your deliverables and found these gaps:\n{verdict}\n\n"
    if missing:
      note += "Some required deliverables appear to be missing. Write every required deliverable to its exact path now.\n\n"
    work.append({"role": "user", "content": note + f"Deterministic deliverable status:\n{status}\n\nFix every gap, re-run your checks, and make sure each deliverable is written to its required path. Then reply with your updated summary."})
    summary = await agent.run(work, False, fix_until, f"fix{rounds}", final=True) or summary
    status = await deliverable_status(session, rc)

  final = summary or session.final_message or ("Deliverable status:\n" + status)
  session.final_message = final
  return final
