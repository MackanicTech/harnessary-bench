// Freeze only the reference cases for Python. Order is part of the protocol.
// Keep the same browser scorer, including its per-task hashes, in all packages.
import {readFile,writeFile} from "node:fs/promises";
import {fileURLToPath} from "node:url";
import {join} from "node:path";
import {fieldLibrary,selectField} from "../lib/challenges-v3/index.mjs";
import {runner} from "../lib/challenges-v3/runner.mjs";

const root=fileURLToPath(new URL("../",import.meta.url));
const check=process.argv.includes("--check");
const tasks=fieldLibrary.map(({id})=>{
  const {cases,depth,...meta}=selectField(id,"extended");
  const schedule={};
  for(const size of ["quick","standard"]){
    schedule[size]=selectField(id,size).cases.map(c=>c.id);
  }
  // Extended already has its final order. One record per case for reviewable diffs.
  return JSON.stringify({...meta,schedule}).slice(0,-1)+',\n"cases":[\n'+
    cases.map(c=>JSON.stringify(c)).join(",\n")+"\n]}";
});
const catalog='{"protocol":3,"tasks":[\n'+tasks.join(",\n")+"\n]}\n";
for(const [name,expected] of [["registry/paired-v3.json",catalog],["runner/paired_engine.py",runner([])]]){
  const path=join(root,name);
  if(check){
    if((await readFile(path,"utf8")).replaceAll("\r\n","\n")!==expected)
      throw Error(name+" differs from the reference generator. Run node scripts/build-paired.mjs");
  }else await writeFile(path,expected);
  console.log(check?"Verified":"Built",name);
}
