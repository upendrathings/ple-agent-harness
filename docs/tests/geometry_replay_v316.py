"""Replay two checked-in generator revisions and a deliberately naive merge.

The two SHA checks below guard execution. The experiment uses temporary files
only. The development export, original drawings and official grader are never
modified or invoked. All counts concern these scripts' own IFC labels.
"""
from collections import Counter
from itertools import combinations
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import ifcopenshell as ifc
import ifcopenshell.geom as geom
from ifcopenshell import validate
from ifcopenshell.api.aggregate import assign_object
import numpy as np
from replay_v314 import reviewed_source, ROOT

FOLDER = ROOT / "artifacts/data-hall-mep-routing"
EARLY_HASH = "42f55cafee912051901df453dc39f278b1236c63df428e8bea41702baa1a20fb"


def sources():
    steps = json.loads((FOLDER / "trajectory.json").read_text())["steps"]
    early, = [s["observation"]["results"][0]["content"].partition("\n")[2]
              for s in steps if s["step_id"] == 97]
    if hashlib.sha256(early.encode()).hexdigest() != EARLY_HASH:
        raise RuntimeError("Unexpected historical source")
    final = reviewed_source(FOLDER).read_text()
    insertion = early[early.index("    # Place CRAHs"):early.index("    # Routing")]
    marker = "    # Tray and Busway"
    assert final.count(marker) == 1
    return {"earlier": early, "final": final, "restore_only": final.replace(marker, insertion + marker)}


def strict(model):
    log = validate.json_logger()
    validate.validate(model, log, express_rules=True)
    return dict(Counter(s["attribute"] for s in log.statements if s.get("level", "error") == "error"))


def measure(model):
    # Independent reference: tessellate solids in world coordinates. The library's
    # default output is metres. Convert to mm and confirm axis alignment before
    # treating overlaps of bounding intervals as true block intersections.
    config = geom.settings()
    config.set(config.USE_WORLD_COORDS, True)
    boxes = []
    for part in model.by_type("IfcElement"):
        shape = geom.create_shape(config, part)
        vertices = np.array(shape.geometry.verts).reshape(-1, 3) * 1000.
        vertices = np.round(vertices, 5)
        assert len(set(map(tuple, vertices))) == 8
        assert all(len(set(v)) == 2 for v in vertices.T)
        boxes.append((part.ObjectType, part.Name, vertices.min(axis=0), vertices.max(axis=0)))
    assert all(np.allclose(hi - lo, (600, 1200, 2000)) for role, _, lo, hi in boxes if role == "Rack")
    overlaps = []
    for a, b in combinations(boxes, 2):
        size = np.minimum(a[3], b[3]) - np.maximum(a[2], b[2])
        if np.all(size > 2.0):
            overlaps.append(dict(a=a[1], b=b[1], intersection_mm=size.tolist(),
                                 same_extent=bool(np.array_equal(a[2], b[2]) and np.array_equal(a[3], b[3]))))
    # An optimistic necessary condition only. Within each row, take the most
    # favorable y separation of ANY two edges, disregarding longitudinal reach
    # and vertical routing. Count the stated 25.4 mm of pipe insulation.
    rows = sorted({(lo[1], hi[1]) for role, _, lo, hi in boxes if role == "Rack"})
    def gap(lo, hi, service):
        pad = 25.4 if service == "Pipe" else 0.0
        return round(float(min(max(0., a[1] - pad - hi, lo - b[1] - pad)
                               for k, _, a, b in boxes if k == service)), 1)
    screen = []
    for lo, hi in rows:
        gaps = {service: gap(lo, hi, service) for service in ("Tray", "Busway", "Pipe")}
        screen.append(dict(row_y_mm=[int(lo), int(hi)], gaps_mm=gaps, possible=max(gaps.values()) <= 2500))
    return dict(products=len(model.by_type("IfcProduct")), elements=len(boxes),
                roles=dict(Counter(k for k, _, _, _ in boxes)), overlap_pairs=overlaps,
                lateral_screen=screen, possible_rows=sum(r["possible"] for r in screen))


def main():
    records = {}
    with tempfile.TemporaryDirectory(prefix="ple-revisions-") as wd:
        path = Path(wd, "design.ifc")
        for version, text in sources().items():
            src = Path(wd, "generator.py")
            src.write_text(text)
            path.unlink(missing_ok=True)
            subprocess.run([sys.executable, "-B", str(src), str(path)], cwd=wd, check=True, timeout=60,
                           stdout=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
            model = ifc.open(path)
            before = strict(model)
            initial = measure(model)
            for rep in model.by_type("IfcShapeRepresentation"):
                if rep.RepresentationType == "SweptSolid" and rep.Items and all(x.is_a("IfcBlock") for x in rep.Items):
                    rep.RepresentationType = "CSG"
            assign_object(model, products=model.by_type("IfcSite"), relating_object=model.by_type("IfcProject")[0])
            after = strict(model)
            repaired = measure(model)
            assert initial == repaired, "Schema-only change altered measured geometry"
            records[version] = dict(strict_before=before, strict_after=after, **repaired)
    print(json.dumps(dict(ifcopenshell=ifc.version, scope="Diagnostic, no official grades", cases=records),
                     indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
