#!/usr/bin/env node
import {readFileSync,statSync,writeFileSync} from "node:fs";
import {combinePasses} from "../lib/repeat-evidence.mjs";
const [task,stack,output,...reports]=process.argv.slice(2);
function load(path) {
  const file=statSync(path);
  if (!file.isFile() || file.size>4*1024*1024) throw new Error("Expected a JSON file up to 4 MiB");
  return JSON.parse(readFileSync(path,"utf8"));
}
try {
  if (reports.length!==3) throw new Error("Usage: harnessary-combine TASK STACK.json NEW.json PASS1.json PASS2.json PASS3.json");
  const run=combinePasses(load(stack),task,reports.map(load));
  writeFileSync(output,JSON.stringify(run,null,task==="arc-challenge-full"?0:2)+"\n",{flag:"wx",mode:0o600});
  console.log("Combined three passes. Review the stack and evidence before sharing. Nothing was uploaded.");
} catch (error) {
  console.error(error.message);
  process.exitCode=1;
}
