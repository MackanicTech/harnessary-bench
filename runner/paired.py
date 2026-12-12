"""Local, unranked paired diagnostics. Only bundled reference data enters the runner."""
from __future__ import annotations

from collections import Counter, defaultdict
from functools import lru_cache
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import paired_engine as engine
from resource_paths import registry_text

SIZES = {"quick": 8, "standard": 32, "extended": 96}
TASKS = ("dispatch", "inventory", "reschedule", "evidence", "coding")
FORMAT = "harnessary-local-challenge-v3"
LIMIT = 4 * 1024 * 1024


def add_commands(commands):
    root = commands.add_parser("paired", help="Test whether one changed fact changes the answer")
    actions = root.add_subparsers(dest="action", required=True)
    p = actions.add_parser("list", help="Show five paired diagnostics, offline")
    p.add_argument("--json", action="store_true")
    for name, label in (("plan", "Inspect coverage and hashes without contacting a model"),
                        ("run", "Run on loopback or grade an offline JSONL file"),
                        ("export", "Write reference prompts, answers or a self-contained Python test")):
        p = actions.add_parser(name, help=label)
        p.add_argument("--task", action="append", choices=TASKS, help="Repeat to select multiple tasks. Default is all five")
        p.add_argument("--depth", choices=SIZES, default="quick")
        if name == "export":
            p.add_argument("--format", choices=("prompts", "answers", "simulator", "python"), default="prompts")
            p.add_argument("--output", required=True, type=Path, help="New local file")
            continue
        p.add_argument("--repeats", type=int, default=1, choices=range(1, 6))
        p.add_argument("--max-tokens", type=int, help="Output budget per turn, default 4096")
        if name == "plan":
            p.add_argument("--offline", action="store_true", help="Plan a saved-answer evaluation")
            p.add_argument("--json", action="store_true")
        else:
            p.add_argument("--model", help="Use this local model ID instead of listing /v1/models")
            p.add_argument("--port", type=int, help="Loopback port, default 11434")
            p.add_argument("--answers", type=Path, help="Score a JSONL file instead of calling a model")
            p.add_argument("--label", help="Configuration name in the local report")
            p.add_argument("--report", type=Path, help="New JSON file, default timestamped in this directory")
    p = actions.add_parser("compare", help="Compare two complete, matching reference runs offline")
    p.add_argument("first", type=Path)
    p.add_argument("second", type=Path)
    p.add_argument("--json", action="store_true")


def select(ids, depth):
    selected = ids or TASKS
    if len(set(selected)) != len(selected):
        raise ValueError("Choose each paired task once")
    registry = engine.parse(registry_text("paired-v3.json"))
    if registry["protocol"] != 3 or tuple(t["id"] for t in registry["tasks"]) != TASKS:
        raise ValueError("Unexpected paired registry")
    result = []
    for task in registry["tasks"]:
        if task["id"] not in selected:
            continue
        schedule = task.pop("schedule")
        cases = task.pop("cases")
        variant = task.pop("variant")
        if depth != "extended":
            by_id = {c["id"]: c for c in cases}
            cases = [by_id[key] for key in schedule[depth]]
        groups = Counter(c["pairId"] for c in cases)
        if (len(cases) != SIZES[depth] or len({c["id"] for c in cases}) != len(cases)
                or set(groups.values()) != {2} or variant != "reference"):
            raise ValueError("Incomplete paired registry")
        result.append(dict(task, depth=depth, variant=variant, cases=cases))
    return result


@lru_cache(maxsize=1)
def template():
    # Source loaders work in a checkout, an installed wheel and inside the zipapp.
    source = engine.__loader__.get_source(engine.__name__).replace("\r\n", "\n")
    if source.count('SETS = json.loads("[]")') != 1:
        raise ValueError("Unexpected embedded scorer")
    return source


def script(tasks):
    # Only task records selected from our fixed registry. Neither report nor
    # response files are used to construct Python code.
    return template().replace('SETS = json.loads("[]")', "SETS = json.loads(" + engine.encode(engine.encode(tasks)) + ")")


def prompts(task):
    for case in task["cases"]:
        row = dict(id=case["id"], instructions=task["instructions"], input=case["input"])
        if "tools" in task:
            row["tools"] = task["tools"]
        yield engine.encode(row) + "\n"


def fingerprints(task, settings):
    code = "\n".join(line for line in template().split("\n") if not line.startswith("SETS = "))
    hashes = dict(promptSha256=engine.digest("".join(prompts(task))),
                  datasetSha256=engine.digest(engine.encode(task, True)), scorerSha256=engine.digest(code))
    hashes["protocolSha256"] = engine.digest(engine.encode(dict(hashes=hashes, settings=settings), True))
    return hashes


def conditions(offline, repeats, tokens):
    if type(repeats) is not int or not 1 <= repeats <= 5:
        raise ValueError("Choose one to five repeats")
    if offline:
        if repeats != 1 or tokens is not None:
            raise ValueError("Token limits and repeats apply only to live runs")
        return dict(mode="offline", repeats=1)
    tokens = 4096 if tokens is None else tokens
    if type(tokens) is not int or not 1 <= tokens <= 32768:
        raise ValueError("Use a token limit between 1 and 32768")
    return dict(mode="loopback", repeats=repeats, temperature=0, maxTokensPerTurn=tokens)


def export(tasks, kind, path):
    if kind == "python":
        body = script(tasks)
    elif kind == "prompts":
        body = "".join(line for task in tasks for line in prompts(task))
    else:
        keys = ("id", "answer") if kind == "answers" else ("id", "answer", "observations", "world")
        body = "".join(engine.encode({k: c[k] for k in keys}) + "\n" for task in tasks for c in task["cases"]
                       if kind == "answers" or "world" in c)
        if not body:
            raise ValueError("The simulator requires the reschedule task")
    with path.open("x", encoding="utf-8", newline="\n") as out:
        out.write(body)
    print("Wrote", path, "SHA-256", engine.digest(body))


def run(tasks, args):
    if args.answers is not None and (args.model is not None or args.port is not None):
        raise ValueError("Use either --answers or a local model")
    conditions(args.answers is not None, args.repeats, args.max_tokens)
    # Use the same self-contained file we export. Run in an isolated Python
    # interpreter so neither caller paths nor installed site hooks affect it.
    with tempfile.TemporaryDirectory(prefix="harnessary-paired-") as private:
        path = Path(private) / "paired.py"
        path.write_bytes(script(tasks).encode("utf-8"))
        command = [sys.executable, "-I", "-S", "-X", "utf8", str(path)]
        for key in ("model", "port", "answers", "label", "report", "repeats", "max_tokens"):
            value = getattr(args, key)
            if value is not None:
                command.append("--" + key.replace("_", "-") + "=" + str(value))
        return subprocess.call(command)


def checked_rows(task, reference, settings):
    hashes = fingerprints(reference, settings)
    if any(task.get(key) != expected for key, expected in hashes.items()):
        raise ValueError("Report uses different cases, settings or scorer. Use the matching reference release")
    expected = {c["id"]: c for c in reference["cases"]}
    rows = task.get("cases")
    count = len(expected) * settings["repeats"]
    if not isinstance(rows, list) or len(rows) != count:
        raise ValueError("Incomplete coverage. Every planned case and repeat is required")
    passed, pairs, categories = {}, defaultdict(list), Counter()
    correct = 0
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or row["id"] not in expected:
            raise ValueError("Unknown case in paired report")
        item, repeat = expected[row["id"]], row.get("repeat")
        key = (row["id"], repeat)
        if (type(repeat) is not int or not 1 <= repeat <= settings["repeats"] or key in passed
                or row.get("pairId") != item["pairId"] or row.get("scenario") != item["scenario"]):
            raise ValueError("Duplicate or mismatched paired case")
        status = row.get("status")
        if not isinstance(status, str) or status not in engine.SCORED:
            raise ValueError("Incomplete coverage. Resolve missing, interrupted or failed requests before comparison")
        content = row.get("answerCorrect")
        flags = row.get("flags")
        if (type(content) is not bool or not isinstance(flags, list) or not all(isinstance(f, str) for f in flags)
                or (status == "passed" and (not content or flags))
                or (content and status != "passed" and (status != "invalid_output" or "markdown_fence" not in flags))):
            raise ValueError("Inconsistent paired outcome")
        win = status == "passed"
        passed[key] = win
        pairs[item["pairId"], repeat].append(win)
        correct += content
        if reference["id"] == "reschedule":
            category = engine.Booking(item).category
            if row.get("category") != category:
                raise ValueError("Booking outcome category changed")
            categories[category] += win
    return passed, dict(strictPasses=sum(passed.values()), correctAnswers=correct,
                        pairsPassed=sum(all(p) for p in pairs.values()), bookingPasses=dict(categories))


def read_report(path):
    if not path.is_file() or path.stat().st_size > LIMIT:
        raise ValueError("Expected a local paired JSON report up to 4 MiB")
    with path.open("rb") as source:
        raw = source.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError("Report is too large")
    data = engine.parse(raw)
    if (not isinstance(data, dict) or data.get("format") != FORMAT or data.get("version") != 3
            or data.get("variant") != "reference" or data.get("stopped") is not None
            or not isinstance(data.get("depth"), str) or data["depth"] not in SIZES):
        raise ValueError("Choose a complete paired v3 reference report")
    settings = data.get("settings")
    if not isinstance(settings, dict) or not engine.exact(settings, conditions(
            settings.get("mode") == "offline", settings.get("repeats"), settings.get("maxTokensPerTurn"))):
        raise ValueError("Invalid run settings")
    references = {r["id"]: r for r in select(None, data["depth"])}
    tasks = data.get("tasks")
    if not isinstance(tasks, list) or not 1 <= len(tasks) <= len(references):
        raise ValueError("Expected one to five reference tasks")
    result = {}
    for task in tasks:
        if (not isinstance(task, dict) or not isinstance(task.get("id"), str)
                or task["id"] not in references or task["id"] in result):
            raise ValueError("Unexpected or repeated reference task")
        result[task["id"]] = checked_rows(task, references[task["id"]], settings)
    return data["depth"], settings, result


def compare(first, second):
    try:
        depth, settings, a = read_report(first)
        other, config, b = read_report(second)
    except RecursionError as exc:
        raise ValueError("Invalid nested report data") from exc
    if depth != other or not engine.exact(settings, config) or a.keys() != b.keys():
        raise ValueError("Compare the same tasks, run size, mode, token limits and repeats")
    results = []
    for name in TASKS:
        if name not in a:
            continue
        left, score_a = a[name]
        right, score_b = b[name]
        wins_a = sum(left[k] and not right[k] for k in left)
        wins_b = sum(right[k] and not left[k] for k in left)
        results.append(dict(id=name, cases=len(left), pairs=len(left)//2, a=score_a, b=score_b,
                            aWins=wins_a, bWins=wins_b, ties=len(left)-wins_a-wins_b))
    return dict(depth=depth, settings=settings, tasks=results)


def execute(args):
    if args.action == "compare":
        result = compare(args.first, args.second)
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print("Strict passes and complete pairs. A is the first file. Ties include shared misses.")
            for row in result["tasks"]:
                print(row["id"], "of", row["cases"], "cases")
                for letter in ("a", "b"):
                    scores = row[letter]
                    print(" ", letter.upper(), scores["strictPasses"], "strict,", scores["correctAnswers"],
                          "correct,", scores["pairsPassed"], "/", row["pairs"], "pairs")
                    if scores["bookingPasses"]:
                        outcomes = scores["bookingPasses"]
                        print("    Kept", outcomes["hold"], "/", row["pairs"], " Moved", outcomes["move"], "/", row["pairs"])
                print("  A wins", row["aWins"], " B wins", row["bWins"], " ties", row["ties"])
        return 0

    tasks = select(getattr(args, "task", None), getattr(args, "depth", "quick"))
    if args.action == "run":
        return run(tasks, args)
    if args.action == "export":
        export(tasks, args.format, args.output)
        return 0
    if args.action == "list":
        entries = [{k: task[k] for k in ("id", "title", "description", "metric", "upstreamId")} |
                   {"nativeTools": bool(task.get("tools"))} for task in tasks]
        if args.json:
            print(json.dumps(entries, indent=2))
        else:
            print("Paired v3 | reference | local only | 8, 32 or 96 cases per task")
            for entry in entries:
                print(f"{entry['id']:12} {entry['title']}" + ("  [native tools]" if entry["nativeTools"] else ""))
                print(" " * 13 + entry["description"])
            print("Try paired plan --depth quick")
        return 0

    settings = conditions(args.offline, args.repeats, args.max_tokens)
    count = SIZES[args.depth] * args.repeats
    plan = dict(protocol=3, variant="reference", depth=args.depth, settings=settings,
                cases=count * len(tasks), pairs=count * len(tasks)//2, maxChatRequests=0,
                tasks=[], uploads=False)
    for task in tasks:
        calls = 0 if args.offline else count * (10 if task["id"] == "reschedule" else 1)
        plan["maxChatRequests"] += calls
        plan["tasks"].append(dict(id=task["id"], cases=count, pairs=count//2, maxChatRequests=calls,
                                  nativeTools=bool(task.get("tools")), **fingerprints(task, settings)))
    if args.json:
        print(json.dumps(plan, indent=2))
    else:
        print("Paired v3 | reference |", args.depth, "|", settings["mode"])
        for row in plan["tasks"]:
            print(f"{row['id']:12} {count} cases, {count//2} pairs", row["protocolSha256"][:16])
        print(plan["cases"], "cases,", plan["pairs"], "pairs,", plan["maxChatRequests"], "maximum chat requests")
        print("No requests sent. No uploads. Use --json for full protocol hashes.")
    return 0
