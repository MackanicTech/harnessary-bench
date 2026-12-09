"""Versioned standalone configuration, depth selection and honest run planning.

No network or dependency installation occurs here. Hardware discovery inspects
only the local runner. A loopback endpoint does not establish inference placement.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile

import benchmark_suite as suite
from resource_paths import registry_text


def depth_registry():
    return json.loads(registry_text("benchmark-depths-v1.json"))


def atomic_json(path, value, *, replace=False):
    path = Path(path)
    if path.is_symlink() or path.exists() and not replace:
        raise ValueError("Refusing to overwrite " + path.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = suite.canonical(value) + b"\n"
    # Configuration and receipts must not contain a credential copied by an
    # endpoint, subprocess, environment substitution, or careless recipe edit.
    for name in ("HARNESSARY_MODEL_API_KEY", "OPENAI_API_KEY", "HF_TOKEN", "HUGGING_FACE_HUB_TOKEN"):
        secret = os.environ.get(name)
        if secret and secret.encode() in raw:
            raise ValueError("Credential echo detected; refusing to save")
    fd, temporary = tempfile.mkstemp(prefix="." + path.name + "-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def detect_hardware():
    cpu, ram = platform.processor() or platform.machine() or None, None
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            key, sep, value = line.partition(":")
            if sep and key.strip() in ("model name", "Hardware"):
                cpu = value.strip()
                break
        values = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines() if ":" in line)
        ram = int(values["MemTotal"].split()[0]) // 1024
    except (OSError, KeyError, ValueError):
        try:
            ram = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // (1024 * 1024)
        except (AttributeError, ValueError, OSError):
            pass
    gpus = {}
    try:
        result = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                                capture_output=True, text=True, timeout=5, check=True)
        for row in result.stdout.splitlines():
            name, memory = row.rsplit(",", 1)
            key = (name.strip(), int(memory.strip()))
            gpus[key] = gpus.get(key, 0) + 1
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return {"id": "runner", "os": platform.system() + " " + platform.release(), "cpu": cpu,
            "ramMiB": ram, "gpus": [{"name": n, "vramMiB": m, "count": c} for (n, m), c in sorted(gpus.items())]}


def init_config(path, endpoint=None, api_model=None, preset="standard", stack_path=None):
    """Create a locally reviewable configuration; never discover/start a model."""
    if preset not in depth_registry()["presets"]:
        raise ValueError("Choose quick, standard, extended or full")
    endpoint = endpoint or os.environ.get("HARNESSARY_ENDPOINT", "http://127.0.0.1:8000/v1")
    from chat_smoke import endpoint_url
    endpoint_url(endpoint)
    model = api_model or os.environ.get("HARNESSARY_MODEL") or "MODEL_ID"
    if stack_path:
        stack = suite.read_json(Path(stack_path).resolve(), 256 * 1024)
        suite.validate_stack(stack)
    else:
        stack = {"name": model + " evaluation", "execution": "undisclosed", "hosts": [detect_hardware()],
                 "components": [{"id": "model", "kind": "model", "name": model, "version": None,
                                 "hostId": None, "config": {"apiModel": model}}], "edges": []}
    config = {"schemaVersion": 1, "depth": preset, "selection": {"depthDefault": True}, "repeats": 1,
              "rates": {"prefillTps": 1000, "decodeTps": 50, "source": "default"},
              "recipes": [{"id": "local", "stack": stack, "modelComponent": "model", "apiModel": model,
                           "endpoint": endpoint, "settings": {}}], "settings": {}}
    suite.safe_settings(config)
    atomic_json(path, config)
    return config


_PATH_FIELDS = {"pythonExecutable", "datasetFile", "samplesFile", "checkoutPath", "taskPath", "dataRoot", "tokenizer"}
_PATH_ENV = {"HARNESSARY_DATA_ROOT", "HARNESSARY_CACHE_ROOT", "HARNESSARY_TOKENIZER_PATH", "HARNESSARY_PYTHON"}


def _path_value(value, base, field):
    if not isinstance(value, str):
        return value
    matches = list(re.finditer(r"\$\{([A-Z][A-Z0-9_]*)\}", value))
    for match in reversed(matches):
        key = match.group(1)
        if key not in _PATH_ENV:
            raise ValueError("Only documented machine-path environment variables may appear in configuration")
        if not os.environ.get(key):
            raise ValueError("Set " + key + " before preparing or planning")
        value = value[:match.start()] + os.environ[key] + value[match.end():]
    # Tokenizer hub identifiers are metadata unless deliberately a local path.
    if field == "tokenizer" and not Path(value).is_absolute() and not value.startswith((".", "~")):
        candidate = base / value
        if not candidate.exists():
            return value
    path = Path(value).expanduser()
    return str(path if path.is_absolute() else (base / path).resolve())


def _resolve_paths(settings, base):
    for key in _PATH_FIELDS & set(settings):
        settings[key] = _path_value(settings[key], base, key)


def apply_depth(config, preset):
    """Resolve an auditable deterministic depth without weakening prerequisites."""
    registry = depth_registry()
    if preset not in registry["presets"]:
        raise ValueError("Choose quick, standard, extended or full")
    config = copy.deepcopy(config)
    policy = registry["presets"][preset]
    selection = config.get("selection", {"depthDefault": True})
    if selection == {"depthDefault": True} or selection.get("preset") in registry["presets"]:
        config["selection"] = {"all": True} if policy.get("all") else {"benchmarkIds": policy["benchmarkIds"][:]}
    ids = suite.select(config.get("selection", {}))
    if not ids:
        raise ValueError("Select at least one benchmark")
    settings = config.setdefault("settings", {})
    identity = {"version": registry["version"], "preset": preset, "registrySha256": suite.digest(registry),
                "selectionMethod": registry["selectionMethod"] if preset != "full" else "Complete selected task populations; configured external bundles retain their explicit scope"}
    from suite_upstream import BENCHMARKS
    from suite_workloads import get_cases
    for bid in ids:
        defaults = {}
        kind = suite.INDEX[bid]["runner"]
        if kind == "workload" and "nativeCaseLimit" in policy:
            defaults["caseLimit"] = min(policy["nativeCaseLimit"], len(get_cases(bid)))
        elif kind == "performance":
            if "performanceRequests" in policy:
                defaults["requests"] = policy["performanceRequests"]
                if bid in ("perf-prefill", "perf-context"):
                    defaults["contexts"] = policy["performanceContexts"][:]
                if bid != "perf-prefill":
                    defaults["outputTokens"] = policy["performanceOutputTokens"]
                if bid == "perf-concurrency":
                    defaults["concurrency"] = policy["performanceConcurrency"][:]
            if bid == "perf-soak":
                defaults["durationSeconds"] = policy["soakSeconds"]
        elif kind == "upstream":
            spec = BENCHMARKS[bid]
            defaults.update(timeoutSeconds=policy["upstreamTimeoutSeconds"], seed=0)
            # BFCL's category and LiveCodeBench's date-window protocols cannot
            # be replaced by a generic task-count limit.
            if preset != "full" and spec["driver"] not in ("bfcl", "livecodebench"):
                defaults.update(variant="diagnostic", limit=policy.get("upstreamLimits", {}).get(bid, policy["upstreamLimit"]))
            else:
                defaults["variant"] = "full"
        supplied = settings.get(bid, {})
        if not isinstance(supplied, dict):
            raise ValueError("Benchmark settings must be objects")
        merged = {**defaults, **supplied}
        if preset == "full":
            recipe_settings = [r.get("settings", {}) for r in config.get("recipes", [])]
            for candidate in [merged, *recipe_settings]:
                if candidate.get("variant") == "diagnostic" or candidate.get("limit") is not None:
                    raise ValueError("Full depth cannot contain diagnostic sampling; remove the limit or choose a diagnostic depth")
                if kind == "workload" and candidate.get("caseLimit", len(get_cases(bid))) < len(get_cases(bid)):
                    raise ValueError("Full depth cannot truncate native task coverage")
        merged["depthSelection"] = identity
        settings[bid] = merged
    config.pop("depth", None)
    return config


def load_config(path, preset=None):
    path = Path(path).resolve()
    config = suite.read_json(path)
    allowed = {"schemaVersion", "selection", "repeats", "rates", "recipes", "settings", "estimates", "cellTimeoutSeconds", "setupSeconds", "depth", "calibrationFile"}
    if not isinstance(config, dict) or config.get("schemaVersion") != 1 or set(config) - allowed:
        raise ValueError("Expected Harnessary configuration schemaVersion 1")
    suite.safe_settings(config)
    recipes = config.get("recipes")
    if not isinstance(recipes, list) or not recipes:
        raise ValueError("Declare at least one recipe")
    for recipe in recipes:
        if not isinstance(recipe, dict):
            raise ValueError("Expected a recipe object")
        if isinstance(recipe.get("stack"), str):
            recipe["stack"] = suite.read_json(path.parent / recipe["stack"], 256 * 1024)
        # Environment overrides apply to one local recipe; silently pointing a
        # multi-recipe experiment at a single model would destroy its meaning.
        if len(recipes) == 1:
            if os.environ.get("HARNESSARY_ENDPOINT"):
                recipe["endpoint"] = os.environ["HARNESSARY_ENDPOINT"]
            if os.environ.get("HARNESSARY_MODEL"):
                model = os.environ["HARNESSARY_MODEL"]
                old_model = recipe.get("apiModel")
                if old_model not in (model, "MODEL_ID", "${HARNESSARY_MODEL}", None):
                    raise ValueError("HARNESSARY_MODEL differs from the reviewed recipe; edit the model identity explicitly")
                recipe["apiModel"] = model
                for component in recipe.get("stack", {}).get("components", []):
                    if component.get("id") == recipe.get("modelComponent", "model"):
                        if component.get("name") == old_model:
                            component["name"] = model
                        component.setdefault("config", {})["apiModel"] = model
        if recipe.get("apiModel") in (None, "MODEL_ID", "${HARNESSARY_MODEL}"):
            raise ValueError("Set the exact apiModel in the configuration or HARNESSARY_MODEL")
        _resolve_paths(recipe.setdefault("settings", {}), path.parent)
    for setting in config.setdefault("settings", {}).values():
        if not isinstance(setting, dict):
            raise ValueError("Benchmark settings must be objects")
        _resolve_paths(setting, path.parent)
    depth = preset or config.get("depth")
    if depth:
        config = apply_depth(config, depth)
    elif config.get("selection") == {"depthDefault": True}:
        config = apply_depth(config, "standard")
    calibration_path = config.pop("calibrationFile", None)
    if calibration_path:
        apply_calibration(config, suite.read_json(path.parent / calibration_path))
    suite.safe_settings(config)
    return config


def recipe_identity(recipe):
    return suite.digest({k: recipe.get(k) for k in ("stack", "modelComponent", "apiModel", "endpoint", "settings")})


def apply_calibration(config, calibration):
    if calibration.get("format") != "harnessary-concurrency-calibration-v1":
        raise ValueError("Expected a Harnessary concurrency calibration")
    if len(config["recipes"]) != 1 or calibration.get("recipeIdentitySha256") != recipe_identity(config["recipes"][0]):
        raise ValueError("Calibration belongs to a different recipe; measure this recipe before using its recommendation")
    level = calibration.get("recommendedConcurrency")
    if type(level) is not int or level not in (1, 2, 4, 8, 16):
        raise ValueError("Calibration has no validated concurrency recommendation")
    measured = [r for r in calibration.get("levels", []) if r.get("concurrency") == level and r.get("failures") == 0 and r.get("completed", 0) > 0]
    if not measured:
        raise ValueError("Calibration recommendation lacks a completed measured level")
    from suite_upstream import BENCHMARKS
    for bid in suite.select(config.get("selection", {})):
        if bid in BENCHMARKS and BENCHMARKS[bid]["driver"] in ("lm-eval", "evalplus", "harbor", "tau"):
            setting = config.setdefault("settings", {}).setdefault(bid, {})
            setting.setdefault("concurrency", level)
            setting["concurrencyCalibrationSha256"] = suite.digest(calibration)
    return config


def compile_config(path, preset=None):
    config = load_config(path, preset)
    # Inputs have already been resolved against the user's config location.
    with tempfile.TemporaryDirectory(prefix="harnessary-plan-") as directory:
        source = Path(directory) / "resolved-config.json"
        atomic_json(source, config)
        return suite.compile_plan(source)


def summarize_plan(plan):
    """Expose ready ETA separately from blocked work and configured stop limits."""
    ready = [cell for cell in plan["cells"] if cell.get("preflight", {}).get("ready")]
    blocked = [cell for cell in plan["cells"] if not cell.get("preflight", {}).get("ready")]
    rates = plan.get("rates", {"source": "default"})
    estimate = suite.aggregate_estimates(ready, rates)
    full_estimate = plan["estimate"]
    limited = [cell["id"] for cell in ready if cell["estimate"].get("knownSeconds", 0) > cell["timeoutSeconds"]]
    successful = None if blocked or limited or estimate.get("totalSeconds") is None else estimate["totalSeconds"]
    warnings = []
    if blocked:
        warnings.append("Selected benchmarks have unmet prerequisites; their duration is excluded from the ready-work estimate. Full-suite completion is unknown.")
    if limited:
        warnings.append("Estimated work exceeds an execution budget. Increase the explicit budget or choose a shallower depth before running.")
    if estimate.get("unknownIds"):
        warnings.append("Some ready integrations have unmeasured preparation, generation, tools or scoring stages; a full completion time cannot be estimated.")
    return {"format": "harnessary-plan-summary-v1", "planSha256": suite.digest(plan), "selectedCells": len(plan["cells"]),
            "readyCells": len(ready), "blockedCells": len(blocked), "readyEstimate": estimate,
            "successfulSuiteCompletionSeconds": successful, "stopLimitSeconds": sum(c["timeoutSeconds"] for c in ready),
            "deadlineLimitedCells": limited, "allSelectedEstimate": full_estimate,
            "blocked": [{"cellId": c["id"], "benchmarkId": c["benchmarkId"], "issues": c["preflight"].get("issues", []),
                         "requirements": c["preflight"].get("requirements", [])} for c in blocked],
            "warnings": warnings, "note": "Depth time bands are targets. Estimates do not promise success. Stop limits and concurrent evaluation throughput are not individual-user latency."}
