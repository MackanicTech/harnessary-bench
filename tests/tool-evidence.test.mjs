import test from "node:test";
import assert from "node:assert/strict";
import {demoRuns,validateRun} from "../lib/core.mjs";
import {validateEvidence} from "../lib/evidence.mjs";
import {toolSuite,toolSuiteDigest,deriveToolMetrics} from "../lib/tool-evidence.mjs";
function specimen(){
 const run=structuredClone(demoRuns()[0].run);
 run.stack.components.push({id:"harnessary-tool-smoke-adapter",kind:"harness",name:"Harnessary bounded tool loop",version:"tool-smoke-v1",hostId:null,config:{maxRequestsPerTask:2}},{id:"harnessary-fixture-lookup",kind:"tool",name:"Harnessary fixture lookup",version:"tool-smoke-v1",hostId:null,config:{suiteSha256:toolSuiteDigest}});
 run.stack.edges.push({from:"harnessary-tool-smoke-adapter",to:"model",relation:"invokes"},{from:"harnessary-tool-smoke-adapter",to:"harnessary-fixture-lookup",relation:"uses"});
 run.source={kind:"runner",reference:"fixture"};
 run.benchmark={id:toolSuite.id,version:toolSuite.version,taskSet:toolSuite.taskSet,protocol:"controlled-stack",constraints:{repeats:1,temperature:0,maxTokens:128,timeoutSeconds:5,stream:false,concurrency:1,retries:0,maxRequestsPerTask:2,suiteSha256:toolSuiteDigest,adapter:"openai-tool-loop-v1"}};
 const attempts=toolSuite.tasks.map(t=>({taskId:t.id,repeat:1,status:"ok",elapsedMs:100,answer:toolSuite.records[t.recordId],promptTokens:20,completionTokens:4,requestCount:2,toolRecordId:t.recordId,toolResult:toolSuite.records[t.recordId]}));
 attempts[0]={...attempts[0],toolRecordId:"foxtrot",toolResult:toolSuite.records.foxtrot,answer:toolSuite.records.foxtrot};
 run.evidence={format:"tool-smoke-v1",suiteSha256:toolSuiteDigest,attempts};
 run.metrics=deriveToolMetrics(attempts);
 return run;
}
test("wrong valid lookup is not correct; complete tool traces validate",()=>{
 const r=specimen();assert.deepEqual(validateRun(r),[]);assert.deepEqual(validateEvidence(r),[]);assert.equal(r.metrics[0].value,83.333);assert.equal(r.metrics[6].value,6);
});
test("reject invented tool result, missing tool graph, score tampering, inconsistent request count",()=>{
 let r=specimen();r.evidence.attempts[0].toolResult="forged";assert.ok(validateEvidence(r).length);
 r=specimen();r.stack.edges.pop();assert.ok(validateEvidence(r).length);
 r=specimen();r.metrics[0].value=100;assert.ok(validateEvidence(r).length);
 r=specimen();r.evidence.attempts[0].requestCount=1;assert.ok(validateEvidence(r).length);
});
