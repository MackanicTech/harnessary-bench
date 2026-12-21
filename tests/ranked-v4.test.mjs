import test from "node:test";
import assert from "node:assert/strict";
import {execFile} from "node:child_process";
import {createServer} from "node:http";
import {mkdtemp,readFile,writeFile,rm} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {promisify} from "node:util";
import {panel} from "../lib/ranked-v4/panel.mjs";
import manifest from "../registry/ranked-panel-v4-pilot.json" with {type:"json"};
import {panel as secondPanel} from "../lib/ranked-v4/r2/panel.mjs";
import secondManifest from "../registry/ranked-panel-v4-pilot-r2.json" with {type:"json"};
import {panel as thirdPanel} from "../lib/ranked-v4/r3/panel.mjs";
import thirdManifest from "../registry/ranked-panel-v4-pilot-r3.json" with {type:"json"};
import {panel as fourthPanel} from "../lib/ranked-v4/r4/panel.mjs";
import fourthManifest from "../registry/ranked-panel-v4-pilot-r4.json" with {type:"json"};

const python=process.env.PYTHON || (process.platform==="win32"?"python":"python3");
const runner=script=>(...args)=>promisify(execFile)(python,["-IB",script,...args],
  {windowsHide:true,timeout:45000});
const cli=runner("runner/ranked_panel_v4.py");
const folds=runner("runner/ranked_panel_v4_folds.py");
const secondCli=(...args)=>folds("--revision","2",...args);
const thirdCli=(...args)=>folds("--revision","3",...args);
const fourthCli=(...args)=>folds("--revision","4",...args);
const read=async path=>JSON.parse(await readFile(path,"utf8"));
async function scratch(t) {
  const dir=await mkdtemp(join(tmpdir(),"harnessary-v4-"));
  t.after(()=>rm(dir,{recursive:true,force:true}));
  return dir;
}
const index=i=>String(i+1).padStart(2,"0");

test("v4 freezes five balanced tasks and a stratified pilot before scoring",async()=>{
  const meta=JSON.parse((await cli("plan")).stdout);
  assert.deepEqual(meta,manifest);
  assert.equal(meta.full.requests,176);
  assert.equal(meta.full.cases,160);
  assert.equal(meta.full.warmups,10);
  assert.equal(meta.pilot.cases,40);
  assert.equal(meta.pilot.requests,44);
  for (const [k,v] of Object.entries(meta.full)) assert.ok(v<=meta.previous[k],k);
  const {tasks}=panel();
  assert.equal(new Set(tasks.map(t=>t.id)).size,5);
  for (const t of tasks) {
    const sample=t.cases.filter(c=>t.pilot.includes(c.pairId));
    assert.equal(sample.length,8);
    assert.equal(new Set(sample.map(c=>c.scenario)).size,4);
    for (const family of Object.values(Object.groupBy(sample,c=>c.scenario))) {
      assert.equal(family.length,2);
      assert.equal(family[0].pairId,family[1].pairId);
    }
  }
});

test("v4 R1 fits the pinned v3 workload over loopback",t=>checkLoopback(t,cli,panel,manifest));
test("v4 R2 fits the pinned v3 workload over loopback",t=>checkLoopback(t,secondCli,secondPanel,secondManifest));
test("v4 R3 fits the pinned v3 workload over loopback",t=>checkLoopback(t,thirdCli,thirdPanel,thirdManifest));
test("v4 R4 fits the pinned v3 workload over loopback",t=>checkLoopback(t,fourthCli,fourthPanel,fourthManifest));

test("each R3 export and transcript selects exactly its pinned pairs",t=>checkFolds(t,thirdCli,thirdPanel,thirdManifest));
test("each R4 export and transcript selects exactly its pinned pairs",t=>checkFolds(t,fourthCli,fourthPanel,fourthManifest));

async function checkFolds(t,cli,panel,manifest) {
  const dir=await scratch(t);
  const {tasks}=panel();
  const seen=new Set();
  for (let fold=1;fold<=4;fold++) {
    const flags=["--fold",String(fold)];
    const blind=join(dir,"blind-"+fold);
    const responses=join(dir,fold+"-responses.json");
    const report=join(dir,fold+"-result.json");
    await cli("prompts",...flags,"--output",blind);
    const pairs=tasks.flatMap(task=>task.cases.filter(c=>task.samples[fold-1].includes(c.pairId))
      .map(c=>({task,c})));
    const replies={};
    for (const [i,{task,c}] of pairs.entries()) {
      const text=await readFile(join(blind,index(i)+".txt"),"utf8");
      assert.equal(text,task.instructions+"\n\n"+c.input);
      assert.ok(!seen.has(c.id));
      seen.add(c.id);
      replies[index(i)]=[...(c.steps??[]).map(s=>JSON.stringify(s.call)),JSON.stringify(c.answer)];
    }
    // One wrong decision must cost exactly one of the 20 pairs.
    replies["01"]=["{}"];
    await writeFile(responses,JSON.stringify(replies));
    await cli("grade",...flags,"--responses",responses,"--model","fixture","--output",report);
    const result=await read(report);
    assert.equal(result.fold,fold);
    assert.deepEqual(result.protocol,manifest);
    assert.deepEqual(result.rows.map(r=>r.case),pairs.map(({c})=>c.id));
    assert.equal(result.scores.cases,39);
    assert.equal(result.scores.strict,95);
    assert.equal(result.scores.requests,44);
  }
  assert.equal(seen.size,160);
}

async function checkLoopback(t,cli,panel,manifest) {
  const dir=await scratch(t);
  const {tasks}=panel();
  const queue=[];
  for (const task of tasks) {
    for (let i=0;i<2;i++) queue.push({messages:[{role:"user",content:"Reply with OK."}],answer:"OK",warmup:true});
    for (const c of task.cases) {
      const history=[{role:"user",content:task.instructions+"\n\n"+c.input}];
      for (const {call,result} of c.steps??[]) {
        const answer=JSON.stringify(call);
        queue.push({messages:[...history],answer});
        history.push({role:"assistant",content:answer},{role:"user",content:JSON.stringify(result)});
      }
      queue.push({messages:history,answer:JSON.stringify(c.answer)});
    }
  }
  let bytes=0,requests=0,warmups=0,error;
  const server=createServer(async(req,res)=>{
    try {
      assert.equal(req.url,"/v1/chat/completions");
      let body="";
      req.setEncoding("utf8");
      for await (const chunk of req) body+=chunk;
      const expected=queue.shift();
      assert.deepEqual(JSON.parse(body),{model:"local-fixture",messages:expected.messages,temperature:0,max_tokens:8192});
      if (expected.warmup) warmups++;
      else {bytes+=Buffer.byteLength(body); requests++;}
      res.end(JSON.stringify({choices:[{finish_reason:"stop",message:{content:expected.answer}}]}));
    } catch(e) {
      error=e;
      res.writeHead(503);
      res.end();
    }
  });
  await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
  t.after(()=>server.close());
  const file=join(dir,"pass.json");
  try {
    await cli("run","--model","local-fixture","--port",String(server.address().port),"--output",file);
  } catch(e) {throw error??e;}
  const report=await read(file);
  assert.equal(queue.length,0);
  assert.equal(warmups,10);
  assert.equal(requests,manifest.full.requests);
  assert.equal(bytes,manifest.full.bodyBytes);
  assert.equal(report.scores.strict,100);
  assert.equal(report.scores.cases,160);
  assert.equal(report.source,"loopback");
  assert.deepEqual(report.protocol,manifest);
  assert.ok(report.rows.every(r=>r.ms>=0 && !("answer" in r) && !("input" in r)));
}

test("a miss costs the pair, a failed lookup ends the case, and a missing reply invalidates a run",async t=>{
  const dir=await scratch(t);
  const cases=panel().tasks.flatMap(t=>t.cases.filter(c=>t.pilot.includes(c.pairId)).map(c=>({t,c})));
  const data=Object.fromEntries(cases.map(({c},i)=>[index(i),
    [...(c.steps??[]).map(s=>JSON.stringify(s.call)),JSON.stringify(c.answer)]]));
  const blind=join(dir,"prompts");
  await cli("prompts","--pilot","--output",blind);
  for (const [i,{t,c}] of cases.entries()) {
    const text=await readFile(join(blind,index(i)+".txt"),"utf8");
    assert.equal(text,t.instructions+"\n\n"+c.input);
  }
  const file=join(dir,"responses.json"), out=join(dir,"out.json");
  const grade=async()=>{
    await writeFile(file,JSON.stringify(data));
    await cli("grade","--pilot","--model","fixture","--responses",file,"--output",out);
  };
  const lookup=index(cases.findIndex(({c})=>c.steps?.length));
  const saved=data[lookup];
  data[lookup]=[saved[0]];
  await assert.rejects(grade,/Missing turn/);
  data[lookup]=["{}",saved[1]];
  await assert.rejects(grade,/Unexpected extra turn/);
  data[lookup]=["{}"];
  data["01"]=['{"edits":"AAAAA","edits":"BBBBB"}'];
  await grade();
  const report=await read(out);
  assert.equal(report.source,"transcript");
  assert.equal(report.scores.cases,38);
  assert.equal(report.scores.strict,90);
  assert.equal(report.scores.requests,43);
  assert.equal(report.rows[Number(lookup)-1].status,"wrong_action");
  assert.equal(report.rows[0].status,"invalid_output");
  assert.ok(report.rows.every(r=>!("ms" in r)));
  await assert.rejects(grade,/new output path/);
});
