#!/usr/bin/env node
import {existsSync,readFileSync,statSync,writeFileSync} from "node:fs";
import {combinePasses} from "../lib/repeat-evidence.mjs";
import {memoryReport} from "../lib/memory.mjs";
const memory=process.argv[2]==="--memory";
const [task,stack,output,...reports]=process.argv.slice(memory?3:2);
function load(path) {
  const file=statSync(path);
  if (!file.isFile() || file.size>4*1024*1024) throw new Error("Expected a JSON file up to 4 MiB");
  return readFileSync(path);
}
try {
  if (reports.length!==3) throw new Error("Usage: harnessary-combine [--memory] TASK STACK.json NEW.json PASS1.json PASS2.json PASS3.json");
  const inputs=reports.map(load);
  const run=combinePasses(JSON.parse(load(stack)),task,inputs.map(bytes=>JSON.parse(bytes)));
  if (memory) {
    const summary=memoryReport(run,inputs,reports.map(path=>JSON.parse(load(path+".memory.json"))));
    const path=output+".memory.json";
    if (existsSync(output)) throw Error("Choose a new combined report path");
    writeFileSync(path,JSON.stringify(summary,null,2)+"\n",{flag:"wx",mode:0o600});
    console.log("Local memory comparison:",path);
  }
  writeFileSync(output,JSON.stringify(run,null,task==="arc-challenge-full"?0:2)+"\n",{flag:"wx",mode:0o600});
  console.log("Combined three passes. Review the stack and evidence before sharing. Nothing was uploaded.");
} catch (error) {
  console.error(error.message);
  process.exitCode=1;
}
