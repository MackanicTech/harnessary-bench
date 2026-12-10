// Internal consistency checks for reported performance observations, not
// attestation of hardware, engine execution, cache state or truthful timings.
const IDS = new Set(["perf-prefill", "perf-decode", "perf-context", "perf-concurrency", "perf-cache", "perf-mixed", "perf-soak"]);
const STATUSES = new Set(["ok", "incomplete-stream", "oversize", "http-error", "timeout", "network-error", "invalid-response", "credential-echo"]);
const PREFILL_METHOD = "client estimate: endpoint prompt tokens / time to first nonempty reasoning or content delta; includes queue, network, buffering and cache effects, not native prefill";
const DECODE_METHOD = "client estimate: (reported output-window tokens - 1) / first-to-last output time; assumes one token in first delta; chunk buffering affects accuracy, not native decode";
const isObject = value => value !== null && typeof value === "object" && !Array.isArray(value);
const number = (value, min = 0, max = Number.MAX_VALUE) => typeof value === "number" && Number.isFinite(value) && value >= min && value <= max;
const integer = (value, min = 0, max = 2147483647) => Number.isInteger(value) && number(value, min, max);
const nullable = (value, check = number) => value === null || check(value);
const equal = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const near = (a, b) => a === null || b === null ? a === b : number(a) && number(b) && Math.abs(a - b) <= Math.max(0.00000101, Math.abs(b) * Number.EPSILON * 8);
const msNear = (a, b) => Math.abs(a - b) <= 0.003;
const sum = values => values.reduce((total, value) => total + value, 0);
const median = values => {
  if (!values.length) return null;
  const ordered = [...values].sort((a, b) => a - b), n = ordered.length;
  return n % 2 ? ordered[(n - 1) / 2] : (ordered[n / 2 - 1] + ordered[n / 2]) / 2;
};
const percentile = (values, p) => values.length ? [...values].sort((a, b) => a - b)[Math.max(0, Math.ceil(values.length * p) - 1)] : null;
const metric = (id, value, unit, method, sampleSize) => ({id, value: value === null ? null : Math.round(value * 1e6) / 1e6, unit, method, sampleSize: sampleSize || null});

function plannedCells(id, settings) {
  const {contexts, concurrency: levels, cachePolicy: policy} = settings;
  let shapes;
  if (id === "perf-cache") shapes = contexts.flatMap(context => levels.flatMap(level => [[context, level, "unique-prefix", "uniform"], [context, level, "shared-prefix", "uniform"]]));
  else if (id === "perf-mixed") {
    const short = contexts[0], mixed = contexts.length > 1 ? contexts : [short, Math.min(262144, Math.max(32768, short * 4))];
    shapes = levels.flatMap(level => [[short, level, policy, "uniform"], [mixed, level, policy, "alternating-contexts"]]);
  } else shapes = contexts.flatMap(context => levels.map(level => [context, level, policy, "uniform"]));
  return shapes.map(([context, concurrency, cachePolicy, shape], index) => ({id: "cell-" + String(index + 1).padStart(2, "0"), contextTargets: Array.isArray(context) ? context : [context], concurrency, cachePolicy, shape, requestedSamples: settings.durationSeconds === null ? settings.requests : settings.maxRequests}));
}

export function deriveAttemptRates(row) {
  const expected = {effectivePrefillTokensPerSecond: null, decodeTokensPerSecond: null, decodeTokenScope: null,
    decodeUnavailableReason: null, endpointReportedPrefillTokensPerSecond: null, endpointReportedDecodeTokensPerSecond: null};
  if (row.status !== "ok") return expected;
  if (row.promptTokens !== null && row.firstOutputMs !== null && row.firstOutputMs > 0) expected.effectivePrefillTokensPerSecond = row.promptTokens / (row.firstOutputMs / 1000);
  let count = row.completionTokens, first = row.firstOutputMs, last = row.lastOutputMs, scope = "reported-completion-inclusive";
  if (row.reasoningTokens && row.reasoningEvents === 0 && count !== null) {
    count -= row.reasoningTokens;
    first = row.firstVisibleMs; last = row.lastVisibleMs; scope = "reported-visible-completion-excluding-hidden-reasoning";
  }
  const accountingKnown = row.reasoningTokens !== null;
  const accountingConsistent = !(row.reasoningEvents > 0 && row.reasoningTokens === 0);
  if (count !== null && count > 1 && first !== null && last !== null && last > first && accountingKnown && accountingConsistent) {
    expected.decodeTokensPerSecond = (count - 1) / ((last - first) / 1000);
    expected.decodeTokenScope = scope;
  } else expected.decodeUnavailableReason = !accountingKnown ? "reasoning-token-accounting-unknown" : !accountingConsistent ? "reasoning-stream-usage-inconsistent" : "insufficient-token-count-or-output-window";
  const timing = row.endpointTimings;
  if (timing) {
    if (timing.promptTokens !== null && timing.prefillMs) expected.endpointReportedPrefillTokensPerSecond = timing.promptTokens / (timing.prefillMs / 1000);
    if (timing.completionTokens !== null && timing.decodeMs) expected.endpointReportedDecodeTokensPerSecond = timing.completionTokens / (timing.decodeMs / 1000);
  }
  for (const [key, value] of Object.entries(expected)) if (typeof value === "number") expected[key] = Math.round(value * 1e6) / 1e6;
  return expected;
}

export function derivePerformanceMetrics(result) {
  // Callers must validate row shapes first. Derived rates are always recomputed.
  const rows = result.attempts.filter(row => !row.warmup).map(row => ({...row, ...deriveAttemptRates(row)}));
  const warmups = result.attempts.filter(row => row.warmup);
  const cells = result.cellResults, ok = rows.filter(row => row.status === "ok"), n = rows.length;
  const wall = sum(cells.map(cell => cell.batchWallSeconds));
  const field = name => ok.flatMap(row => row[name] === null ? [] : [row[name]]);
  const prefill = field("effectivePrefillTokensPerSecond"), decode = field("decodeTokensPerSecond");
  const known = ok.length > 0 && ok.every(row => row.completionTokens !== null);
  const completion = known ? sum(ok.map(row => row.completionTokens)) : null;
  const values = [
    metric("response_success", n ? 100 * ok.length / n : null, "%", "complete SSE requests with output, finish reason and terminal marker; all measured attempts", n),
    metric("effective_prefill_tokens_per_second", median(prefill), "tokens/s", "median across configured successful request shapes; " + PREFILL_METHOD, prefill.length),
    metric("decode_tokens_per_second", median(decode), "tokens/s", "median per-request estimate across configured shapes; " + DECODE_METHOD, decode.length),
    metric("aggregate_output_tokens_per_second", completion !== null && wall > 0 ? completion / wall : null, "tokens/s", "successful endpoint-reported completion tokens / measured batch wall time; aggregate goodput, never per-stream decode", known ? ok.length : 0),
    metric("successful_requests_per_second", wall > 0 ? ok.length / wall : null, "requests/s", "successful requests / sum of measured cell wall time, warmups excluded", n),
    metric("measured_wall_time", wall, "s", "sum of cell wall times; includes failed requests and drain after fixed launch deadline", n),
    metric("warmup_success", warmups.length ? 100 * warmups.filter(row => row.status === "ok").length / warmups.length : null, "%", "warmup results retained separately and excluded from measured metrics", warmups.length)
  ];
  for (const [key, id, unit, method] of [
    ["firstOutputMs", "first_output_ms", "ms", "first nonempty reasoning/content delta, client observed"],
    ["firstReasoningMs", "first_reasoning_ms", "ms", "first explicit reasoning delta, client observed; unknown if not exposed"],
    ["firstVisibleMs", "first_visible_ms", "ms", "first visible content delta, client observed"],
    ["elapsedMs", "request_latency_ms", "ms", "full HTTP stream wall time"],
    ["p95OutputEventGapMs", "request_p95_output_event_gap_ms", "ms", "per-request p95 inter-output-event gap, not token latency"],
    ["promptTokens", "reported_prompt_tokens", "tokens", "actual endpoint-reported prompt usage"],
    ["completionTokens", "reported_completion_tokens", "tokens", "actual endpoint-reported completion usage"],
    ["cachedPromptTokens", "reported_cached_prompt_tokens", "tokens", "endpoint-reported cached prompt usage, not independently observed"],
    ["endpointReportedPrefillTokensPerSecond", "endpoint_reported_prefill_tokens_per_second", "tokens/s", "endpoint timings.prompt_n / prompt_ms; declared engine timing, not independently observed"],
    ["endpointReportedDecodeTokensPerSecond", "endpoint_reported_decode_tokens_per_second", "tokens/s", "endpoint timings.predicted_n / predicted_ms; declared engine timing, not independently observed"]
  ]) {
    const data = field(key);
    values.push(metric("p50_" + id, median(data), unit, "median; " + method, data.length));
    if (["firstOutputMs", "firstVisibleMs", "elapsedMs"].includes(key)) values.push(metric("p95_" + id, percentile(data, .95), unit, "nearest-rank p95; " + method, data.length));
  }
  for (const cell of cells) {
    const group = rows.filter(row => row.cellId === cell.id), good = group.filter(row => row.status === "ok"), prefix = cell.id.replaceAll("-", "_") + ".";
    values.push(metric(prefix + "response_success", group.length ? 100 * good.length / group.length : null, "%", "cell success, all measured attempts; see settings.cells for exact workload", group.length));
    for (const [key, id, unit] of [["firstOutputMs", "p50_first_output_ms", "ms"], ["firstOutputMs", "p95_first_output_ms", "ms"], ["effectivePrefillTokensPerSecond", "effective_prefill_tokens_per_second", "tokens/s"], ["decodeTokensPerSecond", "decode_tokens_per_second", "tokens/s"]]) {
      const data = good.flatMap(row => row[key] === null ? [] : [row[key]]);
      const method = key === "effectivePrefillTokensPerSecond" ? PREFILL_METHOD : key === "decodeTokensPerSecond" ? DECODE_METHOD : "client-observed first output; nearest-rank p95 or median";
      values.push(metric(prefix + id, id.startsWith("p95") ? percentile(data, .95) : median(data), unit, method, data.length));
    }
    const complete = good.length > 0 && good.every(row => row.completionTokens !== null), output = complete ? sum(good.map(row => row.completionTokens)) : null;
    values.push(metric(prefix + "aggregate_output_tokens_per_second", output !== null && cell.batchWallSeconds > 0 ? output / cell.batchWallSeconds : null, "tokens/s", "successful completion tokens / cell batch wall time; includes concurrent requests", complete ? good.length : 0));
  }
  return values;
}

export function validatePerformanceResult(result) {
  return validateWithDurationLimit(result, 128);
}

// Only the v2 dispatcher calls this on its derived common-observation view.
// The public v1 entry point above retains every original bound and meaning.
export function validatePerformanceV2Projection(result) {
  return validateWithDurationLimit(result, 512);
}

function validateWithDurationLimit(result, durationLimit) {
  const errors = [], fail = (path, message) => errors.push({path, message});
  if (!isObject(result) || result.schemaVersion !== 1 || result.kind !== "performance" || result.protocolVersion !== "1" || !IDS.has(result.benchmarkId)) return [{path: "result", message: "Unsupported performance result envelope"}];
  const settings = result.settings;
  if (!isObject(settings) || !Array.isArray(settings.contexts) || !settings.contexts.length || settings.contexts.length > 8 || settings.contexts.some(v => !integer(v, 32, 262144)) || new Set(settings.contexts).size !== settings.contexts.length || !Array.isArray(settings.concurrency) || !settings.concurrency.length || settings.concurrency.length > 8 || settings.concurrency.some(v => !integer(v, 1, 16)) || new Set(settings.concurrency).size !== settings.concurrency.length) return [{path: "settings", message: "Invalid context or concurrency targets"}];
  const maximum = settings.durationSeconds === null ? 128 : durationLimit;
  if (!integer(settings.outputTokens, 1, 32768) || !integer(settings.requests, 1, 32) || !integer(settings.warmups, 0, 4) || !number(settings.timeoutSeconds, .1, 300) || !integer(settings.maxRequests, 1, maximum) || !nullable(settings.durationSeconds, value => number(value, .1, 3600)) || !["unique-prefix", "shared-prefix"].includes(settings.cachePolicy) || typeof settings.includeUsage !== "boolean" || settings.transportRetries !== 0) return [{path: "settings", message: "Invalid bounded performance settings"}];
  if (settings.effectivePrefillMethod !== PREFILL_METHOD || settings.decodeMethod !== DECODE_METHOD || settings.cacheState !== "unverified; no cache flush or server configuration performed") fail("settings", "Measurement and cache provenance must retain protocol definitions");
  const applied = settings.appliedRequestSettings;
  if (!isObject(applied) || applied.max_tokens !== settings.outputTokens || applied.stream !== true || !number(applied.temperature, 0, 2) || Object.keys(applied).some(key => !["max_tokens", "stream", "temperature", "top_p", "seed", "reasoning_effort"].includes(key)) || ("top_p" in applied && !number(applied.top_p, .000001, 1)) || ("seed" in applied && !integer(applied.seed, -(2 ** 31), 2 ** 31 - 1)) || ("reasoning_effort" in applied && !["none", "minimal", "low", "medium", "high", "xhigh", "max"].includes(applied.reasoning_effort))) fail("settings.appliedRequestSettings", "Invalid applied request settings");
  const cells = plannedCells(result.benchmarkId, settings);
  if (cells.length > 12 || (settings.durationSeconds !== null && cells.length !== 1) || (settings.durationSeconds === null && cells.length * settings.requests > 128)) fail("settings.cells", "Performance cell or attempt budget exceeded");
  if (!Array.isArray(settings.cells) || settings.cells.length !== cells.length || settings.cells.some((cell, i) => !isObject(cell) || Object.keys(cells[i]).some(key => !equal(cell[key], cells[i][key])))) fail("settings.cells", "Cells do not match the declared profile");
  if (!Array.isArray(result.cellResults) || result.cellResults.length !== cells.length) fail("cellResults", "Every planned cell needs a retained outcome");
  if (!Array.isArray(result.attempts) || result.attempts.length > Math.max(176, maximum + 4) || !result.attempts.length) fail("attempts", "Expected bounded measured/warmup attempts");
  if (!Array.isArray(result.metrics) || result.metrics.length > 128 || !result.metrics.length) fail("metrics", "Expected bounded metrics");
  if (errors.length) return errors;
  const ids = new Set(), ordinals = new Set(), cellMap = new Map(cells.map(cell => [cell.id, cell]));
  const numericFields = ["startMs", "scheduledMs", "elapsedMs", "visibleBytes", "reasoningBytes"];
  const optionalTimes = ["firstOutputMs", "firstReasoningMs", "firstVisibleMs", "lastOutputMs", "lastVisibleMs", "p50OutputEventGapMs", "p95OutputEventGapMs"];
  const tokens = ["promptTokens", "completionTokens", "reasoningTokens", "cachedPromptTokens"];
  for (const [index, row] of result.attempts.entries()) {
    const path = "attempts." + index;
    if (!isObject(row)) { fail(path, "Expected attempt object"); continue; }
    const cell = cellMap.get(row.cellId);
    if (!cell || !integer(row.request, 1, maximum) || typeof row.warmup !== "boolean" || !STATUSES.has(row.status) || !/^[a-f0-9]{64}$/.test(row.promptSha256 || "") || !integer(row.evidenceOrdinal, 1)) { fail(path, "Invalid identity, status or evidence reference"); continue; }
    const identity = row.cellId + ":" + row.warmup + ":" + row.request;
    if (ids.has(identity) || ordinals.has(row.evidenceOrdinal)) fail(path, "Duplicate attempt or evidence ordinal");
    ids.add(identity); ordinals.add(row.evidenceOrdinal);
    if (row.contextTarget !== cell.contextTargets[(row.request - 1) % cell.contextTargets.length]) fail(path, "Request context does not match planned shape");
    if (numericFields.some(key => !number(row[key], 0, 2147483647)) || optionalTimes.some(key => !nullable(row[key], value => number(value, 0, 2147483647))) || tokens.some(key => !nullable(row[key], integer)) || !integer(row.outputEvents, 0, 8192) || !integer(row.reasoningEvents, 0, row.outputEvents) || !nullable(row.httpStatus, value => integer(value, 100, 599))) { fail(path, "Invalid timing, usage or event observation"); continue; }
    if (row.startMs + .003 < row.scheduledMs || optionalTimes.some(key => row[key] !== null && row[key] > row.elapsedMs + .003)) fail(path, "Timing falls outside the request interval");
    if ((row.outputEvents === 0) !== (row.firstOutputMs === null) || (row.firstOutputMs === null) !== (row.lastOutputMs === null) || (row.firstOutputMs !== null && row.lastOutputMs < row.firstOutputMs)) fail(path, "Output event count and timestamps disagree");
    if ((row.visibleBytes === 0) !== (row.firstVisibleMs === null) || (row.firstVisibleMs === null) !== (row.lastVisibleMs === null) || (row.firstVisibleMs !== null && (row.lastVisibleMs < row.firstVisibleMs || row.firstVisibleMs < row.firstOutputMs || row.lastVisibleMs > row.lastOutputMs))) fail(path, "Visible output interval is inconsistent");
    if ((row.reasoningEvents === 0) !== (row.firstReasoningMs === null) || (row.reasoningBytes === 0) !== (row.firstReasoningMs === null) || (row.firstReasoningMs !== null && (row.firstReasoningMs < row.firstOutputMs || row.firstReasoningMs > row.lastOutputMs))) fail(path, "Reasoning output interval is inconsistent");
    if (row.outputEvents < 2 ? row.p50OutputEventGapMs !== null || row.p95OutputEventGapMs !== null : row.p50OutputEventGapMs === null || row.p95OutputEventGapMs === null || row.p50OutputEventGapMs > row.p95OutputEventGapMs || row.p95OutputEventGapMs > row.lastOutputMs - row.firstOutputMs + .003) fail(path, "Output event gap observations are inconsistent");
    if (row.reasoningTokens !== null && (row.completionTokens === null || row.reasoningTokens > row.completionTokens)) fail(path, "Reasoning usage exceeds total completion usage");
    if (row.cachedPromptTokens !== null && (row.promptTokens === null || row.cachedPromptTokens > row.promptTokens)) fail(path, "Cached usage exceeds prompt usage");
    if (![null, "stop", "length", "content_filter", "other"].includes(row.finishReason)) fail(path, "Unsupported finish reason");
    if (row.status === "ok" && (row.firstOutputMs === null || row.finishReason === null || !integer(row.httpStatus, 200, 299))) fail(path, "Successful stream is missing output or terminal observations");
    if (row.status !== "ok" && (tokens.some(key => row[key] !== null) || row.endpointTimings !== null)) fail(path, "Failed requests cannot contribute usage or native rates");
    const timing = row.endpointTimings;
    if (timing !== null && (!isObject(timing) || Object.keys(timing).sort().join(",") !== "completionTokens,decodeMs,prefillMs,promptTokens" || !nullable(timing.promptTokens, integer) || !nullable(timing.completionTokens, integer) || !nullable(timing.prefillMs, value => number(value, Number.MIN_VALUE)) || !nullable(timing.decodeMs, value => number(value, Number.MIN_VALUE)) || Object.values(timing).every(value => value === null))) { fail(path + ".endpointTimings", "Invalid declared engine timing observations"); continue; }
    const derived = deriveAttemptRates(row);
    for (const [key, value] of Object.entries(derived)) {
      if (typeof value === "number" || value === null) { if (!near(row[key], value)) fail(path + "." + key, "Derived rate does not agree with retained observations"); }
      else if (row[key] !== value) fail(path + "." + key, "Decode accounting provenance does not agree with observations");
    }
  }
  if (errors.length) return errors.slice(0, 30);
  let measuredTotal = 0;
  for (const [index, cell] of cells.entries()) {
    const summary = result.cellResults[index], path = "cellResults." + index;
    if (!isObject(summary) || Object.keys(cell).some(key => !equal(summary[key], cell[key]))) { fail(path, "Cell outcome identity differs from plan"); continue; }
    const measured = result.attempts.filter(row => row.cellId === cell.id && !row.warmup).sort((a, b) => a.request - b.request);
    const warm = result.attempts.filter(row => row.cellId === cell.id && row.warmup).sort((a, b) => a.request - b.request);
    measuredTotal += measured.length;
    if (summary.measuredAttempts !== measured.length || summary.warmupAttempts !== warm.length || warm.length !== settings.warmups || summary.warmupFailures !== warm.filter(row => row.status !== "ok").length || measured.some((row, i) => row.request !== i + 1) || warm.some((row, i) => row.request !== i + 1)) fail(path, "Missing or duplicated scheduled requests/warmups");
    if (!measured.length || measured.length > cell.requestedSamples || (settings.durationSeconds === null && measured.length !== settings.requests)) fail(path, "Measured attempts do not satisfy the declared schedule");
    if (!number(summary.batchWallSeconds, Number.MIN_VALUE) || !number(summary.batchStartMs) || !number(summary.batchEndMs) || summary.batchEndMs <= summary.batchStartMs || !msNear(summary.batchWallSeconds * 1000, summary.batchEndMs - summary.batchStartMs)) { fail(path, "Invalid measured batch wall time"); continue; }
    if (measured.some(row => row.scheduledMs + .003 < summary.batchStartMs || row.startMs + row.elapsedMs > summary.batchEndMs + .003) || warm.some(row => row.startMs + row.elapsedMs > summary.batchStartMs + .003)) fail(path, "Request timing lies outside the measured/warmup window");
    if (warm.some((row, i) => i && row.startMs + .003 < warm[i - 1].startMs + warm[i - 1].elapsedMs)) fail(path, "Warmups must execute sequentially");
    const stopsAtCap = measured.length === cell.requestedSamples;
    if (summary.launchDurationSeconds !== settings.durationSeconds || summary.stopReason !== (stopsAtCap ? "request-cap" : "duration-deadline")) fail(path, "Stop condition disagrees with duration/request budget");
    if (settings.durationSeconds !== null) {
      const deadline = summary.batchStartMs + settings.durationSeconds * 1000;
      if (measured.some(row => row.scheduledMs > deadline + .003) || (!stopsAtCap && summary.batchEndMs + .003 < deadline)) fail(path, "Fixed-duration launch window is inconsistent");
    }
    const events = measured.flatMap(row => row.elapsedMs > .003 ? [[row.startMs, 1], [row.startMs + row.elapsedMs - .003, -1]] : []).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    let active = 0;
    if (events.some(([, delta]) => (active += delta) > cell.concurrency)) fail(path, "Measured request overlap exceeds declared concurrency");
    const all = [...warm, ...measured];
    if (cell.cachePolicy === "unique-prefix" && new Set(all.map(row => row.promptSha256)).size !== all.length) fail(path, "Unique-prefix profile repeats an exact prompt digest");
    if (cell.cachePolicy === "shared-prefix") for (const context of cell.contextTargets) if (new Set(all.filter(row => row.contextTarget === context).map(row => row.promptSha256)).size > 1) fail(path, "Shared-prefix profile changes its exact prompt for one shape");
  }
  if (measuredTotal > maximum) fail("attempts", "Measured attempts exceed the result budget");
  if (errors.length) return errors.slice(0, 30);
  const expected = derivePerformanceMetrics(result);
  if (result.metrics.length !== expected.length) return [{path: "metrics", message: "Performance metric count differs from the registered reducer"}];
  for (const [index, item] of expected.entries()) {
    const actual = result.metrics[index];
    if (!isObject(actual) || actual.id !== item.id || actual.unit !== item.unit || actual.method !== item.method || actual.sampleSize !== item.sampleSize || !near(actual.value, item.value)) fail("metrics." + index, "Performance metric differs from retained attempts and cell wall times");
  }
  return errors.slice(0, 30);
}
