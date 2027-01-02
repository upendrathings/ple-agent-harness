"""Replay a false PASS using the reviewed, public data-hall generator.

No external API or grading. The model is a script. The solve loop, generator,
filesystem checks and IFC measurements run for real in a temporary directory.
"""
import argparse
import asyncio
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import harness
from offline_artifact_audit import module
from replay_v314 import reviewed_source
from test_v312_ablation import FakeSession

FOLDER = ROOT / "artifacts/data-hall-mep-routing"
ORIGINAL = reviewed_source(FOLDER).read_text()
TASK = json.loads((FOLDER / "trajectory.json").read_text())["steps"][0]["message"]
CLAIM = (FOLDER / "final_message.md").read_text()
CORRECTED = ORIGINAL.replace('RepresentationType="SweptSolid"', 'RepresentationType="CSG"').replace(
    "    building = api.run(",
    '    api.run("aggregate.assign_object", model, products=[site], relating_object=project)\n'
    "    building = api.run(")
assert 'relating_object=project' in CORRECTED and 'RepresentationType="CSG"' in CORRECTED


def event(text=None, tool=None):
    if tool:
        args = json.dumps(tool)
        first = dict(index=0, id="scripted-call", type="function",
                     function=dict(name="write_file", arguments=args[:80]))
        rest = dict(index=0, function=dict(arguments=args[80:]))
        chunks = [dict(tool_calls=[first]), dict(tool_calls=[rest])]
    else:
        chunks = [dict(content=text)]
    choices = [dict(delta=d, finish_reason=None) for d in chunks]
    choices.append(dict(delta={}, finish_reason="tool_calls" if tool else "stop"))
    stream = "".join("data: " + json.dumps({"choices": [c]}) + "\n\n" for c in choices)
    return httpx.Response(200, headers={"content-type": "text/event-stream"},
                          content=(stream + "data: [DONE]\n\n").encode())


class Session(FakeSession):
    async def usage(self, *args):
        pass


def warned(message):
    return "6 CRAHs claimed, 0" in message and "6 PDUs claimed, 0" in message


async def run(h, bare, mode):
    with tempfile.TemporaryDirectory(prefix="ple-flow-") as tmp:
        wd = Path(tmp) / "work"
        (wd / "output").mkdir(parents=True)
        path = wd / "output" / "solution.py"
        session = Session(str(wd))
        session.instruction = TASK
        steps, reviews, repairs = [], [], []

        def responder(request):
            data = json.loads(request.content)
            messages = data["messages"]
            system = messages[0]["content"]
            last = messages[-1]
            assert request.url.host == "mock.invalid" and data["stream"] and len(steps) < 20
            if h.PLANNER[:60] in system:
                steps.append("plan")
                return event("Prepare and verify the requested generator.")
            if h.REVIEWER[:60] in system:
                steps.append("review")
                body = messages[1]["content"]
                reviews.append(dict(errors130="130 strict validation errors" in body,
                                    zero="Strict IFC check: 0 errors" in body, warning=warned(body)))
                return event("PASS")
            if not path.exists():
                steps.append("write")
                return event(tool=dict(path=str(path), content=ORIGINAL if mode == "original" else CORRECTED))
            if last["role"] == "user":
                repairs.append(warned(last["content"]))
                if path.read_text() == ORIGINAL:
                    steps.append("schema repair")
                    return event(tool=dict(path=str(path), content=CORRECTED))
                steps.append("reconcile")
                assert repairs[-1], "The worker must receive the actual discrepancy."
                return event("Unable to verify the claimed equipment. The measured inventory contains "
                             "126 racks, 1 tray, 1 busway and 1 pipe.")
            steps.append("summary")
            return event(CLAIM if mode != "neutral" else "Generated 126 racks, 1 pipe, 1 tray and 1 busway.")

        client = httpx.AsyncClient(transport=httpx.MockTransport(responder), trust_env=False)
        with patch.multiple(h, BASELINE_FILE=tmp + "/baseline.json", CONTRACT_VERIFY_PATH=tmp + "/none.py",
                            MODEL="simulated", API_KEY="", BASE_URL="http://mock.invalid/v1",
                            ABLATION_BARE=bare), patch.object(h.httpx, "AsyncClient", return_value=client):
            result = await h.solve(session)
        assert path.read_text() == (ORIGINAL if bare else CORRECTED)
        return dict(mode=mode, bare=bare, steps=steps, review=reviews, repair_had_warning=repairs,
                    final_file="original" if bare else "schema fixed only",
                    final_retains_claim="6 CRAHs" in result and "6 PDUs" in result)


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, help="Submitted v3.14 harness.py")
    args = parser.parse_args()
    versions = {"candidate": harness}
    if args.baseline:
        versions["submitted"] = module(args.baseline, "v314")
    cases = [(True, "original"), (False, "original"), (False, "corrected"), (False, "neutral")]
    results = {}
    for name, h in versions.items():
        records = [await run(h, bare, mode) for bare, mode in cases]
        assert records[1]["review"][0]["errors130"] and records[1]["review"][1]["zero"]
        assert records[2]["review"][0]["warning"] and records[2]["review"][0]["zero"]
        assert not records[3]["repair_had_warning"]
        assert [r["final_retains_claim"] for r in records] == [True, name == "submitted", name == "submitted", False]
        results[name] = records
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
