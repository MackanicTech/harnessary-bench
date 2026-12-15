import test from "node:test";
import {compareReproduction,metricIdentity} from "../lib/reproduction.mjs";
import assert from "node:assert/strict";
import {execFile} from "node:child_process";
import {promisify} from "node:util";
import {createServer} from "node:http";
import {mkdtemp,readFile,rm} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {demoRuns} from "../lib/core.mjs";
import {combinePasses} from "../lib/repeat-evidence.mjs";
import {verifyRun} from "../lib/verification.mjs";
import {rankedDefinition} from "../lib/ranked.mjs";

const stack=structuredClone(demoRuns()[0].run.stack);
stack.components.find(c=>c.id==="model").config.apiModel="fixture";
const task="dispatch-hard";
const {source,cases}=rankedDefinition(task,null,"3");
const scores=run=>Object.fromEntries(run.metrics.map(m=>[m.id,m.value]));
const totals=a=>[true,a.points,a.cost,a.finish];

function fixture() {
  return [1,2,3].map(day=>({
    format:"harnessary-ranked-v3",model:"fixture",task,source:structuredClone(source),
    startedAt:new Date(Date.UTC(2026,0,day)).toISOString(),
    rows:cases.map(c=>[c.id,"passed",true,100,c.answer.route,12305,totals(c.answer)])
  }));
}

test("v3 uses an isolated hard planning budget and binds every answer to its replay",()=>{
  const run=combinePasses(stack,task,fixture());
  assert.equal(run.benchmark.version,"3");
  assert.equal(source.settings.maxTokensPerTurn,16384);
  assert.equal(rankedDefinition(task,null).source.settings.maxTokensPerTurn,8192);
  assert.throws(()=>rankedDefinition("dispatch-medium",null,"3"));
  assert.throws(()=>rankedDefinition(task,6144,"3"));
  assert.equal(scores(run).pair_success,100);
  assert.equal(scores(run).route_deadline_miss_rate,0);
  assert.equal(scores(run).route_total_error_rate,0);
  assert.ok(verifyRun(run).valid);
  const index=cases.findIndex(c=>c.answer.route);
  for (const edit of [r=>r.format="harnessary-ranked-v2",r=>r.task="dispatch-medium",
    r=>r.source.settings.maxTokensPerTurn=8192,r=>r.rows[0].pop(),r=>r.rows[0][5]=16385,
    r=>r.rows[index][6][1]++,r=>r.rows[index][6][2]="text",r=>r.rows[index][6][0]=false,
    r=>r.rows[index][6].push(1),r=>r.rows[index][6][3]=1000001]){
    const reports=fixture();
    edit(reports[1]);
    assert.throws(()=>combinePasses(stack,task,reports));
  }
  run.metrics.find(m=>m.id==="route_deadline_miss_rate").value=2;
  assert.equal(verifyRun(run).valid,false);
});

test("a late visit can have accurate totals. One wrong total need not cost feasibility",()=>{
  const reports=fixture();
  const i=cases.findIndex(c=>c.id==="dispatch-hard-A6SPUGCDA7");
  for(const report of reports) {
    const a=report.rows[i];
    a.splice(1,6,"miss",false,20,"XLZVNR",null,[true,30,50,54]);
    const b=report.rows.find((r,j)=>i!==j&&r[4]);
    b[1]="miss"; b[2]=false; b[6][2]++;
  }
  const m=scores(combinePasses(stack,task,reports));
  assert.equal(m.task_success,30/32*100);
  assert.equal(m.feasible_route,31/32*100);
  assert.equal(m.route_total_error_rate,100/32);
  assert.equal(m.route_deadline_miss_rate,100/32);
  assert.equal(m.route_window_miss_rate,100/32);
  assert.equal(m.route_cutoff_miss_rate,0);
});

test("hard CLI uses the full cap on warmups and attempts, exporting only bounded fields",async t=>{
  const dir=await mkdtemp(join(tmpdir(),"hard-planning-"));
  t.after(()=>rm(dir,{force:true,recursive:true}));
  let count=0, reasoning=12288;
  const server=createServer(async(req,res)=>{
    let body="";
    for await(const data of req) body+=data;
    const q=JSON.parse(body);
    assert.equal(q.max_tokens,16384);
    assert.equal(q.temperature,0);
    const i=count++%34-2;
    const answer=i<0?{}:{...cases[i].answer};
    if(i===0) answer.cost="PRIVATE_TEXT";
    if(i===1) answer.route="PRIVATE_TEXT";
    if(i===2) answer.extra="PRIVATE_TEXT";
    res.end(JSON.stringify({choices:[{finish_reason:"stop",message:{content:JSON.stringify(answer)}}],
      usage:{completion_tokens:14000,completion_tokens_details:{reasoning_tokens:reasoning}}}));
  });
  await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
  t.after(()=>server.close());
  async function collect(n){
    const path=join(dir,n+".json");
    await promisify(execFile)(process.env.PYTHON || (process.platform==="win32"?"python":"python3"),
      [process.env.HARNESSARY_KIT || "runner/harnessary.py","ranked","run",task,"--port",String(server.address().port),
        "--model","fixture","--reasoning","capped","--output",path],{timeout:30000});
    return JSON.parse(await readFile(path,"utf8"));
  }
  const reports=[];
  for(const n of [1,2,3]) reports.push(await collect(n));
  assert.equal(count,102);
  assert.ok(!JSON.stringify(reports).includes("PRIVATE_TEXT"));
  const run=combinePasses(stack,task,reports);
  assert.equal(run.benchmark.constraints.source.settings.reasoningLimit,12288);
  assert.equal(scores(run).task_success,29/32*100);
  assert.equal(scores(run).route_total_error_rate,100/32);
  assert.equal(scores(run).route_unusable_rate,100/32);
  assert.ok(verifyRun(run).valid);
  reasoning++;
  await assert.rejects(collect(4),/Capped runs/);
});

test("v3 reproduction requires distinct observations even across reordered passes",()=>{
  const reports=fixture();
  reports.forEach((r,i)=>{r.rows[0][3]+=i});
  const a=combinePasses(stack,task,reports);
  const metric=metricIdentity(a.metrics[0]);
  function later(){
    reports.forEach((r,i)=>{r.startedAt=new Date(Date.UTC(2026,3,i+1)).toISOString()});
    const b=combinePasses(stack,task,reports);
    assert.ok(verifyRun(b).valid);
    return b;
  }
  assert.throws(()=>compareReproduction(a,later(),metric,0),/retained observations/);
  reports.reverse();
  assert.throws(()=>compareReproduction(a,later(),metric,0),/retained observations/);
  for(const r of reports)r.rows[0][3]+=1;
  assert.doesNotThrow(()=>compareReproduction(a,later(),metric,0));
});
