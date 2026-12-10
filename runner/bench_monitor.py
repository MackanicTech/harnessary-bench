"""Attachable, dependency-free observation of a local Harnessary Bench run.

The monitor never starts a benchmark or uploads evidence. Interactive controls
write requests to the same runtime control channel used by the CLI. Observation
does not require a model server, a Harnessary account, or an agent process.
"""
from __future__ import annotations

import contextlib
import importlib
import json
import math
import os
from pathlib import Path
import re
import select
import shutil
import sys
import time


TERMINAL_STATES = {"complete", "completed", "completed-with-issues", "failed", "cancelled", "stopped", "interrupted", "blocked", "timed-out"}


def _runtime():
    return importlib.import_module((__package__ + "." if __package__ else "") + "bench_runtime")


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _clean(value, limit=500):
    """Keep terminal escapes and configured secrets out of observation output."""
    text = str(value)
    for name, secret in os.environ.items():
        if len(secret) >= 4 and re.search(r"(?:TOKEN|SECRET|PASSWORD|API_KEY|CREDENTIAL)$", name, re.I):
            text = text.replace(secret, "[redacted]")
    text = re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", text)
    return text[:limit]


def duration(seconds):
    if not _number(seconds) or seconds < 0:
        return "unknown"
    seconds = int(round(seconds))
    if seconds < 60:
        return str(seconds) + "s"
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m {seconds:02d}s"
    hours, minutes = divmod(minutes, 60)
    if hours < 48:
        return f"{hours}h {minutes:02d}m"
    days, hours = divmod(hours, 24)
    return f"{days}d {hours:02d}h"


def _progress(snapshot):
    p = snapshot.get("progress") or snapshot.get("counts") or {}
    cells = snapshot.get("cells") or []
    completed = p.get("completed", p.get("complete", sum(c.get("state") in ("complete", "completed") for c in cells)))
    total = p.get("total", len(cells))
    blocked = p.get("blocked", sum(c.get("state") == "blocked" for c in cells))
    failed = p.get("failed", sum(c.get("state") in ("failed", "timed-out") for c in cells))
    return {"completed": completed, "total": total, "blocked": blocked, "failed": failed,
            "pending": p.get("pending", sum(c.get("state") == "pending" for c in cells))}


def _tokens(progress):
    if isinstance(progress.get("tokens"), dict):
        return progress["tokens"]
    return {key: progress.get(field) for key, field in (("input", "promptTokens"), ("output", "completionTokens"), ("reasoning", "reasoningTokens"))}


def render_status(snapshot, width=100):
    """Render a readable snapshot; completion means completed cells, not elapsed budget."""
    width = max(40, min(180, int(width)))
    progress = _progress(snapshot)
    state = _clean(snapshot.get("state", "unknown"))
    completed, total = progress["completed"], progress["total"]
    pct = 100 * completed / total if _number(completed) and _number(total) and total else 0
    lines = ["HARNESSARY BENCH", f"{_clean(snapshot.get('runId', 'Local run'))}  |  {state}", "",
             f"{completed}/{total} completed ({pct:.0f}%)  |  {progress['blocked']} blocked  |  {progress['failed']} failed",
             f"Active {duration(snapshot.get('activeSeconds'))}  |  Paused {duration(snapshot.get('pausedSeconds'))}  |  Elapsed {duration(snapshot.get('elapsedSeconds'))}"]
    eta = snapshot.get("remainingEstimate") or {}
    ready = eta.get("readySeconds", eta.get("seconds"))
    all_selected = eta.get("allSelectedSeconds", eta.get("totalSeconds"))
    if eta.get("unknownIds") or "readyCompletionSeconds" in eta and eta["readyCompletionSeconds"] is None:
        lines.append("Known ready work: " + duration(ready) + " + unestimated stages")
    else:
        lines.append("ETA for ready work: " + duration(ready))
    if progress["blocked"] or eta.get("unknownIds") or all_selected is None:
        lines.append("Successful completion of every selected benchmark: unknown")
    else:
        lines.append("ETA for all selected work: " + duration(all_selected))
    if eta.get("source"):
        lines.append("Estimate basis: " + _clean(eta["source"]))

    gpu = snapshot.get("telemetry") or {}
    gpus = gpu.get("gpus") or []
    lines.append("")
    if not gpus:
        lines.append("GPU utilization / memory: unavailable")
    for row in gpus:
        usage = row.get("utilizationPercent")
        used, capacity = row.get("memoryUsedMiB"), row.get("memoryTotalMiB")
        utilization = f"{usage:.0f}%" if _number(usage) else "unknown"
        memory = f"{used / 1024:.1f} / {capacity / 1024:.1f} GiB" if _number(used) and _number(capacity) else "unknown"
        lines.append(f"{_clean(row.get('name', 'GPU'))}: {utilization} utilization  |  {memory}" + (" (last observation)" if gpu.get("stale") else ""))

    cells = snapshot.get("cells") or []
    current = next((c for c in cells if c.get("cellId") == snapshot.get("currentCellId")), None)
    if current:
        p = current.get("progress") or {}
        phase = p.get("phase", current.get("phase", current.get("state", "running")))
        done, count = p.get("completed"), p.get("total")
        coverage = f"  {done}/{count}" if _number(done) and _number(count) else ""
        lines += ["", "Current: " + _clean(current.get("benchmarkId", current.get("cellId", "unknown"))),
                  "Stage: " + _clean(phase) + coverage]
        tokens = _tokens(p)
        if any(value is not None for value in tokens.values()):
            lines.append("Tokens: " + ", ".join(key + " " + (str(tokens.get(key)) if tokens.get(key) is not None else "unknown") for key in ("input", "output", "reasoning")))
        rate = p.get("outputTokensPerSecond")
        if _number(rate):
            lines.append(f"Observed evaluation output throughput: {rate:.1f} tok/s (not single-user latency)")

    lines += ["", "BENCHMARK                         RECIPE             STATE          PROGRESS"]
    for cell in cells:
        p = cell.get("progress") or {}
        count = f"{p.get('completed')}/{p.get('total')}" if _number(p.get("completed")) and _number(p.get("total")) else _clean(p.get("phase", ""), 24)
        lines.append(f"{_clean(cell.get('benchmarkId', cell.get('cellId', '?')), 32):32}  {_clean(cell.get('recipeId', ''), 16):16}  {_clean(cell.get('state', '?'), 13):13}  {count}")
        if cell.get("coverageState") == "incomplete":
            lines.append("  Duration coverage incomplete; review the stop reason and request budget.")
        outcomes = cell.get("stageOutcomes") or {}
        if outcomes.get("import") == "failed" and outcomes.get("execution") == "complete":
            lines.append("  Evaluation completed; result import failed. Use reprocess on retained artifacts.")
    warnings = list(snapshot.get("warnings") or [])
    if warnings:
        lines += ["", "NOTICES"] + ["* " + _clean(w) for w in warnings[:8]]
    lines += ["", "P pause  R resume  S save & exit  L log locations  D diagnostics  Q detach"]
    return "\n".join(line[:width] for line in lines)


def _finding(code, severity, summary, evidence=None, action=None):
    return {"code": code, "severity": severity, "summary": summary,
            "evidence": evidence or {}, "action": action}


def diagnose(run_dir, snapshot=None):
    """Explain only measured problems; absent telemetry is never fabricated."""
    snapshot = _runtime().status(run_dir) if snapshot is None else snapshot
    findings = []
    cells = snapshot.get("cells") or []
    eta = snapshot.get("remainingEstimate") or {}
    blocked = [c for c in cells if c.get("state") == "blocked" or (c.get("preflight") or {}).get("ready") is False]
    if blocked:
        findings.append(_finding("unmet-prerequisites", "warning", f"{len(blocked)} selected benchmark cells cannot currently run.",
                                 {"benchmarkIds": sorted({c.get("benchmarkId", "unknown") for c in blocked}),
                                  "issues": [_clean(issue) for c in blocked for issue in (c.get("issues") or (c.get("preflight") or {}).get("issues") or [])][:30]},
                                 "Run harnessary doctor, prepare the reported requirements, and compile a new plan. Use --ready-only only when intentionally accepting incomplete suite coverage."))
    for cell in cells:
        estimate = cell.get("estimate") or {}
        planned = estimate.get("totalSeconds", estimate.get("knownSeconds"))
        budget = cell.get("timeoutSeconds", cell.get("budgetSeconds"))
        if _number(planned) and _number(budget) and planned > budget:
            findings.append(_finding("estimate-exceeds-budget", "warning", "Estimated work exceeds its active execution budget.",
                                     {"cellId": cell.get("cellId"), "benchmarkId": cell.get("benchmarkId"), "estimatedSeconds": planned, "budgetSeconds": budget},
                                     "Choose a diagnostic depth or increase the configured budget and compile a new plan. The stop limit is not a successful-completion estimate."))
        elapsed = cell.get("activeSeconds")
        if cell.get("state") in ("complete", "completed") and _number(elapsed) and _number(planned) and planned > 5 and elapsed > planned * 1.8:
            findings.append(_finding("slower-than-estimate", "notice", "A completed benchmark exceeded the upper planning scenario.",
                                     {"cellId": cell.get("cellId"), "observedActiveSeconds": elapsed, "estimatedSeconds": planned, "ratio": round(elapsed / planned, 3)},
                                     "Review measured generation, evaluator, and setup timings; calibrate this recipe before its next run."))
        p = cell.get("progress") or {}
        retries = p.get("retries")
        if _number(retries) and retries > 0:
            findings.append(_finding("request-retries", "notice", "Recorded request retries add evaluation overhead.",
                                     {"cellId": cell.get("cellId"), "retries": retries},
                                     "Inspect local request logs for endpoint errors or timeouts before increasing concurrency."))
        tokens = _tokens(p)
        reasoning, output = tokens.get("reasoning"), tokens.get("output")
        if _number(reasoning) and _number(output) and output > 0 and reasoning / output >= .75:
            findings.append(_finding("reasoning-token-share", "notice", "Reasoning tokens account for at least 75% of the reported output tokens.",
                                     {"cellId": cell.get("cellId"), "reasoningTokens": reasoning, "outputTokens": output},
                                     "Review reasoning settings and output ceilings as a separate recipe; changing them affects quality and comparison identity."))
    if eta.get("unknownIds") or blocked:
        findings.append(_finding("completion-time-unknown", "notice", "The ETA for ready work does not establish completion time for the entire suite.",
                                 {"unknownIds": eta.get("unknownIds", []), "blockedCells": len(blocked)},
                                 "Resolve blocked prerequisites and unmeasured stages before relying on a full-suite ETA."))

    telemetry = snapshot.get("telemetry") or {}
    samples = telemetry.get("history") or telemetry.get("samples") or []
    # An instant reading cannot establish sustained underutilization. Keep the
    # sample count and span explicit, and do not infer a scheduling cause.
    by_gpu = {}
    for sample in samples:
        if not isinstance(sample, dict) or sample.get("phase") not in ("generation", "inference", "decode", "prefill"):
            continue
        for gpu in sample.get("gpus", [sample]):
            if not isinstance(gpu, dict) or not _number(gpu.get("utilizationPercent")):
                continue
            key = str(gpu.get("index", gpu.get("name", "GPU")))
            by_gpu.setdefault(key, []).append({"utilizationPercent": gpu["utilizationPercent"],
                                              "elapsedSeconds": sample.get("elapsedSeconds")})
    for gpu_id, observations in by_gpu.items():
        if len(observations) < 5:
            continue
        clocks = [s.get("elapsedSeconds") for s in observations]
        span = max(clocks) - min(clocks) if all(_number(t) for t in clocks) else None
        mean = sum(s["utilizationPercent"] for s in observations) / len(observations)
        if span is not None and span >= 10 and mean < 35:
            findings.append(_finding("low-observed-gpu-utilization", "notice", "A local GPU had low utilization across multiple evaluation inference-stage samples.",
                                     {"id": _clean(gpu_id), "meanUtilizationPercent": round(mean, 2), "samples": len(observations), "observedSpanSeconds": span},
                                     "Confirm that inference runs on this GPU, then check CPU/offload/disk bottlenecks and compare measured concurrency levels. GPU samples alone do not identify scheduling overhead."))
    stages = snapshot.get("stages") or []
    measured = []
    for row in stages:
        if not isinstance(row, dict):
            continue
        seconds = row.get("activeSeconds", row.get("seconds"))
        if _number(seconds):
            measured.append({"stage": _clean(row.get("stage", row.get("name", row.get("phase", "unknown")))), "seconds": seconds,
                             "basis": _clean(row.get("basis", row.get("source", "observed-stage-wall-time")))})
    known = {s["stage"] for s in measured}
    expected = ["environment", "dataset", "engine-initialization", "endpoint-validation", "prefill", "reasoning", "decode", "scheduling", "agent-tools", "scoring", "result-processing"]
    missing = [stage for stage in expected if stage not in known]
    if not telemetry.get("available"):
        findings.append(_finding("gpu-telemetry-unavailable", "info", "GPU telemetry is unavailable; utilization and GPU idle time remain unknown.", action="Install/configure the supported local GPU telemetry utility if these measurements are needed."))
    findings.append(_finding("timing-boundaries", "info", "Evaluation throughput describes completed benchmark work. It is not single-user answer latency.", action="Use matched latency probes for user experience; use throughput and reliable completion to tune evaluation concurrency."))
    return {"format": "harnessary-diagnostics-v1", "runId": snapshot.get("runId"), "state": snapshot.get("state"),
            "findings": findings, "measuredStages": measured, "unknownStages": missing,
            "note": "Stage wall times may overlap and must not be added unless their measurement boundaries establish a disjoint partition. Unobserved engine internals are unknown."}


def history(run_dir, limit=30):
    """Inspect nearby local runs without recursively searching unrelated folders."""
    root = Path(run_dir).expanduser().resolve()
    limit = max(1, min(100, int(limit)))
    candidates = [root]
    try:
        siblings = list(root.parent.iterdir())[:1000]
        siblings = [p for p in siblings if p != root and not p.is_symlink() and p.is_dir() and (p / "plan.json").is_file() and not (p / "plan.json").is_symlink()]
        candidates += sorted(siblings, key=lambda p: p.stat().st_mtime, reverse=True)[:limit - 1]
    except OSError:
        pass
    rows = []
    for path in candidates:
        try:
            snapshot = _runtime().status(path)
        except (OSError, ValueError, KeyError):
            continue
        summary = {key: snapshot.get(key) for key in ("runId", "state", "startedAt", "updatedAt", "activeSeconds", "elapsedSeconds", "pausedSeconds")}
        summary["progress"] = _progress(snapshot)
        summary["recipes"] = sorted({c.get("recipeId", "unknown") for c in snapshot.get("cells", [])})
        summary["cells"] = []
        for cell in snapshot.get("cells", []):
            if cell.get("state") not in ("complete", "completed"):
                continue
            row = {k: cell.get(k) for k in ("benchmarkId", "recipeId", "state", "activeSeconds", "protocolSha256", "recipeSha256")}
            row["metrics"] = [{k: metric.get(k) for k in ("id", "value", "unit", "sampleSize")} for metric in cell.get("metrics", []) if isinstance(metric, dict)][:128]
            summary["cells"].append(row)
        rows.append(summary)
    return rows


def tail_logs(run_dir, snapshot=None, lines=24):
    """Show a bounded private log tail only on an explicit terminal request."""
    root = Path(run_dir).expanduser().resolve()
    snapshot = _runtime().status(root) if snapshot is None else snapshot
    cells = snapshot.get("cells") or []
    current = next((c for c in cells if c.get("cellId") == snapshot.get("currentCellId")), None)
    if current is None:
        current = next((c for c in reversed(cells) if c.get("attemptCount", 0)), None)
    candidates = []
    if current and re.fullmatch(r"[A-Za-z0-9_-]{1,180}", str(current.get("cellId"))):
        attempt_number = current.get("attemptCount", 0)
        if type(attempt_number) is int and 0 < attempt_number < 1000000:
            attempt = root / current["cellId"] / "attempts" / str(attempt_number).zfill(4)
            for path in (attempt / "upstream").glob("stage-*.log"):
                if re.fullmatch(r"stage-[0-9]+\.log", path.name):
                    candidates.append(path)
            candidates.append(attempt / "process.log")
    candidates.append(root / "supervisor.log")
    safe = []
    for path in candidates:
        if path.is_file() and not path.is_symlink() and not any(parent.is_symlink() for parent in path.parents if parent != root.parent):
            safe.append(path)
    if not safe:
        return {"path": None, "lines": [], "note": "No retained process log is available yet."}
    path = max(safe, key=lambda p: p.stat().st_mtime_ns)
    with path.open("rb") as stream:
        stream.seek(0, 2)
        offset = max(0, stream.tell() - 32768)
        stream.seek(offset)
        raw = stream.read(32768)
    text = raw.decode("utf-8", errors="replace").splitlines()
    if offset and text:
        text = text[1:]
    return {"path": path.relative_to(root).as_posix(), "lines": [_clean(line, 200) for line in text[-max(1, min(100, int(lines))):]],
            "note": "Private local log excerpt; review before sharing."}


@contextlib.contextmanager
def _keyboard(enabled):
    previous = None
    if enabled and os.name == "posix":
        import termios
        import tty
        previous = termios.tcgetattr(sys.stdin.fileno())
        tty.setcbreak(sys.stdin.fileno())
    try:
        yield
    finally:
        if previous is not None:
            import termios
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, previous)


def _key(timeout):
    if os.name == "nt":
        import msvcrt
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if msvcrt.kbhit():
                return msvcrt.getwch().lower()
            time.sleep(min(.05, max(0, deadline - time.monotonic())))
        return None
    readable, _, _ = select.select([sys.stdin], [], [], timeout)
    return sys.stdin.read(1).lower() if readable else None


def monitor(run_dir, interval=1.0, once=False, json_output=False, stream=None):
    """Attach to a run. Noninteractive output is one snapshot unless explicitly watched."""
    if not _number(interval) or not .1 <= interval <= 60:
        raise ValueError("Monitor interval must be between 0.1 and 60 seconds")
    stream = sys.stdout if stream is None else stream
    interactive = bool(stream.isatty() and sys.stdin.isatty() and not json_output and not once)
    # Pipes and CI should terminate predictably; consumers wanting a stream can
    # use the local status API or repeat status --json.
    once = once or not interactive
    runtime = _runtime()
    notice = ""
    snapshot = {}
    try:
        with _keyboard(interactive):
            while True:
                snapshot = runtime.status(run_dir)
                if json_output:
                    stream.write(json.dumps(snapshot, ensure_ascii=False, allow_nan=False, indent=2) + "\n")
                else:
                    if interactive:
                        stream.write("\x1b[2J\x1b[H")
                    stream.write(render_status(snapshot, shutil.get_terminal_size((100, 30)).columns) + "\n")
                    if notice:
                        stream.write("\n" + notice + "\n")
                stream.flush()
                if once or snapshot.get("state") in TERMINAL_STATES:
                    return snapshot
                key = _key(interval)
                if key in ("q", "\x03"):
                    return snapshot
                if key in ("p", "r", "s"):
                    action = {"p": "pause", "r": "resume", "s": "stop"}[key]
                    try:
                        runtime.request_control(run_dir, action)
                        notice = {"pause": "Pause requested; waiting for the runner to acknowledge.", "resume": "Resume requested; waiting for the runner to acknowledge.", "stop": "Save and exit requested. Completed checkpoints remain on disk; observe stopped before shutting down."}[action]
                    except (OSError, ValueError) as exc:
                        notice = _clean(str(exc))
                elif key == "d":
                    report = diagnose(run_dir, snapshot=snapshot)
                    notice = "Diagnostics:\n" + "\n".join("* " + finding["summary"] for finding in report["findings"])
                elif key == "l":
                    try:
                        log = tail_logs(run_dir, snapshot=snapshot)
                        notice = ("Log: " + _clean(log["path"]) + "\n" if log["path"] else "") + "\n".join(log["lines"]) + "\n" + log["note"]
                    except (OSError, ValueError):
                        notice = "The local log changed while reading; press L to try again."
    except KeyboardInterrupt:
        # Detaching must never cancel a run accidentally.
        return snapshot

