# Harnessary Bench 0.1.4

Portable kit 3.4.0, core 0.7.0, verification rules 0.1.3.

## Test hard route planning

Start a fully local model server. Its context needs room for the prompt and
16,384 output tokens. Replace MODEL and 8080 with the exact model ID and port.
Use `python3 harnessary-test-kit.pyz` in place of `harnessary` for the portable kit.

```sh
harnessary ranked plan
harnessary ranked run dispatch-hard --model MODEL --port 8080 --output hard-1.json
```

Each pass makes two unscored warmups and sends the same 32 problems at
temperature zero. A transport failure invalidates the pass. The runner never
retries a missed answer or uploads the result. Use the
[stack and rotation guide](release-0.1.2.md) for three separate loads. The
ranked command handles both warmups itself. Rotate the starting configuration
each round, keep all outcomes and save the next two passes as hard-2.json
and hard-3.json. Combine them in chronological order with this release's core.

```sh
harnessary-combine dispatch-hard stack.json hard.json hard-1.json hard-2.json hard-3.json
harnessary-verify hard.json
```

The default leaves thinking time to the server. For a separate comparison
with `--reasoning capped`, configure a limit of 12,288 reasoning tokens per
turn on the server first. The runner checks every reported count, including
warmups. Missing or excessive reasoning usage invalidates a capped pass.
The overall completion limit includes reasoning and the final answer.

## Read the results

Each of 16 pairs changes a single constraint. Both answers must be correct
and in the requested format in the same pass to score the pair. The primary
score averages the three pair success rates. Individual accuracy counts each
of the 32 cases separately. Median pass time uses the mean client seconds
per case from each pass, excluding warmups.

The verifier replays each usable sequence, including the return trip. It checks
service windows, the depot cutoff, cargo, fees and required visits. A legal
route earns its fraction of optimal points. A correct impossibility claim earns
full route credit. Exact success still requires the optimal sequence with all
tie breaks, correct totals and exactly the requested fields.

- **Feasible routes** count legal trips and correct impossibility claims.
- **Missed deadlines** count trips that finish service late or return late,
  once per case. The two causes also have separate rates.
- **Total errors** count missing or wrong points, cost or finish for a retained
  sequence, even if the trip itself breaks a rule. The comparison uses the
  proposed trip's actual totals. A claim of impossibility requires zero points
  and null cost and finish.
- **Unusable answers** lack a replayable route or impossibility claim.
  Unknown or repeated stop letters, malformed answers and cutoffs stay in
  the denominator. Rule violations can overlap. All diagnostic rates use
  all measured attempts, including failures.

Repeat v3 retains the v2 case fields plus a bounded totals record on usable
routes. It contains an exact-field-set flag and three integers from zero to
one million or null. The value -1 marks an invalid or absent field. No
arbitrary response text or thinking trace is stored. Verification checks
consistency with retained observations. It does not establish authorship.

## Compatibility

Only hard planning moves to repeat v3. The cases, prompts, difficulty and
tie breaks stay fixed. Use [Bench 0.1.3](release-0.1.3.md) to reproduce
8,192-token hard planning. Its reports and scores remain verifiable in this
core, with separate protocol IDs. Do not mix versions or reasoning modes.
Other ranked tasks retain their 8,192-token ceiling and optional 6,144-token
reasoning cap. ARC, the public track and [memory reporting](memory.md)
retain their prior protocols.
