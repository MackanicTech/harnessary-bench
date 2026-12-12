# Harnessary Bench 0.1.0

This release starts the beta series at 0.1.0. It follows the 0.4.0
development build. If you used a previous build, install the
[exact wheel](standalone-bench.md#install-the-reviewed-distribution)
and check `harnessary --version`. A version sorter will put 0.4.0 first.

The CLI, portable kit and offline verifier now identify this release as
`Harnessary Bench 0.1.0` when you run `--version`. Scripts that need the
portable package number or verifier rules can use `--kit-version` on the
kit or `--verifier-version` on the verifier. See the
[package mapping](releases.md#distribution-versions) for exact versions.

## New local workflow

Use [paired diagnostics](paired-tests.md) to plan, run, export or compare
five local tests. A shared reference set contains 240 matched pairs. The
kit and wheel include the same scorer and reference cases. A Python-only
installation can run all depths, grade saved answers and compare reports
offline. The JavaScript core also generates reproducible case variants.

The catalog command escapes non-ASCII names in JSON for Windows pipes.
Source manifests and artifact paths use the same ordering and separators
on Windows and Linux.

## Compatibility

The 33 supervised catalog entries, presets, legacy smoke tests and result
schemas keep their existing meanings. Paired v3 uses a separate report
format. It has no submission or ranking path. Comparisons check complete
row coverage and the same reference protocol and settings. Preserve earlier
distributions when reproducing earlier runs.

The archives retain the project license and ARC attribution. No model
weights, third-party evaluation data downloads or hosted credentials are
needed to inspect the paired reference cases.
