"""One measured pass for the graduated comparison protocols. Loopback only."""
import datetime as dt
import http.client
import json
from pathlib import Path
import time

import paired_engine as engine
import ranked_v2  # Frozen scorer for the unchanged comparisons.
from resource_paths import registry_text

HARD = "dispatch-hard"
OUTPUT = 16384
REASONING = 12288


def add_commands(commands):
    p = commands.add_parser("ranked", help="Plan a comparison or collect one local pass")
    sub = p.add_subparsers(dest="action", required=True)
    sub.add_parser("plan", help="Show case counts and budgets without contacting a model")
    p = sub.add_parser("run", help="Collect one complete pass, including two unscored warmups")
    p.add_argument("task")
    p.add_argument("--reasoning", choices=ranked_v2.PROFILES, default="server",
                   help="Capped requires metered reasoning and a configured server limit of 12288 for dispatch-hard or 6144 otherwise")
    p.add_argument("--model", required=True)
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--output", type=Path, required=True)
    p = sub.add_parser("public-plan", help="Freeze full AIME 2025, MATH-500 and MMLU-Pro cells without inference")
    p.add_argument("--stack", type=Path, required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--output", type=Path, required=True)


def check_usage(row, profile):
    usage = row.get("usage", [])
    if any(t.get("completionTokens", 0) > OUTPUT or
           t.get("reasoningTokens", 0) > t.get("completionTokens", OUTPUT) for t in usage):
        raise ValueError("Reported usage exceeds the requested completion budget")
    complete = len(usage) == row["requests"] and all("reasoningTokens" in t for t in usage)
    peak = max(t["reasoningTokens"] for t in usage) if complete else None
    if profile == "capped" and (peak is None or peak > REASONING):
        raise ValueError("Capped runs require reported reasoning usage within 12288 on every turn")
    return peak


def number(value, key):
    # Reserve -1 for absent, non-integer or out-of-range fields. Do not export arbitrary text.
    n = value.get(key, -1)
    return n if n is None or (type(n) is int and 0 <= n <= 1000000) else -1


def measure(args, test, case):
    row = dict(requests=0, flags=[], answerCorrect=False)
    route = totals = None
    start = time.monotonic()
    try:
        messages = [dict(role="user", content=test["instructions"] + "\n\n" + case["input"])]
        reason, reply = engine.request(args, test, messages, row)
        if reason == "length":
            status = "length_limit"
        elif reason != "stop" or reply.get("tool_calls"):
            status = "invalid_output"
        else:
            value = engine.decode_reply(reply.get("content"), row)
            status = engine.finish({"id": "dispatch"}, case, value, row, None)
            proposed = value.get("route")
            ids = {s["id"] for s in json.loads(case["input"])["stops"]}
            if isinstance(proposed, str) and len(proposed) == len(set(proposed)) and set(proposed) <= ids:
                route = proposed
                totals = [value.keys() == case["answer"].keys(),
                          number(value, "points"), number(value, "cost"), number(value, "finish")]
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError):
        status = "invalid_output"
    elapsed = round((time.monotonic() - start) * 1000, 2)
    if status == "invalid_output" and "markdown_fence" in row["flags"] and (
            row["answerCorrect"] or route is not None):
        status = "fenced"
    return [case["id"], status, row["answerCorrect"], elapsed, route, check_usage(row, args.reasoning), totals]


def collect_hard(args, data):
    protocol = engine.parse(registry_text("ranked-v3.json"))
    if protocol["task"] != args.task or protocol["output"] != OUTPUT or protocol["reasoning"] != REASONING:
        raise ValueError("Incorrect hard planning protocol")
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
    source = dict(settings=settings, scorerSha256=protocol["scorerSha256"],
                  datasetSha256=item["datasetSha256"], promptSha256=item["promptSha256"])
    return dict(format="harnessary-ranked-v3", model=args.model, task=args.task,
                source=source, startedAt=started, rows=rows)


def execute(args):
    if args.action != "plan" and (args.action != "run" or args.task != HARD):
        return ranked_v2.execute(args)
    data = ranked_v2.registry()
    if args.action == "plan":
        for item in data["tasks"]:
            test = item["test"]
            output = OUTPUT if test["id"] == HARD else ranked_v2.OUTPUT
            print(f"{test['id']:18} {len(test['cases'])} cases per pass  {output} tokens  {test['title']}")
        print("Three passes per task, two warmups per pass. Token ceilings apply per turn.")
        print("Reasoning: server default or separately configured and metered cap (12288 hard, 6144 otherwise).")
        print("ARC-Challenge full: arc-run --split ARC-Challenge --count 1172 --max-tokens 4096")
        print("Harder public tests: ranked public-plan --help (AIME 2025, MATH-500, MMLU-Pro)")
        return 0
    if not 1 <= args.port <= 65535 or not args.model.strip():
        raise ValueError("Specify a loopback port and model")
    if args.output.exists():
        raise ValueError("Choose a new output file for each pass or plan")
    result = collect_hard(args, data)
    with args.output.open("x", encoding="utf8") as out:
        out.write(engine.encode(result) + "\n")
    print(sum(r[1] == "passed" for r in result["rows"]), "strict passes. Keep all three reports for harnessary-combine.")
    return 0
