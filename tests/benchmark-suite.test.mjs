import test from "node:test";
import assert from "node:assert/strict";
import {spawnSync} from "node:child_process";
import {benchmarkCatalog,resolveSelection,estimateSuite} from "../lib/benchmark-suite.mjs";
import {suggestEstimateRates,validateEstimateRequest} from "../lib/benchmark-estimates.mjs";
import {deriveNativeMetrics} from "../lib/native-evidence.mjs";
import {demoRuns,validateRun} from "../lib/core.mjs";
import {validateEvidence} from "../lib/evidence.mjs";

function specimen(decode=false){
  const run=structuredClone(demoRuns()[0].run),model=run.stack.components.find(c=>c.kind==="model"),engine=run.stack.components.find(c=>c.kind==="engine");
  const e={format:"llama-bench-json-v1",reportSha256:"a".repeat(64),rowIndex:decode?1:0,modelSha256:"b".repeat(64),modelFileBytes:456,buildCommit:"abc1234",testTime:run.recordedAt,settings:{model_size:123,model_n_params:100,n_threads:4},samplesNs:[1e9,2e9]};
  model.config.artifactSha256=e.modelSha256;model.config.artifactSizeBytes=e.modelFileBytes;
  model.config.quantization="Q4";engine.name="llama.cpp";engine.version=e.buildCommit;engine.config.llamaBench=e.settings;
  run.stack.edges=[{from:model.id,to:engine.id,relation:"served-by"}];
  const c={adapter:e.format,promptTokens:decode?0:512,generationTokens:decode?64:0,contextDepth:0,repetitions:2};
  run.benchmark={id:"llama-bench",version:e.buildCommit,protocol:"model",taskSet:"native-token-workload-v1",constraints:c};
  run.evidence=e;run.source={kind:"runner",reference:"fixture"};run.metrics=deriveNativeMetrics(e,c);
  assert.deepEqual(validateRun(run),[]);assert.deepEqual(validateEvidence(run),[]);
  return {id:decode?"d".repeat(64):"c".repeat(64),verification:"reported",run};
}
const request={hardware:{gpu:"NVIDIA RTX 5090",count:1,vramMiB:32768,ramMiB:65536},recipe:{model:"Example model",quantization:"Q4",engine:"llama.cpp"},benchmarkIds:["perf-prefill","perf-decode"]};
const now=Date.parse("2026-12-08T12:00:00Z");

test("all freezes each catalog entry once, individual selections deduplicate and unknown names fail",()=>{
  const ids=resolveSelection({all:true});
  assert.equal(ids.length,33);assert.equal(new Set(ids).size,33);
  assert.deepEqual(resolveSelection({benchmarkIds:["conversation","conversation"]}),["conversation"]);
  assert.throws(()=>resolveSelection({benchmarkIds:["nonexistent"]}));
  assert.throws(()=>resolveSelection({preset:"invented"}));
});
test("calculator includes setup once per recipe and overhead only once",()=>{
  const base=estimateSuite({benchmarkIds:["conversation"],setupSeconds:90,repeats:2,recipeCount:2});
  const single=estimateSuite({benchmarkIds:["conversation"]});
  assert.equal(base.totalSeconds,single.totalSeconds*4+180);
  const effective=estimateSuite({benchmarkIds:["conversation"],prefillIncludesOverhead:true});
  assert.ok(effective.totalSeconds<single.totalSeconds);
  assert.equal(estimateSuite({benchmarkIds:[],setupSeconds:900}).totalSeconds,0);
  assert.throws(()=>estimateSuite({prefillTps:0}));
  assert.throws(()=>estimateSuite({decodeTps:NaN}));
  assert.throws(()=>estimateSuite({repeats:6}));
});
test("unconfigured upstream and likelihood cells remain unknown; fixed windows do not scale with token rates",()=>{
  const result=estimateSuite({benchmarkIds:["upstream-arc","upstream-livecodebench","perf-soak"]});
  assert.deepEqual(result.unknownIds,["upstream-arc","upstream-livecodebench"]);
  assert.equal(result.totalSeconds,estimateSuite({benchmarkIds:["perf-soak"],prefillTps:1,decodeTps:1}).totalSeconds);
  assert.match(result.assumptionLabel,/not a statistical confidence/);
});
test("Python and browser use the same catalog and duration arithmetic",()=>{
  const ids=["conversation","structured-output","agentic","perf-soak","upstream-arc"],options={benchmarkIds:ids,prefillTps:1234,decodeTps:67,repeats:2,recipeCount:3,setupSeconds:31,prefillIncludesOverhead:true};
  const expected=estimateSuite(options);
  const py=spawnSync(process.platform==="win32"?"python":"python3",["-c","import sys,json;sys.path.insert(0,'runner');import benchmark_suite as s;print(json.dumps(s.estimate("+JSON.stringify(ids)+",{'prefillTps':1234,'decodeTps':67,'prefillIncludesOverhead':True},2,3,31)))"],{encoding:"utf8"});
  assert.equal(py.status,0,py.stderr);
  const actual=JSON.parse(py.stdout);
  for(const key of ["totalSeconds","prefillSeconds","decodeSeconds","otherSeconds","setupSeconds","calls"])assert.ok(Math.abs(actual[key]-expected[key])<1e-7,key);
  assert.deepEqual(actual.unknownIds,expected.unknownIds);
});
test("estimate matching uses validated published native samples and deduplicates evidence",()=>{
  const p=specimen(),d=specimen(true),rates=suggestEstimateRates([p,d,{...p,id:"e".repeat(64)}],request,{now});
  assert.equal(rates.source,"similar");assert.equal(rates.prefillTps,384);assert.equal(rates.decodeTps,48);
  assert.equal(rates.runCount,2);assert.equal(rates.machineCount,null);assert.equal(rates.hardwareProfileCount,1);
  assert.equal(rates.prefillIncludesOverhead,false);
});
test("synthetic, stale, remote, incompatible and tampered results cannot influence rates",()=>{
  const p=specimen(),d=specimen(true);
  for(const mutate of [
    x=>x.verification="synthetic",
    x=>x.run.stack.execution="self-hosted-remote",
    x=>x.run.stack.hosts[0].gpus[0].name="Different GPU",
    x=>x.run.stack.components.find(c=>c.kind==="model").config.quantization="Q8",
    x=>x.run.metrics[0].value=999999,
  ]){
    const pp=structuredClone(p),dd=structuredClone(d);mutate(pp);mutate(dd);
    assert.equal(suggestEstimateRates([pp,dd],request,{now}).source,"default");
  }
  assert.equal(suggestEstimateRates([p,d],request,{now:now+181*86400000}).source,"default");
  assert.equal(suggestEstimateRates([p,d],{...request,recipe:{...request.recipe,outputClass:"agentic"}},{now}).source,"default");
});
test("defaults and validation never imply observed hardware results",()=>{
  const rates=suggestEstimateRates([],{hardware:{},recipe:{},benchmarkIds:[]},{now});
  assert.equal(rates.prefillTps,1000);assert.equal(rates.decodeTps,50);assert.equal(rates.runCount,0);
  assert.match(rates.label,/editable defaults/);assert.equal(rates.machineCount,null);
  assert.throws(()=>validateEstimateRequest({hardware:{count:1.5},recipe:{},benchmarkIds:[]}));
  assert.throws(()=>validateEstimateRequest({hardware:{password:"secret"},recipe:{},benchmarkIds:[]}));
});
