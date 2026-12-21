import {changedRows, refresh, workflows} from "../workflow.mjs";

const id = "v4-reschedule";
const families = ["handoff", "turnaround", "shift", "outage"];
const numbers = [1,2,3,4,5,6];
const slots = [..."ABC"].flatMap(crew => Array.from({length:9}, (_,i) => crew+(i+1)));

const instructions = [
  refresh,
  "Select one crew+start per job from menus ranked 1-4 left to right (A3 means crew A at time 3). For jobs 1-6, pos,len,old give position,duration,old rank as one digit per job. Finish=start+duration <= end. Exclude exact slot off (- none).",
  "For chain XY, job Y starts >= job X finish + lag. Jobs listed in kit (e.g. 136 for jobs 1,3,6) share one instrument even across crews. Their work intervals cannot overlap, but one may start when another finishes.",
  "On each crew, next start >= previous finish + gap + distance (absolute position difference). No depot legs.",
  "Fee per job compared to old: unchanged 0, time change only 1, crew change 2. Minimize worst rank, total fee, total distance, rank sum, then plan alphabetically, in order.",
  'Return totals {"plan":"<6 rank digits in job order>","fee":<int>,"dist":<int>}. Impossible: {"plan":"WAIT","fee":0,"dist":0}.'
].join("\n");

function solve({menus,pos,len,old,end,off,chain,lag,gap,kit}) {
  const [before,after]=[...chain].map(n=>Number(n)-1);
  const choices=menus.map((menu,i)=>{
    const options=menu.split(" "), prior=options[old[i]-1];
    return options.map((slot,j)=>{
      const start=Number(slot[1]), crew=slot[0];
      return {slot,crew,start,finish:start+Number(len[i]),rank:j+1,
        pos:Number(pos[i]),kit:kit.includes(String(i+1)),
        fee:slot===prior ? 0 : crew===prior[0] ? 1 : 2};
    }).filter(job=>job.slot!==off && job.finish<=end);
  });
  const jobs=[], plans=[];
  function search(plan,worst,fee,sum) {
    const i=plan.length;
    if (i===menus.length) {
      let dist=0;
      const previous={};
      for (const job of jobs.toSorted((a,b)=>a.start-b.start)) {
        const last=previous[job.crew];
        if (last) dist+=Math.abs(job.pos-last.pos);
        previous[job.crew]=job;
      }
      plans.push({worst,sum,plan,fee,dist});
      return;
    }
    for (const job of choices[i]) {
      if (i===after && jobs[before] && job.start<jobs[before].finish+lag) continue;
      if (i===before && jobs[after] && jobs[after].start<job.finish+lag) continue;
      // Pairwise travel checks are valid for any intervening stops on a line.
      if (jobs.some(other=>{
        const idle=Math.max(job.start-other.finish,other.start-job.finish);
        if (job.kit && other.kit && idle<0) return true;
        return job.crew===other.crew && idle<gap+Math.abs(job.pos-other.pos);
      })) continue;
      jobs.push(job);
      search(plan+job.rank,Math.max(worst,job.rank),fee+job.fee,sum+job.rank);
      jobs.pop();
    }
  }
  search("",0,0,0);
  plans.sort((a,b)=>a.worst-b.worst || a.fee-b.fee || a.dist-b.dist ||
    a.sum-b.sum || Number(a.plan)-Number(b.plan));
  const [best,next]=plans;
  if (!best) return {count:0,answer:{plan:"WAIT",fee:0,dist:0}};
  const {plan,fee,dist}=best;
  const close=next?.worst===best.worst && next.fee<=fee+1;
  return {count:plans.length,close,answer:{plan,fee,dist}};
}

function generate(scenario,index,{int,shuffle}) {
  const defer=index===(families.indexOf(scenario)+1)%4;
  const digits=(lo,hi)=>numbers.map(()=>int(lo,hi)).join("");
  for (let tries=0;tries<5000;tries++) {
    const menus=numbers.map(()=>shuffle(slots).slice(0,4).join(" "));
    const a={menus,pos:digits(0,2),len:digits(1,3),old:digits(1,4),
      end:int(9,11),off:"-",chain:shuffle(numbers).slice(0,2).join(""),
      kit:shuffle(numbers).slice(0,3).sort().join(""),
      lag:int(0,2),gap:scenario==="turnaround"?0:int(0,1)};
    const first=solve(a);
    if (first.count<8 || !first.close || !first.answer.fee || !first.answer.dist) continue;
    const b={...a};
    switch (scenario) {
      case "handoff": b.lag++; break;
      case "turnaround": b.gap++; break;
      case "shift": b.end--; break;
      case "outage": {
        const row=int(0,5);
        b.off=menus[row].split(" ")[first.answer.plan[row]-1];
        break;
      }
    }
    const second=solve(b);
    if (defer ? second.count!==0 : second.count<4 || !second.close) continue;
    if (changedRows(first.answer.plan,second.answer.plan)<3) continue;
    // The shared instrument must change at least one optimum or block a plan.
    if (solve({...a,kit:""}).answer.plan===first.answer.plan &&
        solve({...b,kit:""}).answer.plan===second.answer.plan) continue;
    return [{state:a,answer:first.answer},{state:b,answer:second.answer}];
  }
  throw Error("Failed to generate "+scenario+" contrast "+index);
}

export function reschedule() {
  return {id,title:"Replan visits with crew travel and a shared instrument",instructions,
    cases:workflows(id+"-r3",families,generate)};
}
