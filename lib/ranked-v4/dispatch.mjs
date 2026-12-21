import {rng} from "../challenges-v3/random.mjs";

const instructions = [
  "Red must deliver A then B, blue C then D. Insert X into exactly one route, keeping its other stops in order. Use the same plan in all conditions.",
  "Each van drives from position 0 on a line. Travel takes the absolute change in position, in minutes. At each stop start at max(arrival,open), spend 1 minute, then leave immediately. Penalty = rate times minutes finished after due (zero if on time). No return.",
  "Clear: both leave at minute 0. Two other conditions: only red leaves at delay.red, or only blue at delay.blue. Each condition's cost is the sum of the five penalties.",
  "Minimize worst cost over the three conditions, then clear cost, then total distance driven, then alphabetical red string then blue (shorter prefix first).",
  'Return only JSON with red and blue (stop letters in order, no separators), worst and clear (integer costs).'
].join("\n");

function run(stops, route, minute) {
  let pos=0, distance=0, cost=0;
  for (const id of route) {
    const stop=stops[id], travel=Math.abs(pos-stop.pos);
    distance+=travel;
    minute=Math.max(minute+travel,stop.open)+1;
    cost+=Math.max(0,minute-stop.due)*stop.rate;
    pos=stop.pos;
  }
  return {distance,cost};
}

function rank(a,b) {
  return a.worst-b.worst || a.clear-b.clear || a.distance-b.distance ||
    (a.red<b.red ? -1 : a.red>b.red ? 1 : a.blue<b.blue ? -1 : a.blue>b.blue ? 1 : 0);
}

export function plans({stops,delay}) {
  const list=[];
  for (const van of ["red","blue"]) {
    for (let i=0;i<3;i++) {
      const route={red:"AB",blue:"CD"}, base=route[van];
      route[van]=base.slice(0,i)+"X"+base.slice(i);
      const r=run(stops,route.red,0), b=run(stops,route.blue,0);
      const clear=r.cost+b.cost;
      const worst=Math.max(clear,run(stops,route.red,delay.red).cost+b.cost,
        r.cost+run(stops,route.blue,delay.blue).cost);
      list.push({...route,worst,clear,distance:r.distance+b.distance});
    }
  }
  return list.sort(rank);
}

function makePair(random,scenario) {
  for (let attempt=0;attempt<2000;attempt++) {
    const stops={};
    for (const id of "ABCDX") {
      const pos=random.int(1,10);
      const open=random.int(0,10);
      stops[id]={pos,open,due:Math.max(pos,open)+random.int(1,8),rate:random.int(1,5)};
    }
    if (new Set(Object.values(stops).map(s=>s.pos)).size<4) continue;
    const world={stops,delay:{red:random.int(1,6),blue:random.int(1,6)}};
    const target=scenario==="delay" ? world.delay : stops[random.pick("ABCDX")];
    const field=scenario==="delay" ? random.pick(["red","blue"]) : scenario;
    const pair=[];
    for (let side=0;side<2;side++) {
      target[field]+=side;
      const [best,second]=plans(world);
      if (best.worst===0 || (best.worst===second.worst && best.clear===second.clear &&
          best.distance===second.distance)) break;
      const {red,blue,worst,clear}=best;
      pair.push({scenario,input:JSON.stringify(world),answer:{red,blue,worst,clear}});
    }
    if (pair.length===2 && ["red","blue"].some(k=>pair[0].answer[k]!==pair[1].answer[k])) return pair;
  }
  throw new Error("No contrasting dispatch plans for "+scenario);
}

export function dispatch() {
  const random=rng("harnessary/v4/dispatch/1"), ids=rng("v4/dispatch/ids");
  const cases=[];
  for (const scenario of ["due","delay","open","rate"]) {
    for (let i=0;i<4;i++) {
      const pairId=ids.token(10);
      for (const c of makePair(random,scenario)) cases.push({...c,id:"v4-dispatch-"+ids.token(10),pairId});
    }
  }
  return {id:"v4-dispatch",title:"Schedule a delivery under two delay risks",instructions,cases};
}
