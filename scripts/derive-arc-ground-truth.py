"""Reproduce the licensed ARC answer-index derivative from explicit local inputs.

No downloads or model requests occur. Input bytes must match registry/arc-v1.json.
Install the optional harnessary[arc] dependencies before invoking this script.
The output is a CC-BY-SA-4.0 derivative, not Apache-licensed benchmark data.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runner"))
from arc_eval import SPEC, dataset, ground_truth


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--easy", type=Path, required=True, help="Pinned ARC-Easy test Parquet")
    parser.add_argument("--challenge", type=Path, required=True, help="Pinned ARC-Challenge test Parquet")
    parser.add_argument("--output", type=Path, required=True, help="New JSON output; never overwritten")
    args = parser.parse_args()
    derived = {
        "revision": SPEC["revision"],
        "source": "https://huggingface.co/datasets/allenai/ai2_arc",
        "license": "CC-BY-SA-4.0",
        "attribution": "Peter Clark et al., Think you have Solved Question Answering? Try ARC, the AI2 Reasoning Challenge (2018); normalized answer index and choice count in pinned Parquet row order, derived by Harnessary. No questions included.",
        "splits": {},
        "derivationSource": "https://github.com/MackanicTech/harnessary-bench/blob/main/scripts/derive-arc-ground-truth.py",
    }
    try:
        for split, path in (("ARC-Easy", args.easy), ("ARC-Challenge", args.challenge)):
            derived["splits"][split] = {"sha256": SPEC["splits"][split]["sha256"],
                                        **ground_truth(dataset(path, split))}
        with args.output.open("x", encoding="utf-8") as file:
            json.dump(derived, file, indent=2)
            file.write("\n")
    except (OSError, ValueError) as exc:
        parser.exit(1, "ARC derivation failed: " + str(exc) + "\n")
    print("Wrote licensed answer-index derivative:", args.output)


if __name__ == "__main__":
    main()
