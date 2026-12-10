# Recover a finished evaluation after an import failure

An evaluator can finish generation and scoring while Harnessary fails to
normalize its native aggregate. The original run remains useful: its native
report, evaluator receipt, frozen plan and source hashes identify the completed
work. Reprocessing those artifacts needs neither a loaded model nor an
installed evaluator.

## Reprocess the original local run

Upgrade Harnessary, save/stop any active run, then choose a new output directory
outside the original run:

```sh
harnessary reprocess \
  --run-dir /path/to/retained-run \
  --output-dir /path/to/reprocessed-results
```

By default, this selects retained failed lm-eval cells. To select particular
finished cells, repeat `--cell` with their exact cell IDs. Missing, blocked or
unfinished evaluations cannot acquire scores through this command. Reprocessing
does not call the model endpoint, run an evaluator, install packages, probe an
evaluation environment or restart the supervisor.

The reprocessor reads the original plan without requiring the current runner
or Python identity to equal the executed release. It still validates the plan,
cell and original evaluator identity; receipt bindings; model and task identity;
successful evaluator exit; original raw-file hash and byte count; native task
versions; and diagnostic/full coverage. Ordinary `resume` and `score` keep
their strict source identity checks. Do not edit a frozen plan or remove a
checkpoint identity guard to make an upgraded importer fit an old run.

## What the new directory contains

`reprocess-report.json` and `report.md` summarize the derived outcomes. Each
selected cell has:

- `native-aggregate.json`, `source-adapter.json` and `source-receipt.json`: private
  copies of the retained input evidence.
- `normalization-provenance.json`: the original plan, executed runner, evaluator,
  input byte hashes, new normalizer identity and normalization operation ID.
- `adapter-result.json`: corrected native metrics with the original execution
  timestamps and execution-time metric.
- `normalization.json`: the final receipt, including hashes and sizes of the
  derived adapter and contribution record, when one is available.
- `run.json`: a reviewable contribution record only when original bytes were
  verified and the original catalog remains recognized by the current release.

The summary pins the derived files, and its cells explicitly state
`publicationEligible`. Reprocessing can preserve a reviewable normalized
adapter while withholding a contribution record for an unrecognized historical
catalog or a record exceeding the public size limit. It does not silently
substitute the current catalog for the original one.

The original failed receipt, plan, attempt directory and suite status are
unchanged. The normalizer's identity is separate from the runner that executed
the evaluation. The fast time required to read a JSON report never replaces
generation/scoring time or becomes a new throughput sample. No files are
uploaded by reprocessing.

The copied evidence can contain local paths, native configuration and data
covered by upstream publication terms. Keep that directory private. Review
the normalized contribution records separately before any submission.

## Redacted diagnostics are a separate derivative

A diagnostic export may replace temporary checkpoint gateway credentials or
other sensitive fields. Its bytes no longer have the original hashes. An
explicit local analysis path accepts a manifest containing both original source
hashes and exported hashes:

```sh
harnessary reprocess \
  --run-dir /path/to/extracted-export/retained-run \
  --output-dir /path/to/diagnostic-reprocessing \
  --diagnostics-manifest /path/to/extracted-export/manifest.json \
  --allow-redacted
```

The manifest's `runDirectory`, `planIdentitySha256` and `files` entries bind the
input selection. Required entries must contain `path`, `bytes`, `sha256` for the
exported bytes and `sourceSha256` for the original bytes. Only required retained
inputs are read; missing unrelated cells or sample logs are not fabricated.
If redaction changes the frozen plan itself, its original identity cannot be
established and this workflow refuses it.

Redacted normalization is labelled `redacted-diagnostic-derivative`, retains
both hash identities, and emits no `run.json`. Original source hashes are
cross-referenced against the retained adapter's artifact inventory; their
original bytes cannot be independently verified from a changed export. An
export hash must never replace an original artifact hash. Use the unchanged
files on the original machine to produce an original-byte-verified recovery.

## Export integration and verification

Exporters can call
`bench_reprocess.verified_reprocessed_runs(reprocessed_dir, original_run_dir)`
before combining recovered cells with already completed original results.
The helper checks both sets of file hashes, rejects duplicate or mismatched
cells, revalidates the native aggregate, and reconstructs the derived metrics
and envelope. It rejects redacted diagnostic derivatives. Checksums establish
retained-byte consistency, not independent verification that a model executed.

The regression tests use constructed native report shapes, including textual
metadata, nested groups, per-metric counts, unavailable instruction denominators,
tampered hashes, failed evaluator receipts, redaction and changed runner/Python
identities:

```sh
python tests/suite_upstream.py
python tests/test_bench_reprocess.py
```

They require no live model or external service. A successful parser/import
contract test does not certify benchmark accuracy, dataset access or upstream
leaderboard qualification.
