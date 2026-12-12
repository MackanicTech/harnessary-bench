import {rng} from "./random.mjs";

const regions=["North","South","East","West","Central"];
const reasons=["reroute","delay","missed pickup","lost parcel"];
const scenarios=["directory","effective date","missing rule","conflicting rules"];

// Two independently versioned tables. Only the rendered notice or directory
// text is sent to the model. The expected result is derived from the records.
function resolve(records,site,reason,day){
 const current=records.filter(r=>r.approved&&r.from<=day&&day<=r.to);
 const latest=rows=>rows.filter(r=>r.from===Math.max(...rows.map(x=>x.from)));
 const [location]=latest(current.filter(r=>r.site===site));
 const rules=latest(current.filter(r=>!r.site&&r.zone===location.zone&&r.reason===reason));
 const status=!rules.length?"missing":rules.length>1?"conflict":"supported";
 const cents=status==="supported"?rules[0].cents:null;
 const sources=rules.map(r=>r.id).sort();
 const why=status==="supported"?"The newest applicable rule pays "+cents+" cents.":
  status==="conflict"?"The newest rules disagree. Report the conflict and cite both.":
  "No approved rule covers this zone, reason and date. Leave the credit unknown.";
 return {answer:{status,cents,directory:location.id,sources},
  explanation:location.id+" puts "+site+" in the "+location.zone+" zone on day "+day+". "+why};
}

function buildPair(seed,i){
 const r=rng(seed+"/facts/"+i),ids=rng(seed+"/ids/"+i);
 const scenario=scenarios[i%scenarios.length];
 const site="Hub "+ids.token(5),other="Hub "+ids.token(5);
 const [a,b,c]=r.shuffle(regions),[reason,unrelated]=r.shuffle(reasons);
 const day=r.int(25,74);
 const values=r.shuffle(Array.from({length:32},(_,j)=>75*(j+1)));
 const records=[];
 const add=(entry)=>records.push({id:"N"+ids.token(6),approved:true,from:day-10,to:day+10,...entry});
 add({site,zone:b,from:day-19});
 add({site,zone:a,from:day-3});
 add({site,zone:c,from:day-1,approved:false});
 add({site:other,zone:c,from:day-1});
 const rule=(zone,props={})=>add({zone,reason,cents:values.pop(),...props});
 rule(a,{from:day-6,to:day-1});
 rule(a,{from:day-1,approved:false});
 rule(a,{from:day+1});
 rule(a,{from:day,reason:unrelated});
 rule(c,{from:day-2});
 rule(b,{from:day-7});
 if(scenario!=="missing rule")rule(a,{from:day-9});
 if(scenario==="conflicting rules")rule(a,{from:day-2});
 const position=records.length;
 if(scenario==="directory")add({site,zone:b,from:day});
 else rule(a,{from:scenario==="conflicting rules"?day-2:day});
 const order=r.shuffle(records.map((_,index)=>index)),sides=[];
 for(const active of [true,false]){
  const docs=records.map(r=>({...r})),change=docs[position];
  if(!active){
   if(scenario==="effective date")change.from=day+1;
   else change.approved=false;
  }
  const lines=order.map(index=>{
   const d=docs[index],prefix=[d.id,d.approved?"approved":"draft",d.from+"–"+d.to];
   return [...prefix,...(d.site?["directory",d.site,d.zone]:["credit",d.zone,d.reason,d.cents])].join(" | ");
  });
  const query="What credit applies at "+site+" for "+reason+" on day "+day+"?";
  sides.push({scenario,input:[query,...lines].join("\n"),...resolve(docs,site,reason,day)});
 }
 return sides;
}

export const evidence={
 id:"evidence",title:"Resolve a disputed credit",label:"Document reasoning",metric:"Decision, amount and citations",
 description:"Join a hub directory to dated credit rules. Cite the controlling notices and flag conflicts or missing evidence.",
 instructions:'Use only the notices below. Columns are ID, approval, inclusive day range, type, then either hub and zone (directory) or zone, reason and cents (credit). Ignore drafts and notices outside the requested day. Find the newest matching directory for the hub. In its zone find credits matching the reason. Newest means greatest starting day in each step. Return only a JSON object with four fields. "directory" is the selected directory ID. "sources" is the list of all newest matching credit IDs in ascending alphabetical order. For one match use "status":"supported" and integer "cents". For no match use "status":"missing", "cents":null and an empty sources list. If newest matches disagree use "status":"conflict" and "cents":null.',
 upstreamId:"upstream-longbench",
 pairs:seed=>Array.from({length:48},(_,i)=>buildPair(seed,i))
};
