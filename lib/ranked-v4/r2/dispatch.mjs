import {rng} from "../../challenges-v3/random.mjs";

const instructions=[
  "Red visits A then B, blue C then D. Insert X into either route and Y into the other. Visit every stop once. Keep one plan for all conditions.",
  "Vans start at position 0 on a line. Travel minutes = absolute change in position. Service starts at max(arrival,open). At Y include X's finish time plus lag minutes in that maximum for digital clearance. Service takes 1 minute. Leave immediately. No return.",
  "Clear departures are both at minute 0. In the other two conditions, only red leaves at delay.red or only blue at delay.blue. A condition costs the sum over all six stops of rate times minutes finished past due, zero for on-time stops.",
  "Minimize worst cost over the three conditions, then clear cost, then total distance driven, then alphabetical red string then blue.",
  "Return only JSON with red and blue (three stop letters each in visit order without separators), worst and clear (integer costs)."
].join("\n");

// The sender of the clearance has no dependency on the second route.
function drive(stops,route,time,clearance) {
  let pos=0,cost=0,distance=0,release=0;
  for (const id of route) {
    const stop=stops[id], travel=Math.abs(pos-stop.pos);
    time=Math.max(time+travel,stop.open,id==="Y"?clearance:0)+1;
    if (id==="X") release=time;
    cost+=Math.max(0,time-stop.due)*stop.rate;
    distance+=travel;
    pos=stop.pos;
  }
  return {cost,release,distance};
}

function rank(a,b) {
  return a.worst-b.worst || a.clear-b.clear || a.distance-b.distance ||
    (a.red+a.blue<b.red+b.blue ? -1 : a.red+a.blue>b.red+b.blue ? 1 : 0);
}

function insert(base,job,i) {
  return base.slice(0,i)+job+base.slice(i);
}

export function plans({stops,delay,lag},useClearance=true) {
  const all=[];
  for (const sender of ["red","blue"]) {
    const receiver=sender==="red"?"blue":"red";
    for (let i=0;i<3;i++) for (let j=0;j<3;j++) {
      const route={red:insert("AB",sender==="red"?"X":"Y",i),
        blue:insert("CD",sender==="blue"?"X":"Y",j)};
      const first=drive(stops,route[sender],0,0);
      const late=drive(stops,route[sender],delay[sender],0);
      const second=(start,x)=>drive(stops,route[receiver],start,useClearance?x.release+lag:0);
      const normal=second(0,first),clear=first.cost+normal.cost;
      const worst=Math.max(clear,late.cost+second(0,late).cost,first.cost+second(delay[receiver],first).cost);
      all.push({...route,worst,clear,distance:first.distance+normal.distance});
    }
  }
  return all.sort(rank);
}

function routes(plan) {return plan.red+plan.blue;}

function makePair(prefix,scenario,index) {
  const seed="harnessary/"+prefix.replaceAll("-","/")+"/"+scenario+"/"+index;
  const r=rng(seed),labels=rng(seed+"/labels"),pairId=labels.token(10);
  for (let attempt=0;attempt<2000;attempt++) {
    const stops={};
    for (const id of "ABCDXY") {
      const pos=r.int(1,8),open=r.int(0,9);
      stops[id]={pos,open,due:Math.max(pos,open)+r.int(1,7),rate:r.int(1,4)};
    }
    if (new Set(Object.values(stops).map(s=>s.pos)).size<4) continue;
    const world={stops,delay:{red:r.int(1,5),blue:r.int(1,5)},lag:r.int(1,4)};
    const target=scenario==="lag"?world:scenario==="delay"?world.delay:stops[r.pick("ABCDXY")];
    const field=scenario==="delay"?r.pick(["red","blue"]):scenario;
    const pair=[];
    let gateMatters=false;
    for (let side=0;side<2;side++) {
      target[field]+=side;
      const [best,next]=plans(world);
      if (best.worst===0 || (best.worst===next.worst && best.clear===next.clear &&
          best.distance===next.distance)) break;
      if (side && routes(best)===routes(pair[0].answer)) break;
      if (!gateMatters) gateMatters=routes(plans(world,false)[0])!==routes(best);
      const {red,blue,worst,clear}=best;
      pair.push({scenario,pairId,input:JSON.stringify(world),answer:{red,blue,worst,clear}});
    }
    if (pair.length===2 && gateMatters) {
      return labels.shuffle(pair).map(c=>({...c,id:prefix+"-"+labels.token(10)}));
    }
  }
  throw Error("No contrasting clearance plans for "+seed);
}

export function dispatch(prefix="v4-r2-dispatch") {
  const cases=["lag","due","delay","open"].flatMap(s=>[0,1,2,3].flatMap(i=>makePair(prefix,s,i)));
  return {id:"v4-dispatch",title:"Route two vans with a shared clearance requirement",instructions,cases};
}
