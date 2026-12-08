import test from "node:test";
import assert from "node:assert/strict";
import {demoRuns,validateRun} from "../lib/core.mjs";
import {arcSpec,deriveArcMetrics} from "../lib/arc-evidence.mjs";
import {validateEvidence} from "../lib/evidence.mjs";
import ground from "../registry/arc-ground-truth-v1.json" with {type:"json"};
function fixture(){
 const r=structuredClone(demoRuns()[0].run);
 r.stack.components.push({id:"harnessary-arc-choice-adapter",kind:"harness",name:"Harnessary direct ARC choice client",version:arcSpec.version,hostId:null,config:{stream:false,tools:false}});
 r.stack.edges.push({from:"harnessary-arc-choice-adapter",to:"model",relation:"invokes"});
 r.source={kind:"runner",reference:"fixture"};
 r.benchmark={id:arcSpec.id,version:arcSpec.version,protocol:"model",taskSet:"ARC-Easy-test",constraints:{adapter:arcSpec.version,datasetRevision:arcSpec.revision,datasetSha256:arcSpec.splits["ARC-Easy"].sha256,split:"ARC-Easy",selection:"contiguous-file-order",offset:0,count:3,temperature:0,maxTokens:32,timeoutSeconds:60,stream:false,concurrency:1,retries:0}};
 const k=ground.splits["ARC-Easy"],target=i=>k.answers[i],count=i=>Number(k.choiceCounts[i]);
 r.evidence={format:"arc-choice-v1",attempts:[["ok",10,target(0),target(0),30,1,count(0)],["ok",20,target(1)==="A"?"B":"A",target(1),30,1,count(1)],["timeout",40,null,target(2),null,null,count(2)]]};r.metrics=deriveArcMetrics(r.evidence.attempts);return r;
}
test("ARC metrics include wrong answers and failures in denominator",()=>{const r=fixture();assert.deepEqual(validateRun(r),[]);assert.deepEqual(validateEvidence(r),[]);assert.equal(r.metrics[0].value,33.333);assert.equal(r.metrics[4].value,null)});
test("ARC rejects score tampering, invalid selection, missing rows and wrong dataset",()=>{let r=fixture();r.metrics[0].value=100;assert.ok(validateEvidence(r).length);r=fixture();r.benchmark.constraints.offset=2375;assert.ok(validateEvidence(r).length);r=fixture();r.evidence.attempts.pop();assert.ok(validateEvidence(r).length);r=fixture();r.benchmark.constraints.datasetSha256="a".repeat(64);assert.ok(validateEvidence(r).length)});

test("ground truth rejects changed targets even if client recomputes score",()=>{const r=fixture();r.evidence.attempts[0][3]=r.evidence.attempts[0][3]==="A"?"B":"A";r.metrics=deriveArcMetrics(r.evidence.attempts);assert.ok(validateEvidence(r).some(x=>x.message.includes("ground truth")))});
