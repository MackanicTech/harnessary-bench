# Benchmark suites

For new long-running experiments, use the [standalone Bench workflow](standalone-bench.md).
`harnessary run --preset standard` provides detached supervision, durable task
checkpoints, pause-aware active deadlines and a local monitor. The `suite-*`
commands documented below remain compatibility interfaces; their older
benchmark-level continuation behavior is not the new supervisor's recovery model.

Harnessary Bench includes one catalog for inference performance, practical workloads
and explicit upstream runner integrations. The original response and tool smoke
commands remain available unchanged. The full suite is configured at
[/test#benchmark-suite](https://harnessary.com/test#benchmark-suite).

## Choose the work

Choose Recommended, a use-case preset, individual benchmarks, or All benchmarks.
All means a snapshot of every catalog entry, not an unbounded cross product of
models, context lengths and settings. Each selected test has one cell per recipe
and repetition. There is a maximum of 256 cells and 16 recipes per plan.

Performance includes input-processing and generation probes, context sweeps,
concurrency, shared-prefix comparisons, mixed requests and a sustained window.
These are client observations; native server timings retain their own names.
Chunk timestamps are not per-token inter-token latency, end-to-end goodput is not
decoder throughput, and repeated prefixes do not prove a cache hit.

Workloads include multi-turn conversation, semantic structured extraction,
bounded tool selection, stateful agent episodes, code-expression verification,
document answers and citations, batch records and reasoning. They have public
deterministic fixtures. They are diagnostic protocols, not replacements for
large private capability benchmarks. Structured output compares prompt, JSON and
JSON-schema API modes and separates first-pass semantics from repaired results.
Code fixtures use a bounded arithmetic interpreter; general generated code is
evaluated only by an explicitly configured upstream sandbox.

### Versioned tool and agent diagnostics

Tool selection and agent fixtures now use protocol **2**. Other native workload
protocols remain **1**. The tool task prompt explicitly requires exactly one
JSON object, without Markdown or explanations. The primary `task_success` score
still requires the strict response contract, the correct answer, required tool
use and the correct final fixture state. A successful HTTP response does not
establish any of these outcomes.

The report also retains five separately named measures:

| Metric | Scope |
| --- | --- |
| `final_json_validity` | The whole final content is one JSON object |
| `semantic_answer_accuracy` | The unambiguously extracted answer equals the expected fixture answer |
| `semantic_task_success` | Extracted answer, required tool use and final fixture state are all correct; a secondary diagnostic |
| `required_tool_use` | Every required fixture tool was used |
| `final_state_accuracy` | The fixture ended in its expected state |

For example, a correct object inside a JSON code fence can pass the semantic
checks while failing strict format and the primary score. The failure reason
then says `final-answer-format` rather than implying the tool workflow failed.
Malformed tool calls, tool-budget exhaustion, ambiguous/wrong answers, incorrect
state, transport errors and token-limit truncation have distinct diagnostics.
Per-request finish reasons remain available even when response delivery succeeds.

The secondary `whole-or-single-json-fence-v1` extractor never receives an expected
answer. It accepts a whole-message JSON object or exactly one complete `json`
fence, rejects duplicate keys and nonfinite values, and rejects other fences or
JSON-like brackets/braces outside that fence. It does not choose among candidate
answers using the ground truth, take the first/last braces, or remove arbitrary
reasoning text. Raw messages stay in separately hashed private evidence.

Existing protocol-1 records remain verifiable under their original rules.
Historical strict failures are not silently rewritten as successes. Any offline
diagnostic interpretation must identify its original artifacts and extraction
version; it is not a new inference run or a protocol-2 score. These small public
fixtures still do not establish broad real-world agent or coding capability.

### Performance protocol 2: timing scope and coverage

New performance results use protocol **2**. Client-effective prefill, client
decode estimates, stream gaps and aggregate goodput keep their existing defined
boundaries. Engine-supplied rates and rates derived from engine timings are now
separate metrics:

| Metric family | Protocol-2 interpretation |
| --- | --- |
| `p50_endpoint_reported_prefill_tokens_per_second` | An explicitly supplied `timings.prompt_per_second` rate; null when absent |
| `p50_endpoint_reported_decode_tokens_per_second` | An explicitly supplied `timings.predicted_per_second` rate; null when absent |
| `p50_endpoint_derived_prefill_tokens_per_second` | `prompt_n / (prompt_ms / 1000)` |
| `p50_endpoint_derived_decode_tokens_per_second` | `decode_window_tokens / (predicted_ms / 1000)` when provided; otherwise `predicted_n / (predicted_ms / 1000)`, with the numerator scope recorded |

An explicit rate is retained even when rounding or the engine's timing contract
makes it differ from the derived value. A total completion count cannot silently
replace an engine's declared decode-window count. These are reported engine
observations; neither category establishes independent GPU timing. The protocol-1
reducer keeps its original total-count calculation and labels for old records;
comparison identity separates it from protocol 2.

Every profile also reports actual endpoint-reported prompt-token minimum,
median, maximum and sample count. Requested context targets are approximate
text shapes and do not replace observed token lengths. Per-profile first output,
first visible output, complete response latency and cached-token summaries
exclude warmups and retain their own sample counts. The cache state remains
unverified: shared prefixes do not by themselves prove a cache hit.

Duration coverage is separate from successful request execution. The bounded
soak retains its launch deadline and hard request cap. `cellResults[].coverage`
marks a duration objective complete only after the full launch window; an early
request-cap stop is `incomplete` / `request-cap-before-duration`. Its actual batch
wall time includes any final request drain, with warmups excluded. A completed
adapter can therefore contain an incomplete duration objective. Neither the UI
nor a summary should describe that observation as a fulfilled sustained test.

The default request cap stays at **128**. Performance protocol 2 accepts an
explicit cap up to **512** for a single duration-based profile; request-count
profiles retain their 128-attempt total bound. To budget a longer soak, review
the expected request count, token usage and runtime, then compile a new frozen
plan with, for example:

```json
{"settings":{"perf-soak":{"durationSeconds":120,"maxRequests":512}}}
```

This budget can support a longer measurement on faster endpoints, but even 512
requests can finish before the target duration. The same incomplete-coverage
rule applies whenever the request cap ends the launch window. No retry or
automatic cap increase is implied.

Above 128 measured requests, protocol-2 results retain all observations in
`attemptTable` (`performance-attempt-table-v1`) and use an empty `attempts` array.
The table stores a row count, canonical varying `fields`, shared `constants`
and positional `rows`, including warmups and every raw evidence ordinal. Native
timing fields are flattened; only deterministically recomputable rates and
scope labels are omitted. The public verifier reconstructs every observation
before checking timing, concurrency, schedule, metric and denominator rules.
Full request/response JSONL stays local. The 240 KiB adapter summary and 256 KiB
publication bounds remain enforced; protocol 1 keeps its original 128-attempt
limit and evidence interpretation.

[Upstream integrations](benchmark-upstream.md) declare installed versions, task
definitions, data access, environments and scoring stages. A missing dependency
produces a **blocked** cell and a concrete requirement. Unsupported tasks never
silently become smaller tests with the original benchmark name.

## Compile and execute

The website downloads a configuration, not a pretend completed test. Replace
the model ID, endpoint and reviewed stack file before compiling:

```json
{
  "schemaVersion": 1,
  "selection": {"preset": "recommended"},
  "repeats": 1,
  "rates": {
    "prefillTps": 1000,
    "decodeTps": 50,
    "source": "default",
    "prefillIncludesOverhead": false
  },
  "recipes": [{
    "id": "q4-local",
    "stack": "stack.json",
    "modelComponent": "model",
    "apiModel": "MODEL_ID",
    "endpoint": "http://localhost:1234/v1",
    "settings": {}
  }],
  "settings": {}
}
```

Selection can also be `{"all":true}` or
`{"benchmarkIds":["conversation","structured-output"]}`.
Per-benchmark settings are keyed by benchmark ID, for example
`"settings":{"structured-output":{"structuredModes":["schema"],"caseLimit":4}}`.
The resulting selected task IDs, settings and diagnostic coverage travel with
the result; such a subset is never presented as a full upstream score.

```sh
python3 harnessary-test-kit.pyz suite-init --api-model MODEL_ID --output stack.json
# Review stack.json and add the actual hardware, model/engine revisions and quantization.
python3 harnessary-test-kit.pyz suite-plan --config suite-config.json --output suite-plan.json
python3 harnessary-test-kit.pyz suite-run --plan suite-plan.json --output-dir suite-results --execute
python3 harnessary-test-kit.pyz suite-status --output-dir suite-results
```

Windows can use `py -3` instead of `python3`. The installed SDK also accepts the
same `suite-*` commands. The portable runner needs Python 3.10 or newer; optional
upstream packages may require a newer interpreter or a prepared container.

Each recipe points to its actual already-running endpoint. Harnessary does not
install, start, quantize or reconfigure an inference server. Record exact model
and engine revisions, quantization, LoRA artifacts/scales/merge state, draft
models, device placement, cache, context, sampling, reasoning and tool settings
in the stack graph. The first-class `lora` component kind is available. Only
supported request settings are applied by native adapters; other recipe
metadata remains explicitly declared. A loopback URL does not prove that the
server itself runs inference locally.

## Receipts, interruption and output

The immutable plan includes the catalog, source identity, recipes, resolved
settings, cell order, per-cell estimates and budgets. Ready upstream integrations
also freeze installed source/package and task-definition identities. A changed
upstream environment or an unresolved prerequisite requires a new plan after
preparation; resume cannot silently select new task definitions.
Recipe order rotates between repetitions.
Cells run serially to avoid silently creating contention between recipes.
Concurrency sweeps explicitly create concurrent requests within their cells.

The output contains:

- `plan.json`: the exact resolved plan.
- One folder per cell, with start/finish receipts and successful normalized
  `run.json` records; private raw artifacts remain separate.
- `suite-report.json`: a compact report with every selected cell and its state.
- `report.md`: readable states, metrics and result links.

Completed, failed, blocked, cancelled and timed-out outcomes remain visible.
Process deadlines terminate the local cell's process group. A remote model
server may continue work after the client disconnects. Ctrl+C records cancellation.
If the process or machine dies abruptly, status reports an interrupted cell.
Native cells default to a 30-minute stop limit. Upstream cells use their configured
runner limit plus 15 seconds for reporting. Optional `cellTimeoutSeconds` applies
an explicit global stop limit (5 seconds through 7 days). A stop limit does not
establish successful completion time; the plan warns if its known estimate exceeds
that limit without reducing the estimate to fit it.

Use the exact original plan, runner release and Python version to continue:

```sh
python3 harnessary-test-kit.pyz suite-run --plan suite-plan.json --output-dir suite-results --execute --resume
```

Resume runs only pending cells. It checks hashes of completed child results and
never automatically reruns failures, blocked or interrupted cells. A retry is a
new explicit plan/output directory so the original outcome is preserved.
Remove a stale `.running` lock only after verifying no process remains active.
Resuming does not imply that model, prefix or compilation caches survived.

## Time estimates and calibration

The calculator starts with editable 1,000 prefill and 50 decode tokens/sec
assumptions. It prefers measured calibration when imported, and can query
compatible published results. Suggestions require matching GPU/count/VRAM,
model, quantization and engine; context, workload, cache and concurrency further
restrict matches when supplied. Synthetic/demo records, malformed evidence,
unrelated remote hosts and legacy aggregate goodput are excluded. Duplicate
evidence is deduplicated. Counts are runs and distinct declared hardware
profiles, not invented independent-machine counts.

```sh
python3 harnessary-test-kit.pyz suite-calibrate --endpoint http://localhost:1234/v1 --api-model MODEL_ID --output calibration.json
```

This actually sends bounded streaming requests. Import the resulting file into
the planner. Missing usage or unobservable decode phases stay unknown; defaults
are never written as measured calibration. Client-effective prefill includes
request overhead, so the calculator does not add it again when that basis is
selected. Manual rate edits survive new lookups.

For generation, estimates use expected input and accepted output counts,
per-request overhead and tool/evaluator allowances. Token limits are ceilings,
not expected outputs. The browser uses catalog defaults; compiling resolves the
actual selected cases, modes, repeats, tool-call bounds, context cells and warmups.
Global setup applies once per recipe. Fixed-window tests include warmups, their
launch window and a bounded drain allowance; their request cap may finish earlier.
Likelihood scoring and unconfigured
environment work remain unknown until directly measured/configured; they are
not forced through an autoregressive decode formula. The 0.6–1.8x displayed
range is a rough scenario range, not a calibrated confidence interval.

Advanced configuration can supply per-benchmark timing assumptions in `estimates`,
for example `"estimates":{"upstream-arc":{"declaredDurationSeconds":7200}}`.
Generation assumptions accept `expectedRequests`, `inputTokens`, `outputTokens`,
`expectedCalls`, `otherSeconds` per call and `setupSeconds` per cell. These cannot
contradict a fixed native schedule or exceed configured output caps. A declared
duration is a user assumption covering every stage. Unknown upstream grading,
data loading, tools or simulator costs keep `totalSeconds` and `upperSeconds`
unknown while showing calculable work separately as `knownSeconds`.

Local status updates remaining runtime from same-recipe, same-benchmark
completed/capped durations when available, retaining failures and timeouts.
Timeouts are capped scheduled work, not successful-completion observations.
Unestimated cells stay explicitly unknown.

## One report, individually reviewable results

Import `suite-report.json` into the planner to compare all cells locally.
Normalized child files work with the existing preview/intake/review flow and
remain bounded to 256 KiB each. The installed SDK understands suite folders:

```sh
harnessary submit suite-results
# After reviewing the local preview:
harnessary submit suite-results --publish
```

The existing queue submits bounded API batches and retains per-result receipts.
No benchmark command sends results automatically. Raw response logs can contain
sensitive data and are retained as private local artifacts; review before
explicitly attaching them to a submission.

Published suite children retain a common plan identity and link to a
consolidated suite page. That page states how many planned results have been
published; it does not imply unsubmitted outcomes succeeded. Recipe comparisons
require the same protocol and metric definition. Hardware-neighbor suggestions
for planning never loosen the existing strict comparison rules.

## Qualification

Tests exercise real native adapter HTTP paths with deterministic local servers,
scoring, timeout/failure retention, frozen plans, resume integrity, the SDK
normalizer, web matching and calculator parity. They do not establish performance
on real GPUs or qualify third-party benchmark leaderboards. Heavy model runs
belong on the selected contributor hardware; GitHub Actions remain manual-only.
