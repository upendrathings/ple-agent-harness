# PLE Plan-Verify v3.13

An autonomous, model-agnostic harness for Google's Physical-Engineering's Last Exam competition. The submitted model configuration is `google-cloud/gemini-4-neon`. The v3.13 candidate builds on v3.12 gate hardening, retaining an evidence-preserving diagnostic summary when long status outputs are shortened.

## Architecture

1. **Recon:** discover the workspace, validators, tool catalogues and baseline hashes; unchanged stubs are not evidence of completion.
2. **Plan:** read-only constraint and deliverable mapping, grounding IDs in source specifications.
3. **Work:** prioritize complete early delivery, deterministic calculations, bounded concurrency and targeted edits.
4. **Check:** run format, archive, spreadsheet, IFC and optional contract diagnostics; unit-scale hints are advisory, not automatic failure.
5. **Review:** an independent context checks the prompt, raw outputs, actual application side effects and contract coverage.
6. **Fix:** make bounded repairs, repack outputs and verify again; a final deterministic repair is allowed after the second fix round if resources permit.
7. **Finish:** retain the most recent deliverable; surface diagnostic regressions in logs.

Long-context controls preserve the 1.8M-character and 820K-token thresholds with hysteresis (+250K chars/+100K tokens, 950K token ceiling). Dynamic MCP projection initially binds 30 relevant tools for large catalogues (40 native cap), appending new bindings to preserve the prefix when possible. Timeout-isolated hygiene workers report partial findings; v3.13 preserves hard-error classes and missing-path signals when the status text is clipped. These are engineering controls, not proof of a score lift on unseen tasks.

## Entry files

- `submission.yaml`: sponsored model, pinned dependencies, install and serve commands.
- `serve.py`, `protocol.py`, `harness.py`: runtime; no dependency on the dev artifacts.
- `artifacts/`: historical, exported dev outputs and provenance; never read by the runtime.
- `docs/ledger.md`: experimental run ledger; local judge results are distinguished from official scoring.
- `docs/tests/`: offline tests and diagnostic replay; not used in competition runtime.
- `docs/writeup/`: Kaggle writeup and evidence; the three figures are in `docs/figures/`.

## Reproduce checks

From a clone of Google's official [PLE repository](https://github.com/google-research/ple):

```bash
uv run python -m kit validate /path/to/ple-agent-harness
uv run python -m kit artifacts /path/to/ple-agent-harness
uv run python -m kit check /path/to/ple-agent-harness --cancel-test
```

The last command needs Docker and a correctly configured local model connection. Do not confuse `--no-smoke` with a full readiness test. A local model connection may incur charges; use credentials outside the repository and obtain budget approval. The sponsored model is selected for the competition only; no secret is included in the entry.

Offline regression tests (no model calls), from this repository:

```bash
python -m pip install -r requirements.txt
HARNESS_DIR="$PWD" python docs/tests/test_v312_harness.py
HARNESS_DIR="$PWD" python docs/tests/test_v312_ablation.py
python docs/tests/test_v313_diagnostics.py
# Optional offline artifact diagnostics; no model calls or graders:
python -m pip install openpyxl ifcopenshell
python docs/tests/offline_artifact_audit.py
```

### What is and is not measured

Current exported artifacts span six of the 29 dev tasks, from v3 through v3.5 using Gemini Flash-Lite; the local manifest mean is 0.0440 over those six (0.0091 over all 29). The other 23 have no exported outputs. Their original manifest is retained unmodified. There is no live measured v3.13/Neon score. The `PLE_ABLATION=bare` switch exists only for controlled local experiments and is absent from `submission.yaml`. See the writeup for the limitations of the recorded non-Google run and offline tests.

License: Apache-2.0.
