import test from "node:test";
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {canonicalJSON,demoRuns,validateRun} from "../lib/core.mjs";
import {deriveExternalMetrics} from "../lib/external-evidence.mjs";
import {validateEvidence} from "../lib/evidence.mjs";
const hash=x=>createHash("sha256").update(canonicalJSON(x)).digest("hex");
function specimen(){
 const r=structuredClone(demoRuns()[0].run);r.stack.components.find(c=>c.kind==="model").config.externalModel="fixture-model";
 r.stack.components.push({id:"harnessary-external-evaluator",kind:"environment",name:"inspect-ai",version:"0.3.294",hostId:null,config:{role:"evaluation-framework"}});
 const keys=["one","two","three"].map(x=>hash([x,1]));
 const rows=[[keys[0],"scored",1,100,20,2,1,1,hash([])],[keys[1],"scored",0.5,200,30,3,2,1,hash([1])],[keys[2],"missing",null,null,null,null,null,null,null]];
 r.source={kind:"external",reference:"https://inspect.aisi.org.uk/eval-logs.html"};r.benchmark={id:"external-fixture",version:"1",taskSet:"fixture",protocol:"controlled-stack",constraints:{adapter:"inspect-log-v1",framework:"inspect-ai",frameworkVersion:"0.3.294",task:"fixture",taskRevision:"1",scorer:"score",scoreMode:"unit-interval-all-scheduled-v1",scheduledCount:3,scheduleSha256:hash(keys),policy:{selection:"explicit"}}};
 r.evidence={format:"external-eval-v1",artifactSha256:hash("raw"),artifactKind:"inspect-eval-log",upstreamStatus:"error",observedModel:"fixture-model",observedAgent:null,rows};r.metrics=deriveExternalMetrics(rows);return r;
}
test("external normalized evidence retains partial reward and missing attempts",()=>{const r=specimen();assert.deepEqual(validateRun(r),[]);assert.deepEqual(validateEvidence(r),[]);assert.equal(r.metrics[0].value,33.333);assert.equal(r.metrics[1].value,.5);assert.equal(r.metrics[3].value,null)});
test("reject missing schedule rows, altered summary, model mismatch, duplicate row and reserved benchmark bypass",()=>{let r=specimen();r.evidence.rows.pop();assert.ok(validateEvidence(r).length);r=specimen();r.metrics[0].value=100;assert.ok(validateEvidence(r).length);r=specimen();r.evidence.observedModel="other";assert.ok(validateEvidence(r).length);r=specimen();r.evidence.rows[1][0]=r.evidence.rows[0][0];assert.ok(validateEvidence(r).length);r=specimen();r.benchmark.id="ai2-arc";assert.ok(validateEvidence(r).length)});

test("event outline allows only aligned bounded event types and preserves totals",()=>{
 const r=specimen(),rows=r.evidence.rows;
 r.evidence.eventOutline=[{sampleSha256:rows[0][0],totalEvents:3,events:["solver","model","tool"]},{sampleSha256:rows[1][0],totalEvents:3,events:["model","model","tool"]},null];
 assert.deepEqual(validateRun(r),[]);assert.deepEqual(validateEvidence(r),[]);
 r.evidence.eventOutline[0].events[0]="raw confidential text";assert.ok(validateEvidence(r).length);
 r.evidence.eventOutline[0].events[0]="model";assert.ok(validateEvidence(r).length);
 r.evidence.eventOutline[0].events[0]="solver";r.evidence.eventOutline[2]={sampleSha256:rows[2][0],totalEvents:0,events:[]};assert.ok(validateEvidence(r).length);
});
