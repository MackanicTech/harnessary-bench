# Releases and provenance

**Harnessary Bench 0.1.6** is the release name for this checkout. Use that
number in release notes, installation instructions and support requests.
All three command-line entry points report the same name with `--version`.

## When to release

Maintainers own version numbers, packaging, tags and publication. Contributions
merge individually into `main`. A checkout may contain unreleased changes, so
include its commit ID when reporting results from source. Group changes in
[Unreleased](../CHANGELOG.md#unreleased) and review the batch every one to two
weeks. Ship when there is a useful update. An urgent fix can ship sooner.

| Change | Version decision |
| --- | --- |
| Tests, docs or repository maintenance alone | Leave release numbers unchanged. |
| Compatible fix or addition during this beta | Use the next `0.1.x` Bench version and the same Python SDK version. |
| New package bytes | Give each changed distribution a fresh version. Both kit and core currently embed the release registry, so a Bench bump changes both packages. |
| Verification or evidence acceptance | Record whether the verifier rules change. Bump `verifierVersion` in `lib/verification.mjs` when they do. Test old evidence. |
| New measurement or comparison meaning | Assign a distinct protocol or comparison policy. Preserve the old definition, evidence and standings. |
| Website presentation only | Release the site independently. |

The next available patch is 0.1.7. Reserve the historical 0.2.0, 0.3.0 and 0.4.0
identities. The next substantial line is planned as 0.5.0. Before 1.0.0,
document stable public interfaces, evidence formats and compatibility promises.
These plans do not designate a published package.

## Distribution versions

The beta starts at 0.1.0 after the earlier 0.2.0 through 0.4.0 builds.
The table lists releases in publication order, newest first. Use the
exact wheel linked by the site when moving from an earlier build.
Previously published tags and artifact paths remain reserved.

For reproduction, use the exact artifacts in the release manifest. Each
package has its own version history. For example, an older receipt for
portable kit 3.1.0 belongs to Bench 0.4.0.

| Bench release and Python SDK | Portable kit | JavaScript core |
| --- | --- | --- |
| [0.1.6](release-0.1.6.md) | 3.5.1 | 0.8.1 |
| [0.1.5](release-0.1.5.md) | 3.5.0 | 0.8.0 |
| [0.1.4](release-0.1.4.md) | 3.4.0 | 0.7.0 |
| [0.1.3](release-0.1.3.md) | 3.3.0 | 0.6.0 |
| [0.1.2](release-0.1.2.md) | 3.2.2 | 0.5.0 |
| [0.1.1](release-0.1.1.md) | 3.2.1 | 0.4.1 |
| [0.1.0](release-0.1.0.md) | 3.2.0 | 0.4.0 |
| [0.4.0](release-0.4.0.md) | 3.1.0 | 0.3.0 |
| [0.3.0](release-0.3.0.md) | 3.0.0 | 0.2.0 |

Use `python3 harnessary-test-kit.pyz --kit-version` for the package number
stored in smoke-test receipts. Use `harnessary-verify --verifier-version` for
the verification rules recorded in reports. Protocols such as paired v3
change when their measurement or comparison rules change.

For each new release update [the release registry](../registry/bench-release.json),
the Python project and SDK versions, the kit and the npm package version.
The registry drives the Bench labels printed by the CLIs. Run `npm test` and
the distribution checks in [CONTRIBUTING.md](../CONTRIBUTING.md) to catch drift.

## Initial public versions

| Distribution | Version | Build / use |
| --- | --- | --- |
| Python `harnessary` package | `0.2.0` | Build/install from this repository's `pyproject.toml` |
| Portable kit | `2.1.0` | `python3 scripts/build-test-kit.py` |
| JavaScript `@harnessary/bench-core` | `0.1.0` | Use from checkout or pack with `npm pack` |

This initial public release is a reviewed extraction. It does not publish the
private hosted application's history or operations. The repository URL and
release assets identify the public source. Do not assume a package has been
published to PyPI or npm merely because its metadata names those packages.

## Build the Python distribution

```sh
python3 scripts/build-python-package.py
python3 scripts/build-python-package.py --check
```

This offline deterministic builder emits
`dist/python/harnessary-0.1.6-py3-none-any.whl` and
`dist/python/python-release-manifest.json`. It does not publish to a package
registry. A standard Python build frontend may also use `pyproject.toml`.

For a canonical inventory of the public source tree:

```sh
python3 scripts/write-source-manifest.py
python3 scripts/write-source-manifest.py --check
```

The inventory is written to `dist/source/source-files.json`.

## Portable kit artifacts

```sh
node scripts/build-paired.mjs --check
python3 scripts/build-test-kit.py
python3 scripts/build-test-kit.py --check
```

The standalone output under `dist/release/` includes the portable bundle,
source snapshots and content-addressed release manifests under
`public/test-kit/`, plus `test-kit-catalog.json` for consumers. The website's
download aliases can advance; a content-addressed release identifies fixed
bytes. Retain prior releases needed by published results.

The builder uses deterministic ZIP entry order, timestamps, permissions, source
inventories, and generated metadata. `--check` rebuilds and compares expected
artifacts. Checksums detect changes relative to the manifest you trust. They do
not prove execution or establish an independent publisher identity on their own.

## Release review

Maintainers review the exact included file set, third-party notices, source
identity, and focused local test results. The archive and wheel must carry
required licensing/attribution, including the ARC-derived data exception.
Release notes should state changes in behavior, supported scope, known limits,
and any changes to compatibility or comparison identity.

Changes to prompts, scoring, token/timing boundaries, task selections, failure
denominators, or comparison rules need an explicit protocol/version decision.
A refactor that preserves semantics should demonstrate that with relevant
fixtures. Never silently reinterpret an older published score using a changed
definition.

## Maintainer release checklist

1. Branch from current `main` for a release PR. Reconcile merged PRs with
   [Unreleased](../CHANGELOG.md#unreleased). Move those entries and credits into
   a dated version section, keep a new Unreleased heading, and copy credits into
   the release notes. Link any methodology review and explain compatibility.
2. Update the registry, packages, release guide and version table together.
   Commit the reviewed source. Validate that exact checkout, including the
   [focused checks](../CONTRIBUTING.md#focused-local-validation), distribution
   builds and historical fixtures. Record checks and limits by source SHA.
3. Stage and commit the artifacts as described below. Review the release PR
   and merge with a merge commit. Verify source → artifact → `main` ancestry.
   Tag the exact artifact commit and verify every asset on the draft.
4. Coordinate a separate hosted import for changes to runtime behavior, planner,
   verification or comparison. Confirm acceptance of a valid report, rejection
   of an inconsistent report, and historical compatibility before promoting any
   newly supported protocol to GitHub Latest.
5. Publish and check the tag, asset hashes, site download metadata and older
   links. Record the hosted verifier separately. If anything needs correcting
   after publication, ship a new version.

## Publish the beta and update site downloads

After the checks above, pack the JavaScript core with
`npm pack --ignore-scripts --pack-destination dist`. Commit the reviewed
sources. Record the checks in a JSON file with `sourceCommit` set to that
commit and a `checks` object. From a clean checkout, run
`python3 scripts/stage-release.py --validation PATH`. Review and commit
the new release directory. Its files include the exact Python wheel,
kit, catalog, starter instructions and a manifest with their hashes.

Merge the reviewed source and artifact changes through pull requests. Confirm
the source commit is reachable from the artifact commit that landed on main.
The releaser creates a new `v*` tag at that artifact commit. Version tags
cannot be moved or deleted. Confirm the target before creating the tag.

Create a **draft** GitHub release with the artifact commit as its target.
Attach the entire release directory, including `release.json` and
`SHA256SUMS`. Verify the names, sizes and hashes against the reviewed files
before publishing. Future releases are immutable once published. Ship any
correction as a new version.

The site checks GitHub Latest for downloads. Website verification code stays
pinned until a reviewed site deployment. For a new protocol, confirm the
hosted verifier accepts a valid record and rejects an inconsistent one before
promoting the stable release to Latest. Verify the published tag, assets and
download metadata after publication.

## Historical GitHub release assets

This procedure applies only to historical releases that still accept
attachments. Never use it to finish an immutable release after publication.
The manual **Publish release assets** workflow attaches already-built,
SHA-256-pinned files to an existing GitHub release. The publisher does not build
packages or run benchmarks. It has no push, pull-request, or scheduled trigger.

For `v0.2.0`, the reviewed eight-file manifest is
[`releases/v0.2.0-assets.json`](../releases/v0.2.0-assets.json). It records the
release ID, immutable source commit, exact byte counts, SHA-256 checksums, and
official-site mirror used to recover the packaged artifacts. The tag remains on
the original reviewed source; later publishing-tool changes do not move it.

To validate a downloaded asset set locally, without network access or GitHub
authentication:

```sh
python3 scripts/publish-release-assets.py --tag v0.2.0 \
  --verify-only --artifact-dir /path/to/downloaded/assets
python3 -m unittest discover -s tests -p 'test_release_assets.py'
```

Maintainers can select **Actions → Publish release assets → Run workflow** on
`main`. The workflow fetches the exact commit selected for the run, then uses
Python's standard library and the runner's installed GitHub CLI. Its only job
has a three-minute timeout and release upload access through GitHub's temporary
workflow token. It requires no stored credentials or package installation.

Every file is verified before the first upload. The publisher checks that the
release tag still resolves to the pinned source commit, skips identical native
assets, and stops on a same-name mismatch. It never replaces or deletes an
asset. A partial run can be rerun safely; matching completed uploads are kept.
The job verifies the complete native asset set after uploading and writes each
checksum to its run summary.

Review a new release's source, provenance, assets, and manifest before adding
another supported tag. Keep GitHub release downloads primary and retain the
official-site paths as byte-identical mirrors.

## Application dependency updates

The hosted application pins a reviewed package/release and verifies its
checksum. Record the public source revision and package integrity when updating
that pin. Keep generated kit artifacts and their source manifests together.
Changing the site's presentation need not rebuild the benchmark definitions.

The hosted `GET /api/v1/benchmark-release` endpoint publishes the deployed
download release and kit identities for inspection. Compare them with the
public release manifest. Downloads may advance independently of the deployed
verifier. Use the reviewed application pin to identify hosted scoring rules.
These identities describe code and artifacts and cannot certify an execution.

## Local validation

Use the focused checks in [CONTRIBUTING.md](../CONTRIBUTING.md) for the code
being changed. No release requires an automatic GitHub Actions run. Heavy
model evaluations, Docker qualification, and remote workflows need an explicit
maintainer decision about resources and scope.
