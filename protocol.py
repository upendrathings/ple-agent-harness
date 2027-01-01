"""Serve-protocol (version 1) client for the PLE harness competition.

One `Session` per evaluator WebSocket connection. The session reads the task
message, multiplexes concurrent requests (`exec`, `read_file`, `write_file`,
`http`) by id, and notices `cancel`. `serve()` runs the WebSocket server on
`$PORT` and always ends a task with `done` (or `error` if nothing usable was
produced), including when the evaluator cancels for timeout.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import itertools
import json
import os
import sys
import time
import urllib.parse
from typing import Any, Awaitable, Callable

import websockets

MAX_FRAME = 16 * 2**20
WRITE_CHUNK = 7_000_000  # raw bytes per write_file call (base64 stays < 10 MB)
MAX_INFLIGHT = 8  # the evaluator runs at most 8 requests at once
CANCEL_GRACE_SEC = 8.0  # evaluator keeps the socket ~10 s after cancel


class Cancelled(Exception):
  """The evaluator cancelled the task or closed the connection."""


class TaskError(Exception):
  """A request could not be carried out (missing file, bad path, ...)."""


def _clean(text: str) -> str:
  return text.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")


class Session:
  """A single task: its instruction, limits, MCP servers and request channel."""

  def __init__(self, ws: Any, task: dict[str, Any]):
    self.ws = ws
    self.task = task
    self.instruction: str = task.get("instruction") or ""
    self.workdir: str = task.get("workdir") or "/"
    limits = task.get("limits")
    self.limits: dict[str, Any] = limits if isinstance(limits, dict) else {}
    servers = task.get("mcp_servers")
    self.mcp_servers = [s for s in servers if isinstance(s, dict)] if isinstance(servers, list) else []
    budget = self.limits.get("agent_timeout_sec")
    self.started = time.monotonic()
    self.deadline = (
        self.started + float(budget)
        if isinstance(budget, (int, float)) and budget > 0
        else None
    )
    self.final_message = ""
    self.cancelled = asyncio.Event()
    self._ids = itertools.count(1)
    self._waiting: dict[str, asyncio.Future] = {}
    self._send_lock = asyncio.Lock()
    self._slots = asyncio.Semaphore(MAX_INFLIGHT)
    self.trace: list[dict[str, Any]] = []

  # -- time ---------------------------------------------------------------
  def time_left(self) -> float | None:
    return None if self.deadline is None else self.deadline - time.monotonic()

  def elapsed(self) -> float:
    return time.monotonic() - self.started

  # -- transport ----------------------------------------------------------
  async def _send(self, message: dict[str, Any]) -> None:
    frame = json.dumps(message, ensure_ascii=False)
    if len(frame.encode("utf-8")) > MAX_FRAME:
      raise TaskError("outgoing frame exceeds 16 MiB")
    async with self._send_lock:
      await self.ws.send(frame)

  async def _reader(self) -> None:
    try:
      async for frame in self.ws:
        try:
          msg = json.loads(frame)
        except ValueError:
          continue
        if not isinstance(msg, dict):
          continue
        rid = msg.get("id")
        if msg.get("type") == "result" and isinstance(rid, str) and rid in self._waiting:
          fut = self._waiting.pop(rid)
          if not fut.done():
            fut.set_result(msg)
        elif msg.get("type") == "cancel":
          self.trace.append({"t": round(self.elapsed(), 1), "event": "cancel", "reason": msg.get("reason")})
          break
    except Exception:  # connection closed or protocol error
      pass
    finally:
      self.cancelled.set()
      for fut in self._waiting.values():
        if not fut.done():
          fut.set_exception(Cancelled())
      self._waiting.clear()

  async def request(self, kind: str, **fields: Any) -> dict[str, Any]:
    if self.cancelled.is_set():
      raise Cancelled()
    async with self._slots:
      if self.cancelled.is_set():
        raise Cancelled()
      rid = str(next(self._ids))
      message = {"type": kind, "id": rid, **{k: v for k, v in fields.items() if v is not None}}
      fut = asyncio.get_running_loop().create_future()
      self._waiting[rid] = fut
      try:
        try:
          await self._send(message)
        except Exception:
          self.cancelled.set()
          if fut.done() and not fut.cancelled():
            fut.exception()
          raise Cancelled() from None
        return await fut
      finally:
        self._waiting.pop(rid, None)

  # -- requests -----------------------------------------------------------
  async def exec(self, command: str, timeout_sec: int = 120) -> dict[str, Any]:
    cap = int(self.limits.get("exec_timeout_sec") or 600)
    timeout_sec = max(1, min(int(timeout_sec or 120), cap))
    left = self.time_left()
    if left is not None:
      timeout_sec = max(1, min(timeout_sec, int(left) - 3))
    res = await self.request("exec", command=_clean(command) or "true", timeout_sec=timeout_sec)
    if not res.get("ok", True):
      return {"exit_code": -1, "output": f"error: {res.get('error')}", "truncated": False, "timed_out": False}
    return res

  async def read_bytes(self, path: str) -> tuple[bytes | None, dict[str, Any]]:
    res = await self.request("read_file", path=_clean(path))
    if not res.get("ok"):
      return None, res
    return base64.b64decode(res.get("content_b64") or ""), res

  async def write_bytes(self, path: str, data: bytes, append: bool = False) -> dict[str, Any]:
    size = 0
    for start in range(0, max(len(data), 1), WRITE_CHUNK):
      chunk = data[start : start + WRITE_CHUNK]
      res = await self.request(
          "write_file",
          path=_clean(path),
          content_b64=base64.b64encode(chunk).decode(),
          append=bool(append) or start > 0,
      )
      if not res.get("ok"):
        return res
      size = res.get("size", size)
    return {"ok": True, "size": size}

  def mcp_allows(self, url: str) -> bool:
    try:
      path = urllib.parse.urlsplit(url).path
    except ValueError:
      return False
    decoded = urllib.parse.unquote(path)
    if "%2f" in path.lower() or "%5c" in path.lower() or "\\" in path or ";" in decoded:
      return False
    if {".", ".."} & set(decoded.split("/")):
      return False
    for server in self.mcp_servers:
      base = str(server.get("url") or "")
      if base and (url == base or ("?" not in base and url.startswith(base + "?")) or url.startswith(base.rstrip("/") + "/")):
        return True
    return False

  async def http(self, url: str, headers: dict[str, str], body: bytes, timeout_sec: int = 120) -> dict[str, Any]:
    if not self.mcp_allows(url):
      raise TaskError(f"{url} is not one of the task's MCP servers")
    res = await self.request("http", url=url, method="POST", headers=headers, body_b64=base64.b64encode(body).decode(), timeout_sec=timeout_sec)
    if not res.get("ok", True):
      raise TaskError(str(res.get("error")))
    return {
        "status": res.get("status"),
        "headers": res.get("headers") or {},
        "body": base64.b64decode(res.get("body_b64") or ""),
        "truncated": bool(res.get("truncated")),
    }

  # -- one-way messages ---------------------------------------------------
  async def log(self, text: str) -> None:
    line = {"t": round(self.elapsed(), 1), "event": "log", "text": text[:2000]}
    self.trace.append(line)
    print(f"[harness {line['t']:8.1f}s] {text[:2000]}", file=sys.stderr, flush=True)
    with contextlib.suppress(Exception):
      await self._send({"type": "log", "text": _clean(text)[:19000]})

  async def usage(self, model: str, input_tokens: int, output_tokens: int, cache_read_tokens: int) -> None:
    with contextlib.suppress(Exception):
      await self._send({
          "type": "usage",
          "model": model,
          "input_tokens": max(0, int(input_tokens)),
          "output_tokens": max(0, int(output_tokens)),
          "cache_read_tokens": max(0, int(cache_read_tokens)),
      })

  async def finish(self, kind: str, text: str) -> None:
    with contextlib.suppress(Exception):
      if kind == "done":
        await self._send({"type": "done", "final_message": _clean(text or "")[:1_000_000] or "(no summary)"})
      else:
        await self._send({"type": "error", "message": _clean(text or "")[:2000]})


async def _handle(ws: Any, handler: Callable[[Session], Awaitable[str]]) -> None:
  try:
    first = json.loads(await ws.recv())
  except Exception:
    return
  if not isinstance(first, dict) or first.get("type") != "task":
    with contextlib.suppress(Exception):
      await ws.send(json.dumps({"type": "error", "message": "expected a task message first"}))
    return
  session = Session(ws, first)
  reader = asyncio.create_task(session._reader())
  work = asyncio.create_task(handler(session))
  stop = asyncio.create_task(session.cancelled.wait())
  try:
    done, _ = await asyncio.wait({work, stop}, return_when=asyncio.FIRST_COMPLETED)
    if work in done:
      # A cancel during a pending request can finish the worker in the same
      # loop turn as stop. The protocol still requires a terminal done frame.
      if work.cancelled() or isinstance(work.exception(), Cancelled):
        await session.finish("done", session.final_message or "(stopped)")
        return
      exc = work.exception()
      if exc is None:
        answer = work.result()
        await session.finish("done", answer if isinstance(answer, str) and answer.strip() else session.final_message)
      else:
        print(f"harness error: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        if session.final_message:
          await session.finish("done", session.final_message)
        else:
          await session.finish("error", f"{type(exc).__name__}: {exc}")
      return
    # Cancelled: the evaluator keeps the socket open ~10 s for our final message.
    await asyncio.wait({work}, timeout=2)
    if not work.done():
      work.cancel()
      await asyncio.wait({work}, timeout=CANCEL_GRACE_SEC - 2)
    answer = None
    if work.done() and not work.cancelled() and work.exception() is None:
      answer = work.result()
    final = answer if isinstance(answer, str) and answer.strip() else session.final_message
    await session.finish("done", final or "(stopped: time is up)")
  except Exception as exc:
    print(f"session error: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
  finally:
    for t in (work, stop, reader):
      t.cancel()


async def serve(handler: Callable[[Session], Awaitable[str]], port: int | None = None) -> None:
  port = int(port or os.environ.get("PORT", "8765"))
  async with websockets.serve(
      lambda ws: _handle(ws, handler),
      "0.0.0.0",
      port,
      max_size=MAX_FRAME,
      ping_interval=None,  # long exec calls must not trip keepalive pings
  ):
    print(f"listening on {port}", flush=True)
    await asyncio.Future()


def run(handler: Callable[[Session], Awaitable[str]]) -> None:
  with contextlib.suppress(KeyboardInterrupt):
    asyncio.run(serve(handler))
