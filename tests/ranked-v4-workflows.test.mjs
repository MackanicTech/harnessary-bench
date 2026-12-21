import test from "node:test";
import assert from "node:assert/strict";
import {inventory} from "../lib/ranked-v4/inventory.mjs";
import {reschedule} from "../lib/ranked-v4/reschedule.mjs";

function replay(c) {
  const {ticket, ...world} = JSON.parse(c.input);
  assert.equal(c.steps.length, ticket ? 1 : 0);
  if (ticket) {
    const [{call, result}] = c.steps;
    assert.deepEqual(call, {name:"refresh", arguments:{ticket}});
    const keys = Object.keys(result);
    assert.equal(keys.length, 1);
    assert.ok(!(keys[0] in world));
    Object.assign(world, result);
  }
  return world;
}

const differences = (a,b) => [...a].filter((v,i) => v !== b[i]).length;
const families = {
  "v4-reschedule": {closure:["closed"], confirmation:["lock"], handoff:["lag"], turnaround:["spacing"]},
  "v4-inventory": {shortage:["E","W"], rush:["rush"], link:["link"], freight:["fee"]},
};

for (const make of [reschedule, inventory]) {
  const task = make();
  test(task.id + " keeps the same 16 contrasts and 40-request ceiling", () => {
    assert.deepEqual(make(), task);
    assert.equal(task.cases.length, 32);
    assert.equal(new Set(task.cases.map(c => c.id)).size, 32);
    assert.equal(task.cases.reduce((n,c) => n + 1 + c.steps.length, 0), 40);
    for (const c of task.cases) {
      assert.ok(task.instructions.length + c.input.length <= 850);
      assert.ok(JSON.stringify(c.answer).length <= 60);
      assert.ok(!c.input.includes(c.id) && !c.input.includes(c.pairId));
    }
    const pairs = Object.values(Object.groupBy(task.cases, c => c.pairId));
    assert.equal(pairs.length,16);
    for (const [scenario, fields] of Object.entries(families[task.id])) {
      const group = pairs.filter(([c]) => c.scenario === scenario);
      assert.equal(group.length,4);
      assert.equal(group.filter(([c]) => c.steps.length).length,1);
      for (const pair of group) {
        assert.equal(pair.length,2);
        const [a,b] = pair;
        assert.equal(b.scenario,scenario);
        assert.deepEqual(a.steps.map(s=>s.call), b.steps.map(s=>s.call));
        assert.equal(a.input === b.input, a.steps.length === 1);
        const x = replay(a), y = replay(b);
        assert.deepEqual(Object.keys(x).sort(), Object.keys(y).sort());
        const delta = Object.keys(x).filter(k => JSON.stringify(x[k]) !== JSON.stringify(y[k]));
        assert.equal(delta.length,1);
        assert.ok(fields.includes(delta[0]));
        if (scenario === "shortage") {
          const [short, long] = [x[delta[0]],y[delta[0]]].sort((s,t)=>s.length-t.length);
          assert.ok([...long].some(unit => long.replace(unit,"") === short));
        }
        assert.ok(differences(a.answer.plan ?? a.answer.ship, b.answer.plan ?? b.answer.ship) >= 2);
      }
    }
  });
}

// Audit all complete rank vectors from the visible state. No branch pruning
// or combined objective from the generator is used.
function bookings({menus, old, after, lock, lag, spacing, closed}) {
  const [x,y] = [...after].map(n => Number(n)-1);
  const possible = [];
  for (let code = 0; code < 81; code++) {
    const ranks = [...code.toString(3).padStart(4,"0")].map(d => Number(d)+1);
    const plan = ranks.join("");
    if (lock && old[lock-1] !== plan[lock-1]) continue;
    const slots = menus.map((m,i) => m.split(" ")[ranks[i]-1]);
    if (slots.includes(closed)) continue;
    if (+slots[x][1] + lag > +slots[y][1]) continue;
    let conflict = false;
    for (const crew of "ABC") {
      const starts = slots.filter(s=>s.startsWith(crew)).map(s=>Number(s[1])).sort();
      if (starts.some((hour,i) => i && hour < starts[i-1]+spacing)) conflict = true;
    }
    if (!conflict) possible.push({plan, moves:differences(plan,old), worst:Math.max(...ranks),
      total:ranks.reduce((n,r) => n+r,0)});
  }
  return possible;
}

test("booking chooses the unique optimum or defers the entire booking", () => {
  const deferred = [], ties = new Set();
  for (const c of reschedule().cases) {
    const state = replay(c);
    let plans = bookings(state);
    if (!plans.length) {
      assert.deepEqual(c.answer, {plan:"WAIT", moves:0});
      deferred.push(c.scenario);
      continue;
    }
    for (const field of ["worst","moves","total","plan"]) {
      if (new Set(plans.map(p=>p[field])).size > 1) ties.add(field);
      const minimum = plans.map(p => p[field]).reduce((a,b) => a < b ? a : b);
      plans = plans.filter(p=>p[field] === minimum);
    }
    assert.equal(plans.length,1);
    const [{plan,moves}] = plans;
    assert.deepEqual(c.answer, {plan,moves});
  }
  assert.deepEqual(deferred.sort(), Object.keys(families["v4-reschedule"]).sort());
  assert.deepEqual(ties, new Set(["worst","moves","total","plan"]));
});

// Recover the cheapest transfer from the imbalance of a complete assignment.
// A plan with two missing units cannot be repaired by the one allowed move.
function shipments(state) {
  const {orders,link,rush,fee} = state;
  const possible = [];
  for (let code=0; code<243; code++) {
    const ship = [...code.toString(3).padStart(5,"0")].map(d => "XWE"[d]).join("");
    if (ship[rush-1]==="X" || ship[link[0]-1] !== ship[link[1]-1]) continue;
    const balance = {E:{}, W:{}};
    const add = (d,c,n) => { balance[d][c] = (balance[d][c] ?? 0) + n; };
    for (const d of "EW") for (const c of state[d]) add(d,c,1);
    let net = 0;
    for (const [i,[value,kit]] of orders.entries()) {
      if (ship[i] === "X") continue;
      net += value;
      for (const part of kit) add(ship[i],part,-1);
    }
    const missing = [];
    for (const d of "EW") {
      for (const [part,n] of Object.entries(balance[d])) {
        for (let unit=n; unit<0; unit++) missing.push([d,part]);
      }
    }
    if (missing.length > 1) continue;
    let move = "-";
    if (missing.length) {
      const [[dest,part]] = missing;
      const src = dest === "E" ? "W" : "E";
      if (!(balance[src][part] > 0)) continue;
      move = src+part;
      net -= fee;
    }
    possible.push({ship,move,net});
  }
  return possible;
}

test("inventory balances both depots, charges the move and honors ties", () => {
  const directions = new Set(), linked = new Set(), ties = new Set();
  const cases=[undefined,"v4-r2-inventory","v4-r3-inventory"].flatMap(seed=>inventory(seed).cases);
  for (const c of cases) {
    const state = replay(c);
    assert.ok(state.fee > 0);
    const [a,b] = [...state.link].map(Number);
    assert.ok(a >= 1 && a < b && b <= 5);
    let options = shipments(state);
    const criteria = {
      net:p => p.net,
      shipped:p => p.ship.replaceAll("X","").length,
      local:p => Number(p.move === "-")
    };
    for (const [name, metric] of Object.entries(criteria)) {
      const scores = options.map(metric);
      if (new Set(scores).size > 1) ties.add(name);
      const highest = Math.max(...scores);
      options = options.filter(p => metric(p) === highest);
    }
    if (options.length > 1) ties.add("alphabetical");
    const first = options.map(p=>p.ship).sort()[0];
    const finalists = options.filter(p => p.ship === first);
    assert.equal(finalists.length,1);
    assert.deepEqual(c.answer, finalists[0]);
    directions.add(c.answer.move[0]);
    linked.add(c.answer.ship[a-1]);
  }
  assert.deepEqual(directions, new Set(["-","E","W"]));
  assert.deepEqual(linked, new Set(["E","W","X"]));
  assert.deepEqual(ties, new Set(["net","shipped","local","alphabetical"]));
});
