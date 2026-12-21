import test from "node:test";
import assert from "node:assert/strict";
import {panel} from "../lib/ranked-v4/panel.mjs";
import {evidence} from "../lib/ranked-v4/evidence.mjs";

function parse(input) {
  const [facts,header,...lines]=input.split("\n");
  const [,area,units,file,appeal]=facts.match(/^area ([EW]) units (\d+) file (\d+) appeal (\d+)$/);
  assert.equal(header,"ID day area rank rate cap void");
  const rows=lines.map(line=>{
    const [,id,day,scope,rank,rate,cap,voids]=line.match(
      /^([A-Z]) (\d+) ([EW*]) (\d+) (\d+|-) (\d+|-) ([A-Z]+|-)$/);
    return {id,day:+day,scope,rank:+rank,rate:+rate,cap:+cap,voids:voids==="-"?"":voids};
  });
  assert.equal(rows.length,9);
  for (const key of ["day","id"]) assert.equal(new Set(rows.map(r=>r[key])).size,rows.length);
  for (const row of rows) {
    for (const target of row.voids) assert.ok(rows.find(r=>r.id===target)?.day<row.day);
    assert.equal(new Set(row.voids).size,row.voids.length);
  }
  assert.ok(+file<+appeal);
  return {area,units:+units,file:+file,appeal:+appeal,rows};
}

// Enumerate all subsets of the eligible rows. Every excluded row must
// be blocked by a member, and no member may be blocked by another member.
// This checks the printed evidence independently of the generator's scan.
function audit({area,units,rows},day) {
  const eligible=rows.filter(r=>r.day<=day && [area,"*"].includes(r.scope));
  const solutions=[];
  for (let mask=0;mask<2**eligible.length;mask++) {
    const chosen=eligible.filter((r,i)=>mask & (1<<i));
    const voided=chosen.map(r=>r.voids).join("");
    if (eligible.every(r=>chosen.includes(r)!==voided.includes(r.id))) solutions.push(chosen);
  }
  assert.equal(solutions.length,1);
  function winner(field) {
    const candidates=solutions[0].filter(r=>Number.isInteger(r[field]));
    const best=candidates.filter(a=>candidates.every(b=>a.rank>b.rank || a.rank===b.rank && a.day>=b.day));
    assert.equal(best.length,1);
    return {row:best[0],tie:candidates.some(b=>b!==best[0] && b.rank===best[0].rank)};
  }
  const rate=winner("rate"), cap=winner("cap");
  const subtotal=rate.row.rate*units;
  return {pay:subtotal<cap.row.cap ? subtotal : cap.row.cap,ids:rate.row.id+cap.row.id,
    tie:rate.tie||cap.tie,clamped:subtotal>cap.row.cap};
}

test("each printed file and appeal has one consistent live set and one winner per term",()=>{
  let ties=0,clamped=0;
  const cases=evidence().cases;
  for (const c of cases) {
    const parsed=parse(c.input);
    const f=audit(parsed,parsed.file), a=audit(parsed,parsed.appeal);
    assert.deepEqual(c.answer,{file:f.pay,appeal:a.pay,cite:f.ids+a.ids});
    if (a.tie||f.tie) ties++;
    if (a.clamped!==f.clamped) clamped++;
  }
  assert.ok(ties>0 && clamped>0);
});

test("venue, deadline, priority and reversal contrasts change one visible fact and the payout",()=>{
  const task=evidence();
  assert.deepEqual(task,evidence());
  assert.equal(task.cases.length,32);
  for (const k of ["id","input"]) assert.equal(new Set(task.cases.map(c=>c[k])).size,32);
  const pairs=Object.groupBy(task.cases,c=>c.pairId);
  assert.equal(Object.keys(pairs).length,16);
  const counts={venue:0,deadline:0,priority:0,reversal:0};
  for (const pair of Object.values(pairs)) {
    assert.equal(pair.length,2);
    const [a,b]=pair;
    assert.equal(a.scenario,b.scenario);
    counts[a.scenario]++;
    const left=a.input.split(/\s+/), right=b.input.split(/\s+/);
    assert.equal(left.length,right.length);
    assert.equal(left.filter((v,i)=>v!==right[i]).length,1);
    const first=parse(a.input), second=parse(b.input);
    if (a.scenario==="venue") assert.notEqual(first.area,second.area);
    if (a.scenario==="deadline") assert.equal(Math.abs(first.file-second.file)+Math.abs(first.appeal-second.appeal),1);
    if (a.scenario==="priority") assert.ok(first.rows.some((r,i)=>r.rank!==second.rows[i].rank));
    if (a.scenario==="reversal") assert.ok(first.rows.some((r,i)=>r.voids!==second.rows[i].voids));
    assert.notEqual(a.answer.cite,b.answer.cite);
    assert.ok(a.answer.file!==b.answer.file || a.answer.appeal!==b.answer.appeal);
  }
  assert.deepEqual(counts,{venue:4,deadline:4,priority:4,reversal:4});
});

test("single-turn evidence stays within the v3 reference prompt and response budgets",()=>{
  // V3 registry 7643f933, including the two newlines before each case.
  const next=panel().tasks.find(t=>t.id==="v4-evidence");
  const bytes=(task,fn)=>task.cases.reduce((n,c)=>n+Buffer.byteLength(fn(c)),0);
  assert.ok(bytes(next,c=>next.instructions+"\n\n"+c.input)<=24936);
  assert.ok(bytes(next,c=>JSON.stringify(c.answer))<=1448);
});
