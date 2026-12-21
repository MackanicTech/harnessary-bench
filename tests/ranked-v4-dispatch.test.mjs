import test from "node:test";
import assert from "node:assert/strict";
import {dispatch,plans} from "../lib/ranked-v4/dispatch.mjs";

// Simulate one tick at a time rather than applying the generator's recurrence.
function score(world,red,blue) {
  function drive(route,start) {
    let minute=start, position=0, miles=0, late=0;
    for (const id of route) {
      const s=world.stops[id];
      while (position!==s.pos) {
        position+=Math.sign(s.pos-position);
        miles++;
        minute++;
      }
      while (minute<s.open) minute++;
      minute++;
      if (minute>s.due) late+=(minute-s.due)*s.rate;
    }
    return [late,miles];
  }
  const [r,rd]=drive(red,0),[b,bd]=drive(blue,0);
  const worst=Math.max(drive(red,world.delay.red)[0]+b,r+drive(blue,world.delay.blue)[0]);
  return [worst, r+b, rd+bd,red,blue];
}

const routes=["XAB CD","AXB CD","ABX CD","AB XCD","AB CXD","AB CDX"];
test("dispatch independently replays all three conditions on every legal plan",()=>{
  for (const c of dispatch().cases) {
    const world=JSON.parse(c.input);
    const scores=routes.map(s=>score(world,...s.split(" "))).sort((a,b)=>{
      for (let i=0;i<a.length;i++) if (a[i]!==b[i]) return a[i]<b[i]?-1:1;
      return 0;
    });
    const [worst,clear,,red,blue]=scores[0];
    assert.deepEqual(c.answer,{red,blue,worst,clear});
    assert.deepEqual(plans(world).map(p=>[p.worst,p.clear,p.distance,p.red,p.blue]),scores);
  }
});

test("dispatch twins change a single number by one, forcing a routing change",()=>{
  const {cases}=dispatch();
  for (const [a,b] of Map.groupBy(cases,c=>c.pairId).values()) {
    const numbers=c=>c.input.match(/\d+/g).map(Number);
    assert.equal(a.input.replace(/\d+/g,"?"),b.input.replace(/\d+/g,"?"));
    const second=numbers(b);
    assert.equal(numbers(a).reduce((n,v,i)=>n+Math.abs(v-second[i]),0),1);
    assert.notEqual(a.answer.red+"/"+a.answer.blue,b.answer.red+"/"+b.answer.blue);
  }
});
