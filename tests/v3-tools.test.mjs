import assert from "node:assert/strict";
import {test} from "node:test";
import {tools} from "../lib/challenges-v3/tools.mjs";

// Derive the expected call solely from the warehouse sheet seen by the model.
function oracle(input,boundaries){
 const [header,...rows]=input.split("\n");
 const sku=header.split(".")[0];
 const numbers=line=>line.match(/\d+/g).map(Number);
 const [caseSize,packSize,opening]=numbers(header.slice(sku.length));
 const [limit]=numbers(rows.pop());
 const [booked,cancelled]=numbers(rows.pop());
 const [held,released]=numbers(rows.pop());
 const [cases,packs,singles]=numbers(rows.pop());
 assert.ok(singles<packSize&&packs<caseSize&&released<=held&&cancelled<=booked);
 assert.equal(rows.length,5);
 const entries=rows.map(row=>{
  const [id,direction,qty,status]=row.split(" | ");
  const [n,unit]=qty.split(" ");
  const signed=Number(n)*({receipt:1,pickup:-1}[direction]);
  const movement=signed*({cases:caseSize*packSize,packs:packSize,units:1}[unit]);
  assert.ok(Number.isInteger(movement)&&movement!==0);
  assert.ok(["pending","posted"].includes(status));
  return {id,movement,status};
 }).sort((a,b)=>a.id.localeCompare(b.id));
 assert.equal(new Set(entries.map(e=>e.id)).size,4);
 let expected=opening;
 for(const [i,event] of entries.entries()){
  const previous=entries[i-1];
  if(previous?.id===event.id){
   if(previous.status!==event.status||previous.movement!==event.movement){
    if(previous.status!==event.status)boundaries.add("status");
    else if(previous.movement===-event.movement)boundaries.add("direction");
    else boundaries.add("quantity");
    return {name:"request_review",arguments:{sku,reason:"conflict"}};
   }
   boundaries.add("duplicate "+event.status);
  }else if(event.status!=="posted")expected+=event.movement;
 }
 const counted=(cases*caseSize+packs)*packSize+singles-(held-released);
 const available_units=counted+cancelled-booked;
 assert.ok(expected>=booked-cancelled&&counted>0);
 if(counted<expected-limit||counted>expected+limit){
  if(available_units<0)boundaries.add("review before shortage");
  assert.equal(Math.abs(counted-expected),limit+1);
  return {name:"request_review",arguments:{sku,reason:"over_limit"}};
 }
 if(available_units<0||expected===counted){
  return {name:"leave_unchanged",arguments:{sku,reason:available_units<0?"reserved":"balanced"}};
 }
 return {name:"post_adjustment",arguments:{sku,delta_units:counted-expected,available_units}};
}

const seeds=Array.from({length:24},(_,i)=>"stock-test-"+i);

test("every warehouse decision agrees with the presented records and native tool schema",()=>{
 const schemas=new Map(tools.tools.map(tool=>{
  assert.equal(tool.type,"function");
  return [tool.function.name,tool.function.parameters];
 }));
 assert.equal(schemas.size,3);
 assert.match(tools.instructions,/exactly one tool call/);
 const boundaries=new Set();
 for(const seed of seeds){
  const totals={};
  for(const {input,answer,explanation} of tools.pairs(seed).flat()){
   assert.deepEqual(answer,oracle(input,boundaries),input);
   const schema=schemas.get(answer.name);
   assert.equal(schema.additionalProperties,false);
   assert.deepEqual(Object.keys(answer.arguments).sort(),[...schema.required].sort());
   for(const [field,value] of Object.entries(answer.arguments)){
    const spec=schema.properties[field];
    assert.equal(spec.type,Number.isInteger(value)?"integer":typeof value);
    if(spec.enum)assert.ok(spec.enum.includes(value));
   }
   assert.ok(explanation.length>30&&!/NaN|undefined/.test(explanation));
   const {reason,delta_units,available_units}=answer.arguments;
   const outcome=reason??answer.name;
   totals[outcome]=(totals[outcome]??0)+1;
   if(available_units===0)boundaries.add("all reserved");
   const limit=Number(input.match(/limit = (\d+)/)[1]);
   if(Math.abs(delta_units)===limit)boundaries.add(Math.sign(delta_units));
  }
  assert.deepEqual(totals,{post_adjustment:32,over_limit:20,conflict:12,reserved:12,balanced:20});
 }
 assert.deepEqual(boundaries,new Set(["all reserved",1,-1,"status","direction","quantity",
  "duplicate posted","duplicate pending","review before shortage"]));
});

test("matched sheets change one fact and need different tools despite identical identifiers and limits",()=>{
 const positions=Array.from({length:96},()=>new Set());
 for(const seed of seeds){
  const pairs=tools.pairs(seed);
  assert.deepEqual(pairs,tools.pairs(seed));
  assert.equal(pairs.length,48);
  const byScenario={},skus=new Set();
  let i=0;
  for(const pair of pairs){
   assert.equal(pair.length,2);
   const [a,b]=pair;
   assert.equal(a.scenario,b.scenario);
   byScenario[a.scenario]=(byScenario[a.scenario]??0)+1;
   assert.notEqual(a.answer.name,b.answer.name);
   const tokens=a.input.split(/\s+/),other=b.input.split(/\s+/);
   assert.equal(tokens.length,other.length);
   assert.equal(tokens.filter((v,j)=>v!==other[j]).length,1);
   assert.equal(tokens[0],other[0]);
   skus.add(tokens[0]);
   assert.deepEqual(a.input.match(/E-[A-Z0-9]{6}\b/g),b.input.match(/E-[A-Z0-9]{6}\b/g));
   assert.equal(a.input.split("\n").at(-1),b.input.split("\n").at(-1));
   for(const item of pair){
    assert.doesNotMatch(item.input,/request_review|post_adjustment|leave_unchanged|balanced|conflict|over_limit/);
    positions[i++].add(item.answer.name);
   }
  }
  assert.equal(skus.size,48);
  assert.deepEqual(byScenario,{events:12,count:12,quality:12,reservations:12});
 }
 for(const names of positions)assert.equal(names.size,3);
});
