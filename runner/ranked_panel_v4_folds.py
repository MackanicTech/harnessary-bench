"""Local v4 candidates with disjoint samples of one pair per task and scenario."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import ranked_panel_v4 as base

REVISIONS = (2, 3, 4)
FOLDS = range(1, 5)


def panel(revision):
    if revision not in REVISIONS:
        raise ValueError("Unsupported revision")
    src = f"import {{panel}} from './lib/ranked-v4/r{revision}/panel.mjs'; console.log(JSON.stringify(panel()))"
    raw = subprocess.check_output(["node", "--input-type=module", "-e", src], cwd=base.ROOT)
    data = base.engine.parse(raw.decode("utf-8"))
    if data["revision"] != f"v4-pilot-{revision}":
        raise ValueError("Unexpected panel revision")
    return data


def view(data, fold):
    # Adapt the frozen first runner's single pilot selector without changing its scoring.
    return dict(data, tasks=[dict(t, pilot=t["samples"][fold-1]) for t in data["tasks"]])


def identity(data):
    meta = base.identity(view(data, 1))
    del meta["pilot"]
    meta.update(format="harnessary-local-" + data["revision"],
                panelSha256=base.engine.digest(base.engine.encode(data, True)),
                adapterSha256=base.engine.digest(Path(__file__).read_text(encoding="utf-8")),
                folds=[base.workload(view(data, i), True) for i in FOLDS])
    return meta


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--revision", type=int, choices=REVISIONS, required=True)
    actions = ap.add_subparsers(dest="action", required=True)
    actions.add_parser("plan")
    export = actions.add_parser("prompts", help="Export blind first turns only")
    grade = actions.add_parser("grade", help="Score private transcripts offline")
    grade.add_argument("--responses", type=Path, required=True)
    run = actions.add_parser("run", help="Measure one load on a running loopback server")
    run.add_argument("--port", type=int, required=True)
    for p in (run, grade):
        p.add_argument("--model", required=True)
    for p in (run, grade, export):
        p.add_argument("--fold", type=int, choices=FOLDS, help="40 cases, omit for all 160")
        p.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()
    data = panel(args.revision)
    meta = identity(data)
    manifest = base.ROOT / f"registry/ranked-panel-v4-pilot-r{args.revision}.json"
    if meta != base.engine.parse(manifest.read_bytes()):
        raise ValueError("Candidate changed. Review and freeze a new identity before measuring.")
    if args.action == "plan":
        print(json.dumps(meta, indent=2))
        return
    if args.output.exists():
        raise ValueError("Use a new output path")
    selected, sample = view(data, args.fold or 1), args.fold is not None
    if args.action == "prompts":
        args.output.mkdir(parents=True)
        for i, (task, case) in enumerate(base.select(selected, sample), 1):
            (args.output / f"{i:02}.txt").write_bytes(base.prompt(task, case).encode("utf-8"))
        return
    if not args.model.strip():
        raise ValueError("Specify a model")
    if args.action == "grade":
        inputs = base.engine.parse(args.responses.read_bytes())
        result = base.replay(selected, sample, args.model, inputs)
    else:
        result = base.loopback(selected, sample, args.model, args.port)
    result.update(format=meta["format"], protocol=meta, fold=args.fold)
    with args.output.open("x", encoding="utf-8") as f:
        json.dump(result, f, indent=2)
        f.write("\n")
    print(base.engine.encode(result["scores"]))


if __name__ == "__main__":
    main()
