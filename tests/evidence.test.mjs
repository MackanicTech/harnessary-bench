import test from "node:test";
import assert from "node:assert/strict";
import {demoRuns,validateRun} from "../lib/core.mjs";
import {smokeSuite,suiteDigest,deriveSmokeMetrics,validateEvidence} from "../lib/evidence.mjs";
function specimen(){
 const run=structuredClone(demoRuns()[0].run);
 run.source={kind:"runner",reference:"test"};
 run.benchmark={id:smokeSuite.id,version:smokeSuite.version,taskSet:smokeSuite.taskSet,protocol:"model",constraints:{repeats:1,temperature:0,maxTokens:128,timeoutSeconds:30,stream:false,concurrency:1,retries:0,suiteSha256:suiteDigest,adapter:"openai-chat-v1"}};
 const attempts=smokeSuite.tasks.map(t=>({taskId:t.id,repeat:1,status:"ok",elapsedMs:100,answer:t.answer,promptTokens:10,completionTokens:2}));
 attempts[0]={...attempts[0],status:"timeout",answer:null,promptTokens:null,completionTokens:null};
 run.evidence={format:"chat-smoke-v1",suiteSha256:suiteDigest,attempts};
 run.metrics=deriveSmokeMetrics(attempts);
 return run;
}
test("failures, unknown usage and evidence consistency",()=>{
 const r=specimen();assert.deepEqual(validateRun(r),[]);assert.deepEqual(validateEvidence(r),[]);assert.equal(r.metrics[0].value,91.667);assert.equal(r.metrics[4].value,null);
});
test("reject forged score, missing attempts, wrong digest and changed protocol",()=>{
 let r=specimen();r.metrics[0].value=100;assert.ok(validateEvidence(r).length);
 r=specimen();r.evidence.attempts.pop();assert.ok(validateEvidence(r).length);
 r=specimen();r.evidence.suiteSha256="0".repeat(64);assert.ok(validateEvidence(r).length);
 r=specimen();r.benchmark.constraints.retries=1;assert.ok(validateEvidence(r).length);
});
test("evidence cannot be attached to unrelated benchmark or omitted from smoke",()=>{
 let r=specimen();r.benchmark.id="other";assert.ok(validateEvidence(r).length);
 r=specimen();delete r.evidence;assert.ok(validateEvidence(r).length);
});
