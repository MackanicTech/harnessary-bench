# Harnessary Bench

**Run, inspect, and verify full-stack AI benchmarks.**

Harnessary Bench is the official open-source runner, SDK, benchmark registry,
and verification core for [Harnessary](https://harnessary.com/), maintained by
Mackanic Technologies. It records the model, engine, hardware declarations,
recipe, workload, and evidence needed to interpret a result in context.

Run locally without an account. Keep results on your machine, inspect them,
or explicitly submit them to the hosted index. The hosted website and account
service are maintained separately; this repository contains the measurement
and deterministic verification code they use.

[Standalone runner](docs/standalone-bench.md) · [Run a test](#run-a-test) · [Verify a result](#verify-a-result-offline) ·
[Memory comparisons](docs/memory.md) · [Methodology](docs/methodology.md) · [Contribute](CONTRIBUTING.md) ·
[Research and citation](#research-and-citation) · [License](LICENSE)

## Ranked v4 standings

[Compare all five tasks on Harnessary](https://harnessary.com/) ·
[Run revision 4](docs/ranked-v4-pilot.md#run-the-current-panel) ·
[Settings and measurements](docs/ranked-v4-standings.md) ·
[Aggregate JSON](docs/ranked-v4-rtx-5090.json)

**One RTX 5090, 21–22 December 2026.** Each pair changes one fact. Both
answers must pass for the pair to count. Glimmer led on accuracy and Qwen4
finished fastest. Each row represents one full pass of `v4-pilot-4`.

| First pass · temperature 0 | Pairs | Strict score | Cases | Elapsed |
| --- | ---: | ---: | ---: | ---: |
| Glimmer 1.5 32K | 52/80 | 65% | 123/160 | 40m 08s |
| NemoChonk High | 36/80 | 45% | 95/160 | 1h 04m 43s |
| Qwen4 | 6/80 | 7.5% | 25/160 | 30m 44s |

| Follow-ups · temperature 1.0 | Pairs | Strict score | Cases | Elapsed |
| --- | ---: | ---: | ---: | ---: |
| Glimmer 1.5 32K | 57/80 | 71.25% | 133/160 | 48m 32s |
| Glimmer 1.5 128K | 47/80 | 58.75% | 123/160 | 53m 44s |
| NemoChonk Max | 42/80 | 52.5% | 111/160 | 1h 45m 56s |
| NemoChonk High | 37/80 | 46.25% | 98/160 | 59m 30s |

The two first-pass leaders ran again at temperature 1.0. We also tested
NemoChonk Max and Glimmer 128K. The 128K run used Meta’s recommended
sampling and a larger server allocation. The cases and 8,192-token output
limit stayed the same. All other rows used 32K. These pilot results are
separate from Ranked v2. Run v4 from source with Python 3.10+ and Node.js
22.12+. The 0.1.6 download still uses Ranked v2.

Check the frozen panel offline without starting a model.

```sh
python runner/ranked_panel_v4_folds.py --revision 4 plan
```

## What's included

| Layer | Scope |
| --- | --- |
| Inference performance | 7 selectable protocols: input processing, output generation, context length, concurrency, prefix reuse, mixed load, and sustained serving |
| Practical workloads | 8 diagnostic protocols: conversation, structured output, tool selection, agent episodes, code correctness, retrieval, batch extraction, and reasoning |
| Paired tests | Five local diagnostics with matched cases, offline replay and report comparison |
| Upstream integrations | 18 selectable adapter entries, including lm-eval evaluations, IFBench, EvalPlus, BFCL, LiveCodeBench, Harbor task bundles, and tau2-bench |
| Evidence and comparison | Normalized result formats, supported metric recomputation, protocol identities, comparison rules, and an offline verifier |
| Local tools | Detached execution, terminal/local browser monitoring, task checkpoints, active-time pause/resume, isolated preparation, depth planning, and evidence-backed diagnostics |

The catalog has **33 selectable entries**, plus the original chat and tool
smoke checks. An adapter entry is not a claim that its prerequisites are already
installed or that its outputs qualify for an upstream leaderboard. Unprepared
integrations report a blocked outcome with their requirements.

See the [suite guide](docs/benchmark-suite.md),
[upstream execution contracts](docs/benchmark-upstream.md), and
[`registry/benchmark-suite-v1.json`](registry/benchmark-suite-v1.json).

## Run a test

For [a guided comparison](docs/release-0.1.5.md), use
`node bin/harnessary-compare.mjs --help`. Check both setups offline before
spending time on a model run. Compare correct answers, strict output and time
over three fresh loads per setup. Nothing is submitted automatically.

For a first local check, try a [paired test](docs/paired-tests.md). One changed
fact should change the answer. List and plan work offline. Run connects to a
model server you have started on your machine.

```sh
harnessary paired list
harnessary paired plan --task coding
harnessary paired run --task coding --port 11434 --report coding.json
```

Omit `--task` for all five tests. Inventory and booking need native tool calls.
These local reports stay outside the 33-entry supervised suite and the rankings.

### Supervised suite

For the standalone workflow, install the reviewed wheel or this source checkout,
then let an agent configure the existing server and exact recipe once:

```sh
harnessary init --endpoint http://127.0.0.1:8000/v1 --api-model MODEL_ID --preset standard
harnessary prepare                 # review pinned environment operations
harnessary prepare --execute       # install selected evaluator dependencies/data
harnessary doctor
harnessary plan
harnessary run --plan suite-plan.json
```

Execution continues independently. Attach with `harnessary monitor`, inspect
`harnessary status --json`, use `harnessary pause` / `harnessary resume`, or
`harnessary stop` to save and exit before shutting down. `harnessary dashboard`
opens an optional loopback-only status server. Read the complete
[standalone guide](docs/standalone-bench.md) for installation, deterministic
Quick/Standard/Extended/Full depths, calibration, blocked-work handling,
recovery boundaries, offline use and explicit contribution.

Unmet prerequisites prevent a run unless `--ready-only` is explicitly selected.
Time targets are not promises. The monitor distinguishes known ready work from
successful completion of the whole selection. Response replay does not become
a new throughput measurement.

### Portable smoke checks and compatibility commands

The portable kit needs **Python 3.10+**. The base runner has no third-party
runtime dependencies. You supply an already-running compatible model endpoint;
the kit does not install model weights or start an inference server.

Download the kit and its checksum from the
[test page](https://harnessary.com/test), or build it from this checkout:

```sh
git clone https://github.com/MackanicTech/harnessary-bench.git
cd harnessary-bench
python3 scripts/build-test-kit.py
python3 dist/release/public/test-kit/harnessary-test-kit.pyz --plan --suite both
```

The last command is offline: it prints the fixed smoke-test requests without
calling a model. To run against your endpoint interactively:

```sh
python3 dist/release/public/test-kit/harnessary-test-kit.pyz start --suite chat
```

The wizard asks for your endpoint and exact API model ID, shows what it will do,
and requires `RUN` before sending requests. It writes a new local result
directory. It does not upload to Harnessary.

On Windows use `py -3` in place of `python3`.
For performance, workloads, recipe comparisons, or selected upstream evaluations,
follow the [suite configuration walkthrough](docs/benchmark-suite.md#compile-and-execute).
Each upstream evaluator has separate version, data, and environment requirements.

For the installable SDK:

```sh
python3 -m pip install .
harnessary --help
```

The SDK's hosted `validate` command contacts the configured service. Use the
Node.js verifier below when you want independent offline verification.

## Verify a result offline

The verification core needs **Node.js 22.12+** and does not contact a server.
Run the included example from this checkout:

```sh
node bin/harnessary-verify.mjs examples/verification/smoke-run.json
```

It prints a JSON report with schema/evidence findings, content and protocol
identities, and the scope of the checks. A tampered example demonstrates rejection:

```sh
node bin/harnessary-verify.mjs examples/verification/smoke-run-tampered.json
```

That second command intentionally exits unsuccessfully. Supply your own
normalized result JSON to the same command to check it locally. The input may
be one run, an array, or an object containing `runs`.

**Passing validation establishes internal consistency within the supported
checks. It does not prove execution, hardware identity, model identity,
independent authorship, or eligibility for hosted publication.** Imported
aggregate evidence cannot become task-level verification merely because its
format is valid. See [verification scope](docs/verification.md).

## Harnessary Bench 0.1.6

The [starter guide and reports](docs/release-0.1.6.md) now walk you through
previewing a result locally and submitting it for review with a verified
email account. You can keep running tests offline without signing up.

Use the [16,384-token hard planning test](docs/release-0.1.4.md) to check
route feasibility, deadlines and totals. Run `harnessary ranked plan` to see [three levels of route planning, full
ARC-Challenge and the harder public track](docs/release-0.1.3.md). The
[original three-pass protocols](docs/release-0.1.2.md) remain reproducible. Install the
[versioned wheel](docs/standalone-bench.md#install-the-reviewed-distribution)
to switch from an earlier build.

Use the Bench release when reporting a problem or choosing a download.
`harnessary --version`, `python3 harnessary-test-kit.pyz --version` and
`harnessary-verify --version` all print **Harnessary Bench 0.1.6**.

For exact reproduction, keep the [package versions and checksums](docs/releases.md)
alongside the task selection, scoring protocol, model, engine, quantization
and request settings. Paired v3 identifies the task format.

## Project layout

| Path | Purpose |
| --- | --- |
| `runner/` | Python measurement and suite orchestration |
| `sdk/harnessary/` | Local result preparation and explicit service client |
| `registry/` | Versioned benchmark, identity, protocol, and adapter definitions |
| `lib/`, `bin/` | Shared deterministic verification/comparison core and offline CLI |
| `evals/`, `examples/`, `tests/` | Original reference fixtures, examples, and focused checks |
| `scripts/` | Standalone release build and maintenance tools |
| `docs/` | Methodology, execution boundaries, verification, and governance |

The public core is the source of truth for the shared rules. The hosted
application consumes a pinned package and kit release; its accounts, database
adapters, private review records, and production operations stay outside this
repository. [Architecture](docs/architecture.md).

## Research and citation

**Can a smaller quantization score higher?** In our
[Qwen4 35B A3B study](https://harnessary.com/research/qwen4-q4-vs-q5-rtx-5090),
Q4 scored 45/100 and Q5 scored 41.25/100 on one RTX 5090. Code repair and
booking changes accounted for the gap. The other three tasks tied, two at zero.
Q5 ran first on a shared machine. To test whether the result holds, reverse
the run order and keep the model revision, engine, and test cases matched.

- **Recalculate the scores** from the [ten task results](https://harnessary.com/data/qwen4-rtx-5090-strata-v1.csv).
  Average `pair_success_pct` across all five tasks for each quantization, including zeros.
- **Cite the measurements** using [the study citation](docs/qwen4-rtx-5090.bib).
  The ten measurements are available under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
  Credit Harnessary, link to the source and license, and describe any changes.
- **Cite the software** using [CITATION.cff](CITATION.cff). Include the release
  tag or commit you ran so others can recover the same code.

## Contributing and support

Anyone can [pick a task](https://github.com/MackanicTech/harnessary-bench/issues?q=is%3Aopen+is%3Aissue+label%3Aavailable+no%3Aassignee),
check a score or open a pull request without a Harnessary account.
See [how to contribute](CONTRIBUTING.md) and
[what has merged since the last release](CHANGELOG.md).

To share a score, [create an account](https://harnessary.com/sign-up) and
verify your email, or [sign in](https://harnessary.com/sign-in). You can
[preview a result](https://harnessary.com/submit#sub-prepare) locally before
signing in. You choose whether to submit it for review. Each score needs
approval before publication.

Discuss features, adapters and methodology in [GitHub issues](https://github.com/MackanicTech/harnessary-bench/issues)
before implementation. Maintainers handle versions and release packaging.
GitHub Actions remain manual-only; routine contributions do not require a model
run, Docker qualification, or paid remote workflow.

Report vulnerabilities through the private channel described in
[SECURITY.md](SECURITY.md). Please follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## License and attribution

Original code and documentation: **[Apache-2.0](LICENSE)**.
The included ARC-derived answer metadata remains **CC-BY-SA-4.0**; see
[NOTICE](NOTICE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
External datasets, model weights, evaluator packages, and submitted results have
their own terms. The code license does not grant rights to the Harnessary brand
or imply endorsement by upstream benchmark authors. [Brand policy](docs/brand.md).
