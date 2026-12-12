import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {isDeepStrictEqual} from "node:util";
import test from "node:test";
import {coding} from "../lib/challenges-v3/coding.mjs";

// Read the requirements as shown. Compute results without the patch strings
// or the generator's simulation, using a separate algorithm for each task.
function oracle(scenario,rules,args) {
 if (scenario==="pagination") {
  const [rows,[minute,id],n]=args;
  const full=rules.includes("whole pair"), equal=rules.includes("Include equality");
  const skip=rows.filter(([t,k])=>t<minute || (t===minute &&
   (full ? k<id || (!equal && k===id) : !equal))).length;
  return rows.slice(skip,skip+n).map(row=>row[1]);
 }
 if (scenario==="batching") {
  const [items,cap,h]=args;
  const max=cap-Number(rules.includes("strictly below"));
  const perItem=rules.includes("for each item");
  const sizes=items.map(size=>size+(perItem?h:0)), counts=[];
  while (sizes.length) {
   let room=max-(perItem?0:h), count=0;
   while (sizes[0]<=room) {
    room-=sizes.shift();
    count++;
   }
   assert.ok(count>0);
   counts.push(count);
  }
  return counts;
 }
 if (scenario==="expiry") {
  const [rows,now,ttl]=args;
  return rows.flatMap(([key,,write,access])=>{
   const end=(rules.includes("Every access")?access:write)+ttl;
   return end+Number(rules.includes("still live"))>now?[key]:[];
  });
 }
 assert.equal(scenario,"readings");
 const rows=args[0].slice();
 if (rules.includes("last arrival")) rows.reverse();
 const sensors=[...new Set(rows.map(row=>row[0]))].sort((a,b)=>a-b);
 return sensors.map(id=>rows.filter(row=>row[0]===id)
  .sort((a,b)=>rules.includes("earliest")?a[1]-b[1]:b[1]-a[1])[0][2]);
}

const reference="v3/coding/reference";
test("coding pairs change one requirement and balance both decisions in each topic",()=>{
 const pairs=coding.pairs(reference);
 assert.deepEqual(pairs,coding.pairs(reference));
 assert.equal(pairs.length,48);
 const other=coding.pairs("v3/coding/9fac1100");
 const counts=new Map(),positions=new Set(),calls=new Set(),ids=new Set();
 for (const [index,[a,b]] of pairs.entries()) {
  assert.equal(a.scenario,b.scenario);
  assert.notEqual(a.answer.patch,b.answer.patch);
  assert.notDeepEqual([a.answer.call,a.answer.output],[b.answer.call,b.answer.output]);
  assert.notEqual(a.input,other[index][0].input);
  const lines=a.input.split("\n"), twin=b.input.split("\n");
  const rules=lines.splice(1,1)[0].split(". ");
  const next=twin.splice(1,1)[0].split(". ");
  assert.deepEqual(lines,twin);
  assert.equal(rules.filter((rule,i)=>rule!==next[i]).length,1);
  for (const c of [a,b]) {
   const key=c.scenario+"/"+c.input.split("\n")[1];
   counts.set(key,(counts.get(key)??0)+1);
   ids.add(c.answer.patch);
   positions.add(lines.findIndex(line=>line.startsWith(c.answer.patch+" |"))-lines.indexOf("Patches"));
   calls.add(lines.findIndex(line=>line.startsWith(c.answer.call+" |"))-lines.indexOf("Calls"));
  }
 }
 assert.equal(counts.size,16);
 for (const count of counts.values()) assert.equal(count,6);
 assert.deepEqual(positions,new Set([1,2,3,4]));
 assert.ok(ids.size>=16 && calls.size>=3);
});

// Run only trusted, in-repository fixtures. No submitted answer ever becomes
// Python source. A single isolated interpreter checks all versions per seed.
for (const seed of [reference,"v3/coding/abc12345"]) {
 test("displayed Python repairs agree with an independent oracle for "+seed,()=>{
  const pairs=coding.pairs(seed);
  const script=["import json"];
  const fixtures=pairs.map(([c])=>{
   const [body,options,tests]=c.input.split(/\n(?:Patches|Calls)\n/);
   const source=body.split("\n").slice(2).join("\n");
   const name=source.match(/^def (\w+)\(/)[1];
   const parse=text=>text.split("\n").map(line=>line.split(" | "));
   const patches=parse(options);
   const calls=parse(tests).map(([id,args])=>[id,JSON.parse(args)]);
   assert.equal(new Set([...patches,...calls].map(([id])=>id)).size,9);
   for (const expression of [null,...patches.map(p=>p[1])]) {
    script.push(expression?source.replace(/ = .*  # FIX/," = "+expression):source);
    script.push(`print(json.dumps([${name}(*args) for args in ${JSON.stringify(calls.map(c=>c[1]))}]))`);
   }
   return {calls,patches};
  });
  const output=execFileSync(process.platform==="win32"?"python":"python3",["-I","-"],{
   input:script.join("\n"),encoding:"utf8"
  }).trim().split(/\r?\n/);
  assert.equal(output.length,pairs.length*5);
  for (const [i,pair] of pairs.entries()) {
   const {calls,patches}=fixtures[i];
   const traces=output.slice(5*i,5*i+5);
   assert.equal(new Set(traces).size,5,"Every patch must be distinguishable from the others and the original");
   const [before,...after]=traces.map(line=>JSON.parse(line));
   for (const {scenario,input,answer,explanation} of pair) {
    const expected=calls.map(([,args])=>oracle(scenario,input.split("\n")[1],args));
    const patch=after.findIndex(trace=>isDeepStrictEqual(trace,expected));
    const failure=expected.findIndex((result,j)=>!isDeepStrictEqual(result,before[j]));
    assert.ok(patch>=0 && failure>=0,input);
    assert.deepEqual(answer,{patch:patches[patch][0],call:calls[failure][0],output:expected[failure]});
    assert.ok(explanation.includes(patches[patch][1]));
    assert.ok(explanation.includes(JSON.stringify(before[failure])));
   }
  }
 });
}
