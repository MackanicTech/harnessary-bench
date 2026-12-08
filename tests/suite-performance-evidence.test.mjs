import test from "node:test";
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {fileURLToPath} from "node:url";
import {derivePerformanceMetrics, validatePerformanceResult} from "../lib/suite-performance-evidence.mjs";

// Exercise the actual Python runner against our local synthetic SSE fixture,
// then independently recompute and mutate its observations in JavaScript.
const root = fileURLToPath(new URL("../", import.meta.url));
const fixtures = JSON.parse(execFileSync("python3", ["-c", `
import importlib.util,json,pathlib,sys,tempfile,threading
root=pathlib.Path.cwd()
sys.path.insert(0,str(root/'runner'))
spec=importlib.util.spec_from_file_location('fixture',root/'tests/suite_performance.py')
f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
server=f.ThreadingHTTPServer(('127.0.0.1',0),f.Handler)
server.guard=threading.Lock();server.active=0;server.peak=0;server.payloads=[]
thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
config={'endpoint':'http://127.0.0.1:%s/v1'%server.server_port,'apiModel':'fixture-model','modelComponent':'model','stack':{'components':[{'id':'model','kind':'model','config':{'apiModel':'fixture-model'}}]},'recipeId':'fixture-only'}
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
   ('cache','perf-cache','success',{'requests':2,'warmups':1}),
   ('mixed','perf-mixed','success',{'contexts':[64,128,256],'concurrency':[2],'requests':3}),
   ('duration','perf-soak','success',{'durationSeconds':.1,'maxRequests':128,'concurrency':[2]}),
   ('cap','perf-soak','success',{'durationSeconds':1,'maxRequests':2})]:
   server.mode=mode
   settings={'contexts':[64],'concurrency':[1],'requests':1,'warmups':0,'timeoutSeconds':2,**extra}
   out[label]=f.p.execute_performance(bid,{**config,'settings':settings},pathlib.Path(dest)/label)
 print(json.dumps(out,allow_nan=False))
finally:
 server.shutdown();server.server_close();thread.join()
`], {cwd: root, encoding: "utf8", maxBuffer: 2 * 1024 * 1024, env: {...process.env, HARNESSARY_MODEL_API_KEY: ""}}));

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
