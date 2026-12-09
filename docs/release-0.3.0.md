# Harnessary Bench 0.3.0

This release makes the existing benchmark runner independently executable and
observable. It preserves all 33 benchmark entries and the public benchmark /
private hosted-platform boundary.

## Behavior

- Add `init`, `doctor`, `prepare`, `plan`, `run --preset`, `monitor`, local
  `status --json`, `pause`, `stop`, `resume`, `score`, `diagnose`, `calibrate`,
  `history` and `dashboard`.
- Run in a detached local supervisor, with durable SQLite state/events,
  kernel-backed ownership locks, child ownership monitoring and retained
  immutable attempts.
- Count active execution across interruptions; paused/stopped time cannot burn
  the deadline and resume cannot reset an exhausted budget.
- Retain successful response/task evidence before continuing. Preserve original
  performance observations; restart interrupted measurement batches instead of
  treating replay as newly measured speed.
- Reuse completed upstream inference and generation artifacts, with explicit
  adapter-specific task/scoring recovery boundaries.
- Freeze versioned Quick/Standard/Extended/Full depth settings. Partial task
  populations remain diagnostic and carry distinct comparison identities.
- Fail before execution on missing prerequisites and known budget conflicts,
  unless the corresponding ready-only/over-budget choice is explicit.
- Add pinned isolated evaluator preparation, real bounded endpoint probes,
  cached-dataset checks, measured concurrency calibration and optional local
  NVIDIA telemetry.
- Provide a loopback-only read-only dashboard with Host/Origin checks,
  sanitized event/status views and locally retained history comparisons.
- Keep account-free local/offline operation and explicit result submission.

## Distributions and compatibility

| Distribution | Version |
| --- | --- |
| Python wheel / installed `harnessary` | 0.3.0 |
| Portable Python zipapp | 3.0.0 |
| `@harnessary/bench-core` | 0.2.0 |

The new JS minor release adds the public depth definition/helper; existing
scoring rules are preserved. Exact task coverage, method settings and source
identity remain in comparison keys. Cached recovery does not infer missing
hardware or engine measurements, and old normalized evidence is not reinterpreted.

Existing `suite-*` and SDK `run --benchmark ...` commands remain available.
Hosted contribution status now has the explicit spelling `status --remote`;
plain `status` observes local execution. Full depth rejects a diagnostic limit.
Checkpoint identity includes the original runner release and Python version,
so do not upgrade them midway through a retained run.

Release artifacts are stored under `releases/v0.3.0/` with a source commit,
SHA-256 manifest and reproducible build inventories. Their immutable GitHub
commit URLs are usable without a package registry account. This does not imply
a PyPI/npm upload or a GitHub release tag exists.

## Qualification

Focused tests cover local fake HTTP servers, pause/resume, stop/restart,
supervisor SIGKILL and child cleanup, unchanged active-time budgets, zero-new-
inference scoring, checkpoint corruption, repeated request identity, endpoint
compatibility, planning, detached status, dashboard API boundaries, protocol
validation and offline wheel/zipapp installation. All existing evidence tests
remain part of release validation. Exact executed counts are retained in the
release validation receipt.

No RTX 5090/Basalt/Qwen performance result is claimed by this release. Native
Windows, WSL GPU telemetry and third-party full datasets/container environments
require host-specific qualification. Old pilot response recovery depends on
its real retained artifacts; the release cannot reconstruct unsaved answers.

See [standalone Bench](standalone-bench.md) for operational details and the
adapter-specific recovery table. Raw model responses/checkpoints remain private
local evidence; submission uploads only explicitly reviewed normalized records.
