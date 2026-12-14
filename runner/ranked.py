"""One measured pass for the graduated comparison protocols. Loopback only."""
import datetime as dt
import http.client
import json
from pathlib import Path
import time

import paired_engine as engine
from resource_paths import registry_text

OUTPUT = 8192
REASONING = 6144
PROFILES = ("server", "capped")
PUBLIC = {"upstream-aime": ["aime25"], "upstream-math500": ["minerva_math500"],
          "upstream-mmlu-pro": ["mmlu_pro"]}


def registry():
    data = engine.parse(registry_text("ranked-v2.json"))
    for item in data["tasks"]:
        if engine.digest(engine.encode(item["test"], True)) != item["datasetSha256"]:
            raise ValueError("Ranked dataset differs from its pinned digest")
    return data


def add_commands(commands):
    p = commands.add_parser("ranked", help="Plan a comparison or collect one local pass")
    sub = p.add_subparsers(dest="action", required=True)
    sub.add_parser("plan", help="Show case counts and budgets without contacting a model")
    p = sub.add_parser("run", help="Collect one complete pass, including two unscored warmups")
    p.add_argument("task")
    p.add_argument("--reasoning", choices=PROFILES, default="server",
                   help="Use capped only with a server configured for 6144 reasoning tokens and reporting usage")
    p.add_argument("--model", required=True)
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--output", type=Path, required=True)
    p = sub.add_parser("public-plan", help="Freeze full AIME 2025, MATH-500 and MMLU-Pro cells without inference")
    p.add_argument("--stack", type=Path, required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--output", type=Path, required=True)


def public_plan(args):
    import tempfile
    from benchmark_suite import compile_plan
    settings = {key: dict(tasks=tasks, variant="full", maxOutputTokens=OUTPUT,
                          concurrency=1, seed=0, timeoutSeconds=86400) for key, tasks in PUBLIC.items()}
    recipe = dict(id="local", stack=json.loads(args.stack.read_text(encoding="utf8")),
                  apiModel=args.model, endpoint=f"http://127.0.0.1:{args.port}/v1")
    config = dict(schemaVersion=1, selection=dict(benchmarkIds=list(PUBLIC)),
                  recipes=[recipe], settings=settings, repeats=1)
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "config.json"
        path.write_text(engine.encode(config), encoding="utf8")
        return compile_plan(path)


def check_usage(row, profile):
    usage = row.get("usage", [])
    if any(t.get("completionTokens", 0) > OUTPUT or
           t.get("reasoningTokens", 0) > t.get("completionTokens", OUTPUT) for t in usage):
        raise ValueError("Reported usage exceeds the requested completion budget")
    complete = len(usage) == row["requests"] and all("reasoningTokens" in t for t in usage)
    peak = max(t["reasoningTokens"] for t in usage) if complete else None
    if profile == "capped" and (peak is None or peak > REASONING):
        raise ValueError("Capped runs require reported reasoning usage within 6144 on every turn")
    return peak


def measure(args, test, case):
    row = dict(requests=0, flags=[], answerCorrect=False)
    route = None
    start = time.monotonic()
    try:
        if test["id"].startswith("dispatch-"):
            messages = [dict(role="user", content=test["instructions"] + "\n\n" + case["input"])]
            reason, reply = engine.request(args, test, messages, row)
            if reason == "length":
                status = "length_limit"
            elif reason != "stop" or reply.get("tool_calls"):
                status = "invalid_output"
            else:
                value = engine.decode_reply(reply.get("content"), row)
                status = engine.finish({"id": "dispatch"}, case, value, row, None)
                # Export only a possible stop sequence, never arbitrary model text.
                proposed = value.get("route")
                ids = {s["id"] for s in json.loads(case["input"])["stops"]}
                if isinstance(proposed, str) and len(proposed) == len(set(proposed)) and set(proposed) <= ids:
                    route = proposed
        else:
            sim = engine.Booking(case) if test["id"] == "reschedule" else None
            status = engine.live(args, test, case, row, sim)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError):
        status = "invalid_output"
    elapsed = round((time.monotonic() - start) * 1000, 2)
    if "turn_limit" in row["flags"]:
        status = "turn_limit"
    elif status == "invalid_output" and "markdown_fence" in row["flags"] and (
            row["answerCorrect"] or route is not None):
        status = "fenced"
    return [case["id"], status, row["answerCorrect"], elapsed, route, check_usage(row, args.reasoning)]


def collect(args, data):
    item = next((i for i in data["tasks"] if i["test"]["id"] == args.task), None)
    if not item:
        raise ValueError("Unknown ranked task. See ranked plan.")
    test = item["test"]
    args.max_tokens = OUTPUT
    try:
        for _ in range(2):
            warmup = {"requests": 0}
            engine.request(args, {}, [dict(role="user", content="Reply with OK.")], warmup)
            check_usage(warmup, args.reasoning)
        started = dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        rows = []
        for case in test["cases"]:
            result = measure(args, test, case)
            rows.append(result)
            print(f"{args.task} {len(rows)}/{len(test['cases'])} {result[1]}", flush=True)
    except (engine.ApiError, OSError, http.client.HTTPException) as exc:
        raise ValueError("Local server failed. No partial pass will be ranked.") from exc
    settings = dict(mode="loopback", temperature=0, maxTokensPerTurn=OUTPUT,
                    reasoningLimit=REASONING if args.reasoning == "capped" else None)
    source = dict(settings=settings, scorerSha256=data["scorerSha256"],
                  datasetSha256=item["datasetSha256"], promptSha256=item["promptSha256"])
    return dict(format="harnessary-ranked-v2", model=args.model, task=args.task,
                source=source, startedAt=started, rows=rows)


def execute(args):
    data = registry()
    if args.action == "plan":
        for item in data["tasks"]:
            test = item["test"]
            print(f"{test['id']:18} {len(test['cases'])} cases per pass  {test['title']}")
        print("Three passes per task, two warmups per pass. 8192 completion tokens per turn.")
        print("Reasoning: server default or separately configured and metered 6144-token cap.")
        print("ARC-Challenge full: arc-run --split ARC-Challenge --count 1172 --max-tokens 4096")
        print("Harder public tests: ranked public-plan --help (AIME 2025, MATH-500, MMLU-Pro)")
        return 0
    if not 1 <= args.port <= 65535 or not args.model.strip():
        raise ValueError("Specify a loopback port and model")
    if args.output.exists():
        raise ValueError("Choose a new output file for each pass or plan")
    result = public_plan(args) if args.action == "public-plan" else collect(args, data)
    with args.output.open("x", encoding="utf8") as out:
        out.write(engine.encode(result) + "\n")
    if args.action == "public-plan":
        for cell in result["cells"]:
            checks = cell["preflight"]
            print(cell["benchmarkId"], "ready" if checks["ready"] else checks["issues"])
    else:
        print(sum(r[1] == "passed" for r in result["rows"]), "strict passes. Keep all three reports for harnessary-combine.")
    return 0
