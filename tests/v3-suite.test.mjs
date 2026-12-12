import test from "node:test";
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {execFile} from "node:child_process";
import {promisify} from "node:util";
import {mkdtemp,writeFile,readFile,rm} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {createServer} from "node:http";
import {fieldLibrary,selectField,fieldDownload,promptRows} from "../lib/challenges-v3/index.mjs";
import {parseReport,compareReports} from "../lib/challenges-v3/read-report.mjs";
import {benchmarkCatalog} from "../lib/benchmark-suite.mjs";

const python=process.platform==="win32"?"python":"python3";
const suite=(depth,variant)=>fieldLibrary.map(t=>selectField(t.id,depth,variant));
const gold=tests=>tests.flatMap(t=>t.cases.map(({id,answer})=>({id,answer:structuredClone(answer)})));
const groups=(set)=>Object.values(Object.groupBy(set.cases,c=>c.pairId));

test("the packaged reference registry and scorer match the generation sources",async()=>{
 await promisify(execFile)(process.execPath,["scripts/build-paired.mjs","--check"],{
  cwd:new URL("../",import.meta.url),windowsHide:true,
 });
});

test("v3 draws nested, balanced samples with opaque case IDs and changed answers",()=>{
 assert.equal(fieldLibrary.length,5);
 for(const {id,upstreamId} of fieldLibrary){
  assert.ok(benchmarkCatalog.benchmarks.some(b=>b.id===upstreamId));
  for(const variant of ["reference","bebada11","abcdef12"]){
   let previous=[];
   for(const [depth,count] of [["quick",8],["standard",32],["extended",96]]){
    const set=selectField(id,depth,variant);
    assert.equal(set.cases.length,count);
    const lookup=new Map(set.cases.map(c=>[c.id,c]));
    assert.equal(lookup.size,count);
    for(const c of previous)assert.deepEqual(c,lookup.get(c.id));
    previous=set.cases;
    const strata=Object.values(Object.groupBy(set.cases,c=>c.scenario));
    assert.equal(strata.length,4);
    assert.ok(strata.every(s=>s.length===count/4));
    for(const group of groups(set)){
     assert.equal(group.length,2);
     const [a,b]=group;
     assert.notDeepEqual(a.answer,b.answer);
     assert.equal(a.scenario,b.scenario);
     if(id==="inventory"){
      assert.equal(a.answer.arguments.sku,b.answer.arguments.sku);
      assert.notEqual(a.answer.name,b.answer.name);
     }
     if(id==="reschedule"){
      assert.equal(a.input,b.input);
      assert.notEqual(a.answer.final.outcome,b.answer.final.outcome);
     }else assert.notEqual(a.input,b.input);
    }
    const prompts=promptRows(set).trim().split("\n").map(line=>JSON.parse(line));
    assert.equal(prompts.length,count);
    for(const row of prompts){
     assert.ok(Object.keys(row).every(k=>["id","instructions","input","tools"].includes(k)));
     assert.equal(row.input,lookup.get(row.id).input);
    }
   }
  }
  assert.deepEqual(selectField(id),selectField(id,"quick","reference"));
  assert.notDeepEqual(selectField(id).cases,selectField(id,"quick","00000000").cases);
 }
 assert.throws(()=>selectField("unknown"));
 assert.throws(()=>selectField("coding","unknown"));
 assert.throws(()=>selectField("coding","quick","1234"));
 assert.throws(()=>fieldDownload([]));
 assert.throws(()=>fieldDownload([selectField("dispatch"),selectField("dispatch")]));
 assert.throws(()=>fieldDownload([selectField("inventory"),selectField("dispatch","standard")]));
 assert.throws(()=>fieldDownload([selectField("inventory"),selectField("dispatch","quick","01234567")]));
});

test("an independent reader recovers the credit, abstention and citations from the rendered notices",()=>{
 for(const variant of ["reference","33dd44ee","66778899","12345678","aa11bb22"]){
  const set=selectField("evidence","extended",variant);
  const counts={};
  for(const {input,answer} of set.cases){
   const [question,...rows]=input.split("\n");
   const [,hub,reason,day]=/^What credit applies at (.+) for (.+) on day (\d+)\?$/.exec(question);
   const notices=rows.map(r=>r.split(" | ")).filter(([,approval,range])=>{
    const [start,end]=range.split("–").map(Number);
    return approval==="approved"&&start<=Number(day)&&Number(day)<=end;
   }).map(([id,,range,type,x,y,cents])=>({id,start:Number(range.split("–")[0]),type,x,y,cents:Number(cents)}))
     .sort((a,b)=>b.start-a.start);
   const directory=notices.find(r=>r.type==="directory"&&r.x===hub);
   const matches=notices.filter(r=>r.type==="credit"&&r.x===directory.y&&r.y===reason);
   const latest=matches.filter(r=>r.start===matches[0].start);
   const status=latest.length===0?"missing":new Set(latest.map(r=>r.cents)).size===1?"supported":"conflict";
   counts[status]=(counts[status]||0)+1;
   assert.deepEqual(answer,{directory:directory.id,status,cents:status==="supported"?latest[0].cents:null,
    sources:latest.map(r=>r.id).sort()});
  }
  assert.deepEqual(counts,{supported:72,missing:12,conflict:12});
  for(const [a,b] of groups(set)){
   const lines=b.input.split("\n");
   assert.equal(a.input.split("\n").filter((line,i)=>line!==lines[i]).length,1);
  }
 }
});

async function evaluate(t,tests,{answers,args=[],exit=0}={}){
 const cwd=await mkdtemp(join(tmpdir(),"harnessary-v3-"));
 t.after(()=>rm(cwd,{recursive:true,force:true}));
 await writeFile(join(cwd,"run.py"),fieldDownload(tests));
 const flags=["run.py","--report","out.json",...args];
 if(answers){
  await writeFile(join(cwd,"answers.jsonl"),answers.map(r=>JSON.stringify(r)).join("\n"));
  flags.push("--answers","answers.jsonl");
 }
 const command=promisify(execFile)(python,flags,{cwd,timeout:30000,windowsHide:true});
 if(exit===0)await command;
 else await assert.rejects(command,err=>err.code===exit);
 if(exit===2)return;
 const text=await readFile(join(cwd,"out.json"),"utf8");
 return {report:JSON.parse(text),parsed:parseReport(text),text};
}

test("all 480 answers pass using the standalone download, with per-task prompt hashes",async t=>{
 const sets=suite("extended");
 const {report,parsed}=await evaluate(t,sets,{answers:gold(sets)});
 assert.equal(parsed.tasks.length,5);
 for(const [i,task] of report.tasks.entries()){
  assert.equal(task.summary.strictPasses,96);
  assert.equal(task.summary.pairsPassed,48);
  assert.equal(task.summary.accuracy,1);
  assert.equal(task.summary.elapsedMs,null);
  assert.equal(task.promptSha256,createHash("sha256").update(promptRows(sets[i])).digest("hex"));
 }
 const separate=await evaluate(t,sets[0],{answers:gold([sets[0]]),args:["--label","route only"]});
 assert.equal(separate.parsed.label,"route only");
 assert.equal(compareReports(parsed,separate.parsed)[0].ties,96);
 const fresh=selectField("dispatch","extended","abcd9999");
 const other=await evaluate(t,fresh,{answers:gold([fresh])});
 assert.match(compareReports(parsed,other.parsed)[0].reason,/protocol/);
});

test("strict grading separates content from format and retains unscored rows",async t=>{
 const task=selectField("coding"),rows=gold([task]);
 const fence=String.fromCharCode(96).repeat(3);
 rows[0].answer=fence+"json\n"+JSON.stringify(rows[0].answer)+"\n"+fence;
 rows[1].answer="Explanation\n"+JSON.stringify(rows[1].answer);
 rows[2].answer=JSON.stringify(rows[2].answer).replace("{",'{"patch":"other",');
 rows[3].answer.extra=1;
 rows[4].answer.output=[true];
 rows.pop();
 const {report:{tasks:[result]}}=await evaluate(t,task,{answers:rows,exit:1});
 assert.deepEqual(result.cases.map(c=>c.status),["invalid_output","invalid_output","invalid_output","miss","miss","passed","passed","missing"]);
 assert.equal(result.summary.answersCorrect,3);
 assert.equal(result.summary.scored,7);
 assert.equal(result.summary.accuracy,null);
 assert.deepEqual(result.cases[0].flags,["markdown_fence"]);
 await evaluate(t,task,{answers:rows,args:["--repeats","2"],exit:2});
 const booking=selectField("reschedule"),saved=gold([booking]);
 saved[0].answer.final=fence+"json\n"+JSON.stringify(saved[0].answer.final)+"\n"+fence;
 const agent=await evaluate(t,booking,{answers:saved});
 assert.equal(agent.parsed.tasks[0].passed,7);
 assert.equal(agent.parsed.tasks[0].correct,8);
 assert.equal(agent.parsed.tasks[0].issues.get("markdown_fence"),1);
});

async function endpoint(t,respond){
 const errors=[];
 const server=createServer(async(request,response)=>{
  try{
   if(request.method==="GET"){
    assert.equal(request.url,"/v1/models");
    return response.end(JSON.stringify({data:[{id:"local"}]}));
   }
   assert.equal(request.url,"/v1/chat/completions");
   const parts=[];
   for await(const chunk of request)parts.push(chunk);
   const body=JSON.parse(Buffer.concat(parts).toString());
   assert.equal(body.model,"local");
   assert.equal(body.temperature,0);
   assert.ok(Object.keys(body).every(k=>["messages","model","max_tokens","temperature","tools"].includes(k)));
   const item=respond(body);
   if(!item){response.writeHead(503);return response.end("server error text");}
   response.end(JSON.stringify({choices:[item],usage:{prompt_tokens:100,completion_tokens:50,
    completion_tokens_details:{reasoning_tokens:10}}}));
  }catch(error){
   errors.push(error);
   response.writeHead(500);
   response.end();
  }
 });
 await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
 t.after(()=>{server.close();assert.deepEqual(errors,[])});
 return ["--port",String(server.address().port)];
}

function tool(action){
 return {finish_reason:"tool_calls",message:{content:null,tool_calls:[
  {type:"function",id:"xyz",function:{name:action.name,arguments:JSON.stringify(action.arguments)}}]}};
}
const reply=(text,finish_reason="stop")=>({finish_reason,message:{content:text}});

test("chat protocol transmits only public inputs, runs all simulated turns, and keeps responses local",async t=>{
 const sets=suite("quick"),queue=sets.flatMap(s=>s.cases.map(c=>({s,c})));
 let current;
 const args=await endpoint(t,({messages,tools,max_tokens})=>{
  if(messages.length===1)current=queue.shift();
  const {s,c}=current;
  assert.deepEqual(messages[0],{role:"user",content:s.instructions+"\n\n"+c.input});
  assert.deepEqual(tools,s.tools);
  assert.equal(max_tokens,4096);
  if(s.id==="inventory")return tool(c.answer);
  if(s.id==="reschedule"){
   const index=(messages.length-1)/2;
   if(index){
    assert.equal(messages.at(-1).role,"tool");
    assert.deepEqual(JSON.parse(messages.at(-1).content),c.observations[index-1]);
   }
   if(c.answer.calls[index])return tool(c.answer.calls[index]);
   return reply(JSON.stringify(c.answer.final));
  }
  return reply(JSON.stringify(c.answer));
 });
 const {parsed,text,report}=await evaluate(t,sets,{args});
 assert.equal(queue.length,0);
 assert.equal(parsed.model,"local");
 for(const task of parsed.tasks)assert.equal(task.passed,8);
 for(const task of report.tasks)for(const c of task.cases){
  assert.equal(c.requests,c.usage.length);
  assert.equal(c.usage[0].reasoningTokens,10);
  assert.ok(c.elapsedMs>=0);
 }
 assert.equal(parsed.tasks[2].categories.get("hold").passed,4);
 assert.equal(parsed.tasks[2].categories.get("move").passed,4);
 assert.ok(!text.includes("tool_calls")&&!text.includes("Customer ")&&!text.includes("receipt"));
});

test("bad actions, missing native calls and truncated turns do not earn credit",async t=>{
 const tests=[selectField("reschedule"),selectField("inventory"),selectField("evidence")];
 const args=await endpoint(t,({tools,max_tokens})=>{
  assert.equal(max_tokens,100);
  if(tools?.length===5)return tool({name:"cancel_original",arguments:{}});
  if(tools)return reply("private raw message");
  return reply(JSON.stringify(tests[2].cases[0].answer),"length");
 });
 const {parsed,text}=await evaluate(t,tests,{args:[...args,"--repeats","2","--max-tokens","100"]});
 assert.equal(parsed.tasks[0].issues.get("premature_cancellation"),16);
 assert.equal(parsed.tasks[1].issues.get("missing_tool_call"),16);
 assert.equal(parsed.tasks[2].counts.get("length_limit"),16);
 assert.ok(parsed.tasks.every(task=>!task.correct&&task.consistency.never===8));
 assert.ok(!text.includes("private raw message"));
});

test("three server errors end work and preserve incomplete coverage across tasks and repeats",async t=>{
 const tasks=suite("quick");
 const errors=[reply(JSON.stringify(tasks[0].cases[0].answer),"error"),{error:"server error text",message:{}},null];
 const args=await endpoint(t,()=>errors.shift());
 const {parsed,text}=await evaluate(t,tasks,{args:[...args,"--repeats","2"],exit:1});
 assert.equal(parsed.tasks[0].counts.get("api_error"),3);
 assert.equal(parsed.tasks[0].counts.get("skipped"),13);
 assert.equal(parsed.tasks[4].counts.get("skipped"),16);
 assert.ok(!text.includes("server error text"));
 assert.ok(compareReports(parsed,parsed).every(r=>r.reason==="Incomplete task"));
});
