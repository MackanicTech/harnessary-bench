# Compare two local setups with Harnessary Bench 0.1.5

Start with one test on one computer. The helper in core 0.8.0 checks your
stack before inference, tracks six model loads, verifies each report and
combines the measurements locally. You need Node 22.12+ and Python 3.10+.
Use the matching source checkout, or the installed JavaScript core and Bench
runner. In a checkout, replace `harnessary-compare` with
`node bin/harnessary-compare.mjs` and `harnessary` with
`python runner/harnessary.py`. Only the **next** step sends local requests.

## Prepare two stack files

Replace MODEL_A and MODEL_B with your exact server IDs.

```sh
harnessary suite-init --api-model MODEL_A --output A.json
harnessary suite-init --api-model MODEL_B --output B.json
```

Edit both files. Set `execution` to `fully-local` if the entire model really runs
on your computer. Use the same host inventory in both, with a stable ID, OS,
CPU, RAM in MiB and GPU list. Give the model and engine that host ID. Keep
the model component ID `model`. Record revisions, quantization, engine build,
placement, context per slot, sampling, offload and draft settings where known.
Replace the starter's unidentified engine and remove its pending inventory
label. Omit personal identifiers and credentials.

For example, a CPU-only host entry might look like this. Use your actual
hardware. An empty GPU list does not establish that the computer has no GPU.

```json
{"id":"local","os":"Linux","cpu":"Example CPU","ramMiB":32768,"gpus":[]}
```

For a quantization test, keep the base model, system, engine and all unrelated
settings fixed. Set `engine.config.contextTokensPerSlot` to the actual per-slot
setting on the engine component. Allow room for the prompt in addition to
the output limit. Check the server yourself. The offline checker cannot inspect
a running model or establish eligibility for publication.

```sh
harnessary-compare check A.json MODEL_A
harnessary-compare check B.json MODEL_B
harnessary-compare init comparison coding A.json MODEL_A B.json MODEL_B
harnessary-compare status comparison
```

Choose a new directory. The saved plan freezes the stack snapshots, task IDs,
protocol sources, order, budget and Bench version. A coding comparison has
192 measured cases and 12 warmups. Use `overall` for code repair, booking
changes, evidence, inventory and medium routes, with 960 measured cases and
60 warmups in total. Individual ranked tasks include `dispatch-easy`,
`dispatch-medium` and `dispatch-hard`. Hard planning uses repeat-v3 and a
16,384-token limit. Other choices use repeat-v2 and 8,192. The optional
`--capped` flag on init requires metered reasoning limits configured on the
server, 12,288 on hard or 6,144 otherwise.

To include [memory](memory.md), add `--memory ram`, `--memory vram` or
`--memory unified` to check and init. Set the serving engine's `config.placement`
to `cpu`, `gpu` or `unified` respectively. Record the canonical upstream model
identifier in the model's `config.baseModelId`. Pass the current model server
PID using `--pid` on each next command.

## Run one load at a time

Load the indicated model freshly, start your server on loopback and confirm
the port. The next command measures every planned task for that one load.

```sh
harnessary-compare next comparison --loaded A --port 8080
harnessary-compare status comparison
```

Repeat for **A B / B A / A B** in order, beginning with the A above. Reload
even between consecutive appearances of the same setup. The alternating order
reduces bias but has one extra A start. Record the order and keep failures.
For the portable Python kit add `--kit PATH.pyz` to next. The JavaScript
helper is still required. Set PYTHON to the intended interpreter if needed.

After interruption, check status and continue the indicated load with the
same settings. Complete reports are checked and reused. Partial or invalid
reports fail closed. Keep the original directory for investigation. If the
process was forcibly terminated and left collecting.lock, verify the worker
has exited before removing only that lock. Do not discard a poor pass.

## Read the result and decide what to share

```sh
harnessary-compare finish comparison
harnessary-verify comparison/combined/A-coding.json --pretty
```

Strict requires both sides correct in the specified form. Answer quality
credits both correct answers through recognized formatting errors. A fenced
JSON object can be correct yet fail an automated parser. Completion counts
cases ending within the turn and token limits. Time is the median of three
per-pass mean client seconds per case including failures. Warmups are excluded.
The overall comparison averages the five tasks equally. A repeated pair is
still the same problem. Look at the spread before interpreting a small gap.

Open the combined files locally and review the stack, measurements and
retained evidence before sharing. Keep the plan, pass files and local logs
private. Memory summaries are separate. No account or upload is required.
