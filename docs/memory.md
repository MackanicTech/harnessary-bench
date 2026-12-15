# Memory comparisons

Use one fully local, single-process model server, one request at a time and a fixed
context capacity. Load the model first. Use the PID of the server doing inference.
A launcher, remote endpoint, split model, child workers or CPU/GPU offload will
give misleading results. Verify that the server is resident without swapping and
that the model, PID, load flags and context match the declared stack. The wrapper
does not discover the server or change its settings.

If known, declare the serving engine's active per-slot context as an integer in
`engine.config.contextTokensPerSlot` on the engine component. The combiner
checks it against `--context-tokens` on all three passes. The model's maximum
supported context may be higher. An omitted engine value preserves compatibility
with earlier manifests and leaves the context as an operator declaration.

For comparison across models, set `config.baseModelId` on the model component
to the original upstream model ID, shared by its quantizations. Record
`config.placement` on the serving engine as `cpu`, `gpu` or `unified`. The
combiner rejects a declared placement inconsistent with the method, including
partial offload, disk streaming and swapping. Those require separate studies.
These are operator declarations. Earlier files may omit these fields.

## Collect one task

Use the [three-pass order and warmups](release-0.1.2.md). Replace PID, MODEL and
PORT. After each fresh load repeat with the current PID and a new output name.
The sampler writes pass1.json.memory.json beside the unchanged pass.

```sh
python runner/harnessary.py memory --kind ram --pid PID --context-tokens 16384 paired run --task coding --depth standard --port PORT --model MODEL --report pass1.json
```

For a ranked comparison, replace everything from `paired run` onward with
`ranked run coding --port PORT --model MODEL --output pass1.json`. Follow the
[ranked protocol](release-0.1.4.md). Avoid mixing generations and reasoning
budgets. For the installed CLI replace `python runner/harnessary.py` with
`harnessary`. The portable kit also accepts the memory command.

Use the same checkout's combiner with a stack file that declares the local host,
model including its API ID, engine and exact quantization. Keep each raw report
byte-for-byte unchanged. The optional flag checks its companion against SHA-256.

```sh
node bin/harnessary-combine.mjs --memory coding stack.json coding.json pass1.json pass2.json pass3.json
node bin/harnessary-verify.mjs coding.json
```

Open **coding.json.memory.json** under Results → By memory. The combined memory
file contains run, protocol and stack digests, model, engine, quantization, task,
test conditions, score, time and each pass's sampled peak and sample count.
The PID and raw replies are excluded. Nothing is uploaded. Inspect labels before
sharing. The verifier checks the combined score evidence. It cannot attest to
a server PID, the measured peaks, declared execution mode or context.

Repeat for evidence, reschedule, inventory and dispatch for an overall score.
Ranked runs use dispatch-medium instead of dispatch. Single tests can be
compared separately. Load multiple combined files together in the browser.

## Sampling protocol v1

The operator selects one mode. All values are for the specified process.
The methods stay separate even when both report system RAM.

| Mode | Platform and signal |
| --- | --- |
| ram | CPU only. Linux resident pages from /proc/PID/statm or Windows working set via GetProcessMemoryInfo |
| vram | Full GPU inference on one NVIDIA device. Per-process used GPU memory from nvidia-smi. Unavailable readings, including WDDM without per-process reporting, fail the measurement |
| unified | Apple silicon with native arm64 Python. Darwin proc_pid_rusage physical footprint |

The first sample precedes the command, including any built-in warmups. A
background sampler waits 250 ms between reads. One final read follows the
pass. An invalid or missing read fails collection, never substitutes zero.
This does not include cold loading, other processes, or guaranteed full-context
occupancy. Sampling can miss spikes. Physical footprint and resident memory
can omit some mapped or shared allocations. This is observed usage only.

The frontier uses the maximum rounded-up MiB across all qualifying passes and
tests. It ranks by pair success, with equal weight for each of the five tasks
in an overall score. A setup is dominated if another scores at least as well
with at most that peak and strictly improves at least one dimension. Exact ties
are retained. The time metric remains the existing per-case metric.

The memory-pass-v1 and memory-v1 companion formats are independent of the
scorer. Existing run IDs, scoring code, protocol identities, uploads and
unwrapped commands are unchanged.
