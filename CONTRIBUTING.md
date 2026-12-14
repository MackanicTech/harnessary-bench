# Contributing to Harnessary Bench

Contributions to measurement accuracy, hardware/engine compatibility, evidence
validation, benchmark adapters, and clear documentation are welcome. Start with
an issue for a new protocol or a change that affects how results compare.

## Pick a first task

You can help without a GPU, Harnessary account or repository membership.

- [Explain a timeout in a worked example](https://github.com/MackanicTech/harnessary-bench/issues/4).
- [Check a public ARC score](https://github.com/MackanicTech/harnessary-bench/issues/5).
  We welcome two independent reviews, including disagreements.
- [Test paired scoring across passes](https://github.com/MackanicTech/harnessary-bench/issues/6).

Comment on the issue with your calculation or approach. For a patch, fork the
repository, branch from current main in your fork, and open a pull request
against this repository's main. Browse [open tasks](https://github.com/MackanicTech/harnessary-bench/issues?q=is%3Aissue+is%3Aopen)
or [propose a benchmark](https://github.com/MackanicTech/harnessary-bench/issues/new?template=benchmark_proposal.yml).
For a website idea, use [Join](https://harnessary.com/join). For a fresh run,
check [reproduction requests](https://harnessary.com/reproductions) or
[plan a local test](https://harnessary.com/test). Share results only after
reviewing the export and choosing to submit.

## Development setup

- Python 3.10+ for the base toolkit. Optional evaluators can require a newer
  interpreter and separately prepared dependencies.
- Node.js 22.12+ for the public verification core and JavaScript tests.
- A model endpoint is needed only when you explicitly run a measurement.

```sh
git clone https://github.com/MackanicTech/harnessary-bench.git
cd harnessary-bench
python3 runner/harnessary.py --help
node bin/harnessary-verify.mjs --help
```

Keep changes focused.
Describe the observed problem, the resulting behavior, and the checks actually
run. If a check needs unavailable hardware, data, or credentials, say so rather
than reporting it as tested.

## Focused local validation

Choose the checks that cover your change:

```sh
# Public validators, calculations, and comparison policy
npm test

# Standalone portable release and drift check
node scripts/build-paired.mjs --check
node scripts/build-ranked.mjs --check
python3 scripts/build-test-kit.py
python3 scripts/build-test-kit.py --check
python3 tests/benchmark_suite_kit.py

# Installed Python package behavior
python3 tests/benchmark_suite_wheel.py
python3 tests/test_paired.py

# Upstream command/parser contracts with local fixtures
python3 tests/suite_upstream.py
```

These checks do not establish model quality or upstream leaderboard
qualification. Tests should use deterministic fixtures or explicitly bounded
local fake endpoints where possible. Do not introduce a live model, external
service, dataset download, or Docker run as an implicit dependency of routine
tests.

GitHub Actions are **manual-only**. Do not add push, pull-request, or scheduled
workflow triggers. Heavy model runs, remote validation, and container
qualification require an explicit maintainer decision; a documentation edit
does not need an expensive build.

## Protocol and adapter changes

State the exact scope: native upstream evaluation, conversion, diagnostic
subset, or scoring-only path. Record the authoritative source/version, task
selection, dependency/data requirements, and evidence that will be retained.
Keep missing prerequisites visible as blocked outcomes.

Define timing/token boundaries, score units, failure denominators, sampling,
repair behavior, and comparison identity. When changing their meaning, decide
which protocol/version must change. Add a focused fixture that would fail if
the intended rule were violated, including a malformed or inconsistent result
where relevant. Avoid tests that merely restate the implementation.

Never silently replace an unavailable benchmark with a simpler task under the
same name. Do not interpret a successful subprocess exit as a successful model
task or invent missing token counts, hardware details, per-case evidence, or
confidence estimates.

## Results, privacy, and source boundaries

Use small constructed or explicitly shareable fixtures in pull requests. Remove
tokens, credentials, local personal paths, private prompts, outputs, account
identifiers, and private deployment records. A hash does not grant permission
to publish the underlying artifact. Do not copy the private hosted application's
history into this repository.

The public repository is the source of truth for shared benchmark and
verification rules. Propose changes here and update downstream applications
through a released dependency rather than maintaining divergent copies.

## Licensing contributions

Original contributions intentionally submitted for inclusion are under the
project's Apache-2.0 terms unless clearly identified and accepted otherwise,
consistent with section 5 of [LICENSE](LICENSE). Submit only work you have the
right to contribute, and identify third-party material and its provenance.

Preserve the CC-BY-SA-4.0 terms and attribution for the ARC-derived data. New
upstream data or vendored code requires a documented license and required
notices; a public download URL alone is insufficient. See
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Maintainer decisions and methodology review are described in
[governance](docs/governance.md). Follow the [Code of Conduct](CODE_OF_CONDUCT.md)
and use the private [security reporting process](SECURITY.md) for vulnerabilities.
