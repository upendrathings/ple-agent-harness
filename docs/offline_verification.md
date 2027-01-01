# Jan 1 offline verification (candidate)

**No model API calls, no live grader calls and no changes to historical artifacts.** The v3.12 source from `7a6df1a` was merged locally with `1587e2e`; the merge had no conflicts. A targeted v3.13 change addresses clipped diagnostic output. The original Kaggle v3.9 entry remains untouched.

## Replayed file diagnostics

The six committed artifacts were copied to temporary directories and examined by the v3.9 and v3.12 `STATUS_SCRIPT` and `HYGIENE_SCRIPT`. The copied script deliverable was syntax-checked, **not executed**. Environment: Python 3.12, IfcOpenShell 0.8.4 and openpyxl. This is a comparison of diagnostics on fixed old outputs, not an end-to-end harness or reward ablation.

| Artifact | v3.9 blocking diagnostic | v3.12 blocking diagnostic | v3.12 elapsed, s |
|---|---|---|---:|
| data-center-site-model | IFC validation, EXPRESS, overlap | IFC validation, EXPRESS, overlap | 2.446 |
| data-hall-mep-routing | None | None | 0.315 |
| foundation-strategy | Zero-byte files | Zero-byte files | 1.049 |
| frame-extension-method | None (sparse-register advisory) | None (sparse-register advisory) | 0.576 |
| mv-conveyance-study | None | None | 1.095 |
| roof-deck-design | None (spreadsheet/register advisories) | None (spreadsheet/register advisories) | 0.819 |

All twelve replay invocations completed (both status and hygiene subprocesses exit 0). Two of the six old task outputs had blocking diagnostic types in both versions; three nonzero-reward tasks had none. The zero-scoring MEP output was a Python script, not its emitted IFC; a syntax check alone cannot establish physical correctness. This is not a false-positive or false-negative rate for the full benchmark.

## Trajectory accounting

Six exported ATIF-v1.7 trajectories: 22,284,053 prompt tokens; 18,826,724 cached tokens; 286,825 output tokens; 591 trajectory steps. Token-weighted prefix cache fraction: **84.49%**. These are historical Flash-Lite runs; phase-level usage metrics are not present, and a trajectory step is not necessarily one model call. No Neon invoice or Stage 2 score claimed.

## New regression

A long synthetic diagnostic stream puts a formula error, archive CRC error or python compile failure in the omitted middle. The old generic `clip()` function loses the error. The candidate `_clip_diagnostics()` preserves the detected class, and the unit test verifies that the live status helper preserves both hard-error and missing-path signals. Passing contract stdout and ordinary advisory text remain nonblocking. No model calls required. This avoids losing a repair trigger without expanding the list of hard gates.

## Remaining verification

- Full Docker build/listen/smoke/MCP and cancellation readiness check in the official kit (Docker unavailable in this verification environment).
- Controlled paired full-vs-bare local experiment, same model/task/budgets; record score and provenance. A single pair is illustrative, not proof of a population effect.
- Final Stage 2 model remains unmeasured locally; historical dev artifacts cannot substantiate a new harness's performance.

## Candidate regression status

The v3.12 regression suite (25 checks, including 10b) passed against the v3.13 candidate with IfcOpenShell installed; malformed synthetic IFC fixtures produced ignored destructor warnings from IfcOpenShell 0.8.4, without assertion failures. The ablation suite initially encountered a SOCKS proxy initialization dependency on the cloud host, then passed all four checks in a clean, credential-free environment, including comparison with the pre-switch harness. The new clipping regression passed. The test suites use synthetic/fake model interactions; they do not demonstrate live-model improvement. No Docker smoke or new dev scores were obtained.

A candidate-only GitHub Actions workflow is prepared to run the official Docker **build** on a standard public Linux runner, with read-only repository permissions and no model secret, when the `ple-v313-candidate` branch is pushed. The workflow has not been executed; even a passing build is not a connectivity/smoke/MCP test. It pins the official kit revision used here (`40357c9`).

## Additional rule-aligned checks (Jan 1)

The official [Kaggle overview](https://www.kaggle.com/competitions/physical-engineerings-last-exam/overview) and [rules](https://www.kaggle.com/competitions/physical-engineerings-last-exam/rules) were checked directly. The score-versus-compute plot now shows historical dev reward against actual prompt-token budgets; the second panel is separate projected cost. The failure figure accounts for all 29 tasks, not just the six exports. The conveyance workbook was independently opened (11 sheets, 438 formula cells, 20 register rows); the trace shows spreadsheet, PDF and DXF inspection. No raw task inputs are added to the repository. The exact nominated commit SHA must be placed at the top of the live Kaggle writeup after it is published. No extra submission is allowed. Winner documentation license is CC BY 4.0; source code remains Apache-2.0. The full kit check is an eligibility gate, not optional; a GitHub Docker-build pass alone does not meet it.
