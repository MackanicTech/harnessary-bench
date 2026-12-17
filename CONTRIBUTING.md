# Contributing to Harnessary Bench

Anyone can improve Bench. You don't need a Harnessary account, repository
membership or a GPU to review a score, improve the docs or add a test.
You can also [run a test locally](https://harnessary.com/test) and keep the
results private.

## Share a score

1. [Preview your result](https://harnessary.com/submit#sub-prepare) in your
   browser. Check the JSON for anything you don't want to share.
2. [Create an account](https://harnessary.com/sign-up) and verify your email,
   or [sign in](https://harnessary.com/sign-in). No invitation is needed.
3. Validate the result with Harnessary. To submit it for review, read the
   publication terms, give consent and select **Submit my result**. Your
   receipt stays private. A reviewer decides whether to publish the score.

If you use the [CLI](https://harnessary.com/developers#cli), sign in with
your verified email and enter the pairing code from your own terminal on
the [connection page](https://harnessary.com/connect#cli). Leave the
invitation token blank.

## Pick a first task

- **Pick up an [available issue](https://github.com/MackanicTech/harnessary-bench/issues?q=is%3Aissue+is%3Aopen+label%3Aavailable+no%3Aassignee).**
  Check the latest comments and linked PRs. Describe your approach and wait for
  a maintainer to confirm the assignment before starting substantial work. If
  you need to step away, leave a comment so someone else can take over.
- **Check a score.** A comment with the public result link, your counts,
  calculation and any disagreement is enough. Independent reviews can happen
  in parallel. For a fresh measurement, see
  [reproduction requests](https://harnessary.com/reproductions).
- **Have a small fix, documentation improvement or regression test?** If nobody
  is already working on it, a focused pull request is welcome without a prior
  issue. [PR #10](https://github.com/MackanicTech/harnessary-bench/pull/10)
  shows a test with hand-calculated expectations.
- **Suggest a feature or a test** with [a short example](https://github.com/MackanicTech/harnessary-bench/issues/new?template=idea.yml).
  For a new benchmark, adapter or change to scoring or comparisons, agree on
  the [proposal](https://github.com/MackanicTech/harnessary-bench/issues/new?template=benchmark_proposal.yml)
  with a maintainer before implementation. For website feedback, use
  [Join](https://harnessary.com/join).

## Send a pull request

1. Fork this repository, sync your fork with `main` and make a branch for
   one change. Open the PR against `MackanicTech/harnessary-bench:main`.
2. Describe what changes, link the issue if there is one and show how to check
   the result. For a bug fix, show how to reproduce it and add a regression
   test. Follow the [extra review steps](docs/governance.md#reviewing-a-change-that-affects-results)
   only if the change can affect results.
3. Run the relevant local checks below. Include the commands, outcomes and any
   limits. If an unrelated test fails, report it and, if practical, compare
   with unchanged `main`. A documentation fix can be checked by reading the
   rendered text and following the affected links or examples.

**Maintainers handle release versions, the changelog, tags and packages.**
Leave these out of ordinary PRs. For methodology work, include the agreed
protocol or comparison identity and compatibility fixtures in the change.

## What happens next

We aim to acknowledge a new issue or PR within two business days. A maintainer
may ask for changes, explain a decision to decline, or approve the PR. Push
updates to the same branch and report which checks you reran. We review in
parallel and merge one PR at a time, usually by squashing the commits. Please
identify any co-authors so we can preserve their credit.

A merge puts the change on `main`. We credit contributors in the
[changelog](CHANGELOG.md) and group changes into [reviewed releases](docs/releases.md).
There is no guaranteed ship date. Website updates and publication of submitted
results have separate reviews.

## Development setup

- Python 3.10+ for the base toolkit. Optional evaluators can require a newer
  interpreter and separately prepared dependencies.
- Node.js 22.12+ for the public verification core and JavaScript tests.
- A model endpoint is needed only when you explicitly run a measurement.

```sh
# After forking, replace YOUR-USERNAME with your GitHub username.
git clone https://github.com/YOUR-USERNAME/harnessary-bench.git
cd harnessary-bench
git switch -c my-change
python3 runner/harnessary.py --help
node bin/harnessary-verify.mjs --help
```

On Windows, use `py -3` in place of `python3`. For a JavaScript test change
you can start with Node alone.

## Focused local validation

Choose the checks that cover your change. For example, the first command runs
the tests for three-pass evidence.

```sh
node --test tests/repeat-evidence.test.mjs

# Wider changes to public validators, calculations or comparison policy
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
