import test from "node:test";
import assert from "node:assert/strict";
import {execFile} from "node:child_process";
import {promisify} from "node:util";
import {createServer} from "node:http";
import {readFile,writeFile,mkdtemp,rm} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {demoRuns} from "../lib/core.mjs";
import {verifyRun} from "../lib/verification.mjs";
import {inspectStack,makePlan,restorePlan} from "../lib/ranked-comparison.mjs";
import {pairDiagnostics} from "../lib/repeat-evidence.mjs";
import registry from "../registry/ranked-v2.json" with {type:"json"};

function profile(id){
  const stack=structuredClone(demoRuns()[0].run.stack);
  stack.components.find(c=>c.id==="model").config.apiModel=id;
  Object.assign(stack.components.find(c=>c.kind==="engine").config,{contextTokensPerSlot:32768,placement:"cpu"});
  return {stack,model:id};
}
const profiles=()=>({A:profile("first"),B:profile("second")});
test("preflight rejects incompatible stacks before measuring",()=>{
  for(const edit of [
    s=>s.execution="undisclosed",s=>s.hosts=[],s=>s.hosts[0].ramMiB=-1,
    s=>s.components.find(c=>c.id==="model").config.apiModel="other",
    s=>s.components.push({...s.components[0],id:"ranked-v3"}),
    s=>s.components.find(c=>c.kind==="engine").config.contextTokensPerSlot=0,
    s=>s.edges.push({from:"missing",to:"model",relation:"serves"}),
  ]){
    const p=profiles();edit(p.A.stack);
    assert.ok(inspectStack(p.A.stack,"first").blockers.length);
    assert.throws(()=>makePlan("overall",p));
  }
  const p=profiles();
  p.A.stack.hosts[0].ramMiB=100;
  assert.throws(()=>makePlan("coding",p),/same host/);
  const same=profiles();
  same.B=structuredClone(same.A);
  same.B.stack.name="Just a new label";
  assert.throws(()=>makePlan("overall",same),/distinct/);
  const q=profiles();
  assert.throws(()=>makePlan("coding",q,"server","unified"),/placement/);
  const e=q.A.stack.components.find(c=>c.kind==="engine");
  e.config.contextTokensPerSlot=8192;
  assert.throws(()=>makePlan("coding",q),/prompt/);
  delete e.config.contextTokensPerSlot;
  assert.throws(()=>makePlan("coding",q,"server","ram"),/context/);
  assert.ok(inspectStack(q.A.stack,"first").advice.some(x=>x.includes("per-slot")));
});

test("overall uses five ranked tasks, pins the budget, and rotates six loads",()=>{
  const result=makePlan("overall",profiles(),"capped","ram");
  const {plan}=restorePlan(result);
  assert.equal(plan.steps.length,30);
  assert.deepEqual(plan.steps.filter(x=>x.task==="coding").map(x=>x.side+x.round),["A1","B1","B2","A2","A3","B3"]);
  assert.ok(plan.tasks.every(x=>x.version==="2"&&x.source.settings.reasoningLimit===6144));
  assert.ok(plan.tasks.some(x=>x.id==="dispatch-medium"));
  plan.profiles.A.stack.name="new";
  assert.throws(()=>restorePlan(result),/changed/);
  const hard=makePlan("dispatch-hard",profiles(),"capped").plan.tasks[0];
  assert.equal(hard.version,"3");
  assert.equal(hard.source.settings.reasoningLimit,12288);
});

test("guided comparison runs one fresh load at a time and refuses an incomplete or changed pass",async t=>{
  const dir=await mkdtemp(join(tmpdir(),"bench-compare-")),folder=join(dir,"pair");
  t.after(()=>rm(dir,{force:true,recursive:true}));
  const cli=(...args)=>promisify(execFile)(process.execPath,["bin/harnessary-compare.mjs",...args],{timeout:30000});
  const {A,B}=profiles();
  await writeFile(join(dir,"a.json"),JSON.stringify(A.stack));
  await writeFile(join(dir,"b.json"),JSON.stringify(B.stack));
  const check=await cli("check",join(dir,"a.json"),"first");
  assert.match(check.stdout,/passed/);
  const init=await cli("init",folder,"coding",join(dir,"a.json"),"first",join(dir,"b.json"),"second");
  assert.match(init.stdout,/192 cases/);
  await assert.rejects(cli("finish",folder),/Missing 6 reports/);
  const cases=registry.tasks.find(t=>t.test.id==="coding").test.cases;
  let calls=0;
  const server=createServer(async(req,res)=>{
    let data="";
    for await (const chunk of req)data+=chunk;
    const request=JSON.parse(data),i=calls++%34-2;
    let content=i<0?"OK":JSON.stringify(cases[i].answer);
    if(i===0&&request.model==="second")content="```json\n"+content+"\n```";
    res.end(JSON.stringify({choices:[{finish_reason:"stop",message:{content}}]}));
  });
  await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
  t.after(()=>server.close());
  const next=side=>cli("next",folder,"--loaded",side,"--port",String(server.address().port));
  await assert.rejects(next("B"),/Expected loaded setup A/);
  for(const side of "ABBAAB"){
    const before=calls;
    await next(side);
    assert.equal(calls,before+34);
  }
  assert.equal(calls,204);
  await assert.rejects(next("A"),/already exist/);
  assert.match((await cli("status",folder)).stdout,/6\/6/);
  await cli("finish",folder);
  await cli("finish",folder);
  const b=JSON.parse(await readFile(join(folder,"combined","B-coding.json")));
  assert.ok(verifyRun(b).valid);
  const diag=pairDiagnostics(b);
  assert.equal(diag.strict,45);
  assert.equal(diag.content,48);
  assert.equal(diag.scenarios.reduce((n,s)=>n+s.observations,0),48);
  const path=join(folder,"A-1-coding.json");
  const broken=JSON.parse(await readFile(path));
  broken.source.settings.maxTokensPerTurn=6000;
  await writeFile(path,JSON.stringify(broken));
  await assert.rejects(cli("finish",folder),/differs from/);
  assert.equal(calls,204);
});
