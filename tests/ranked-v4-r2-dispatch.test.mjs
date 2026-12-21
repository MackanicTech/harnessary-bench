import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import test from "node:test";
import {dispatch,plans} from "../lib/ranked-v4/r2/dispatch.mjs";

// Each tick can advance a van by one unit or finish one service. Both vans
// see the same clock. No route is evaluated in advance of the other.
function simulate({stops,lag,delay},red,blue,late,gate=true) {
  const vans=[{id:"red",route:red},{id:"blue",route:blue}].map(v=>({
    ...v,start:v.id===late?delay[v.id]:0,pos:0
  }));
  let cost=0,distance=0,unlock=gate?Infinity:0;
  for (let t=0;t<100;t++) {
    for (const v of vans) {
      if (v.start>t || !v.route) continue;
      const id=v.route[0], s=stops[id];
      if (v.pos!==s.pos) {
        v.pos+=Math.sign(s.pos-v.pos);
        distance++;
      } else if (s.open<=t && (id!=="Y" || t>=unlock)) {
        if (gate && id==="X") unlock=t+1+lag;
        if (s.due<t+1) cost+=s.rate*(t+1-s.due);
        v.route=v.route.slice(1);
      }
    }
    if (vans.every(v=>!v.route)) return {cost,distance};
  }
  assert.fail("Both vans must finish");
}

function alternatives(world,gate=true) {
  const rows=[];
  for (const red of ["ABX","AXB","XAB","ABY","AYB","YAB"]) {
    for (const blue of ["CDX","CXD","XCD","CDY","CYD","YCD"]) {
      if (red.includes("X")===blue.includes("X")) continue;
      const [clear,r,b]=[null,"red","blue"].map(late=>simulate(world,red,blue,late,gate));
      const worst=Math.max(clear.cost,r.cost,b.cost);
      rows.push({red,blue,worst,clear:clear.cost,distance:clear.distance});
    }
  }
  return rows.sort((a,b)=>{
    for (const key of ["worst","clear","distance","red","blue"]) {
      if (a[key]!==b[key]) return a[key]<b[key]?-1:1;
    }
    return 0;
  });
}

test("clearance at the boundary is inclusive and transfers a delay to the waiting van",()=>{
  const stops=Object.fromEntries([..."ABCDXY"].map(k=>[k,{open:0,pos:0,rate:1,due:20}]));
  stops.X.due=1;
  stops.Y.due=3;
  const world={stops,lag:1,delay:{red:2,blue:2}};
  // X completes at 1 and releases Y at 2. Delaying red by two minutes
  // makes both jobs two minutes late. Blue can absorb its own delay.
  assert.deepEqual(plans(world).find(p=>p.red==="XAB" && p.blue==="YCD"),
    {red:"XAB",blue:"YCD",clear:0,worst:4,distance:0});
  assert.equal(simulate(world,"XAB","YCD","red").cost,4);
  assert.equal(simulate(world,"XAB","YCD","blue").cost,0);
});

test("the default preserves every R2 byte and R3 uses fresh inputs and labels",()=>{
  const original=dispatch(), fresh=dispatch("v4-r3-dispatch");
  assert.equal(createHash("sha256").update(JSON.stringify(original)).digest("hex"),
    "6c2b0448cbec26e8d25f5d9f3d6d1a0c70ec950bc6a02766d04302d8d60ee0c5");
  assert.deepEqual(dispatch("v4-r2-dispatch"),original);
  assert.equal(fresh.instructions,original.instructions);
  const combined=[...original.cases,...fresh.cases];
  assert.equal(new Set(combined.map(c=>c.input)).size,64);
  assert.equal(new Set(combined.map(c=>c.id)).size,64);
  assert.equal(new Set(combined.map(c=>c.pairId)).size,32);
});

function checkAnswers(task) {
  const winners=new Set();
  assert.equal(task.cases.length,32);
  for (const c of task.cases) {
    const world=JSON.parse(c.input), all=alternatives(world);
    assert.equal(all.length,18);
    assert.deepEqual(plans(world),all);
    const {red,blue,worst,clear}=all[0];
    assert.deepEqual(c.answer,{red,blue,worst,clear});
    assert.ok(Buffer.byteLength(task.instructions+c.input)+90<=1650);
    assert.ok(Buffer.byteLength(JSON.stringify(c.answer))<=66);
    winners.add(red+blue);
  }
  assert.ok(winners.size>=10);
}

function checkPairs(task) {
  const pairs=Map.groupBy(task.cases,c=>c.pairId);
  assert.equal(pairs.size,16);
  const count={};
  for (const pair of pairs.values()) {
    assert.equal(pair.length,2);
    const [a,b]=pair;
    assert.equal(a.scenario,b.scenario);
    count[a.scenario]=(count[a.scenario]??0)+1;
    const nums=s=>s.match(/\d+/g).map(Number);
    const second=nums(b.input);
    assert.equal(a.input.replace(/\d+/g,"?"),b.input.replace(/\d+/g,"?"));
    assert.equal(nums(a.input).reduce((sum,n,i)=>sum+Math.abs(n-second[i]),0),1);
    const route=p=>p.red+p.blue;
    assert.notEqual(route(a.answer),route(b.answer));
    assert.ok(pair.some(c=>route(alternatives(JSON.parse(c.input),false)[0])!==route(c.answer)));
  }
  assert.deepEqual(count,{lag:4,due:4,delay:4,open:4});
}

for (const prefix of ["v4-r2-dispatch","v4-r3-dispatch"]) {
  test(prefix+" minimizes cost over all eighteen schedules and three departure conditions",()=>{
    const task=dispatch(prefix);
    assert.deepEqual(dispatch(prefix),task);
    assert.ok(task.cases.every(c=>c.id.startsWith(prefix+"-")));
    checkAnswers(task);
  });
  test(prefix+" changes routes by one minute and requires clearance in every pair",()=>{
    checkPairs(dispatch(prefix));
  });
}
