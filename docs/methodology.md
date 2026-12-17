# Measurement and comparison methodology

Harnessary measures a configured stack doing a specified task. A model name or
one tokens-per-second number does not describe that experiment on its own.
The public runner, registries, and verification core make the supported
measurement and comparison rules inspectable.

## Record the stack and the recipe

Retain the exact model and engine revisions, quantization, model adapters and
their scales/merge state, draft model if used, hardware/count/placement,
available context, cache policy, concurrency, sampling, reasoning, and tool
settings relevant to the experiment. The stack graph can include model,
engine, harness, tools, and other supported component kinds.

Distinguish observed metadata from a contributor's declarations. A loopback
endpoint can forward inference elsewhere. An OS observation does not establish
the accelerator, weights, or deployment behind that endpoint. Keep unavailable
values unknown rather than manufacturing precise revisions or hardware details.

Freeze the resolved plan before execution. Preserve the selected benchmark
IDs, per-benchmark settings, actual task coverage, recipe order, repetitions,
source identities, and upstream evaluator/task-definition pins. Preserve
failed, blocked, timed-out, cancelled, and interrupted outcomes as well as
completed cells. Their absence would change the interpretation of a suite.

## Keep metric boundaries explicit

| Measurement | Interpretation |
| --- | --- |
| Client wall time | Elapsed time observed by the client; can include transport, queueing, inference, and protocol overhead |
| First-output latency | Time to the observed first output event; not necessarily the server's isolated prefill compute time |
| Client-effective input processing | The protocol's explicitly defined estimate from input size and response timing; retain its method and overhead scope |
| Output generation | The supported observed decode interval and token count; missing usage or unobservable intervals stay unknown |
| End-to-end goodput | Work completed over a defined elapsed interval; not interchangeable with isolated decoder speed |
| Chunk arrival times | Client streaming events; a chunk can contain several tokens, so they do not establish per-token latency |
| Prefix reuse comparison | The measured behavior of selected repeated/unique-prefix requests; it does not prove a cache hit |
| Upstream execution time | Local time spent in the adapter's execution and scoring stages; it is not model tokens per second |

Use the exact metric ID, unit, method, aggregation, sample scope, and benchmark
protocol when comparing values. A benchmark's native fraction is not relabeled
as a percentage. A scoring-only adapter's elapsed time does not become the
earlier generation latency. Tests with different limits, few-shot settings,
task selections, or protocol versions may require separate comparison groups.

## Native task timing

Since 0.1.5, Bench records `settings.taskClock = request-and-processing-v2` for
native diagnostic workloads. This setting and the runner digest are part
of the protocol identity. Each attempt counts the original measured request
durations once and includes local task processing, repairs and tool execution.
Request checkpoint storage, retrieval and evidence writes are excluded.
The separate process wall clock includes storage overhead. A frozen run
must resume with its original runner. Historical timing groups remain intact.
Paired and ranked client times use their original measurement rules.

## Performance, workload diagnostics, and upstream evaluations

[Paired v3](paired-tests.md) is a separate local diagnostic. The unit of
interest is a matched pair of cases with different required answers. Preserve
both the strict per-case score and the count of pairs passing on both sides.
Repeated attempts assess stability on the same sample. Do not count them as
new independent cases or pool unrelated protocols or diagnostic tasks into a general ranking.

For the optional machine comparison, show a five-task index within a single
version, reasoning policy and exact setup. Average the three strict pair
percentages per task, then weight each task equally. Compute answer quality
separately using both correct answers in the same pair and pass. Report the
mean of the five per-task median pass times and include failures. The
original panel uses coding, reschedule, evidence, inventory and dispatch.
The second panel uses the corresponding ranked tasks and dispatch-medium.
Keep short and hard planning, ARC, and incomplete panels separate. This
index describes those five tasks on that machine. It cannot estimate general
intelligence. Preserve the original evidence and metric lists.

[Repeat protocol 1](release-0.1.2.md) uses three separately loaded passes
on identical cases. It defines a distinct comparison group for each task,
retains the outcomes of each pass and checks the metrics from those outcomes.
The protocol also covers a separate 64-item AI2 ARC-Challenge subset.

[Repeat protocol 3](release-0.1.4.md) gives hard route planning 16,384 output
tokens and adds replayed deadline and arithmetic diagnostics. Its scores are
separate from the earlier hard planning comparison.

[Repeat protocol 2](release-0.1.3.md) adds three problem sizes for route
planning, new completion budgets and all 1,172 ARC-Challenge questions.
Route credit uses the submitted stops and an independent feasibility check.
Strict pair success, answer quality, formatting and cutoffs remain distinct.
The checker cannot reconstruct the original model output or prove execution.

Performance protocols characterize serving behavior under explicit input,
output, context, cache, concurrency, and duration choices.

Harnessary workload protocols use original public deterministic fixtures to
diagnose practical behaviors. Their small and visible task sets are useful for
comparisons within the stated protocol; they are not broad, contamination-proof
capability evaluations. Public smoke-check answers are particularly unsuitable
as proof of general intelligence or trustworthy execution.

Upstream adapters preserve the evaluator and task definition identity and
native score semantics. Full and diagnostic coverage are distinct. A configured
Harbor conversion or a selected lm-eval task does not automatically reproduce
every rule of the upstream project's canonical leaderboard. Consult the
[upstream guide](benchmark-upstream.md) for each path's limits.

## Evidence and verification

Retain the bounded observations used for a metric, their provenance, and the
permitted raw artifacts needed to review it. Some native evaluators provide
aggregates without complete per-task evidence in the normalized record; report
that scope instead of inventing missing attempts. Dataset restrictions and
private model outputs can limit public redistribution. An artifact hash records
identity, but does not make the missing artifact available to a reviewer.

The [offline verifier](verification.md) runs the same supported deterministic
schema, evidence, and metric checks used by the service. It can detect malformed
records and supported inconsistencies. Fabricated but internally consistent
evidence can still pass. Hashes and signatures identify bytes or keys, rather
than proving that a claimed experiment happened.

Hosted publication also involves service-specific authorization, moderation,
review, and private records. Those decisions are outside the offline validator.
Publication or account verification alone does not upgrade a result to
independently verified execution.

## Estimates are separate from results

Suite completion estimates use explicit input/output assumptions and editable
prefill/decode rates. Defaults are labeled defaults. When measured calibration
or compatible published results inform the calculator, retain that source and
the matching criteria. Similar declared hardware is not proof of identical
machines or equivalent operating conditions.

Planning estimates never become benchmark measurements. A timeout budget is a
stop policy, not evidence that the workload can finish within that time.

## Independent reproduction

For a reproduction, preserve the original metric identity and protocol, select
the tolerance before reviewing the new result, and retain both outcomes even
when they disagree. Reuse the same released runner/validator definitions and
record any unavoidable environmental differences. Independent execution needs
appropriate evidence and an explicit scope; separate accounts or distinct
hashes alone do not establish independence.

See [releases and provenance](releases.md) for retained source identities and
[contribution rules](../CONTRIBUTING.md) for proposed methodology changes.
