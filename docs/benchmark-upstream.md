# Upstream benchmark adapters

The suite can execute prepared upstream evaluators and preserve their native
evidence alongside Harnessary's performance and workload results. The adapter
catalog is [`registry/suite-upstream-v1.json`](../registry/suite-upstream-v1.json);
execution and parsers are in
[`runner/suite_upstream.py`](../runner/suite_upstream.py).

These are optional, real execution paths. The application does not install an
evaluator, download its dataset, prepare an agent environment, accept data terms,
or pull an image during preflight. An entry with unmet prerequisites is blocked
with its specific requirements. A completed subprocess is never scored as a
successful model task. This integration does not submit to, or certify
equivalence with, an upstream leaderboard.

## Implemented pathways

| Benchmark IDs | Evaluator pin | What executes | Scope and prerequisites |
| --- | --- | --- | --- |
| `upstream-ifeval` | lm-eval 0.4.13 | Chat generation and native deterministic instruction grading | `ifeval`; 541 original prompts |
| `upstream-arc` | lm-eval 0.4.13 | Likelihood scoring | `arc_challenge` (1,172) by default; `arc_easy` (2,376) selectable; prompt log probabilities and a matching tokenizer required |
| `upstream-mmlu-pro` | lm-eval 0.4.13 | Native generation protocol | `mmlu_pro`; 12,032 original questions across its task group |
| `upstream-gpqa` | lm-eval 0.4.13 | Native generation protocol | Diamond, 198 original questions; separately selectable zero-shot chain-of-thought and generative few-shot task definitions; gated dataset access |
| `upstream-math500` | lm-eval 0.4.13 | Native math generation and grading | `minerva_math500` by default; `hendrycks_math500` selectable; 500 questions; the prompt/scorer variants remain distinct |
| `upstream-aime` | lm-eval 0.4.13 | Native math generation and grading | Explicit `aime24` or `aime25`, 30 questions per year; no moving “latest” alias |
| `upstream-jsonschema` | lm-eval 0.4.13 | Generation and native schema-validity grading | Explicit `jsonschema_bench_easy`, `jsonschema_bench_medium`, `jsonschema_bench_hard` GitHub test tasks; **not** the entire JSONSchemaBench collection or a constrained-decoder speed evaluation |
| `upstream-ruler` | lm-eval 0.4.13 | Native synthetic long-context generation and grading | `ruler` or allowlisted constituent tasks; explicit tokenizer, context capacity and sequence lengths |
| `upstream-longbench` | lm-eval 0.4.13 | LongBench v2 native task generation and grading | `longbench2` (503 total) or explicit constituent groups; context capacity and recorded upstream truncation policy |
| `upstream-ifbench` | Clean commit-pinned AllenAI IFBench checkout | OpenAI-compatible generation followed by official `run_eval` verifier | Original tracked JSONL and its SHA-256; prepared verifier dependencies; explicit reasoning-delimiter removal if required |
| `upstream-evalplus` | EvalPlus 0.3.1 | Official greedy generation, then official test execution in a prepared container | Complete SHA-pinned HumanEval+ (164) or MBPP+ (378) file; one sample per problem; digest-pinned local scoring image |
| `upstream-livecodebench` | Digest-pinned prepared upstream image | Official custom evaluator on supplied generations | **Scoring only**; frozen `release_vN`, date window, exact question IDs and sample-file SHA-256; no generation speed claim |
| `upstream-bfcl` | bfcl-eval 2026.3.23 | Official `bfcl generate` and `bfcl evaluate` | Registered upstream OSS model handler supporting the configured remote endpoint; exact served API model match; complete `all` category run or explicit diagnostic category selection |
| `upstream-swe-bench`, `upstream-terminal-bench`, `upstream-webarena`, `upstream-gaia` | Harbor 0.28.0 | Official local Harbor agent/verifier execution | Prepared, SHA-pinned Harbor task bundle, task-set revision, exact directory/task IDs and registered agent; Docker required |
| `upstream-tau-bench` | Clean commit-pinned Sierra tau2-bench checkout | Official text CLI with agent and user simulator | SHA-pinned data root, explicit domain/task IDs/trials/user model and reviewed simulator cost; custom configured text task set |

The Harbor-based rows evaluate the exact configured conversion or task bundle.
For example, a Harbor bundle labelled SWE-bench does not establish that the
execution exactly follows SWE-bench Verified's canonical harness. Bundle hashes,
source task-set revisions, agent identity and native verifier evidence make that
scope reviewable. GAIA supports its public validation tasks only. WebArena
requires independently prepared isolated websites and their reset policy.

Sierra's repository uses the Python distribution name `tau2`. An unrelated
molecular-physics package also exists on PyPI under that name. **Do not install
the PyPI `tau2` package to prepare this adapter.** Follow the Sierra repository's
setup instructions at the chosen full commit. The adapter imports
`tau2.cli:main` from that exact checkout's `src` directory and verifies the
loaded module location.

## Full, diagnostic and comparison identity

`settings.variant` defaults to `full`. Full lm-eval runs cannot specify a sample
limit. The native result must report complete original/effective coverage for
every requested leaf task. Known benchmark populations are checked, including
group totals. Native task versions, few-shot counts and upstream configuration
hashes are retained as provenance. Scores retain their native units; an accuracy
fraction is not silently relabelled a percentage.

The `lm-eval-aggregate-v2` normalizer recognizes lm-eval 0.4.13 result metadata
(`name`, `alias`, `sample_len`, and per-metric `sample_count`). It validates those
fields separately instead of reporting counts as scores or rejecting textual
task names. Available native group aggregates are retained alongside their
leaf metrics, with group versions and validated coverage. A missing upstream
aggregate is not reconstructed by averaging its subjects. Conflicting copies
of a native group aggregate, mismatched task names/counts, and non-finite
numeric scores are rejected.

`sampleSize` describes the metric's scored denominator when it is known.
IFEval instruction-level scores are not assigned the number of prompts: when
the native aggregate omits the instruction count, their `sampleSize` is null.
The document count, denominator unit and source remain separately available in
`provenance.observed.metricDenominators`. Prompt and instruction metrics, exact
match and mathematical verification, and scores and standard errors retain
their distinct names. The stable `settings.aggregateNormalization` field
records the normalization version for review and comparison identity.

Use `variant: "diagnostic"` with a positive integer `limit` for an explicitly
limited run. For lm-eval task groups the limit applies **per constituent task**,
as it does in the upstream CLI; it is not a total suite question count. IFBench,
EvalPlus, Harbor and tau select the first `limit` entries from the pinned input
order. No sampling is hidden behind a “full” label. BFCL diagnostic selection
uses explicit categories instead of a sample limit. LiveCodeBench's official
custom evaluator requires its complete selected release/date window, so this
adapter rejects arbitrary diagnostic task slicing.

“Full” means the full named protocol or the full explicitly configured task set.
It does not turn a manually converted agent bundle, custom tau selection, local
EvalPlus dataset, or a JSONSchemaBench subset into a different canonical
benchmark. EvalPlus completeness checks its expected population and ID prefix;
the operator-provided SHA pins the local dataset content. The adapter does not
attest that a caller-supplied file is an unmodified upstream release.

Protocol `settings` contain stable evaluator versions, task/data content pins,
selection and inference-policy settings. Recipe/model identity, interpreter
paths, process argv, elapsed times and native aggregate hashes live in separate
`provenance`/`stages` fields. Consequently two recipes can share one benchmark
comparison group without losing their execution evidence. Raw prompts,
generations, logs and evaluator artifacts stay private/local.

## API and preparation

The following Python examples are for a **source checkout**, run from its root.
With the installed wheel, use
`from harnessary._runner.suite_upstream import preflight, execute_upstream`
instead. The public `.pyz` is run through its bundled CLI; it does not install a
`runner` package into the current Python environment:

```bash
python3 harnessary-test-kit.pyz suite-plan --config suite-config.json --output suite-plan.json
python3 harnessary-test-kit.pyz suite-run --plan suite-plan.json --output-dir suite-results --execute
python3 harnessary-test-kit.pyz suite-status --output-dir suite-results
```

The Python calls take the suite's configuration object:

```python
from runner.suite_upstream import preflight, execute_upstream

config = {
    "endpoint": "http://127.0.0.1:8000/v1",
    "apiModel": "served-model-name",
    "recipeId": "recipe-identifier",
    "settings": {
        "pythonExecutable": "/absolute/path/to/prepared-venv/bin/python",
        "variant": "diagnostic",
        "limit": 5,
        "concurrency": 1,
        "timeoutSeconds": 600,
    },
}

readiness = preflight("upstream-ifeval", config)
if not readiness["ready"]:
    raise RuntimeError(readiness["issues"])

# Freeze this value in a saved plan to reject later evaluator-task drift.
config["settings"]["taskDefinitionsSha256"] = (
    readiness["resolved"]["taskDefinitionsSha256"]
)
result = execute_upstream("upstream-ifeval", config, "/new/empty/result-directory")
```

The API returns `status: completed | failed | timed-out`, timestamps, stable
settings, normalized metrics, actual task attempts when available, native
provenance, stage receipts and relative private artifact descriptors with hashes
and sizes. Failed prerequisites raise before execution. Execution/scoring
failures produce a failed envelope with a safe error and retained local
evidence. A complete upstream aggregate without per-case rows does not invent
per-case attempts.

Large successful runs use an explicit `evidenceSummary` and private
`harnessary-upstream-evidence/full-result.json` and `artifact-index.json` files.
The full result preserves all native metrics, attempt rows, artifact pointers,
stage receipts and operational provenance. The index contains every original
artifact reference. Their public descriptors include hashes and byte sizes.
The summary records original/retained counts, attempt status totals and the
private detail hashes. It publishes no arbitrary first-N attempt sample.

The public record has at most 128 metrics and 128 artifact references. When a
native evaluator emits more metric columns, existing aggregate/primary scores
are preferred and the count difference is explicit; every omitted column
remains in the full private result. Retained values and sample denominators are
unchanged. Compaction does not turn a full evaluation into a sampled evaluation,
claim that private outcomes were independently verified, or publish raw answers
and generations. The size budget accounts for metrics and settings appearing
twice in a normalized record, leaving room for the recipe and envelope.

Install the exact optional evaluator version and its required extras in a
dedicated environment using that project's official instructions. The runner
uses the selected interpreter to resolve the exact installed console entry
point; an unrelated executable with the same name on `PATH` is insufficient.
The lm-eval preflight inventories real registered task names and hashes the
installed task YAML and scorer Python files. It rejects absent extensions and
task-definition drift instead of assuming a task exists.

Preflight confirms local prerequisites. It does not send a model request or
certify endpoint behavior, downloaded dataset availability, accelerator
capacity, container runtime health under load, or leaderboard validity. Native
evaluators may download permitted data or tokenizer files during execution if
their prepared environment is not fully cached. For offline operation, prepare
those caches and set the upstream offline environment settings.

### Authentication and model endpoints

Use a credential-free `endpoint`. Query-string credentials, URL user/password
and comma-separated model-argument injection are rejected. Keys are read from
`OPENAI_API_KEY`, or from an environment variable named by `settings.apiKeyEnv`.
Only the variable name belongs in a plan; keys never appear in command argv or
normalized receipts. Gated data requires `gatedDataAccepted: true` after its
terms have been reviewed. GPQA also requires Hugging Face authentication or an
explicitly prepared gated cache (`gatedDataCached: true`).

ARC requires `supportsPromptLogprobs: true` and a matching `tokenizer`. This
setting asserts an actual endpoint capability: tokenized prompt requests,
echo/prompt log probabilities and token IDs must work. The adapter selects
`local-completions` and the `/completions` endpoint. It never substitutes a
generated multiple-choice answer for likelihood scoring. Generation tasks use
`local-chat-completions` and `/chat/completions`.

For a local tokenizer, public protocol settings contain a stable content
identity instead of its filesystem path. The identity hashes prepared tokenizer,
vocabulary, configuration and tokenizer-code source files; it does not hash
model weights or run outputs. Operational paths remain private. A declared Hub
identifier stays explicit, with an unknown revision unless separately pinned by
the prepared environment. Set `tokenizerSha256` to the preflight identity to
reject changes to local tokenizer source. Explicit task-ID lists similarly use
an ordered count and content hash publicly, with complete IDs retained locally.
LiveCodeBench sample hashes describe generated outputs, so they stay in source
artifacts/provenance and do not divide otherwise identical benchmark protocols
into separate comparison groups.

Harbor and tau use their upstream agent/provider routing. The declared
`apiModel` must be understood by the chosen agent/provider. Endpoint environment
variables are passed when supplied, but an arbitrary Harbor agent may have its
own provider configuration. Review the actual native agent configuration and
trial artifacts; readiness is not an endpoint-identity certification. For tau,
both agent and user models use the configured provider environment, so prepare
separate provider credentials/routes as required by those model identifiers.

### Settings for specific adapters

| Adapter | Additional settings |
| --- | --- |
| lm-eval family | Optional allowlisted `tasks`; optional pinned `taskDefinitionsSha256`; `seed`; optional `maxOutputTokens` is an explicit generation-budget override |
| ARC | `supportsPromptLogprobs: true`, `tokenizer`; generation output caps do not apply |
| RULER | `tokenizer`, `contextTokens`, `sequenceLengths` (default `[4096]`); each length plus output reserve must fit declared context |
| LongBench v2 | `contextTokens`, `truncationPolicy: "upstream-recorded"`; exact upstream truncation settings remain in native artifacts |
| IFBench | `checkoutPath`, full 40-character `checkoutRevision`, tracked `datasetFile`, `datasetSha256`; optional `thinkEndToken`; default output cap 4,096 |
| EvalPlus | `dataset: "humaneval" | "mbpp"`, complete `datasetFile` and `datasetSha256`, local digest-pinned `containerImage`; greedy one-sample protocol |
| LiveCodeBench | `samplesFile`, `samplesSha256`, `expectedTaskIds`, `releaseVersion`, ISO `startDate`/`endDate`, local digest-pinned `containerImage`; optional `fullTestCases` selects upstream `--not_fast` |
| BFCL | `bfclModel` from the installed upstream OSS registry, whose API name exactly matches `apiModel`; `testCategories: ["all"]` for full, or explicit categories with `variant: "diagnostic"` and no `limit` |
| Harbor | `taskPath`, `taskBundleSha256`, `taskSetRevision`, `expectedTaskIds`, registered `agent`, `trials`; optional named unit-interval `scorer` reward |
| GAIA / WebArena | Harbor settings, plus GAIA `split: "validation"` / WebArena `environmentResetPrepared: true` |
| tau | `checkoutPath`, full `checkoutRevision`, `dataRoot`, `taskBundleSha256`, `domain`, `taskSetRevision`, `expectedTaskIds`, `userModel`, `trials`, `simulatorCostsAccepted: true` |

Compute file SHA-256 over the exact file bytes, including compression if the
dataset file is compressed. Task-bundle SHA-256 uses the adapter's deterministic
inventory function, including relative file paths and content hashes:

```python
from pathlib import Path
from runner.suite_upstream import _tree_hash

print(_tree_hash(Path("/absolute/prepared/task-bundle")))
```

For a wheel installation, import `_tree_hash` from
`harnessary._runner.suite_upstream`. These source/wheel helper snippets are
preparation tools; they are not `.pyz` subcommands. The public kit accepts the
reviewed hash through its suite configuration and reads bundled registry
resources directly from the archive.

The bundle inventory ignores `.git`, `__pycache__` and `.pytest_cache`; other
files are included. It rejects symlinks. Keep outputs outside a pinned data
bundle so a subsequent run does not change the input hash.

## Execution boundaries and scores

The only entry points are installed, version-checked lm-eval, EvalPlus, BFCL and
Harbor CLIs; the pinned IFBench verifier; the pinned Sierra CLI; and the official
LiveCodeBench custom evaluator in a configured image. Configurations do not
accept arbitrary command strings, shell fragments or Python import paths for
Harbor agents. Commands are explicit argv arrays with `shell=False`.

EvalPlus grading and LiveCodeBench scoring execute generated code in a
digest-pinned image already present locally. Docker uses `--pull never`, no
network, dropped capabilities, no-new-privileges, bounded PIDs, CPU and memory,
and only the result directory bind mount. The image must already contain the
official evaluator and required offline data/dependencies. Defaults are 2 CPUs
and 4,096 MiB, configurable through `containerCpus` and
`containerMemoryMiB`. Container setup is a separate operator responsibility;
these adapters do not claim a general security sandbox certification.

Harbor owns its task-environment lifecycle and verifier. The adapter restricts
it to the local Docker environment and an explicitly hashed bundle. A prepared
agent environment can require network access to models or isolated task
services; its own configuration determines that access. Unlike the code-only
scoring containers above, Harbor environments are not globally forced offline.

The subprocesses remain in the enclosing suite cell's process group, allowing
the orchestrator to terminate the complete cell. The adapter also enforces a
wall-time deadline, caps each merged stdout/stderr log (16 MiB by default), and
terminates its child process tree on timeout or overflow. Its named scoring
containers are removed in normal cleanup. An uncatchable host termination can
interrupt cleanup; Harbor/daemon containers need the operator's usual runtime
cleanup procedures. The adapter does not launch remote Harbor environments.

Native evidence is size-bounded when collected: at most 20,000 files, 256 MiB
per artifact and 1 GiB total, with no symlink artifacts. JSON parsing is bounded
separately. These collection limits detect excess output; they are not a host
filesystem quota during upstream execution. Log output is capped while the
process runs.

Metrics use the following meanings:

- **lm-eval:** upstream task metrics, including standard errors where present,
  with original names, versions and native score units. The comparison identity
  includes the evaluator/task-definition pins and explicit protocol settings.
- **IFBench:** prompt-level and instruction-level strict and loose fractions
  from its official verifier. Per-prompt HTTP latency and returned token usage
  accompany the selected-case attempts. These are end-to-end request times,
  not independently measured prefill or decode throughput.
- **EvalPlus:** base pass@1 and expanded-tests pass@1 from exactly one greedy
  sample per selected task. Expanded success requires both base and extended
  tests to pass. No best-of-many sampling is silently introduced.
- **LiveCodeBench:** native fraction pass@k from the official custom scorer for
  supplied generations. The reported elapsed time covers scoring, not their
  earlier model generation. The exact release/date window and question IDs are
  part of the receipt.
- **BFCL:** native overall CSV columns from a new isolated output directory.
  The adapter preserves reported column units rather than assuming every
  column is a percentage or inventing a sample count.
- **Harbor:** configured verifier reward, task success when that reward equals
  1, and native attempt elapsed times where present. Missing/error attempts stay
  in the scheduled denominator and mark the execution incomplete.
- **tau:** pass^1 and pass^N all-trials-success reliability from the scheduled
  trials. This is **not** pass@N, which asks whether at least one sample passes.
  Missing/unscored trials count as failures and mark the execution incomplete.

Every adapter also records `upstream_execution_time`: observed local wall time
including the preparation and grading performed during the execution. It is
not a model tok/s measurement. Pair quality results with the platform's explicit
performance/workload protocols to compare correctness, user-visible latency,
task completion and recipe cost without conflating those boundaries.

## Validation and source contracts

When the evaluator completed and only normalization failed, use the offline
[retained-result reprocessing workflow](retained-result-recovery.md). It reads
the finished native aggregate, retains the failed attempt, and writes a linked
derived result in a new directory. It does not rerun generation or the evaluator
and does not alter the frozen plan to bypass normal resume checks.

Run the bounded contract tests with:

```bash
python tests/suite_upstream.py
python tests/test_bench_reprocess.py
```

The tests use deterministic artifacts, subprocess timeout/output-limit cases,
metadata mocks and an actual local fake evaluator executable. They cover full
versus diagnostic coverage, installed task-definition drift, likelihood versus
generation routing, strict native parsers, failure denominators, pass^k
semantics, private artifact handling and comparison identity across recipes.
They do not install optional dependencies, call a model, execute generated
benchmark code, download datasets or launch Docker. This qualification is
command/parser integration testing, not live benchmark qualification.

Primary upstream contracts used for these integrations:

- [EleutherAI lm-evaluation-harness](https://github.com/EleutherAI/lm-evaluation-harness)
  and [lm-eval 0.4.13 distribution](https://pypi.org/project/lm-eval/0.4.13/).
- [AllenAI IFBench](https://github.com/allenai/IFBench), including `run_eval.py`.
- [EvalPlus](https://github.com/evalplus/evalplus) and
  [EvalPlus 0.3.1 distribution](https://pypi.org/project/evalplus/0.3.1/).
- [LiveCodeBench](https://github.com/LiveCodeBench/LiveCodeBench), including
  `lcb_runner.runner.custom_evaluator`.
- [Berkeley Function Calling Leaderboard](https://github.com/ShishirPatil/gorilla/tree/main/berkeley-function-call-leaderboard)
  and [bfcl-eval 2026.3.23](https://pypi.org/project/bfcl-eval/2026.3.23/).
- [Harbor](https://github.com/harbor-framework/harbor) and
  [Harbor 0.28.0 distribution](https://pypi.org/project/harbor/0.28.0/).
- [Sierra tau2-bench](https://github.com/sierra-research/tau2-bench), including
  its source entry point, text CLI and simulation result model.
- [JSONSchemaBench](https://github.com/guidance-ai/jsonschemabench),
  [RULER](https://github.com/NVIDIA/RULER) and
  [LongBench](https://github.com/THUDM/LongBench) for the distinctions between
  the named benchmark and the exact lm-eval task implementation.

Dataset licences, access gates, external services and publication conditions
belong to their respective upstream projects. The catalog lists the relevant
requirements; the operator prepares permitted access and freezes the versioned
inputs before a full run.
