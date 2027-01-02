"""Controlled displacements on a hash-checked archived model. No model or grader calls."""
import asyncio
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import ifcopenshell as ifc
from geometry_replay_v316 import sources, measure, FOLDER
from replay_v314 import ReplaySession
import harness as H


async def trial():
    base = sources()["restore_only"]
    marker = "1000 + i*4000, 20000, 0, CRAH_DIM"
    assert base.count(marker) == 1
    base = base.replace('RepresentationType="SweptSolid"', 'RepresentationType="CSG"')
    base = base.replace('    building = api.run(',
                        '    api.run("aggregate.assign_object", model, products=[site], '
                        'relating_object=project)\n    building = api.run(')
    prompt = json.loads((FOLDER / "trajectory.json").read_text())["steps"][0]["message"]
    session, rc = ReplaySession(prompt), H.Recon()
    rc.baseline_ok = True
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp, "output", "solution.py")
        path.parent.mkdir()
        for dy in (600, 1200, 1300, 0):
            path.write_text(base.replace(marker, marker.replace("20000", str(20000 + dy))))
            ref = Path(tmp, f"ref{dy}.ifc")
            subprocess.run([sys.executable, "-B", str(path), str(ref)], check=True,
                           cwd=tmp, stdin=subprocess.DEVNULL, timeout=60)
            overlaps = measure(ifc.open(str(ref)))["overlap_pairs"]
            assert len(overlaps) == (6 if dy < 1200 else 0)
            assert all(o["intersection_mm"] == [600., 1200.-dy, 2000.] for o in overlaps)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
            args = session, rc, [str(path)], {str(path): {"h": digest}}
            text = await H.replay_ifc(*args)
            assert "Strict IFC check: 0 errors" in text, text
            assert await H.replay_ifc(*args) == text
            assert not H.has_det_error(text), text
            lines = [line for line in text.splitlines() if line.startswith(
                ("IFC COINCIDENT BLOCKS:", "IFC BLOCK OVERLAPS:"))]
            result = dict(shift_mm=dy, reference_pairs=len(overlaps), reports=lines,
                          spatial_review=bool(H.spatial_review(text)))
            results.append(result)
            print(json.dumps(result), flush=True)
            if "--baseline" not in sys.argv:
                assert bool(lines) == bool(overlaps) == bool(H.spatial_review(text)), text
                if overlaps:
                    assert len(lines) == 1 and "6 pair(s)" in lines[0], text
                    assert ("COINCIDENT" in lines[0]) == (dy == 0), text
    assert session.calls == 4


if __name__ == "__main__":
    asyncio.run(trial())
