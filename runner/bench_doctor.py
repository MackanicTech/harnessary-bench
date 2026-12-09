"""Bounded endpoint probes, isolated preparation, and measured concurrency.

Probe measurements describe this client and request shape. They are not model
quality scores, native GPU timings, speculative-decoder qualification, or proof
that every optional upstream dataset and sandbox is ready.
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

import benchmark_suite as suite
from bench_config import atomic_json, detect_hardware, load_config, recipe_identity
from chat_smoke import NoRedirect, endpoint_url, usage_token
from suite_upstream import BENCHMARKS, SPEC, preflight
from suite_workloads import read_bounded, set_remaining_timeout


MAX_RESPONSE_BYTES = 512 * 1024
MAX_EVENT_BYTES = 64 * 1024
_MODEL_REQUEST_SECONDS = 15


def _check(identifier, status, message, **details):
    return {"id": identifier, "status": status, "message": message, **details}


def _usage(value):
    if not isinstance(value, dict):
        value = {}
    details = value.get("completion_tokens_details")
    return {"promptTokens": usage_token(value.get("prompt_tokens")),
            "completionTokens": usage_token(value.get("completion_tokens")),
            "reasoningTokens": usage_token(details.get("reasoning_tokens")) if isinstance(details, dict) else None}


def _request(recipe, payload, *, timeout=10, completion=False):
    start = time.monotonic()
    deadline = start + timeout
    url = endpoint_url(recipe["endpoint"])
    if completion:
        url = recipe["endpoint"].rstrip("/") + "/completions"
    key_name = recipe.get("settings", {}).get("apiKeyEnv")
    key = os.environ.get(key_name) if isinstance(key_name, str) else os.environ.get("HARNESSARY_MODEL_API_KEY") or os.environ.get("OPENAI_API_KEY")
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream" if payload.get("stream") else "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    request = urllib.request.Request(url, json.dumps(payload).encode(), headers, method="POST")
    result = {"status": "failed", "elapsedSeconds": None, "firstOutputSeconds": None, "streaming": False,
              "promptTokens": None, "completionTokens": None, "reasoningTokens": None,
              "toolCalls": False, "promptLogprobs": False, "contentPresent": False, "finishReason": None}
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        with opener.open(request, timeout=max(.01, timeout)) as response:
            if payload.get("stream"):
                size, terminal, first = 0, False, None
                if "text/event-stream" not in response.headers.get("Content-Type", ""):
                    raise ValueError("Expected an SSE response")
                for _ in range(8192):
                    if time.monotonic() >= deadline:
                        raise TimeoutError()
                    set_remaining_timeout(response, deadline)
                    line = response.readline(MAX_EVENT_BYTES + 1)
                    if not line:
                        break
                    size += len(line)
                    if len(line) > MAX_EVENT_BYTES or size > MAX_RESPONSE_BYTES:
                        raise ValueError("Response exceeds limit")
                    if not line.startswith(b"data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == b"[DONE]":
                        terminal = True
                        break
                    data = json.loads(raw)
                    if not isinstance(data, dict):
                        raise ValueError("Invalid event")
                    if data.get("usage"):
                        result.update(_usage(data["usage"]))
                    choices = data.get("choices") or []
                    if choices:
                        choice = choices[0]
                        delta = choice.get("delta") or {}
                        has_output = any(isinstance(delta.get(k), str) and delta[k] for k in ("content", "reasoning", "reasoning_content"))
                        if has_output and first is None:
                            first = time.monotonic() - start
                        result["contentPresent"] = result["contentPresent"] or bool(has_output)
                        if choice.get("finish_reason"):
                            result["finishReason"] = choice["finish_reason"]
                            terminal = True
                if not terminal or first is None:
                    raise ValueError("Incomplete stream")
                result.update(streaming=True, firstOutputSeconds=first)
            else:
                data = json.loads(read_bounded(response, MAX_RESPONSE_BYTES, deadline))
                choice = data["choices"][0]
                message = choice.get("message") or {}
                content = choice.get("text") if completion else message.get("content")
                result["contentPresent"] = isinstance(content, str) and bool(content)
                if not completion:
                    result["contentPresent"] = result["contentPresent"] or any(isinstance(message.get(k), str) and bool(message[k]) for k in ("reasoning", "reasoning_content"))
                result["toolCalls"] = isinstance(message.get("tool_calls"), list) and bool(message["tool_calls"])
                result["finishReason"] = choice.get("finish_reason")
                logs = choice.get("logprobs") or {}
                tokens = logs.get("token_logprobs") or []
                result["promptLogprobs"] = isinstance(tokens, list) and len(tokens) >= 2 and type(tokens[1]) in (float, int) and math.isfinite(tokens[1])
                if not result["contentPresent"] and not result["toolCalls"]:
                    raise ValueError("Empty completion")
                result.update(_usage(data.get("usage")))
                if isinstance(content, str) and payload.get("response_format"):
                    try:
                        decoded = json.loads(content)
                        result["jsonObject"] = isinstance(decoded, dict)
                        result["jsonSchema"] = isinstance(decoded, dict) and set(decoded) == {"ok"} and decoded["ok"] is True
                    except (ValueError, TypeError):
                        result.update(jsonObject=False, jsonSchema=False)
        result["status"] = "ok"
    except urllib.error.HTTPError as error:
        result.update(status="unsupported" if error.code in (400, 404, 405, 422) else "http-error", httpStatus=error.code)
        error.close()
    except (TimeoutError, OSError, urllib.error.URLError):
        result["status"] = "unavailable"
    except (ValueError, KeyError, IndexError, TypeError, UnicodeError):
        result["status"] = "invalid-response"
    result["elapsedSeconds"] = round(time.monotonic() - start, 6)
    return result


def _payload(recipe, prompt="Reply with exactly OK.", max_tokens=16):
    return {"model": recipe["apiModel"], "messages": [{"role": "user", "content": prompt}],
            "temperature": 0, "max_tokens": max_tokens, "stream": False}


def _probe_recipe(recipe, selected, *, timeout=10, max_seconds=60):
    started, checks = time.monotonic(), []
    def probe(payload, **kwargs):
        remaining = max_seconds - (time.monotonic() - started)
        if remaining <= 0:
            return {"status": "not-tested", "elapsedSeconds": 0}
        return _request(recipe, payload, timeout=min(timeout, remaining), **kwargs)
    result = probe(_payload(recipe))
    good = result["status"] == "ok"
    checks.append(_check("endpoint", "passed" if good else "failed", "Chat completion received" if good else "Endpoint compatibility probe failed; check the model ID, endpoint, server and credentials", measurement=result))
    if not good:
        return checks
    usage = result.get("promptTokens") is not None and result.get("completionTokens") is not None
    checks.append(_check("usage", "passed" if usage else "unknown", "Endpoint reports input/output token counts" if usage else "Token counts are unavailable; token-rate metrics remain unknown", measurement={k: result.get(k) for k in ("promptTokens", "completionTokens", "reasoningTokens")}))
    streaming = probe({**_payload(recipe), "stream": True, "stream_options": {"include_usage": True}})
    if streaming["status"] == "unsupported":
        streaming = probe({**_payload(recipe), "stream": True})
    stream_ok = streaming.get("streaming", False)
    stream_required = any(suite.INDEX[bid]["runner"] == "performance" for bid in selected)
    checks.append(_check("streaming", "passed" if stream_ok else "failed" if stream_required else "unknown", "Streaming received" if stream_ok else "Streaming is unavailable; performance profiles require SSE output", measurement=streaming))
    if "structured-output" in selected:
        for mode in ("json_object", "json_schema"):
            response_format = {"type": "json_object"} if mode == "json_object" else {"type": "json_schema", "json_schema": {"name": "harnessary_probe", "strict": True, "schema": {"type": "object", "properties": {"ok": {"type": "boolean", "const": True}}, "required": ["ok"], "additionalProperties": False}}}
            measured = probe({**_payload(recipe, 'Return the JSON object {"ok":true}.', 32), "response_format": response_format})
            passed = measured["status"] == "ok" and measured.get("jsonSchema" if mode == "json_schema" else "jsonObject")
            checks.append(_check(mode, "passed" if passed else "failed" if measured["status"] == "unsupported" else "warning", "Requested structured response received" if passed else "Structured response probe did not satisfy the requested format; configure only supported modes or retain the failure as a model/engine result", measurement=measured))
    if any(bid in selected for bid in ("tool-use", "agentic")):
        payload = _payload(recipe, "Call the ping function with no arguments.", 32)
        payload.update(tools=[{"type": "function", "function": {"name": "ping", "description": "Compatibility probe; no external action", "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}}], tool_choice={"type": "function", "function": {"name": "ping"}})
        measured = probe(payload)
        checks.append(_check("tool_calls", "passed" if measured.get("toolCalls") else "failed" if measured["status"] == "unsupported" else "warning", "Tool call received; the probe executes no tool" if measured.get("toolCalls") else "No compatible tool call received; inspect the template and endpoint tool support", measurement=measured))
    if any(BENCHMARKS.get(bid, {}).get("executionMode") == "likelihood" for bid in selected):
        measured = probe({"model": recipe["apiModel"], "prompt": [1, 2], "max_tokens": 1, "temperature": 0, "echo": True, "logprobs": 1, "stream": False}, completion=True)
        checks.append(_check("prompt_logprobs", "passed" if measured.get("promptLogprobs") else "failed", "Echoed prompt log probabilities accepted for token-ID input; tokenizer identity still requires configuration" if measured.get("promptLogprobs") else "Likelihood benchmarks require completions with token-ID prompts and echoed prompt log probabilities", measurement=measured))
    # Two requests prove basic concurrent compatibility, not the best batch size.
    remaining = max_seconds - (time.monotonic() - started)
    if remaining > 0:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(_request, recipe, _payload(recipe, "Reply OK. Concurrent probe " + str(i)), timeout=min(timeout, remaining)) for i in range(2)]
            measured = [future.result() for future in futures]
        passed = all(row["status"] == "ok" for row in measured)
        checks.append(_check("concurrency", "passed" if passed else "warning", "Two concurrent requests completed" if passed else "Concurrent compatibility failed; keep evaluation concurrency at one until calibrated", concurrency=2, measurements=measured))
    else:
        checks.append(_check("concurrency", "unknown", "Probe budget exhausted; no concurrent request was sent"))
    return checks


_OFFLINE_DATASET_SCRIPT = """import importlib.metadata as m,json,os,sys,socket
if m.version('lm-eval')!=sys.argv[1]:raise SystemExit(3)
os.environ.update(HF_HUB_OFFLINE='1',HF_DATASETS_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
def deny_network(*args,**kwargs):raise OSError('Offline prerequisite probe does not permit network access')
socket.socket.connect=deny_network
socket.socket.connect_ex=deny_network
socket.create_connection=deny_network
socket.getaddrinfo=deny_network
tasks=json.loads(sys.argv[2])
if 'ifeval' in tasks:
 import nltk
 try:nltk.data.find('tokenizers/punkt_tab')
 except LookupError:raise SystemExit(4)
from lm_eval.tasks import TaskManager
try:
 TaskManager(metadata=json.loads(sys.argv[3])).load(tasks)
 print('HARNESSARY_DATA_READY')
except Exception:
 raise SystemExit(4)
"""


def _cached_dataset_check(config, spec, timeout=15):
    """Attempt the pinned task's data load with upstream offline mode enabled."""
    settings = config.get("settings", {})
    python = settings.get("pythonExecutable", sys.executable)
    tasks = settings.get("tasks", spec.get("defaultTasks", []))
    metadata = {"max_seq_lengths": settings.get("sequenceLengths", [4096])} if spec["id"] == "upstream-ruler" else {}
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
           "HF_HUB_DISABLE_TELEMETRY": "1", "DO_NOT_TRACK": "1", "WANDB_MODE": "disabled"}
    try:
        with tempfile.TemporaryFile() as output:
            process = subprocess.Popen([python, "-c", _OFFLINE_DATASET_SCRIPT, SPEC["frameworks"]["lm-eval"]["version"], json.dumps(tasks), json.dumps(metadata)],
                                       env=env, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL, start_new_session=os.name == "posix")
            try:
                code = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                suite.terminate_tree(process)
                return {"ready": False, "status": "unknown", "message": "Offline dataset preparation check exceeded its budget; run prepare and inspect the private preparation logs"}
            output.seek(0)
            valid = code == 0 and b"HARNESSARY_DATA_READY" in output.read(2 * 1024 * 1024)
            return {"ready": valid, "status": "passed" if valid else "blocked", "message": "Pinned tasks loaded from the offline cache" if valid else "Pinned task data or scorer dependencies are unavailable offline; run prepare after reviewing dataset access terms"}
    except OSError:
        return {"ready": False, "status": "blocked", "message": "Prepared interpreter is unavailable for an offline dataset check"}


def doctor(config, probe=True, *, timeout=10, max_seconds=60, check_datasets=True):
    if not .1 <= timeout <= 60 or not 1 <= max_seconds <= 300:
        raise ValueError("Doctor timeout must be 0.1–60s and its total probe budget 1–300s")
    if isinstance(config, (str, Path)):
        config = load_config(config)
    selected = suite.select(config.get("selection", {}))
    reports, checks, data_cache = [], [], {}
    hardware = detect_hardware()
    checks.append(_check("hardware", "passed" if hardware["gpus"] else "unknown", "Local NVIDIA inventory detected" if hardware["gpus"] else "GPU inventory unavailable; no CPU-only inference claim is made", inventory=hardware))
    probe_remaining = max_seconds
    for recipe in config["recipes"]:
        recipe_checks = []
        if probe:
            before = time.monotonic()
            if probe_remaining > 0:
                recipe_checks = _probe_recipe(recipe, selected, timeout=timeout, max_seconds=probe_remaining)
            else:
                recipe_checks = [_check("endpoint", "unknown", "Probe budget exhausted; this recipe was not contacted")]
            probe_remaining -= time.monotonic() - before
        else:
            recipe_checks = [_check("endpoint", "unknown", "Endpoint probes disabled; no inference request was sent")]
        checks.extend({**row, "recipeId": recipe["id"]} for row in recipe_checks)
        for bid in selected:
            resolved = {**recipe, "settings": {**suite.INDEX[bid]["settings"], **recipe.get("settings", {}), **config.get("settings", {}).get(bid, {})}}
            if suite.INDEX[bid]["runner"] == "upstream":
                report = preflight(bid, resolved)
                if report["ready"] and BENCHMARKS[bid]["driver"] == "lm-eval":
                    cache_key = suite.digest({"python": resolved["settings"].get("pythonExecutable", sys.executable), "tasks": resolved["settings"].get("tasks", BENCHMARKS[bid].get("defaultTasks", [])), "sequenceLengths": resolved["settings"].get("sequenceLengths")})
                    if cache_key not in data_cache:
                        data_cache[cache_key] = _cached_dataset_check(resolved, BENCHMARKS[bid], min(15, max_seconds)) if check_datasets else {"ready": False, "status": "unknown", "message": "Dataset cache was not checked; readiness remains unqualified"}
                    data_check = data_cache[cache_key]
                    checks.append(_check("dataset", data_check["status"], data_check["message"], benchmarkId=bid, recipeId=recipe["id"]))
                    if not data_check["ready"]:
                        report = {**report, "ready": False, "issues": report.get("issues", []) + [data_check["message"]]}
            else:
                try:
                    suite.validate_native_config(bid, resolved)
                    report = {"ready": True, "issues": [], "requirements": suite.INDEX[bid]["requirements"]}
                except (ValueError, TypeError, KeyError) as error:
                    report = {"ready": False, "issues": [str(error)], "requirements": suite.INDEX[bid]["requirements"]}
            needed = {"endpoint"}
            if suite.INDEX[bid]["runner"] == "performance":
                needed.add("streaming")
            if BENCHMARKS.get(bid, {}).get("executionMode") == "likelihood":
                needed.add("prompt_logprobs")
            if bid in ("tool-use", "agentic"):
                needed.add("tool_calls")
            if bid == "structured-output":
                modes = resolved["settings"].get("structuredModes", ["prompt", "json", "schema"])
                if "json" in modes:
                    needed.add("json_object")
                if "schema" in modes:
                    needed.add("json_schema")
            failures = [c for c in recipe_checks if c["id"] in needed and c["status"] == "failed"]
            if failures:
                report = {**report, "ready": False, "issues": report.get("issues", []) + [c["message"] for c in failures]}
            reports.append({"benchmarkId": bid, "recipeId": recipe["id"], **report})
    blocked = [r for r in reports if not r["ready"]]
    return {"format": "harnessary-doctor-v1", "checkedAt": suite.stamp(), "ready": not blocked,
            "checks": checks, "benchmarks": reports, "blockedCount": len(blocked), "readyCount": len(reports) - len(blocked),
            "probesEnabled": bool(probe), "probeBudgetSeconds": max_seconds,
            "unknown": ["Exact chat-template application inside the server", "Speculative-decoder activation and acceptance rate", "GPU phase breakdown without engine telemetry", "Successful execution of prepared sandbox tasks"],
            "nextSteps": ["Resolve the listed prerequisites and run doctor again, or explicitly choose ready tests only."] if blocked else ["Compile the frozen plan before execution. Endpoint probes and package checks do not certify full upstream data/sandbox readiness."]}


_EXTRAS = {"upstream-ifeval": "ifeval", "upstream-math500": "math", "upstream-aime": "math", "upstream-ruler": "ruler", "upstream-longbench": "longbench"}
_DATASET_SCRIPT = """import importlib.metadata as m,json,sys
if m.version('lm-eval')!=sys.argv[1]:raise SystemExit('Evaluator version changed')
from lm_eval.tasks import TaskManager
tasks=json.loads(sys.argv[2]);TaskManager(metadata=json.loads(sys.argv[3])).load(tasks)
print('HARNESSARY_DATA_PREPARED='+json.dumps(tasks))
"""


def _prepare_step(command, cwd, env, timeout, log_path):
    """Retain sanitized output in a bounded private log; no shell interpolation."""
    with tempfile.TemporaryFile() as output:
        started = time.monotonic()
        process = None
        try:
            process = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=output,
                                       stderr=subprocess.STDOUT, start_new_session=os.name == "posix")
            state = None
            while process.poll() is None:
                if time.monotonic() - started > timeout:
                    state = "timed-out"
                    suite.terminate_tree(process)
                    break
                if os.fstat(output.fileno()).st_size > 4 * 1024 * 1024:
                    state = "output-limit"
                    suite.terminate_tree(process)
                    break
                time.sleep(.05)
            code = process.poll()
            state = state or ("complete" if code == 0 else "failed")
        except OSError:
            state, code = "failed", None
        except BaseException:
            if process is not None:
                suite.terminate_tree(process)
            raise
        output.seek(0)
        raw = output.read(4 * 1024 * 1024)
        for key, value in env.items():
            if any(marker in key.upper() for marker in ("TOKEN", "PASSWORD", "SECRET", "API_KEY")) and value:
                raw = raw.replace(value.encode(), b"[REDACTED]")
        fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as log:
            log.write(raw)
            log.flush()
            os.fsync(log.fileno())
        return {"state": state, "exitCode": code, "elapsedSeconds": round(time.monotonic() - started, 3), "logPath": str(log_path), "logMayBeTruncated": len(raw) == 4 * 1024 * 1024}


def prepare(config_path, execute=False, offline=False, *, datasets=True, timeout_seconds=1800):
    """Plan, or explicitly prepare, selected supported evaluator environments.

    Framework versions come from the bundled registry. Transitive versions are
    recorded by pip freeze. Data terms and source/container pins require review;
    this function never fabricates them or starts a simulator/model/server.
    """
    if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 7200:
        raise ValueError("Preparation step budget must be 1–7200 seconds")
    config_path = Path(config_path).resolve()
    config = load_config(config_path)
    ids = suite.select(config.get("selection", {}))
    root = config_path.parent / ".harnessary" / "environments"
    if root.is_symlink() or root.parent.is_symlink():
        raise ValueError("Environment directory must not be a symlink")
    drivers = sorted({BENCHMARKS[bid]["driver"] for bid in ids if bid in BENCHMARKS})
    operations, manual = [], []
    for driver in drivers:
        framework = SPEC["frameworks"].get(driver)
        related = [bid for bid in ids if BENCHMARKS.get(bid, {}).get("driver") == driver]
        if not framework or framework.get("sourceCheckout"):
            manual.append({"driver": driver, "benchmarkIds": related, "requirements": sorted({item for bid in related for item in BENCHMARKS[bid]["requirements"]}), "remediation": "Prepare the exact commit-pinned source checkout, data bundle and dependency interpreter, then set the documented paths and hashes. No moving source or unrelated package is installed."})
            continue
        version = framework["version"]
        environment = root / (driver + "-" + version)
        python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        extras = sorted({"api"} | {_EXTRAS[bid] for bid in related if bid in _EXTRAS}) if driver == "lm-eval" else []
        requirement = framework["distribution"] + ("[" + ",".join(extras) + "]" if extras else "") + "==" + version
        commands = [[sys.executable, "-m", "venv", str(environment)],
                    [str(python), "-m", "pip", "install", "--disable-pip-version-check", *( ["--no-index"] if offline else []), requirement],
                    [str(python), "-m", "pip", "check"],
                    [str(python), "-m", "pip", "freeze", "--all"]]
        tasks, gated_skips, lengths = [], [], set()
        if driver == "lm-eval" and datasets:
            for bid in related:
                per_recipe = [{**recipe.get("settings", {}), **config.get("settings", {}).get(bid, {})} for recipe in config["recipes"]]
                if BENCHMARKS[bid].get("gated") and not all(setting.get("gatedDataAccepted") is True for setting in per_recipe):
                    gated_skips.append(bid)
                    continue
                for settings in per_recipe:
                    selected_tasks = settings.get("tasks", BENCHMARKS[bid].get("defaultTasks", []))
                    if not isinstance(selected_tasks, list) or not selected_tasks or any(task not in BENCHMARKS[bid]["allowedTasks"] for task in selected_tasks):
                        raise ValueError("Prepare accepts only tasks allowed by the selected benchmark")
                    tasks.extend(selected_tasks)
                    if bid == "upstream-ruler":
                        configured_lengths = settings.get("sequenceLengths", [4096])
                        if not isinstance(configured_lengths, list) or not configured_lengths or any(type(length) is not int or not 1024 <= length <= 8388608 for length in configured_lengths):
                            raise ValueError("Configure valid RULER sequence lengths before preparation")
                        lengths.update(configured_lengths)
            if tasks:
                commands.append([str(python), "-c", _OFFLINE_DATASET_SCRIPT if offline else _DATASET_SCRIPT, version, json.dumps(sorted(set(tasks))), json.dumps({"max_seq_lengths": sorted(lengths)} if lengths else {})])
        operations.append({"driver": driver, "version": version, "benchmarkIds": related,
                           "environment": str(environment), "pythonExecutable": str(python),
                           "requirement": requirement, "commands": commands, "gatedDatasetsSkipped": gated_skips,
                           "datasetPreparation": ("Validate existing task caches with network disabled; no inference" if offline else "Task constructors populate local upstream caches; no inference") if tasks else "not automatic for this driver"})
    report = {"format": "harnessary-prepare-v1", "execute": bool(execute), "offline": bool(offline),
              "operations": operations, "manualRequirements": manual, "timeoutSecondsPerStep": timeout_seconds,
              "note": "Only these explicit, pinned framework commands run. Dataset/container/source requirements remain visible. Full dependency versions are retained in the private preparation logs."}
    if not execute:
        return report
    root.mkdir(parents=True, exist_ok=True)
    run_dir = root / ("preparation-" + str(time.time_ns()))
    run_dir.mkdir(mode=0o700)
    env = dict(os.environ, HF_HUB_DISABLE_TELEMETRY="1", DO_NOT_TRACK="1", WANDB_MODE="disabled")
    if offline:
        env.update(HF_HUB_OFFLINE="1", HF_DATASETS_OFFLINE="1", TRANSFORMERS_OFFLINE="1", PIP_NO_INDEX="1")
    raw_config = suite.read_json(config_path)
    changed = False
    for operation in operations:
        environment = Path(operation["environment"])
        if environment.is_symlink():
            raise ValueError("Prepared interpreter directory must not be a symlink")
        stages = []
        for index, command in enumerate(operation["commands"]):
            if index == 0 and (environment / "pyvenv.cfg").is_file():
                stages.append({"state": "retained", "note": "Existing isolated environment retained; pinned install/check still follow"})
                continue
            stage = _prepare_step(command, config_path.parent, env, timeout_seconds, run_dir / (operation["driver"] + "-" + str(index) + ".log"))
            stages.append(stage)
            if stage["state"] != "complete":
                break
        operation["stages"] = stages
        # A data download failure must not erase a usable installed interpreter;
        # doctor still reports the missing cache as unqualified.
        installed = len(stages) >= 4 and all(s["state"] in ("complete", "retained") for s in stages[:4])
        operation["state"] = "complete" if len(stages) == len(operation["commands"]) and all(s["state"] in ("complete", "retained") for s in stages) else "incomplete"
        if installed:
            for bid in operation["benchmarkIds"]:
                raw_config.setdefault("settings", {}).setdefault(bid, {})["pythonExecutable"] = operation["pythonExecutable"]
            changed = True
    if changed:
        atomic_json(run_dir / "config-before.json", suite.read_json(config_path))
        atomic_json(config_path, raw_config, replace=True)
    report["receiptPath"] = str(run_dir / "receipt.json")
    report["configUpdated"] = changed
    atomic_json(run_dir / "receipt.json", report)
    return report


def calibrate_concurrency(config, levels=(1, 2, 4, 8, 16), requests_per_level=None, max_seconds=120):
    """Measure a fixed diagnostic workload at bounded concurrent levels.

    The smallest stable level within 95% of the best observed completed-request
    throughput wins. A level must have no failures, no length-limit finishes and
    p95 latency no greater than twice the single-request baseline. This is an
    evaluation scheduling recommendation, not a claim about interactive latency.
    """
    if isinstance(config, (str, Path)):
        config = load_config(config)
    if len(config.get("recipes", [])) != 1:
        raise ValueError("Calibrate one exact recipe at a time")
    if not isinstance(levels, (list, tuple)) or not levels or any(type(level) is not int or level not in (1, 2, 4, 8, 16) for level in levels) or list(levels) != sorted(set(levels)) or levels[0] != 1:
        raise ValueError("Use unique increasing concurrency levels from 1,2,4,8,16 starting at 1")
    if type(max_seconds) not in (int, float) or not 1 <= max_seconds <= 600:
        raise ValueError("Calibration budget must be 1–600 seconds")
    if requests_per_level is not None and (type(requests_per_level) is not int or not max(levels) <= requests_per_level <= 64):
        raise ValueError("requests_per_level must be at least the highest concurrency and at most 64")
    recipe = config["recipes"][0]
    endpoint_url(recipe["endpoint"])
    started, rows = time.monotonic(), []
    # Every level receives the same task multiset. Unique nonce and per-case
    # suffix discourage prefix-cache leakage without claiming cold cache state.
    count = requests_per_level or max(16, max(levels))
    nonce = hashlib.sha256((str(time.time_ns()) + recipe_identity(recipe)).encode()).hexdigest()[:16]
    passages = ["An engineer compares battery, wind and temperature records, checking each observation against the operating guide. "] * 24
    prompt = "".join(passages) + "Summarize three possible reliability checks as a short numbered list."
    for level in levels:
        remaining = max_seconds - (time.monotonic() - started)
        if remaining <= 0:
            break
        level_start = time.monotonic()
        measurements = []
        def one(index):
            time_left = max_seconds - (time.monotonic() - started)
            if time_left <= 0:
                return {"status": "budget-exhausted", "elapsedSeconds": 0}
            payload = _payload(recipe, nonce + " level-" + str(level) + " task-" + str(index) + " " + prompt, 128)
            return _request(recipe, payload, timeout=min(_MODEL_REQUEST_SECONDS, time_left))
        with concurrent.futures.ThreadPoolExecutor(max_workers=level) as pool:
            measurements = list(pool.map(one, range(count)))
        elapsed = time.monotonic() - level_start
        complete = [row for row in measurements if row["status"] == "ok"]
        latencies = sorted(row["elapsedSeconds"] for row in complete)
        tokens = [row.get("completionTokens") for row in complete]
        output = sum(tokens) if len(complete) == count and all(type(value) is int for value in tokens) else None
        p95 = latencies[max(0, math.ceil(.95 * len(latencies)) - 1)] if latencies else None
        rows.append({"concurrency": level, "requests": count, "completed": len(complete), "failures": count - len(complete),
                     "truncated": sum(row.get("finishReason") == "length" for row in complete),
                     "elapsedSeconds": round(elapsed, 6), "completedRequestsPerSecond": len(complete) / elapsed if elapsed > 0 else None,
                     "p95LatencySeconds": p95, "meanLatencySeconds": sum(latencies) / len(latencies) if latencies else None,
                     "completionTokens": output, "aggregateOutputTokensPerSecond": output / elapsed if output is not None and elapsed > 0 else None,
                     "gpuMemoryMiB": None, "gpuUtilizationPercent": None,
                     "requestMeasurements": measurements})
        if len(complete) != count:
            break  # Failed or OOM-like levels never trigger still-higher load.
    baseline = rows[0]["p95LatencySeconds"] if rows else None
    stable = [row for row in rows if row["failures"] == 0 and row["truncated"] == 0 and row["p95LatencySeconds"] is not None and baseline is not None and row["p95LatencySeconds"] <= max(.001, 2 * baseline)]
    recommended = None
    if stable:
        best = max(row["completedRequestsPerSecond"] for row in stable)
        recommended = min(row["concurrency"] for row in stable if row["completedRequestsPerSecond"] >= .95 * best)
    return {"format": "harnessary-concurrency-calibration-v1", "recordedAt": suite.stamp(),
            "recipeIdentitySha256": recipe_identity(recipe), "levels": rows, "recommendedConcurrency": recommended,
            "requestedLevels": list(levels), "budgetSeconds": max_seconds, "elapsedSeconds": round(time.monotonic() - started, 6),
            "workload": {"version": "1", "promptSha256": hashlib.sha256(prompt.encode()).hexdigest(), "maxOutputTokens": 128, "requestsPerLevel": count, "cacheState": "unverified; same task multiset with unique level/case prefixes"},
            "recommendationPolicy": "Smallest successful untruncated level within 95% of best request throughput and <=2x baseline p95. Stop after any failed level.",
            "note": "Short synthetic scheduling calibration only. Validate representative benchmark tasks and memory headroom before adopting the setting. Aggregate evaluation throughput does not equal single-user latency; GPU and speculative-decoder metrics are unknown without telemetry."}
