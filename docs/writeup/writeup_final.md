# PLE Plan-Verify v3.6: Deterministic Verification & Cache-Preserving Harness

**Subtitle:** Zero-token IFC, archive, and formula verification gates plus 1.8M-char cache preservation for physical engineering on Gemini 4 Neon.

- **Repository:** https://github.com/upendrathings/ple-agent-harness (public, Apache-2.0)
- **Commit SHA (`main`):** `ec45bd721a0901ee810355bab61fa5e2f4d961b3`
- **Primary Stage 2 Model (`model_api`):** `google-cloud/gemini-4-neon`
- **Other Models Tested Locally (Dev):** `gemini-3.1-flash-lite`, `gemini-3.5-flash-lite`, `gemini-3.6-flash`, `gemini-4-hydrogen`, `gemma-4-31b-it` *(free-tier dev; Section 4)*
- **Dev Summary (6 exported dev tasks, free-tier Flash-Lite):** Best rewards `0.1243` (Civil), `0.0968` (Electrical, `v3.5` `gemini-3.5-flash-lite`), `0.0429` (Structural); mean over 6 exported tasks `0.0440` (`0.0091` over all 29 with 23 unrun = 0); dev cost `$0`; median wall time `10.8 min/task`; **Stage 2 `gemini-4-neon` analytical projection: `$7.58/task` at 85% cache**.

![Cover Banner](cover.png)

> **TL;DR:** PLE's `G = 0` hard-gate cliff zeroes deliverables on one schema, packaging, or formula error—even Google's `pi-opus` (`0.491` mean) scored `0.0` on 4 dev tasks. Across 20 live dev runs (`v2 → v3.5`) and `v3.6` hardening, `ple-plan-verify-v3` pairs **zero-token deterministic gates** (IFC EXPRESS + `IfcShapeRepresentation` + empty-geometry, ZIP/XLSX completeness, `#REF!/#DIV/0!` formula errors, post-fix re-checks) with **1.8M-char cache preservation** (projected **2.7×** `gemini-4-neon` cost cut, `$20.40 → $7.58/task`).

---

## 1. Insight & Empirical Failure Analysis (25 pts)

PLE scores tasks under a steep **hard-gate cliff**: `s = 0.4 * p + 0.6 * G * O'`, where `p` is constraint satisfaction, `O'` is normalized objective, and `G = 1` **iff every hard constraint passes**. One IFC schema violation, 0-byte zip member, header-only sheet, or broken formula zeroes `G` (and often the whole task). Even `pi-opus` (`0.491` mean across 29 dev tasks) scored **0.0** on `foundation-strategy`, `solar-witness-test-package`, `data-hall-mep-routing`, and `data-hall-mep-routing-offset` because it lacks deterministic deliverable verification.

Iterating across **20 live dev runs (`v2 → v3.5`, 15 completed graded)** spanning all 4 disciplines separated **model-capability limits** (physics/catalogue synthesis on Flash-Lite) from **harness-preventable `G = 0` cliffs**. Five failure classes dominated (Figure 3):

1. **IFC Schema, Representation & Geometry (7 runs + 2 starter zeros):** `v2` runs failed extraction (`8 buildings no_body` from non-entity STEP integers; `file:no_buildings` stub IFCs) or produced **31,375** MEP hard clashes. `v3` geometry checks lifted `data-center-site-model` to `1_schema=PASS` (7 buildings) and cut MEP clashes to **26,796**. In `v3.3`, a post-review fix wrote `IfcProject.Name = None` *after* review (`gate_0=FAIL`). In `v3.5`, hygiene fixed `IfcProject.Name` and passed basic `ifcopenshell.validate`, but strict `express_rules=True` caught **130** `IfcShapeRepresentationTypes('SweptSolid', (IfcBlock,))` mismatches (`IfcBlock` requires `'CSG'`). **`v3.6` closes both gaps** via `IFC REPRESENTATION ERROR` and `IFC EMPTY GEOMETRY ERROR`.
2. **Archive, Workbook & Formula Integrity (4 runs + 1 starter zero):** `foundation-strategy` (`v3.1`) scored 0% parse on an unclosed fenced JSON block; `v3.2` fixed JSON and cut input tokens **3.6×** (`3.09M → 0.86M`), yet failed on two **0-byte** members inside `submission.zip`. On `mv-conveyance-study`, `v3.1` scored `0.0791`, while `v3.3` regressed to `0.0` when **9/11 sheets** in `conveyance_study.xlsx` were header-only (`max_row = 1`) and the LLM reviewer still returned `PASS`. Blocking header-only sheets in `v3.4/v3.5` raised `mv-conveyance-study` to **`0.0968`** (+22.4% vs `v3.1`). `v3.6` adds `FORMULA ERROR` scanning (`#REF!`, `#DIV/0!`, `#VALUE!`, `#NAME?`, `#N/A`, `#NUM!`) across `.xlsx` (formulas + cached `data_only=True` values) and `.csv/.tsv`.
3. **Sparse Constraint Registers & B8 Forfeits (4 scored runs):** On `frame-extension-method` (`0.1243`), an **8% recall** `constraint_register.csv` caused B8 forfeits across all 31 items (14 hard requirements lost). `roof-deck-design` (`0.0429`) reached 18.5% recall; `v3.5` `mv-conveyance-study` (`0.0968`) grew filed rows from 1 to **20 rows (0 wrong, 100% precision)**.
4. **Non-Catalogue Component IDs (2 scored runs):** `frame-extension-method` invented `PS-1`/`POS-1`; `roof-deck-design` emitted unrecognised combinations (`SCREW`, `36/3`), aborting downstream analysis.
5. **Stage 2 Scaling Traps (Audit):** Auditing `v3.4` uncovered a `600K`-char compaction threshold that busted Gemini 4 prompt caches at 14% of its 1M window, plus a `75`-step work cap that would halt frontier models hours early.

![Empirical Failure Taxonomy](fig3_dev_failure_breakdown.png)
*Figure 3: Observed `G = 0` failure frequencies across 15 completed graded dev runs (20 total in `runs/ledger.md`) plus `pi-opus` starter zeros, mapped to the exact deterministic `v3 → v3.6` gates.*

---

## 2. Engineering Reasoning & System Architecture (25 pts)

**Core Thesis:** *LLM reviewers cannot reliably verify binary, structural, or schema integrity—an LLM reviewer printed empty workbook rows and still emitted `PASS`. Zero-token deterministic gates must verify every handoff, including after the final fix pass.*

`ple-plan-verify-v3` (`v3.6`) runs a 7-stage loop (Figure 1):

1. **Recon (≤25 steps):** SHA-256 baseline hashing (blocks unchanged stubs), validator auto-discovery, and **native MCP registration** when tools `≤ 40` (verified live in 7 s; 12/29 world-app tasks).
2. **Plan (≤25 steps):** Explicit deliverable checklist, verbatim catalogue-ID map, governing clauses, and solver plan.
3. **Work (≤220 steps):** Targeted `edit_file` patching (saves `$15/M` output tokens), parallel read-only calls (`MAX_INFLIGHT = 8`), `600 s` solver timeout, and `DeliveryWatch` pacing (first draft by 28%/50% budget).
4. **Deterministic Hygiene Gate (0 LLM tokens):** Inspects modified/archived deliverables before review and injects blocking tokens (`DET_ERROR_TOKENS`) that forbid `PASS` and trigger repair:
   - **Selective IFC EXPRESS & Representation Gate (`v3.4 + v3.6`):** Full `ifcopenshell.validate(..., express_rules=True)` flags even valid references, so `v3.6` enforces zero-false-positive high-signal checks: non-empty `IfcProject.Name`, basic `ifcopenshell.validate`, unit-scale and building-overlap checks, **`IFC REPRESENTATION ERROR`** (matching every `IfcShapeRepresentation`'s `RepresentationType` to its `Items`—`CSG`/`Clipping` for `IfcBooleanResult`/`IfcCsgSolid`/`IfcBlock`, `SweptSolid` for `IfcSweptAreaSolid`, `Brep` for `IfcFacetedBrep`, `Tessellation` for `IfcTriangulatedFaceSet`/`IfcPolygonalFaceSet`, plus non-entity items), and **`IFC EMPTY GEOMETRY ERROR`** (rejecting 0-geometry stubs).
   - **ZIP / XLSX / Formula Gate (`v3.2–v3.6`):** Rejects 0-byte/corrupt files, stale un-zipped edits, header-only multi-sheet workbooks (`max_row <= 1`), **`FORMULA ERROR`** (`#REF!`, `#DIV/0!`, `#VALUE!`, `#NAME?`, `#N/A`, `#NUM!` in formulas, cached values, and CSV/TSV), missing live formulas, and `<10`-row sparse registers.
   - **Structured Text Gate:** Validates every fenced JSON/YAML block and standalone JSON/CSV file.
5. **Independent Review (≤35 steps):** Fresh verifier prompt audits deliverables plus the Hygiene report and outputs `PASS`, `FAIL`, or `REVIEW_ERROR`.
6. **Targeted Fix (≤2 rounds, ≤60 steps/round):** Patches concrete findings via `edit_file` and re-archives `submission.zip`.
7. **Mandatory Post-Fix Hygiene Re-Check (0 LLM tokens):** Re-runs the full gate *after* the final fix pass, closing post-fix regressions (`v3.3` MEP).

**Version Ablations (`v2 → v3.6`):** `v2 → v3` lifted DCSM from `EXTRACTION_FAILED` to `1_schema=PASS` (7 buildings) and cut MEP clashes `31,375 → 26,796`; `v3.1 → v3.2` cut `foundation-strategy` tokens **3.6×** (`3.09M → 0.86M`); `v3.3 → v3.5` recovered `mv-conveyance-study` from `0.0000` to **`0.0968`** (+22.4% vs `v3.1`, **89.6%** cache); `v3.5 → v3.6` offline tests catch all **130** `IfcBlock`/`SweptSolid` mismatches on the real `v3.5` MEP IFC, non-entity items on `v2` DCSM, stub IFCs, and `#REF!/#DIV/0!` cells with **0 false positives** on `ground_truth.ifc`, `canary/model.ifc`, and `v3.5` `mv-conveyance-study`.

**Why This Transfers to Gemini 4 Neon:** Frontier models solve far more physics (`agy + Neon`: `0.507` on 56 hidden tasks) yet still hit silent packaging/schema zeros (`pi-opus`: 4 dev zeros). `v3.6` lifts artificial limits (`75`-step, `600K` compaction, `120 s` shell) while guarding Neon with zero-token gates.

![System Architecture](fig1_architecture.png)
*Figure 1: Seven-stage `ple-plan-verify-v3` (`v3.6`) loop with zero-token deterministic hygiene gates before review and after the final fix pass, native MCP exposure, and 1.8M-char cache-preserving context.*

---

## 3. Efficiency, Caching & Stage 2 Pareto Scaling (20 pts)

Stage 2 awards the **top 3 mean scores on the Pareto frontier** above `0.138` across **3 × 56 = 168 hidden runs** (6 h, 100M tokens, 2 CPUs, 4 GB RAM).

On `google-cloud/gemini-4-neon` (locked pricing: **$3.00/M** in, **$15.00/M** out, **$0.15/M** cached), cached input is **20× cheaper**. `v3.4`'s `600K`-char `compact()` mutated history at 14% of Gemini 4's `1,048,576` window, busting prefix caches. On an analytical Stage 2 profile (10M input + 120K output):
- **85% cached (`v3.5/v3.6`):** `10M×(0.15×$3.00 + 0.85×$0.15) + 0.12M×$15.00 = $5.78 + $1.80 = $7.58/task`.
- **40% cached (cache-busted `v3.4`):** `10M×(0.60×$3.00 + 0.40×$0.15) + 0.12M×$15.00 = $18.60 + $1.80 = $20.40/task` (**2.7× penalty**, Figure 2A).

Raising `CONTEXT_CHARS` to **`1,800,000`** (~450K tokens), `MAX_OUTPUT_TOKENS` to **`65,536`**, and `TOOL_RESULT_CHARS` to `24,000` preserves append-only prefixes. Live dev runs achieved **60.3%–91.2%** observed cache hit rates—including **89.6%** on `v3.5` `mv-conveyance-study` (`4.20M/4.69M` cached) and **72.5%** on `v3.5` MEP (Figure 2B)—while 0-token gates and `edit_file` cut wasted review/output tokens.

| Model (`model_api`) | Locked Price (In/Out/Cache) | Projected (85% cache) | Cache-Busted (40%) | Published PLE Score |
|---|---|---:|---:|---|
| **`google-cloud/gemini-4-neon`** | **$3.00 / $15.00 / $0.15** | **$7.58** | $20.40 | **0.507** (`agy`, 56 test) |
| `google-cloud/claude-opus-5-5` | $4.00 / $20.00 / $0.20 | $10.10 | $27.20 | 0.483 (`claude-code`, 56 test) |
| `google-cloud/gemini-4-carbon` | $4.00 / $20.00 / $0.20 | $10.10 | $27.20 | Unbenchmarked (no `xhigh`) |
| `google-cloud/gemini-4-hydrogen` | $1.50 / $7.50 / $0.075 | $3.79 | $10.20 | Unbenchmarked |
| `google-cloud/glm-5.2` | $1.40 / $4.40 / $0.14 | $3.82 | $9.49 | Unbenchmarked |

`gemini-4-neon` Pareto-dominates `claude-opus-5-5` and `gemini-4-carbon` (25% cheaper, higher published test score).

![Pareto Cost & Cache Efficiency](fig2_score_vs_cost_pareto.png)
*Figure 2: (A) Analytical Stage 2 per-task cost under locked Kaggle pricing (85% cache-preserved `v3.6` vs 40% cache-busted `v3.4`); (B) Observed input tokens, prefix cache hit rates (60.3%–91.2%), and rewards across live `v2 → v3.5` dev runs.*

---

## 4. Cross-Model Generalizability, Results & Limitations (15 pts)

| Task | Disc. | Model | Ver. | Reward | Raw Score | Wall (s) | Calls | Cache % | Key Outcome & Delta |
|---|---|---|---|---:|---:|---:|---:|---:|---|
| `frame-extension-method` | Civil | `gemini-3.1-flash-lite` | v3.3 | **0.1243** | 0.0259 | 1,239 | 43 | 67.4% | 4/14 hard + 5/15 soft; B8 forfeit (8% recall) |
| `mv-conveyance-study` | Elec. | `gemini-3.5-flash-lite` | **v3.5** | **0.0968** | 0.0131 | 1,245 | 87 | **89.6%** | +22.4% vs v3.1 (`0.0791`), recovers v3.3 `0.0`; 20 reg. rows |
| `roof-deck-design` | Struct. | `gemini-3.1-flash-lite` | v3.3 | **0.0429** | 0.0046 | 510 | 76 | 70.4% | 3/21 hard + 2 soft; unrecognised catalogue IDs |
| `data-hall-mep-routing` | Mech. | `gemini-3.1-flash-lite` | **v3.5** | 0.0000 | 0.0000 | 577 | 98 | **72.5%** | `IfcProject.Name` fixed; `IfcBlock/SweptSolid` gated in **v3.6** |
| `data-center-site-model` | Civil | `gemini-3.5-flash-lite` | v3 | 0.0000 | 0.0000 | 3,066 | 189 | **89.7%** | `1_schema=PASS`, 7 buildings (vs v2 `no_body`) |
| `foundation-strategy` | Civil | `gemini-3.1-flash-lite` | v3.2 | 0.0000 | 0.0000 | 665 | 52 | 69.3% | **3.6×** fewer tokens vs v3.1; 0-byte zip blocked v3.3+ |

**Cross-Model Evidence:** Standard OpenAI-compatible tool calling and model-agnostic gates require **zero code changes** to switch `model_api`. We ran multiple models on identical tasks: `mv-conveyance-study` (`gemini-3.1-flash-lite` `v3.1` `0.0791` / 60.3% cache & `v3.3` `0.0000` → `gemini-3.5-flash-lite` `v3.5` **`0.0968`** / **89.6%** cache—a combined model + harness gain), `data-hall-mep-routing` (`gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, `gemini-4-hydrogen`), and `data-center-site-model` (`gemini-3.5-flash-lite`, `gemini-3.6-flash`).

**Cross-Model Evidence (non-Google, MCP):** Live `v3.9` ran MCP task `emergency-spillway-check` on `recursive/flint-v1.1:free` (OpenRouter, zero-retention): 31 calls, **77.5%** cached, memo `.docx` produced. Replay-grading it with judge `z-ai/glm-5.3:free` scored **0.2162** (8.0/37 weighted points, 8/15 criteria). Local dev score; the official judge differs.

**Honest Limitations:** (1) Local runs used free-tier models (mainly Flash-Lite; `gemma-4-31b-it` hit HTTP 503s, `gemini-4-hydrogen` stopped early); we ran **0** live `gemini-4-neon` tasks and set `model_api: google-cloud/gemini-4-neon` for Stage 2 (permitted when disclosed). (2) Only **6/29** dev tasks ran (23 unrun = 0). (3) `$7.58/task` is an analytical projection, not a measured Neon invoice. (4) `v3.6`'s new gates were verified via offline regression tests on real broken artifacts rather than live reruns.

---

## 5. Verification, Reproducibility & Artifacts (15 pts)

Reproducible from `https://github.com/upendrathings/ple-agent-harness` (commit `ec45bd721a0901ee810355bab61fa5e2f4d961b3`):
- **Regression Suite:** `test_v31`–`test_v39` all pass (catching the 130 `IfcBlock/SweptSolid` mismatches on `v3.5` MEP, non-entity items on `v2` DCSM, stub IFCs, `#REF!/#DIV/0!` cells, header-only sheets, native MCP, and parallel reads, with 0 false positives on references and exported artifacts). In `v3.7`, 18/18 fault-injection and live Docker MCP tests (429/500/503, resets, slow-stream timeouts, malformed JSON/args, compaction, tool loops, and 141-tool MCP routing) pass; `v3.8` adds OOM diagnostics, long-thinking timeouts, signature preservation, token-based compaction, and contract checks. `v3.9` adds dynamic native MCP projection for >40-tool servers (top-30 relevant tools native, `mcp_bind_tools`, cap 40) and a skeptical reviewer auditing `/tmp/ple_verify_all.py` constraint coverage.
- **Kit & Sandbox Checks:** `kit validate entry` (**PASS**: `ple-plan-verify-v3, google-cloud/gemini-4-neon; egress none`); `kit artifacts entry` (**PASS**: 6/29 usable, `2.7 MiB` vs 512 MiB cap, 0 symlinks/LFS/secrets); `kit check --no-smoke --rebuild entry` (**PASS** on `submission.yaml` and Docker `build`: `111 MiB` in `20 s` vs 2 GiB / 30 min caps); prior live `kit check` on `devrun-entry` passed `listen` (`1 s`), `smoke` (`7 s`), and `mcp` (`7 s`). `REQUEST_TIMEOUT = 1700 s` stays inside the 30-min egress idle cutoff.
