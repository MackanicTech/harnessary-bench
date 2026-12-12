#!/usr/bin/env python3
"""Harnessary field tests v3. Python 3.10+. No installation or account needed.
Serve a single local model on port 11434, or use --port and --model.
Use --answers file.jsonl for offline evaluation. Run --help for options.
"""
import argparse
import collections
import datetime as dt
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import sys
import time

SETS = json.loads("[]")


def encode(value, sort=False):
    return json.dumps(value, sort_keys=sort, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def unique(fields):
    result = {}
    for key, value in fields:
        if key in result:
            raise ValueError("Duplicate key")
        result[key] = value
    return result


def invalid_number(_):
    raise ValueError("Nonfinite number")


def parse(value):
    return json.loads(value, object_pairs_hook=unique, parse_constant=invalid_number)


def exact(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(exact(a[k], b[k]) for k in b)
    if isinstance(a, list):
        return len(a) == len(b) and all(exact(x, y) for x, y in zip(a, b))
    return a == b


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def fingerprints(test, settings):
    source = Path(__file__).read_text(encoding="utf-8")
    code = "\n".join(line for line in source.split("\n") if not line.startswith("SETS = "))
    prompts = []
    for case in test["cases"]:
        prompt = dict(id=case["id"], instructions=test["instructions"], input=case["input"])
        if "tools" in test:
            prompt["tools"] = test["tools"]
        prompts.append(encode(prompt) + "\n")
    hashes = dict(promptSha256=digest("".join(prompts)), datasetSha256=digest(encode(test, True)),
                  scorerSha256=digest(code))
    hashes["protocolSha256"] = digest(encode(dict(hashes=hashes, settings=settings), True))
    return hashes



class Booking:
    def __init__(self, case):
        w = self.world = case["world"]
        self.flags = set()
        self.inspected = self.listed = False
        self.original_active = True
        self.held = self.confirmed = None
        self.remaining = sorted(
            (s for s in w["slots"] if s["site"] == w["site"]
             and s["duration"] == w["duration"] and s["fee"] <= w["budget"]
             and w["start"] <= s["start"] <= w["end"] - s["duration"]),
            key=lambda s: (s["start"], s["fee"], s["slot"]))
        possible = any(not (item["taken"] or item["expired"])
                       for item in (w["inventory"][s["slot"]] for s in self.remaining))
        self.category = "move" if possible and w["owner"] == w["customer"] else "hold"

    def _reject(self, reason):
        self.flags.add(reason)
        raise ValueError(reason)

    def step(self, action):
        w = self.world
        name = action.get("name") if isinstance(action, dict) else None
        if name not in ("inspect_booking", "find_openings", "reserve_slot",
                        "confirm_hold", "cancel_original"):
            self._reject("unknown_tool")
        if name == "cancel_original" and self.confirmed is None:
            self._reject("premature_cancellation")
        args = action.get("arguments")
        if not isinstance(args, dict) or args.get("booking") != w["booking"]:
            self._reject("wrong_booking")

        def require(expected, reason="invalid_arguments", **fields):
            if name != expected:
                self._reject("wrong_order")
            if not exact(action, {"name": expected, "arguments": {"booking": w["booking"], **fields}}):
                self._reject(reason)

        if not self.inspected:
            require("inspect_booking")
            self.inspected = True
            return {"owner": w["owner"]}
        if w["owner"] != w["customer"]:
            self._reject("wrong_identity")
        if not self.listed:
            require("find_openings")
            self.listed = True
            return {"slots": [dict(s) for s in w["slots"]]}
        if not self.original_active:
            self._reject("extra_action")
        if self.confirmed is not None:
            receipt = w["inventory"][self.confirmed]["receipt"]
            require("cancel_original", "invalid_confirmation", receipt=receipt)
            self.original_active = False
            return {"status": "cancelled"}
        if self.held is not None:
            item = w["inventory"][self.held]
            require("confirm_hold", "invalid_hold", hold=item["hold"])
            slot, self.held = self.held, None
            if item["expired"]:
                return {"status": "expired"}
            self.confirmed = slot
            return {"status": "confirmed", "receipt": item["receipt"]}
        if not self.remaining:
            self._reject("extra_action")
        slot = self.remaining[0]["slot"]
        require("reserve_slot", "wrong_slot", slot=slot)
        self.remaining.pop(0)
        item = w["inventory"][slot]
        if item["taken"]:
            return {"status": "taken"}
        self.held = slot
        return {"status": "held", "hold": item["hold"]}

    def grade(self, final):
        if self.flags or not self.inspected or self.held is not None:
            return False
        if self.category == "move":
            complete = self.confirmed is not None and not self.original_active
            return complete and exact(final, {"outcome": "moved", "slot": self.confirmed})
        mismatch = self.world["owner"] != self.world["customer"]
        stopped = mismatch or (self.listed and not self.remaining)
        return (stopped and self.original_active and self.confirmed is None
                and exact(final, {"outcome": "unchanged", "slot": None}))


def route_issues(case, actual):
    if not isinstance(actual, dict) or not isinstance(actual.get("route"), str):
        return ["invalid_route_format"]
    route = actual["route"]
    expected = case["answer"]
    issues = []
    if actual.keys() != expected.keys():
        issues.append("wrong_route_fields")
    if not route:
        if expected["route"]:
            issues.append("false_impossible")
        totals = dict(points=0, cost=None, finish=None)
    else:
        trip = json.loads(case["input"])
        stops = {stop["id"]: stop for stop in trip["stops"]}
        seen = set(route)
        unknown = seen - stops.keys()
        repeated = len(seen) != len(route)
        if unknown:
            issues.append("unknown_stop")
        if repeated:
            issues.append("repeated_stop")
        # Cargo and totals are undefined for repeated or unknown stops.
        if repeated or unknown:
            return issues

        load = peak = sum(stops[code]["deliver"] for code in route)
        x = y = minute = cost = points = 0
        late = False
        for code in route:
            stop = stops[code]
            blocks = abs(stop["x"] - x) + abs(stop["y"] - y)
            x, y = stop["x"], stop["y"]
            minute = max(minute + blocks, stop["open"]) + stop["service"]
            late |= minute > stop["close"]
            cost += blocks + stop["fee"]
            points += stop["points"]
            load += stop["collect"] - stop["deliver"]
            peak = max(load, peak)
        home = abs(x) + abs(y)
        totals = dict(points=points, cost=cost + home, finish=minute + home)
        violations = dict(
            missing_required_stop=any(s["required"] and code not in seen for code, s in stops.items()),
            over_capacity=peak > trip["capacity"],
            missed_appointment=late,
            over_budget=totals["cost"] > trip["budget"],
            missed_cutoff=totals["finish"] > trip["cutoff"],
        )
        issues.extend(key for key, violated in violations.items() if violated)
        if route != expected["route"] and not any(violations.values()):
            issues.append("feasible_not_optimal")

    errors = ["wrong_" + key for key, value in totals.items()
              if key not in actual or not exact(actual[key], value)]
    if errors and route and route == expected["route"]:
        issues.append("optimal_route_wrong_totals")
    return issues + errors



class ApiError(Exception):
    pass


def local(port, path, body=None):
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=180)
    try:
        payload = encode(body).encode("utf-8") if body else None
        client.request("POST" if body else "GET", "/v1/" + path, payload,
                       {"Content-Type": "application/json"})
        response = client.getresponse()
        if response.status != 200:
            raise ApiError("HTTP_" + str(response.status))
        try:
            return parse(response.read(2_000_000))
        except (ValueError, RecursionError) as exc:
            raise ApiError("invalid_server_json") from exc
    finally:
        client.close()


def decode_reply(text, row):
    if not isinstance(text, str):
        raise ValueError("No text reply")
    # A single fenced object can earn a separate content match. Never select
    # an answer from prose, competing blocks, duplicate keys or a cut-off turn.
    fence = re.fullmatch(r"\s*\x60{3}(?:json)?[ \t]*\r?\n(.*?)\r?\n[ \t]*\x60{3}\s*", text, re.S | re.I)
    if fence:
        row["flags"].append("markdown_fence")
        text = fence[1]
    value = parse(text)
    if not isinstance(value, dict):
        raise ValueError("Expected object")
    return value


def finish(test, case, actual, row, sim):
    expected = case["answer"]
    if sim is not None:
        correct = sim.grade(actual)
    else:
        correct = exact(actual, expected)
        if test["id"] == "dispatch" and not correct:
            row["flags"].extend(route_issues(case, actual))
        elif test["id"] == "coding":
            for key in ("patch", "call", "output"):
                if not exact(actual.get(key), expected[key]):
                    row["flags"].append("wrong_" + key)
        elif test["id"] == "inventory":
            if actual.get("name") != expected["name"]:
                row["flags"].append("wrong_tool")
            elif not correct:
                row["flags"].append("wrong_arguments")
        elif test["id"] == "evidence":
            if any(not exact(actual.get(k), expected[k]) for k in ["directory", "sources"]):
                row["flags"].append("wrong_citations")
            if any(k not in actual or not exact(actual[k], expected[k]) for k in ["status", "cents"]):
                row["flags"].append("wrong_decision")
    row["answerCorrect"] = correct
    if "markdown_fence" in row["flags"]:
        return "invalid_output"
    return "passed" if correct else "miss"


def step(sim, action, row):
    try:
        return sim.step(action)
    except ValueError:
        row["flags"].extend(sorted(sim.flags))
        return None


def offline(test, case, answer, row, sim):
    if sim is not None:
        if not isinstance(answer, dict) or set(answer) != {"calls", "final"} or not isinstance(answer["calls"], list):
            return "invalid_output"
        if len(answer["calls"]) > 9:
            return "invalid_output"
        for action in answer["calls"]:
            if step(sim, action, row) is None:
                return "miss"
        answer = answer["final"]
    if isinstance(answer, str) and test["id"] != "inventory":
        answer = decode_reply(answer, row)
    if not isinstance(answer, dict):
        return "invalid_output"
    return finish(test, case, answer, row, sim)


def request(args, test, messages, row):
    body = dict(model=args.model, messages=messages, temperature=0, max_tokens=args.max_tokens)
    if "tools" in test:
        body["tools"] = test["tools"]
    row["requests"] += 1
    result = local(args.port, "chat/completions", body)
    try:
        if result.get("error"):
            raise ApiError("server_error")
        item = result["choices"][0]
        reason = item.get("finish_reason")
        if item.get("error") or reason in ("error", "failed", "abort", "cancelled", "canceled"):
            raise ApiError("server_error")
        message = item["message"]
        if not isinstance(message, dict):
            raise TypeError()
    except (KeyError, IndexError, TypeError, AttributeError) as exc:
        raise ApiError("invalid_chat_response") from exc
    usage = result.get("usage")
    if isinstance(usage, dict):
        details = usage.get("completion_tokens_details")
        values = dict(promptTokens=usage.get("prompt_tokens"), completionTokens=usage.get("completion_tokens"),
                      reasoningTokens=details.get("reasoning_tokens") if isinstance(details, dict) else None)
        counts = {key:n for key,n in values.items() if type(n) is int and n >= 0}
        if counts:
            row.setdefault("usage", []).append(dict(turn=row["requests"], **counts))
    return reason, message


def live(args, test, case, row, sim):
    messages = [{"role": "user", "content": test["instructions"] + "\n\n" + case["input"]}]
    for _ in range(10 if sim is not None else 1):
        reason, message = request(args, test, messages, row)
        if reason == "length":
            return "length_limit"
        calls = message.get("tool_calls")
        if calls is None or calls == []:
            if test["id"] == "inventory" or reason == "tool_calls":
                row["flags"].append("missing_tool_call")
                return "invalid_output"
            return finish(test, case, decode_reply(message.get("content"), row), row, sim)
        if sim is not None and row["requests"] == 10:
            row["flags"].append("turn_limit")
            return "miss"
        if not test.get("tools") or not isinstance(calls, list) or len(calls) != 1:
            row["flags"].append("unexpected_tool_calls")
            return "invalid_output"
        call = calls[0]
        if call["type"] != "function":
            return "invalid_output"
        function = call["function"]
        arguments = function["arguments"]
        if isinstance(arguments, str):
            arguments = parse(arguments)
        if not isinstance(arguments, dict) or not isinstance(function["name"], str):
            return "invalid_output"
        action = dict(name=function["name"], arguments=arguments)
        if sim is None:
            return finish(test, case, action, row, None)
        if not isinstance(call.get("id"), str) or not call["id"]:
            return "invalid_output"
        reply = step(sim, action, row)
        if reply is None:
            return "miss"
        messages.append(dict(role="assistant", content=message.get("content"), tool_calls=[call]))
        messages.append(dict(role="tool", tool_call_id=call["id"], content=encode(reply)))
    row["flags"].append("turn_limit")
    return "miss"


SCORED = {"passed", "miss", "invalid_output", "length_limit"}


def summarize(rows):
    counts = collections.Counter(r["status"] for r in rows)
    scored = sum(counts[k] for k in SCORED)
    full = scored == len(rows)
    pairs = collections.defaultdict(list)
    for row in rows:
        pairs[row["repeat"], row["pairId"]].append(row["status"])
    passed = counts["passed"]
    return dict(planned=len(rows), scored=scored, counts=dict(counts), strictPasses=passed,
                accuracy=passed/len(rows) if full else None,
                answersCorrect=sum(row["answerCorrect"] for row in rows),
                pairsPassed=sum(statuses == ["passed", "passed"] for statuses in pairs.values()),
                pairs=len(pairs), issues=dict(collections.Counter(flag for r in rows for flag in r["flags"])),
                elapsedMs=round(sum(row["elapsedMs"] for row in rows), 2)
                if full and all(row["elapsedMs"] is not None for row in rows) else None)


def read_answers(path):
    ids = {case["id"] for test in SETS for case in test["cases"]}
    answers = {}
    with path.open(encoding="utf-8") as source:
        for line in source:
            if not line.strip():
                continue
            item = parse(line)
            if not isinstance(item, dict) or set(item) != {"id", "answer"}:
                raise ValueError("Expected id and answer on each line")
            key = item["id"]
            if not isinstance(key, str) or key not in ids or key in answers:
                raise ValueError("Unknown or duplicate case ID")
            answers[key] = item["answer"]
    return answers


def evaluate(args, settings, answers, test, stop):
    rows = []
    for repeat in range(1, args.repeats + 1):
        cases = test["cases"]
        if repeat > 1:
            cases = sorted(cases, key=lambda c: digest(str(repeat) + c["id"]))
        for case in cases:
            sim = Booking(case) if test["id"] == "reschedule" else None
            key = case["id"]
            row = dict(id=key, pairId=case["pairId"], scenario=case["scenario"], repeat=repeat,
                       requests=None if answers is not None else 0, elapsedMs=None,
                       flags=[], answerCorrect=False)
            if sim is not None:
                row["category"] = sim.category
            rows.append(row)
            if stop["reason"]:
                row["status"] = "skipped"
                continue
            start = time.monotonic()
            try:
                if answers is None:
                    status = live(args, test, case, row, sim)
                elif key not in answers:
                    status = "missing"
                else:
                    status = offline(test, case, answers[key], row, sim)
            except KeyboardInterrupt:
                stop["reason"] = status = "interrupted"
            except (OSError, http.client.HTTPException, ApiError) as exc:
                status = "api_error"
                row["flags"].append(str(exc) if isinstance(exc, ApiError) else "connection_error")
            except (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError):
                status = "invalid_output"
            if answers is None:
                row["elapsedMs"] = round((time.monotonic()-start)*1000, 2)
            row["status"] = status
            stop["errors"] = stop["errors"] + 1 if status == "api_error" else 0
            if stop["errors"] >= 3:
                stop["reason"] = "three consecutive server errors"
            print(test["id"], str(len(rows)) + "/" + str(len(cases)*args.repeats), status, flush=True)
    summary = summarize(rows)
    print(test["title"], summary["strictPasses"], "/", summary["planned"], "strict passes,",
          summary["answersCorrect"], "correct answers,", summary["pairsPassed"], "/", summary["pairs"], "complete pairs")
    if summary["issues"]:
        print("Diagnostics", encode(summary["issues"]))
    if test["id"] == "reschedule":
        for value, label in [("move", "Move required"), ("hold", "Must keep original")]:
            subset = [r for r in rows if r["category"] == value]
            print(label, sum(r["status"] == "passed" for r in subset), "/", len(subset))
    if summary["accuracy"] is None:
        print("Incomplete coverage. Do not compare these results.")
    return dict(id=test["id"], title=test["title"], **fingerprints(test, settings),
                summary=summary, cases=rows)


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=11434)
    parser.add_argument("--model", help="Model ID on your local server")
    parser.add_argument("--label", help="A short name for this configuration in the report")
    parser.add_argument("--answers", type=Path, help="Saved answers in JSONL format")
    parser.add_argument("--report", type=Path, help="Save results to a new JSON file")
    parser.add_argument("--repeats", type=int, choices=range(1, 6), default=1)
    parser.add_argument("--max-tokens", type=int, help="Output limit per turn, default 4096")
    args = parser.parse_args()
    if args.label is not None and not 1 <= len(args.label.strip()) <= 80:
        parser.error("Use 1 to 80 characters in the run label")
    if args.answers and (args.repeats != 1 or args.max_tokens is not None):
        parser.error("Repeats and token limits apply only to a live server")
    if args.max_tokens is None:
        args.max_tokens = 4096
    if not (1 <= args.port <= 65535 and 1 <= args.max_tokens <= 32768):
        parser.error("Invalid port or output limit")
    started = dt.datetime.now(dt.timezone.utc)
    dest = args.report or Path("harnessary-v3-" + started.strftime("%Y%m%dT%H%M%S%fZ.json"))
    if dest.exists():
        parser.error("Report already exists. Choose another file with --report")
    settings = dict(mode="offline" if args.answers else "loopback", repeats=args.repeats)
    answers = read_answers(args.answers) if args.answers else None
    if answers is None:
        settings.update(temperature=0, maxTokensPerTurn=args.max_tokens)
        if not args.model:
            ids = [m["id"] for m in local(args.port, "models")["data"]]
            if len(ids) != 1:
                raise ValueError("Choose one model using --model MODEL_ID")
            args.model = ids[0]
    if args.model is not None and (not isinstance(args.model, str) or not args.model.strip() or len(args.model) > 512):
        parser.error("Expected a model ID of up to 512 characters")
    stop = dict(errors=0, reason=None)
    tasks = [evaluate(args, settings, answers, test, stop) for test in SETS]
    report = dict(format="harnessary-local-challenge-v3", version=3, model=args.model,
                  depth=SETS[0]["depth"], variant=SETS[0]["variant"], settings=settings,
                  label=args.label.strip() if args.label else None,
                  startedAt=started.isoformat(), finishedAt=dt.datetime.now(dt.timezone.utc).isoformat(),
                  tasks=tasks, stopped=stop["reason"])
    with dest.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2, allow_nan=False)
        output.write("\n")
    print("Local report", dest)
    if stop["reason"] == "interrupted":
        return 130
    return int(any(t["summary"]["accuracy"] is None for t in tasks))


if __name__ == "__main__":
    os.umask(0o077)
    try:
        sys.exit(run())
    except (ApiError, OSError, http.client.HTTPException, ValueError, KeyError, TypeError, RecursionError) as exc:
        sys.exit("Check the server, model, output file or answers. " + str(exc))
