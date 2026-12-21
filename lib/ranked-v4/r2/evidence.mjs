import {rng} from "../../challenges-v3/random.mjs";

const instructions = [
  "Compute aid independently at file and appeal. A row must be published by that cutoff (pub), cover the loss day (from to thru inclusive), and have the claim area or *.",
  "Process eligible rows newest pub first, skipping voided rows. A surviving row voids each listed older ID, even a voiding row. A skipped row does nothing.",
  "For rate and cap separately ignore dashes. Highest rank wins, then exact area over *, then latest pub. Pay min(units*rate,cap).",
  "Bare JSON only. Give file and appeal (integer payments), cite (one string of four IDs without separators, in order file rate, file cap, appeal rate, appeal cap, repeating IDs as needed)."
].join("\n");

export function resolve(c,clock,ignoreReversal=false) {
  const excluded=new Set(), winners={};
  for (const row of [...c.rows].reverse()) {
    if (row.pub>clock || row.from>c.loss || row.thru<c.loss ||
        (row.area!=="*" && row.area!==c.area) || excluded.has(row.id)) continue;
    for (const id of row.voids) {
      if (!ignoreReversal || !c.rows.find(r=>r.id===id).voids) excluded.add(id);
    }
    for (const key of ["rate","cap"]) {
      const held=winners[key];
      if (row[key]!==null && (!held || row.rank>held.rank ||
          (held.rank===row.rank && row.area!=="*" && held.area==="*"))) winners[key]=row;
    }
  }
  const {rate,cap}=winners;
  return {ids:rate.id+cap.id,pay:Math.min(c.units*rate.rate,cap.cap)};
}

function answer(c) {
  const before=resolve(c,c.file), after=resolve(c,c.appeal);
  return {file:before.pay,appeal:after.pay,cite:before.ids+after.ids};
}

export function notices(rows) {
  return ["ID pub from thru area rank rate cap void",
    ...rows.map(r=>[r.id,r.pub,r.from,r.thru,r.area,r.rank,r.rate??"-",r.cap??"-",r.voids||"-"].join(" "))
  ].join("\n");
}

function print({loss,units,file,appeal,area,rows}) {
  return "area "+area+" units "+units+" loss "+loss+" file "+file+" appeal "+appeal+"\n"+notices(rows);
}

export function draft(r,scenario) {
  const ids=r.shuffle("ABCDEFGHJKLMNPQRSTUVWXYZ");
  const start=r.int(8,35), loss=start+4, area=r.pick("EW");
  const rows=[];
  function add(scope,rate,cap,voids="") {
    rows.push({id:ids.pop(),pub:start+rows.length,area:scope,rank:r.int(2,5),
      from:loss-r.int(0,3),thru:loss+r.int(0,3),rate,cap,voids});
  }
  add("*",r.int(2,6),r.int(18,50));
  Object.assign(rows[0],{from:start,thru:start+12,rank:1});
  for (const scope of [area,"*",area,"*",r.pick("EW")]) {
    const field=r.int(0,2);
    add(scope,field===0?null:r.int(3,9),field===1?null:r.int(18,63));
  }
  const [a,b,d,e]=r.shuffle(rows.slice(1));
  add("*",null,null,a.id+b.id);
  add(r.pick([area,"*"]),r.int(3,9),null);
  add(r.pick([area,"*"]),null,null,rows[6].id+d.id);
  add("*",null,null,r.pick([rows[7].id,rows[8].id,e.id]));
  const first={area,units:r.int(4,9),loss,file:start+6,appeal:start+9,rows};
  const second=structuredClone(first);
  if (scenario==="service") second.loss++;
  if (scenario==="publication") second.file--;
  if (scenario==="venue") second.area=area==="E"?"W":"E";
  if (scenario==="rescission") second.rows[9].voids=rows[8].id;
  return [first,second];
}

function make(scenario,i) {
  const seed="v4-r2/evidence/"+scenario+"/"+i;
  const r=rng(seed), labels=rng(seed+"/labels"), pairId=labels.token(10);
  for (let n=0;n<2000;n++) {
    const twins=draft(r,scenario);
    const [a,b]=twins.map(answer);
    if (a.file===b.file && a.appeal===b.appeal) continue;
    if (a.file===a.appeal && b.file===b.appeal) continue;
    if (!twins.some(c=>resolve(c,c.appeal).ids!==resolve(c,c.appeal,true).ids)) continue;
    return r.shuffle(twins).map(c=>({scenario,pairId,id:"v4-r2-evidence-"+labels.token(10),
      input:print({...c,rows:rng(seed+"/order").shuffle(c.rows)}),answer:answer(c)}));
  }
  throw Error("Missing contrast for "+seed);
}

export function evidence() {
  const cases=["service","publication","venue","rescission"].flatMap(s=>[0,1,2,3].flatMap(i=>make(s,i)));
  return {id:"v4-evidence",title:"Determine benefits from retroactive notices",instructions,cases};
}
