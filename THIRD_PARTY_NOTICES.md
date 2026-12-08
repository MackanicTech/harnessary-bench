# Third-party material and upstream projects

The root [Apache-2.0 license](LICENSE) applies to original Harnessary code and
documentation, except where a file identifies another license. It does not
relicense third-party datasets, models, evaluator code, or uploaded results.

## Included ARC-derived data: CC-BY-SA-4.0

| Item | Attribution and terms |
| --- | --- |
| File | `registry/arc-ground-truth-v1.json`, including copies inside distributions |
| Source | [AllenAI AI2 ARC dataset](https://huggingface.co/datasets/allenai/ai2_arc) |
| Pinned revision | `210d026faf9955653af8916fad021475a3f00453` |
| Original authors | Peter Clark and colleagues, [*Think you have Solved Question Answering? Try ARC, the AI2 Reasoning Challenge* (2018)](https://arxiv.org/abs/1803.05457) |
| License | [Creative Commons Attribution-ShareAlike 4.0 International](https://creativecommons.org/licenses/by-sa/4.0/), [legal code](https://creativecommons.org/licenses/by-sa/4.0/legalcode.en) |
| Harnessary changes | Normalized correct-answer indices and choice counts in pinned Parquet row order, plus source hashes and provenance metadata |
| Excluded material | The derived file does not contain ARC question text or answer-choice text. Full datasets are obtained separately under their applicable terms. |

Retain this attribution and the file's license/source metadata when redistributing
the derived data. Adaptations of the covered data remain subject to the
share-alike terms. The data exception does not change the license of independent
Harnessary program code. [License reference](LICENSES/CC-BY-SA-4.0.md).

`registry/arc-v1.json` records the input dataset's license and source as protocol
metadata. Do not interpret that field as a license grant for the full dataset.

## Original fixtures

Harnessary's chat/tool smoke fixtures, bounded application-workload fixtures,
arithmetic reference tasks, and verifier examples are project examples. They
are intentionally small and public. They are not copies of a complete upstream
benchmark and are not evidence of a model's general capability.

## Optional evaluators and external data

The toolkit integrates with separately installed upstream projects. The
public source distribution does not include their model weights, complete
datasets, generated solutions, hosted credentials, or runtime environments.
Installing or using an adapter does not grant data access or redistribution
rights. Review the upstream project's license, dataset terms, access conditions,
and required citation at the exact version used.

| Integration | Primary upstream source |
| --- | --- |
| lm-evaluation-harness | [EleutherAI](https://github.com/EleutherAI/lm-evaluation-harness) |
| IFBench | [AllenAI](https://github.com/allenai/IFBench) |
| EvalPlus | [EvalPlus](https://github.com/evalplus/evalplus) |
| LiveCodeBench | [LiveCodeBench](https://github.com/LiveCodeBench/LiveCodeBench) |
| BFCL | [Berkeley Function Calling Leaderboard](https://github.com/ShishirPatil/gorilla/tree/main/berkeley-function-call-leaderboard) |
| Harbor | [Harbor framework](https://github.com/harbor-framework/harbor) |
| tau2-bench | [Sierra Research](https://github.com/sierra-research/tau2-bench) |
| Inspect AI / Inspect Evals import and reference support | [Inspect AI](https://github.com/UKGovernmentBEIS/inspect_ai), [Inspect Evals](https://github.com/UKGovernmentBEIS/inspect_evals) |
| llama.cpp performance import / reference configuration | [llama.cpp](https://github.com/ggml-org/llama.cpp) |

The exact adapter requirements and distinctions between native evaluations,
diagnostic subsets, conversions, and scoring-only paths are in
[the upstream integration guide](docs/benchmark-upstream.md) and the versioned
registries. Dataset and model references in configuration files do not mean
those assets are bundled or endorsed.

If a future change vendors third-party source or material, include its license,
required notices, source/version, and modifications before merging it. Do not
replace a third-party license with the repository's default license.
