"""Compare diagnostics on saved outputs and isolate two independent IFC defects.

Runs only the reviewed Python export pinned below. The CLI uses a temporary
copy. No calls to a language model, task grader, or network endpoint.
"""
import argparse
import asyncio
from collections import Counter
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import harness as H
from offline_artifact_audit import checks

# Guard the local reproduction against running any unreviewed script.
REVIEWED = "80f3d638410e6715bbc9cb74cfd868d6dafc08a8"


def reviewed_source(folder):
    source, = (folder / 'files').rglob('*.py')
    data = source.read_bytes()
    blob = hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()
    if blob != REVIEWED:
        raise RuntimeError("Unexpected generator revision. Refusing replay.")
    return source


class ReplaySession:
    def __init__(self, prompt):
        self.instruction = prompt
        self.calls = 0

    def time_left(self):
        return 600

    async def exec(self, cmd, timeout_sec):
        import shlex
        cmd = shlex.split(cmd.removesuffix(" 2>&1"))
        if cmd[:3] != ["python3", "-c", H.IFC_REPLAY_SCRIPT]:
            raise ValueError("Unexpected tool command")
        self.calls += 1
        proc = subprocess.run([sys.executable] + cmd[1:], capture_output=True, text=True, timeout=timeout_sec)
        return dict(exit_code=proc.returncode, output=proc.stdout+proc.stderr, timed_out=False)


def inspect_product(folder, prompt, summary):
    import ifcopenshell as ifc
    from ifcopenshell import validate
    from ifcopenshell.api.aggregate import assign_object
    artifact = reviewed_source(folder)
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp, 'output', artifact.name)
        src.parent.mkdir()
        shutil.copyfile(artifact, src)
        session = ReplaySession(prompt)
        rc = H.Recon()
        rc.baseline_ok = True
        paths = [str(src)]
        live = {paths[0]: {"h": hashlib.sha256(src.read_bytes()).hexdigest()[:16]}}
        text = asyncio.run(H.replay_ifc(session, rc, paths, live))
        assert text == asyncio.run(H.replay_ifc(session, rc, paths, live)) and session.calls == 1
        assert H.has_det_error(text) and "130 strict validation errors" in text, text
        note = H.inventory_claims(summary, text)
        assert '6 CRAHs claimed, 0' in note and '6 PDUs claimed, 0' in note, note
        # An independent reproduction for the factorial experiment.
        path = Path(tmp, "product.ifc")
        subprocess.run([sys.executable, "-B", str(src), str(path)], cwd=tmp, check=True, timeout=60)
        basic = validate.json_logger()
        validate.validate(ifc.open(path), basic)
        cases = []
        for label, parent in ((False,False), (True,False), (False,True), (True,True)):
            model = ifc.open(path)  # restart from identical bytes for each cell
            if label:
                for rep in model.by_type('IfcShapeRepresentation'):
                    if rep.RepresentationType=='SweptSolid' and rep.Items and all(x.is_a('IfcBlock') for x in rep.Items):
                        rep.RepresentationType = 'CSG'
            if parent:
                assign_object(model, products=model.by_type("IfcSite"), relating_object=model.by_type("IfcProject")[0])
            strict = validate.json_logger()
            validate.validate(model, strict, express_rules=True)
            rules = Counter(x['attribute'] for x in strict.statements)
            inventory = Counter(x.ObjectType for x in model.by_type("IfcElement"))
            cases.append(dict(label=label, parent=parent, errors=sum(rules.values()), rules=dict(rules),
                              inventory=dict(inventory)))
        assert not basic.statements and [x['errors'] for x in cases] == [130,1,129,0]
        assert all(x['inventory']=={'Rack':126,'Tray':1,'Pipe':1,'Busway':1} for x in cases)
        return dict(ifcopenshell=ifc.version, basic_errors=len(basic.statements), cases=cases,
                    claim_advisory=note.strip(), extra_diagnostics=H.det_error_hits(text))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, help='Optional v3.13 harness.py for an exact paired comparison')
    args=parser.parse_args()
    if args.baseline:
        from offline_artifact_audit import module
        baseline=module(args.baseline,'v313')
    manifest = json.loads((ROOT/'artifacts/manifest.json').read_text())['tasks']
    evidence = dict(scope="Historical rewards. Fresh diagnostic replay only, without any regrading.",
                    exported=len(manifest), tasks={})
    for task, record in sorted(manifest.items()):
        folder = ROOT / 'artifacts' / task
        trajectory = json.loads((folder/'trajectory.json').read_text())
        check = checks(H, folder)
        assert check['status_exit']==check['hygiene_exit']==0, check
        before = check['blocking_diagnostics']
        if args.baseline:
            old = checks(baseline, folder)
            assert old['status_exit']==old['hygiene_exit']==0
            assert bool(old['blocking_diagnostics']) == bool(before)
        after = list(before)
        if task=='data-hall-mep-routing':
            result = inspect_product(folder, trajectory['steps'][0]['message'], (folder/'final_message.md').read_text())
            evidence['experiment']=result
            after += result['extra_diagnostics']
        m = trajectory['final_metrics']
        evidence['tasks'][task] = dict(model=trajectory['agent']['model_name'], reward=record['reward'],
                                      base_gate=bool(before), replay_gate=bool(after), **m)
    assert sum(t['base_gate'] for t in evidence['tasks'].values()) == 2
    assert sum(t['replay_gate'] for t in evidence['tasks'].values()) == 3
    print(json.dumps(evidence, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
