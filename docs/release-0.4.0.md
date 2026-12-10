# Harnessary Bench 0.4.0

This release corrects retained aggregate import and makes Standard diagnostics
easier to interpret, recover and review. It does not rewrite prior results or
claim that diagnostic subsets are full upstream benchmark runs.

| Distribution | Version |
| --- | --- |
| Python wheel / installed `harnessary` | 0.4.0 |
| Portable Python zipapp | 3.1.0 |
| `@harnessary/bench-core` | 0.3.0 |

## Correct result interpretation

- Accept the pinned lm-eval aggregate metadata (`name`, `alias`, `sample_len`,
  `sample_count`) without turning it into scores. Preserve native group scores,
  validate population and task identities, and retain unknown instruction-level
  denominators as unknown. Corrected aggregates carry
  `aggregateNormalization=lm-eval-aggregate-v2` in comparison constraints.
- Distinguish execution, scoring and import outcomes. A successful evaluator
  followed by a rejected aggregate is an import failure with a recovery action.
- Introduce native tool-use and agentic protocol **2**. An explicit final-only
  JSON instruction accompanies separate strict JSON, semantic answer, required
  tool-use and final-state diagnostics. The primary score still requires the
  full contract. A semantic diagnostic never silently replaces a strict score.
- Introduce performance protocol **2**. Preserve explicit endpoint rates and
  their declared decode-window numerator. Derived rates have distinct names.
  Warmups remain excluded, and measured prompt lengths, latency and cached-token
  summaries remain attached to their workload profile.
- Report duration coverage separately from execution success. Reaching a
  request cap before a duration deadline means incomplete duration coverage;
  it does not establish sustained serving for the requested time. Request and
  active-time safety budgets remain explicit in the reviewed plan.
- Allow an explicitly configured duration-test cap of up to **512 measured
  requests** in protocol 2. The default remains 128. Extended runs retain all
  canonical observations in a compact, independently checked table while
  keeping full request JSONL locally. Review the larger budget, compile a new
  plan, and start a separate run; a higher cap does not guarantee full coverage
  for every endpoint or requested duration.

## Recover and export without rerunning inference

```sh
harnessary reprocess --run-dir ORIGINAL_RUN --output-dir recovered
harnessary export-submission --run-dir ORIGINAL_RUN \
  --reprocessed-dir recovered --output-dir contribution-review
harnessary export-diagnostics --run-dir ORIGINAL_RUN --output diagnostics.zip
```

`reprocess` reads retained completed lm-eval aggregates and writes a new linked
normalization record. It does not execute an evaluator, contact a model, reset a
time budget, or mutate the original run. Original execution and new normalizer
identities stay separate. Redacted diagnostic inputs require an explicit
manifest and `--allow-redacted`; they produce diagnostic derivatives rather
than original-byte-verified contribution records.

`export-submission` validates original plan/receipt bindings, verifies any linked
reprocessing, preserves all selected outcomes in a manifest, and creates local
batches of at most ten records within the existing per-record/request limits.
It does not submit anything. Full public evidence verification remains part of
review. Exported records retain the original failure denominators and protocol
identities.

`export-diagnostics` collects bounded retained reports, aggregates, traces and
logs; excludes replay databases, binary files and environment files; redacts
recognized credentials including temporary loopback gateway capabilities; and
records both original and exported hashes. It is a local troubleshooting bundle
that may still contain prompts, responses, paths and dataset content. Review it
before sharing. Redaction is not an independent privacy certification.

## Compatibility and qualification

Native protocol 1 validators remain available. Existing published scores keep
their original definitions, while protocol 2 uses distinct benchmark versions
and task-set identities. Do not upgrade the runner midway through resuming an
old frozen run. Artifact reprocessing is a separate supported path that reads
that old plan without re-executing it.

The copied workflow now launches the exact reviewed `suite-plan.json` instead
of compiling a replacement plan at launch. The website consumes this public
release's checksummed wheel, kit, core and source inventory together.

Qualification uses constructed fixtures, local fake HTTP servers, retained
private artifact analysis, offline package installation and local evidence
verification. It does not establish fresh GPU performance or qualify every
upstream dataset/container environment. Dataset access blocks remain visible
prerequisites. Release artifacts are stored under `releases/v0.4.0/`; immutable
GitHub commit URLs do not imply a PyPI/npm publication or a GitHub release tag.
