"""Durable, account-free benchmark supervisor and local control protocol.

Only the supervisor launches evaluators. Monitors and agents can exit without
ending a run. SQLite commits state and events together; an OS lock prevents two
supervisors, including after a crash. Deadlines count active evaluator time.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import zipfile

import benchmark_suite as suite

FORMAT = "harnessary-status-v1"
TERMINAL = {"complete", "failed", "timed-out", "blocked"}
RUN_TERMINAL = {"completed", "completed-with-issues", "failed", "stopped", "interrupted"}


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _safe(value):
    # Do not let secrets echoed by a server/subprocess enter public status/events.
    if isinstance(value, dict):
        return {str(k): _safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_safe(v) for v in value]
    if isinstance(value, str):
        for key, secret in os.environ.items():
            if secret and len(secret) >= 4 and any(t in key for t in ("TOKEN", "PASSWORD", "SECRET", "API_KEY")):
                value = value.replace(secret, "[redacted]")
        return value[:4000]
    return value


def atomic_json(path, value):
    path = Path(path)
    if path.is_symlink():
        raise ValueError("Refusing a symlink state file")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = path.with_name(path.name + "." + secrets.token_hex(6) + ".tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write((_json(value) + "\n").encode())
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
        if os.name == "posix":
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        temp.unlink(missing_ok=True)


def _root(run_dir):
    path = Path(run_dir).expanduser()
    if path.is_symlink():
        raise ValueError("Run directory must not be a symlink")
    path = path.resolve()
    if not (path / "runtime.sqlite3").is_file():
        raise ValueError("No observable Harnessary run here; supply --run-dir or start a run")
    for name in ("runtime.sqlite3", "runtime.lock", "plan.json"):
        if (path / name).is_symlink():
            raise ValueError("Run state must not be symlinked")
    return path


def _connect(root, readonly=False):
    path = Path(root) / "runtime.sqlite3"
    db = sqlite3.connect(path.as_uri() + ("?mode=ro" if readonly else "?mode=rw"), uri=True, timeout=10)
    db.row_factory = sqlite3.Row
    if not readonly:
        db.execute("PRAGMA synchronous=FULL")
    return db


@contextlib.contextmanager
def exclusive(root, filename="runtime.lock"):
    """Kernel releases this lock on exit, reboot, or SIGKILL; never delete it."""
    path = Path(root) / filename
    if path.is_symlink():
        raise ValueError("Symlink supervisor lock refused")
    with path.open("a+b") as stream:
        try:
            if os.name == "posix":
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                import msvcrt
                if path.stat().st_size == 0:
                    stream.write(b"0"); stream.flush()
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except (BlockingIOError, OSError):
            raise ValueError("This run already has an active supervisor") from None
        try:
            yield
        finally:
            if os.name == "posix":
                fcntl.flock(stream, fcntl.LOCK_UN)
            else:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def is_active(run_dir):
    try:
        with exclusive(_root(run_dir)):
            return False
    except ValueError as error:
        if "active supervisor" in str(error):
            return True
        raise


def _get(db):
    row = db.execute("SELECT value FROM state WHERE id=1").fetchone()
    if row is None:
        raise ValueError("Incomplete runtime state")
    return json.loads(row[0])


def _save(db, state, kind=None, cell_id=None, details=None):
    state["updatedAt"] = suite.stamp()
    with db:
        db.execute("UPDATE state SET value=? WHERE id=1", (_json(state),))
        if kind:
            db.execute("INSERT INTO events(time,type,cell_id,details) VALUES(?,?,?,?)",
                       (state["updatedAt"], kind, cell_id, _json(_safe(details or {}))))


def create_run(plan, run_dir, ready_only=False, allow_over_budget=False, readiness=None, offline=False):
    suite.check_plan(plan)
    readiness = readiness or {}
    def is_ready(cell):
        return cell.get("preflight", {}).get("ready", True) and readiness.get(cell["id"], {}).get("ready", True)
    blocked = [c for c in plan["cells"] if not is_ready(c)]
    over = [c for c in plan["cells"] if c["estimate"].get("knownSeconds", 0) > c["timeoutSeconds"]
            and is_ready(c)]
    if blocked and not ready_only:
        raise ValueError(f"{len(blocked)} selected benchmark cells have unmet prerequisites. Run doctor/prepare, or explicitly use --ready-only. No benchmark started.")
    if len(blocked) == len(plan["cells"]):
        raise ValueError("No selected benchmark is ready. Run doctor and prepare first.")
    if over and not allow_over_budget:
        raise ValueError("Estimated work exceeds the configured active-time budget: " + ", ".join(c["benchmarkId"] for c in over)
                         + ". Increase the configured budget, choose a smaller depth, or explicitly use --allow-over-budget.")
    dest = Path(run_dir).expanduser()
    if dest.exists() or dest.is_symlink():
        raise ValueError("Run directory already exists; use resume for a retained run")
    dest.mkdir(parents=True, mode=0o700)
    dest = dest.resolve()
    atomic_json(dest / "plan.json", plan)
    atomic_json(dest / "preflight.json", _safe(readiness))
    now = suite.stamp()
    state = {"format": FORMAT, "schemaVersion": 1, "runId": dest.name, "planSha256": suite.digest(plan),
             "state": "ready", "startedAt": now, "updatedAt": now, "finishedAt": None,
             "activeSeconds": 0.0, "pausedSeconds": 0.0, "currentCellId": None, "pid": None,
             "readyOnly": ready_only, "allowOverBudget": allow_over_budget, "offline": offline, "heartbeatAt": None,
             "cells": [], "warnings": [], "telemetry": {"available": False, "gpus": [], "sampledAt": None},
             "stages": []}
    for cell in plan["cells"]:
        ready = is_ready(cell)
        state["cells"].append({"cellId": cell["id"], "benchmarkId": cell["benchmarkId"], "recipeId": cell["recipeId"],
                               "repeat": cell["repeat"], "state": "pending" if ready else "blocked",
                               "activeSeconds": 0.0, "attemptCount": 0, "timeoutSeconds": cell["timeoutSeconds"],
                               "estimate": cell["estimate"], "issues": list(dict.fromkeys(cell.get("preflight", {}).get("issues", []) + readiness.get(cell["id"], {}).get("issues", []))),
                               "progress": {"completed": 0, "total": None, "phase": "pending"}})
    db = sqlite3.connect(dest / "runtime.sqlite3")
    try:
        db.executescript("PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL;"
                         "CREATE TABLE state(id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL);"
                         "CREATE TABLE events(seq INTEGER PRIMARY KEY AUTOINCREMENT,time TEXT NOT NULL,type TEXT NOT NULL,cell_id TEXT,details TEXT NOT NULL);"
                         "CREATE TABLE controls(seq INTEGER PRIMARY KEY AUTOINCREMENT,action TEXT NOT NULL,time TEXT NOT NULL,handled INTEGER DEFAULT 0);")
        db.execute("INSERT INTO state VALUES(1,?)", (_json(state),))
        db.execute("INSERT INTO events(time,type,details) VALUES(?,?,?)", (now, "run.created", _json({"cells": len(plan["cells"]), "readyOnly": ready_only})))
        db.commit()
    finally:
        db.close()
    try:
        os.chmod(dest / "runtime.sqlite3", 0o600)
    except OSError:
        pass
    for row in state["cells"]:
        if row["state"] == "blocked":
            folder = dest / row["cellId"]
            folder.mkdir(mode=0o700)
            _receipt(dest, state, row, "blocked", "requirements")
    write_reports(dest)
    return dest


def _receipt(root, state, row, outcome, reason=None, attempt=None):
    folder = root / row["cellId"]
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    value = {"cellId": row["cellId"], "planSha256": state["planSha256"], "state": outcome,
             "reason": reason, "startedAt": row.get("startedAt", state["startedAt"]), "finishedAt": suite.stamp(),
             "wallMs": round(row["activeSeconds"] * 1000), "activeSeconds": row["activeSeconds"],
             "attemptCount": row["attemptCount"], "runSha256": row.get("runSha256"), "issues": row.get("issues", [])}
    if row.get("stageOutcomes"):
        value["stages"] = row["stageOutcomes"]
    if row.get("recovery"):
        value["recovery"] = row["recovery"]
    if row.get("coverageState"):
        value["coverageState"] = row["coverageState"]
    atomic_json(folder / "receipt.json", value)
    if attempt is not None:
        atomic_json(attempt / "attempt-receipt.json", value)


def events(run_dir, after=0, limit=500):
    root = _root(run_dir)
    if type(after) is not int or after < 0:
        raise ValueError("Event cursor must be a nonnegative integer")
    with contextlib.closing(_connect(root, readonly=True)) as db:
        return [{"seq": r["seq"], "time": r["time"], "type": r["type"], "cellId": r["cell_id"], "details": json.loads(r["details"])}
                for r in db.execute("SELECT * FROM events WHERE seq>? ORDER BY seq LIMIT ?", (after, min(2000, max(1, limit))))]


class _ControlUnavailable(ValueError):
    """The supervisor completed or exited before accepting a control."""


def request_control(run_dir, action):
    if action not in ("pause", "resume", "stop"):
        raise ValueError("Unknown run control")
    root = _root(run_dir)
    if not is_active(root):
        raise _ControlUnavailable("No active supervisor. Use harnessary resume to restart a saved or interrupted run.")
    with contextlib.closing(_connect(root)) as db, db:
        state = _get(db)
        if state["state"] in RUN_TERMINAL:
            raise _ControlUnavailable("Run has ended; use resume for unfinished work")
        cursor = db.execute("INSERT INTO controls(action,time) VALUES(?,?)", (action, suite.stamp()))
        return {"accepted": True, "action": action, "requestId": cursor.lastrowid, "runId": state["runId"], "note": "Requested; inspect status for acknowledgment."}


def _controls(db):
    with db:
        rows = db.execute("SELECT seq,action FROM controls WHERE handled=0 ORDER BY seq").fetchall()
        if rows:
            db.execute("UPDATE controls SET handled=1 WHERE seq<=?", (rows[-1]["seq"],))
    return [row["action"] for row in rows]


def _progress(root, row):
    path = root / row["cellId"] / "checkpoint" / "progress.json"
    if path.is_file() and not path.is_symlink():
        try:
            value = suite.read_json(path, 256 * 1024)
            if isinstance(value, dict):
                row["progress"] = _safe(value)
        except (OSError, ValueError):
            pass  # An atomic writer can be replaced between stat/read on Windows.


def _remaining(state):
    remaining = [r for r in state["cells"] if r["state"] not in TERMINAL]
    blocked = [r["benchmarkId"] for r in state["cells"] if r["state"] == "blocked"]
    failed = [r["benchmarkId"] for r in state["cells"] if r["state"] in ("failed", "timed-out")]
    unknown, over_budget, known, stop_budget = [], [], 0.0, 0.0
    observations = {}
    for row in state["cells"]:
        if row["state"] == "complete":
            observations.setdefault((row["recipeId"], row["benchmarkId"]), []).append(row["activeSeconds"])
    for row in remaining:
        estimate = row.get("estimate", {})
        observed = observations.get((row["recipeId"], row["benchmarkId"]))
        progress = row.get("progress", {})
        complete, total = progress.get("completed"), progress.get("total")
        # Only matched completed outcomes calibrate successful completion.
        if observed:
            target = sum(observed) / len(observed)
            remaining_seconds = max(0, target - row["activeSeconds"])
        elif isinstance(complete, (int, float)) and isinstance(total, (int, float)) and complete > 0 and total >= complete and row["activeSeconds"] > 0:
            remaining_seconds = row["activeSeconds"] / complete * (total - complete)
            if progress.get("phase") not in ("complete", "scoring-complete"):
                unknown.append(row["benchmarkId"] + ":remaining-stages")
        else:
            remaining_seconds = max(0, estimate.get("knownSeconds", 0) - row["activeSeconds"])
            if not estimate.get("complete"):
                unknown.append(row["benchmarkId"])
        known += remaining_seconds
        budget = max(0, row.get("timeoutSeconds", 0) - row["activeSeconds"])
        stop_budget += budget
        if remaining_seconds > budget:
            over_budget.append(row["benchmarkId"])
    return {"readySeconds": round(known, 3), "knownSeconds": round(known, 3),
            "readyCompletionSeconds": None if unknown or over_budget else round(known, 3),
            "allSelectedSeconds": None if blocked or failed or unknown or over_budget else round(known, 3),
            "remainingActiveBudgetSeconds": round(stop_budget, 3), "overBudgetIds": sorted(set(over_budget)),
            "unknownIds": sorted(set(unknown)), "blockedIds": sorted(set(blocked)), "failedIds": sorted(set(failed)),
            "source": "completed-matched-cells-and-observed-progress" if observations else "frozen-assumptions-and-observed-progress",
            "intervalKind": "rough-scenario-range", "note": "Ready work only. Blocked, failed, unknown, or over-budget tests prevent estimating successful completion of the entire selection. Active stop budgets are separate from successful-completion estimates. Paused time is excluded."}


def status(run_dir):
    root = _root(run_dir)
    with contextlib.closing(_connect(root, readonly=True)) as db:
        state = _get(db)
        state["eventCursor"] = db.execute("SELECT COALESCE(MAX(seq),0) FROM events").fetchone()[0]
    plan = suite.check_plan(suite.read_json(root / "plan.json"), current=False)
    if suite.digest(plan) != state["planSha256"]:
        raise ValueError("Frozen plan changed; retained checkpoint identity is invalid")
    active = is_active(root)
    state["supervisorActive"] = active
    if not active and state["state"] in ("running", "pausing", "stopping", "paused"):
        state["state"] = "interrupted"
    for row in state["cells"]:
        _progress(root, row)
        if row["state"] == "running" and not active:
            row["state"] = "interrupted"
        if row["state"] == "complete":
            path = root / row["cellId"] / "run.json"
            if path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != row.get("runSha256"):
                raise ValueError("Completed result changed: " + row["cellId"])
            run = suite.read_json(path, 256 * 1024)
            row.update(metrics=run["metrics"], protocolSha256=suite.digest(run["benchmark"]),
                       recipeSha256=run["evidence"]["recipeSha256"], resultPath=row["cellId"] + "/run.json")
    counts = {name: sum(r["state"] == name for r in state["cells"]) for name in ("complete", "blocked", "failed", "timed-out", "pending", "running", "paused", "interrupted")}
    state["progress"] = {"completed": counts["complete"], "total": len(state["cells"]), "blocked": counts["blocked"],
                         "failed": counts["failed"] + counts["timed-out"], "pending": counts["pending"] + counts["paused"] + counts["interrupted"], "running": counts["running"]}
    state["remainingEstimate"] = _remaining(state)
    start = dt.datetime.fromisoformat(state["startedAt"].replace("Z", "+00:00"))
    finish = dt.datetime.fromisoformat(state["finishedAt"].replace("Z", "+00:00")) if state.get("finishedAt") else dt.datetime.now(dt.timezone.utc)
    state["elapsedSeconds"] = max(0.0, (finish - start).total_seconds())
    state["inactiveSeconds"] = max(0.0, state["elapsedSeconds"] - state["activeSeconds"])
    if not active:
        state["telemetry"] = {**state["telemetry"], "stale": True}
    state["measurementNote"] = "Evaluation throughput and per-request latency are separate. Missing engine telemetry stays unknown. Checkpoint replay is not new measured throughput."
    return state


class Telemetry:
    def __init__(self):
        self.value = {"available": False, "gpus": [], "sampledAt": None, "reason": "GPU telemetry unavailable"}
        self.history = []
        self.context = {"phase": "idle", "cellId": None, "elapsedSeconds": 0.0}
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()

    def close(self):
        self.stop_event.set()
        self.thread.join(timeout=4)

    def _run(self):
        executable = shutil.which("nvidia-smi")
        if not executable:
            return
        while not self.stop_event.is_set():
            try:
                context = dict(self.context)
                proc = subprocess.run([executable, "--query-gpu=index,name,utilization.gpu,memory.used,memory.total,power.draw", "--format=csv,noheader,nounits"],
                                      capture_output=True, text=True, timeout=3)
                gpus = []
                for line in proc.stdout.splitlines()[:32]:
                    parts = [p.strip() for p in line.split(",")]
                    if len(parts) != 6:
                        continue
                    def number(value):
                        try:
                            result = float(value)
                            return result if math.isfinite(result) and result >= 0 else None
                        except ValueError:
                            return None
                    gpus.append({"index": parts[0], "name": parts[1], "utilizationPercent": number(parts[2]), "memoryUsedMiB": number(parts[3]), "memoryTotalMiB": number(parts[4]), "powerWatts": number(parts[5])})
                self.value = {"available": bool(gpus), "gpus": gpus, "sampledAt": suite.stamp(), **context, "scope": "local host; does not establish endpoint inference placement"}
                self.history.append(self.value)
                self.history = self.history[-300:]
            except (OSError, subprocess.SubprocessError):
                self.value = {"available": False, "gpus": [], "sampledAt": suite.stamp(), "reason": "GPU sampler failed"}
            self.stop_event.wait(2)


def worker_command(root, resume=False, score_only=False, retry_failed=False):
    entry = Path(sys.argv[0])
    prefix = [sys.executable, str(entry.resolve())] if entry.is_file() and zipfile.is_zipfile(entry) else [sys.executable, str(Path(__file__).with_name("bench_cli.py"))]
    return prefix + ["_worker", "--run-dir", str(root)] + (["--resume"] if resume else []) + (["--score-only"] if score_only else []) + (["--retry-failed"] if retry_failed else [])


def launch(run_dir, resume=False, foreground=False, score_only=False, retry_failed=False):
    root = _root(run_dir)
    if is_active(root):
        if score_only:
            raise ValueError("Save and stop the active run before score-only recovery; scoring never switches a live generation process silently")
        if resume:
            try:
                return request_control(root, "resume")
            except _ControlUnavailable:
                # A finished supervisor may still hold the lock while writing
                # reports, or release it between our two lock probes.
                snapshot = status(root)
                if snapshot["state"] != "completed":
                    raise
                suite.check_plan(suite.read_json(root / "plan.json"))
                return snapshot
        raise ValueError("Run is already active")
    if foreground:
        return supervise(root, resume=resume, score_only=score_only, retry_failed=retry_failed)
    flags = {"start_new_session": True} if os.name == "posix" else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS}
    # Only the supervisor's diagnostics go here; endpoint raw responses are private per-cell artifacts.
    log = root / "supervisor.log"
    with log.open("ab") as stream:
        process = subprocess.Popen(worker_command(root, resume, score_only, retry_failed), stdin=subprocess.DEVNULL,
                                   stdout=stream, stderr=stream, close_fds=True, **flags)
    # Wait only for startup, not the benchmark, so invalid resumes fail visibly.
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if process.poll() is not None:
            if process.returncode:
                raise ValueError("Supervisor could not start; inspect the local supervisor.log")
            break
        if is_active(root):
            break
        time.sleep(.05)
    # Reap when the launching Python process remains alive (embedded SDK/tests).
    # This daemon does not keep a CLI or agent process open.
    threading.Thread(target=process.wait, daemon=True).start()
    return {"runId": root.name, "runDirectory": str(root), "pid": process.pid, "detached": True,
            "note": "Run continues independently. Use monitor/status, pause, stop, or resume; nothing is uploaded."}


def _promote(root, row, attempt, plan_hash):
    run = suite.read_json(attempt / "run.json", 256 * 1024)
    if run.get("evidence", {}).get("planSha256") != plan_hash:
        raise ValueError("Child result does not bind the frozen plan")
    details = suite.result_details({"state": "complete"}, run.get("evidence", {}).get("result", {}))
    row["stageOutcomes"] = details["stages"]
    for key in ("coverageState", "warnings"):
        if key in details:
            row[key] = details[key]
    row.pop("recovery", None)
    # Keep relative artifact paths valid without rewriting signed result contents.
    folder = root / row["cellId"]
    for source in attempt.rglob("*"):
        if source.is_symlink():
            raise ValueError("Symlink child artifact refused")
    for source in attempt.iterdir():
        if source.name in ("attempt-receipt.json", "started.json"):
            continue
        if source.is_symlink():
            raise ValueError("Symlink child artifact refused")
        target = folder / source.name
        if source.is_file():
            if target.is_symlink():
                raise ValueError("Symlink final artifact refused")
            if target.exists():
                if not target.is_file() or hashlib.sha256(source.read_bytes()).digest() != hashlib.sha256(target.read_bytes()).digest():
                    raise ValueError("Final child artifact differs from retained attempt")
                continue  # Crash between promotion and the state commit is recoverable.
            try:
                os.link(source, target)
            except OSError:
                shutil.copyfile(source, target)
        elif source.is_dir():
            for child in source.rglob("*"):
                final = target / child.relative_to(source)
                if final.is_symlink():
                    raise ValueError("Symlink final artifact refused")
                if child.is_dir():
                    final.mkdir(parents=True, exist_ok=True, mode=0o700)
                elif child.is_file():
                    final.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    if final.exists():
                        if not final.is_file() or hashlib.sha256(child.read_bytes()).digest() != hashlib.sha256(final.read_bytes()).digest():
                            raise ValueError("Final child artifact differs from retained attempt")
                    else:
                        try:
                            os.link(child, final)
                        except OSError:
                            shutil.copyfile(child, final)
    row["runSha256"] = hashlib.sha256((folder / "run.json").read_bytes()).hexdigest()


def guard_child():
    """Hold a lifetime lock and stop this cell group if its supervisor dies."""
    if os.environ.get("HARNESSARY_MANAGED_CHILD") != "1":
        return
    import atexit
    root = _root(os.environ["HARNESSARY_RUN_DIR"])
    cell_id = os.environ["HARNESSARY_CELL_ID"]
    if not any(c["id"] == cell_id for c in suite.read_json(root / "plan.json")["cells"]):
        raise ValueError("Managed child is not in the frozen plan")
    parent_pid = int(os.environ["HARNESSARY_SUPERVISOR_PID"])
    lease = exclusive(root / cell_id, "child.lock")
    lease.__enter__()
    atexit.register(lambda: lease.__exit__(None, None, None))
    def watch():
        while True:
            time.sleep(.25)
            try:
                with contextlib.closing(_connect(root, readonly=True)) as db:
                    owner = _get(db).get("pid")
                alive = owner == parent_pid and is_active(root)
                if os.name == "posix":
                    alive = alive and os.getppid() == parent_pid
                if alive:
                    continue
            except (OSError, ValueError, sqlite3.Error):
                continue  # A transient DB read failure is not proof the owner died.
            if os.name == "posix" and os.getpgrp() == os.getpid():
                # Kill the entire owned group at once, including ignored TERM handlers.
                os.killpg(os.getpgrp(), signal.SIGKILL)
            elif os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(os.getpid()), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
            os._exit(143)
    threading.Thread(target=watch, daemon=True).start()


def _wait_child_idle(folder):
    until = time.monotonic() + 8
    while True:
        try:
            with exclusive(folder, "child.lock"):
                return
        except ValueError:
            if time.monotonic() >= until:
                raise ValueError("The prior evaluator has not exited; refusing concurrent inference against its checkpoint") from None
            time.sleep(.1)


def _control_mode(actions, paused=False):
    """Apply controls in order; a resume queued after pause cancels that pause."""
    stop = False
    for action in actions:
        if action == "stop":
            stop = True
        elif action == "pause":
            paused = True
        elif action == "resume":
            paused = False
    return paused, stop


def supervise(run_dir, resume=False, score_only=False, retry_failed=False):
    root = _root(run_dir)
    plan = suite.check_plan(suite.read_json(root / "plan.json"))
    with exclusive(root), contextlib.closing(_connect(root)) as db:
        state = _get(db)
        if suite.digest(plan) != state["planSha256"]:
            raise ValueError("Plan or checkpoint identity changed")
        status(root)  # Verify every previously completed output before any new work.
        if not resume and state["state"] != "ready":
            raise ValueError("Retained run requires resume")
        if resume:
            state["finishedAt"] = None
            for row in state["cells"]:
                if row["state"] in ("running", "paused", "interrupted") or (retry_failed and row["state"] in ("failed", "timed-out")):
                    if row["state"] == "timed-out":
                        # Retrying keeps the prior budget failure; a new plan is needed for a larger budget.
                        raise ValueError("Timed-out cells require a new reviewed budget/plan; their active deadline cannot be reset by retry")
                    row["state"] = "pending"
        # Stale control requests must never act on a new supervisor incarnation.
        with db:
            db.execute("UPDATE controls SET handled=1")
        state.update(state="running", pid=os.getpid(), currentCellId=None)
        _save(db, state, "run.resumed" if resume else "run.started", details={"scoreOnly": score_only})
        telemetry = Telemetry(); telemetry.start()
        stop_signal = threading.Event()
        old_handlers = {}
        if threading.current_thread() is threading.main_thread():
            for sig in (signal.SIGINT, signal.SIGTERM):
                old_handlers[sig] = signal.signal(sig, lambda *_: stop_signal.set())
        paused, stop = False, False
        current_process = None
        try:
            for row, cell in zip(state["cells"], plan["cells"]):
                if row["state"] in TERMINAL:
                    continue
                while True:
                    controls = _controls(db)
                    paused, requested_stop = _control_mode(controls, paused)
                    if stop_signal.is_set() or requested_stop:
                        stop = True; break
                    if not paused:
                        break
                    state["state"] = "paused"; _save(db, state)
                    time.sleep(.2); state["pausedSeconds"] += .2
                if stop:
                    break
                folder = root / row["cellId"]
                folder.mkdir(parents=True, exist_ok=True, mode=0o700)
                _wait_child_idle(folder)
                checkpoint = folder / "checkpoint"
                checkpoint.mkdir(exist_ok=True, mode=0o700)
                _progress(root, row)
                observed_active = row.get("progress", {}).get("activeSeconds")
                if isinstance(observed_active, (int, float)) and math.isfinite(observed_active):
                    row["activeSeconds"] = max(row["activeSeconds"], observed_active)
                    state["activeSeconds"] = sum(r["activeSeconds"] for r in state["cells"])
                previous_attempt = folder / "attempts" / str(row["attemptCount"]).zfill(4)
                if row["attemptCount"] and (previous_attempt / "run.json").is_file():
                    _promote(root, row, previous_attempt, state["planSha256"])
                    row["state"] = "complete"
                    _receipt(root, state, row, "complete", "recovered-completed-attempt", previous_attempt)
                    _save(db, state, "cell.recovered", row["cellId"])
                    continue
                state["currentCellId"] = row["cellId"]
                while row["state"] not in TERMINAL:
                    previous = row["activeSeconds"]
                    remaining = cell["timeoutSeconds"] - previous
                    if remaining <= 0:
                        row["state"] = "timed-out"
                        _receipt(root, state, row, "timed-out", "active-cell-deadline")
                        break
                    row["attemptCount"] += 1
                    attempt = folder / "attempts" / str(row["attemptCount"]).zfill(4)
                    attempt.mkdir(parents=True, mode=0o700)
                    row.update(state="running", startedAt=row.get("startedAt", suite.stamp()))
                    atomic_json(attempt / "started.json", {"cellId": row["cellId"], "planSha256": state["planSha256"], "startedAt": suite.stamp(), "previousActiveSeconds": previous})
                    env = os.environ.copy()
                    env.update(HARNESSARY_RUN_DIR=str(root), HARNESSARY_CELL_ID=row["cellId"],
                               HARNESSARY_MANAGED_CHILD="1", HARNESSARY_SUPERVISOR_PID=str(os.getpid()),
                               HARNESSARY_CHECKPOINT_DIR=str(checkpoint),
                               HARNESSARY_CHECKPOINT_ID=suite.digest({"plan": state["planSha256"], "cell": cell, "recipe": suite.cell_config(plan, cell)}),
                               HARNESSARY_PREVIOUS_ACTIVE_SECONDS=str(previous))
                    if score_only:
                        env["HARNESSARY_SCORE_ONLY"] = "1"
                    else:
                        env.pop("HARNESSARY_SCORE_ONLY", None)
                    if state.get("offline") or score_only:
                        env.update(HARNESSARY_OFFLINE="1", HF_HUB_OFFLINE="1", HF_DATASETS_OFFLINE="1",
                                   HF_EVALUATE_OFFLINE="1", TRANSFORMERS_OFFLINE="1", PIP_NO_INDEX="1")
                    env.update(HF_HUB_DISABLE_TELEMETRY="1", DO_NOT_TRACK="1", WANDB_MODE="disabled")
                    state["state"] = "running"
                    _save(db, state, "cell.started", row["cellId"], {"attempt": row["attemptCount"], "remainingBudgetSeconds": remaining})
                    before = clock = last_saved = time.monotonic()
                    reason, code = None, None
                    phase = "environment-validation"
                    stage_times = row.setdefault("stages", {})
                    with (attempt / "process.log").open("xb") as log:
                        current_process = subprocess.Popen(suite.child_command(root / "plan.json", row["cellId"], attempt),
                                                           stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env,
                                                           start_new_session=os.name == "posix")
                        while True:
                            time.sleep(.1)
                            now = time.monotonic(); elapsed = now - clock; clock = now
                            row["activeSeconds"] = previous + now - before
                            state["activeSeconds"] += elapsed
                            stage_times[phase] = stage_times.get(phase, 0) + elapsed
                            state["heartbeatAt"] = suite.stamp()
                            state["telemetry"] = {**telemetry.value, "history": telemetry.history[-150:]}
                            _progress(root, row)
                            phase = row.get("progress", {}).get("phase", phase)
                            telemetry.context = {"cellId": row["cellId"], "phase": phase, "elapsedSeconds": state["activeSeconds"]}
                            state["stages"] = [{"cellId": r["cellId"], "stage": key, "activeSeconds": round(seconds, 6), "source": "supervisor sampling of adapter stages; engine subphases unknown"}
                                               for r in state["cells"] for key, seconds in r.get("stages", {}).items()]
                            controls = _controls(db)
                            requested_pause, requested_stop = _control_mode(controls)
                            if stop_signal.is_set() or requested_stop:
                                reason, stop = "save-and-exit", True
                            elif requested_pause:
                                reason, paused = "pause", True
                            elif row["activeSeconds"] >= cell["timeoutSeconds"]:
                                reason = "active-cell-deadline"
                            if reason:
                                suite.terminate_tree(current_process)
                                teardown = time.monotonic() - clock
                                row["activeSeconds"] += teardown
                                state["activeSeconds"] += teardown
                                stage_times["checkpoint-and-stop"] = stage_times.get("checkpoint-and-stop", 0) + teardown
                                code = current_process.returncode
                                break
                            code = current_process.poll()
                            if now - last_saved >= 1 or code is not None:
                                _save(db, state); last_saved = now
                            if code is not None:
                                break
                    current_process = None
                    _progress(root, row)
                    if reason == "active-cell-deadline":
                        row["state"] = "timed-out"
                    elif reason:
                        row["state"] = "paused" if paused and not stop else "interrupted"
                    elif code == 0 and (attempt / "run.json").is_file():
                        _promote(root, row, attempt, state["planSha256"])
                        row["state"] = "complete"
                    else:
                        row["state"] = "failed"
                        if (attempt / "adapter-error.json").is_file():
                            error = suite.read_json(attempt / "adapter-error.json", 256 * 1024)
                            row["issues"] = _safe(error.get("issues", []))
                            reason = error.get("reason") or reason
                            if error.get("stages"):
                                row["stageOutcomes"] = error["stages"]
                            if error.get("recovery"):
                                row["recovery"] = error["recovery"]
                            if error.get("state") == "blocked":
                                row["state"] = "blocked"
                        if (attempt / "adapter-result.json").is_file():
                            result = suite.read_json(attempt / "adapter-result.json")
                            details = suite.result_details({"state": row["state"], "stages": row.get("stageOutcomes", {}),
                                                            **({"recovery": row["recovery"]} if row.get("recovery") else {})}, result)
                            row["stageOutcomes"] = details["stages"]
                            if details.get("recovery"):
                                row["recovery"] = details["recovery"]
                            if isinstance(result.get("error"), str):
                                row["issues"] = list(dict.fromkeys([*row.get("issues", []), _safe(result["error"])]))
                            if reason is None and details["stages"]["import"] == "failed":
                                reason = "import-failed"
                            if result.get("status") == "timed-out":
                                row["state"] = "timed-out"
                    _receipt(root, state, row, row["state"] if row["state"] in TERMINAL else "interrupted", reason, attempt)
                    _save(db, state, "cell." + row["state"], row["cellId"], {"attempt": row["attemptCount"], "activeSeconds": row["activeSeconds"], "reason": reason})
                    write_reports(root)
                    if stop:
                        break
                    if paused:
                        telemetry.context = {"cellId": row["cellId"], "phase": "paused", "elapsedSeconds": state["activeSeconds"]}
                        state["state"] = "paused"
                        _save(db, state, "run.paused", row["cellId"], {"deadlineClock": "stopped"})
                        pause_clock = time.monotonic()
                        while paused and not stop:
                            time.sleep(.2)
                            now = time.monotonic(); state["pausedSeconds"] += now - pause_clock; pause_clock = now
                            controls = _controls(db)
                            paused, requested_stop = _control_mode(controls, paused)
                            if stop_signal.is_set() or requested_stop:
                                stop = True
                            _save(db, state)
                        if stop:
                            break
                        row["state"] = "pending"
                        _save(db, state, "run.resumed", row["cellId"])
                if stop:
                    break
            state["currentCellId"] = None
            state["state"] = "stopped" if stop else "completed" if all(r["state"] == "complete" and r.get("coverageState") != "incomplete" for r in state["cells"]) else "completed-with-issues"
            state["finishedAt"] = suite.stamp()
            _save(db, state, "run." + state["state"])
        except BaseException as error:
            if current_process is not None:
                suite.terminate_tree(current_process)
            state["state"] = "interrupted"
            state["warnings"].append("Supervisor interrupted; durable completed observations are retained. " + type(error).__name__)
            _save(db, state, "run.interrupted")
            raise
        finally:
            telemetry.close()
            for sig, handler in old_handlers.items():
                signal.signal(sig, handler)
            state["pid"] = None
            _save(db, state)
            write_reports(root)
        return status(root)


def write_reports(run_dir):
    root = _root(run_dir)
    snapshot = status(root)
    atomic_json(root / "status.json", snapshot)
    # Preserve the established normalizer/report format for optional submission.
    suite.write_report(root)
    lines = ["# Harnessary Bench run", "", f"State: **{snapshot['state']}**", "",
             f"Completed {snapshot['progress']['completed']} / {snapshot['progress']['total']} selected cells.",
             f"Active execution: {snapshot['activeSeconds']:.1f} seconds. Paused: {snapshot['pausedSeconds']:.1f} seconds.", "",
             "## Completion estimates", "", snapshot["remainingEstimate"]["note"], "",
             "Known ready work remaining: " + str(snapshot["remainingEstimate"]["readySeconds"]) + " seconds.",
             "Successful completion of all selected tests: " + ("unknown" if snapshot["remainingEstimate"]["allSelectedSeconds"] is None else str(snapshot["remainingEstimate"]["allSelectedSeconds"]) + " seconds"), "",
             "## Retained attempts", "", "Each cell retains immutable attempt folders and a recipe-bound checkpoint. Final results are available as cell/run.json. No results are uploaded automatically.", "",
             "Monitor: `harnessary monitor --run-dir PATH`", "Resume: `harnessary resume --run-dir PATH`", "",
             "See report.md for per-benchmark outcomes. Raw logs and checkpoints are private local artifacts; review separately before sharing.", ""]
    (root / "RUN.md").write_text("\n".join(lines), encoding="utf-8")
    return snapshot
