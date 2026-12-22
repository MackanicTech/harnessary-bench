import {rng} from "../challenges-v3/random.mjs";

const instructions = [
  "Compute aid independently at file and appeal. Use rows through that day for the given area or *.",
  "Newest first, skip void rows. A live row voids each listed earlier ID, even a voiding row.",
  "For rate and cap separately skip dashes. Largest live rank number wins, then newest. Pay min(rate*units,cap).",
  "Bare JSON only. Give file and appeal (payments as numbers), cite (four winning IDs concatenated in order file rate, file cap, appeal rate, appeal cap). Repeat IDs."
].join("\n");

const scenarios = ["venue","deadline","priority","reversal"];

// Every day is distinct. A voided row cannot itself void an earlier one.
function award({area,units,rows},day) {
  const blocked = new Set(), terms = {};
  for (const row of [...rows].sort((a,b)=>b.day-a.day)) {
    if (row.day>day || (row.area!=="*" && row.area!==area) || blocked.has(row.id)) continue;
    for (const id of row.voids) blocked.add(id);
    for (const key of ["rate","cap"]) {
      if (row[key]!==null && (!terms[key] || row.rank>terms[key].rank)) terms[key]=row;
    }
  }
  const {rate,cap}=terms;
  return {pay:Math.min(units*rate.rate,cap.cap),ids:rate.id+cap.id};
}

function answer(claim) {
  const file=award(claim,claim.file), appeal=award(claim,claim.appeal);
  return {file:file.pay,appeal:appeal.pay,cite:file.ids+appeal.ids};
}

function render({area,units,file,appeal,rows}) {
  return [`area ${area} units ${units} file ${file} appeal ${appeal}`,
    "ID day area rank rate cap void",
    ...rows.map(r=>[r.id,r.day,r.area,r.rank,r.rate??"-",r.cap??"-",r.voids||"-"].join(" "))
  ].join("\n");
}

function draft(r,scenario,i) {
  const ids=r.shuffle("ABCDEFGHJKLMNPQRSTUVWXYZ"), start=r.int(10,70);
  const area=r.pick("EW"), other=area==="E"?"W":"E", units=r.int(4,9);
  const rows=[];
  function add(zone,rate,cap,voids="") {
    rows.push({id:ids.pop(),day:start+rows.length,area:zone,rank:r.int(2,5),rate,cap,voids});
  }
  // The fallback cannot be voided. Both fields are therefore always defined.
  add("*",r.int(3,9),r.int(19,70));
  rows[0].rank=1;
  function rule(zone) {
    const fields=r.pick(["rate","cap","both"]);
    add(zone,fields==="cap"?null:r.int(3,9),fields==="rate"?null:r.int(19,70));
  }
  rule(area);
  rule(r.pick(["*",other]));
  rule("*");
  rule(r.pick([area,"*",other]));
  const targets=r.shuffle(rows.slice(1));
  add("*",null,null,targets.slice(0,r.int(1,2)).map(t=>t.id).join(""));
  rule(r.pick([area,"*",other]));
  add(r.pick(["*",area]),null,null,rows[5].id+(i%2 ? targets[2].id : ""));
  add(r.pick(["*",area]),null,null,r.pick([rows[6],rows[7],targets[3]]).id);
  const claim={area,units,file:start+5,appeal:start+8,rows};
  const twin=structuredClone(claim);
  if (scenario==="venue") twin.area=other;
  if (scenario==="deadline") {
    if (i%2) twin.file--;
    else twin.appeal--;
  }
  if (scenario==="priority") {
    const rule=r.pick(twin.rows.slice(1,5));
    rule.rank=rule.rank<4 ? 5 : 2;
  }
  if (scenario==="reversal") {
    if (i%2) twin.rows[7].voids=rows[5].id+targets[3].id;
    else twin.rows[8].voids=rows[7].id;
  }
  return [claim,twin];
}

function pair(scenario,i) {
  const seed="ranked/v4/evidence/"+scenario+"/"+i;
  const r=rng(seed), labels=rng(seed+"/labels"), pairId=labels.token(10);
  // Keep only contrasts with an actual payment change. At least one side
  // must need reversal of a void to get the right payment or citations.
  for (let attempt=0;attempt<1000;attempt++) {
    const claims=draft(r,scenario,i);
    const [a,b]=claims.map(answer);
    if (a.file===b.file && a.appeal===b.appeal) continue;
    if (a.file===a.appeal && b.file===b.appeal) continue;
    if (!claims.some(c=>{
      const without=c.rows.map(row=>({...row,voids:[...row.voids]
        .filter(id=>!c.rows.find(other=>other.id===id).voids).join("")}));
      return answer(c).cite!==answer({...c,rows:without}).cite;
    })) continue;
    return rng(seed+"/side").shuffle(claims).map(c=>({
      id:"v4-evidence-"+labels.token(10),pairId,scenario,
      input:render({...c,rows:rng(seed+"/order").shuffle(c.rows)}),answer:answer(c)
    }));
  }
  throw Error("No qualifying contrast for "+seed);
}

export function evidence() {
  const cases=scenarios.flatMap(s=>[0,1,2,3].flatMap(i=>pair(s,i)));
  return {id:"v4-evidence",title:"Resolve aid awards on appeal",instructions,cases};
}
