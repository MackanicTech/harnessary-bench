import {rng} from "../../challenges-v3/random.mjs";
import {draft,notices,resolve} from "../r2/evidence.mjs";

const instructions=[
  "Recalculate two claims from scratch at file and again at appeal. For each claim use only notices published by that cutoff (pub), covering its loss day (from to thru inclusive) and matching its area or *.",
  "Process these newest pub first, skipping voided rows. A surviving row voids each listed older ID, even a voiding row. A skipped row does nothing. Voids apply only within this claim and cutoff.",
  "For rate and cap separately ignore dashes. Highest rank wins, then exact area over *, then latest pub. Each award is min(units*rate,cap).",
  "At each cutoff pay from one fresh household limit. Earlier loss first (A wins ties), then the other claim. Never exceed the remaining limit.",
  'Only JSON {"file":[A,B],"appeal":[A,B],"cite":"abcdefgh"}. Give integer payments in A,B order. Replace abcdefgh with eight IDs, rate then cap for file A, file B, appeal A, appeal B. Repeat IDs as needed even if unpaid.'
].join("\n");

function adjudicate(a,b,limit) {
  function period(clock) {
    const claims=[resolve(a,clock),resolve({...b,rows:a.rows},clock)];
    const pay=claims.map(c=>c.pay);
    const first=Number(b.loss<a.loss);
    pay[first]=Math.min(limit,pay[first]);
    pay[1-first]=Math.min(limit-pay[first],pay[1-first]);
    return {pay,ids:claims[0].ids+claims[1].ids};
  }
  const f=period(a.file), p=period(a.appeal);
  return {file:f.pay,appeal:p.pay,cite:f.ids+p.ids};
}

function make(scenario,i) {
  const seed="v4-r3/evidence/"+scenario+"/"+i;
  const r=rng(seed), labels=rng(seed+"/labels"), pairId=labels.token(10);
  for (let n=0;n<5000;n++) {
    const twins=draft(r,scenario), a=twins[0];
    const b={loss:a.loss+r.int(-2,2),area:r.pick("EW"),units:r.int(4,9)};
    const limit=r.int(32,65);
    if (!twins.some(c=>resolve(c,c.appeal).ids!==resolve(c,c.appeal,true).ids)) continue;
    const answers=twins.map(c=>adjudicate(c,b,limit));
    const [x,y]=answers;
    if (x.cite===y.cite || !["file","appeal"].some(k=>x[k].every((v,j)=>v!==y[k][j]))) continue;
    if (answers.some(c=>new Set(c.cite).size<4 || c.file.join()===c.appeal.join())) continue;
    if (!answers.some(c=>[c.file,c.appeal].some(([u,v])=>u+v===limit))) continue;
    const claim=c=>[c.area,c.units,c.loss].join(" ");
    return r.shuffle(twins.map((c,j)=>({
      scenario,pairId,id:"v4-r3-evidence-"+labels.token(10),answer:answers[j],
      input:["limit "+limit+" file "+c.file+" appeal "+c.appeal,
        "claim area units loss","A "+claim(c),"B "+claim(b),
        notices(rng(seed+"/order").shuffle(c.rows))].join("\n")
    })));
  }
  throw Error("Missing linked household contrast "+seed);
}

export function evidence() {
  const cases=["service","publication","venue","rescission"].flatMap(s=>[0,1,2,3].flatMap(i=>make(s,i)));
  return {id:"v4-evidence",title:"Reconcile two claims under one household limit",instructions,cases};
}
