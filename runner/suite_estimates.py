"""Side-effect-free estimates for the exact, validated suite cell schedule.

Token lengths, adaptive call counts and the 0.6–1.8 planning band are assumptions,
not measurements or confidence intervals. Concurrency never divides serial work.
Unknown stages deliberately prevent an apparently complete zero-second estimate.
"""
import json

from resource_paths import registry_text
from suite_workloads import (SUPPORTED_WORKLOAD_IDS, finite_number, integer,
                             plan_workload, validate_config)
from suite_performance import SUPPORTED_PERFORMANCE_IDS, profile_settings, build_cells

CATALOG = json.loads(registry_text("benchmark-suite-v1.json"))
INDEX = {row["id"]: row for row in CATALOG["benchmarks"]}
UPSTREAM = {row["id"]: row for row in json.loads(registry_text("suite-upstream-v1.json"))["benchmarks"]}
OVERRIDE_KEYS = {"expectedRequests", "inputTokens", "outputTokens", "expectedCalls",
                 "otherSeconds", "setupSeconds", "declaredDurationSeconds"}
GENERATION_DEFAULTS = {"upstream-ifeval", "upstream-mmlu-pro", "upstream-gpqa",
                       "upstream-math500", "upstream-aime"}
# These task families expand into leaves in lm-eval. A diagnostic limit is per
# leaf, so their aggregate full-set populations cannot determine limited counts.
GROUP_TASKS = {"mmlu_pro", "minerva_math500", "hendrycks_math500", "ruler", "longbench2"}


def _overrides(value):
    if value is None:
        return {}
    if not isinstance(value, dict) or set(value) - OVERRIDE_KEYS:
        raise ValueError("Unknown estimate override; expected timing assumptions only")
    result = {}
    for key, item in value.items():
        if key == "expectedRequests":
            result[key] = integer(item, 1, 10000000, key)
        elif key in ("inputTokens", "outputTokens"):
            result[key] = finite_number(item, 0, 8388608, key)
        elif key == "expectedCalls":
            result[key] = finite_number(item, 1, 10000, key)
        else:
            result[key] = finite_number(item, 0, 31536000 if key == "declaredDurationSeconds" else 604800, key)
    return result


def _rates(value):
    if value is None:
        value = CATALOG["defaults"]
    if not isinstance(value, dict):
        raise ValueError("rates must be an object")
    p = finite_number(value.get("prefillTps", CATALOG["defaults"]["prefillTps"]), .001, 1e9, "prefillTps")
    d = finite_number(value.get("decodeTps", CATALOG["defaults"]["decodeTps"]), .001, 1e9, "decodeTps")
    overhead = value.get("prefillIncludesOverhead", False)
    if type(overhead) is not bool:
        raise ValueError("prefillIncludesOverhead must be boolean")
    source = value.get("source", "default")
    if not isinstance(source, str) or not 1 <= len(source) <= 100:
        raise ValueError("rate source must be a short label")
    return {"prefillTps": p, "decodeTps": d, "prefillIncludesOverhead": overhead, "source": source}


def _fixed_override(override, requests, calls=1):
    if "expectedRequests" in override and override["expectedRequests"] != requests:
        raise ValueError("expectedRequests contradicts the validated fixed request schedule")
    if "expectedCalls" in override and override["expectedCalls"] != calls:
        raise ValueError("expectedCalls contradicts the validated fixed request schedule")


def _finish(benchmark_id, rates, override, parts, calls, bounds, assumptions, schedule,
            unknown=(), lower=None, upper=None, kind="serial-generation"):
    unknown = list(dict.fromkeys(unknown))
    known = sum(value for value in parts.values() if value is not None)
    if "declaredDurationSeconds" in override:
        declared = override["declaredDurationSeconds"]
        return {"benchmarkId": benchmark_id, "totalSeconds": declared, "knownSeconds": declared,
                "lowerSeconds": declared * .6, "upperSeconds": declared * 1.8,
                "prefillSeconds": None, "decodeSeconds": None, "otherSeconds": declared,
                "setupSeconds": 0, "calls": calls, "callBounds": bounds,
                "unknownComponents": [], "complete": True, "source": "manual", "rateSource": rates["source"],
                "estimateKind": "declared-total", "schedule": schedule, "assumptions": assumptions,
                "assumptionLabel": "User-declared duration includes every stage; phase allocation is unknown. Rough planning band, not a confidence interval."}
    if lower is None:
        lower = known * .6
    if upper is None and not unknown:
        upper = known * 1.8
    return {"benchmarkId": benchmark_id, "totalSeconds": None if unknown else known,
            "knownSeconds": known, "lowerSeconds": lower, "upperSeconds": None if unknown else upper,
            **parts, "calls": calls, "callBounds": bounds, "unknownComponents": unknown,
            "complete": not unknown, "source": "manual" if override else rates["source"],
            "rateSource": rates["source"], "estimateKind": "partial" if unknown else kind,
            "schedule": schedule, "assumptions": assumptions,
            "assumptionLabel": "Rough planning range, not a statistical confidence interval. Token lengths and adaptive calls are assumptions. Serial work is never divided by concurrency; unknown stages are excluded from knownSeconds."}


def _token_assumptions(baseline, override, cap, default_input=None, default_output=None):
    input_tokens = override.get("inputTokens", default_input if default_input is not None else baseline.get("inputTokens", 0))
    output_tokens = override.get("outputTokens", default_output if default_output is not None else baseline.get("outputTokens", 0))
    if cap is not None:
        if "outputTokens" in override and output_tokens > cap:
            raise ValueError("Expected output tokens exceed the configured output cap")
        output_tokens = min(output_tokens, cap)
    return input_tokens, output_tokens


def _parts(calls, input_tokens, output_tokens, rates, other, setup):
    return {"prefillSeconds": None if calls is None or input_tokens is None else calls * input_tokens / rates["prefillTps"],
            "decodeSeconds": None if calls is None or output_tokens is None else calls * output_tokens / rates["decodeTps"],
            "otherSeconds": 0 if calls is None else calls * other, "setupSeconds": setup}


def _native_workload(benchmark_id, config, rates, override, baseline):
    plan = plan_workload(benchmark_id, config)
    settings, counts = plan["settings"], plan["counts"]
    requests = counts["scheduledAttempts"]
    if benchmark_id == "conversation":
        requests = counts["scheduledModelCalls"]
    adaptive = benchmark_id in ("structured-output", "tool-use", "agentic")
    maximum_each = counts["maximumModelCalls"] / requests
    expected_each = override.get("expectedCalls", min(baseline.get("expectedCalls", 1), maximum_each))
    if "expectedRequests" in override and override["expectedRequests"] != requests:
        raise ValueError("expectedRequests contradicts the validated workload schedule")
    if adaptive:
        if not 1 <= expected_each <= maximum_each:
            raise ValueError("expectedCalls must fit the configured repair/tool-call bounds")
    else:
        _fixed_override(override, requests)
    calls = requests * expected_each
    low_calls = requests if adaptive else calls
    high_calls = counts["maximumModelCalls"] if adaptive else calls
    cap = settings["maxTokens"]
    input_tokens, output_tokens = _token_assumptions(baseline, override, cap)
    request_overhead = 0 if rates["prefillIncludesOverhead"] else baseline.get("requestOverheadSeconds", 0)
    other = override.get("otherSeconds", baseline.get("otherSeconds", 0)) + request_overhead
    setup = override.get("setupSeconds", baseline.get("setupSeconds", 0))
    per_call = input_tokens / rates["prefillTps"] + output_tokens / rates["decodeTps"] + other
    assumptions = {"inputTokensPerCall": input_tokens, "expectedOutputTokensPerCall": output_tokens,
                   "outputCapTokensPerCall": cap, "expectedCallsPerRequest": expected_each,
                   "otherSecondsPerCall": other, "tokenLengthSource": "manual" if {"inputTokens", "outputTokens"} & set(override) else "catalog planning assumptions",
                   "adaptiveCalls": "first-pass only; upper scenario includes all permitted repairs" if benchmark_id == "structured-output" else "catalog expected tool-loop calls; actual calls depend on the model" if adaptive else "fixed scheduled path",
                   "rangeMultipliers": [.6, 1.8], "noConcurrencyScaling": True}
    return _finish(benchmark_id, rates, override, _parts(calls, input_tokens, output_tokens, rates, other, setup), calls,
                   {"minimum": counts["minimumModelCalls"], "maximum": counts["maximumModelCalls"], "expected": calls},
                   assumptions, {**counts, "requests": requests, "repeats": settings["repeats"],
                                 "structuredModes": settings.get("structuredModes"), "maxToolCalls": settings.get("maxToolCalls")},
                   lower=setup + low_calls * per_call * .6, upper=setup + high_calls * per_call * 1.8)


def _context_sum(targets, count):
    cycles, tail = divmod(count, len(targets))
    return cycles * sum(targets) + sum(targets[:tail])


def _native_performance(benchmark_id, config, rates, override, baseline):
    _, _, supplied = validate_config(config)
    settings = profile_settings(benchmark_id, supplied)
    cells = build_cells(benchmark_id, settings)
    warmups = settings["warmups"]
    warm_count = len(cells) * warmups
    duration = settings["durationSeconds"]
    cap = settings["outputTokens"]
    _, output_tokens = _token_assumptions(baseline, override, cap, default_output=cap)
    other = override.get("otherSeconds", baseline.get("otherSeconds", 0))
    # The old soak estimate's otherSeconds was a drain allowance, not per call.
    if duration is not None and "otherSeconds" not in override:
        other = 0
    other += 0 if rates["prefillIncludesOverhead"] else baseline.get("requestOverheadSeconds", 0)
    setup = override.get("setupSeconds", baseline.get("setupSeconds", 0))
    if "expectedCalls" in override and override["expectedCalls"] != 1:
        raise ValueError("Performance requests contain exactly one model call")
    schedule = {"profileCells": len(cells), "warmupRequests": warm_count, "measuredRequests": None if duration is not None else len(cells) * settings["requests"],
                "maxMeasuredRequests": settings["maxRequests"] if duration is not None else len(cells) * settings["requests"],
                "durationSeconds": duration, "cells": cells}
    assumptions = {"expectedOutputTokensPerCall": output_tokens, "outputCapTokensPerCall": cap,
                   "otherSecondsPerCall": other, "inputTokensPerCall": override.get("inputTokens"),
                   "tokenLengthSource": "manual" if {"inputTokens", "outputTokens"} & set(override) else "context targets and generation cap; approximate until endpoint usage",
                   "outputAssumption": "Generator requests continued output to the cap; early stopping can shorten it.",
                   "cacheSpeedupAssumed": False, "noConcurrencyScaling": True, "rangeMultipliers": [.6, 1.8]}
    if duration is None:
        calls = len(cells) * (settings["requests"] + warmups)
        _fixed_override(override, calls)
        tokens = calls * override["inputTokens"] if "inputTokens" in override else sum(
            _context_sum(cell["contextTargets"], settings["requests"]) + _context_sum(cell["contextTargets"], warmups) for cell in cells)
        parts = _parts(calls, tokens / calls, output_tokens, rates, other, setup)
        assumptions["totalInputTokens"] = tokens
        return _finish(benchmark_id, rates, override, parts, calls, {"minimum": calls, "maximum": calls, "expected": calls}, assumptions, schedule)
    cell = cells[0]
    warm_tokens = warm_count * override["inputTokens"] if "inputTokens" in override else _context_sum(cell["contextTargets"], warmups)
    warm_parts = _parts(warm_count, 0, output_tokens, rates, other, setup)
    warm_parts["prefillSeconds"] = warm_tokens / rates["prefillTps"]
    one_input = override.get("inputTokens", max(cell["contextTargets"]))
    one_call = one_input / rates["prefillTps"] + output_tokens / rates["decodeTps"] + other
    drain = min(settings["timeoutSeconds"], one_call)
    warm_seconds = sum(warm_parts.values()) - setup
    warm_parts["otherSeconds"] += duration + drain
    calls = override.get("expectedRequests")
    minimum_calls = warm_count + 1
    maximum_calls = warm_count + settings["maxRequests"]
    if calls is not None and not minimum_calls <= calls <= maximum_calls:
        raise ValueError("expectedRequests must fit the fixed-window warmup/request-cap bounds")
    schedule.update(launchWindowSeconds=duration, drainTimeoutSeconds=settings["timeoutSeconds"])
    assumptions.update(drainAllowanceSeconds=drain, windowAccounting="warmups + full launch window + one concurrent drain allowance; request cap can end the run earlier",
                       phaseAccounting="prefill/decode cover warmups only; measured generation is already inside the launch window and drain")
    return _finish(benchmark_id, rates, override, warm_parts, calls,
                   {"minimum": minimum_calls, "maximum": maximum_calls, "expected": calls}, assumptions, schedule,
                   lower=setup + warm_seconds * .6 + min(duration, one_call * .6),
                   upper=setup + warm_seconds * 1.8 + duration + settings["timeoutSeconds"], kind="fixed-window")


def _upstream_schedule(benchmark_id, settings):
    spec = UPSTREAM[benchmark_id]
    variant, limit = settings.get("variant", "full"), settings.get("limit")
    if variant not in ("full", "diagnostic") or (variant == "full" and limit is not None):
        raise ValueError("Full upstream runs cannot have a limit; select diagnostic explicitly")
    if variant == "diagnostic" and spec["driver"] != "bfcl":
        limit = integer(limit, 1, 100000, "diagnostic limit")
    if spec["driver"] == "bfcl" and limit is not None:
        raise ValueError("BFCL does not support arbitrary sample limits")
    tasks = settings.get("tasks", spec.get("defaultTasks", []))
    if spec["driver"] == "lm-eval":
        if not isinstance(tasks, list) or not 1 <= len(tasks) <= 32 or any(not isinstance(task, str) for task in tasks) or len(set(tasks)) != len(tasks) or any(task not in spec["allowedTasks"] for task in tasks):
            raise ValueError("Select distinct allowlisted upstream tasks")
    else:
        tasks = []
    count, reason = None, None
    if benchmark_id in GENERATION_DEFAULTS:
        if variant == "diagnostic" and any(task in GROUP_TASKS for task in tasks):
            reason = "diagnostic limit applies per leaf; leaf populations are unavailable"
        else:
            count = sum(min(spec["taskCount"], limit) if limit is not None else spec["taskCount"] for _ in tasks)
    expected = settings.get("expectedTaskIds")
    if expected is not None:
        if not isinstance(expected, list) or not 1 <= len(expected) <= 100000 or any(not isinstance(task, (str, int)) or isinstance(task, bool) or not 1 <= len(str(task)) <= 200 for task in expected) or len(set(map(str, expected))) != len(expected):
            raise ValueError("expectedTaskIds must contain distinct bounded task identifiers")
        if spec["driver"] in ("harbor", "tau", "livecodebench"):
            count = min(len(expected), limit) if limit is not None else len(expected)
            if spec["driver"] in ("harbor", "tau"):
                count *= integer(settings.get("trials", 1), 1, 20, "trials")
    return {"driver": spec["driver"], "executionMode": spec["executionMode"], "variant": variant,
            "limitPerLeaf": limit if spec["driver"] == "lm-eval" else None, "limit": limit,
            "tasks": tasks, "requests": count, "fullTaskCountPerSelection": spec.get("taskCount"),
            "countUncertainty": reason}


def _upstream(benchmark_id, config, rates, override, baseline):
    settings, spec = config.get("settings", {}), UPSTREAM[benchmark_id]
    schedule = _upstream_schedule(benchmark_id, settings)
    cap = settings.get("maxOutputTokens")
    if cap is not None:
        cap = integer(cap, 1, 131072, "maxOutputTokens")
    requests = schedule["requests"]
    if "expectedRequests" in override:
        if requests is not None and override["expectedRequests"] != requests:
            raise ValueError("expectedRequests contradicts the selected upstream task population")
        requests = override["expectedRequests"]
    mode = spec["executionMode"]
    if mode in ("likelihood", "scoring"):
        if mode == "likelihood" and cap is not None:
            raise ValueError("Output caps do not apply to likelihood scoring")
        # Neither chat rates nor generation token overrides estimate these stages.
        return _finish(benchmark_id, rates, override,
                       {"prefillSeconds": None, "decodeSeconds": None, "otherSeconds": 0, "setupSeconds": override.get("setupSeconds", 0)},
                       None, {"minimum": None, "maximum": None, "expected": None},
                       {"method": "Requires a directly declared total duration; autoregressive token rates are inapplicable", "outputCapTokensPerCall": cap},
                       schedule, unknown=[mode + "-duration", "setup"] if "setupSeconds" not in override else [mode + "-duration"])
    each = override.get("expectedCalls", 1 if mode == "generation" else None)
    calls = None if requests is None or each is None else requests * each
    if calls is not None and calls > 10000000:
        raise ValueError("Expected model call count exceeds ten million")
    known_default = benchmark_id in GENERATION_DEFAULTS
    input_tokens, output_tokens = _token_assumptions(baseline, override, cap, default_input=1024 if known_default else 0, default_output=512 if known_default else 0)
    if not known_default and "inputTokens" not in override:
        input_tokens = None
    if not known_default and "outputTokens" not in override:
        output_tokens = None
    unknown = []
    if calls is None:
        unknown.append("model-call-count")
    if input_tokens is None:
        unknown.append("input-token-volume")
    if output_tokens is None:
        unknown.append("output-token-volume")
    if "setupSeconds" not in override:
        unknown.append("setup-and-data-loading")
    if "otherSeconds" not in override:
        unknown.append("grading-and-harness-overhead")
        if mode == "agent":
            unknown.append("tools-and-environment")
    if spec["driver"] == "tau":
        unknown.append("user-simulator-model")
    other, setup = override.get("otherSeconds", 0), override.get("setupSeconds", 0)
    if calls is None and other:
        unknown.append("other-duration-with-unknown-call-count")
    assumptions = {"inputTokensPerCall": input_tokens, "expectedOutputTokensPerCall": output_tokens,
                   "outputCapTokensPerCall": cap, "expectedCallsPerRequest": each,
                   "otherSecondsPerCall": other, "tokenLengthSource": "manual" if {"inputTokens", "outputTokens"} & set(override) else "generic 1,024 input / 512 output planning assumptions; not benchmark measurements" if known_default else "unknown",
                   "countSource": "manual" if "expectedRequests" in override else "registered task populations and explicit task selections",
                   "noConcurrencyScaling": True, "rangeMultipliers": [.6, 1.8]}
    return _finish(benchmark_id, rates, override, _parts(calls, input_tokens, output_tokens, rates, other, setup), calls,
                   {"minimum": calls if mode == "generation" else requests, "maximum": calls if mode == "generation" else None, "expected": calls},
                   assumptions, schedule, unknown=unknown)


def estimate_cell(benchmark_id, config, rates=None, override=None):
    """Estimate one merged execution cell; no requests, processes or output writes.

    expectedRequests counts scheduled base requests (conversation turns, structured
    mode/case attempts, or agent tasks). expectedCalls is an average multiplier for
    adaptive tasks. Performance expectedRequests includes warmups. otherSeconds is
    per model call, setupSeconds once per cell, and declaredDurationSeconds is an
    explicit all-stage total. Fixed schedule counts cannot be changed by estimates.
    """
    if benchmark_id not in INDEX:
        raise ValueError("Unknown benchmark ID")
    if not isinstance(config, dict) or not isinstance(config.get("settings", {}), dict):
        raise ValueError("Expected configuration with a settings object")
    rates, override = _rates(rates), _overrides(override)
    baseline = INDEX[benchmark_id].get("estimate", {})
    if benchmark_id in SUPPORTED_WORKLOAD_IDS:
        return _native_workload(benchmark_id, config, rates, override, baseline)
    if benchmark_id in SUPPORTED_PERFORMANCE_IDS:
        return _native_performance(benchmark_id, config, rates, override, baseline)
    if benchmark_id in UPSTREAM:
        return _upstream(benchmark_id, config, rates, override, baseline)
    raise ValueError("Benchmark has no registered estimator")
