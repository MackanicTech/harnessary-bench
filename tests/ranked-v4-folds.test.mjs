import test from "node:test";
import assert from "node:assert/strict";
import {panel} from "../lib/ranked-v4/r2/panel.mjs";
import {panel as next} from "../lib/ranked-v4/r3/panel.mjs";
import {panel as mixed} from "../lib/ranked-v4/r4/panel.mjs";
import fourth from "../registry/ranked-panel-v4-pilot-r4.json" with {type:"json"};
import {panel as previous} from "../lib/ranked-v4/panel.mjs";
import manifest from "../registry/ranked-panel-v4-pilot-r2.json" with {type:"json"};
import third from "../registry/ranked-panel-v4-pilot-r3.json" with {type:"json"};
import first from "../registry/ranked-panel-v4-pilot.json" with {type:"json"};

test("R2 keeps the frozen scorer and four fresh balanced samples",()=>check(panel(),manifest,[previous()]));
test("R3 keeps the frozen scorer and four fresh balanced samples",()=>check(next(),third,[previous(),panel()]));

test("R4 includes every reserved pair once with equal source weights and unchanged answers",()=>{
  const data=mixed(), sources=[panel(),next()];
  check(data,fourth,[previous()]);
  for (const task of data.tasks) {
    const originals=sources.map(s=>s.tasks.find(t=>t.id===task.id));
    const expected=originals.flatMap(o=>o.samples.slice(1,3).flat());
    assert.deepEqual(new Set(task.samples.flat()),new Set(expected));
    for (const ids of task.samples) {
      for (const o of originals) {
        const pairs=o.samples.flat().filter(id=>ids.includes(id));
        assert.equal(pairs.length,2);
        for (const c of o.cases.filter(c=>pairs.includes(c.pairId))) {
          const current=task.cases.find(v=>v.id===c.id);
          assert.ok(current.input.endsWith(c.input));
          assert.deepEqual({...current,input:c.input},c);
          const printed=task.instructions+"\n\n"+current.input;
          for (const rule of o.instructions.split("\n")) assert.ok(printed.includes(rule));
        }
      }
    }
  }
});

function check(data,manifest,earlier) {
  assert.equal(manifest.scorerSha256,first.scorerSha256);
  assert.deepEqual(manifest.previous,first.previous);
  for (const [k,v] of Object.entries(manifest.full)) assert.ok(v<=manifest.previous[k],k);
  for (const fold of manifest.folds) {
    assert.equal(fold.cases,40);
    assert.equal(fold.requests,44);
  }
  const old=new Set(earlier.flatMap(p=>p.tasks.flatMap(t=>t.cases.map(c=>c.input))));
  assert.equal(data.tasks.length,5);
  assert.equal(new Set(data.tasks.flatMap(t=>t.cases.map(c=>c.id))).size,160);
  for (const t of data.tasks) {
    const all=t.samples.flat();
    assert.equal(t.samples.length,4);
    assert.equal(all.length,16);
    assert.deepEqual(new Set(all),new Set(t.cases.map(c=>c.pairId)));
    assert.ok(t.cases.every(c=>!old.has(c.input)));
    for (const ids of t.samples) {
      const group=t.cases.filter(c=>ids.includes(c.pairId));
      assert.equal(group.length,8);
      assert.equal(new Set(group.map(c=>c.scenario)).size,4);
      const workflow=["v4-inventory","v4-reschedule"].includes(t.id);
      assert.equal(group.filter(c=>c.steps?.length).length,workflow?2:0);
      assert.equal(group.filter(c=>c.answer.plan==="WAIT").length,t.id==="v4-reschedule"?1:0);
    }
  }
}

// Derive the fixed point of the void relationships by enumerating surviving
// sets, independently of the generator's reverse publication pass.
function claim(input) {
  const [claimLine,header,...body]=input.split("\n");
  const [,area,,units,,loss,,file,,appeal]=claimLine.split(" ");
  assert.equal(header,"ID pub from thru area rank rate cap void");
  const rows=body.map(line=>{
    const [id,pub,start,end,scope,rank,rate,cap,voids]=line.split(" ");
    return {id,pub:+pub,start:+start,end:+end,scope,rank:+rank,rate:+rate,cap:+cap,voids};
  });
  assert.equal(new Set(rows.map(row=>row.pub)).size,10);
  assert.equal(new Set(rows.map(row=>row.id)).size,10);
  for (const row of rows) {
    if (row.voids==="-") continue;
    for (const id of row.voids) assert.ok(rows.some(r=>r.id===id && r.pub<row.pub));
  }
  function settle(at) {
    const eligible=rows.filter(r=>r.pub<=at && r.start<=loss && r.end>=loss && [area,"*"].includes(r.scope));
    const consistent=[];
    for (let mask=0;mask<2**eligible.length;mask++) {
      const live=eligible.filter((_,i)=>mask&(1<<i));
      const voids=live.map(r=>r.voids).join("");
      if (eligible.every(r=>live.includes(r)!==voids.includes(r.id))) consistent.push(live);
    }
    assert.equal(consistent.length,1);
    const sorted=consistent[0].sort((a,b)=>b.rank-a.rank ||
      Number(b.scope===area)-Number(a.scope===area) || b.pub-a.pub);
    const rate=sorted.find(r=>Number.isFinite(r.rate)), cap=sorted.find(r=>Number.isFinite(r.cap));
    return {pay:Math.min(units*rate.rate,cap.cap),ids:rate.id+cap.id};
  }
  const a=settle(+file), b=settle(+appeal);
  return {file:a.pay,appeal:b.pay,cite:a.ids+b.ids};
}

test("all printed R2 notices yield exactly one award at each cutoff",()=>{
  const {cases}=panel().tasks.find(t=>t.id==="v4-evidence");
  for (const [a,b] of Map.groupBy(cases,c=>c.pairId).values()) {
    const left=a.input.split(/\s+/), right=b.input.split(/\s+/);
    assert.equal(left.length,right.length);
    assert.equal(left.filter((s,i)=>right[i]!==s).length,1);
    assert.ok(a.answer.file!==b.answer.file || a.answer.appeal!==b.answer.appeal);
    for (const c of [a,b]) assert.deepEqual(claim(c.input),c.answer,c.id);
  }
});

function household(input) {
  const [info,header,one,two,...notices]=input.split("\n");
  assert.equal(header,"claim area units loss");
  const [,limit,,file,,appeal]=info.split(" ");
  const [a,b]=[one,two].map(line=>{
    const [,area,units,loss]=line.split(" ");
    const data=["area",area,"units",units,"loss",loss,"file",file,"appeal",appeal];
    return {...claim([data.join(" "),...notices].join("\n")),loss:+loss};
  });
  function distribute(period) {
    const due=[a[period],b[period]];
    let excess=Math.max(0,due[0]+due[1]-Number(limit));
    for (const i of a.loss<=b.loss ? [1,0] : [0,1]) {
      const reduction=Math.min(excess,due[i]);
      due[i]-=reduction;
      excess-=reduction;
    }
    return due;
  }
  const cite=a.cite.slice(0,2)+b.cite.slice(0,2)+a.cite.slice(2)+b.cite.slice(2);
  return {file:distribute("file"),appeal:distribute("appeal"),cite};
}

test("R3 reconciles both household payments and eight citations from the printed rows",()=>{
  const {cases}=next().tasks.find(t=>t.id==="v4-evidence");
  for (const [a,b] of Map.groupBy(cases,c=>c.pairId).values()) {
    const left=a.input.split(/\s+/), right=b.input.split(/\s+/);
    assert.equal(left.length,right.length);
    assert.equal(left.filter((s,i)=>right[i]!==s).length,1);
    for (const c of [a,b]) assert.deepEqual(household(c.input),c.answer,c.id);
    assert.notEqual(a.answer.cite,b.answer.cite);
    assert.ok(["file","appeal"].some(k=>a.answer[k].every((n,j)=>n!==b.answer[k][j])));
  }
});
