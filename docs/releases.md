# Releases and provenance

The Python SDK, portable test kit, JavaScript package, and individual benchmark
protocols have separate version identities. A distribution version identifies
the shipped code. It does not replace the task selection, evaluator pin, model
revision, recipe, or measurement protocol recorded with a result.

## Initial public versions

The current standalone release is Python/CLI **0.3.0**, portable kit **3.0.0**,
and public JavaScript core **0.2.0**. See
[the standalone release notes](release-0.3.0.md). The initial versions below
remain historical identities and their prior downloads are retained.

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
`dist/python/harnessary-0.2.0-py3-none-any.whl` and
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

## Publish reviewed GitHub release assets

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
toolkit/core provenance and kit identities for inspection. Compare those pins
with the public release manifests when investigating which definitions the
service uses. These identities describe code and artifacts; they do not certify
an individual benchmark execution.

## Local validation

Use the focused checks in [CONTRIBUTING.md](../CONTRIBUTING.md) for the code
being changed. No release requires an automatic GitHub Actions run. Heavy
model evaluations, Docker qualification, and remote workflows need an explicit
maintainer decision about resources and scope.
