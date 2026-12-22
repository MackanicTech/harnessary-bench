// Combine whole, unused strata. No scores or model responses enter selection.
import {panel as second} from "../r2/panel.mjs";
import {panel as third} from "../r3/panel.mjs";
import {rng} from "../../challenges-v3/random.mjs";

export const revision="v4-pilot-4";
const titles={
  "v4-coding":"Repair Python state transitions and predict a trace",
  "v4-reschedule":"Repair a schedule under resource constraints",
  "v4-evidence":"Determine awards and cite the governing notices"
};

function combine(a,b) {
  if (a.id!==b.id) throw Error("Mismatched tasks");
  // The source samples have the same lookup and WAIT positions. Alternate
  // their scenario slots and use the complementary slots in the next fold.
  const sources=[a,b], samples=[];
  for (const n of [1,2]) {
    for (const phase of [0,1]) {
      samples.push(a.samples[n].map((_,i)=>sources[(i+phase)%2].samples[n][i]));
    }
  }
  const selected=new Set(samples.flat());
  const mixed=a.instructions!==b.instructions;
  // Keep the common brevity guidance and put each problem's local rules next
  // to its data. The model sees no source, fold or difficulty label.
  const guidance=a.instructions.split("\n").at(-1);
  const cases=sources.flatMap(t=>{
    const rules=t.instructions.split("\n");
    if (rules.pop()!==guidance) throw Error("Inconsistent response guidance");
    return t.cases.filter(c=>selected.has(c.pairId)).map(c=>mixed ?
      {...c,input:rules.join("\n")+"\n\n"+c.input} : c);
  });
  if (selected.size!==16 || cases.length!==32 || new Set(cases.map(c=>c.id)).size!==32)
    throw Error("Incomplete mixed sample");
  return {id:a.id,title:titles[a.id]??a.title,instructions:mixed?guidance:a.instructions,
    cases:rng(revision+"/"+a.id).shuffle(cases),samples};
}

export function panel() {
  const a=second(), b=third();
  if (a.limit!==b.limit) throw Error("Inconsistent token budgets");
  return {revision,limit:a.limit,tasks:a.tasks.map((t,i)=>combine(t,b.tasks[i]))};
}
