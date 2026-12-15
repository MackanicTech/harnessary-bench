import {compareReproduction,metricIdentity} from "../lib/reproduction.mjs";
import test from "node:test";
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
import registry from "../registry/ranked-v2.json" with {type:"json"};

const stack=structuredClone(demoRuns()[0].run.stack);
stack.components.find(c=>c.id==="model").config.apiModel="fixture";
const values=run=>Object.fromEntries(run.metrics.map(m=>[m.id,m.value]));
const dates=[1,2,3].map(day=>new Date(Date.UTC(2026,0,day)).toISOString());

function fixtures({test,promptSha256,datasetSha256}) {
  const settings={mode:"loopback",temperature:0,maxTokensPerTurn:8192,reasoningLimit:null};
  return dates.map(startedAt=>({
    format:"harnessary-ranked-v2",task:test.id,model:"fixture",startedAt,
    source:{settings,promptSha256,datasetSha256,scorerSha256:registry.scorerSha256},
    rows:test.cases.map(c=>[c.id,"passed",true,100,c.answer?.route??null,null])
  }));
}

test("all ranked tasks retain the strict pair score and reject changes to identity, flags or case coverage",()=>{
  for (const item of registry.tasks) {
    const reports=fixtures(item), task=item.test.id;
    const run=combinePasses(stack,task,reports);
    assert.equal(verifyRun(run).valid,true);
    assert.equal(values(run).pair_success,100);
    assert.equal(values(run).content_pair_success,100);
    if (task.startsWith("dispatch-")) assert.equal(values(run).route_credit,100);
    for(const change of [r=>r.rows.pop(),r=>r.rows.reverse(),r=>r.rows[1][2]=false,
      r=>r.rows[0][4]="PRIVATE_TEXT",r=>r.source.datasetSha256="wrong",
      r=>r.source.settings.reasoningLimit=6144,r=>r.rows[0].push("extra")]) {
      const bad=structuredClone(reports);
      change(bad[1]);
      assert.throws(()=>combinePasses(stack,task,bad));
    }
    run.metrics[0].value=1;
    assert.equal(verifyRun(run).valid,false);
  }
});

test("a feasible lower scoring route earns partial credit without changing exact grades",()=>{
  const item=registry.tasks[0], reports=fixtures(item);
  const cases=item.test.cases;
  const index=cases.findIndex(c=>cases.some(b=>c.pairId===b.pairId &&
    b.answer.points>0 && b.answer.points<c.answer.points));
  const best=cases[index], other=cases.find(c=>c.pairId===best.pairId && c!==best);
  for(const report of reports) report.rows[index]=[best.id,"miss",false,100,other.answer.route,null];
  const m=values(combinePasses(stack,item.test.id,reports));
  assert.equal(m.feasible_route,100);
  assert.equal(m.optimal_route,31/32*100);
  assert.equal(m.task_success,m.optimal_route);
  assert.ok(m.route_credit>m.optimal_route && m.route_credit<100);
});

test("real CLI with loopback fixtures separates fenced, capped and malformed replies and checks metered limits", async t=>{
  const dir=await mkdtemp(join(tmpdir(),"ranked-"));
  t.after(()=>rm(dir,{force:true,recursive:true}));
  const {test:task}=registry.tasks[0];
  let count=0, reasoning=6100;
  const server=createServer(async(req,res)=>{
    let body="";
    for await(const data of req) body+=data;
    const q=JSON.parse(body);
    assert.equal(q.max_tokens,8192);
    assert.equal(q.temperature,0);
    const index=(count++%34)-2;
    let content=index<0 ? "OK" : JSON.stringify(task.cases[index].answer);
    if(index===0) content="```json\n"+content+"\n```";
    if(index===2) content="PRIVATE_TEXT";
    res.end(JSON.stringify({choices:[{finish_reason:index===1?"length":"stop",message:{content}}],
      usage:{completion_tokens:6500,completion_tokens_details:{reasoning_tokens:reasoning}}}));
  });
  await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
  t.after(()=>server.close());
  async function collect(i) {
    const path=join(dir,i+".json");
    await promisify(execFile)(process.env.PYTHON || (process.platform==="win32"?"python":"python3"),
      ["runner/harnessary.py","ranked","run",task.id,"--port",String(server.address().port),
        "--model","fixture","--reasoning","capped","--output",path],{timeout:30000});
    return JSON.parse(await readFile(path,"utf8"));
  }
  const reports=[];
  for(const i of [1,2,3]) reports.push(await collect(i));
  assert.equal(count,102);
  assert.ok(!JSON.stringify(reports).includes("PRIVATE_TEXT"));
  const run=combinePasses(stack,task.id,reports);
  assert.ok(verifyRun(run).valid);
  const m=values(run);
  assert.equal(m.answer_accuracy,30/32*100);
  assert.equal(m.task_success,29/32*100);
  assert.equal(m.format_compliance,29/32*100);
  assert.equal(m.completion_rate,31/32*100);
  assert.equal(m.length_limit_rate,100/32);
  reasoning=6145;
  await assert.rejects(collect(4),/Capped runs/);
  reasoning=undefined;
  await assert.rejects(collect(5),/Capped runs/);
});

test("A newer timestamp or reordered passes alone cannot reproduce repeat-v2 observations",()=>{
  const reports=fixtures(registry.tasks.find(i=>i.test.id==="coding"));
  reports.forEach((r,i)=>{r.rows[0][3]+=i});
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
  for(const r of reports)r.rows[0][3]+=1;
  assert.doesNotThrow(()=>compareReproduction(a,candidate(),metric,0));
});
