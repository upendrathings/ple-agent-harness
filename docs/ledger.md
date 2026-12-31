# PLE Competition Run Ledger

Generated: 2026-12-29 (IST, UTC+5:30)
Harness repo: `/workspace/kaggle-agent-harness` (entry: `devrun-entry`, forwarder: `127.0.0.1:8787`)

## Summary Table (All Runs)

| Run Directory | Task | Discipline | Grader | Model | Version | Score (Reward) | Wall (s) | Calls | Input Tok | Cached Tok | Output Tok | Status | Root-Cause Notes |
|---|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---|---|
| `live-v2-dcsm-g35fl` | `data-center-site-model` | Civil | checks | `gemini-3.5-flash-lite` | v2 | 0.0000 | 2111 | 99 | 4,102,969 | 3,741,038 | 42,572 | ok | `EXTRACTION_FAILED`: 8 buildings `no_body` (invalid IFC tessellation type). |
| `live-v2-dcsm-g36f` | `data-center-site-model` | Civil | checks | `gemini-3.6-flash` | v2 | 0.0000 | 546 | 18 | 64,395 | 10,236 | 2,668 | ok | `EXTRACTION_FAILED`: `file:no_buildings` (stub/empty IFC, no `IfcBuilding`). |
| `live-v2-hydrogen-1` | `data-hall-mep-routing` | Mechanical | checks | `gemini-4-hydrogen` | v2 | — | 384 | 4 | — | — | — | CancelledError | Aborted early (model/forwarder signature test). |
| `live-v2-hydrogen-2` | `data-hall-mep-routing` | Mechanical | checks | `gemini-4-hydrogen` | v2 | 0.0000 | 519 | 9 | 11,979 | 0 | 430 | ok | Early stop / minimal output on `gemini-4-hydrogen`. |
| `live-v2-hydrogen-3-sigfix` | `data-hall-mep-routing` | Mechanical | checks | `gemini-4-hydrogen` | v2 | 0.0000 | 116 | 9 | 7,666 | 1,714 | 286 | CancelledError | Cancelled during signature-fix test. |
| `live-v2-mep-g35fl` | `data-hall-mep-routing` | Mechanical | checks | `gemini-3.5-flash-lite` | v2 | 0.0000 | 1165 | 111 | 2,496,381 | 2,194,599 | 50,353 | ok | `gate_0=PASS`; `ERR_CLASH` with **31,375** hard clashes; `gate_2=FAIL` (rows A–F unserved). |
| `live-v3-dcsm-g35fl` | `data-center-site-model` | Civil | checks | `gemini-3.5-flash-lite` | v3 | 0.0000 | 3066 | 189 | 11,539,999 | 10,357,005 | 181,035 | ok | `1_schema=PASS`, 7 buildings extracted; `GEOMETRY_INVALID` (`DH_P1` overlaps `RET`, `ROAD_P1` crosses `DH_P1`/`DH_P2`). |
| `live-v3-mep-g35fl` | `data-hall-mep-routing` | Mechanical | checks | `gemini-3.5-flash-lite` | v3 | 0.0000 | 522 | 81 | 1,714,629 | 1,276,820 | 37,723 | ok | `gate_0=PASS`; `ERR_CLASH` with **26,796** hard clashes (down from 31,375); `gate_2=FAIL`. |
| `live-v31-data-hall-mep-routing-g31fl` | `data-hall-mep-routing` | Mechanical | checks | `gemini-3.1-flash-lite` | v3.1 | — | 92 | 4 | — | — | — | CancelledError | Cancelled early during v3.1 transition. |
| `live-v31-foundation-strategy-g31fl` | `foundation-strategy` | Civil | checks-judge | `gemini-3.1-flash-lite` | v3.1 | 0.0000 | 807 | 88 | 3,091,453 | 2,511,239 | 16,387 | ok | 0% structured parse: incomplete fenced JSON block in `design_basis.md`. |
| `live-v31-mv-conveyance-study-g31fl` | `mv-conveyance-study` | Electrical | checks | `gemini-3.1-flash-lite` | v3.1 | **0.0791** | 565 | 64 | 1,353,718 | 816,599 | 12,936 | ok | Raw `combined_score=0.00851`, `mean_p=0.205`; 4 hard families 1.0 (`H05,H06,H10,H11`); 1-row `Register`, hardcoded Excel (no live formulas). |
| `live-v32-foundation-strategy-g31fl` | `foundation-strategy` | Civil | checks-judge | `gemini-3.1-flash-lite` | v3.2 | 0.0000 | 665 | 52 | 861,628 | 597,051 | 9,654 | ok | 3.6x fewer tokens; register recall `0.136`, but 2 zero-byte files inside `submission.zip` + unreadable `.xlsx` broke parse. |
| `live-v32-mv-conveyance-study-gemma4` | `mv-conveyance-study` | Electrical | checks | `gemma-4-31b-it` | v3.2 | — | 1209 | 4 | 11,744 | 0 | 38 | RuntimeError | Stopped after 19 min due to upstream Google AI Studio 503 overload (only 2 successful calls). |
| `live-v33-mv-conveyance-study-g31fl` | `mv-conveyance-study` | Electrical | checks | `gemini-3.1-flash-lite` | v3.3 | 0.0000 | 824 | 57 | 1,325,096 | 831,444 | 13,392 | ok | `parse_ok=True`, but **9/11 sheets in `conveyance_study.xlsx` were header-only (`max_row=1`)** (`Items, Segments, Structures, Pulls, Takeoff, LaborRates, EquipmentRates, Register, Findings`); `review 2` opened the workbook, printed empty/`None` item rows, and still returned PASS. |
| `live-v33-data-hall-mep-routing-g31fl` | `data-hall-mep-routing` | Mechanical | checks | `gemini-3.1-flash-lite` | v3.3 | 0.0000 | 643 | 68 | 660,279 | 252,542 | 15,573 | ok | `gate_0=FAIL` (`ERR_VALIDATE`, 1 EXPRESS error: `IfcProject.Name=None` violated `exists(self.Name)`); clash gate never ran; `UNIT SCALE WARNING` did not fire. |
| `live-v33-frame-extension-method-g31fl` | `frame-extension-method` | Civil | checks | `gemini-3.1-flash-lite` | v3.3 | **0.1243** | 1239 | 43 | 1,006,734 | 678,771 | 8,521 | ok | Raw `combined_score=0.0259`, `mean_p=0.3214`, `mean_O=1.0`. Passed 4/14 hard + 5/15 soft families. **B8 forfeit on all 31 items** (register recall 8%, 14 hard reqs forfeited) + physics/ID errors (`PS-1`, `POS-1`, 0-day strike, yard stock/gang caps exceeded). |

| `live-v33-roof-deck-design-g31fl` | `roof-deck-design` | Structural | checks | `gemini-3.1-flash-lite` | v3.3 | **0.042857** | 510 | 76 | 2,026,153 | 1,425,572 | 18,871 | ok, then daily RPD cap | Paper score `0.042857`; grader `combined_score=0.004592`. `parse_ok=True`. Hard families passed: H09, H15, H16 only (3/21). Soft passed: S04, S05. `hard_pass_rate=0`, `mean_p=0.107`, `mean_h=0.048`, register recall hard `0.185` (9 filed, 1 wrong, precision 0.889). Failures: catalogue combination not recognised (`sidelap type 'SCREW'`, support pattern `'36/3'`), so most analysis families say "cannot be analysed"; 3 gages used (18/20/22) vs max 2; 28 zone cells inside a framed opening; design-basis values disagree with re-derived loads; drift surcharges/bands wrong. Review 2 found duplicate/placeholder rows and identical calc values; fix2 rewrote the workbook and re-zipped, then the next model call hit the free-tier daily cap (`limit: 500` requests/day). |

| `live-v35-mv-conveyance-study-g35fl` | `mv-conveyance-study` | Electrical | checks | `gemini-3.5-flash-lite` | v3.5 | 0.0000 | 51 | 4 | 53,919 | 31,961 | 484 | HTTP 429 RPD cap | Cross-model off-peak probe: `v3.5` executed `recon → plan → fix1 → post-fix hygiene` cleanly (59.3% cache hit on 4 calls), then hit `gemini-3.5-flash-lite` free-tier daily cap (`limit: 500` requests/day); 0 files written. |

| `live-v35-mv-conveyance-study-g35fl-full` | `mv-conveyance-study` | Electrical | checks | `gemini-3.5-flash-lite` | v3.5 | **0.0968** | 1245 | 87 | 4,689,093 | 4,203,072 | 37,634 | ok | **Best Electrical score (+22.4% vs v3.1, recovers from v3.3 0.0 regression).** Raw `combined_score=0.01307`, `parse_ok=True`, `mean_p=0.251`, `register_rows_filed=20` (0 wrong), `H06_fill_jam=1.0`, `H09_excavation=1.0`, `S15_find_pickup=true`, **89.6% prefix cache hit**, 0 hygiene errors. |
| `live-v35-data-hall-mep-routing-g31fl` | `data-hall-mep-routing` | Mechanical | checks | `gemini-3.1-flash-lite` | v3.5 | 0.0000 | 577 | 98 | 2,160,446 | 1,565,253 | 31,110 | ok | `IfcProject.Name` fixed and basic `ifcopenshell.validate` passed; grader's strict `express_rules=True` caught `IfcShapeRepresentationTypes('SweptSolid', (IfcBlock,))` (`ERR_VALIDATE`, 130 violations — `IfcBlock` requires `CSG`). **72.5% prefix cache hit.** |

## Key Emerging General-Purpose Insights

1. **Deterministic archive-internal completeness & schema validation**:
   - Inspect `.xlsx` workbooks *inside* `.zip` deliverables and fail/warn whenever any non-optional sheet has `max_row <= 1` (header-only, 0 data rows) — prevents the `v3.3` `mv-conveyance-study` regression where `review 2` printed empty item rows and still returned PASS.
   - Run `ifcopenshell.validate.validate(..., express_rules=True)` deterministically on any generated `.ifc` file — catches 1-line EXPRESS failures like `IfcProject.Name = None` (`v3.3` `data-hall-mep-routing`) before grading.
2. **Constraint register recall is a hard-gate multiplier (B8 forfeit)**:
   - On `frame-extension-method`, an 8% recall `constraint_register.csv` caused B8 forfeit of 14 hard requirements across all 31 items. Deterministic register-row-count / clause-coverage checks against source documents are high-leverage across all `checks` and `checks-judge` tasks.

## Quota

`gemini-3.1-flash-lite` hit the free-tier daily request cap during `roof-deck-design` fix2: `Quota exceeded ... generate_content_free_tier_requests, limit: 500 ... requests per day`. The run still graded. No second deterministic task was started. Forwarder `python3 forward.py 8787` is still listening. No leftover Docker containers.

## Score note

Reported scores are the runner reward (paper score where the task applies the paper rule). Raw grader `combined_score` is lower on several checks tasks: frame-extension-method paper `0.1243` vs grader `0.0259`; mv-conveyance-study v3.1 paper `0.079106` vs grader `0.008510`; roof-deck-design paper `0.042857` vs grader `0.004592`.


## Dec 31, 2026 — Replay regrade of live v3.9 emergency-spillway-check (OpenRouter flint)

- **Run:** `runs/live-v39-emergency-spillway-check-or-flint-4/` (harness trial `attempt1/jobs/dev/emergency-spillway-check__qnJFDCj`, harness `v3.9`, model `openai-compatible/recursive/flint-v1.1:free` via OpenRouter, training/data sharing off).
- **Harness execution (unchanged, not re-run):** 31 model calls, 1,355,186 input tokens, 1,050,688 cached (77.5%), 35,667 output tokens; deliverable `/filesystem/Memo_to_Callaway_Spillway_2026-10-31.docx` (40,062 bytes).
- **Original grading:** verifier judge defaulted to `recursive/flint-v1.1:free` and timed out after 840 s (`GRADER_FAILED.txt`); unmeasured.
- **Regrade:** `uv run python eval/run.py --regrade ...` (replay of captured deliverables only, harness not re-run), replay trial `20261231-072150-regrade1/jobs/dev/emergency-spillway-check__pReHvLF`, finished 07:26 IST.
- **Judge:** `z-ai/glm-5.3:free` (provider Decart) through local forwarder `http://127.0.0.1:8788/api/v1`, `provider.data_collection = "deny"` enforced by the forwarder; account setting free-model training disabled. Judge choice: `google/gemma-4-31b-it:free` and `google/gemma-4-26b-a4b-it:free` were rate-limited upstream (429); other free models (NVIDIA Nemotron, Particle, INTELLECT) were refused by the no-training data policy; flint excluded as the slow judge.
- **Score (runner reward):** **0.216216** (grade.json score 0.21621621621621623). Status: `ok; graded again from its deliverables`.
- **Sub-scores:** rubric grading (`rendered_rubric`, `portable_weighted_rubric_equivalent`); no separate deterministic checks component. **8.0 / 37.0 weighted points**, 8 of 15 criteria passed.
  - Passed: #1 (w1), #4 (w1), #5 (w1), #6 (w1), #8 (w1), #10 (w1), #11 (w1), #13 (w1).
  - Failed: #0 (w10, no conclusion that no record grants a discharge right into the Windmill Ln curb and gutter), #2 (w1, 0.71 ft vs 0.60 ft crest-height discrepancy not stated), #3 (w10, 41.5 cfs master drainage study outflow at crest omitted), #7 (w1, sizing calculations + spillway section not both required), #9 (w3, 1.29 ft freeboard / 0.59 ft interval not flagged noncompliant vs 1.0 ft), #12 (w1, no signature block), #14 (w3, receiving curb and gutter not identified as County-accepted Phase 2 offsite work).
- **Honesty note:** This is a **local dev score with a non-official judge** (`z-ai/glm-5.3:free`), not a leaderboard score. The official grader's judge differs, so the official score may differ.
- **OpenRouter free quota:** 3 of 50 daily requests used (2 successful GLM probes + 1 judge call); upstream 429 probe failures did not count.
- Pre-regrade copy of the run kept at `runs/live-v39-emergency-spillway-check-or-flint-4.backup-before-regrade/`.
