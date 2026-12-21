import assert from "node:assert/strict";
import test from "node:test";
import {reschedule} from "../lib/ranked-v4/r2/reschedule.mjs";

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

// Check every pair on each crew. The triangle inequality makes non-adjacent
// checks redundant but valid. Only the closest predecessor contributes miles.
function enumerate({menus,old,pos,len,chain,end,off,gap,lag}) {
  const rows=menus.map(menu=>menu.split(" "));
  const feasible=[];
  for (let n=0;n<3**5;n++) {
    const indices=Array.from(n.toString(3).padStart(5,"0"),Number);
    const jobs=indices.map((k,i)=>{
      const slot=rows[i][k], prior=rows[i][old[i]-1];
      const start=Number(slot[1]);
      const fee=Number(slot!==prior)+Number(slot[0]!==prior[0]);
      return {start,slot,fee,crew:slot[0],x:Number(pos[i]),finish:start+Number(len[i])};
    });
    if (jobs.some(j=>j.finish>end || j.slot===off)) continue;
    if (jobs[chain[1]-1].start-jobs[chain[0]-1].finish<lag) continue;
    const conflict=jobs.some(a=>jobs.some(b=>a!==b && a.crew===b.crew &&
      Math.max(a.start-b.finish,b.start-a.finish)<gap+Math.abs(a.x-b.x)));
    if (conflict) continue;
    let dist=0;
    for (const job of jobs) {
      const earlier=jobs.filter(j=>j.crew===job.crew && j.start<job.start);
      const prev=earlier.find(j=>j.start===Math.max(...earlier.map(x=>x.start)));
      if (prev) dist+=Math.abs(job.x-prev.x);
    }
    const fee=jobs.reduce((s,j)=>s+j.fee,0);
    const ranks=indices.map(i=>i+1);
    feasible.push({plan:ranks.join(""),fee,dist,worst:Math.max(...ranks),
      sum:ranks.reduce((a,b)=>a+b)});
  }
  return feasible;
}

test("r2 reschedule has a unique optimum or no feasible plan for every visible workflow",()=>{
  const decisive=new Set();
  for (const c of task.cases) {
    const input=read(c);
    assert.equal(input.menus.length,5);
    for (const row of input.menus) {
      assert.match(row,/^[ABC][1-9]( [ABC][1-9]){2}$/);
      assert.equal(new Set(row.split(" ")).size,3);
    }
    let options=enumerate(input);
    if (!options.length) {
      assert.deepEqual(c.answer,{plan:"WAIT",fee:0,dist:0});
      continue;
    }
    assert.ok(options.length>=2);
    for (const key of ["worst","fee","dist","sum","plan"]) {
      const min=Math.min(...options.map(x=>Number(x[key])));
      const kept=options.filter(x=>Number(x[key])===min);
      if (kept.length<options.length) decisive.add(key);
      options=kept;
    }
    assert.equal(options.length,1);
    const [{plan,fee,dist}]=options;
    assert.deepEqual(c.answer,{plan,fee,dist},c.id);
  }
  for (const criterion of ["worst","fee","dist"]) assert.ok(decisive.has(criterion),criterion);
});

test("r2 reschedule keeps four one-fact pairs per family and separate refresh and WAIT pairs",()=>{
  assert.deepEqual(reschedule(),task);
  assert.equal(task.id,"v4-reschedule");
  assert.equal(task.cases.length,32);
  assert.equal(new Set(task.cases.map(c=>c.id)).size,32);
  assert.equal(task.cases.reduce((n,c)=>n+1+c.steps.length,0),40);
  for (const c of task.cases) {
    assert.ok(Buffer.byteLength(task.instructions+c.input)+90<=1050);
    assert.ok(Buffer.byteLength(JSON.stringify(c.answer))<=55);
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
      } else assert.ok([...a.answer.plan].filter((r,i)=>r!==b.answer.plan[i]).length>=2);
    }
    assert.equal(waits,1);
    assert.equal(refreshes,1);
  }
});
