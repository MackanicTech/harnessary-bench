import assert from "node:assert/strict";
import test from "node:test";
import {reschedule} from "../lib/ranked-v4/r3/reschedule.mjs";

const fields={handoff:"lag",turnaround:"gap",shift:"end",outage:"off"};
const task=reschedule();

function read(c) {
  const {ticket,...shown}=JSON.parse(c.input);
  if (!ticket) {
    assert.deepEqual(c.steps,[]);
    return shown;
  }
  assert.equal(c.steps.length,1);
  const [{call,result}]=c.steps;
  assert.deepEqual(call,{name:"refresh",arguments:{ticket}});
  assert.deepEqual(Object.keys(result),[fields[c.scenario]]);
  assert.ok(!(fields[c.scenario] in shown));
  return {...shown,...result};
}

// Enumerate all 4^6 assignments, ordering each crew by time and checking
// adjacent jobs. Keep plans that work without the instrument for comparison.
function enumerate({menus,old,pos,len,chain,end,off,gap,lag,kit}) {
  const rows=menus.map((menu,i)=>{
    const slots=menu.split(" "), prior=slots[old[i]-1];
    return slots.map((slot,index)=>{
      const start=Number(slot[1]);
      const charge=Number(slot!==prior)+Number(slot[0]!==prior[0]);
      return {start,slot,charge,rank:index+1,x:Number(pos[i]),finish:start+Number(len[i])};
    });
  });
  const feasible=[];
  for (let n=0;n<4**6;n++) {
    const jobs=Array.from(n.toString(4).padStart(6,"0"),(k,i)=>rows[i][k]);
    if (jobs.some(j=>j.finish>end || j.slot===off)) continue;
    if (jobs[chain[1]-1].start-jobs[chain[0]-1].finish<lag) continue;
    const byStart=(a,b)=>a.start-b.start;
    let dist=0;
    const conflict=[..."ABC"].some(crew=>{
      const route=jobs.filter(j=>j.slot[0]===crew).sort(byStart);
      for (let i=1;i<route.length;i++) {
        const [prev,next]=[route[i-1],route[i]];
        const miles=Math.abs(prev.x-next.x);
        if (next.start-prev.finish<gap+miles) return true;
        dist+=miles;
      }
      return false;
    });
    if (conflict) continue;
    const tool=[...kit].map(k=>jobs[k-1]).sort(byStart);
    const overlap=tool.some((j,i)=>i>0 && j.start<tool[i-1].finish);
    const fee=jobs.reduce((s,j)=>s+j.charge,0);
    const ranks=jobs.map(j=>j.rank);
    feasible.push({plan:ranks.join(""),fee,dist,overlap,worst:Math.max(...ranks),
      sum:ranks.reduce((a,b)=>a+b)});
  }
  return feasible;
}

function best(options,decisive=new Set()) {
  if (!options.length) return {plan:"WAIT",fee:0,dist:0};
  for (const key of ["worst","fee","dist","sum","plan"]) {
    const min=Math.min(...options.map(x=>Number(x[key])));
    const kept=options.filter(x=>Number(x[key])===min);
    if (kept.length<options.length) decisive.add(key);
    options=kept;
  }
  assert.equal(options.length,1);
  const [{plan,fee,dist}]=options;
  return {plan,fee,dist};
}

test("r3 reschedule has a unique optimum with close alternatives or no feasible plan",()=>{
  const decisive=new Set(), affected=new Set();
  for (const c of task.cases) {
    const input=read(c);
    assert.equal(input.menus.length,6);
    assert.match(input.kit,/^[1-6]{3}$/);
    assert.equal(new Set(input.kit).size,3);
    for (const row of input.menus) {
      assert.match(row,/^[ABC][1-9]( [ABC][1-9]){3}$/);
      assert.equal(new Set(row.split(" ")).size,4);
    }
    const free=enumerate(input), options=free.filter(x=>!x.overlap);
    const answer=best(options,decisive);
    assert.deepEqual(c.answer,answer,c.id);
    if (best(free).plan!==answer.plan) affected.add(c.pairId);
    if (options.length) {
      assert.ok(options.length>=4);
      const optimum=options.find(x=>x.plan===answer.plan);
      assert.ok(options.some(x=>x!==optimum && x.worst===optimum.worst && x.fee<=optimum.fee+1));
    }
  }
  assert.equal(affected.size,16);
  for (const criterion of ["worst","fee","dist","sum"]) assert.ok(decisive.has(criterion),criterion);
});

test("r3 reschedule keeps four one-fact pairs per family and separate refresh and WAIT pairs",()=>{
  assert.deepEqual(reschedule(),task);
  assert.equal(task.id,"v4-reschedule");
  assert.equal(task.cases.length,32);
  assert.equal(new Set(task.cases.map(c=>c.id)).size,32);
  assert.equal(task.cases.reduce((n,c)=>n+1+c.steps.length,0),40);
  for (const c of task.cases) {
    assert.ok(Buffer.byteLength(task.instructions+c.input)+90<1400);
    assert.ok(Buffer.byteLength(JSON.stringify(c.answer))<42);
  }
  for (const [family,key] of Object.entries(fields)) {
    const group=task.cases.filter(c=>c.scenario===family);
    const ids=new Set(group.map(c=>c.pairId));
    assert.equal(ids.size,4);
    let waits=0, refreshes=0;
    for (const id of ids) {
      const pair=task.cases.filter(c=>c.pairId===id);
      assert.equal(pair.length,2);
      const [a,b]=pair;
      assert.equal(a.scenario,b.scenario);
      const {[key]:x,...left}=read(a), {[key]:y,...right}=read(b);
      assert.deepEqual(left,right);
      if (key==="off") {
        assert.ok([x,y].includes("-"));
        assert.ok(left.menus.join(" ").split(" ").includes(x==="-"?y:x));
      } else assert.equal(Math.abs(x-y),1);
      assert.equal(a.steps.length,b.steps.length);
      if (a.steps.length) {
        refreshes++;
        assert.equal(a.input,b.input);
      }
      assert.notEqual(a.answer.plan,b.answer.plan);
      if (pair.some(c=>c.answer.plan==="WAIT")) {
        waits++;
        assert.equal(a.steps.length,0);
      } else assert.ok([...a.answer.plan].filter((r,i)=>r!==b.answer.plan[i]).length>=3);
    }
    assert.equal(waits,1);
    assert.equal(refreshes,1);
  }
});
