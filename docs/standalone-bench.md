# Harnessary Bench: local execution, monitoring and recovery

Harnessary Bench 0.1.6 includes the local supervisor in the installed CLI
and the portable kit. Both show the same release with `--version`. No account is
needed to prepare, execute, monitor, diagnose, or retain results. Uploads remain
an independent, explicit action.

For a short local check, use [paired tests](paired-tests.md). Start with
`harnessary paired list`. This foreground workflow works without a config file
and keeps its reports separate from supervised runs.

For a measured comparison, use the [guided workflow](release-0.1.5.md). Start with
`harnessary ranked plan` to review the tasks and budgets without running a model.

## Install the reviewed distribution

Download the versioned wheel and its release manifest from the official public
repository. Verify the SHA-256 in that manifest before installing. The release
assets are versioned source-repository artifacts; a package name does not mean
it is published on PyPI. The website's **Copy instructions for your agent**
button includes the exact artifact URL and checksum for its deployed release.

```sh
python3 -m venv .harnessary-cli
. .harnessary-cli/bin/activate
python -m pip install --no-deps ./harnessary-0.1.6-py3-none-any.whl
harnessary --version
```

For AI2 ARC, install the optional dataset reader in the same environment
with `python -m pip install "./harnessary-0.1.6-py3-none-any.whl[arc]"`.
The base install above leaves existing optional dependencies unchanged.

On Windows PowerShell, use `py -3 -m venv .harnessary-cli`, then
`.\.harnessary-cli\Scripts\Activate.ps1`; alternatively invoke
`.\.harnessary-cli\Scripts\harnessary.exe` directly. Python 3.10+ is required
for the base CLI; an optional evaluator may require a newer interpreter. WSL2
uses the Linux commands. Keep the package version used to start a long run.

The portable equivalent is `python3 harnessary-test-kit.pyz COMMAND`. Its
local execution commands do not require installation. The installed wheel
also retains the contribution SDK and `submit` command.

## Agent setup, then one terminal command

The agent detects the existing model server and configures the experiment. It
does not need to supervise the run or stay connected.

```sh
export HARNESSARY_ENDPOINT=http://127.0.0.1:8000/v1
export HARNESSARY_MODEL=YOUR_SERVER_MODEL_ID
# Set HARNESSARY_MODEL_API_KEY only if this server requires it.
harnessary init --preset standard
# Review harnessary.json, hardware placement and all recipe identities.
harnessary prepare
harnessary prepare --execute
harnessary doctor
harnessary plan --output suite-plan.json
harnessary run --plan suite-plan.json
```

Launch the exact reviewed plan with `--plan`. Using `run --preset` is still
supported when intentionally compiling a fresh plan, but it is a different
operation from launching the file you just inspected.

`prepare` previews exactly which environments will be created. `--execute`
authorizes those dependency installations and selected dataset preparation.
Preparation records installed packages and pins the evaluator version. It does
not install/start the inference engine, accept gated data terms, invent dataset
hashes, or run an unreviewed shell command. Missing source checkouts, container
images, data access and credentials remain actionable blocked prerequisites.

Use environment variables for credentials and machine-specific endpoint/model
overrides. The configuration contains a reviewed stack graph, method settings,
benchmark selection, budgets, and a versioned depth. It never stores API keys.
Record actual model/engine revisions, quantization, LoRA artifact and scale,
drafter, context, KV cache, offload placement, chat template, sampling and
reasoning settings. Detected local hardware does not establish that a loopback
endpoint performs inference on that hardware.

`run` starts a detached local supervisor by default and prints the run directory.
Closing the launch terminal or the configuring agent does not end the run.
`--foreground` keeps execution in the terminal; Ctrl+C saves and exits.

If any selected prerequisite is missing, execution refuses to start. An explicit
`--ready-only` runs the ready selection and retains every blocked cell. No cell
silently disappears from the denominator. If an estimate exceeds a configured
active-time budget, adjust the depth/budget; `--allow-over-budget` is an explicit
choice to retain that known risk.

## Observe and control a run

Commands default to the latest run in the current config workspace. Supply
`--run-dir PATH` from another directory or when comparing multiple experiments.

```sh
harnessary monitor
harnessary status --json
harnessary pause
harnessary resume
harnessary stop
harnessary resume --run-dir .harnessary/runs/RETAINED_RUN
harnessary diagnose --json
harnessary dashboard --open
harnessary history
```

The interactive monitor supports **P**ause, **R**esume, **S**ave and exit,
**D**iagnostics and **L**ocal log paths. Detaching the monitor leaves its run
running. Non-interactive terminals can use `monitor --once` or `status --json`.
Control replies acknowledge a request; status records when it takes effect.

Pause ends the active evaluator, preserving completed durable responses and
tasks. A currently in-flight request can need to be repeated. Its remote server
may continue work after client cancellation; Harnessary does not claim to
unload or cancel an independently managed inference engine. Pause completes
after the local process tree stops. The user can then unload their model.

`stop` saves and exits the supervisor. Restart the same engine/recipe later and
use `resume`. Resume checks the original plan, runner source, Python version,
external evaluator identity and retained result hashes. Failed attempts remain
visible. `--retry-failed` explicitly retries failures while retaining their
history; it cannot reset an exhausted active-time budget. A changed recipe or
budget requires a new plan and output directory.

Supervisor ownership uses OS locks released on process exit/reboot. A managed
child holds a separate lifetime lock and watches its supervisor. Recovery never
starts a second writer against an active child checkpoint. A completed child
whose promotion was interrupted can be adopted after its identity and bytes
are verified.

## Four execution depths

| Depth | Intended target | Selection and scope |
| --- | --- | --- |
| Quick | 5–15 minutes | Eleven native performance/workload profiles with small fixed task selections |
| Standard | 30–90 minutes | Fifteen native profiles and diagnostic IFEval, MMLU-Pro, GPQA, MATH-500 and AIME |
| Extended | 2–6 hours | All 33 catalog entries, larger diagnostic selections and sustained serving |
| Full | Hours to days | Complete selected upstream populations and the full declared external task bundles |

These bands are product targets, not measured promises or enforced finish
times. All 33 entries can be individually selected at any depth. External
task bundles retain their declared scope; Full does not turn a converted bundle
into a certified official leaderboard run.

The public `benchmark-depths-v1.json` defines exact settings and task-prefix
selection. Its version/hash travels with results. Diagnostic subsets are
comparable only when their task selection and method identities match. They are
not representative random samples and never become full upstream scores.
Some evaluators apply a limit per leaf task; an unknown group population remains
unknown rather than being estimated as one small batch.

Full depth rejects diagnostic limits and truncated native workload coverage.
Upstream budgets vary by depth instead of inheriting one universal hour. The
full default is bounded to seven active days, with the precise stop limit in
the frozen plan. A configured stop limit is not a prediction of success.

## What survives an interruption

| Work | Durable unit | Restart behavior |
| --- | --- | --- |
| Native quality workloads | Completed requests and task evidence | Completed observations retain their original timings; an unfinished task rebuilds from saved responses |
| Native serving/performance | Complete measurement cell and raw evidence segment | An interrupted measurement batch restarts; cached tokens never become fresh latency/throughput samples |
| lm-eval generation | Complete successful API responses plus evaluator cache/artifacts | Completed inference survives interrupted batches; a retained completed stage can be re-scored/re-read without generation |
| IFBench | Successful generated sample | Scoring can resume from the durable response set |
| EvalPlus | Complete successful API responses and a completed generation-stage artifact snapshot | An interrupted generator replays saved responses through the local gateway; scoring restarts from verified generated artifacts |
| BFCL | Native completed task IDs and a completed generation-stage artifact snapshot | The upstream generator skips saved task IDs; an unfinished task may restart, and scoring reuses verified generated artifacts |
| Harbor and tau | Native persistent task/trial directory | Upstream resume keeps completed trials; an unfinished environment/trial may restart |
| Scoring-only importers | Original reviewed input artifacts | Re-run scoring from the unchanged inputs |

Every journal is bound to the full frozen cell identity and exact resolved
configuration. Records are atomically written and flushed before returning a
response. Checksums detect changed local artifacts; they do not prove that a
model executed or confer independent verification.

```sh
# After saving/stopping generation, attempt to finish from retained responses:
harnessary score --run-dir PATH --foreground
```

Scoring-only mode forbids new inference through the checkpoint path. If a needed
response or stage artifact is absent, the command reports that limitation rather
than quietly generating it. Environments whose native resume combines agent
generation and judging can require ordinary `resume`; they are not advertised
as an offline standalone scorer. No partial set is labeled a completed full
benchmark merely because scoring was requested.

Old runs made before durable checkpointing do not acquire missing responses
retroactively. For a pre-3.0 interrupted IFEval pilot, recovery depends on the
actual retained native sample/cache artifacts. Do not assume 501 requests in a
server counter means 501 recoverable, benchmark-bound answers exist on disk.

## Plan and measure performance honestly

The planner separates:

- Known work remaining among ready tests.
- Unestimated dataset/tool/scoring stages.
- Successful completion of the whole selection, which remains unknown when
  blocked/failed work, over-budget work or unknown stage costs remain.
- Active-time stop limits, reported separately from completion estimates.

During execution, matched successful cells and observed sample progress update
estimates. A timeout is never used as a measured successful runtime. Elapsed wall
time, active execution and paused time are separate fields. Shutdown time counts
as active execution; saved/offline time does not consume the active deadline.

```sh
harnessary calibrate --max-seconds 120 --output concurrency.json
```

Calibration sends the same bounded representative workload at concurrency
1, 2, 4, 8 and 16, subject to the declared total budget. It records completed
requests, errors, output usage, aggregate throughput and per-request latency.
The recommendation chooses the smallest stable concurrency close to the best
observed throughput while limiting latency regression. No token rate is invented
if the endpoint omits usage. Review the calibration and bind it to the exact
recipe before applying it; it does not silently retune serving benchmarks.

Evaluation throughput tells you how quickly a batch of test work completes.
Single-user latency comes from separately measured request distributions.
Neither is substituted for the other.

NVIDIA telemetry is optional, bounded and local. GPU utilization, memory and
power are reported when available; absence does not imply CPU-only inference.
Adapter stage transitions provide observed generation/scoring/measurement
durations. Prefill, reasoning, decoder, speculative acceptance and scheduling
breakdowns stay unknown without engine measurements. The tool does not infer
that low utilization proves scheduling overhead or that a declared drafter was
actually active.

## Local dashboard and machine interface

The optional dashboard binds only to loopback. It includes live progress,
phase/sample counts, measured GPU history, prerequisite and budget diagnostics,
events, and retained run comparisons. Comparisons carry exact protocol/recipe
identity; differing task selections do not become a shared leaderboard.

The read-only HTTP interface exposes `/api/status`, `/api/events?after=SEQ`,
`/api/history` and `/api/diagnostics`. It validates Host, Origin and browser
request context; it does not enable wildcard CORS. Raw prompts, responses,
secrets, settings and filesystem paths are excluded from its public projections.
Use CLI controls for changes. `status --json` remains available with no HTTP
server at all. Hosted contribution status is `harnessary status --remote ID`.

The run directory contains `runtime.sqlite3`, `plan.json`, `preflight.json`,
`status.json`, `suite-report.json`, `report.md`, `RUN.md`, an event journal,
and per-cell attempts/checkpoints/final `run.json` files. Keep the entire
directory when moving or backing up a run. Private checkpoint files contain
model responses; review them separately from normalized public records.

## Offline use and optional contribution

After preparing datasets, environments and a local model server:

```sh
harnessary run --plan suite-plan.json --offline
```

Offline mode persists across resume, selects prepared Hugging Face/evaluation
caches, disables known evaluator telemetry and package index access, and keeps
the local endpoint usable. This is not an operating-system network sandbox for
arbitrary upstream agent tools: configure external task environments for offline
operation as required. Missing cached data remains blocked.

```sh
harnessary submit PATH_TO_RUN
# Review the local preview and normalized records first.
harnessary submit PATH_TO_RUN --publish
```

The first command previews without an upload. The second explicitly queues and
submits the reviewed normalized results through the existing account workflow.
No benchmark, doctor, calibration, monitor, or dashboard command auto-publishes
telemetry or results.

## Qualification boundary

Release validation uses controlled local HTTP endpoints, real subprocess crash
injection, durable journal corruption checks, offline wheel/zipapp packaging,
and the public evidence validators. These checks establish execution behavior,
not RTX 5090 performance or upstream leaderboard qualification. Windows/WSL
paths are implemented, but a Linux test container does not establish a native
Windows hardware qualification. Run a small reviewed pilot on the target host
before committing to a multi-hour full evaluation.

## Reprocess a finished evaluation and prepare a contribution

If a native evaluator finished but its aggregate could not be imported, use
artifact reprocessing rather than resuming generation:

```sh
harnessary reprocess --run-dir ORIGINAL_RUN --output-dir recovered
harnessary export-submission --run-dir ORIGINAL_RUN --reprocessed-dir recovered --output-dir contribution-review
```

The original plan, receipt, aggregate bytes and execution timings remain intact.
The new directory identifies the original executed code and the current
normalizer separately. `--cell CELL_ID` can select a specific retained lm-eval
cell; repeat it for multiple selections. Other adapters keep their existing
resume/scoring paths. This operation cannot create missing answers or missing
upstream scores.

For an exported diagnostics folder, pass `--diagnostics-manifest manifest.json`
and explicitly add `--allow-redacted` if any input was redacted. Such results
are diagnostic derivatives. Contribution recovery requires the original files.

Without recovery, prepare existing completed results directly:

```sh
harnessary export-submission --run-dir ORIGINAL_RUN --output-dir contribution-review
harnessary export-diagnostics --run-dir ORIGINAL_RUN --output diagnostics.zip
```

Contribution batches contain at most ten records, with a manifest retaining
all selected outcomes. Review a batch at `/submit#sub-prepare` or preview it
with `harnessary submit batch-001.json`. Upload remains a separate explicit
action. The portable kit supports both export commands without an account.

Diagnostics exports include retained reports, aggregates and traces with
original/exported checksums and recognized credential redaction. They exclude
checkpoint databases, binaries and environment files. The ZIP can contain
private prompts, answers, paths and dataset content: review before sharing.
Use a new destination outside the original run. Save and stop an active run
before exporting a consistent snapshot.

For a duration test that stops at its request cap, protocol 2 supports an
explicit `settings.perf-soak.maxRequests` of up to 512 measured requests. The
default is still 128. Review the token and time budget, compile a new plan, and
run it separately. Large runs retain compact canonical observations in the
contribution record and the full JSONL locally. Coverage remains incomplete if
the new cap is reached before the duration window.
