# Harnessary portable test kit

The base public kit is a Python 3.10+ zip application with no third-party runtime dependency.
Its starter commands run `runner/chat_smoke.py` and `runner/tool_smoke.py`
against an **already-running loopback OpenAI-compatible endpoint**. It does not
install a model, start a server, discover models, log in, or upload anything.

Version 2 also provides the [full benchmark suite](benchmark-suite.md): 33
selectable performance, workload and upstream integrations, recipe comparisons,
frozen execution plans, estimates and outcome reports. Native suite tests use
the standard library. Optional upstream integrations require their declared
pinned packages, data and environments and can run subprocesses or configured
containers. Their network, process and artifact behavior is described separately
in the suite guide and [upstream integration reference](benchmark-upstream.md).
Version 3 adds the [standalone supervised workflow](standalone-bench.md),
including depth presets, preparation, durable recovery, live monitoring and a
local dashboard. Use `run --preset standard` for that workflow. The smoke-command
instructions and limits below apply only to `start --suite`, `run --suite` and
`--plan --suite`; standalone and legacy `suite-*` adapters have separate execution
disclosures and can start evaluator subprocesses.

## Start here

Harnessary Bench 0.1.0 adds [paired diagnostics](paired-tests.md). Use
`python3 harnessary-test-kit.pyz paired plan` to inspect the reference set
offline. The paired runner uses separate settings from the starter below. It
can discover a model on loopback when you explicitly run a live task.

Download `harnessary-test-kit.pyz` from <https://harnessary.com/test>. Compare its
SHA-256 to the pinned release manifest or the downloaded instructions before
running it. Run commands from the folder containing the downloaded file.

On macOS/Linux:

```sh
python3 harnessary-test-kit.pyz start --suite chat
```

On Windows, in PowerShell:

```powershell
py -3 harnessary-test-kit.pyz start --suite chat
```

Choose `--suite tools` for the six-task tool-use smoke check, or `--suite both`
to save both suite results in one JSON array. No arguments also starts the chat
wizard. The wizard asks for the endpoint and exact API model ID. Optional model
and engine names/revisions visibly default to `unknown`; choose to add them if
you know them. Inference placement also defaults to `unknown`. A localhost endpoint
may forward to another computer; choose `local` only when inference actually
runs on this computer. Only the runner OS is observed; CPU, RAM and accelerators
are uncollected. No shell or hardware probe is executed.

The wizard displays a concise summary, file destinations and network limits,
then asks you to type `RUN`. Type `PLAN` to inspect every request payload and
return to the confirmation prompt. Any other answer cancels without sending
requests or creating result files. It creates a new timestamped directory:

```text
harnessary-results-YYYYMMDD-HHMMSS-<random>/
  result.json
  report.md
```

## Share a result for review (optional)

Local tests, verification and preview work without an account. The kit
does not upload your results.

1. Read both files. On the [submission page](https://harnessary.com/submit#sub-prepare),
   select **Choose JSON file** and open `result.json`, or select **Paste JSON**.
   The preview stays in your browser.
2. [Create an account](https://harnessary.com/sign-up) and verify your email,
   or sign in. You can skip the invitation instructions in older reports.
3. Check the preview for private information. **Validate with Harnessary**
   sends the result to the service for checks without submitting it for review.
4. If you agree to the publication terms, give consent and select
   **Submit my result**. Harnessary reviews the score before publication.

## Inspect before running

```sh
python3 harnessary-test-kit.pyz --help
python3 harnessary-test-kit.pyz --plan --suite both
```

`--plan` is offline and needs no model ID. It prints placeholders for undeclared
metadata and the optional tool continuation. The public audit page lists the
actual prompts, expected answers, tool definition, fixture records and source.
The immutable release manifest pins the exact source set and bundled files.

To copy an existing result without making model requests:

```sh
python3 harnessary-test-kit.pyz --print-json "harnessary-results-.../result.json"
```

Windows uses `py -3` in place of `python3`. This command parses JSON as data; it
does not execute the selected file. Raw model answers may contain private text,
so review the result before copying or uploading it.

## Explicit automation

This illustrative command requires a real endpoint/model ID substituted by you:

```sh
python3 harnessary-test-kit.pyz run --suite chat \
  --endpoint http://127.0.0.1:8000/v1 --api-model YOUR_MODEL_ID \
  --model-revision unknown --engine-name unknown --engine-revision unknown \
  --placement unknown --output-dir my-new-result --confirm-run
```

No request is sent without `--confirm-run` in `run` mode. The output directory
must not exist. Optional `--model-name`, `--repeats` (1–5), `--max-tokens`
(1–4096), and `--timeout` (1–300 seconds) have explicit bounds. Defaults are one
repeat, 128 requested tokens per model response, and a 30-second socket-operation
timeout. A timeout is not a hard total-duration bound; a slow response can keep
individual socket operations alive. An endpoint can ignore the requested token
limit or continue computing after the client stops. Ctrl+C cancels the client.

If your existing server requires authentication, the adapters optionally read
`HARNESSARY_MODEL_API_KEY` from the process environment. Do not put a key in a
shared command, endpoint URL, model name, result, or public page. The kit does not
read credential files. It does not display or serialize the configured request
credential; it refuses to save a result if an endpoint echoes that exact value.
This exact-value guard cannot recognize other sensitive content in model answers.

## What the starter commands execute and record

- Chat: 12 fixed public prompts per repeat, one POST each to `/v1/chat/completions`.
- Tools: 6 fixed public prompts per repeat, one first POST each and at most one
  follow-up POST after a valid `lookup_record` call. The only tool action is a
  bundled dictionary lookup. Invalid tools/arguments stop that task. The model
  cannot select a command, file, code, or extra network operation.
- Requests run sequentially, with temperature 0, no streaming, no retries,
  no redirects and no environment proxy use. No `/models` request is made.
- Each response body is limited to 256 KiB. Retained answers are at most 512
  characters. Usage is retained only when reported as valid nonnegative integers.
- Scores use exact expected answers after trimming ASCII space/tab/CR/LF. Every
  attempted task, including errors, is in the denominator. Tool success also
  requires the correct record ID. Timings are client wall time, not GPU timings.
- The normalized JSON contains declared stack identity, observed runner OS,
  constraints, answers/statuses, timing, endpoint-reported usage, suite digests,
  and the actual running zipapp/source-set hashes. It contains no invented
  hardware, model revision, token count, measured VRAM, or verified-run claim.
- The toolkit makes no request to Harnessary. The endpoint itself is outside the
  kit's control and may log requests or forward them to a provider.

This deliberately small smoke check is useful for confirming a response path or
bounded tool loop. Its public answers and small task set are not a broad quality
evaluation or a reliable hardware comparison. Hashes identify bytes, not proof
of execution, authorship, authenticity, or independent verification.

## Build from the public source and check the release

```sh
python3 scripts/build-test-kit.py
python3 scripts/build-test-kit.py --check
python3 tests/benchmark_suite_kit.py
python3 tests/benchmark_suite_wheel.py
```

The standalone builder writes its output under `dist/release/`, including
`public/test-kit/harnessary-test-kit.pyz`, source snapshots, and
`test-kit-catalog.json`. The hosted application consumes these reviewed release
artifacts; building the kit does not require the website or its credentials.

The builder uses sorted, uncompressed ZIP entries, a fixed timestamp, fixed
permissions, and canonical source manifests. It reads only checked-in source,
not a Git revision, wall clock, installed packages, or a network resource.
`--check` compares every active generated artifact with rebuilt bytes and checks
retained immutable releases. Source set IDs cover the path, archive path, SHA-256
and byte count of the source files. Generated `kit-info.json` records that source
set and is itself pinned by the release manifest; it is excluded from the
source-set digest to avoid a self-reference. The archive hash covers every entry.

The active aliases can advance. Content-addressed bundles, source downloads and
release manifests are retained so a previous result's exact code stays auditable.
The public repository and the site's audit page expose the source. See
[releases and provenance](releases.md) for version identities and
[third-party notices](../THIRD_PARTY_NOTICES.md) for the ARC data exception.
The Python kit does not bundle the Node.js verifier; use the public
[offline verifier](verification.md) for the full deterministic checks.
