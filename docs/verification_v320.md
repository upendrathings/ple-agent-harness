# What breaks when the same deliverable is described differently?

In a development trial a local model requested the same directory listing five times during the work phase. The controller ended that phase. The host stopped before a grade was recorded. The attempt is unmeasured. A second problem appeared when reviewing the task instructions. The harness recognized some explicitly named files in numbered lists but missed requirements in tables and bullets. It could also expect a literal filename when a letter in the name stood for each member of a set.

## Measurement

We examined the instructions for all 29 public development tasks in the [Google Research PLE dataset](https://huggingface.co/datasets/google/physical-engineerings-last-exam) at revision `a10b6d1b56534e2b029615b9df903e13d0a20ad7`. Twelve briefs request a ZIP. For those briefs we manually listed 60 required top-level or uniquely named files. We expanded finite sets given explicitly in the brief. We excluded variable directory contents, formats offered as alternatives, and files whose names depend on separate project documents. The 17 other briefs served as negative controls for activating the archive rule.

For each eligible brief we built one temporary ZIP with its labeled filenames and one copy per omission. The file bodies are inert placeholders so the experiment can isolate name checks. We counted only a missing-member error identifying the removed name. An unrelated integrity failure earned no credit. We ran the same cases with both harness versions through the production delivery report. No model was called.

| Check | 3.19 | 3.20 |
|---|---:|---:|
| ZIP briefs with at least one recognized requirement | 7/12 | 12/12 |
| Extracted name sets matching our labels | 5/12 | 12/12 |
| Missing members identified by name | 26/60 | 60/60 |
| Complete name lists with a false missing-member error | 1/12 | 0/12 |
| Non-ZIP briefs activating the rule | 0/17 | 0/17 |

The new check found 34 additional omissions with no extra inference calls in this test. The 60 trials share 12 briefs. We used those briefs to design the change. They are neither independent trials nor a held-out estimate of improvement. These results concern filenames only. A correctly named calculation workbook can contain incorrect equations.

## Runtime change

The agent sees the extracted list while planning. On delivery the same list is checked against the ZIP directory. The parser handles more Markdown layouts and expands a variable only from a finite enumeration. When a requirement is ambiguous the agent still needs to consult the original brief. The runtime has no task IDs, benchmark labels or access to the test fixtures.

After three identical observations from a single file read, status check or simple directory listing, the controller omits that tool from the next request and suggests a different action. It restores the tool immediately afterward. This can happen twice per phase. Changing outputs, writes, solver commands and multi-tool batches are outside this intervention. The original five-turn stop remains a fallback. Scripted tests verify tool availability and restoration. Whether a model chooses a productive next step remains an open question.

## Reproduction and limitations

Run the environment setup in [the previous verification record](verification_v319.md) and the following commands in a clean checkout. Use a separate, authorized local copy of the dataset. Keep all private files outside the repository. The manifest is a JSON list with one object per brief. Each object has a local `brief` path and a list of required basenames in `members`. Use an empty list for a non-ZIP brief. The test targets packages called `output/submission.zip`. Only the offline comparison script assumes this path. The runtime reads the requested name.

```bash
set -eu
export PYTHONPATH="$PWD:$PWD/docs/tests" HARNESS_DIR="$PWD"
python docs/tests/test_v320.py
old=$(mktemp -d)
git show 9d62ba113e1397b3cfa8547bdb8365e7a2d3fc04:harness.py > "$old/v319.py"
python docs/tests/coverage_v320.py "$old/v319.py" "$PRIVATE_MANIFEST"
```

The private briefs and per-task labels are excluded. The self-contained tests include representative synthetic examples. The historical six development exports are unchanged. The official artifact checker warns that 23 tasks are missing and that the harness changed. These measurements do not add task scores.

## Integration

All 12 regression scripts passed locally. The v3.20 runtime passed all eight integration stages of Google’s kit (40357c967e22240509792623c54ffd4a61e044d3) with Qwen3-VL-2B-Instruct on a private CPU runner. The file-writing and MCP checks took 44 and 26 seconds respectively. Cancellation completed within ten seconds. That isolated copy omitted exports. We checked the historical artifacts separately and validated the submitted Gemini 4 Neon configuration. No Gemini performance score is claimed.
