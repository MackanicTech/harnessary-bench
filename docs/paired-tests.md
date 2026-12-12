# Paired diagnostics

Will a model change its decision when a fact changes? A booking may look
identical until the replacement hold expires. A delivery that fits in the van
may miss a new deadline. Both sides must pass to earn the pair.

The five original tasks are fictional. A local report stays unranked.
To prepare a separate result for review, see [three-pass comparisons](release-0.1.2.md). This workflow
requires Python 3.10+ and no account, package dependencies, config file or
JavaScript runtime. Substitute `python3 harnessary-test-kit.pyz` for
`harnessary` with the portable kit, or `python3 runner/bench_cli.py` in
a source checkout. On Windows, `py -3` can launch the kit.

## Pick a task

```sh
harnessary paired list
harnessary paired plan --task coding --task evidence --depth quick
harnessary paired plan --depth standard --json
```

| ID | A passing answer | Further evaluation |
| --- | --- | --- |
| dispatch | Optimal courier route with accurate totals, or a correct impossibility finding | MATH-500 |
| inventory | One native stock action with exact arguments, accounting for duplicate movements and reserves | BFCL V4 |
| reschedule | Safely move a booking or protect the original, following the observed state of the simulation | τ-bench |
| evidence | Resolve a credit from dated notices, cite sources or flag missing or conflicting evidence | LongBench v2 |
| coding | Choose a Python fix and predict the corrected output for the first affected call | HumanEval+ and MBPP+ |

These follow-ups have their own tasks, setup, scoring and reporting rules.
A local diagnostic score cannot substitute for an upstream evaluation.

| Depth | Pairs per task | Cases per task | All five tasks |
| --- | ---: | ---: | ---: |
| quick | 4 | 8 | 40 cases |
| standard | 16 | 32 | 160 cases |
| extended | 48 | 96 | 480 cases |

Each task covers four scenarios equally. Larger sets include the smaller
sets in a different order. Never add results across depths. All examples are
public. Use Quick for a first check and pick coverage before comparing runs.

## Run and compare

Serve one open model on a loopback server with chat completions. Native
function calls are needed for inventory and reschedule. Start with a single
task if the server lacks tools. Check where the server runs inference.

```sh
harnessary paired run --task coding --port 11434 --report first.json --label "Baseline"
harnessary paired run --task coding --port 8000 --model MODEL_ID --report second.json --label "Candidate"
harnessary paired compare first.json second.json
```

Omit `--task` to run all five. The runner starts a foreground, isolated
Python process with the bundled scorer in a temporary directory. It sends
one case at a time to `127.0.0.1` at the selected port (default 11434).
Omitting `--model` asks `/v1/models` for a single model ID. Only the
instructions, case input, tool schemas and current conversation go to
`/v1/chat/completions`. The model never sees answer keys, future tool replies
or pair IDs. No generated code runs. Tool effects exist only in memory.

Use `--max-tokens` for the output limit per turn (default 4096, range
1–32768), and `--repeats` for one to five attempts at temperature zero.
A booking has at most nine calls plus a final response. Other cases take
one chat request. Model discovery is separate from the chat request budget.
The socket timeout is 180 seconds per blocking operation. A repeated case
starts from a fresh conversation. Repeats after the first change case order.

The runner writes a new JSON report in the working directory by default.
It records settings, label, model ID, per-case timing, reported token counts
when available and diagnostic flags. Raw model output and tool arguments
stay out of the report. Keep your own record of hardware, weights, engine,
prompt template and serving settings. Review labels and model IDs before
sharing. Local timings include all turns and can reflect other machine load.

## How to read a report

- Strict credit requires an exact answer with the required types and no
  extra or duplicate keys. Booking also requires the simulated actions to
  produce the correct final state. Object field order and spaces are ignored.
- Correct answers include otherwise exact JSON inside a single Markdown code
  block. The strict score still fails. Prose, competing blocks and truncated
  replies earn no credit. An invalid route can have multiple diagnostic flags.
- A complete pair requires two strict passes in the same repeat. Check move
  and keep-original decisions separately. Cases within a pair are related.
- Errors, interruptions, skipped cases and missing saved answers leave the
  run incomplete. Three consecutive server errors stop further requests.
  Model mistakes and length limits count as scored failures. Exit 0 means
  full coverage even if some answers were wrong.
- Use `paired compare A.json B.json --json` for machine-readable per-task
  results. It checks the reference cases, repeats, mode and protocol hashes,
  then recomputes totals from rows. A win is a strict pass where the other
  run failed. Ties include shared failures. Comparisons need the same task
  selection. No single ranking is calculated.

## Work offline

```sh
harnessary paired export --task coding --format prompts --output prompts.jsonl
harnessary paired export --task coding --format python --output coding.py
harnessary paired plan --task coding --offline
harnessary paired run --task coding --answers responses.jsonl --report replay.json
```

Save one JSON object per line with `id` and `answer`. For text tasks use
a raw response string to preserve formatting. Inventory needs a tool action
with `name` and `arguments`. Booking needs `calls` and `final`.
The optional exports `--format answers` and `--format simulator` include
solutions. Keep them separate from prompts. Grading the key tests the scorer
only. Offline reports omit timing and cannot be compared with live reports.

## Reproducibility

The Python distributions freeze the v3 reference set. The public JavaScript
core also provides deterministic eight-hex-digit variants through
`paired.selectField(id, depth, variant)` and `paired.fieldDownload(tasks)`.
Use the original exported script for alternate variants. The Python compare
command accepts the bundled reference set only. Hashes identify the prompt
JSONL, ordered dataset, scorer source excluding its data line, and settings.
They check compatibility and cannot authenticate a model or a local file.

Run `node scripts/build-paired.mjs --check` to verify the frozen reference
registry and Python template match the generators. To regenerate during
development, omit `--check`. Changing cases or scoring requires an explicit
protocol decision and updated fixtures.
