"""Run the production solve loop over loopback WebSocket, with scripted API events.

This isolates ZIP correction and cancellation. No Docker, grader or model.
Only known Python diagnostics run. No evaluator command string is executed.
"""
import asyncio
import base64
import json
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
from unittest.mock import patch
from zipfile import ZipFile

import httpx
import websockets

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import harness as H
import protocol
from replay_v315 import event

BRIEF = """## Deliverables
Write `output/results.zip` containing at its root:
1. `balance.csv`
2. `notes.md`"""
ERROR = "notes.md missing required member"


async def exercise(cancel):
    with tempfile.TemporaryDirectory(prefix="ple-socket-") as directory:
        root = Path(directory)
        archive = root / "output/results.zip"
        archive.parent.mkdir()
        baseline = root / "baseline.json"
        actions = []

        def model(request):
            assert not cancel and request.url.host == "mock.invalid"
            messages = json.loads(request.content)["messages"]
            system = messages[0]["content"]
            if H.PLANNER[:60] in system:
                return event("Create the package.")
            if H.REVIEWER[:60] in system:
                actions.append("review")
                assert (ERROR in messages[1]["content"]) == (actions.count("review") == 1)
                return event("PASS")
            if messages[-1]["role"] == "user":
                repairing = archive.is_file()
                if repairing:
                    assert ERROR in messages[-1]["content"]
                actions.append("repair" if repairing else "issue")
                # Simulate a worker issuing the requested package. The evaluator
                # never runs an arbitrary worker-supplied command on this host.
                with ZipFile(archive, "w") as z:
                    z.writestr("balance.csv", "mass,unit\n10,kg\n")
                    if repairing:
                        z.writestr("notes.md", "The submitted mass is ten kilograms.")
            return event("Package issued.")

        def diagnostic(command):
            if command.startswith("if [ ! -f "):
                return "__PLE_NO_CONTRACT__\n"
            if H.INDEX_SCRIPT[:70] in command or H.TOOLS_SCRIPT[:70] in command:
                return ""
            parts = shlex.split(command)
            assert parts[:2] == ["python3", "-c"]
            script = parts[2]
            assert script in (H.SNAPSHOT_SCRIPT, H.STATUS_SCRIPT, H.HYGIENE_SCRIPT)
            assert parts[4] == directory
            # Restrict the real checks to the controlled temporary workspace.
            args = [sys.executable, "-c", script, parts[3], directory]
            args += [p for p in parts[5:] if p.startswith(("PLE_ARCHIVE:", "PLE_BASELINE_FILE:"))]
            return subprocess.check_output(args, text=True, cwd=directory, timeout=20)

        client = httpx.AsyncClient(transport=httpx.MockTransport(model), trust_env=False)
        with patch.multiple(H, BASELINE_FILE=str(baseline), CONTRACT_VERIFY_PATH=str(root / "none.py"),
                            MODEL="simulated", API_KEY="", BASE_URL="http://mock.invalid/v1",
                            ABLATION_BARE=False), patch.object(H.httpx, "AsyncClient", return_value=client):
            async with websockets.serve(lambda ws: protocol._handle(ws, H.solve), "127.0.0.1", 0) as app:
                uri = "ws://127.0.0.1:%s" % app.sockets[0].getsockname()[1]
                async with websockets.connect(uri, proxy=None) as ws:
                    await ws.send(json.dumps(dict(type="task", instruction=BRIEF, workdir=directory,
                                                  limits=dict(agent_timeout_sec=3600))))
                    async for frame in ws:
                        req = json.loads(frame)
                        kind = req["type"]
                        if kind in ("usage", "log"):
                            continue
                        if kind == "done":
                            if cancel:
                                assert actions == ["cancel"] and req["final_message"]
                            else:
                                assert actions == ["issue", "review", "repair", "review"], actions
                                assert req["final_message"] == "Package issued."
                                with ZipFile(archive) as f:
                                    assert sorted(f.namelist()) == ["balance.csv", "notes.md"]
                            print("PASS", *actions)
                            return
                        if cancel:
                            assert kind == "exec"
                            actions.append("cancel")
                            await ws.send(json.dumps(dict(type="cancel", reason="test")))
                            continue
                        result = dict(type="result", id=req["id"], ok=True)
                        if kind == "exec":
                            result.update(exit_code=0, output=diagnostic(req["command"]))
                        elif kind == "write_file":
                            assert req["path"] == str(baseline)
                            baseline.write_bytes(base64.b64decode(req["content_b64"]))
                            result.update(size=baseline.stat().st_size)
                        else:
                            raise AssertionError(req)
                        await ws.send(json.dumps(result))
                    raise AssertionError("Expected terminal frame")


async def main():
    await asyncio.wait_for(exercise(False), 60)
    await asyncio.wait_for(exercise(True), 10)


if __name__ == "__main__":
    asyncio.run(main())
