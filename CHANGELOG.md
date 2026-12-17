# Harnessary Bench changelog

## Unreleased

## [0.1.6](docs/release-0.1.6.md) — 2026-12-16

### Windows evidence and recovery

- Fixed a checksum and byte-count mismatch in local workload and performance
  evidence. The writer now saves the same UTF-8 bytes it hashes on every
  platform. Existing files and scores are unchanged.
- Fixed an error when saving upstream checkpoints on Windows. Bench can now
  flush the copied files before recording their checksums in the journal.

### Sharing results and contributing

- [@alecmack](https://github.com/alecmack) updated the starter instructions,
  local reports and CLI guidance for public email signup. The guide explains
  when results leave your browser and how to submit for review.
  [PR #17](https://github.com/MackanicTech/harnessary-bench/pull/17)
- [@alecmack](https://github.com/alecmack) documented how to pick an issue,
  check a score and get changes reviewed and released.
  [PR #11](https://github.com/MackanicTech/harnessary-bench/pull/11)

### Tests

- [@exitliqllm](https://github.com/exitliqllm) added a regression test for
  Standard paired scoring. It catches credit awarded across passes and checks
  that a missing side invalidates the report. Scoring and existing results are
  unchanged. [PR #10](https://github.com/MackanicTech/harnessary-bench/pull/10)

## Release history

See [releases and provenance](docs/releases.md) for Bench 0.1.5 and earlier
releases, their package versions, checksums and compatibility notes.
