// Protocol v1 retains its original bounds and meanings in the legacy module.
// New timing-window and coverage meanings belong only to protocol v2.
import {deriveAttemptRates as legacyRates, derivePerformanceMetrics as legacyMetrics,
  validatePerformanceResult as validateLegacy, validatePerformanceV2Projection} from "./suite-performance-evidence-v1.mjs";

const REPORTED_PREFILL = "endpoint timings.prompt_per_second verbatim; declared engine rate, not independently observed";
const REPORTED_DECODE = "endpoint timings.predicted_per_second verbatim; declared engine rate, not independently observed";
const DERIVED_PREFILL = "endpoint prompt_n / prompt_ms; derived from declared engine timing, not a supplied rate";
const DERIVED_DECODE = "endpoint decode_window_tokens / predicted_ms when supplied, otherwise predicted_n / predicted_ms; declared numerator scope retained, not a supplied rate";
const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
const number = value => typeof value === "number" && Number.isFinite(value) && value >= 0;
const integer = value => Number.isInteger(value) && number(value) && value <= 2147483647;
const nullable = (value, check = number) => value === null || check(value);
const near = (a, b) => a === null || b === null ? a === b : number(a) && number(b) && Math.abs(a - b) <= Math.max(.00000101, Math.abs(b) * Number.EPSILON * 8);
const round = value => value === null ? null : Math.round(value * 1e6) / 1e6;
const median = values => {
  if (!values.length) return null;
  const ordered = [...values].sort((a, b) => a - b), n = ordered.length;
  return n % 2 ? ordered[(n - 1) / 2] : (ordered[n / 2 - 1] + ordered[n / 2]) / 2;
};
const p95 = values => values.length ? [...values].sort((a, b) => a - b)[Math.ceil(values.length * .95) - 1] : null;
const metric = (id, value, method, count) => ({id, value: round(value), unit: "tokens/s", method: "median; " + method, sampleSize: count || null});
const TIMING_KEYS = ["promptTokens", "completionTokens", "prefillMs", "decodeMs", "decodeWindowTokens", "reportedPrefillTokensPerSecond", "reportedDecodeTokensPerSecond"];
const exactKeys = (value, keys) => object(value) && Object.keys(value).sort().join(",") === [...keys].sort().join(",");
const OBSERVATION_KEYS = ["request", "cellId", "warmup", "contextTarget", "promptSha256", "startMs", "scheduledMs",
  "elapsedMs", "status", "httpStatus", "firstOutputMs", "firstReasoningMs", "firstVisibleMs", "lastOutputMs",
  "lastVisibleMs", "outputEvents", "reasoningEvents", "visibleBytes", "reasoningBytes", "promptTokens", "completionTokens",
  "reasoningTokens", "cachedPromptTokens", "finishReason", "p50OutputEventGapMs", "p95OutputEventGapMs", "evidenceOrdinal"];
const TABLE_KEYS = [...OBSERVATION_KEYS, "hasEndpointTimings", ...TIMING_KEYS.map(key => "endpointTimings." + key)];
const scalar = value => value === null || ["string", "boolean"].includes(typeof value) || typeof value === "number" && Number.isFinite(value);

export function expandPerformanceAttempts(result) {
  if (result.protocolVersion !== "2" || result.attemptTable === undefined) return result.attempts;
  const table = result.attemptTable;
  const invalid = () => { throw new Error("Invalid compact performance observation table"); };
  if (!object(result.settings) || result.settings.durationSeconds === null || !Array.isArray(result.attempts) || result.attempts.length
    || !exactKeys(table, ["format", "count", "fields", "constants", "rows"]) || table.format !== "performance-attempt-table-v1"
    || !Number.isInteger(table.count) || table.count < 129 || table.count > 516 || !Array.isArray(table.fields)
    || table.fields.length > TABLE_KEYS.length || !object(table.constants) || !Array.isArray(table.rows) || table.rows.length !== table.count) invalid();
  const fields = TABLE_KEYS.filter(key => !Object.hasOwn(table.constants, key));
  if (Object.keys(table.constants).some(key => !TABLE_KEYS.includes(key)) || JSON.stringify(table.fields) !== JSON.stringify(fields)
    || Object.values(table.constants).some(value => !scalar(value))
    || table.rows.some(row => !Array.isArray(row) || row.length !== fields.length || row.some(value => !scalar(value)))) invalid();
  return table.rows.map(values => {
    const observation = {...table.constants, ...Object.fromEntries(fields.map((key, index) => [key, values[index]]))};
    if (typeof observation.hasEndpointTimings !== "boolean") invalid();
    const timing = Object.fromEntries(TIMING_KEYS.map(key => [key, observation["endpointTimings." + key]]));
    if (!observation.hasEndpointTimings && Object.values(timing).some(value => value !== null)) invalid();
    const row = {...Object.fromEntries(OBSERVATION_KEYS.map(key => [key, observation[key]])), endpointTimings: observation.hasEndpointTimings ? timing : null};
    return {...row, ...deriveAttemptRates(row, "2")};
  });
}

export function deriveAttemptRates(row, protocolVersion = "1") {
  if (protocolVersion === "1") return legacyRates(row);
  if (protocolVersion !== "2") throw new Error("Unsupported performance protocol");
  const derived = {...legacyRates(row), endpointReportedPrefillTokensPerSecond: null, endpointReportedDecodeTokensPerSecond: null,
    endpointDerivedPrefillTokensPerSecond: null, endpointDerivedDecodeTokensPerSecond: null, endpointDecodeTokenScope: null};
  const timing = row.endpointTimings;
  if (row.status === "ok" && timing) {
    derived.endpointReportedPrefillTokensPerSecond = timing.reportedPrefillTokensPerSecond;
    derived.endpointReportedDecodeTokensPerSecond = timing.reportedDecodeTokensPerSecond;
    if (timing.promptTokens !== null && timing.prefillMs) derived.endpointDerivedPrefillTokensPerSecond = timing.promptTokens / (timing.prefillMs / 1000);
    const count = timing.decodeWindowTokens !== null ? timing.decodeWindowTokens : timing.completionTokens;
    if (count !== null && timing.decodeMs) {
      derived.endpointDerivedDecodeTokensPerSecond = count / (timing.decodeMs / 1000);
      derived.endpointDecodeTokenScope = timing.decodeWindowTokens !== null ? "declared-decode-window" : "declared-completion-total";
    }
  }
  for (const [key, value] of Object.entries(derived)) if (typeof value === "number") derived[key] = round(value);
  return derived;
}

export function derivePerformanceMetrics(result) {
  if (result.protocolVersion === "1") return legacyMetrics(result);
  if (result.protocolVersion !== "2") throw new Error("Unsupported performance protocol");
  result = {...result, attempts: expandPerformanceAttempts(result)};
  const rows = result.attempts.filter(row => !row.warmup && row.status === "ok").map(row => deriveAttemptRates(row, "2"));
  const field = key => rows.flatMap(row => row[key] === null ? [] : [row[key]]);
  const from = (key, id, method) => {
    const values = field(key);
    return metric("p50_" + id, median(values), method, values.length);
  };
  const replacement = new Map([
    from("endpointReportedPrefillTokensPerSecond", "endpoint_reported_prefill_tokens_per_second", REPORTED_PREFILL),
    from("endpointReportedDecodeTokensPerSecond", "endpoint_reported_decode_tokens_per_second", REPORTED_DECODE)
  ].map(value => [value.id, value]));
  const values = legacyMetrics(result).map(value => replacement.get(value.id) || value);
  const startCells = values.findIndex(value => value.id.startsWith("cell_"));
  values.splice(startCells < 0 ? values.length : startCells, 0,
    from("endpointDerivedPrefillTokensPerSecond", "endpoint_derived_prefill_tokens_per_second", DERIVED_PREFILL),
    from("endpointDerivedDecodeTokensPerSecond", "endpoint_derived_decode_tokens_per_second", DERIVED_DECODE));
  return values;
}

function promptSummary(rows) {
  const values = rows.flatMap(row => row.status === "ok" && row.promptTokens !== null ? [row.promptTokens] : []);
  return {min: values.length ? Math.min(...values) : null, p50: median(values), max: values.length ? Math.max(...values) : null,
    sampleSize: values.length, missingCount: rows.length - values.length};
}

function observations(rows) {
  const fields = Object.fromEntries([["firstOutput", "firstOutputMs"], ["firstVisible", "firstVisibleMs"], ["requestLatency", "elapsedMs"], ["cachedPromptTokens", "cachedPromptTokens"]]
    .map(([key, field]) => [key, rows.flatMap(row => row.status === "ok" && row[field] !== null ? [row[field]] : [])]));
  return {p50FirstOutputMs: round(median(fields.firstOutput)), p50FirstVisibleMs: round(median(fields.firstVisible)),
    p50RequestLatencyMs: round(median(fields.requestLatency)), p95RequestLatencyMs: p95(fields.requestLatency),
    p50CachedPromptTokens: round(median(fields.cachedPromptTokens)),
    sampleCounts: Object.fromEntries(Object.entries(fields).map(([key, values]) => [key, values.length]))};
}

function coverage(settings, summary) {
  const timed = settings.durationSeconds !== null, complete = !timed || summary.stopReason === "duration-deadline";
  return {objective: timed ? "duration" : "requests", targetSeconds: settings.durationSeconds, observedSeconds: summary.batchWallSeconds,
    state: complete ? "complete" : "incomplete", reason: timed ? complete ? "duration-window-completed" : "request-cap-before-duration" : "request-count-completed"};
}

function compareSummary(actual, expected) {
  if (!exactKeys(actual, Object.keys(expected))) return false;
  return Object.entries(expected).every(([key, value]) => object(value) ? compareSummary(actual[key], value) : typeof value === "number" || value === null ? near(actual[key], value) : actual[key] === value);
}

function legacyProjection(result) {
  const projected = {...result, protocolVersion: "1", attempts: result.attempts.map(row => {
    let timing = row.endpointTimings === null ? null : Object.fromEntries(["promptTokens", "completionTokens", "prefillMs", "decodeMs"].map(key => [key, row.endpointTimings[key]]));
    if (timing && Object.values(timing).every(value => value === null)) timing = null;
    const attempt = {...row, endpointTimings: timing};
    return {...attempt, ...legacyRates(attempt)};
  })};
  projected.metrics = legacyMetrics(projected);
  return projected;
}

export function validatePerformanceResult(result) {
  if (result?.protocolVersion === "1") return validateLegacy(result);
  if (!object(result) || result.protocolVersion !== "2" || result.schemaVersion !== 1 || result.kind !== "performance") return [{path: "result", message: "Unsupported performance result envelope"}];
  const errors = [], fail = (path, message) => errors.push({path, message});
  if (!object(result.settings) || result.settings.coveragePolicy !== "full-launch-window-v1") return [{path: "settings.coveragePolicy", message: "Duration coverage policy is required for protocol v2"}];
  const compact = result.attemptTable !== undefined;
  let attempts;
  try { attempts = expandPerformanceAttempts(result); }
  catch { return [{path: "attemptTable", message: "Invalid compact performance observation table"}]; }
  result = {...result, attempts};
  delete result.attemptTable;
  const maximum = result.settings.durationSeconds === null ? 176 : 516;
  if (!Array.isArray(result.attempts) || !result.attempts.length || result.attempts.length > maximum || result.attempts.some(row => !object(row))
    || !Array.isArray(result.cellResults) || !result.cellResults.length || result.cellResults.length > 12 || result.cellResults.some(cell => !object(cell))) return [{path: "result", message: "Expected bounded attempt and cell summaries"}];
  if (compact !== (attempts.filter(row => !row.warmup).length > 128)) return [{path: "attemptTable", message: "Extended duration measurements require the compact observation table"}];
  for (const [index, row] of result.attempts.entries()) {
    const path = "attempts." + index, timing = row.endpointTimings;
    if (timing !== null && (!exactKeys(timing, TIMING_KEYS)
      || ![timing.promptTokens, timing.completionTokens, timing.decodeWindowTokens].every(value => nullable(value, integer))
      || ![timing.prefillMs, timing.decodeMs].every(value => nullable(value, value => number(value) && value > 0))
      || ![timing.reportedPrefillTokensPerSecond, timing.reportedDecodeTokensPerSecond].every(value => nullable(value, value => number(value) && value <= 1e12))
      || Object.values(timing).every(value => value === null))) { fail(path + ".endpointTimings", "Invalid versioned engine timing observations"); continue; }
    const expected = deriveAttemptRates(row, "2");
    for (const [key, value] of Object.entries(expected)) if (typeof value === "number" || value === null ? !near(row[key], value) : row[key] !== value) fail(path + "." + key, "Rate or numerator scope does not agree with retained observations");
  }
  if (errors.length) return errors.slice(0, 30);
  // The common validator enforces transport, shape, timing, concurrency,
  // warmup, schedule and denominator rules, with the v2 duration-only bound.
  // No legacy record is upgraded or reinterpreted by this view.
  let common;
  try { common = validatePerformanceV2Projection(legacyProjection(result)); }
  catch { return [{path: "result", message: "Malformed performance observations"}]; }
  if (common.length) return common;
  for (const [index, cell] of result.cellResults.entries()) {
    const rows = result.attempts.filter(row => row.cellId === cell.id && !row.warmup), path = "cellResults." + index;
    if (!compareSummary(cell.observedPromptTokens, promptSummary(rows))) fail(path + ".observedPromptTokens", "Actual prompt lengths must come from measured endpoint usage");
    if (!compareSummary(cell.observations, observations(rows))) fail(path + ".observations", "Cell latency and cache summaries disagree with measured attempts");
    if (!compareSummary(cell.coverage, coverage(result.settings, cell))) fail(path + ".coverage", "Request-cap termination does not fulfill a duration objective");
  }
  const expected = derivePerformanceMetrics(result);
  if (!Array.isArray(result.metrics) || result.metrics.length !== expected.length) return [...errors, {path: "metrics", message: "Performance metric count differs from the versioned reducer"}];
  for (const [index, item] of expected.entries()) {
    const actual = result.metrics[index];
    if (!object(actual) || actual.id !== item.id || actual.unit !== item.unit || actual.method !== item.method || actual.sampleSize !== item.sampleSize || !near(actual.value, item.value)) fail("metrics." + index, "Performance metric differs from retained versioned observations");
  }
  return errors.slice(0, 30);
}
