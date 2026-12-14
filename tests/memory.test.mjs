import test from "node:test";
import assert from "node:assert/strict";
import {execFile} from "node:child_process";
import {promisify} from "node:util";
import {createServer} from "node:http";
import {mkdtemp,readFile,rm,writeFile} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {createHash} from "node:crypto";
import {demoRuns,canonicalJSON} from "../lib/core.mjs";
import {memoryReport} from "../lib/memory.mjs";
import {selectField} from "../lib/challenges-v3/index.mjs";
import {verifyRun} from "../lib/verification.mjs";
import registry from "../registry/ranked-v2.json" with {type:"json"};

const run=promisify(execFile);
const python=process.env.PYTHON || (process.platform==="win32"?"python":"python3");
const hash=bytes=>createHash("sha256").update(bytes).digest("hex");

test("memory wraps unchanged local passes, binds all three files and exports only the measurements",async t=>{
 if(!["linux","win32","darwin"].includes(process.platform)||process.platform==="darwin"&&process.arch!=="arm64")return t.skip();
 const dir=await mkdtemp(join(tmpdir(),"bench-memory-"));
 t.after(()=>rm(dir,{force:true,recursive:true}));
 const task=registry.tasks.find(i=>i.test.id==="coding").test;
 const paired=selectField("coding","standard");
 const stack=structuredClone(demoRuns()[0].run.stack);
 stack.components.find(c=>c.id==="model").config.apiModel="fixture";
 const stackFile=join(dir,"stack.json");
 await writeFile(stackFile,JSON.stringify(stack));
 let counter=0,pairedIndex=0;
 const server=createServer(async(req,res)=>{
  let body="";
  for await (const chunk of req) body+=chunk;
  const standard=JSON.parse(body).max_tokens===4096;
  const index=standard?pairedIndex++:(counter++%34)-2;
  const content=index<0?"OK":JSON.stringify((standard?paired:task).cases[index].answer);
  res.end(JSON.stringify({choices:[{finish_reason:"stop",message:{content}}]}));
 });
 await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
 t.after(()=>server.close());
 const paths=[],samples=[],inputs=[];
 const kind=process.platform==="darwin"?"unified":"ram";
 const command=["runner/harnessary.py","memory","--kind",kind,"--pid",String(process.pid),"--context-tokens","16384"];
 for(const i of [1,2,3]){
  const path=join(dir,i+".json");
  await run(python,[...command,"ranked","run","coding","--model","fixture","--port",String(server.address().port),"--output",path],{timeout:30000});
  const sample=JSON.parse(await readFile(path+".memory.json"));
  const raw=await readFile(path);
  assert.equal(sample.reportSha256,hash(raw));
  assert.ok(sample.peakMiB>0&&sample.samples>=2);
  assert.ok(!("pid" in sample));
  inputs.push(raw);samples.push(sample);paths.push(path);
 }
 assert.equal(counter,102);
 const output=join(dir,"coding.json");
 await run(process.execPath,["bin/harnessary-combine.mjs","--memory","coding",stackFile,output,...paths]);
 const combined=JSON.parse(await readFile(output)),summary=JSON.parse(await readFile(output+".memory.json"));
 assert.equal(verifyRun(combined).valid,true);
 assert.equal(summary.runId,hash(canonicalJSON(combined)));
 assert.equal(summary.score,100);
 assert.equal(summary.contextTokens,16384);
 assert.equal(summary.passes.length,3);
 assert.deepEqual(summary,memoryReport(combined,inputs,samples));
 const declared=structuredClone(combined);
 declared.stack.components.find(c=>c.id==="model").config.contextTokens=131072;
 const config=declared.stack.components.find(c=>c.kind==="engine").config;
 config.contextTokensPerSlot=16384;
 assert.doesNotThrow(()=>memoryReport(declared,inputs,samples));
 config.placement="streaming";
 assert.throws(()=>memoryReport(declared,inputs,samples),/fully resident/);
 config.placement=kind==="unified"?"unified":"cpu";
 declared.stack.components.find(c=>c.id==="model").config.baseModelId="test/model";
 const resident=memoryReport(declared,inputs,samples);
 assert.equal(resident.baseModelId,"test/model");
 assert.equal(resident.placement,config.placement);
 assert.equal(resident.contextDeclared,true);
 config.contextTokensPerSlot=32768;
 assert.throws(()=>memoryReport(declared,inputs,samples),/declared engine context/);
 for(const edit of [{peakMiB:0},{peakMiB:1e9},{samples:1},{method:"other"},{kind:"other"},{reportSha256:hash("wrong")},{contextTokens:8192}]){
  const bad=structuredClone(samples);Object.assign(bad[1],edit);
  assert.throws(()=>memoryReport(combined,inputs,bad));
 }
 await assert.rejects(run(python,[...command,"paired","run","--answers","offline.json","--report",output]),/Standard loopback/);
 const standardPaths=[];
 for(const i of [1,2,3]){
  pairedIndex=0;
  const path=join(dir,"standard"+i+".json");
  await run(python,[...command,"paired","run","--task","coding","--depth","standard","--model","fixture",
    "--port",String(server.address().port),"--report",path],{timeout:30000});
  assert.equal(pairedIndex,32);
  standardPaths.push(path);
 }
 const standardOutput=join(dir,"standard.json");
 await run(process.execPath,["bin/harnessary-combine.mjs","--memory","coding",stackFile,standardOutput,...standardPaths]);
 const standardSummary=JSON.parse(await readFile(standardOutput+".memory.json"));
 assert.equal(standardSummary.version,"1");
 assert.equal(standardSummary.score,100);
 assert.equal(verifyRun(JSON.parse(await readFile(standardOutput))).valid,true);
});
