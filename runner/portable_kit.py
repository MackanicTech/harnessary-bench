"""Dependency-free, review-before-run launcher for the two public smoke suites.

Only an explicit run sends requests. There is no upload, model discovery, model
download, arbitrary tool execution, subprocess, or hardware probe in this kit.
"""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
import zipfile

import chat_smoke
import tool_smoke
from resource_paths import bench_release

RELEASE = bench_release()
VERSION = RELEASE["portableKitVersion"]
DEFAULT_ENDPOINT = "http://127.0.0.1:8000/v1"
SUBMIT_URL = "https://harnessary.com/submit#sub-prepare"
MAX_RESULT_BYTES = 256 * 1024
SUITES = {"chat": chat_smoke, "tools": tool_smoke}
LABELS = {"chat": "Chat smoke: 12 exact-answer tasks", "tools": "Tool smoke: 6 bounded lookup tasks"}


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def contains_credential(value, key):
    """Check parsed strings, including quotes/Unicode that JSON escaping changes."""
    if not key:
        return False
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str) and key in item:
            return True
        if isinstance(item, dict):
            pending.extend(item.keys())
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
    return False


def archive_identity():
    """Identify and check the actual running archive, without extracting it.

    An external, pinned hash is needed to establish which download this is.
    Internal consistency checks and hashes do not prove a benchmark was executed.
    """
    archive = Path(sys.argv[0]).resolve()
    if not zipfile.is_zipfile(archive):
        raise ValueError("Run the downloaded harnessary-test-kit.pyz with Python 3.10 or newer.")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    with zipfile.ZipFile(archive) as bundle:
        info = json.loads(bundle.read("kit-info.json"))
        for item in info["runtimeFiles"]:
            raw = bundle.read(item["archivePath"])
            if len(raw) != item["bytes"] or hashlib.sha256(raw).hexdigest() != item["sha256"]:
                raise ValueError("The kit's bundled files do not match its source manifest. Download a fresh copy.")
    return {"version": info["version"], "sourceSetId": info["sourceSetId"], "bundleSha256": digest,
            "sourceSetManifestUrl": "https://harnessary.com/test-kit/releases/" + info["sourceSetId"] + "/manifest.json"}


def selected_suites(name):
    return ["chat", "tools"] if name == "both" else [name]


def safe_text(value, field, optional=False):
    if value is None and optional:
        return None
    if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError(field + " must be nonempty text, at most 500 characters, without control characters.")
    try:
        units = len(value.encode("utf-16-le", errors="strict")) // 2
    except UnicodeError:
        raise ValueError(field + " must be valid Unicode text.") from None
    # The shared JSON schema limits identity strings using JavaScript .length.
    if units > 500:
        raise ValueError(field + " exceeds the 500-unit text limit of the result schema.")
    value = value.strip()
    key = os.environ.get("HARNESSARY_MODEL_API_KEY")
    if key and key in value:
        raise ValueError("A declaration contains the configured endpoint credential. Remove it before continuing.")
    return value


def validate_options(args, require_identity=False):
    # Reject credentials and control characters before printing the endpoint.
    args.endpoint = safe_text(args.endpoint, "Endpoint")
    try:
        chat_smoke.endpoint_url(args.endpoint)
    except ValueError:
        raise ValueError("Use a loopback URL such as http://127.0.0.1:8000/v1, without credentials, query, or fragment.") from None
    for field in ("api_model", "model_name", "model_revision", "engine_name", "engine_revision"):
        value = getattr(args, field)
        setattr(args, field, safe_text(value, field.replace("_", " "), optional=True))
    if not 1 <= args.repeats <= 5 or not 1 <= args.max_tokens <= 4096 or not 1 <= args.timeout <= 300:
        raise ValueError("Use repeats 1–5, max tokens 1–4096, and timeout 1–300 seconds.")
    if require_identity:
        missing = ["--" + field.replace("_", "-") for field in
                   ("api_model", "model_revision", "engine_name", "engine_revision", "placement") if not getattr(args, field)]
        if missing:
            raise ValueError("Declare " + ", ".join(missing) + ". For unknown revisions/engine or placement, explicitly use unknown.")
        if args.api_model.lower() == "unknown":
            raise ValueError("The exact API model ID is required; get it from your already-running endpoint.")
    if args.output_dir:
        args.output_dir = safe_text(args.output_dir, "Output directory")


def output_directory(args):
    if args.output_dir:
        return Path(args.output_dir).expanduser().absolute()
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    return Path.cwd() / ("harnessary-results-" + stamp + "-" + secrets.token_hex(3))


def request_plan(args):
    """A complete static recipe; the tool response determines its optional turn.

    The runners below remain the single execution/scoring implementation. Tests
    compare captured HTTP bodies to this plan so the published recipe cannot drift.
    """
    common = {"model": args.api_model or "<your exact API model ID>", "temperature": 0,
              "max_tokens": args.max_tokens, "stream": False}
    plans = []
    for suite_id in selected_suites(args.suite):
        suite = SUITES[suite_id].SUITE
        first = []
        for task in suite["tasks"]:
            body = {**common, "messages": [{"role": "system", "content": suite["system"]},
                                            {"role": "user", "content": task["prompt"]}]}
            if suite_id == "tools":
                body.update({"tools": [suite["tool"]], "tool_choice": "required"})
            first.append({"taskId": task["id"], "body": body,
                          "expectedAnswer": task.get("answer", suite.get("records", {}).get(task.get("recordId")))})
        plan = {"suite": suite_id, "repeats": args.repeats, "order": "Repeat 1: every listed task, then repeat 2, and so on.",
                "firstRequests": first, "maxRequestsPerTask": 2 if suite_id == "tools" else 1}
        if suite_id == "tools":
            plan["conditionalSecondRequest"] = {
                "condition": "Only after exactly one lookup_record call with exactly one allowed record_id argument.",
                "body": {**common, "messages": [
                    {"role": "system", "content": suite["system"]},
                    {"role": "user", "content": "<the same task prompt>"},
                    {"role": "assistant", "content": None, "tool_calls": [{"id": "<model's call ID, at most 128 characters>", "type": "function",
                        "function": {"name": "lookup_record", "arguments": "<compact JSON with the allowed record_id>"}}]},
                    {"role": "tool", "tool_call_id": "<the same call ID>", "content": "<the corresponding bundled code>"}]},
                "records": suite["records"],
                "execution": "One in-memory dictionary lookup. No file, shell, Python eval, subprocess, or extra network action."}
        plans.append(plan)
    return plans


def show_plan(args, identity, destination=None, detailed=False):
    plans = request_plan(args)
    minimum = sum(len(p["firstRequests"]) * args.repeats for p in plans)
    maximum = sum(len(p["firstRequests"]) * args.repeats * p["maxRequestsPerTask"] for p in plans)
    print("\nHarnessary Bench " + RELEASE["version"] + " — REVIEW BEFORE RUNNING")
    print("This is a small public smoke test, not a general capability or hardware benchmark.")
    print("Kit " + identity["version"] + " | SHA256 " + identity["bundleSha256"])
    print("Source set: " + identity["sourceSetId"])
    print("Audit: " + identity["sourceSetManifestUrl"])
    print("Hashes identify code bytes; they do not prove that a result was executed or independently verified.")
    print("\nDestination: POST " + chat_smoke.endpoint_url(args.endpoint))
    print("Requests: " + (str(minimum) if minimum == maximum else str(minimum) + "–" + str(maximum)) +
          " if allowed to finish; sequential, no retries, no redirects, no environment proxies.")
    print("No model-discovery request, installation, telemetry, upload, or login.")
    print("Header: Content-Type: application/json")
    print("Authorization: " + ("Bearer from HARNESSARY_MODEL_API_KEY (value never displayed)." if os.environ.get("HARNESSARY_MODEL_API_KEY") else "none; HARNESSARY_MODEL_API_KEY is not set."))
    print("Limits: max_tokens=" + str(args.max_tokens) + " requested per model response; 256 KiB response body; 512-character answer.")
    print("Timeout: " + str(args.timeout) + " seconds per blocking socket operation; this is not a hard total-duration limit.")
    print("A server may ignore max_tokens or continue computing after a timeout. Ctrl+C stops this client.")
    print("\nDeclarations: " + json.dumps({"apiModel": args.api_model, "modelName": args.model_name,
          "modelRevision": args.model_revision, "engineName": args.engine_name, "engineRevision": args.engine_revision,
          "inferencePlacement": args.placement or "not yet declared"}, ensure_ascii=True))
    print("Only the runner OS is detected using Python. CPU, RAM, and accelerators remain uncollected/unknown.")
    print("Loopback is the destination, not proof of inference placement. A local service can forward requests elsewhere.")
    print("Reads: bundled code/tasks, Python standard library/runtime, OS name, and optional HARNESSARY_MODEL_API_KEY.")
    print("No home-directory scan, credential file, arbitrary stack file, subprocess, or installed model is read by the kit.")
    print("Writes after explicit confirmation: " + (str(destination) if destination else "a fresh harnessary-results-<UTC timestamp>-<random> directory"))
    print("  result.json — normalized record(s), answers/statuses, timing, declared stack, source hashes, and reported usage.")
    print("  report.md — readable plan, declarations, scores, and per-task answers; review both before sharing.")
    print("Files are created locally. Existing output directories are rejected. No file is uploaded.")
    if detailed:
        print("\nEXACT REQUEST RECIPE (conditional tool placeholders are explained in the recipe):")
        print(json.dumps(plans, ensure_ascii=True, indent=2, allow_nan=False))
    else:
        print("Recipe: " + ", ".join(LABELS[name] for name in selected_suites(args.suite)) + ". Use PLAN to inspect every payload.")
    print("\nScoring: exact expected answer after trimming ASCII space/tab/CR/LF. Failed attempts count against success.")
    print("Tool success additionally requires the requested record ID. Missing token usage stays unknown (null).")


def ask(label, default=None):
    suffix = " [" + default + "]" if default is not None else ""
    try:
        value = input(label + suffix + ": ").strip()
    except EOFError:
        raise ValueError("Input ended. Nothing was run. Use explicit run flags and --confirm-run for automation.") from None
    return value or default


def wizard(args):
    print("Harnessary Bench " + RELEASE["version"] + " — Python 3.10+, no packages to install")
    print("First start your own OpenAI-compatible model server. This kit does not start or download a model.")
    print("You will review a summary and type RUN before any model request is sent. PLAN shows every payload. Ctrl+C cancels.")
    print("Selected: " + ("both public smoke suites" if args.suite == "both" else LABELS[args.suite]))
    args.endpoint = ask("Your already-running endpoint /v1 URL", args.endpoint)
    if args.api_model is None:
        args.api_model = ask("Exact model ID accepted by that endpoint (no automatic discovery)")
    fields = (("model_name", "Actual model name (the endpoint ID is recorded separately)"),
              ("model_revision", "Actual model revision/checkpoint"),
              ("engine_name", "Inference engine name, for example llama.cpp"),
              ("engine_revision", "Actual engine revision/version"))
    missing = [(field, label) for field, label in fields if getattr(args, field) is None]
    if missing:
        print("Optional model/engine names and versions stay unknown unless you supply them.")
        details = ask("Add known model/engine details now? yes/no", "no").lower()
        if details not in ("yes", "y", "no", "n"):
            raise ValueError("Choose yes or no for optional details. Nothing was run.")
        for field, label in missing:
            setattr(args, field, ask(label, "unknown") if details in ("yes", "y") else "unknown")
    if args.placement is None:
        args.placement = ask("Does inference really run on this computer? local/unknown", "unknown")
    if args.placement not in ("local", "unknown"):
        raise ValueError("Placement must be local or unknown. A loopback URL by itself does not establish placement.")


def declared_stack(args):
    local = args.placement == "local"
    known = lambda value: None if value is None or value.lower() == "unknown" else value
    model_name = known(args.model_name) or args.api_model
    engine_name = known(args.engine_name) or "Undisclosed inference engine"
    stack_name = ("Local test: " + model_name).encode("utf-16-le")[:1000].decode("utf-16-le", errors="ignore")
    return {"name": stack_name, "execution": "fully-local" if local else "undisclosed",
            "hosts": [{"id": "runner-host", "os": {"win32": "Windows", "darwin": "Darwin", "linux": "Linux"}.get(sys.platform, "Python platform: " + sys.platform), "cpu": None, "ramMiB": None, "gpus": []}],
            "components": [
                {"id": "model", "kind": "model", "name": model_name, "version": known(args.model_revision),
                 "hostId": "runner-host" if local else None, "config": {"apiModel": args.api_model, "identityBasis": "user declaration"}},
                {"id": "engine", "kind": "engine", "name": engine_name, "version": known(args.engine_revision),
                 "hostId": "runner-host" if local else None, "config": {"identityBasis": "user declaration", "hardwareInventory": "not collected"}}],
            "edges": [{"from": "engine", "to": "model", "relation": "serves"}]}


def source_reference(identity):
    return ("Harnessary kit " + identity["version"] + "; bundle-sha256=" + identity["bundleSha256"] +
            "; source-set=" + identity["sourceSetId"] + "; audit=" + identity["sourceSetManifestUrl"])


def report_text(args, identity, results):
    # Escape answers/declarations as JSON inside a fenced block; untrusted model
    # answers are never interpreted as Markdown or printed to the terminal.
    summary = {"kit": identity, "endpoint": args.endpoint, "inferencePlacement": args.placement,
               "hardware": "Only the runner operating system was observed. CPU, RAM, GPU and inference-host inventory are unknown.",
               "requestPlan": request_plan(args), "results": []}
    scores = []
    for result in results:
        summary["results"].append({"benchmark": result["benchmark"], "stack": result["stack"],
                                   "metrics": result["metrics"], "attempts": result["evidence"]["attempts"]})
        metrics = {item["id"]: item["value"] for item in result["metrics"]}
        valid = sum(item["status"] == "ok" for item in result["evidence"]["attempts"])
        scores.append("| " + result["benchmark"]["taskSet"] + " | " + str(metrics["task_success"]) + "% | " +
                      str(valid) + "/" + str(len(result["evidence"]["attempts"])) + " | " +
                      str(metrics["total_attempt_time"]) + " s | " +
                      ("unknown" if metrics["reported_completion_tokens"] is None else str(metrics["reported_completion_tokens"])) + " |")
    # Backticks and HTML characters in endpoint responses cannot close the fence.
    rendered = json.dumps(summary, ensure_ascii=True, indent=2, allow_nan=False).replace("`", "\\u0060").replace("<", "\\u003c").replace(">", "\\u003e")
    return ("# Harnessary local test report\n\n"
            "This is a public smoke test, not a general capability or hardware benchmark. "
            "The results are locally reported, not independently verified. Hashes identify the kit bytes and source set; they do not prove execution.\n\n"
            "No upload or login occurred. Review `result.json` before choosing to share it. It contains declared stack information, "
            "answers, timing, statuses, and endpoint-reported token usage. Unknown inventory and usage were not filled in.\n\n"
            "## Result summary\n\n"
            "| Public smoke suite | Task success | Valid responses | Client time | Reported completion tokens |\n"
            "| --- | ---: | ---: | ---: | ---: |\n" + "\n".join(scores) + "\n\n"
            "## Read the result\n\n"
            "Task success uses exact answers after trimming ASCII space, tab, CR, and LF. Failures count against success. "
            "Tool success also requires the requested record. Timing is client wall time; token usage is the endpoint's report, "
            "and a token rate is not decode throughput. The configured timeout applies to blocking socket operations, not a hard total duration.\n\n"
            "## Share a result for review (optional)\n\n"
            "1. Open " + SUBMIT_URL + " and select **Choose JSON file** for `result.json` or **Paste JSON**. "
            "The preview stays in your browser and needs no account.\n"
            "2. [Create an account](https://harnessary.com/sign-up) and verify your email, or sign in.\n"
            "3. Check for private information before selecting **Validate with Harnessary**. "
            "This sends the result for checks.\n"
            "4. To submit for review, read the publication terms, give consent and select **Submit my result**. "
            "Harnessary reviews the score before publication.\n\n"
            "## Exact plan and recorded outcomes\n\n```json\n" + rendered + "\n```\n")


def run_and_save(args, identity, destination):
    # Reserve a new directory before contacting the endpoint. Never overwrite a
    # prior result; a crash/interruption may leave an empty reserved directory.
    destination.mkdir(mode=0o700, parents=False, exist_ok=False)
    stack = declared_stack(args)
    results = []
    for suite_id in selected_suites(args.suite):
        print("Running " + LABELS[suite_id] + "…", flush=True)
        result = SUITES[suite_id].run(stack, "model", args.api_model, args.endpoint, args.repeats, args.max_tokens, args.timeout)
        for component in result["stack"]["components"]:
            if component["id"].startswith("harnessary-"):
                component["hostId"] = "runner-host"
                component["config"]["hardwareInventory"] = "OS only; CPU, RAM and accelerators not collected"
        result["source"]["reference"] = source_reference(identity)
        if len(canonical(result)) > MAX_RESULT_BYTES:
            raise ValueError("A result exceeds the current submission limit. No result file was written.")
        results.append(result)
    value = results if len(results) > 1 else results[0]
    content = json.dumps(value, ensure_ascii=True, indent=2, allow_nan=False) + "\n"
    report = report_text(args, identity, results)
    key = os.environ.get("HARNESSARY_MODEL_API_KEY")
    # An endpoint can echo secrets in ordinary answer text. Never persist the
    # configured request credential, even in that case. Do not print the answer.
    if contains_credential(value, key) or contains_credential(request_plan(args), key):
        raise ValueError("The endpoint returned the configured credential in its result. No result/report was saved. Inspect your local server.")
    for name, data in (("result.json", content), ("report.md", report)):
        with (destination / name).open("x", encoding="utf-8", newline="\n") as output:
            output.write(data)
        # POSIX permissions are best-effort portable privacy; Windows uses its ACL.
        try:
            (destination / name).chmod(0o600)
        except OSError:
            pass
    print("\nSaved result: " + str(destination / "result.json"))
    print("Saved report: " + str(destination / "report.md"))
    for result in results:
        success = next(m["value"] for m in result["metrics"] if m["id"] == "task_success")
        valid = sum(a["status"] == "ok" for a in result["evidence"]["attempts"])
        total = len(result["evidence"]["attempts"])
        print(result["benchmark"]["taskSet"] + ": " + str(success) + "% task success; " + str(valid) + "/" + str(total) + " valid responses.")
    print("Review both files. No upload occurred.")
    print("To preview the result locally, open " + SUBMIT_URL + " and select the result.json file above.")
    print("To submit for review, sign in or create an account and verify your email. See report.md for steps.")
    print("For a plain JSON copy, run this kit with --print-json followed by the quoted result.json path.")
    return 0


def print_json(path):
    with Path(path).expanduser().open("rb") as source:
        raw = source.read(2 * MAX_RESULT_BYTES + 1)
    if len(raw) > 2 * MAX_RESULT_BYTES:
        raise ValueError("Result file is too large for this kit's one/two-record output.")
    value = json.loads(raw, parse_constant=lambda _: (_ for _ in ()).throw(ValueError("Non-finite JSON is not supported.")))
    records = value if isinstance(value, list) else [value]
    if not 1 <= len(records) <= 2 or any(not isinstance(r, dict) or r.get("schemaVersion") != 1 or "evidence" not in r or "stack" not in r for r in records):
        raise ValueError("Select the result.json file generated by this kit.")
    key = os.environ.get("HARNESSARY_MODEL_API_KEY")
    if contains_credential(value, key):
        raise ValueError("The selected JSON contains the configured credential; it will not be printed.")
    print(json.dumps(value, ensure_ascii=True, indent=2, allow_nan=False))
    return 0


def parser():
    p = argparse.ArgumentParser(description="Harnessary public local test kit. Plan offline; run only after explicit confirmation; save locally; never upload.",
                                epilog="Try paired list for the five local diagnostics. Download instructions and full source: https://harnessary.com/test/audit. No pip install is needed.")
    p.add_argument("command", nargs="?", choices=("start", "run", "plan"), default="start", help="start: guided wizard (default); run: explicit flags; plan: offline recipe")
    p.add_argument("--version", action="version", version="Harnessary Bench " + RELEASE["version"])
    p.add_argument("--kit-version", action="version", version=VERSION, help="Portable package version used in receipts")
    p.add_argument("--plan", action="store_true", help="Show the complete offline recipe; no model ID, network, or output file needed")
    p.add_argument("--print-json", metavar="RESULT_FILE", help="Print a local kit result JSON for copying; makes no requests")
    p.add_argument("--suite", choices=("chat", "tools", "both"), default="chat")
    p.add_argument("--endpoint", default=DEFAULT_ENDPOINT, help="Already-running loopback /v1 URL; default %(default)s")
    p.add_argument("--api-model", help="Exact model ID accepted by your endpoint")
    p.add_argument("--model-name", help="Actual model name, or unknown (falls back to the declared endpoint ID)")
    p.add_argument("--model-revision", help="Actual revision/checkpoint, or explicitly unknown")
    p.add_argument("--engine-name", help="Actual inference engine, or explicitly unknown")
    p.add_argument("--engine-revision", help="Actual engine revision/version, or explicitly unknown")
    p.add_argument("--placement", choices=("local", "unknown"), help="local only if inference really runs on this computer")
    p.add_argument("--repeats", type=int, default=1, help="1–5, default %(default)s")
    p.add_argument("--max-tokens", type=int, default=128, help="Requested response limit 1–4096, default %(default)s")
    p.add_argument("--timeout", type=int, default=30, help="Socket-operation timeout 1–300 seconds, default %(default)s; not total duration")
    p.add_argument("--output-dir", help="Create this new directory with result.json and report.md; default timestamped directory")
    p.add_argument("--confirm-run", action="store_true", help="Explicit permission for run mode to send the displayed requests and save results")
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.print_json:
            return print_json(args.print_json)
        identity = archive_identity()
        validate_options(args)
        if args.plan or args.command == "plan":
            show_plan(args, identity, detailed=True)
            return 0
        if args.command == "start":
            wizard(args)
        validate_options(args, require_identity=True)
        destination = output_directory(args)
        if destination.exists():
            raise ValueError("The output directory already exists. Select a new --output-dir; no requests were sent.")
        if not destination.parent.is_dir():
            raise ValueError("The output directory's parent must already exist; no requests were sent.")
        show_plan(args, identity, destination)
        if args.command == "start":
            while True:
                choice = ask("Type RUN to start, PLAN to inspect every payload, or CANCEL", "CANCEL")
                if choice == "PLAN":
                    show_plan(args, identity, destination, detailed=True)
                    continue
                if choice == "RUN":
                    break
                print("Cancelled. No requests were sent and no output files were created.")
                return 0
        elif not args.confirm_run:
            raise ValueError("No requests were sent. To execute this reviewed plan, repeat the command with --confirm-run.")
        return run_and_save(args, identity, destination)
    except KeyboardInterrupt:
        print("\nStopped by you. No upload occurred; an interrupted run may leave an empty output directory.", file=sys.stderr)
        return 130
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        # Do not echo arbitrary OS paths or endpoint response bodies in error text.
        if isinstance(exc, OSError):
            message = "Could not read/write the requested local file or directory. Check the path and permissions. No upload occurred."
        elif isinstance(exc, (KeyError, zipfile.BadZipFile)):
            message = "The test kit is incomplete or inconsistent. Download and verify a fresh copy."
        else:
            message = str(exc)
        key = os.environ.get("HARNESSARY_MODEL_API_KEY")
        if key:
            message = message.replace(key, "[credential omitted]")
        print("Harnessary: " + message, file=sys.stderr)
        return 2
