#!/usr/bin/env python3
"""Offline diagnostics on exported dev artifacts; never used by serve.py or grading.

Copies files to temporary locations before running the gates. Does not run
deliverable programs, invoke graders or call a model. Optional --baseline is a
previous harness.py. Install openpyxl and ifcopenshell for complete local checks.
The test is diagnostic, not a model run or an estimate of score improvement.
"""
from __future__ import annotations
import argparse, importlib.util, json, os, pathlib, shutil, subprocess, sys, tempfile, time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


def checks(m, task):
    with tempfile.TemporaryDirectory(prefix="ple-audit-") as tmp:
        root = pathlib.Path(tmp) / 'files'
        shutil.copytree(task / 'files', root)
        paths = sorted(str(p) for p in root.rglob('*') if p.is_file())
        started = time.monotonic()
        # Explicit hints: this is an offline replay, not a recon snapshot.
        s = subprocess.run([sys.executable, '-c', m.STATUS_SCRIPT, json.dumps(paths), str(root)], capture_output=True, text=True, timeout=120)
        h = subprocess.run([sys.executable, '-c', m.HYGIENE_SCRIPT, json.dumps(paths), str(root)], capture_output=True, text=True, timeout=180)
        out = '\n'.join((s.stdout, s.stderr, h.stdout, h.stderr)).replace(str(root), '<artifact>')
        hits = m.det_error_hits(out) if hasattr(m, 'det_error_hits') else [tok for tok in m.DET_ERROR_TOKENS if tok in out]
        return {'elapsed_seconds': round(time.monotonic()-started,3), 'status_exit':s.returncode, 'hygiene_exit':h.returncode, 'blocking_diagnostics':hits, 'diagnostics':out.strip()}


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--baseline', type=pathlib.Path)
    args=ap.parse_args()
    candidates={'candidate':module(ROOT/'harness.py','candidate')}
    if args.baseline: candidates['baseline']=module(args.baseline,'baseline')
    results={}; totals={}
    for folder in sorted((ROOT/'artifacts').iterdir()):
        if not folder.is_dir() or not (folder/'files').exists():continue
        result={k:checks(m,folder) for k,m in candidates.items()}
        metric=folder/'trajectory.json'
        if metric.exists():
            vals=json.loads(metric.read_text())['final_metrics']; result['trajectory_metrics']=vals
            for k,v in vals.items():
                if isinstance(v,(int,float)):totals[k]=totals.get(k,0)+v
        results[folder.name]=result
    print(json.dumps({'scope':'Exported dev deliverables only; not scored; no model calls','trajectory_totals':totals,'tasks':results},indent=2))

if __name__=='__main__':main()
