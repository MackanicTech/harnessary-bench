import {changedRows, refresh, workflows} from "../workflow.mjs";

const id = "v4-reschedule";
const families = ["handoff", "turnaround", "shift", "outage"];
const slots = [..."ABC"].flatMap(crew => Array.from({length:9}, (_,i) => crew+(i+1)));

const instructions = [
  refresh,
  "Choose one crew+start per job from menus ranked 1-3 left to right. For jobs 1-5 pos,len,old give position,duration,old rank. Finish=start+duration <= end. Exclude exact slot off (- none). For chain XY, Y starts >= X finish + lag.",
  "On each crew, next start >= previous finish + gap + distance (absolute position difference). No depot legs.",
  "Fee per job: unchanged 0, time change only 1, crew change 2. Minimize worst rank, total fee, total distance, rank sum, then plan alphabetically, in order.",
  'Return totals {"plan":"<5 rank digits in job order>","fee":<int>,"dist":<int>}. Impossible: {"plan":"WAIT","fee":0,"dist":0}.'
].join("\n");

function schedule({menus,pos,len,old,end,off,chain,lag,gap}) {
  const [before,after]=[...chain].map(n=>Number(n)-1);
  const jobs=[];
  let best, count=0;
  function search(plan,worst,fee,sum) {
    const i=plan.length;
    if (i===menus.length) {
      if (jobs[after].start<jobs[before].finish+lag) return;
      const last={};
      let dist=0;
      for (const job of jobs.toSorted((a,b)=>a.start-b.start)) {
        const prev=last[job.crew];
        if (prev) {
          const travel=Math.abs(job.pos-prev.pos);
          if (job.start<prev.finish+gap+travel) return;
          dist+=travel;
        }
        last[job.crew]=job;
      }
      count++;
      // Five fees <= 10, four journeys <= 8 blocks, five ranks <= 15.
      // Depth-first rank order selects the first string if all scores tie.
      const key=((worst*11+fee)*9+dist)*16+sum;
      if (!best || key<best.key) best={key,answer:{plan,fee,dist}};
      return;
    }
    const options=menus[i].split(" ");
    for (const [j,slot] of options.entries()) {
      const crew=slot[0], start=Number(slot[1]), finish=start+Number(len[i]);
      if (slot===off || finish>end) continue;
      const rank=j+1;
      const add=rank===Number(old[i]) ? 0 : crew===options[Number(old[i])-1][0] ? 1 : 2;
      jobs.push({crew,start,finish,pos:Number(pos[i])});
      search(plan+rank,Math.max(worst,rank),fee+add,sum+rank);
      jobs.pop();
    }
  }
  search("",0,0,0);
  return {count,answer:best?.answer??{plan:"WAIT",fee:0,dist:0}};
}

function generate(scenario,index,{int,shuffle}) {
  // One deferral per family, distinct from the one pair with a refresh.
  const defer=index===(families.indexOf(scenario)+1)%4;
  const digits=(lo,hi)=>Array.from({length:5},()=>int(lo,hi)).join("");
  for (let tries=0;tries<2000;tries++) {
    const menus=Array.from({length:5},()=>shuffle(slots).slice(0,3).join(" "));
    const a={menus,pos:digits(0,2),len:digits(1,3),old:digits(1,3),
      end:int(9,11),off:"-",chain:shuffle([1,2,3,4,5]).slice(0,2).join(""),
      lag:int(0,2),gap:scenario==="turnaround"?0:int(0,1)};
    const first=schedule(a);
    if (first.count<3 || !first.answer.fee || !first.answer.dist) continue;
    const b={...a};
    switch (scenario) {
      case "handoff": b.lag++; break;
      case "turnaround": b.gap++; break;
      case "shift": b.end--; break;
      case "outage": {
        const row=int(0,4);
        b.off=menus[row].split(" ")[first.answer.plan[row]-1];
        break;
      }
    }
    const second=schedule(b);
    if (defer ? second.count!==0 : second.count<2) continue;
    if (changedRows(first.answer.plan,second.answer.plan)<2) continue;
    return [{state:a,answer:first.answer},{state:b,answer:second.answer}];
  }
  throw Error("Failed to generate "+scenario+" contrast "+index);
}

export function reschedule() {
  return {id,title:"Replan visits with crew travel and handoffs",instructions,
    cases:workflows(id+"-r2",families,generate)};
}
