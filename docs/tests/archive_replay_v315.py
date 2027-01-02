"""Remove one required ZIP member or CSV field per copy. Never edit the exports.

The fixture list is fixed independently of the parser under test. Only the
specific missing-item diagnosis counts. Unrelated errors do not earn credit.
"""
import argparse
import asyncio
import csv
import io
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import harness
from offline_artifact_audit import module
from test_v312_ablation import FakeSession
from test_v315 import archived_brief


MEMBERS = {
    "roof-deck-design": "deck_design.xlsx roof_deck_plan.dxf constraint_register.xlsx design_basis.md",
    "foundation-strategy": (
        "foundation_geometry.json ground_improvement_plan.json foundation_schedule.xlsx "
        "foundation_feasibility_matrix.md constraint_register.xlsx design_basis.md"
    ),
    "frame-extension-method": (
        "construction_sequence.csv stability_check.csv occupancy_report.csv temporary_works.json "
        "constraint_register.csv method_note.md"
    ),
    # A report is also required, but it has several valid formats. This checks the fixed name only.
    "mv-conveyance-study": "conveyance_study.xlsx",
}


def mutations(task, original):
    yield "control", "", original
    for name in MEMBERS[task].split():
        assert name in original
        yield "member", name, {k: v for k, v in original.items() if k != name}
        if name.endswith(".csv"):
            rows = list(csv.reader(io.StringIO(original[name].decode("utf-8-sig"))))
            for column, header in enumerate(rows[0]):
                stream = io.StringIO()
                csv.writer(stream).writerows(r[:column] + r[column + 1:] for r in rows)
                yield "column", name + "/" + header, {**original, name: stream.getvalue().encode()}


async def observe(h, instructions, root, archive):
    s = FakeSession(str(root))
    s.instruction = instructions
    rc = h.Recon()
    rc.baseline_ok = True
    snap = {str(archive): dict(loc=True, h="changed", stub=False, size=archive.stat().st_size)}
    with patch.object(h, "snapshot", AsyncMock(return_value=snap)), \
         patch.object(h, "run_contract_verifier", AsyncMock(return_value=None)):
        output, _ = await h.delivery_report(s, rc)
    assert "hygiene checked:" in output and "hygiene check crashed" not in output, output
    return output


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    versions = {"candidate": harness}
    if args.baseline:
        versions["submitted"] = module(args.baseline, "v314")
    totals = {k: dict(member=0, column=0, control=0) for k in versions}
    outcomes = []
    for task in MEMBERS:
        src, = (ROOT / "artifacts" / task / "files").rglob("*.zip")
        prompt = archived_brief(task)
        with ZipFile(src) as f:
            original = {name: f.read(name) for name in f.namelist()}
        for kind, key, files in mutations(task, original):
            with tempfile.TemporaryDirectory(prefix="ple-archive-") as tmp:
                dest = Path(tmp, "output", src.name)
                dest.parent.mkdir()
                with ZipFile(dest, "w") as z:
                    for name, content in files.items():
                        z.writestr(name, content)
                row = dict(task=task, kind=kind, item=key)
                for version, h in versions.items():
                    output = await observe(h, prompt, Path(tmp), dest)
                    if kind == "control":
                        # In controls measure only new false alarms under the required-member rule.
                        hit = "ARCHIVE CONTRACT ERROR:" in output
                    else:
                        name, _, field = key.partition("/")
                        word = field if field else name
                        hit = any(word in line and h.has_det_error(line)
                                  and ("missing" in line.lower() or "absent" in line.lower())
                                  for line in output.splitlines())
                    totals[version][kind] += int(hit)
                    row[version] = hit
            outcomes.append(row)
    summary = dict(cases={k: sum(r["kind"] == k for r in outcomes)
                          for k in ("control", "member", "column")}, hits=totals)
    print(json.dumps(dict(summary=summary, outcomes=outcomes), indent=2))
    print(json.dumps(summary), file=sys.stderr)
    assert summary["cases"] == dict(control=4, member=17, column=33)
    assert totals["candidate"] == dict(control=0, member=17, column=33)


if __name__ == "__main__":
    asyncio.run(main())
