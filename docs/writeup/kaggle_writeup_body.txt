# PLE Plan-Verify v3.13: Preserve Verification Evidence Under Long-Horizon Budgets

**Subtitle:** Model-agnostic deterministic repair gates, cache-stable tool routing and evidence-preserving diagnostics for physical engineering.

- **Repository:** https://github.com/upendrathings/ple-agent-harness (Apache-2.0).
- **Harness code commit:** `738f3dd7447f4ec328b23715d631cdace960d689`. **Final nominated commit:** enter the published 40-character HEAD on Kaggle.
- **Declared Stage 2 model:** `google-cloud/gemini-4-neon`.
- **Evidence:** 20 recorded early dev runs; six exported Flash-Lite outputs (mean 0.0440; 0.0091 across all 29). A separate local MCP run and offline regressions through v3.13 supplement, but do not replace, that historical evidence. No live Neon score. The competition allows a personal local model/judge with disclosure; Stage 2 uses only the declared sponsored model.

## 1. Insight and empirical failure analysis

Our hypothesis is that improving engineering reasoning alone is insufficient: models must also deliver verifiable, complete artifacts. On code-graded PLE tasks, a hard-constraint failure eliminates the normalized objective component (`s = 0.4p + 0.6GO'`, `G=0` if a hard constraint fails). A gate failure need not always force the entire score to zero. Even strong baselines have zero-scoring tasks; we do not assert their causes without examining their artifacts.

Five failure modes in the dev ledger:

1. **Representation and geometry.** Early IFCs failed extraction or had 31,375 MEP clashes; v3 reduced clashes to 26,796 on the same task/model. A later fix removed a required `IfcProject.Name`, and strict EXPRESS validation found 130 representation mismatches in a v3.5 MEP result. Verify after the last edit.
2. **Packaging and workbook integrity.** The v3.2 foundation archive included two zero-byte members despite successful JSON parsing. In v3.3 conveyance study, nine of eleven sheets were header-only and an LLM reviewer inspected empty rows yet returned PASS. Deterministic archive and sheet checks address that failure directly.
3. **Requirement coverage.** Frame-extension's register recalled only 8% of hard requirements; the roof-deck register reached 18.5%. Counts are useful advisory signals, not substitutes for checking all governing clauses.
4. **Grounding and engineering correctness.** Invented catalogue IDs and unsupported component combinations invalidated analysis despite syntactically usable outputs. Review must execute the actual CLI and validate engineering feasibility, not just formats.
5. **World-app coverage.** On emergency-spillway-check, a separate v3.9 Flint run produced a memo in 31 calls but missed decision-critical findings, including discharge rights, the specified outflow, freeboard noncompliance and signature block (8/15 criteria, 8/37 weighted points, local judge). This motivates read-after-write checks of actual application effects and explicit response coverage rather than extending file heuristics to every task.

**Fixed-artifact replay (Figure 3).** Independently replaying v3.9 and v3.12 diagnostics on all six exported files produced blocking diagnostic types on the same two old outputs: overlap/schema errors in the site IFC and zero-byte foundation archive members. The three nonzero-scoring outputs had no hard diagnostic types in either version. The remaining zero-scoring MEP artifact is a Python script: it compiles, but runtime geometry was not executed in this replay. All status/hygiene subprocesses completed; v3.12 took 0.32–2.45 seconds per artifact in this local environment. This illustrates where gates help and where they cannot establish correctness. Not new grading or a score lift.

![Dev evidence and replay](../figures/fig3_dev_evidence_v313.png)
*Figure 3: Historical scores and complete 29-task status breakdown: 23 absent, two zero-score artifacts with blocking diagnostics, one zero-score script, three positive scores.*

## 2. Engineering reasoning and system architecture

The seven-stage loop (Figure 1) pairs model reasoning with zero-LLM-token verification:

1. **Recon (zero model calls):** discover deliverable hints, validators, task tool catalogues and SHA-256 baseline hashes; unchanged stubs do not count.
2. **Plan (≤25 steps):** map exact paths, governing documents, catalogue IDs, hard constraints and verification strategy.
3. **Work (≤220 steps):** deliver an initial complete version early; use targeted file edits, eight-way read-only concurrency and a 600-second solver timeout. Serialize writes.
4. **Hygiene (zero LLM tokens):** check archives/CRC, empty files, header-only sheets, formula errors, structured text and IFC schema/representation/geometry. Check an optional executable constraint contract if provided. Detecting an invalid output is not the same as solving the engineering problem.
5. **Independent review (≤35 steps):** use a fresh context; inspect original task and files before worker claims. Audit catalogue grounding, contract completeness and actual MCP effects. Explicit questions, thresholds and sign-off elements must be checked.
6. **Targeted repair (≤2 rounds, ≤60 steps per round):** repair findings, regenerate packages and rerun checks.
7. **Post-fix recheck:** repeat the gate after the final fix and allow one further deterministic-triggered repair when resources remain.

**Hardening through v3.12.** Preserve verbatim provider tool-call metadata; retry transient transport and malformed responses; recover context limits; bound stream idle and wall time. Large MCP catalogues use TF-IDF ranking to bind the top 30 tools, with on-demand binding capped at 40. Append new bindings at the tail to preserve stable tool prefixes where possible. Isolate hygiene per file and preserve partial findings; root scanning is filtered against the recon baseline. Use a baseline file instead of a large argument to avoid Linux argument-length failures. Large metric UTM coordinates make scale warnings advisory; genuine footprint overlap remains blocking, including touching vertical extents according to observed grader behavior. We rejected brittle regex-based requirement coverage hard gates.

**v3.13: verification survives clipping.** The solver previously clipped long status reports before hard-error classification. A formula error, archive corruption or compile failure in the omitted middle could disappear, suppressing a repair. The new status helper classifies raw text first and carries forward omitted detected classes and missing-path signals in a bounded summary. A regression demonstrates each failure with ordinary head/tail clipping, then verifies that the candidate preserves it, without newly blocking advisory text or passing contract stdout. No additional model calls.

**Concrete trajectory: electrical conveyance study.** An expected licensed-engineer workflow would reconcile the governing criteria and drawings, identify viable routing alternatives by item, compute cable/conduit and installation quantities, reconcile supplier and labor rates, populate a traceable workbook and independently cross-check each constraint before issue. Expected workflow; not a licensed-engineer review. The exported v3.5 trace shows the agent inspecting templates and rate workbooks with openpyxl, technical PDFs with PyMuPDF, and a DXF drawing with ezdxf before building the package. It later reopened sheets and the register, checked formulas and archives, and issued a repaired package. Direct inspection of the exported workbook finds **11/11 non-header-only sheets, 438 formula cells and 20 requirement-register rows**. This contrasts with the v3.3 nine-header-only failure. Yet the recorded 0.0968 reward is low: populated workbooks and formula counts do not certify the selected routing, governing-clause coverage or quantities. v3.1→v3.5 changes model and harness, so the score difference is descriptive, not controlled. A stronger experiment would hold model, task, budget and grader fixed; the shipped bare-mode switch now makes that comparison reproducible.

![System architecture](../figures/fig1_architecture_v313.png)
*Figure 1: Budgeted execution, independent verification and post-fix hardening.*

## 3. Efficiency, caching and Stage 2 model choice

**Measured historical accounting:** six exported ATIF trajectories contain 22.28M input tokens, 18.83M cached and 286.8K output: an 84.49% token-weighted cache fraction. Individual phase usage is unavailable in these exports; trajectory steps are not model-call counts. On the same foundation task/model, v3.1 → v3.2 reduced input from 3.09M to 0.86M (3.6×) but still failed on archive integrity. Efficiency without usable outputs is not the objective.

Stage 1 ranks writeups only after four minimum checks; the top 100 advance. Stage 2 ranks eligible finalists on mean score and average cost over 56 hidden tasks × three runs; mean score must be at least 0.138 for prizes. The evaluator clones the exact nominated commit, regrades its artifacts and reproduces a random dev sample; we do not hand-edit artifacts or hard-code task answers. Each task runs under a six-hour limit, two CPUs, 4 GB RAM and 1 GB each for writable `/tmp` and `$HOME`. Neon has locked pricing of $3/M input, $15/M output and $0.15/M cached input. For a hypothetical 10M input/120K output profile:

- At 85% cache: $5.78 input + $1.80 output = **$7.58** per task.
- At 40% cache: $18.60 input + $1.80 output = **$20.40** (2.7×).
- Across historical observed cache extremes 60.3%–91.2% and 120K–400K output: **$5.81–$18.82**. Thinking output is billed at output rates; these are projections, not actual Neon invoices.

Compaction uses 1.8M characters or 820K API input tokens initially; v3.12 raises the next threshold (+250K characters/+100K tokens, capped at 950K tokens) to avoid repeatedly compacting long runs. Separate Plan, Work and Review contexts incur cold starts. MCP projection reduces native tool exposure (141→30 in an offline test); the token saving and live provider cache impact are not yet measured.

Published baseline scores favor Gemini 4 Neon (0.507 with agy) over Claude Opus 5.5 (0.483 with Claude Code) and the hypothetical identical token mix is 25% cheaper on Neon ($7.58 vs $10.10). Different baseline harnesses make this a model-selection rationale, **not** an empirical Pareto dominance claim for Plan-Verify. We choose Neon for its published performance and locked cost, with no assertion that this harness reproduces that benchmark.

![Score versus compute and projected model cost](../figures/fig2_score_and_cost_v313.png)
*Figure 2: Actual historical dev reward versus input-token budget (left), Neon cost sensitivity (right). Mixed tasks and models preclude inferring a controlled accuracy plateau. The long site-model run (11.54M input) still scored zero, implying geometry reasoning and validation—not merely extra tokens—are the remaining headroom.*

## 4. Cross-model evidence, results and limitations

| Task | Local model | Version | Reward | Calls | Cached % |
|---|---|---:|---:|---:|---:|
| frame-extension-method | Gemini 3.1 Flash-Lite | 3.3 | 0.1243 | 43 | 67.4 |
| mv-conveyance-study | Gemini 3.5 Flash-Lite | 3.5 | 0.0968 | 87 | 89.6 |
| roof-deck-design | Gemini 3.1 Flash-Lite | 3.3 | 0.0429 | 76 | 70.4 |
| data-hall-mep-routing | Gemini 3.1 Flash-Lite | 3.5 | 0 | 98 | 72.5 |
| data-center-site-model | Gemini 3.5 Flash-Lite | 3 | 0 | 189 | 89.7 |
| foundation-strategy | Gemini 3.1 Flash-Lite | 3.2 | 0 | 52 | 69.3 |

The 0.0791→0.0968 conveyance gain changes both model and harness; it cannot isolate either effect. A separate v3.9 Flint free-model run on emergency-spillway-check used 77.5% cached input and scored 0.2162 under a **non-official GLM 5.3 local judge** after replay; not part of the six exported scores and not an official leaderboard measurement.

**Portability:** provider-specific reasoning effort, Claude cache-control markers, fallbacks for rejected arguments, index-less streamed tool reconstruction and Gemini thought-signature preservation live behind a single `model_api` setting. A disabled-by-default dev-only bare mode is available for a future controlled same-model comparison; offline fake-model tests verify that its default path is unchanged. They do not measure generalization.

## 5. Reproducibility and submission evidence

`docs/ledger.md` records historical trial data; `artifacts/manifest.json` retains the original generated files and provenance. Six usable folders (23 absent) give a local mean of 0.0091 across all 29, before official regrading. No old results have been relabeled as v3.13 results.

The independent offline v3.12 regression suite (25 checks including 10b), four fake-model ablation checks, and new v3.13 clipping regression passed against this candidate. The latter reproduces a concrete lost-diagnostic bug and verifies the repair. The official `kit validate` and `kit artifacts` checks accept the candidate, with a warning because older artifacts predate it; full Docker build/smoke/MCP readiness and live Neon inference are not verified for v3.13. See `docs/offline_verification.md` and `docs/tests/` for exact procedures and limits. No model calls or grader calls were needed for the latest offline verification.

The remaining empirical gap is a controlled full-harness vs. worker-only pair using the same task/model/budget and official code grader, followed by broader dev coverage. A single pair would be illustrative rather than proof of generalized lift. Our contribution is a tested reliability mechanism, not a hidden-set score claim.
