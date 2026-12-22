// Divide the entire panel into disjoint samples before any model sees it.
import {rng} from "../../challenges-v3/random.mjs";
import {coding} from "./coding.mjs";
import {reschedule} from "./reschedule.mjs";
import {evidence} from "./evidence.mjs";
import {inventory} from "../inventory.mjs";
import {dispatch} from "./dispatch.mjs";
import {limit} from "../panel.mjs";

export const revision="v4-pilot-2";
const concise="Work concisely. Aim for at most 100 tokens of analysis. Do not explain your answer.";

export function prepare(task,revision) {
  const {id,cases}=task, seed=revision+"/"+id;
  const pairs=Map.groupBy(cases,c=>c.pairId);
  const families=Map.groupBy([...pairs.values()],p=>p[0].scenario);
  if (pairs.size!==16 || families.size!==4 || cases.length!==32 || new Set(cases.map(c=>c.id)).size!==32)
    throw Error("Unbalanced task "+id);
  for (const pair of pairs.values()) {
    const [a,b]=pair;
    if (pair.length!==2 || a.scenario!==b.scenario || JSON.stringify(a.answer)===JSON.stringify(b.answer) ||
        (a.steps?.length??0)!==(b.steps?.length??0) || (a.steps?.length??0)>1)
      throw Error("Invalid contrast in "+id);
  }
  const samples=Array.from({length:4},()=>[]);
  // Rotate the lookup and deferral strata across families so each sample
  // sees exactly one lookup pair per workflow and one infeasible booking.
  let offset=0;
  for (const [scenario,group] of [...families].sort(([a],[b])=>a<b?-1:1)) {
    if (group.length!==4) throw Error("Unequal family sizes");
    const kind=pair=>pair[0].steps?.length ? 0 : pair.some(c=>c.answer.plan==="WAIT") ? 1 : 2;
    const ordered=rng(seed+"/sample/"+scenario).shuffle(group).sort((a,b)=>kind(a)-kind(b));
    ordered.forEach(([c],i)=>samples[(i+offset)%4].push(c.pairId));
    offset++;
  }
  return {...task,instructions:task.instructions+"\n"+concise,
    cases:rng(seed+"/order").shuffle(cases),samples};
}

export function panel() {
  const tasks=[coding(),reschedule(),evidence(),inventory("v4-r2-inventory"),dispatch()].map(t=>prepare(t,revision));
  return {revision,limit,tasks};
}
