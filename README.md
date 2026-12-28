# ple-plan-verify-v1

Original harness for **Google - Agent Harness on Physical-Engineering's Last Exam**.
Declared model: `google-cloud/gemini-4-neon` (Stage 2 price $3 / $15 / $0.15 per M input / output / cached tokens, versus $4 / $20 / $0.20 for Claude Opus 5.5).

## Files

| File | Purpose |
|---|---|
| `submission.yaml` | Model, install and serve commands, tuning env |
| `serve.py` | Starts the WebSocket server on `$PORT` |
| `protocol.py` | Serve protocol v1: task message, multiplexed `exec` / `read_file` / `write_file` / `http` (max 8 in flight), `log`, `usage`, `done`, and `cancel` handling that still sends `done` |
| `harness.py` | Recon, plan, execute, verify/fix loop, model client, MCP client, budgets |

## Architecture

1. **Recon (no model call).** Indexes the project folder (path + size, capped), lists installed CLI tools and Python libraries, extracts likely deliverable names from the instruction, and connects to the task's MCP servers. The MCP catalogue is compacted to one line per tool (name, argument names, short description) instead of the raw ~500 KB listing; full schemas are fetched on demand with `mcp_describe`.
2. **Plan (read-only, ~8 % of the time limit).** Produces deliverables with exact paths and formats, governing vs superseded documents, hard constraints and gates, method, a deterministic checker idea, and risks.
3. **Execute.** Worker with `shell`, `read_file`, `write_file`, `view_image` (images are attached as image parts), `deliverable_status`, `mcp_call`. Prompted to write a complete first version of every deliverable early and improve it in place, to compute with Python/NumPy/SciPy/SymPy, and to satisfy hard constraints before optimising (a failed hard constraint caps constraint/objective items at 0.4).
4. **Verify / fix (up to 2 rounds, last ~22 % of time).** Deterministic status check (deliverable exists, non-empty, zip/office archive intact, `py_compile`, PDF/IFC header) plus an independent read-only reviewer that replies `PASS` or a list of gaps. Gaps, and any missing deliverable, go back to the worker.

Cost and budget controls:

- Streamed Chat Completions through `MODEL_BASE_URL` / `MODEL_API_KEY` / `MODEL_NAME`; retries with backoff on 429/5xx/dropped or unfinished streams; falls back from `max_completion_tokens` to `max_tokens` and drops `reasoning_effort` if the endpoint rejects it.
- Claude prompt caching marked explicitly (system prompt + newest message). Gemini caches prefixes automatically.
- Old tool results are compacted and old images dropped when the conversation passes `PLE_CONTEXT_CHARS` (default 600k chars), and again if the endpoint reports a full context.
- Token usage is reported per call and tracked against the 100M per-task cap; new review/fix rounds stop at 80 % (`PLE_TOKEN_SOFT_SHARE`).
- Phase deadlines are fractions of `limits.agent_timeout_sec`; each phase is told to wrap up before its deadline, and a cancel still ends in `done`.
- Reasoning effort defaults to the model's highest level (`xhigh` for Gemini 4 Neon); override with `PLE_REASONING_EFFORT`.

## Local checks

```bash
cd ../src/ple
uv run python -m kit validate ../../entry
uv run python -m kit check ../../entry --cancel-test
```

## Dev runs

Real dev runs need Docker, Harbor 0.20.0, the gated Hugging Face dev set (`HF_TOKEN`), and a model endpoint.

Sponsored model through a local proxy (needs a Google Cloud project with Vertex AI):

```bash
export VERTEXAI_PROJECT=<project> MODEL_PROXY_KEY=$(openssl rand -hex 24)
kit/model_proxy/start.sh &
export MODEL_PROXY_URL=http://localhost:4000
uv run python eval/run.py ../../entry
```

Own API key (local only): change `model_api` in `submission.yaml` to e.g. `gemini/<model>`, `openai/<model>` or `anthropic/<model>`, put the key in an env file outside the repo, and pass `--env-file`. Before committing the submission, set `model_api` back to the sponsored model and document in the writeup which model produced the dev artifacts.

## License

Apache-2.0.
