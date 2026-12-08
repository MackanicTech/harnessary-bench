import test from "node:test";
import assert from "node:assert/strict";
import {demoRuns,validateRun} from "../lib/core.mjs";
import {validateEvidence} from "../lib/evidence.mjs";
import {deriveNativeMetrics} from "../lib/native-evidence.mjs";
function specimen(){
 const r=structuredClone(demoRuns()[0].run),model=r.stack.components.find(c=>c.kind==="model"),engine=r.stack.components.find(c=>c.kind==="engine");
 const e={format:"llama-bench-json-v1",reportSha256:"a".repeat(64),rowIndex:0,modelSha256:"b".repeat(64),modelFileBytes:456,buildCommit:"abc1234",testTime:r.recordedAt,settings:{model_size:123,model_n_params:100,n_threads:4},samplesNs:[1000000000,2000000000]};
 model.config.artifactSha256=e.modelSha256;model.config.artifactSizeBytes=e.modelFileBytes;engine.name="llama.cpp";engine.version=e.buildCommit;engine.config.llamaBench=e.settings;
 r.stack.edges=[{from:model.id,to:engine.id,relation:"served-by"}];
 const c={adapter:e.format,promptTokens:512,generationTokens:0,contextDepth:0,repetitions:2};
 r.benchmark={id:"llama-bench",version:e.buildCommit,protocol:"model",taskSet:"native-token-workload-v1",constraints:c};r.evidence=e;r.source={kind:"runner",reference:"fixture"};r.metrics=deriveNativeMetrics(e,c);return r;
}
test("native prefill metric derives from raw samples, not claimed averages",()=>{const r=specimen();assert.deepEqual(validateRun(r),[]);assert.deepEqual(validateEvidence(r),[]);assert.equal(r.metrics[0].value,384);assert.equal(r.metrics[0].id,"native_prefill_tokens_per_s")});
test("native report rejects altered metrics, artifact, settings, workload and revision",()=>{
 let r=specimen();r.metrics[0].value=999;assert.ok(validateEvidence(r).length);
 r=specimen();r.evidence.modelSha256="c".repeat(64);assert.ok(validateEvidence(r).length);
 r=specimen();r.evidence.settings={...r.evidence.settings,n_threads:9};assert.ok(validateEvidence(r).length);
 r=specimen();r.benchmark.constraints.repetitions=3;assert.ok(validateEvidence(r).length);
 r=specimen();r.benchmark.version="def1234";assert.ok(validateEvidence(r).length);
});
