import assert from "node:assert/strict";
import {routePairs} from "../lib/challenges-v3/planning.mjs";
import test from "node:test";
import {planning} from "../lib/challenges-v3/planning.mjs";

// Enumerate subsets first, then all permutations, without pruning by
// feasibility. Simulate each trip forward with the full initial cargo.
function oracle({stops,capacity,budget,cutoff}) {
 const solutions = [];
 const path = [];
 function simulate() {
  let load = path.reduce((sum,s)=>sum+s.deliver,0);
  if (load>capacity) return;
  let x=0,y=0,finish=0,cost=0,points=0,route="";
  let waited=false,onTime=false,peak=load;
  const departure = load;
  for (const stop of path) {
   const blocks = Math.abs(stop.x-x)+Math.abs(stop.y-y);
   x=stop.x; y=stop.y;
   cost+=blocks+stop.fee;
   finish+=blocks;
   if (finish<stop.open) {
    waited=true;
    finish=stop.open;
   }
   finish+=stop.service;
   if (finish>stop.close) return;
   if (finish===stop.close) onTime=true;
   load-=stop.deliver;
   load+=stop.collect;
   if (load>capacity) return;
   peak=Math.max(peak,load);
   route+=stop.id;
   points+=stop.points;
  }
  cost+=Math.abs(x)+Math.abs(y);
  finish+=Math.abs(x)+Math.abs(y);
  if (cost<=budget && finish<=cutoff) {
   solutions.push({route,points,cost,finish,waited,onTime,peak,midTrip:peak>Math.max(departure,load)});
  }
 }
 function permute(left) {
  if (!left) return simulate();
  for (let bits=left;bits;bits&=bits-1) {
   const bit = bits & -bits;
   path.push(stops[Math.log2(bit)]);
   permute(left^bit);
   path.pop();
  }
 }
 const required = stops.reduce((mask,s,i)=>s.required ? mask | (1<<i) : mask,0);
 for (let mask=required;mask<2**stops.length;mask++) {
  if ((mask&required)===required) permute(mask);
 }
 if (!solutions.length) return {answer:{route:"",points:0,cost:null,finish:null},edges:["impossible"]};
 const points = Math.max(...solutions.map(s=>s.points));
 const top = solutions.filter(s=>s.points===points);
 const cost = Math.min(...top.map(s=>s.cost));
 const cheapest = top.filter(s=>s.cost===cost);
 const finish = Math.min(...cheapest.map(s=>s.finish));
 const first = cheapest.filter(s=>s.finish===finish);
 const route = first.map(s=>s.route).sort()[0];
 const winner = first.find(s=>s.route===route);
 const edges = Object.entries({
  wait:winner.waited,close:winner.onTime,midTrip:winner.midTrip,
  capacity:winner.peak===capacity,budget:cost===budget,cutoff:finish===cutoff,
  costTieBreak:top.length>cheapest.length,timeTieBreak:cheapest.length>first.length,
  letterTieBreak:first.length>1,
 }).filter(([,hit])=>hit).map(([key])=>key);
 return {answer:{route,points,cost,finish},edges};
}

test("graduated plans agree with exhaustive independent enumeration",()=>{
 const seen = new Set();
 for (const [level,sizes] of Object.entries({easy:[4],medium:[5],hard:[6,7]})) {
  const pairs = routePairs(level);
  assert.equal(pairs.length,16);
  assert.equal(pairs.flat().filter(c=>!c.answer.route).length,4);
  for (const [a,b] of pairs) {
   assert.notEqual(a.answer.route,b.answer.route);
   for (const c of [a,b]) {
    assert.ok(!seen.has(c.input));
    seen.add(c.input);
    const input=JSON.parse(c.input);
    assert.ok(sizes.includes(input.stops.length));
    assert.deepEqual(c.answer,oracle(input).answer);
   }
  }
 }
});

test("every dispatch solution follows from the visible manifest, including all tie breakers",()=>{
 const coverage = new Set();
 const seen = new Set();
 for (const seed of ["coast","ridge","river"]) {
  const pairs = planning.pairs(seed);
  assert.deepEqual(planning.pairs(seed),pairs);
  assert.equal(pairs.length,48);
  const counts = {budget:0,capacity:0,appointment:0,cutoff:0};
  for (const pair of pairs) {
   assert.equal(pair.length,2);
   const [a,b] = pair;
   assert.equal(a.scenario,b.scenario);
   counts[a.scenario]++;
   assert.notEqual(a.answer.route,b.answer.route);
   const left = JSON.parse(a.input),right = JSON.parse(b.input);
   if (a.scenario==="appointment") {
    const changed = left.stops.filter((s,i)=>right.stops[i].close!==s.close);
    assert.equal(changed.length,1);
    changed[0].close=right.stops.find(s=>s.id===changed[0].id).close;
   } else {
    left[a.scenario]=right[a.scenario];
   }
   assert.deepEqual(left,right);
   for (const item of pair) {
    assert.ok(!seen.has(item.input));
    seen.add(item.input);
    const data = JSON.parse(item.input);
    assert.equal(new Set(data.stops.map(s=>s.id)).size,data.stops.length);
    assert.ok(data.stops.every(s=>s.open+s.service<=s.close));
    const {answer,edges} = oracle(data);
    assert.deepEqual(item.answer,answer,item.input);
    for (const edge of edges) coverage.add(edge);
   }
  }
  assert.deepEqual(counts,{budget:12,capacity:12,appointment:12,cutoff:12});
 }
 assert.deepEqual(coverage,new Set(["impossible","wait","close","midTrip","capacity","budget",
  "cutoff","costTieBreak","timeTieBreak","letterTieBreak"]));
});
