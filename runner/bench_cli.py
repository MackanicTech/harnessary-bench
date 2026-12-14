"""Standalone Harnessary Bench: prepare, run, monitor, pause and recover locally."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import secrets
import sys

import bench_runtime as runtime
import benchmark_suite as suite
from resource_paths import bench_release

VERSION = bench_release()["version"]
COMMANDS = {"memory","ranked","paired","init", "doctor", "prepare", "plan", "run", "monitor", "status", "pause", "resume", "stop", "score", "reprocess", "export-diagnostics", "export-submission", "diagnose", "dashboard", "calibrate", "history", "_worker"}


def emit(value):
    print(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False))


def _config_args(parser):
    parser.add_argument("--config", default="harnessary.json", help="Reviewed versioned local config")
    parser.add_argument("--preset", choices=("quick", "standard", "extended", "full"))


def _run_args(parser):
    parser.add_argument("run_directory", nargs="?", help="Retained run directory; defaults to latest run in this workspace")
    parser.add_argument("--run-dir", help="Retained run directory")


def parser():
    result = argparse.ArgumentParser(prog="harnessary", description=__doc__)
    result.add_argument("--version", action="version", version="Harnessary Bench " + VERSION)
    commands = result.add_subparsers(dest="command", required=True)
    import bench_memory
    bench_memory.add_commands(commands)
    from paired import add_commands
    add_commands(commands)
    import ranked
    ranked.add_commands(commands)
    p = commands.add_parser("init", help="Detect this host and write a reviewable config; no model generation")
    _config_args(p)
    p.add_argument("--endpoint", help="Or set HARNESSARY_ENDPOINT")
    p.add_argument("--api-model", help="Or set HARNESSARY_MODEL")
    p.add_argument("--stack", help="Existing reviewed recipe stack")
    p = commands.add_parser("doctor", help="Check prerequisites and bounded endpoint compatibility")
    _config_args(p); p.add_argument("--offline", action="store_true", help="Inventory only, no endpoint requests")
    p.add_argument("--json", action="store_true")
    p = commands.add_parser("prepare", help="Review or install pinned isolated evaluator environments")
    _config_args(p); p.add_argument("--execute", action="store_true", help="Explicitly install the displayed pinned environments")
    p.add_argument("--offline", action="store_true", help="Use cached packages only; never download")
    p = commands.add_parser("plan", help="Freeze exact selection, identity, readiness and completion estimates")
    _config_args(p); p.add_argument("--output", help="Write the frozen plan to a new file")
    p.add_argument("--json", action="store_true")
    p = commands.add_parser("run", help="Start a benchmark independently of this terminal or agent")
    _config_args(p); p.add_argument("--plan", help="Run an already reviewed frozen plan")
    p.add_argument("--output-dir", help="New directory for this run")
    p.add_argument("--ready-only", action="store_true", help="Explicitly retain blocked cells and run only ready work")
    p.add_argument("--allow-over-budget", action="store_true", help="Accept an estimate above an active-time stop limit")
    p.add_argument("--foreground", action="store_true", help="Run in this terminal; Ctrl+C saves and exits")
    p.add_argument("--offline-checks", action="store_true", help="Skip compatibility request probes; selected benchmarks still call their configured endpoint")
    p.add_argument("--offline", action="store_true", help="Use prepared upstream caches only; local model requests still execute")
    p = commands.add_parser("monitor", help="Attach to a run; P pause, R resume, S save/exit, D diagnostics")
    _run_args(p); p.add_argument("--once", action="store_true"); p.add_argument("--json", action="store_true")
    p.add_argument("--interval", type=float, default=1)
    p = commands.add_parser("status", help="Local machine-readable progress; no account required")
    _run_args(p); p.add_argument("--json", action="store_true")
    for name, help_text in (("pause", "Checkpoint and pause; active deadlines stop"), ("stop", "Save completed observations and exit the supervisor"),
                            ("resume", "Continue a saved/interrupted run with its original identity"), ("score", "Finish scoring using cached inference only")):
        p = commands.add_parser(name, help=help_text); _run_args(p)
        if name in ("resume", "score"):
            p.add_argument("--foreground", action="store_true")
            p.add_argument("--retry-failed", action="store_true", help="Explicitly retain and retry prior failed attempts; does not reset exhausted time budgets")
    p = commands.add_parser("diagnose", help="Explain measured bottlenecks and unavailable stage telemetry")
    _run_args(p); p.add_argument("--json", action="store_true")
    p = commands.add_parser("dashboard", help="Serve a private read-only live dashboard on loopback")
    _run_args(p); p.add_argument("--port", type=int, default=0); p.add_argument("--open", action="store_true")
    p = commands.add_parser("history", help="Compare retained local runs without uploading")
    _run_args(p); p.add_argument("--limit", type=int, default=30)
    p = commands.add_parser("reprocess", help="Reimport retained completed aggregates; no model or evaluator execution")
    _run_args(p); p.add_argument("--output-dir", required=True, help="New directory outside the original run")
    p.add_argument("--cell", action="append", help="Specific cell to reprocess; repeat to select several")
    p.add_argument("--diagnostics-manifest", help="Manifest accompanying an exported diagnostics folder")
    p.add_argument("--allow-redacted", action="store_true", help="Produce diagnostic derivatives only when exported input bytes were redacted")
    p = commands.add_parser("export-diagnostics", help="Collect bounded retained evidence and redact recognized credentials; review locally before sharing")
    _run_args(p); p.add_argument("--output", required=True, help="New ZIP outside the retained run")
    p = commands.add_parser("export-submission", help="Prepare bounded local contribution batches for review; never upload")
    _run_args(p); p.add_argument("--output-dir", required=True, help="New review directory")
    p.add_argument("--reprocessed-dir", help="Optional original-byte-verified artifact reprocessing directory")
    p = commands.add_parser("calibrate", help="Measure 1/2/4/8/16 concurrency and recommend an evaluation setting")
    _config_args(p); p.add_argument("--output"); p.add_argument("--max-seconds", type=float, default=120)
    p = commands.add_parser("_worker", help=argparse.SUPPRESS)
    p.add_argument("--run-dir", required=True); p.add_argument("--resume", action="store_true")
    p.add_argument("--score-only", action="store_true"); p.add_argument("--retry-failed", action="store_true")
    return result


def _latest_path(config=None):
    base = Path(config).resolve().parent if config else Path.cwd()
    return base / ".harnessary" / "latest-run.json"


def find_run(args):
    value = getattr(args, "run_dir", None) or getattr(args, "run_directory", None)
    if value:
        return Path(value).expanduser().resolve()
    pointer = _latest_path()
    if not pointer.is_file() or pointer.is_symlink():
        raise ValueError("No latest run in this workspace; pass --run-dir PATH")
    value = suite.read_json(pointer, 16384)
    return Path(value["runDirectory"])


def _doctor_blockers(report):
    # Prerequisite issues are handled per frozen cell. Endpoint failures are global.
    checks = report.get("checks", [])
    return [c for c in checks if c.get("id") == "endpoint" and c.get("status") in ("failed", "error", "blocked", "unknown")]


def execute(args):
    name = args.command
    if name == "memory":
        import bench_memory
        return bench_memory.execute(args, parser(), execute)
    if name == "ranked":
        import ranked
        return ranked.execute(args)
    if name == "paired":
        from paired import execute as paired_execute
        return paired_execute(args)
    if name == "_worker":
        result = runtime.supervise(args.run_dir, resume=args.resume, score_only=args.score_only, retry_failed=args.retry_failed)
        return 0 if result["state"] in ("completed", "stopped") else 2
    if name in ("init", "doctor", "prepare", "plan", "run", "calibrate"):
        from bench_config import init_config, load_config, compile_config, summarize_plan
        from bench_doctor import doctor, prepare, calibrate_concurrency
    if name == "init":
        value = init_config(args.config, endpoint=args.endpoint, api_model=args.api_model, preset=args.preset or "standard", stack_path=args.stack)
        emit({"config": str(Path(args.config).resolve()), "result": value,
              "next": ["Review the detected host and exact recipe revisions; a local endpoint may forward elsewhere.", "harnessary prepare", "harnessary doctor", "harnessary plan --output suite-plan.json", "harnessary run --plan suite-plan.json"]})
    elif name == "doctor":
        report = doctor(load_config(args.config, preset=args.preset), probe=not args.offline)
        emit(report)
        return 0 if report.get("ready", not _doctor_blockers(report)) else 2
    elif name == "prepare":
        if args.preset:
            raise ValueError("Set depth in the reviewed config before prepare; --preset is supported by plan/run")
        report = prepare(args.config, execute=args.execute, offline=args.offline)
        emit(report)
        if args.execute and any(operation.get("state") != "complete" for operation in report.get("operations", [])):
            return 2
    elif name == "plan":
        plan = compile_config(args.config, preset=args.preset)
        if args.output:
            suite.write_json(args.output, plan)
        emit(summarize_plan(plan))
    elif name == "calibrate":
        report = calibrate_concurrency(load_config(args.config, preset=args.preset), max_seconds=args.max_seconds)
        if args.output:
            suite.write_json(args.output, report)
        emit(report)
    elif name == "run":
        if args.plan and args.preset:
            raise ValueError("A frozen plan already fixes its depth; do not combine --plan with --preset")
        plan = suite.check_plan(suite.read_json(args.plan)) if args.plan else compile_config(args.config, preset=args.preset)
        # Check readiness before sending any probe or creating run state.
        blocked = [c for c in plan["cells"] if not c.get("preflight", {}).get("ready", True)]
        if blocked and not args.ready_only:
            emit(summarize_plan(plan))
            raise ValueError("Selected prerequisites are missing. Prepare them or explicitly use --ready-only; no test started.")
        readiness = {}
        if not args.offline_checks:
            for recipe in plan["recipes"]:
                cells = [c for c in plan["cells"] if c["recipeId"] == recipe["id"] and c.get("preflight", {}).get("ready", True)]
                if not cells:
                    continue
                config = {"schemaVersion": 1, "selection": {"benchmarkIds": list(dict.fromkeys(c["benchmarkId"] for c in cells))}, "recipes": [recipe],
                          "settings": {c["benchmarkId"]: c["settings"] for c in cells}}
                report = doctor(config, probe=True)
                if _doctor_blockers(report):
                    emit(report)
                    raise ValueError("Required endpoint compatibility checks failed; inspect doctor before starting")
                observed = {r["benchmarkId"]: r for r in report["benchmarks"]}
                readiness.update({c["id"]: observed[c["benchmarkId"]] for c in cells})
        path = args.output_dir or str(Path(args.config).resolve().parent / ".harnessary" / "runs" /
                                     (dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(3)))
        root = runtime.create_run(plan, path, ready_only=args.ready_only, allow_over_budget=args.allow_over_budget, readiness=readiness, offline=args.offline)
        runtime.atomic_json(_latest_path(args.config), {"runDirectory": str(root)})
        result = runtime.launch(root, foreground=args.foreground)
        emit(result)
        if not args.foreground:
            print("Monitor: harnessary monitor --run-dir " + json.dumps(str(root)))
        elif result["state"] not in ("completed", "stopped"):
            return 2
    elif name == "status":
        report = runtime.status(find_run(args))
        if args.json:
            emit(report)
        else:
            from bench_monitor import render_status
            print(render_status(report))
    elif name == "monitor":
        if not .1 <= args.interval <= 60:
            raise ValueError("Monitor interval must be between 0.1 and 60 seconds")
        from bench_monitor import monitor
        monitor(find_run(args), interval=args.interval, once=args.once, json_output=args.json)
    elif name in ("pause", "stop"):
        emit(runtime.request_control(find_run(args), name))
    elif name in ("resume", "score"):
        result = runtime.launch(find_run(args), resume=True, foreground=args.foreground,
                                score_only=name == "score", retry_failed=args.retry_failed or name == "score")
        emit(result)
        if args.foreground and result.get("state") not in ("completed", "stopped"):
            return 2
    elif name == "diagnose":
        from bench_monitor import diagnose
        emit(diagnose(find_run(args)))
    elif name == "reprocess":
        from bench_reprocess import reprocess_run
        emit(reprocess_run(find_run(args), args.output_dir, cell_ids=args.cell,
                           diagnostics_manifest=args.diagnostics_manifest, allow_redacted=args.allow_redacted))
    elif name == "export-diagnostics":
        from bench_export import export_diagnostics
        emit(export_diagnostics(find_run(args), args.output))
    elif name == "export-submission":
        from bench_export import export_submission
        emit(export_submission(find_run(args), args.output_dir, reprocessed_dir=args.reprocessed_dir))
    elif name == "history":
        from bench_monitor import history
        emit(history(find_run(args), limit=args.limit))
    elif name == "dashboard":
        if not 0 <= args.port <= 65535:
            raise ValueError("Port must be 0 through 65535")
        from bench_dashboard import serve
        return serve(find_run(args), port=args.port, open_browser=args.open)
    return 0


def main(argv=None):
    args = parser().parse_args(sys.argv[1:] if argv is None else argv)
    try:
        return execute(args)
    except (ValueError, OSError, KeyError, json.JSONDecodeError) as error:
        print(runtime._safe(str(error)), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Monitor detached. A background run keeps running; use stop to save and exit.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
