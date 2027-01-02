# Plan-Verify 3.20

A Python agent for [Physical-Engineering’s Last Exam](https://www.kaggle.com/competitions/physical-engineerings-last-exam). The harness uses `google-cloud/gemini-4-neon` for the competition.

**Zero schema errors can coexist with twelve missing units.** A controlled replay of a saved data-hall generator found 130 strict validation errors. Two changes to an in-memory model removed them all. Six claimed cooling units and six power units were still absent. This finding led to separate checks for IFC rules and evidence of equipment counts.

[Verification record](docs/verification_v314.md) · [Replay results](docs/replay_v314.json) · [Coverage of all 29 tasks](docs/dev_coverage.csv) · [Historical runs](docs/ledger.md)

![Verification workflow](docs/figures/fig1_architecture_v314.png)

## What changed in 3.20

We checked the instructions for all 29 development tasks. On twelve ZIP briefs, the new parser identified 60 of 60 deliberately removed filenames, up from 26. One incorrect alert on a complete filename list also disappeared. See the [method, negative controls and limitations](docs/verification_v320.md). The agent now gets a one-turn prompt to change tools after three unchanged inspections. The earlier architecture diagram shows the underlying review loop.

## What changed in 3.19

The harness compares complete inventories across generator revisions. It can request a second look even when the model approves the work. It checks matching world corners for simple rectangular solids and tests for partial penetration between world-axis-aligned boxes. A bounded geometry tool can find an allowed translation or a minimum set of service locations along one axis. Neither test establishes full coordination of a building.

The [controlled experiments](docs/verification_v319.md) also cover missing files and columns in archives. Across 50 deliberate omissions, v3.14 identified none by name and v3.19 identified all 50. These are diagnostic results. The figures and six historical exports below predate this change.

## Runtime

- `serve.py` starts the WebSocket server. `protocol.py` handles evaluator messages, file transfers, tools and cancellation.
- `harness.py` records the initial files, plans the work, builds deliverables and sends independent checks to a reviewer. It reserves time for repair and a final verification pass. The server uses neither the development artifacts nor the test scripts.
- For a changed, explicitly specified self-contained Python generator with an IFC output at `sys.argv[1]`, the harness runs a temporary copy inside the task container. It reads the generated model, checks strict rules and reports an inventory. Cached results are keyed to the revision. Counts inferred from prose are advisory. Other CLIs remain subject to worker and reviewer verification.
- The runtime filters unchanged inputs from package checks, puts hard errors first in long reports and retains repair triggers after an empty review. When cancellation races a pending request, the server sends a terminal done frame.

## Reproduction and scope

Follow [the test and evaluation steps](docs/verification_v314.md). The committed artifacts cover six previous Flash-Lite runs. Local rewards average 0.0440 on these six and 0.0091 across 29 when missing exports contribute zero. The v3.14 replay flagged three historical zero-reward outputs, up from two. The three positive-reward outputs remained unflagged. This measures diagnostic coverage on a small, known sample. There is no new live Neon score.

![Observed compute and illustrative cost](docs/figures/fig2_score_and_cost_v314.png)

![Coverage and failure analysis](docs/figures/fig3_dev_evidence_v314.png)

Software is licensed under [Apache 2.0](LICENSE). See the [documentation license](docs/LICENSE.md) for the figures and writeup.
