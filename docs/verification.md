# Offline verification

The JavaScript core provides deterministic checks without a Harnessary account,
database, or network request. It uses the public schema/evidence validators and
metric calculations also consumed by the hosted application.

## Run it

From a source checkout with Node.js 22.12+:

```sh
node bin/harnessary-verify.mjs examples/verification/smoke-run.json
node bin/harnessary-verify.mjs path/to/result.json
```

Inputs can contain one normalized run, a JSON array of runs, or an object with
a `runs` array. These are normalized Harnessary run records, not arbitrary raw
logs or the entire `suite-report.json` status document. For a suite, select a
completed cell's normalized `run.json` or prepare an array of those records.

The example is an illustrative fixture with constructed observations. It is
not a published benchmark or observed hardware performance. Its schema uses a
runner record so it exercises the registered evidence checks.

To see an inconsistent metric rejected:

```sh
node bin/harnessary-verify.mjs examples/verification/smoke-run-tampered.json
```

The verifier prints a JSON report. A successful result includes the scope of
its schema/evidence checks and normalized content/protocol identities, with
`executionVerified: false`. Exit codes distinguish valid records (`0`),
rejected records (`1`), and usage or input failures (`2`). Use `--help` for
supported options and input limits.

## Why one timeout gives 91.667%

In `smoke-run.json`, 11 of the 12 scheduled attempts succeed. The remaining
attempt times out. It still counts toward the total, so the success rate is
11 / 12 × 100 = 91.667% (rounded to three decimal places). Dropping the
timeout would give 11 / 11 = 100% and hide the failed attempt.

The verifier exits with code `0` for this example because the reported score
agrees with the recorded attempts. In `smoke-run-tampered.json`, the changed
score still fits the schema, but it disagrees with the score computed from
those same attempts. The verifier exits with code `1`.

Both records are constructed examples. A passing check establishes internal
consistency. It cannot prove that the original execution took place.

## What a successful check means

The record conforms to the supported schema and passes the registered checks
applicable to its evidence. For evidence formats with retained task/sample data,
those checks recompute the supported metrics or compare them with their source
observations. A protocol identity binds the comparison-relevant definition;
a normalized content hash identifies the record's canonical content.

An imported aggregate can pass structural and provenance consistency checks
without providing enough evidence to recompute every original task score.
Unsupported or absent details are not promoted to stronger evidence. Read the
report and the relevant protocol, not only the process exit code.

The verifier does not:

- Contact the model endpoint or rerun the experiment.
- Establish the hardware, model weights, author, or actual execution behind a
  contributor's declarations.
- Fetch private artifacts or gated datasets from a supplied URL.
- Establish that a result is eligible for an upstream leaderboard.
- Reproduce account authorization, private duplicate-evidence searches, or a
  hosted moderator's decision.

Changing both a measurement and its fabricated supporting evidence can defeat
consistency checks. Independent verification requires a separate execution and
attestation policy with appropriate observations and reviewer identity.

## Comparison code

The core also exposes the comparison and ranking rules used by the hosted
service. Database access, account attribution, and publication decisions remain
service adapters. Consumers should use the released functions and versioned
protocol identities rather than copying an approximate scoring formula.

## Hosted validation is a different command

`harnessary validate ...` in the Python SDK sends normalized records to the
configured hosted API. That command is useful for checking service acceptance
but is not an offline path. `node bin/harnessary-verify.mjs ...` is the local
independent verification path. Neither command uploads a result for publication
merely by validating it; the service client's submission operation requires
explicit publication consent.

## Check the verifier itself

```sh
npm test
```

These are local contract and fixture checks, not live model qualification.
See [methodology](methodology.md) and [release identities](releases.md) for the
limits of verification and how to select the matching code version.
