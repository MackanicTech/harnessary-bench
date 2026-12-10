"""Bounded cross-engine streaming performance profiles with explicit provenance.

Client timings are not GPU timings. Text targets are approximate until endpoint
usage reports actual token counts. Unique/shared prefixes express request policy,
not proof that server caches were cold/warm. SSE chunks are never counted as tokens.
"""
import concurrent.futures
import hashlib
import http.client
import json
import math
import os
import socket
import statistics
import time
import urllib.error
import urllib.request

from chat_smoke import NoRedirect
from bench_checkpoint import Checkpoint, EvidenceSegment
from suite_workloads import (EvidenceWriter, canonical, finite_number, integer, metric, parse_json, percentile,
                             request_headers, sampling_settings, set_remaining_timeout, sha256,
                             usage_fields, utc_now, validate_config)

SUPPORTED_PERFORMANCE_IDS = ("perf-prefill", "perf-decode", "perf-context", "perf-concurrency", "perf-cache", "perf-mixed", "perf-soak")
SUPPORTED_IDS = SUPPORTED_PERFORMANCE_IDS
PROTOCOL_VERSION = "2"
MAX_STREAM_BYTES = 4 * 1024 * 1024
MAX_EVENT_BYTES = 256 * 1024
MAX_EVENTS = 8192
MAX_ATTEMPTS = 128
MAX_DURATION_ATTEMPTS = 512

PREFILL_METHOD = "client estimate: endpoint prompt tokens / time to first nonempty reasoning or content delta; includes queue, network, buffering and cache effects, not native prefill"
DECODE_METHOD = "client estimate: (reported output-window tokens - 1) / first-to-last output time; assumes one token in first delta; chunk buffering affects accuracy, not native decode"
REPORTED_PREFILL_METHOD = "endpoint timings.prompt_per_second verbatim; declared engine rate, not independently observed"
REPORTED_DECODE_METHOD = "endpoint timings.predicted_per_second verbatim; declared engine rate, not independently observed"
DERIVED_PREFILL_METHOD = "endpoint prompt_n / prompt_ms; derived from declared engine timing, not a supplied rate"
DERIVED_DECODE_METHOD = "endpoint decode_window_tokens / predicted_ms when supplied, otherwise predicted_n / predicted_ms; declared numerator scope retained, not a supplied rate"
COVERAGE_POLICY = "full-launch-window-v1"
TIMING_FIELDS = ("promptTokens", "completionTokens", "prefillMs", "decodeMs", "decodeWindowTokens",
                 "reportedPrefillTokensPerSecond", "reportedDecodeTokensPerSecond")
OBSERVATION_FIELDS = ("request", "cellId", "warmup", "contextTarget", "promptSha256", "startMs", "scheduledMs",
                      "elapsedMs", "status", "httpStatus", "firstOutputMs", "firstReasoningMs", "firstVisibleMs",
                      "lastOutputMs", "lastVisibleMs", "outputEvents", "reasoningEvents", "visibleBytes",
                      "reasoningBytes", "promptTokens", "completionTokens", "reasoningTokens", "cachedPromptTokens",
                      "finishReason", "p50OutputEventGapMs", "p95OutputEventGapMs", "evidenceOrdinal")


def profile_settings(benchmark_id, supplied):
    if benchmark_id not in SUPPORTED_PERFORMANCE_IDS:
        raise ValueError("Unsupported performance profile")
    default_contexts = [512, 2048, 8192, 32768] if benchmark_id in ("perf-prefill", "perf-context") else [2048]
    contexts = supplied.get("contexts", default_contexts)
    if type(contexts) is int:
        contexts = [contexts]
    if not isinstance(contexts, list) or not 1 <= len(contexts) <= 8:
        raise ValueError("contexts must contain 1–8 approximate token targets")
    contexts = [integer(value, 32, 262144, "context target") for value in contexts]
    if len(set(contexts)) != len(contexts):
        raise ValueError("Duplicate context targets")
    concurrency = supplied.get("concurrency", [1, 2, 4, 8] if benchmark_id == "perf-concurrency" else [4] if benchmark_id == "perf-mixed" else [1])
    if type(concurrency) is int:
        concurrency = [concurrency]
    if not isinstance(concurrency, list) or not 1 <= len(concurrency) <= 8:
        raise ValueError("concurrency must contain 1–8 levels")
    concurrency = [integer(value, 1, 16, "concurrency") for value in concurrency]
    if len(set(concurrency)) != len(concurrency):
        raise ValueError("Duplicate concurrency levels")
    output = integer(supplied.get("maxTokens", supplied.get("outputTokens", 8 if benchmark_id == "perf-prefill" else 256)), 1, 32768, "outputTokens")
    requests = integer(supplied.get("requests", 8), 1, 32, "requests")
    warmups = integer(supplied.get("warmups", 1), 0, 4, "warmups")
    timeout = finite_number(supplied.get("timeoutSeconds", 60), .1, 300, "timeoutSeconds")
    duration = supplied.get("durationSeconds", 60 if benchmark_id == "perf-soak" else None)
    if duration is not None:
        duration = finite_number(duration, .1, 3600, "durationSeconds")
    maximum = integer(supplied.get("maxRequests", MAX_ATTEMPTS), 1,
                      MAX_DURATION_ATTEMPTS if duration is not None else MAX_ATTEMPTS, "maxRequests")
    policy = supplied.get("cachePolicy", "unique-prefix")
    if policy not in ("unique-prefix", "shared-prefix"):
        raise ValueError("cachePolicy must be unique-prefix or shared-prefix")
    usage = supplied.get("includeUsage", True)
    if type(usage) is not bool:
        raise ValueError("includeUsage must be boolean")
    settings = {"contexts": contexts, "contextUnit": "approximate target tokens at four text characters per token; use reported promptTokens for measured length",
                "outputTokens": output, "requests": requests, "warmups": warmups, "concurrency": concurrency,
                "timeoutSeconds": timeout, "durationSeconds": duration, "maxRequests": maximum,
                "cachePolicy": policy, "cacheState": "unverified; no cache flush or server configuration performed",
                "coveragePolicy": COVERAGE_POLICY,
                "includeUsage": usage, "scheduling": "bounded closed-loop concurrency; requests start when a slot is free",
                "transportRetries": 0, "effectivePrefillMethod": PREFILL_METHOD, "decodeMethod": DECODE_METHOD,
                "streamGapMeaning": "inter-output-event gaps, not inter-token latency; one event may contain multiple tokens",
                "appliedRequestSettings": {**sampling_settings(supplied), "max_tokens": output, "stream": True}}
    used = {"contexts", "outputTokens", "maxTokens", "requests", "warmups", "concurrency", "timeoutSeconds", "durationSeconds", "maxRequests", "cachePolicy", "includeUsage", "temperature", "topP", "seed", "reasoningEffort"}
    settings["declaredOnlySettings"] = {key: value for key, value in supplied.items() if key not in used}
    return settings


def build_cells(benchmark_id, settings):
    contexts, concurrencies = settings["contexts"], settings["concurrency"]
    shapes = []
    if benchmark_id == "perf-cache":
        for context in contexts:
            for concurrency in concurrencies:
                for policy in ("unique-prefix", "shared-prefix"):
                    shapes.append((context, concurrency, policy, "uniform"))
    elif benchmark_id == "perf-mixed":
        short = contexts[0]
        mixed = contexts if len(contexts) > 1 else [short, min(262144, max(32768, short * 4))]
        for concurrency in concurrencies:
            shapes.extend([(short, concurrency, settings["cachePolicy"], "uniform"),
                           (mixed, concurrency, settings["cachePolicy"], "alternating-contexts")])
    else:
        for context in contexts:
            for concurrency in concurrencies:
                shapes.append((context, concurrency, settings["cachePolicy"], "uniform"))
    if len(shapes) > 12:
        raise ValueError("Performance profile exceeds 12 cells; split the plan")
    if settings["durationSeconds"] is not None and len(shapes) != 1:
        raise ValueError("Fixed-duration performance requires one context/concurrency cell")
    if settings["durationSeconds"] is None and len(shapes) * settings["requests"] > MAX_ATTEMPTS:
        raise ValueError("Performance profile exceeds 128 measured attempts; split the plan")
    return [{"id": "cell-%02d" % (i + 1), "contextTargets": context if isinstance(context, list) else [context],
             "concurrency": concurrency, "cachePolicy": policy, "shape": shape,
             "requestedSamples": settings["maxRequests"] if settings["durationSeconds"] is not None else settings["requests"]}
            for i, (context, concurrency, policy, shape) in enumerate(shapes)]


def make_prompt(target, nonce):
    passage = "The observatory records wind, cloud, temperature and pressure. Its team compares instrument readings, checks anomalies and writes numbered observations. "
    chars = target * 4
    body = (passage * (chars // len(passage) + 1))[:chars]
    return "Request marker: %s\n%s\nContinue with a long numbered sequence of distinct observations about this passage. Keep generating until the requested output limit." % (nonce, body)


def backend_timings(value):
    if not isinstance(value, dict):
        return None
    result = {}
    for native, target in (("prompt_n", "promptTokens"), ("predicted_n", "completionTokens"), ("decode_window_tokens", "decodeWindowTokens")):
        number = value.get(native)
        result[target] = number if type(number) is int and 0 <= number <= 2147483647 else None
    for native, target in (("prompt_ms", "prefillMs"), ("predicted_ms", "decodeMs")):
        number = value.get(native)
        result[target] = number if type(number) in (int, float) and math.isfinite(number) and number > 0 else None
    for native, target in (("prompt_per_second", "reportedPrefillTokensPerSecond"), ("predicted_per_second", "reportedDecodeTokensPerSecond")):
        number = value.get(native)
        result[target] = number if type(number) in (int, float) and math.isfinite(number) and 0 <= number <= 1e12 else None
    return result if any(v is not None for v in result.values()) else None


def stream_request(url, model, prompt, settings, tag, origin):
    started = time.monotonic()
    payload = {"model": model, "messages": [{"role": "system", "content": "Follow the user's generation instructions."},
                                             {"role": "user", "content": prompt}], **settings["appliedRequestSettings"]}
    if settings["includeUsage"]:
        payload["stream_options"] = {"include_usage": True}
    row = {"request": tag["request"], "cellId": tag["cellId"], "warmup": tag["warmup"],
           "contextTarget": tag["contextTarget"], "promptSha256": hashlib.sha256(prompt.encode()).hexdigest(),
           "startMs": round((started - origin) * 1000, 3), "scheduledMs": tag["scheduledMs"], "elapsedMs": 0, "status": "incomplete-stream", "httpStatus": None,
           "firstOutputMs": None, "firstReasoningMs": None, "firstVisibleMs": None, "lastOutputMs": None,
           "lastVisibleMs": None, "outputEvents": 0, "reasoningEvents": 0, "visibleBytes": 0, "reasoningBytes": 0,
           "promptTokens": None, "completionTokens": None, "reasoningTokens": None, "cachedPromptTokens": None,
           "finishReason": None, "effectivePrefillTokensPerSecond": None, "decodeTokensPerSecond": None,
           "decodeTokenScope": None, "decodeUnavailableReason": None, "p50OutputEventGapMs": None, "p95OutputEventGapMs": None,
            "endpointReportedPrefillTokensPerSecond": None, "endpointReportedDecodeTokensPerSecond": None,
            "endpointDerivedPrefillTokensPerSecond": None, "endpointDerivedDecodeTokensPerSecond": None,
            "endpointDecodeTokenScope": None, "endpointTimings": None}
    events, gaps, visible_parts, reasoning_parts = [], [], [], []
    done, byte_count, previous, timing = False, 0, None, None

    def consume(raw_event):
        nonlocal done, previous, timing
        now = round((time.monotonic() - started) * 1000, 3)
        if len(events) >= MAX_EVENTS:
            raise ValueError("Event count limit")
        if raw_event == "[DONE]":
            done = True
            events.append({"elapsedMs": now, "data": "[DONE]"})
            return
        valid, obj = parse_json(raw_event)
        if not valid:
            events.append({"elapsedMs": now, "dataText": raw_event, "valid": False})
            raise ValueError("Invalid SSE JSON")
        events.append({"elapsedMs": now, "data": obj})
        if not isinstance(obj, dict) or obj.get("error"):
            raise ValueError("Invalid SSE object")
        if isinstance(obj.get("usage"), dict):
            row.update({key: value for key, value in usage_fields(obj["usage"]).items() if value is not None})
        candidate = backend_timings(obj.get("timings"))
        if candidate:
            timing = candidate
        choices = obj.get("choices")
        if not isinstance(choices, list) or len(choices) > 1:
            raise ValueError("Expected a single streamed choice")
        if not choices:
            return
        choice = choices[0]
        if not isinstance(choice, dict) or choice.get("index", 0) != 0:
            raise ValueError("Unexpected choice")
        delta = choice.get("delta") or {}
        if not isinstance(delta, dict) or delta.get("tool_calls") or delta.get("function_call"):
            raise ValueError("Expected text-only performance response")
        visible, reasoning = delta.get("content") or "", delta.get("reasoning_content") or delta.get("reasoning") or ""
        if not isinstance(visible, str) or not isinstance(reasoning, str):
            raise ValueError("Invalid delta content")
        if visible or reasoning:
            if row["firstOutputMs"] is None:
                row["firstOutputMs"] = now
            if reasoning:
                if row["firstReasoningMs"] is None:
                    row["firstReasoningMs"] = now
                row["reasoningEvents"] += 1
                row["reasoningBytes"] += len(reasoning.encode("utf-8"))
                reasoning_parts.append(reasoning)
            if visible:
                if row["firstVisibleMs"] is None:
                    row["firstVisibleMs"] = now
                row["lastVisibleMs"] = now
                row["visibleBytes"] += len(visible.encode("utf-8"))
                visible_parts.append(visible)
            if previous is not None:
                gaps.append(max(0, now - previous))
            previous = now
            row["lastOutputMs"] = now
            row["outputEvents"] += 1
        reason = choice.get("finish_reason")
        if reason is not None:
            if not isinstance(reason, str):
                raise ValueError("Invalid finish reason")
            row["finishReason"] = reason if reason in ("stop", "length", "content_filter") else "other"

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    req = urllib.request.Request(url, canonical(payload).encode(), request_headers(True), method="POST")
    try:
        with opener.open(req, timeout=settings["timeoutSeconds"]) as response:
            row["httpStatus"] = response.status
            if "text/event-stream" not in (response.headers.get("Content-Type") or "").lower():
                raise ValueError("Expected SSE content type")
            pending, fields, field_bytes = b"", [], 0
            while not done:
                set_remaining_timeout(response, started + settings["timeoutSeconds"])
                piece = response.read1(65536)
                if not piece:
                    break
                byte_count += len(piece)
                if byte_count > MAX_STREAM_BYTES:
                    row["status"] = "oversize"
                    break
                pending += piece
                if len(pending) > MAX_EVENT_BYTES and b"\n" not in pending:
                    raise ValueError("SSE line exceeds limit")
                while b"\n" in pending and not done:
                    raw_line, pending = pending.split(b"\n", 1)
                    if len(raw_line) > MAX_EVENT_BYTES:
                        raise ValueError("SSE line exceeds limit")
                    line = raw_line.decode("utf-8", errors="strict").rstrip("\r")
                    if not line:
                        if fields:
                            consume("\n".join(fields))
                            fields, field_bytes = [], 0
                    elif line.startswith("data:"):
                        field_bytes += len(raw_line)
                        if field_bytes > MAX_EVENT_BYTES:
                            raise ValueError("SSE event exceeds limit")
                        fields.append(line[5:].lstrip(" "))
            if done and row["firstOutputMs"] is not None and row["finishReason"] is not None:
                row["status"] = "ok"
    except urllib.error.HTTPError as exc:
        row.update(status="http-error", httpStatus=exc.code)
        exc.close()
    except (TimeoutError, socket.timeout):
        row["status"] = "timeout"
    except urllib.error.URLError as exc:
        row["status"] = "timeout" if isinstance(exc.reason, (TimeoutError, socket.timeout)) else "network-error"
    except (OSError, http.client.HTTPException):
        row["status"] = "network-error"
    except (ValueError, TypeError, KeyError, IndexError, UnicodeError, RecursionError):
        row["status"] = "invalid-response"
    row["elapsedMs"] = round((time.monotonic() - started) * 1000, 3)
    key = os.environ.get("HARNESSARY_MODEL_API_KEY")
    if key and (key in "".join(visible_parts) or key in "".join(reasoning_parts) or key in canonical(events)):
        events = []
        row["status"] = "credential-echo"
    row["p50OutputEventGapMs"] = percentile(gaps, .5)
    row["p95OutputEventGapMs"] = percentile(gaps, .95)
    if row["status"] == "ok":
        if row["promptTokens"] is not None and row["firstOutputMs"] and row["firstOutputMs"] > 0:
            row["effectivePrefillTokensPerSecond"] = row["promptTokens"] / (row["firstOutputMs"] / 1000)
        count, first, last, scope = row["completionTokens"], row["firstOutputMs"], row["lastOutputMs"], "reported-completion-inclusive"
        if row["reasoningTokens"] and row["reasoningEvents"] == 0 and count is not None:
            count -= row["reasoningTokens"]
            first, last, scope = row["firstVisibleMs"], row["lastVisibleMs"], "reported-visible-completion-excluding-hidden-reasoning"
        accounting_known = row["reasoningTokens"] is not None
        accounting_consistent = not (row["reasoningEvents"] > 0 and row["reasoningTokens"] == 0)
        if count is not None and count > 1 and first is not None and last is not None and last > first and accounting_known and accounting_consistent:
            row["decodeTokensPerSecond"] = (count - 1) / ((last - first) / 1000)
            row["decodeTokenScope"] = scope
        else:
            row["decodeUnavailableReason"] = "reasoning-token-accounting-unknown" if not accounting_known else "reasoning-stream-usage-inconsistent" if not accounting_consistent else "insufficient-token-count-or-output-window"
        if timing:
            row["endpointTimings"] = timing
            row["endpointReportedPrefillTokensPerSecond"] = timing["reportedPrefillTokensPerSecond"]
            row["endpointReportedDecodeTokensPerSecond"] = timing["reportedDecodeTokensPerSecond"]
            if timing["promptTokens"] is not None and timing["prefillMs"]:
                row["endpointDerivedPrefillTokensPerSecond"] = timing["promptTokens"] / (timing["prefillMs"] / 1000)
            numerator = timing["decodeWindowTokens"] if timing["decodeWindowTokens"] is not None else timing["completionTokens"]
            if numerator is not None and timing["decodeMs"]:
                row["endpointDerivedDecodeTokensPerSecond"] = numerator / (timing["decodeMs"] / 1000)
                row["endpointDecodeTokenScope"] = "declared-decode-window" if timing["decodeWindowTokens"] is not None else "declared-completion-total"
    else:
        # Partial endpoint usage remains raw evidence, never successful throughput.
        for field in ("promptTokens", "completionTokens", "reasoningTokens", "cachedPromptTokens"):
            row[field] = None
    for field, value in row.items():
        if type(value) is float:
            row[field] = round(value, 6) if math.isfinite(value) else None
    return row, {"type": "stream", "tag": tag, "request": payload, "events": events, "endpointTimings": timing,
                 "responseBytes": byte_count, "observation": copy_row(row)}


def copy_row(row):
    return dict(row)


def observed_prompt_tokens(rows):
    values = [row["promptTokens"] for row in rows if row["status"] == "ok" and row["promptTokens"] is not None]
    return {"min": min(values) if values else None, "p50": statistics.median(values) if values else None,
            "max": max(values) if values else None, "sampleSize": len(values), "missingCount": len(rows) - len(values)}


def cell_observations(rows):
    """Actual successful measured-request scopes, not requested token targets."""
    fields = {key: [row[field] for row in rows if row["status"] == "ok" and row[field] is not None]
              for key, field in (("firstOutput", "firstOutputMs"), ("firstVisible", "firstVisibleMs"),
                                 ("requestLatency", "elapsedMs"), ("cachedPromptTokens", "cachedPromptTokens"))}
    median = lambda key: round(statistics.median(fields[key]), 6) if fields[key] else None
    return {"p50FirstOutputMs": median("firstOutput"), "p50FirstVisibleMs": median("firstVisible"),
            "p50RequestLatencyMs": median("requestLatency"),
            "p95RequestLatencyMs": percentile(fields["requestLatency"], .95),
            "p50CachedPromptTokens": median("cachedPromptTokens"),
            "sampleCounts": {key: len(values) for key, values in fields.items()}}


def measurement_coverage(duration, wall_seconds, stop_reason):
    timed = duration is not None
    complete = not timed or stop_reason == "duration-deadline"
    return {"objective": "duration" if timed else "requests", "targetSeconds": duration,
            "observedSeconds": round(wall_seconds, 6), "state": "complete" if complete else "incomplete",
            "reason": "duration-window-completed" if timed and complete else "request-cap-before-duration" if timed else "request-count-completed"}


def run_cell(url, model, settings, cell, writer, nonce):
    origin, rows, warmups = time.monotonic(), [], []
    def work(index, warmup=False, scheduled=None):
        context = cell["contextTargets"][(index - 1) % len(cell["contextTargets"])]
        marker = nonce + "-shared-" + cell["id"] if cell["cachePolicy"] == "shared-prefix" else nonce + "-" + cell["id"] + ("-warm-" if warmup else "-request-") + str(index)
        tag = {"request": index, "cellId": cell["id"], "warmup": warmup, "contextTarget": context,
               "scheduledMs": round((time.monotonic() - origin) * 1000, 3) if scheduled is None else scheduled}
        return stream_request(url, model, make_prompt(context, marker), settings, tag, origin)
    for index in range(1, settings["warmups"] + 1):
        row, raw = work(index, True)
        row["evidenceOrdinal"] = writer.write(raw)
        warmups.append(row)
    batch_start = time.monotonic()
    duration = settings["durationSeconds"]
    deadline = batch_start + duration if duration is not None else None
    maximum = settings["maxRequests"] if duration is not None else settings["requests"]
    submitted = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=cell["concurrency"]) as pool:
        running = {}
        while running or (submitted < maximum and (deadline is None or time.monotonic() < deadline)):
            while len(running) < cell["concurrency"] and submitted < maximum and (deadline is None or time.monotonic() < deadline):
                submitted += 1
                scheduled = round((time.monotonic() - origin) * 1000, 3)
                running[pool.submit(work, submitted, False, scheduled)] = submitted
            if not running:
                break
            completed, _ = concurrent.futures.wait(running, timeout=1, return_when=concurrent.futures.FIRST_COMPLETED)
            for future in completed:
                running.pop(future)
                row, raw = future.result()
                row["evidenceOrdinal"] = writer.write(raw)
                rows.append(row)
    batch_end = time.monotonic()
    wall = batch_end - batch_start
    rows.sort(key=lambda row: row["request"])
    summary = {**cell, "measuredAttempts": len(rows), "warmupAttempts": len(warmups), "batchWallSeconds": round(wall, 6),
               "batchStartMs": round((batch_start - origin) * 1000, 3), "batchEndMs": round((batch_end - origin) * 1000, 3),
               "launchDurationSeconds": duration, "stopReason": "request-cap" if submitted == maximum else "duration-deadline",
               "warmupFailures": sum(row["status"] != "ok" for row in warmups)}
    summary["observedPromptTokens"] = observed_prompt_tokens(rows)
    summary["observations"] = cell_observations(rows)
    summary["coverage"] = measurement_coverage(duration, wall, summary["stopReason"])
    return rows, warmups, summary


def performance_metrics(rows, cell_results, warmups):
    ok = [row for row in rows if row["status"] == "ok"]
    n = len(rows)
    wall = sum(cell["batchWallSeconds"] for cell in cell_results)
    def median_field(field):
        values = [row[field] for row in ok if row[field] is not None]
        return statistics.median(values) if values else None, len(values)
    prefill, pn = median_field("effectivePrefillTokensPerSecond")
    decode, dn = median_field("decodeTokensPerSecond")
    token_known = bool(ok) and all(row["completionTokens"] is not None for row in ok)
    completion = sum(row["completionTokens"] for row in ok) if token_known else None
    metrics = [metric("response_success", 100 * len(ok) / n if n else None, "%", "complete SSE requests with output, finish reason and terminal marker; all measured attempts", n),
               metric("effective_prefill_tokens_per_second", prefill, "tokens/s", "median across configured successful request shapes; " + PREFILL_METHOD, pn),
               metric("decode_tokens_per_second", decode, "tokens/s", "median per-request estimate across configured shapes; " + DECODE_METHOD, dn),
               metric("aggregate_output_tokens_per_second", completion / wall if completion is not None and wall > 0 else None, "tokens/s", "successful endpoint-reported completion tokens / measured batch wall time; aggregate goodput, never per-stream decode", len(ok) if token_known else 0),
               metric("successful_requests_per_second", len(ok) / wall if wall > 0 else None, "requests/s", "successful requests / sum of measured cell wall time, warmups excluded", n),
               metric("measured_wall_time", wall, "s", "sum of cell wall times; includes failed requests and drain after fixed launch deadline", n),
               metric("warmup_success", 100 * sum(row["status"] == "ok" for row in warmups) / len(warmups) if warmups else None, "%", "warmup results retained separately and excluded from measured metrics", len(warmups))]
    for field, identifier, unit, method in [
        ("firstOutputMs", "first_output_ms", "ms", "first nonempty reasoning/content delta, client observed"),
        ("firstReasoningMs", "first_reasoning_ms", "ms", "first explicit reasoning delta, client observed; unknown if not exposed"),
        ("firstVisibleMs", "first_visible_ms", "ms", "first visible content delta, client observed"),
        ("elapsedMs", "request_latency_ms", "ms", "full HTTP stream wall time"),
        ("p95OutputEventGapMs", "request_p95_output_event_gap_ms", "ms", "per-request p95 inter-output-event gap, not token latency"),
        ("promptTokens", "reported_prompt_tokens", "tokens", "actual endpoint-reported prompt usage"),
        ("completionTokens", "reported_completion_tokens", "tokens", "actual endpoint-reported completion usage"),
        ("cachedPromptTokens", "reported_cached_prompt_tokens", "tokens", "endpoint-reported cached prompt usage, not independently observed"),
        ("endpointReportedPrefillTokensPerSecond", "endpoint_reported_prefill_tokens_per_second", "tokens/s", REPORTED_PREFILL_METHOD),
        ("endpointReportedDecodeTokensPerSecond", "endpoint_reported_decode_tokens_per_second", "tokens/s", REPORTED_DECODE_METHOD),
        ("endpointDerivedPrefillTokensPerSecond", "endpoint_derived_prefill_tokens_per_second", "tokens/s", DERIVED_PREFILL_METHOD),
        ("endpointDerivedDecodeTokensPerSecond", "endpoint_derived_decode_tokens_per_second", "tokens/s", DERIVED_DECODE_METHOD)]:
        values = [row[field] for row in ok if row[field] is not None]
        metrics.append(metric("p50_" + identifier, statistics.median(values) if values else None, unit, "median; " + method, len(values)))
        if field in ("firstOutputMs", "firstVisibleMs", "elapsedMs"):
            metrics.append(metric("p95_" + identifier, percentile(values, .95), unit, "nearest-rank p95; " + method, len(values)))
    for cell in cell_results:
        group = [row for row in rows if row["cellId"] == cell["id"]]
        good = [row for row in group if row["status"] == "ok"]
        prefix = cell["id"].replace("-", "_") + "."
        metrics.append(metric(prefix + "response_success", 100 * len(good) / len(group) if group else None, "%", "cell success, all measured attempts; see settings.cells for exact workload", len(group)))
        for field, name, unit in [("firstOutputMs", "p50_first_output_ms", "ms"), ("firstOutputMs", "p95_first_output_ms", "ms"),
                                  ("effectivePrefillTokensPerSecond", "effective_prefill_tokens_per_second", "tokens/s"),
                                  ("decodeTokensPerSecond", "decode_tokens_per_second", "tokens/s")]:
            vals = [row[field] for row in good if row[field] is not None]
            value = percentile(vals, .95) if name.startswith("p95") else statistics.median(vals) if vals else None
            method = PREFILL_METHOD if field == "effectivePrefillTokensPerSecond" else DECODE_METHOD if field == "decodeTokensPerSecond" else "client-observed first output; nearest-rank p95 or median"
            metrics.append(metric(prefix + name, value, unit, method, len(vals)))
        known = bool(good) and all(row["completionTokens"] is not None for row in good)
        output = sum(row["completionTokens"] for row in good) if known else None
        metrics.append(metric(prefix + "aggregate_output_tokens_per_second", output / cell["batchWallSeconds"] if output is not None and cell["batchWallSeconds"] > 0 else None, "tokens/s", "successful completion tokens / cell batch wall time; includes concurrent requests", len(good) if known else 0))
    return metrics


def compact_attempts(rows):
    """Lossless observations; the public verifier recomputes derived rates.

    Constant columns are stored once. Full request/response evidence remains in
    the private JSONL artifact, with an ordinal for every compact observation.
    """
    fields = (*OBSERVATION_FIELDS, "hasEndpointTimings", *("endpointTimings." + key for key in TIMING_FIELDS))
    observations = []
    for row in rows:
        timing = row["endpointTimings"]
        observations.append({**{key: row[key] for key in OBSERVATION_FIELDS}, "hasEndpointTimings": timing is not None,
                             **{"endpointTimings." + key: timing[key] if timing is not None else None for key in TIMING_FIELDS}})
    constants = {key: observations[0][key] for key in fields
                 if all(row[key] == observations[0][key] for row in observations)}
    varying = [key for key in fields if key not in constants]
    return {"format": "performance-attempt-table-v1", "count": len(observations), "fields": varying,
            "constants": constants, "rows": [[row[key] for key in varying] for row in observations]}


def execute_performance(benchmark_id, config, output_dir):
    url, model, supplied = validate_config(config)
    settings = profile_settings(benchmark_id, supplied)
    cells = build_cells(benchmark_id, settings)
    if len(canonical(settings).encode()) > 16 * 1024:
        raise ValueError("Performance settings exceed summary budget")
    started = utc_now()
    writer = EvidenceWriter(output_dir, benchmark_id + "-evidence.jsonl")
    rows, warmups, results = [], [], []
    checkpoint = Checkpoint(benchmark_id, config)
    nonce = checkpoint.get(["performance-nonce-v" + PROTOCOL_VERSION])
    if nonce is None:
        nonce = os.urandom(12).hex()
        checkpoint.put(["performance-nonce-v" + PROTOCOL_VERSION], nonce)
    reused = 0
    try:
        writer.write({"type": "manifest", "benchmarkId": benchmark_id, "protocolVersion": PROTOCOL_VERSION,
                      "settings": settings, "cells": cells, "recipeId": config.get("recipeId"), "startedAt": started,
                      "runNonce": nonce, "nonceMeaning": "fresh leading user-text marker; avoids intentional shared prefixes, not proof of cold server cache"})
        for cell in cells:
            key = ["performance-cell-v" + PROTOCOL_VERSION, cell["id"]]
            retained = EvidenceSegment.restore(checkpoint, writer, key)
            if retained is not None:
                measured, warmed, summary = retained
                reused += 1
            else:
                checkpoint.require_inference()
                segment = EvidenceSegment(checkpoint, writer, key)
                try:
                    measured, warmed, summary = run_cell(url, model, settings, cell, segment, nonce)
                    segment.commit([measured, warmed, summary])
                finally:
                    segment.close()
            rows.extend(measured)
            warmups.extend(warmed)
            results.append(summary)
            checkpoint.progress("measurement", len(results), len(cells), completedMeasurementCells=len(results),
                                cachedMeasurementCells=reused, requestCount=len(rows),
                                resumeGranularity="complete measurement cell; an interrupted batch restarts, never replays latency",
                                promptTokens=sum(r["promptTokens"] for r in rows) if all(r["promptTokens"] is not None for r in rows) else None,
                                completionTokens=sum(r["completionTokens"] for r in rows) if all(r["completionTokens"] is not None for r in rows) else None)
        writer.write({"type": "cell-summaries", "cells": results})
    finally:
        writer.close()
    # Actual cell durations belong in evidence, not protocol/grouping settings.
    # Report warmup outcomes as attempts with a distinct flag while retaining
    # stable planned cells. Measured durations remain in the raw artifact.
    settings["cells"] = cells
    settings["durationMeaning"] = "request launch window; in-flight requests drain afterwards up to their request timeout; request cap may stop earlier"
    metrics = performance_metrics(rows, results, warmups)
    report = {"schemaVersion": 1, "kind": "performance", "benchmarkId": benchmark_id, "protocolVersion": PROTOCOL_VERSION,
              "startedAt": started, "finishedAt": utc_now(), "settings": settings, "metrics": metrics,
              "attempts": rows + warmups, "cellResults": results, "artifacts": [writer.artifact()]}
    if len(rows) > MAX_ATTEMPTS:
        report["attemptTable"] = compact_attempts(report["attempts"])
        report["attempts"] = []
    if len(canonical(report).encode()) > 240 * 1024:
        raise ValueError("Performance summary exceeds bounded result budget; select fewer requests/cells")
    checkpoint.progress("complete", len(results), len(cells))
    return report
