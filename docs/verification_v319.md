# Plan-Verify 3.19 verification

## When a check can change the outcome

Suppose the reviewer approves an archive because it opens. A mandatory CSV column can still be absent. We copied four historic development archives, removed one member or column per copy and ran the same check on each version. We credited a detection only if it named the missing item and signalled a repair. The reference list lives in the test script. The running agent derives requirements from the brief.

| Test | v3.14 | v3.19 |
|---|---:|---:|
| Specific missing member identified | 0/17 | 17/17 |
| Specific missing column identified | 0/33 | 33/33 |
| New archive-contract alerts on untouched archives | 0/4 | 0/4 |

These are related mutations of four examples used during development. Four quiet controls give little information about the false alarm rate elsewhere. Detecting an omission cannot establish that a replacement is correct.

## Geometry and repair

We restored the two missing equipment types to a saved data-hall generator, fixed the two schema issues and varied the distance between identical footprints. Independent tessellation gave six coincident pairs at a displacement of zero and six overlapping pairs at 600 mm. At 1,200 mm the boxes touched. At 1,300 mm a gap remained. The harness raised a spatial review only for the first two settings. A separate nine-element synthetic fixture exercises rotated profiles and reverse extrusion. It found one coincidence and one partial overlap while excluding oblique sweeps and hollow sections.

On two separately constructed development layouts, a scripted reviewer always approved a deliberate 150 mm cabinet overlap. With v3.14 the overlap remained in both. With v3.19 the controller reopened the work. A scripted worker selected the affected cabinet, axis, obstacles and permitted range, then applied the tool's suggested shift of −150 mm. The measured overlap fell to zero in both. When a worker refused the shift the warning survived and the clash remained. This exercise tests control flow. The two private layouts and scripted worker are outside this release. No model chose the repair.

The two geometry routines matched exhaustive enumeration on 3,000 small integer shift problems and 3,000 interval coverage problems. The agent must still choose correct input constraints, verify clearances and check other shapes. World-axis-aligned overlap checks do not test arbitrary pipe routes.

## Reproduction

Use Python 3.12 in a clean environment. Install the runtime requirements and the additional test dependencies. Run from the repository root with Git history available. The IFC tests execute the pinned, previously reviewed generator locally in temporary directories. Review the sources before running.

```bash
set -eu
python -m pip install -r requirements.txt ifcopenshell==0.8.4 numpy
export PYTHONPATH="$PWD:$PWD/docs/tests" HARNESS_DIR="$PWD"
old=$(mktemp -d)
git show a5d4cfadeb15bc35f37912594e902a4b8d527475:harness.py > "$old/v314.py"
python docs/tests/archive_replay_v315.py --baseline "$old/v314.py"
for test in docs/tests/test_*.py
do
  python "$test"
done
```

All eleven test scripts passed locally. The official kit at 40357c967e22240509792623c54ffd4a61e044d3 validated the Gemini 4 Neon configuration. Its integration checks passed on a runtime copy using local Qwen3-VL-2B-Instruct for model access, file writing, MCP and cancellation. The artifact check recognized six legacy exports and warned about the revision change and 23 missing tasks. No new model scores or judge results are claimed. No historical output was replaced.
