# Ranked v4 on one RTX 5090

[Interactive standings](https://harnessary.com/) ·
[Full results](https://harnessary.com/research/ranked-v4-rtx-5090) ·
[Aggregate JSON](ranked-v4-rtx-5090.json) ·
[CSV](https://harnessary.com/data/ranked-v4-rtx-5090.csv) ·
[Run the panel](ranked-v4-pilot.md#run-the-current-panel)

These measurements used [v4-pilot-4](../registry/ranked-panel-v4-pilot-r4.json)
on 21–22 December 2026. Each task contributes 16 pairs. The two cases in
a pair differ in one fact that changes the correct answer. A pair earns
one point only when both cases pass. Strict accuracy is correct pairs
divided by 80. The individual case count also credits a correct answer
when the other case failed.

## First pass at temperature 0

| Setup | Pairs | Strict | Cases | Client time | Output tok/s | Correct pairs/min |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Glimmer 1.5 | 52/80 | 65% | 123/160 | 40m 08s | 302.7 | 1.30 |
| NemoChonk High | 36/80 | 45% | 95/160 | 1h 04m 43s | 190.4 | 0.56 |
| Qwen4 | 6/80 | 7.5% | 25/160 | 30m 44s | 514.4 | 0.20 |

Glimmer solved the most pairs per minute. Qwen4 finished in the least
time. On 74 cases Qwen4 used the entire output budget on reasoning.

## Follow-ups at temperature 1.0

| Setup | Pairs | Strict | Cases | Client time | Output tok/s | Correct pairs/min |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Glimmer 1.5 | 57/80 | 71.25% | 133/160 | 48m 32s | 252.7 | 1.17 |
| NemoChonk Max | 42/80 | 52.5% | 111/160 | 1h 45m 56s | 173.2 | 0.40 |
| NemoChonk High | 37/80 | 46.25% | 98/160 | 59m 30s | 208.2 | 0.62 |

NemoChonk Max gained 14 pairs and lost nine against High at the same
temperature. The net gain came from coding. Together the remaining four
tasks stayed at 27/64. Client time rose by 46m 26s. The weights stayed
the same while reasoning effort, KV cache precision and answer reserve
changed together. One pass per configuration cannot isolate any one
setting or establish that the gain will repeat.

## Correct pairs by task

Each cell is out of 16. T is the request temperature.

| Setup | T | Coding | Scheduling | Evidence | Inventory | Dispatch |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Glimmer 1.5 | 0 | 14 | 5 | 15 | 6 | 12 |
| NemoChonk High | 0 | 11 | 8 | 3 | 11 | 3 |
| Qwen4 | 0 | 1 | 2 | 0 | 3 | 0 |
| Glimmer 1.5 | 1 | 16 | 9 | 14 | 10 | 8 |
| NemoChonk Max | 1 | 15 | 9 | 4 | 9 | 5 |
| NemoChonk High | 1 | 10 | 10 | 4 | 10 | 3 |

## Output limits and resources

| Setup | T | Cutoffs | Invalid | Wrong lookup | Startup (s) | Peak VRAM (GiB) | Peak RAM (GiB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Glimmer 1.5 | 0 | 18 | 0 | 0 | 5.7 | 24.10 | 47.42 |
| NemoChonk High | 0 | 0 | 0 | 1 | 20.8 | 30.76 | 57.44 |
| Qwen4 | 0 | 74 | 24 | 3 | 20.5 | 25.97 | 50.25 |
| Glimmer 1.5 | 1 | 17 | 0 | 0 | 16.1 | 24.07 | 42.09 |
| NemoChonk Max | 1 | 0 | 0 | 0 | 16.7 | 30.83 | 59.52 |
| NemoChonk High | 1 | 0 | 0 | 0 | 19.8 | 30.58 | 52.31 |

Cutoffs count cases where the server reported the full output limit.
Invalid responses include malformed JSON and unexpected completion types.
A wrong lookup failed the required first action. At temperature 1.0,
Basalt ended reasoning to preserve answer space on 67 of 176 calls for
High and 92 of 176 for Max. Both configurations finished all replies.

Client time covers ten warmups, panel construction, requests and grading.
Correct pairs per minute uses client time. Total time in the JSON also
includes server startup and shutdown. Output tok/s divides the server's
completion tokens, including reasoning, by summed HTTP time for scored
requests. This includes prompt processing and follow-ups. The servers
use different tokenizers. Memory covers the whole machine, including WSL
and other applications, sampled about once per second from launch through
shutdown. Short peaks can be missed.

## Comparison design

We used a single RTX 5090, a Ryzen 7 9700X and 64 GB of RAM on Windows 11.
Each pass used a fresh server, one request at a time, a 32,768-token
context and 8,192 output tokens per turn including reasoning. No scored
requests were retried. Scheduling and inventory use JSON in text messages.

We selected the top two models using only the first full pass at zero.
Two extra Glimmer loads at zero repeated all 160 case verdicts and are
excluded from the standings. Each selected model ran once more with
temperature set to 1.0 on every outgoing chat request, including warmups.
Other sampling controls kept their server defaults. NemoChonk Max was a
separate follow-up at 1.0. Qwen4 had no temperature 1.0 pass.

- **Muse Glimmer 1.5 30B** used Muse Inference 0.1.0rc7 in Ubuntu WSL 2,
  NVFP4 weights, DFlash2 with 15 draft tokens and xhigh reasoning.
- **NemoChonk Nano 95B-A7B Preview** used native Windows Basalt 0.9.0
  build `7111a3fad7a5`, MXFP4 + MXFP8 weights and four-token MTP verification.
  High used INT8 KV and reserved 2,048 tokens for the answer. Max used
  FP8 KV and reserved 256.
- **Qwen4-35B-A3B** used NInfer `dc60e8e9` in Ubuntu WSL 2, NVFP4 + FP8,
  an NF4 host n-gram table, FP8 KV, FP32 linear state and DFlash2 with
  seven draft tokens.

The measured [source revision](https://github.com/MackanicTech/harnessary-bench/tree/3cd026ad3d84edc0c1dfd5880182dd54d6e2e04e)
and the [manifest](../registry/ranked-panel-v4-pilot-r4.json) identify
the panel and scorer. The public data contains aggregate measurements.
It supports checking the arithmetic. Independent regrading would need
the private model replies. Keep these pilot results separate from Ranked v2.
