import test from "node:test";
import assert from "node:assert/strict";
import {demoRuns,validateRun} from "../lib/core.mjs";
import {validateEvidence} from "../lib/evidence.mjs";
import {perfSpec,perfDigest,derivePerfMetrics} from "../lib/perf-evidence.mjs";
function specimen(){
 const r=structuredClone(demoRuns()[0].run);
 r.stack.components.push({id:"harnessary-stream-adapter",kind:"harness",name:"Streaming adapter",version:perfSpec.adapter,hostId:null,config:{}});
 r.stack.edges.push({from:"harnessary-stream-adapter",to:"model",relation:"invokes"});
 r.benchmark={id:perfSpec.id,version:"1",protocol:"model",taskSet:perfSpec.taskSet,constraints:{adapter:perfSpec.adapter,suiteSha256:perfDigest,promptRepeat:16,maxTokens:256,temperature:0,requests:2,warmups:0,concurrency:2,timeoutSeconds:60,includeUsage:true,telemetry:"host-sampled-v1",cacheState:"uncontrolled-repeated-prompt",retries:0}};
 const a={request:1,startMs:0,elapsedMs:1000,status:"ok",firstOutputMs:100,firstVisibleMs:300,lastOutputMs:900,outputEvents:10,visibleBytes:100,reasoningBytes:100,finishReason:"length",promptTokens:500,completionTokens:100,reasoningTokens:40};
 const e={format:perfSpec.adapter,suiteSha256:perfDigest,batchWallMs:1000,warmups:[],attempts:[a,{...a,request:2,completionTokens:120,firstOutputMs:200}],telemetry:{method:"host-sampled-v1",samples:[{elapsedMs:500,ramUsedMiB:1000,gpuUsedMiB:[100,200]}],truncated:false}};
 r.source={kind:"runner",reference:"fixture"};r.evidence=e;r.metrics=derivePerfMetrics(e);return r;
}
test("streaming goodput uses batch wall time, not summed latency; reasoning is separate",()=>{
 const r=specimen();assert.deepEqual(validateRun(r),[]);assert.deepEqual(validateEvidence(r),[]);
 const m=Object.fromEntries(r.metrics.map(m=>[m.id,m.value]));assert.equal(m.reported_successful_token_goodput,220);assert.equal(m.p50_first_output_delta,100);assert.equal(m.p95_first_output_delta,200);assert.equal(m.p50_first_visible_delta,300);assert.equal(m.peak_sampled_gpu_memory_total,300);assert.equal(m.peak_sampled_gpu_memory_per_device,200);
});
test("reject fabricated metric, missing attempts, impossible timing or concurrency",()=>{
 let r=specimen();r.metrics[0].value=1;assert.ok(validateEvidence(r).length);
 r=specimen();r.evidence.attempts.pop();assert.ok(validateEvidence(r).length);
 r=specimen();r.evidence.attempts[0].firstVisibleMs=50;assert.ok(validateEvidence(r).length);
 r=specimen();r.benchmark.constraints.concurrency=1;assert.ok(validateEvidence(r).length);
});
test("missing usage and failed requests are not counted as tokens",()=>{
 const r=specimen(),a=r.evidence.attempts[1];a.status="incomplete-stream";a.promptTokens=a.completionTokens=a.reasoningTokens=null;r.evidence.attempts[0].completionTokens=r.evidence.attempts[0].reasoningTokens=null;r.metrics=derivePerfMetrics(r.evidence);
 assert.deepEqual(validateEvidence(r),[]);assert.equal(r.metrics[0].value,50);assert.equal(r.metrics.find(x=>x.id==="reported_successful_token_goodput").value,null);
});
