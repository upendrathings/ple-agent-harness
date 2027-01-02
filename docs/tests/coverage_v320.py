"""Compare archive diagnostics without loading solutions, graders or model keys.

Use two arguments, a path to the earlier harness.py and a private JSON array.
Each element is {"brief": "path/to/instruction.md", "members": ["file.csv"]}.
Use an empty list of members for a non-archive brief. Run only on trusted,
reviewed inputs. Filenames must be basenames. Test files never leave the ZIP.
"""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import harness
from archive_replay_v315 import module, observe


async def compare(version, rows):
    stats = dict(briefs=len(rows), archives=0, recognized=0, exact_sets=0, omissions=0,
                 caught=0, false_cases=0, spurious=0)
    for brief, keys in rows:
        rule = version.archive_contract(brief)
        if not keys:
            stats["spurious"] += int(bool(rule))
            continue
        stats["archives"] += 1
        stats["recognized"] += int(bool(rule))
        stats["exact_sets"] += int(set(rule.get("members", {})) == set(keys))
        for omit in [None] + keys:
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder, "output", "submission.zip")
                path.parent.mkdir()
                with ZipFile(path, "w") as archive:
                    for key in keys:
                        if key != omit:
                            archive.writestr(key, "fixture\n1\n")
                report = await observe(version, brief, Path(folder), path)
                alerts = [line for line in report.splitlines()
                          if "ARCHIVE CONTRACT ERROR:" in line and "missing required member" in line]
                if omit is None:
                    stats["false_cases"] += int(bool(alerts))
                else:
                    stats["omissions"] += 1
                    stats["caught"] += int(any("!" + omit + " missing" in line
                                              and version.has_det_error(line) for line in alerts))
    return stats


def main(baseline, manifest):
    rows = []
    for item in json.loads(Path(manifest).read_text()):
        keys = item["members"]
        if not isinstance(keys, list) or len(keys) != len(set(keys)) or any(
                not name or name in {".", ".."} or "/" in name or "\\" in name for name in keys):
            raise ValueError("Expected unique, simple filenames")
        rows.append((Path(item["brief"]).read_text(), keys))
    for label, version in [("baseline", module(Path(baseline), "baseline")), ("candidate", harness)]:
        print(label, json.dumps(asyncio.run(compare(version, rows))), flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
