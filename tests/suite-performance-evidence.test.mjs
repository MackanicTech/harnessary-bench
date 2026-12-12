import test from "node:test";
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {fileURLToPath} from "node:url";
import {derivePerformanceMetrics, expandPerformanceAttempts, validatePerformanceResult} from "../lib/suite-performance-evidence.mjs";
import {deriveAttemptRates as legacyRates, derivePerformanceMetrics as legacyMetrics, validatePerformanceResult as validateLegacy} from "../lib/suite-performance-evidence-v1.mjs";
import {canonicalJSON, validateRun} from "../lib/core.mjs";
import {validateSuiteEvidence} from "../lib/suite-evidence.mjs";

// Exercise the actual Python runner against our local synthetic SSE fixture,
// then independently recompute and mutate its observations in JavaScript.
const root = fileURLToPath(new URL("../", import.meta.url));
const evidence = JSON.parse(execFileSync(process.platform==="win32"?"python":"python3", ["-c", `
import importlib.util,json,pathlib,sys,tempfile,threading
root=pathlib.Path.cwd()
sys.path.insert(0,str(root/'runner'))
import benchmark_suite as suite
spec=importlib.util.spec_from_file_location('fixture',root/'tests/suite_performance.py')
f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
server=f.ThreadingHTTPServer(('127.0.0.1',0),f.Handler)
server.guard=threading.Lock();server.active=0;server.peak=0;server.payloads=[]
thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
stack={'name':'Constructed performance fixture','execution':'undisclosed','hosts':[],
 'components':[{'id':'model','kind':'model','name':'fixture-model','version':None,'hostId':None,'config':{'apiModel':'fixture-model'}}],'edges':[]}
config={'endpoint':'http://127.0.0.1:%s/v1'%server.server_port,'apiModel':'fixture-model','modelComponent':'model','stack':stack,'recipeId':'fixture-only'}
out={}
try:
 with tempfile.TemporaryDirectory() as dest:
  for label,bid,mode,extra in [
   ('sweep','perf-context','success',{'contexts':[64,128],'concurrency':[1,2],'requests':2,'warmups':1}),
   ('failure','perf-decode','http-error',{}),
   ('unknown','perf-decode','unknown-reasoning',{}),
   ('hidden','perf-decode','hidden-reasoning',{}),
   ('exposed','perf-decode','exposed-reasoning',{}),
   ('inconsistent','perf-decode','exposed-zero',{}),
   ('native-window','perf-decode','native-rate-window',{}),
   ('native-only','perf-decode','native-rate-only',{}),
   ('window-only','perf-decode','window-without-rate',{}),
   ('cache','perf-cache','success',{'requests':2,'warmups':1}),
   ('mixed','perf-mixed','success',{'contexts':[64,128,256],'concurrency':[2],'requests':3}),
   ('duration','perf-soak','success',{'durationSeconds':.1,'maxRequests':128,'concurrency':[2]}),
   ('cap','perf-soak','success',{'durationSeconds':1,'maxRequests':2}),
   ('compact','perf-soak','native-rate-window',{'durationSeconds':120,'maxRequests':512,'concurrency':[8],'warmups':4})]:
   server.mode=mode
   settings={'contexts':[64],'concurrency':[1],'requests':1,'warmups':0,'timeoutSeconds':2,**extra}
   out[label]=f.p.execute_performance(bid,{**config,'settings':settings},pathlib.Path(dest)/label)
   if label=='compact':
    recipe={**config,'id':'fixture-only','settings':{}};recipe.pop('recipeId')
    suite_config={'schemaVersion':1,'selection':{'benchmarkIds':[bid]},'repeats':1,'rates':{'prefillTps':1000,'decodeTps':50,'source':'default'},'recipes':[recipe],'settings':{bid:settings}}
    path=pathlib.Path(dest)/'plan-config.json';path.write_text(json.dumps(suite_config));plan=suite.compile_plan(path)
    compact_run=suite.normalized_run(plan,plan['cells'][0],out[label])
    raw_path=pathlib.Path(dest)/label/out[label]['artifacts'][0]['path']
    compact_observations=[{**line['observation'],'evidenceOrdinal':index+1} for index,line in enumerate(map(json.loads,raw_path.read_text().splitlines())) if line['type']=='stream']
 print(json.dumps({'results':out,'compactRun':compact_run,'compactObservations':compact_observations},allow_nan=False))
finally:
 server.shutdown();server.server_close();thread.join()
`], {cwd: root, encoding: "utf8", maxBuffer: 4 * 1024 * 1024, env: {...process.env, HARNESSARY_MODEL_API_KEY: ""}}));
const fixtures = evidence.results;

const clone = name => structuredClone(fixtures[name]);
const reject = result => assert.ok(validatePerformanceResult(result).length > 0, "Expected inconsistent evidence to be rejected");

test("real runner fixture envelopes agree with the independent reducer", () => {
  for (const [name, result] of Object.entries(fixtures)) {
    assert.deepEqual(validatePerformanceResult(result), [], name);
    const expected = derivePerformanceMetrics(result);
    assert.equal(expected.length, result.metrics.length);
    for (let i = 0; i < expected.length; i++) {
      assert.equal(result.metrics[i].id, expected[i].id);
      assert.equal(result.metrics[i].method, expected[i].method);
      assert.equal(result.metrics[i].sampleSize, expected[i].sampleSize);
      if (expected[i].value === null) assert.equal(result.metrics[i].value, null);
      else assert.ok(Math.abs(expected[i].value - result.metrics[i].value) <= .00000101);
    }
  }
});

test("forged aggregate metrics, methods, units and sample counts are rejected", () => {
  for (const [key, value] of [["value", 99], ["method", "native GPU throughput"], ["unit", "ms"], ["sampleSize", 999]]) {
    const result = clone("sweep"); result.metrics[0][key] = value; reject(result);
  }
});

test("derived request rates cannot be asserted without matching observations", () => {
  const result = clone("sweep");
  result.attempts[0].decodeTokensPerSecond *= 2;
  reject(result);
  const native = clone("sweep");
  native.attempts[0].endpointReportedDecodeTokensPerSecond = 999999;
  reject(native);
  const rawNative = clone("sweep");
  rawNative.attempts[0].endpointTimings.decodeMs *= 2;
  reject(rawNative);
});

test("unknown reasoning accounting cannot become a qualified decode rate", () => {
  const result = clone("unknown");
  assert.equal(result.attempts[0].decodeTokensPerSecond, null);
  result.attempts[0].decodeTokensPerSecond = 100;
  result.attempts[0].decodeTokenScope = "reported-completion-inclusive";
  reject(result);
});

test("hidden reasoning tokens are excluded from the visible output window", () => {
  const result = clone("hidden"), row = result.attempts[0];
  row.decodeTokensPerSecond = (row.completionTokens - 1) / ((row.lastVisibleMs - row.firstVisibleMs) / 1000);
  reject(result);
});

test("missing, duplicate and reclassified attempts cannot change the denominator", () => {
  const missing = clone("sweep"); missing.attempts.splice(0, 1); reject(missing);
  const duplicated = clone("sweep"); duplicated.attempts.push(structuredClone(duplicated.attempts[0])); reject(duplicated);
  const warm = clone("sweep"); warm.attempts.find(row => row.warmup).warmup = false; reject(warm);
  const failures = clone("failure"); failures.attempts[0].status = "ok"; reject(failures);
});

test("attempt IDs, shape, evidence references and cache policies are checked", () => {
  for (const [key, value] of [["request", 99], ["contextTarget", 999], ["evidenceOrdinal", 0], ["cellId", "cell-99"]]) {
    const result = clone("sweep"); result.attempts[0][key] = value; reject(result);
  }
  const unique = clone("cache"), a = unique.attempts.filter(row => row.cellId === "cell-01");
  a[1].promptSha256 = a[0].promptSha256; reject(unique);
  const shared = clone("cache"); shared.attempts.find(row => row.cellId === "cell-02").promptSha256 = "a".repeat(64); reject(shared);
});

test("batch wall time must contain requests even if aggregates are recalculated", () => {
  const result = clone("sweep"), cell = result.cellResults[0];
  cell.batchWallSeconds = .001; cell.batchEndMs = cell.batchStartMs + 1;
  result.metrics = derivePerformanceMetrics(result);
  reject(result);
});

test("overlap cannot exceed declared concurrency", () => {
  const result = clone("sweep"), rows = result.attempts.filter(row => row.cellId === "cell-01" && !row.warmup);
  rows[1].startMs = rows[0].startMs;
  rows[1].scheduledMs = rows[0].scheduledMs;
  reject(result);
});

test("fixed-duration launch times and early request-cap stops are distinguished", () => {
  const duration = clone("duration");
  duration.cellResults[0].stopReason = "request-cap";
  reject(duration);
  const cap = clone("cap");
  cap.cellResults[0].stopReason = "duration-deadline";
  reject(cap);
  const coverage = clone("cap");
  assert.equal(coverage.cellResults[0].coverage.state, "incomplete");
  coverage.cellResults[0].coverage.state = "complete";
  reject(coverage);
});

test("explicit engine rates are retained separately from timing-window derivation", () => {
  const result = clone("native-window"), row = result.attempts[0];
  assert.equal(row.endpointReportedDecodeTokensPerSecond, 199.5);
  assert.equal(row.endpointDerivedDecodeTokensPerSecond, 200);
  assert.equal(row.endpointDecodeTokenScope, "declared-decode-window");
  assert.equal(row.endpointTimings.completionTokens, 12);
  assert.equal(row.endpointTimings.decodeWindowTokens, 8);
  row.endpointDerivedDecodeTokensPerSecond = 300;
  result.metrics = derivePerformanceMetrics(result);
  reject(result);
  const fabricated = clone("window-only");
  assert.equal(fabricated.attempts[0].endpointReportedDecodeTokensPerSecond, null);
  fabricated.attempts[0].endpointReportedDecodeTokensPerSecond = 200;
  reject(fabricated);
});

test("provided native rate does not require invented timing counts", () => {
  const row = clone("native-only").attempts[0];
  assert.equal(row.endpointReportedDecodeTokensPerSecond, 125.5);
  assert.equal(row.endpointDerivedDecodeTokensPerSecond, null);
  assert.equal(row.endpointTimings.completionTokens, null);
});

test("actual token lengths and per-cell latency/cache summaries cannot be invented", () => {
  for (const field of ["min", "p50", "max", "sampleSize", "missingCount"]) {
    const result = clone("cache");
    result.cellResults[0].observedPromptTokens[field] += 1;
    reject(result);
  }
  for (const field of ["p50FirstOutputMs", "p50FirstVisibleMs", "p50RequestLatencyMs", "p95RequestLatencyMs", "p50CachedPromptTokens"]) {
    const result = clone("cache");
    result.cellResults[0].observations[field] += 1;
    reject(result);
  }
  const counts = clone("cache"); counts.cellResults[0].observations.sampleCounts.requestLatency++; reject(counts);
});

function asLegacyFixture(name) {
  // Construct the prior protocol's public observation shape from synthetic
  // local-server inputs. This does not rewrite any contributor evidence.
  const result = clone(name);
  result.attempts = expandPerformanceAttempts(result);
  delete result.attemptTable;
  result.protocolVersion = "1";
  delete result.settings.coveragePolicy;
  for (const row of result.attempts) {
    if (row.endpointTimings) {
      row.endpointTimings = Object.fromEntries(["promptTokens", "completionTokens", "prefillMs", "decodeMs"].map(key => [key, row.endpointTimings[key]]));
      if (Object.values(row.endpointTimings).every(value => value === null)) row.endpointTimings = null;
    }
    for (const key of ["endpointDerivedPrefillTokensPerSecond", "endpointDerivedDecodeTokensPerSecond", "endpointDecodeTokenScope"]) delete row[key];
    Object.assign(row, legacyRates(row));
  }
  for (const cell of result.cellResults) for (const key of ["observations", "observedPromptTokens", "coverage"]) delete cell[key];
  result.metrics = legacyMetrics(result);
  return result;
}

test("protocol v1 retains its original reducer and does not inherit v2 semantics", () => {
  for (const name of ["sweep", "failure", "native-window", "native-only", "cap"]) {
    const legacy = asLegacyFixture(name);
    assert.deepEqual(validateLegacy(legacy), [], name);
    assert.deepEqual(validatePerformanceResult(legacy), [], name);
    assert.deepEqual(derivePerformanceMetrics(legacy), legacyMetrics(legacy));
  }
  const legacy = asLegacyFixture("native-window");
  assert.equal(legacy.attempts[0].endpointReportedDecodeTokensPerSecond, 300);
  assert.equal(fixtures["native-window"].attempts[0].endpointReportedDecodeTokensPerSecond, 199.5);
  const changedIdentity = clone("native-window"); changedIdentity.protocolVersion = "1"; reject(changedIdentity);
  const extended = asLegacyFixture("compact");
  assert.ok(validateLegacy(extended).length > 0);
  reject(extended);
});

test("512-request compact evidence round-trips every observation and remains publishable", () => {
  const result = clone("compact"), rows = expandPerformanceAttempts(result);
  assert.deepEqual(result.attempts, []);
  assert.equal(result.attemptTable.count, 516);
  assert.equal(rows.filter(row => !row.warmup).length, 512);
  assert.deepEqual([...rows].sort((a, b) => a.evidenceOrdinal - b.evidenceOrdinal), evidence.compactObservations);
  assert.equal(result.cellResults[0].coverage.state, "incomplete");
  assert.deepEqual(validateRun(evidence.compactRun), []);
  assert.deepEqual(validateSuiteEvidence(evidence.compactRun), []);
  assert.ok(Buffer.byteLength(canonicalJSON(result)) < 240 * 1024);
  assert.ok(Buffer.byteLength(canonicalJSON(evidence.compactRun)) < 256 * 1024);
});

test("compact table bounds, schema and observation tampering are rejected", () => {
  for (const mutate of [
    table => table.count++, table => table.count = 517, table => table.count = 128,
    table => table.rows.pop(), table => table.rows[0].pop(),
    table => table.fields.push(table.fields[0]), table => table.fields.reverse(),
    table => table.constants.unknownField = 1, table => table.constants.request = 1,
    table => table.constants.hasEndpointTimings = false,
    table => table.rows[0][table.fields.indexOf("evidenceOrdinal")] = 0,
    table => table.rows[0][table.fields.indexOf("request")] = 999,
    table => table.rows[0][table.fields.indexOf("elapsedMs")] = 0,
    table => table.constants["endpointTimings.reportedDecodeTokensPerSecond"] = 999
  ]) {
    const result = clone("compact"); mutate(result.attemptTable); reject(result);
  }
  const duplicateStorage = clone("compact"); duplicateStorage.attempts = expandPerformanceAttempts(duplicateStorage); reject(duplicateStorage);
  const omittedTable = clone("compact"); omittedTable.attempts = expandPerformanceAttempts(omittedTable); delete omittedTable.attemptTable; reject(omittedTable);
  const overBudget = clone("compact"); overBudget.settings.maxRequests = 513; reject(overBudget);
  const staticBudget = clone("compact"); staticBudget.settings.durationSeconds = null; reject(staticBudget);
});

test("usage and output observations remain bounded and consistent", () => {
  for (const [key, value] of [["reasoningTokens", 999999], ["cachedPromptTokens", 999999], ["firstOutputMs", 999999], ["firstVisibleMs", null], ["outputEvents", 0], ["p95OutputEventGapMs", 999999]]) {
    const result = clone("sweep"); result.attempts[0][key] = value; reject(result);
  }
  const result = clone("unknown");
  result.metrics.find(m => m.id === "decode_tokens_per_second").sampleSize = 0;
  reject(result);
});

test("profile and provenance changes cannot masquerade as the registered protocol", () => {
  const result = clone("sweep"); result.settings.cacheState = "verified cold"; reject(result);
  const cells = clone("sweep"); cells.settings.cells.pop(); reject(cells);
  const options = clone("sweep"); options.settings.appliedRequestSettings.top_p = 2; reject(options);
});

test("malformed submitted structures return validation errors without throwing", () => {
  for (const value of [null, [], 7, {}, {schemaVersion: 1}, {...clone("sweep"), settings: null}, {...clone("sweep"), attempts: [null]}, {...clone("sweep"), cellResults: [false]}]) {
    assert.doesNotThrow(() => reject(value));
  }
});
