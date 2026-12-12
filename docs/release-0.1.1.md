# Harnessary Bench 0.1.1

This patch updates the optional AI2 ARC dataset reader to PyArrow 23.0.1
for [GHSA-rgxp-2hwp-jwgg](https://github.com/advisories/GHSA-rgxp-2hwp-jwgg).
The default install still has no runtime dependencies.

If you run ARC, download the new wheel, verify its SHA-256 against the
release manifest and run this in your benchmark environment.

```sh
python -m pip install "./harnessary-0.1.1-py3-none-any.whl[arc]"
harnessary --version
```

Both pinned ARC splits produced the same answer keys and choice counts for
all 3,548 questions. No prompts, scoring rules or comparison protocols changed.

The release includes portable kit 3.2.1 and verification core 0.4.1.
The website can now check the published kit catalog and package hashes
before offering a new release.
