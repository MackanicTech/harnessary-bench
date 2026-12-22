"""Local v4 calibration only. The public ranked and repeat formats are unchanged."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace

if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import paired_engine as engine

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "registry/ranked-panel-v4-pilot.json"
VERSION = "harnessary-local-v4-pilot-1"
REFERENCE_MODEL = "local-fixture"
# Frozen from the Dec 21 v3 fixture. A subsequent revision of that independent
# experiment must not change this candidate or invalidate its observations.
V3 = dict(registrySha256="7643f933961de29403f996cfc0cb1a57d4f199743c541a9379c4fb93d11c1dba",
          cases=160, warmups=10, requests=176, bodyBytes=302668, maxBodyBytes=2316,
          referenceAnswerBytes=9746, maxCompletionTokens=1441792)


def panel():
    src = "import {panel} from './lib/ranked-v4/panel.mjs'; console.log(JSON.stringify(panel()))"
    raw = subprocess.check_output(["node", "--input-type=module", "-e", src], cwd=ROOT)
    return engine.parse(raw.decode("utf-8"))


def select(data, sample):
    for task in data["tasks"]:
        for case in task["cases"]:
            if not sample or case["pairId"] in task["pilot"]:
                yield task, case


def prompt(task, case):
    return task["instructions"] + "\n\n" + case["input"]


def advance(messages, step, value):
    if not engine.exact(value, step["call"]):
        return False
    messages.extend([dict(role="assistant", content=engine.encode(value)),
                     dict(role="user", content=engine.encode(step["result"]))])
    return True


def workload(data, sample=False):
    """Serialize the complete reference request bodies, including follow-ups."""
    sizes = []
    reply_bytes = 0
    for task, case in select(data, sample):
        messages = [dict(role="user", content=prompt(task, case))]
        for step in [*case.get("steps", []), None]:
            body = dict(model=REFERENCE_MODEL, messages=messages, temperature=0, max_tokens=data["limit"])
            sizes.append(len(engine.encode(body).encode("utf-8")))
            reply = case["answer"] if step is None else step["call"]
            reply_bytes += len(engine.encode(reply).encode("utf-8"))
            if step is not None:
                advance(messages, step, reply)
    return dict(cases=sum(1 for _ in select(data, sample)), requests=len(sizes),
                warmups=2*len(data["tasks"]),
                bodyBytes=sum(sizes), maxBodyBytes=max(sizes), referenceAnswerBytes=reply_bytes,
                maxCompletionTokens=data["limit"]*len(sizes))


def identity(data):
    sources = [Path(__file__), Path(engine.__file__)]
    budget = workload(data)
    if any(value > V3[key] for key, value in budget.items()):
        raise ValueError("Reference workload exceeds the December 21 v3 budget")
    return dict(format=VERSION, revision=data["revision"], panelSha256=engine.digest(engine.encode(data, True)),
                scorerSha256=engine.digest(engine.encode([f.read_text(encoding="utf-8") for f in sources])),
                previous=V3, full=budget, pilot=workload(data, True))


def turn(task, case, request):
    messages = [dict(role="user", content=prompt(task, case))]
    steps = case.get("steps", [])
    for index in range(len(steps)+1):
        reason, message = request(messages)
        if reason == "length":
            return "length_limit"
        if reason != "stop" or message.get("tool_calls"):
            return "invalid_output"
        try:
            decoded = engine.parse(message["content"])
        except (TypeError, ValueError, KeyError, RecursionError):
            return "invalid_output"
        if not isinstance(decoded, dict):
            return "invalid_output"
        if index == len(steps):
            return "passed" if engine.exact(decoded, case["answer"]) else "miss"
        if not advance(messages, steps[index], decoded):
            return "wrong_action"


def evaluate(data, sample, model, source, provider):
    rows = []
    for index, (test, case) in enumerate(select(data, sample), 1):
        row = dict(index=index, task=test["id"], case=case["id"], pair=case["pairId"],
                   scenario=case["scenario"], requests=0)
        request = provider(index, row, test, case)
        start = time.perf_counter()
        row["status"] = turn(test, case, request)
        if source == "loopback":
            row["ms"] = round((time.perf_counter()-start)*1000, 2)
        rows.append(row)
    return dict(format=VERSION, model=model, source=source, sample=sample, protocol=identity(data),
                scores=score(rows), rows=rows)


def score(rows):
    tasks = {}
    for row in rows:
        group = tasks.setdefault(row["task"], {})
        group.setdefault(row["pair"], []).append(row["status"])
    stats = {}
    for name, pairs in tasks.items():
        if any(len(pair)!=2 for pair in pairs.values()):
            raise ValueError("A pair is incomplete")
        complete = sum(pair == ["passed","passed"] for pair in pairs.values())
        stats[name] = dict(pairs=len(pairs), passed=complete,
                           cases=sum(pair.count("passed") for pair in pairs.values()),
                           strict=100*complete/len(pairs))
    return dict(strict=sum(t["strict"] for t in stats.values())/len(stats), tasks=stats,
                requests=sum(r["requests"] for r in rows),
                cases=sum(r["status"]=="passed" for r in rows), total=len(rows))


def replay(data, sample, model, inputs):
    count = sum(1 for _ in select(data, sample))
    if not isinstance(inputs, dict) or set(inputs)!={f"{i:02}" for i in range(1,count+1)}:
        raise ValueError("Expected exactly one transcript per selected case")

    def provide(index, row, *_):
        replies = inputs[f"{index:02}"]
        if not isinstance(replies, list) or not all(isinstance(s, str) for s in replies):
            raise ValueError("A transcript must be a list of strings")

        def reply(_history):
            pos = row["requests"]
            if pos >= len(replies):
                raise ValueError(f"Missing turn for case {index}")
            row["requests"] += 1
            return "stop", dict(content=replies[pos])
        return reply

    result = evaluate(data, sample, model, "transcript", provide)
    if any(len(inputs[f"{r['index']:02}"])!=r["requests"] for r in result["rows"]):
        raise ValueError("Unexpected extra turn")
    return result


def loopback(data, sample, model, port):
    if not 1 <= port <= 65535:
        raise ValueError("Invalid loopback port")
    args = SimpleNamespace(port=port, model=model, max_tokens=data["limit"])
    warmed = set()

    def provide(_index, row, task, _case):
        if task["id"] not in warmed:
            for _ in range(2):
                engine.request(args, {}, [dict(role="user", content="Reply with OK.")], dict(requests=0))
            warmed.add(task["id"])

        def reply(history):
            reason, obj = engine.request(args, {}, history, row)
            if any(u.get("completionTokens",0)>data["limit"] for u in row.get("usage", [])):
                raise ValueError("Server exceeded the requested completion budget")
            return reason, obj
        return reply
    return evaluate(data, sample, model, "loopback", provide)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    actions = ap.add_subparsers(dest="action", required=True)
    actions.add_parser("plan")
    export = actions.add_parser("prompts", help="Export blind first turns only")
    export.add_argument("--output", type=Path, required=True)
    grade = actions.add_parser("grade", help="Score private response transcripts offline")
    grade.add_argument("--responses", type=Path, required=True)
    run = actions.add_parser("run", help="Measure a single load using a running loopback server")
    run.add_argument("--port", type=int, required=True)
    for p in (run, grade):
        p.add_argument("--model", required=True)
        p.add_argument("--output", type=Path, required=True)
    for p in (run, grade, export):
        p.add_argument("--pilot", action="store_true", help="One pair per scenario, 40 cases")
    args = ap.parse_args()
    data = panel()
    meta = identity(data)
    if meta != engine.parse(MANIFEST.read_bytes()):
        raise ValueError("Candidate changed. Review it and freeze a new identity before measuring.")
    if args.action == "plan":
        print(json.dumps(meta, indent=2))
        return
    if args.output.exists():
        raise ValueError("Use a new output path")
    if args.action == "prompts":
        args.output.mkdir(parents=True)
        for i, (t, c) in enumerate(select(data, args.pilot), 1):
            (args.output / f"{i:02}.txt").write_bytes(prompt(t,c).encode("utf-8"))
        return
    if not args.model.strip():
        raise ValueError("Specify a model")
    if args.action == "grade":
        result = replay(data, args.pilot, args.model, engine.parse(args.responses.read_bytes()))
    else:
        result = loopback(data, args.pilot, args.model, args.port)
    with args.output.open("x", encoding="utf-8") as f:
        json.dump(result, f, indent=2)
        f.write("\n")
    print(engine.encode(result["scores"]))


if __name__ == "__main__":
    main()
