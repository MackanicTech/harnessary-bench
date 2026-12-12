import test from "node:test";
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {execFileSync} from "node:child_process";
import {fileURLToPath} from "node:url";
import {canonicalJSON, validateRun} from "../lib/core.mjs";
import {validateEvidence} from "../lib/evidence.mjs";
import {deriveNativeMetrics} from "../lib/native-evidence.mjs";
import {suggestEstimateRates} from "../lib/benchmark-estimates.mjs";

// These are synthetic local HTTP observations, never hardware measurements or
// published results. Use the real Python runner and normalizer so matching is
// exercised against the same independently validated evidence it reads in use.
const root = fileURLToPath(new URL("../", import.meta.url));
const fixtures = JSON.parse(execFileSync(process.platform==="win32"?"python":"python3", ["-c", `
import importlib.util,json,pathlib,sys,tempfile,threading
root=pathlib.Path.cwd()
sys.path.insert(0,str(root/'runner'))
import benchmark_suite as suite
spec=importlib.util.spec_from_file_location('fixture',root/'tests/suite_performance.py')
f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)

class UsageWriter:
 def __init__(self,writer,mode): self.writer,self.mode=writer,mode
 def __getattr__(self,key): return getattr(self.writer,key)
 def write(self,raw):
  if raw.startswith(b'data: {'):
   value=json.loads(raw[6:])
   if isinstance(value.get('usage'),dict):
    if self.mode=='positive': value['usage']['prompt_tokens_details']={'cached_tokens':100}
    if self.mode=='unknown': value['usage'].pop('prompt_tokens_details',None)
    raw=('data: '+json.dumps(value)+'\\n\\n').encode()
  return self.writer.write(raw)

class Handler(f.Handler):
 def do_POST(self):
  self.wfile=UsageWriter(self.wfile,self.server.cache_mode)
  return super().do_POST()

server=f.ThreadingHTTPServer(('127.0.0.1',0),Handler)
server.guard=threading.Lock();server.active=0;server.peak=0;server.payloads=[]
server.mode='success';server.cache_mode='normal'
thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
stack={'name':'Synthetic local matcher fixture; not a hardware result','execution':'fully-local',
 'hosts':[{'id':'host','os':'fixture','cpu':'Fixture CPU','ramMiB':32768,'gpus':[{'name':'Fixture GPU','vramMiB':8192,'count':1}]}],
 'components':[{'id':'model','kind':'model','name':'Fixture model','version':'fixture-revision','hostId':'host','config':{'apiModel':'fixture-model','quantization':'Q4'}},
               {'id':'engine','kind':'engine','name':'fixture-engine','version':'build-123','hostId':'host','config':{}}],
 'edges':[{'from':'model','to':'engine','relation':'served-by'}]}
out={}
try:
 with tempfile.TemporaryDirectory() as dest:
  dest=pathlib.Path(dest)
  for label,bid,mode,cache_mode,extra in [
   ('sweep','perf-context','success','normal',{'contexts':[512,2048,8192],'concurrency':[1,4]}),
   ('cache','perf-cache','success','normal',{}),
   ('mixed','perf-mixed','success','normal',{'contexts':[512,2048,8192]}),
   ('positive-cache','perf-decode','success','positive',{}),
   ('unknown-cache','perf-decode','success','unknown',{}),
   ('unknown-decode','perf-decode','unknown-reasoning','normal',{})]:
   server.mode,server.cache_mode=mode,cache_mode
   settings={'contexts':[512],'concurrency':[1],'requests':2,'warmups':0,'timeoutSeconds':2,**extra}
   config={'schemaVersion':1,'selection':{'benchmarkIds':[bid]},'repeats':1,
    'recipes':[{'id':'fixture','stack':stack,'modelComponent':'model','apiModel':'fixture-model',
     'endpoint':'http://127.0.0.1:%s/v1'%server.server_port,'settings':{}}],
    'settings':{bid:settings}}
   path=dest/(label+'.json');path.write_text(json.dumps(config))
   plan=suite.compile_plan(path);cell=plan['cells'][0]
   result=f.p.execute_performance(bid,suite.cell_config(plan,cell),dest/label)
   out[label]=suite.normalized_run(plan,cell,result)
 print(json.dumps(out,allow_nan=False))
finally:
 server.shutdown();server.server_close();thread.join()
`], {cwd: root, encoding: "utf8", maxBuffer: 3 * 1024 * 1024, env: {...process.env, HARNESSARY_MODEL_API_KEY: ""}}));

const hash = value => createHash("sha256").update(canonicalJSON(value)).digest("hex");
const now = Date.now();
const baseRequest = {
  hardware: {gpu: "Fixture GPU", count: 1, vramMiB: 8192, ramMiB: 32768},
  recipe: {model: "fixture-model", quantization: "Q4", engine: "fixture-engine", outputClass: "synthetic"},
  benchmarkIds: ["perf-prefill", "perf-decode"],
};
const request = recipe => ({...baseRequest, recipe: {...baseRequest.recipe, ...recipe}});
const entry = name => ({id: hash([name, fixtures[name]]), verification: "reported", run: structuredClone(fixtures[name])});
const suggest = (rows, recipe = {}) => suggestEstimateRates(rows, request(recipe), {now});
const metric = (run, id) => run.metrics.find(item => item.id === id).value;
function assertCell(rates, run, cellId) {
  const prefix = cellId.replaceAll("-", "_") + ".";
  assert.equal(rates.prefillTps, metric(run, prefix + "effective_prefill_tokens_per_second"));
  assert.equal(rates.decodeTps, metric(run, prefix + "decode_tokens_per_second"));
  assert.equal(rates.prefillIncludesOverhead, true);
  assert.equal(rates.source, "similar");
}

test("real Python fixtures satisfy manifest and independent evidence validation", () => {
  for (const [name, run] of Object.entries(fixtures)) {
    assert.deepEqual(validateRun(run), [], name);
    assert.deepEqual(validateEvidence(run), [], name);
  }
});

test("a context/concurrency sweep lends only the selected cell, never its aggregate median", () => {
  const row = entry("sweep"), rates = suggest([row], {contextTokens: 8192, concurrency: 4});
  assertCell(rates, row.run, "cell-06");
  assert.notEqual(rates.prefillTps, metric(row.run, "effective_prefill_tokens_per_second"));
  assert.equal(rates.runCount, 1);
  assert.equal(rates.hardwareProfileCount, 1);
  assert.equal(rates.matches.length, 1);
  const serial = suggest([row], {contextTokens: 8192, concurrency: 1});
  assertCell(serial, row.run, "cell-05");
  assert.equal(suggest([row], {contextTokens: 8192, concurrency: 2}).source, "default");
  const duplicate = suggest([row, {...row, id: "f".repeat(64)}], {contextTokens: 8192, concurrency: 4});
  assert.equal(duplicate.runCount, 1, "duplicate publication is not an independent run");
});

test("cache sweeps keep unique-prefix and shared-prefix rates separate", () => {
  const row = entry("cache");
  assertCell(suggest([row], {contextTokens: 512, cachePolicy: "unique-prefix"}), row.run, "cell-01");
  assertCell(suggest([row], {contextTokens: 512, cachePolicy: "shared-prefix"}), row.run, "cell-02");
  assertCell(suggest([row], {contextTokens: 512}), row.run, "cell-01");
  assert.equal(suggest([row], {contextTokens: 512, cachePolicy: "native"}).source, "default");
});

test("positive reported cached input disqualifies an uncached unique-prefix prior", () => {
  const row = entry("positive-cache");
  assert.ok(row.run.evidence.result.attempts.every(attempt => attempt.cachedPromptTokens === 100));
  assert.equal(suggest([row], {contextTokens: 512, cachePolicy: "unique-prefix"}).source, "default");
  assert.equal(suggest([row], {contextTokens: 512}).source, "default");
});

test("unknown cache/offload/settings do not become an exact recipe match", () => {
  const row = entry("unknown-cache");
  const rates = suggest([row], {modelRevision: "fixture-revision", engine: "fixture-engine build-123", contextTokens: 512, concurrency: 1, outputClass: "synthetic", cachePolicy: "unique-prefix"});
  assert.equal(rates.source, "similar");
  assert.match(rates.coverage, /offload settings.*not matched/);
  assert.match(rates.coverage, /unreported cache usage remains unknown/);
  assert.equal(suggest([row], {engine: "fixture-engine different-build", contextTokens: 512}).source, "default");
  assert.equal(suggest([row], {modelRevision: "different-revision", contextTokens: 512}).source, "default");
});

test("ambiguous, mixed or absent workload metadata cannot supply a made-up pair of rates", () => {
  assert.equal(suggest([entry("sweep")]).source, "default", "no requested depth for a multi-depth sweep");
  // The 2K target actually includes prompt framing above 2K, so it falls
  // outside the 0.5–2x reported-usage window for this 1K request.
  assertCell(suggest([entry("sweep")], {contextTokens: 1024}), fixtures.sweep, "cell-01");
  assert.equal(suggest([entry("sweep")], {contextTokens: 131072}).source, "default");
  assert.equal(suggest([entry("mixed")], {contextTokens: 8192}).source, "default", "mixed-queue rows are not a uniform 8K context");
  assertCell(suggest([entry("mixed")], {contextTokens: 512}), fixtures.mixed, "cell-01");
  assert.equal(suggest([entry("unknown-decode")], {contextTokens: 512}).source, "default", "prefill alone cannot fill decode");
  assert.equal(suggest([entry("cache")], {contextTokens: 512, outputClass: "agentic"}).source, "default");
  assert.equal(suggestEstimateRates([entry("cache")], {...request({contextTokens: 512}), hardware: {}}, {now}).source, "default");
});

function native(decode, contextDepth = 0, extra = {}) {
  const run = structuredClone(fixtures.cache);
  run.stack.components = run.stack.components.filter(item => item.id !== "harnessary-suite-adapter");
  run.stack.edges = run.stack.edges.filter(item => item.from !== "harnessary-suite-adapter");
  const model = run.stack.components.find(item => item.kind === "model"), engine = run.stack.components.find(item => item.kind === "engine");
  const evidence = {format: "llama-bench-json-v1", reportSha256: "a".repeat(64), rowIndex: decode ? 1 : 0,
    modelSha256: "b".repeat(64), modelFileBytes: 456, buildCommit: "abc1234", testTime: run.recordedAt,
    settings: {model_size: 123, model_n_params: 100, n_threads: 4, ...extra}, samplesNs: [1e9, 2e9]};
  model.config.artifactSha256 = evidence.modelSha256;
  model.config.artifactSizeBytes = evidence.modelFileBytes;
  engine.name = "llama.cpp"; engine.version = evidence.buildCommit; engine.config = {llamaBench: evidence.settings};
  const constraints = {adapter: evidence.format, promptTokens: decode ? 0 : 512, generationTokens: decode ? 64 : 0, contextDepth, repetitions: 2};
  run.benchmark = {id: "llama-bench", version: evidence.buildCommit, protocol: "model", taskSet: "native-token-workload-v1", constraints};
  run.evidence = evidence; run.source = {kind: "runner", reference: "synthetic matcher fixture"}; run.metrics = deriveNativeMetrics(evidence, constraints);
  assert.deepEqual(validateRun(run), []);
  assert.deepEqual(validateEvidence(run), []);
  return {id: hash(run), verification: "reported", run};
}

test("native TG must match its actual starting context and requested native protocol", () => {
  const prefill = native(false), emptyDecode = native(true), matchingDecode = native(true, 512);
  const shape = {engine: "llama.cpp", contextTokens: 512, cachePolicy: "native"};
  assert.equal(suggest([prefill, emptyDecode], shape).source, "default", "zero-context TG cannot fill 512-context decode");
  const rates = suggest([prefill, matchingDecode], shape);
  assert.equal(rates.source, "similar"); assert.equal(rates.prefillTps, 384); assert.equal(rates.decodeTps, 48);
  assert.equal(rates.prefillIncludesOverhead, false);
  assert.equal(suggest([prefill, matchingDecode], {...shape, contextTokens: 1024}).source, "default");
  assert.equal(suggest([prefill, matchingDecode], {...shape, cachePolicy: "unique-prefix"}).source, "default");
  assert.equal(suggest([prefill, matchingDecode], {...shape, concurrency: 2}).source, "default");
});

test("GPU inventory does not turn known CPU-only native observations into GPU priors", () => {
  const rates = suggest([native(false, 0, {n_gpu_layers: 0}), native(true, 512, {n_gpu_layers: 0})], {engine: "llama.cpp", contextTokens: 512});
  assert.equal(rates.source, "default");
});
