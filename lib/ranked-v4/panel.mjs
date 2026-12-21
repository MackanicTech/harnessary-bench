// Isolated calibration candidate. Nothing in this file registers a public score.
import {rng} from "../challenges-v3/random.mjs";
import {coding} from "./coding.mjs";
import {reschedule} from "./reschedule.mjs";
import {evidence} from "./evidence.mjs";
import {inventory} from "./inventory.mjs";
import {dispatch} from "./dispatch.mjs";

export const revision="v4-pilot-1";
export const limit=8192;
const concise="Work concisely. Aim for at most 100 tokens of analysis. Do not explain your answer.";

// Select one pair per scenario before observing any responses. One of four
// scenarios in each workflow exercises the two-turn path in the pilot.
function prepare(task) {
  const {id,cases}=task, pairs=Map.groupBy(cases,c=>c.pairId);
  const families=Map.groupBy([...pairs.values()],p=>p[0].scenario);
  const workflow=["v4-reschedule","v4-inventory"].includes(id);
  const pilot=[];
  if (pairs.size!==16 || families.size!==4 || new Set(cases.map(c=>c.id)).size!==32)
    throw Error("Expected 16 unique pairs in four families: "+id);
  let family=0;
  for (const group of families.values()) {
    if (group.length!==4) throw Error("Unbalanced families");
    const lookup=workflow && family===0;
    const eligible=group.filter(([c])=>!!c.steps?.length===lookup);
    if (!eligible.length) throw Error("Missing pilot path");
    pilot.push(rng(revision+"/"+id+"/sample/"+family++).pick(eligible)[0].pairId);
  }
  for (const pair of pairs.values()) {
    const [a,b]=pair;
    if (pair.length!==2 || a.scenario!==b.scenario || JSON.stringify(a.answer)===JSON.stringify(b.answer) ||
        (a.steps?.length??0)!==(b.steps?.length??0) || (a.steps?.length??0)>Number(workflow))
      throw Error("Invalid contrast in "+id);
  }
  const instructions=task.instructions+"\n"+concise;
  return {...task,instructions,pilot,cases:rng(revision+"/"+id+"/order").shuffle(cases)};
}

export function panel() {
  return {revision,limit,tasks:[coding,reschedule,evidence,inventory,dispatch].map(build=>prepare(build()))};
}
