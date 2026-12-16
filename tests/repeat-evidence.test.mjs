import {compareReproduction,metricIdentity} from "../lib/reproduction.mjs";
import test from "node:test";
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {canonicalJSON,demoRuns} from "../lib/core.mjs";
import {selectField,fieldDownload,promptRows} from "../lib/challenges-v3/index.mjs";
import {verifyRun} from "../lib/verification.mjs";
import {combinePasses,pairDiagnostics} from "../lib/repeat-evidence.mjs";
import {arcSpec,deriveArcMetrics} from "../lib/arc-evidence.mjs";
import truth from "../registry/arc-ground-truth-v1.json" with {type:"json"};

const stack=structuredClone(demoRuns()[0].run.stack);
stack.components.find(c=>c.id==="model").config.apiModel="fixture";
const starts=[1,2,3].map(day=>new Date(Date.UTC(2026,0,day)).toISOString());
const digest=s=>createHash("sha256").update(s).digest("hex");
// Captured from Bench 0.1.1, paired plan --depth standard --json
const pins={
  dispatch:"e5a9b4a94e9daa96926d39c16146a4a285a6168cdc2cbf58bb85643386bb88f5",
  inventory:"22f2ae2170dacbfa3e983f619505f1f98f50dba95566bef38959f3d139b3a3ea",
  reschedule:"851036929a15fb685e742403901d207d96197090903bb6389c967fd69adad977",
  evidence:"9e02c1c96de4f8aa30f1c5a18381ea96116c9b072ea86b4d0e65e8f14460bc54",
  coding:"d870b2dcb268b82347b4f88e00349fdda1c9499707ab6a77707c74f69dc0ea14"
};
function fixture(id="coding") {
  const t=selectField(id,"standard");
  return starts.map((startedAt,pass)=>({
    model:"fixture",startedAt,depth:"standard",variant:"reference",version:3,format:"harnessary-local-challenge-v3",
    settings:{mode:"loopback",temperature:0,maxTokensPerTurn:4096,repeats:1},stopped:null,
    tasks:[{id,protocolSha256:pins[id],datasetSha256:digest(canonicalJSON(t)),promptSha256:digest(promptRows(t)),
      scorerSha256:digest(fieldDownload(t).split("\n").filter(l=>!l.startsWith("SETS = ")).join("\n")),
      summary:{planned:32,scored:32,pairs:16,strictPasses:pass?32:31,pairsPassed:pass?16:15,answersCorrect:32},
      cases:t.cases.map(({id,pairId,scenario},i)=>({id,pairId,scenario,repeat:1,privateText:"NEVER_EXPORT",
        answerCorrect:true,flags:!pass&&!i?["markdown_fence"]:[],status:!pass&&!i?"invalid_output":"passed",
        elapsedMs:[200,900,100][pass]}))}]
  }));
}
function arcFixture(count=64) {
  const split="ARC-Challenge",k=truth.splits[split];
  const attempts=Array.from({length:count},(_,i)=>["ok",250,k.answers[i],k.answers[i],25,1,Number(k.choiceCounts[i])]);
  attempts[0]=["invalid-answer",1200,null,attempts[0][3],null,null,attempts[0][6]];
  return starts.map(recordedAt=>{
    const s=structuredClone(stack);
    const id="harnessary-arc-choice-adapter";
    s.components.push({id,kind:"harness",name:"Harnessary direct ARC choice client",version:arcSpec.version,
                       hostId:null,config:{stream:false,tools:false}});
    s.edges.push({from:id,to:"model",relation:"invokes"});
    return {schemaVersion:1,recordedAt,stack:s,source:{kind:"runner",reference:arcSpec.source},
      benchmark:{id:arcSpec.id,version:arcSpec.version,protocol:"model",taskSet:split+"-test",
        constraints:{adapter:arcSpec.version,datasetRevision:arcSpec.revision,datasetSha256:arcSpec.splits[split].sha256,
          split,selection:"contiguous-file-order",offset:0,count,temperature:0,maxTokens:count===64?1024:4096,timeoutSeconds:60,
          stream:false,concurrency:1,retries:0}},
      evidence:{format:"arc-choice-v1",attempts:structuredClone(attempts)},metrics:deriveArcMetrics(attempts)};
  });
}
test("full ARC has its own identity, checks the last row and fits in a submission",()=>{
  const reports=arcFixture(1172);
  const run=combinePasses(stack,"arc-challenge-full",reports);
  assert.equal(run.metrics[0].sampleSize,1172);
  assert.equal(verifyRun(run).valid,true);
  assert.ok(Buffer.byteLength(JSON.stringify(run))<256*1024);
  assert.throws(()=>combinePasses(stack,"arc-challenge",reports));
  run.evidence.passes[2].rows[1171][3]="!";
  assert.equal(verifyRun(run).valid,false);
});

test("all five pinned protocols keep pairs, strict grades, content, spread and unique sample counts separate",()=>{
  for(const id of Object.keys(pins)) {
    const run=combinePasses(stack,id,fixture(id));
    assert.equal(verifyRun(run).valid,true);
    assert.equal(verifyRun(run).executionVerified,false);
    assert.deepEqual(run.metrics.map(m=>m.value),[97.916667,98.958333,100,6.25,0.2,0.8]);
    assert.deepEqual(run.metrics.map(m=>m.sampleSize),[16,32,32,16,32,32]);
    assert.ok(!JSON.stringify(run).includes("NEVER_EXPORT"));
  }
});
test("a matched pair earns credit only when both sides pass together",()=>{
  const reports=fixture("coding");
  const [first,second]=reports.map(r=>r.tasks[0]);
  // The fixture's first strict failure is side B. Find A by pair ID, not adjacency.
  const b=first.cases[0];
  const a=second.cases.find(c=>c.pairId===b.pairId && c.id!==b.id);
  assert.equal(b.status,"invalid_output");
  Object.assign(a,{status:b.status,flags:[...b.flags]});
  Object.assign(second.summary,{strictPasses:31,pairsPassed:15});

  const run=combinePasses(stack,"coding",reports);
  assert.equal(verifyRun(run).valid,true);
  // A only, B only, then both. The other 15 pairs pass all three times.
  // Pairs: (15*3 + 1)/48 = 46/48. Strict cases: (30*3 + 4)/96 = 94/96.
  assert.equal(run.metrics.find(m=>m.id==="pair_success").value,95.833333);
  assert.equal(run.metrics.find(m=>m.id==="task_success").value,97.916667);
  assert.deepEqual(pairDiagnostics(run).passScores,[93.75,93.75,100]);

  const third=run.evidence.passes[2];
  third.rows=third.rows.filter(([id])=>id!==a.id);
  assert.equal(verifyRun(run).valid,false);
});
test("reject mismatched model, interrupted, reordered, incomplete or inconsistent reports",()=>{
  for(const edit of [r=>r.pop(),r=>r.reverse(),r=>r[1]=r[0],r=>r[1].model="other",
    r=>r[1].settings.maxTokensPerTurn++,r=>r[0].tasks[0].cases.reverse(),r=>r[1].tasks[0].summary.strictPasses--,
    r=>r[1].tasks[0].cases[0].status="api_error",r=>r[1].tasks[0].datasetSha256="a".repeat(64),
    r=>r[0].tasks[0].cases[0].pairId="foreign",r=>r[1].stopped="interrupted"]) {
    const reports=fixture();edit(reports);
    assert.throws(()=>combinePasses(stack,"coding",reports));
  }
});
test("retained rows, chronology, evidence and comparison identity are checked independently",()=>{
  const valid=combinePasses(stack,"coding",fixture());
  for(const edit of [r=>r.metrics[0].value++,r=>r.metrics[0].sampleSize*=3,r=>delete r.evidence,
    r=>r.evidence.passes[0].rows.pop(),r=>r.evidence.passes[0].rows[0][3]=-1,r=>r.evidence.passes.reverse(),
    r=>r.evidence.passes[0].rows[1][1]="miss",r=>r.evidence.passes[2].rows[0].push("extra"),
    r=>r.benchmark.constraints.passes=1,r=>r.benchmark.id="other",r=>r.stack.edges.pop()]) {
    const run=structuredClone(valid);edit(run);assert.equal(verifyRun(run).valid,false);
  }
});
test("ARC checks all three sets of ground-truth indices, keeps invalid choices and rejects failed transports",()=>{
  const run=combinePasses(stack,"arc-challenge",arcFixture());
  assert.equal(verifyRun(run).valid,true);
  assert.equal(run.metrics[0].sampleSize,64);
  assert.equal(run.metrics[0].value,98.4375);
  run.evidence.passes[1].rows[0][3]="Z";
  assert.equal(verifyRun(run).valid,false);
  for(const change of [x=>x.stack.name="different",x=>x.benchmark.constraints.offset++,
    x=>x.evidence.attempts[0][0]="timeout",x=>x.metrics[0].value=100]){
    const reports=arcFixture();change(reports[2]);
    assert.throws(()=>combinePasses(stack,"arc-challenge",reports));
  }
});

test("A newer timestamp or reordered passes alone cannot reproduce repeat-v1 observations",()=>{
  const reports=fixture();
  const a=combinePasses(stack,"coding",reports);
  const metric=metricIdentity(a.metrics[0]);
  function candidate(){
    reports.forEach((r,i)=>{r.startedAt=new Date(Date.UTC(2026,3,i+1)).toISOString()});
    const b=combinePasses(stack,"coding",reports);
    assert.equal(verifyRun(b).valid,true);
    return b;
  }
  assert.equal(verifyRun(a).valid,true);
  assert.throws(()=>compareReproduction(a,candidate(),metric,0),/retained observations/);
  reports.reverse();
  assert.throws(()=>compareReproduction(a,candidate(),metric,0),/retained observations/);
  for(const r of reports)r.tasks[0].cases[0].elapsedMs+=1;
  assert.doesNotThrow(()=>compareReproduction(a,candidate(),metric,0));
});

test("historical reports expose answer pairs without altering the signed metrics",()=>{
  const run=combinePasses(stack,"coding",fixture());
  const before=canonicalJSON(run);
  const d=pairDiagnostics(run);
  assert.deepEqual([d.strict,d.content,d.observations,d.completed],[47,48,48,96]);
  assert.deepEqual(d.passScores,[93.75,100,100]);
  assert.equal(canonicalJSON(run),before);
  run.evidence.passes[0].rows[0][2]=false;
  assert.throws(()=>pairDiagnostics(run),/consistent/);
});
