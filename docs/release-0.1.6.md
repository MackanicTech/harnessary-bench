# Harnessary Bench 0.1.6

The portable kit now explains how to share a result using a verified email
account. Anyone can [sign up](https://harnessary.com/sign-up). Local testing,
offline verification and browser previews still work without an account.

## Share a result

1. Read `report.md` and `result.json`. On the
   [submission page](https://harnessary.com/submit#sub-prepare), choose the
   JSON file or paste its contents. Preview it locally and check for private
   information.
2. Create an account and verify your email, or sign in. Choose
   **Validate with Harnessary** to send the result for checks.
3. If you want to submit for review, read the publication terms, give consent
   and choose **Submit my result**. Keep your receipt. A reviewer decides
   whether to publish the score.

If you already have a result, you can use it without rerunning the benchmark.
The same steps apply to older reports that mention an invitation.

## Windows evidence and recovery

On Windows, local workload and performance runs could write two bytes for
each line ending while counting and hashing only one. New JSONL files use a
single LF on every platform. The checksum and byte count now describe the
file exactly. Keep older evidence with its original report. This change
does not rewrite it or alter any score.

Saving an upstream checkpoint could also stop with a file descriptor error
on Windows. Bench now opens the snapshot copy with the access needed to
flush it to disk. The original evidence stays untouched.

## Downloads and compatibility

The [release assets](https://github.com/MackanicTech/harnessary-bench/releases/tag/v0.1.6)
include the Python wheel 0.1.6, portable kit 3.5.1 and JavaScript core 0.8.1.
Check the file you download against `SHA256SUMS` before running it.

Scoring, task budgets, protocols and evidence checks are unchanged. The
verifier rules remain at 0.1.4. Each package has new bytes and a new version.
Keep the original version for resuming a saved plan or reproducing a prior run.

## Contributors

- [@exitliqllm](https://github.com/exitliqllm) added a test that guards
  against awarding Standard pair credit across passes and checks rejection
  of a missing side. [PR #10](https://github.com/MackanicTech/harnessary-bench/pull/10)
- [@alecmack](https://github.com/alecmack) documented contribution and review
  steps and updated the kit and CLI instructions for public signup.
  [PR #11](https://github.com/MackanicTech/harnessary-bench/pull/11)
  and [PR #17](https://github.com/MackanicTech/harnessary-bench/pull/17)
