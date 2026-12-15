#!/usr/bin/env node
import {parseArgs} from "node:util";
import {fileURLToPath} from "node:url";
import {existsSync,mkdirSync,readFileSync,statSync,writeFileSync,unlinkSync} from "node:fs";
import {join} from "node:path";
import {execFileSync} from "node:child_process";
import {createHash} from "node:crypto";
import {inspectStack,makePlan,restorePlan,validateStep,context} from "../lib/ranked-comparison.mjs";
import {combinePasses} from "../lib/repeat-evidence.mjs";
import {verifyRun} from "../lib/verification.mjs";
import {memoryReport} from "../lib/memory.mjs";
import release from "../registry/bench-release.json" with {type:"json"};

const usage=`Harnessary Bench ${release.version} · Compare two local setups
  harnessary-compare check STACK.json MODEL [--memory ram|vram|unified]
  harnessary-compare init DIR TASK A.json MODEL_A B.json MODEL_B [--capped] [--memory KIND]
  harnessary-compare status DIR
  harnessary-compare next DIR --loaded A|B --port PORT [--pid SERVER_PID] [--kit FILE.pyz]
  harnessary-compare finish DIR

TASK is overall, coding, reschedule, inventory, evidence or dispatch-easy/medium/hard.
Only next contacts a loopback server. Load the indicated model afresh before
each round. Finish checks all passes and writes local reports. No uploads.`;
function bytes(file) {
  const stat=statSync(file);
  if(!stat.isFile()||stat.size>4*1024*1024) throw Error("Use a regular JSON file up to 4 MiB.");
  return readFileSync(file);
}
const read=file=>JSON.parse(bytes(file));
const save=(path,value)=>writeFileSync(path,JSON.stringify(value,null,2)+"\n",{flag:"wx",mode:0o600});
function inspect(folder,plan) {
  const done=[], missing=[];
  let previous=-Infinity;
  for(const step of plan.steps) {
    const path=join(folder,step.file);
    if(!existsSync(path)){
      if(existsSync(path+".memory.json")) throw Error("Unmatched memory file for "+step.file);
      missing.push(step);
      continue;
    }
    if(missing.length) throw Error("A later pass exists before "+missing[0].file+". Review the directory.");
    const input=bytes(path), pass=JSON.parse(input);
    const started=validateStep(plan,step,pass);
    if(started<=previous) throw Error("Pass times disagree with the planned load order at "+step.file);
    previous=started;
    const sample=plan.memory?read(path+".memory.json"):null;
    if(plan.memory && (sample?.reportSha256!==createHash("sha256").update(input).digest("hex")||
       sample.kind!==plan.memory || sample.contextTokens!==context(plan.profiles[step.side].stack)))
      throw Error("Memory sample differs from the planned pass at "+step.file);
    done.push({step,pass,sample,input});
  }
  return {done,missing};
}
function printPlan({plan,advice},{done,missing}) {
  const cases=plan.tasks.reduce((n,t)=>n+t.cases,0)*6;
  console.log(plan.task+" · "+plan.reasoning+" reasoning · "+cases+" cases · "+plan.steps.length*2+" warmups total.");
  for(const task of plan.tasks)console.log(task.id+" · repeat-v"+task.version+" · "+task.source.settings.maxTokensPerTurn+" output tokens per turn"+
    (task.source.settings.reasoningLimit?" · "+task.source.settings.reasoningLimit+" reasoning cap":""));
  for(const line of advice)console.log("Review · "+line);
  console.log(done.length+"/"+plan.steps.length+" reports checked. Load order A B / B A / A B.");
  const next=missing[0];
  if(next) {
    const started=done.some(x=>x.step.side===next.side&&x.step.round===next.round);
    console.log((started?"Continue":"Freshly load")+" "+next.side+" ("+plan.profiles[next.side].model+"), round "+next.round+". Next task "+next.task+".");
  } else console.log("All passes collected. Use finish to verify and combine locally.");
}
function runNext(folder,plan,state,args) {
  const next=state.missing[0];
  if(!next) throw Error("All passes already exist. Use finish.");
  if(args.loaded!==next.side) throw Error("Expected loaded setup "+next.side+". Check status.");
  if(!/^[0-9]+$/.test(args.port)||!(Number(args.port)>0&&Number(args.port)<65536)) throw Error("Supply a loopback port between 1 and 65535.");
  if(plan.memory&&(!/^[1-9][0-9]*$/.test(args.pid)||Number(args.pid)>=2**31)) throw Error("Supply the current model server PID.");
  if(!plan.memory&&args.pid) throw Error("This plan does not collect memory.");
  const {model,stack}=plan.profiles[next.side];
  const source=fileURLToPath(new URL("../runner/harnessary.py",import.meta.url));
  const kit=args.kit??(existsSync(source)?source:null);
  const exe=kit?(process.env.PYTHON||(process.platform==="win32"?"python":"python3")):"harnessary";
  const prefix=kit?[kit]:[];
  if(execFileSync(exe,[...prefix,"--version"],{encoding:"utf8"}).trim()!=="Harnessary Bench "+plan.bench)
    throw Error("Use the Bench version pinned in the comparison plan.");
  const lock=join(folder,"collecting.lock");
  save(lock,{side:next.side,round:next.round,pid:process.pid});
  try {
    for(const step of state.missing) {
      if(step.round!==next.round||step.side!==next.side) break;
      const memory=plan.memory?["memory","--kind",plan.memory,"--pid",args.pid,"--context-tokens",String(context(stack))]:[];
      const path=join(folder,step.file);
      execFileSync(exe,[...prefix,...memory,"ranked","run",step.task,"--reasoning",plan.reasoning,
        "--model="+model,"--port",args.port,"--output",path],{stdio:"inherit"});
      inspect(folder,plan);
    }
  } finally { unlinkSync(lock); }
}
function finish(folder,plan,state){
  if(state.missing.length) throw Error("Missing "+state.missing.length+" reports. Continue with status.");
  const files=[],table=[];
  for(const side of ["A","B"]) {
    const rows=[];
    for(const {id} of plan.tasks) {
      const passes=state.done.filter(x=>x.step.side===side&&x.step.task===id);
      const run=combinePasses(plan.profiles[side].stack,id,passes.map(p=>p.pass));
      const checked=verifyRun(run);
      if(!checked.valid) throw Error("Verification failed for "+side+" "+id);
      const name=side+"-"+id+".json";
      files.push([name,run]);
      if(plan.memory)files.push([name+".memory.json",memoryReport(run,passes.map(p=>p.input),passes.map(p=>p.sample))]);
      const metric=k=>run.metrics.find(m=>m.id===k)?.value;
      rows.push({setup:side,task:id,strict:metric("pair_success"),answer:metric("content_pair_success"),
        seconds:metric("mean_attempt_time"),completed:metric("completion_rate"),spread:metric("score_range")});
    }
    if(rows.length>1){
      const mean=k=>Number((rows.reduce((sum,row)=>sum+row[k],0)/rows.length).toFixed(6));
      table.push({setup:side,task:"overall",strict:mean("strict"),answer:mean("answer"),seconds:mean("seconds"),completed:mean("completed")});
    }
    table.push(...rows);
  }
  const output=join(folder,"combined");
  for(const [file,value] of files) {
    const path=join(output,file);
    if(existsSync(path)&&JSON.stringify(read(path))!==JSON.stringify(value))throw Error("Refusing to replace "+file);
  }
  mkdirSync(output,{recursive:true,mode:0o700});
  for(const [file,value] of files)if(!existsSync(join(output,file)))save(join(output,file),value);
  console.table(table);
  console.log("Strict and answer are pair percentages. Spread is the strict range in points across three loads.");
  console.log("Review combined/ before sharing. Each run includes the stack, protocol, metrics, source and per-case evidence. Memory files are separate. Nothing was uploaded.");
}
function main(){
  const [action,...argv]=process.argv.slice(2);
  if(!action||action==="--help")return console.log(usage);
  if(action==="--version")return console.log("Harnessary Bench "+release.version);
  const defs={check:[2,"memory"],init:[6,"memory","capped"],status:[1],next:[1,"loaded","port","pid","kit"],finish:[1]};
  if(!Object.hasOwn(defs,action))throw Error(usage);
  const [count,...keys]=defs[action];
  const options=Object.fromEntries(keys.map(k=>[k,{type:k==="capped"?"boolean":"string"}]));
  const {positionals,values:args}=parseArgs({args:argv,options,allowPositionals:true});
  if(positionals.length!==count||Object.values(args).includes(""))throw Error(usage);
  const [dir,task,a,idA,b,idB]=positionals;
  if(action==="check"){
    const {blockers,advice}=inspectStack(read(dir),task,args.memory);
    for(const message of advice)console.log("Review · "+message);
    if(blockers.length)throw Error(blockers.join("\n"));
    return console.log("Local setup checks passed. Confirm the server and settings manually before measuring.");
  }
  const file=join(dir,"plan.json");
  if(action==="init"){
    const result=makePlan(task,{A:{stack:read(a),model:idA},B:{stack:read(b),model:idB}},args.capped?"capped":"server",args.memory);
    mkdirSync(dir,{mode:0o700});
    save(file,result);
    return printPlan(result,inspect(dir,result.plan));
  }
  const result=restorePlan(read(file)), {plan}=result;
  const state=inspect(dir,plan);
  if(action==="finish")return finish(dir,plan,state);
  if(action==="next")runNext(dir,plan,state,args);
  printPlan(result,action==="next"?inspect(dir,plan):state);
}
try{main();}catch(e){console.error(e.message);process.exitCode=1;}
