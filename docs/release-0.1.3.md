# Harnessary Bench 0.1.3

Portable kit 3.3.0, core 0.6.0, verification rules 0.1.2.
Results collected under [0.1.2](release-0.1.2.md) keep their scores, prompts and
protocol IDs. The new comparisons use repeat-v2 and separate standings.

## Measure model memory

Run `harnessary memory --help` for opt-in sampling of a single local server.
The [memory guide](memory.md) covers system RAM, NVIDIA VRAM and Apple silicon
unified memory. Use `harnessary-combine --memory` to bind the three samples
to the score reports. Open the combined memory file in Results → By memory.
Samples may miss brief peaks. They do not establish a minimum requirement.

## First test

Run `harnessary ranked plan` offline. For the portable download, replace
`harnessary` in any Python command with `python3 harnessary-test-kit.pyz`.
Use a local model with enough context for the prompt plus 8,192 generated
tokens. Substitute its exact API model ID and port. This command makes
two warmup requests and measures 32 cases. It never uploads anything.

```sh
harnessary ranked run dispatch-easy --model MODEL --port 8080 --output easy-1.json
```

For a comparison, freeze the same fully local stack, load order and engine
flags before starting. Use the [load rotation and stack file](release-0.1.2.md)
from the prior release. Run each task once per load. The ranked runner sends
its own two unscored warmups per pass. Save all three passes under fresh names
in chronological order. Include failures and never select the best three.
Use the JavaScript tools from the same release to check the reports.

```sh
harnessary-combine dispatch-easy stack.json easy.json easy-1.json easy-2.json easy-3.json
harnessary-verify easy.json
```

## Understand a score

- Choose `dispatch-easy` (four stops), `dispatch-medium` (five) or
  `dispatch-hard` (six or seven). These names describe problem size.
  Each level has four pairs per constraint and four impossible cases in total.
  One limit changes in each pair. The other tasks are `evidence`, `coding`,
  `inventory` and `reschedule`.
- Pair success still requires two fully correct responses in the same pass.
  Strict case success counts each side. Answer accuracy and content pair
  success also recognize a correct object in a single Markdown fence.
  Format compliance checks the response envelope (parseable bare object
  or tool action). A wrong field or argument can still cost the answer.
- Completion measures how often an attempt avoids both output and turn
  limits. The length-limit rate isolates token cutoffs. Capped or malformed
  responses stay in the denominator. Transport failure invalidates a pass.
- Route credit replays the proposed sequence, divides feasible points by the
  best available points, and awards zero for an infeasible plan. A correct
  impossibility claim earns full route credit. The optimal route measure also
  enforces cost, finish and alphabetical tie breakers. Only a correct answer
  includes all required totals. Routes are checked independently of reported
  correctness. Reports retain outcome codes, timings, bounded stop letters
  and peak reasoning counts when available, never raw replies or thoughts.
- Use one budget for every engine in a comparison. Temperature is zero and
  the completion ceiling is 8,192 per turn. The default `--reasoning server`
  leaves reasoning allocation to the engine. For `--reasoning capped`, first
  configure the server for 6,144 reasoning tokens per turn. The runner checks
  reported reasoning usage on every request and rejects missing or excessive
  counts. It cannot prove server configuration. The two policies produce
  distinct protocol IDs. Record actual launch flags on the engine component.
- Score spread is the highest minus lowest primary pass score in percentage
  points. Time spread uses the three per-pass means in seconds. Repetition
  measures stability on the same cases. It does not enlarge the sample.

## Public evaluations

For full ARC-Challenge, prepare the pinned [AI2 ARC](https://huggingface.co/datasets/allenai/ai2_arc)
test file under its existing license. Follow the prior manual warmup procedure
and collect each pass with the ARC adapter and its optional Python dependencies.

```sh
harnessary arc-run --dataset ARC_FILE --split ARC-Challenge --offset 0 --count 1172 --max-tokens 4096 --timeout 60 --model-component model --api-model MODEL --endpoint http://127.0.0.1:8080/v1 --stack stack.json --output arc-1.json
harnessary-combine arc-challenge-full stack.json arc.json arc-1.json arc-2.json arc-3.json
```

For a separate challenge track, generate a frozen suite plan for AIME 2025,
MATH-500 and MMLU-Pro. These are full upstream evaluations with their own
scoring rules and can take hours. Review dataset terms, estimates, task hashes
and each preflight check before execution. Install the pinned lm-eval
dependencies and regenerate the plan if any check is blocked.

```sh
harnessary ranked public-plan --stack stack.json --model MODEL --port 8080 --output public.json
harnessary suite-run --plan public.json --output-dir public-runs --execute
```

The planner makes no inference requests. Public suite results stay separate
from three-pass standings. No upstream question text ships with this release.
