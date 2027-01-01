# Verification record for Plan-Verify 3.14

This candidate keeps the original six exports. The new evidence concerns how the harness finds defects. The local examples use historical outputs, with no new model inference or grader calls.

## Reproduce the checks

From the repository root, use Python 3.12 in a disposable environment.

```bash
python -m pip install -r requirements.txt ifcopenshell==0.8.4 pytest==8.4.2 openpyxl==3.1.5 matplotlib
export HARNESS_DIR="$PWD"
python docs/tests/test_v312_harness.py
python docs/tests/test_v312_ablation.py
python docs/tests/test_v313_diagnostics.py
python docs/tests/test_v314.py
python docs/tests/test_v314_protocol.py
git show 715447f7fb66a29afe84cdd99302b3d0f10d821b:harness.py > /tmp/ple-v313.py
python docs/tests/replay_v314.py --baseline /tmp/ple-v313.py > /tmp/ple-replay.json
diff -u docs/replay_v314.json /tmp/ple-replay.json
python docs/tests/figures_v314.py
```

The comparison needs Git history for the named commit. Without it, omit the optional `--baseline` argument to compare only the current file checks with and without product replay. The reproduction checks the archived generator against a reviewed Git blob ID before running its copy. Use an isolated development environment. All IFC interventions are in memory.

## Observations

- The original 25 regression cases, three local control cases for the worker-only switch, the long-diagnostic test and seven new unit tests passed. The optional comparison with a pre-switch harness was omitted. A WebSocket loopback test with a scripted handler and evaluator exercised binary file round trips, MCP initialization and tool response, and cancellation of a pending request. The cancellation test initially failed when a worker completed with a cancellation exception at the same time as the stop event. Handling that outcome as a terminal done frame resolved it.
- The paired file-only checks on the six exports agreed with the v3.13 baseline on which tasks should block. Product replay found a third blocker. No inference, grader or task input was added to the submission. See [raw counts](replay_v314.json) and [29-task coverage](dev_coverage.csv). The coverage list uses Google's public [dev set index](https://github.com/google-research/ple/blob/40357c967e22240509792623c54ffd4a61e044d3/eval/dev_set.yaml).
- Historical trajectory steps 100 and 112 showed the product count dropping from 144 to 132 while the rack count stayed at 126. Step 115 logged a TypeError on a strict-validation attempt. The saved file was a Python generator. Running it again under IfcOpenShell 0.8.4 and validating the actual model found 129 incorrect representation labels plus one unparented site. Correcting both in memory still left the six claimed air handlers and six power units absent. No official grade was inferred.
- A single explicit output argument, a self-contained generator, a known baseline and a changed file are required for automatic IFC replay. Other command conventions need manual inspection by the worker and reviewer. Timeouts or unavailable libraries yield an incomplete-check notice. An object type is a label, so the inventory comparison highlights discrepancies for review. It cannot determine whether two labels refer to the same item.

## Live evaluation still required

The official kit at `40357c967e22240509792623c54ffd4a61e044d3` accepted the submission configuration and recognized six usable exports. The missing 23 count as zero. The harness version differs from the original runs, which triggers a reproducibility warning. No manifest or historical export has been rewritten.

From a checkout of [the official kit](https://github.com/google-research/ple), with the entry next to it, Docker available, and the model proxy configured outside the Git repository, run the commands below. The full check needs a real endpoint and can incur charges. Full live readiness remains unverified. The local attempt stopped because the proxy URL and key were unavailable.

```bash
uv run python -m kit validate ../ple-agent-harness
uv run python -m kit artifacts ../ple-agent-harness
uv run python -m kit check ../ple-agent-harness --cancel-test --env-file local.env
```

For the first paired evaluation, run the same task in clean copies at the same revision. In the second copy only, set `PLE_ABLATION: "bare"` under `env` in submission.yaml. Keep the same model, token cap, task revision and grading settings. Use a gated dataset account and Harbor as described in the [evaluation instructions](https://github.com/google-research/ple/blob/main/eval/README.md).

```bash
uv run python eval/run.py ../ple-agent-harness --tasks data-hall-mep-routing --env-file local.env --no-export --trials 1 --out runs/full-314
uv run python eval/run.py ../ple-bare --tasks data-hall-mep-routing --env-file local.env --no-export --trials 1 --out runs/bare-314
```

Keep failed attempts in the report. Compare task reward, failed rules, inventory, model calls, input and output tokens, runtime and cost. Repeat on the remaining tasks under both models before claiming broad improvement. Only official exports generated by the kit belong in the submitted artifacts directory.
