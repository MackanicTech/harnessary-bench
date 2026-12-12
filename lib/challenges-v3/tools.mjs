import {rng} from "./random.mjs";

function tool(name,description,fields){
 const properties={sku:{type:"string"},...fields};
 return {type:"function",function:{name,description,parameters:{
  type:"object",properties,required:Object.keys(properties),additionalProperties:false,
 }}};
}

function decide(stock){
 const {sku,events,pack,carton,ledger,boxes,packs,loose,held,released,booked,cancelled,limit}=stock;
 const seen=new Map();
 let balance=ledger;
 for(const {id,kind,status,amount,unit} of events){
  const units=amount*({cases:carton,packs:pack,units:1}[unit]);
  const signature=[kind,status,units].join("/");
  if(seen.has(id)){
   if(seen.get(id)!==signature)return [
    {name:"request_review",arguments:{sku,reason:"conflict"}},
    `Event ${id} has conflicting records (${seen.get(id)} and ${signature} in units). Resolve that before comparing totals.`,
   ];
   continue;
  }
  seen.set(id,signature);
  if(status==="pending")balance+=kind==="receipt"?units:-units;
 }
 const usable=boxes*carton+packs*pack+loose-held+released;
 const reserved=booked-cancelled;
 const delta=usable-balance;
 const work=`After pending movements the ledger is ${balance}. Excluding ${held-released} held units leaves ${usable} usable, a difference of ${delta}.`;
 if(Math.abs(delta)>limit)return [
  {name:"request_review",arguments:{sku,reason:"over_limit"}},
  `${work} The magnitude exceeds ${limit}.`,
 ];
 if(usable<reserved)return [
  {name:"leave_unchanged",arguments:{sku,reason:"reserved"}},
  `${work} This would leave ${reserved} active reservations short by ${reserved-usable} units.`,
 ];
 if(delta===0)return [
  {name:"leave_unchanged",arguments:{sku,reason:"balanced"}},
  `${work} No correction is needed.`,
 ];
 return [
  {name:"post_adjustment",arguments:{sku,delta_units:delta,available_units:usable-reserved}},
  `${work} The correction is within ${limit} units and leaves ${usable-reserved} free after ${reserved} reserved units.`,
 ];
}

function render(scenario,stock){
 const {sku,events,pack,perCase,ledger,boxes,packs,loose,held,released,booked,cancelled,limit}=stock;
 const input=[
  `${sku}. Each case holds ${perCase} packs of ${pack} units each. Ledger balance is ${ledger} units.`,
  ...events.map(e=>`${e.id} | ${e.kind} | ${e.amount} ${e.unit} | ${e.status}`),
  `Physical count in cases / packs / single units = ${boxes} / ${packs} / ${loose}.`,
  `Quality hold in units = ${held} originally, ${released} since released.`,
  `Reservations in units = ${booked} booked, ${cancelled} cancelled.`,
  `Adjustment limit = ${limit} units.`,
 ].join("\n");
 const [answer,explanation]=decide(stock);
 return {input,answer,scenario,explanation};
}

// Four blocks of twelve pairs. Mix the three possible tool pairings equally.
function makePair(random,identifiers,order,scenario,variant){
 const {int,pick}=random;
 const sku="SKU-"+identifiers.token(8);
 const ids=new Set();
 while(ids.size<4)ids.add("E-"+identifiers.token(6));
 const [a,b,c,d]=ids;
 const pack=int(8,14),perCase=int(3,7),carton=pack*perCase;
 const limit=int(2,6),sign=pick([-1,1]);
 const edge=sign*limit, outside=sign*(limit+1);
 const within=sign*int(1,limit);
 const kind=pick(["receipt","pickup"]),status=pick(["posted","pending"]);
 const amount=int(2,perCase+1);
 const repeated={id:a,kind,status,amount:amount*pack,unit:"units"};
 const receipt=int(2,3),pickup=int(2,7);
 const events=order.shuffle([
  {id:a,kind,status,amount,unit:"packs"},repeated,
  {id:b,kind:"receipt",amount:receipt,unit:"cases",status:"pending"},
  {id:c,kind:"pickup",amount:pickup,unit:"packs",status:"pending"},
  {id:d,kind:pick(["pickup","receipt"]),amount:int(2,30),unit:"units",status:"posted"},
 ]);
 const pending=receipt*carton-pickup*pack+
  (status==="pending"?(kind==="receipt"?1:-1)*amount*pack:0);

 // Construct around a target difference. The scorer above always recomputes it.
 const [delta,other]={
  events:[variant<8?0:within],
  count:variant<8?[edge,outside]:[0,within],
  quality:variant<8?[0,outside]:[edge,outside],
  reservations:[-int(1,limit)],
 }[scenario].sort((x,y)=>x-y);
 const step=other===undefined?0:other-delta;
 const boxes=int(7,18),packs=int(0,perCase-1),loose=int(0,pack-1-step);
 const held=int(10,27),released=int(0,held-step);
 const usable=boxes*carton+packs*pack+loose-held+released;
 const ledger=usable-delta-pending;
 const cancelled=int(1,16);
 // A shortage can coincide with a large discrepancy. Review takes priority.
 const shortage=scenario==="reservations"||delta < -limit;
 const booked=cancelled+(shortage?usable+1:int(1,usable-limit-1));
 const stock={sku,events,pack,perCase,carton,ledger,boxes,packs,loose,held,released,booked,cancelled,limit};
 let change;
 switch(scenario){
  case "events":{
   const conflict=pick([
    {amount:repeated.amount+pick([-1,1])},
    {status:status==="pending"?"posted":"pending"},
    {kind:kind==="receipt"?"pickup":"receipt"},
   ]);
   change={events:events.map(e=>e===repeated?{...e,...conflict}:e)};
   break;
  }
  case "count":change={loose:loose+step};break;
  case "quality":change={released:released+step};break;
  case "reservations":change={cancelled:cancelled+(variant<6?1:int(2,10))};break;
 }
 return order.shuffle([render(scenario,stock),render(scenario,{...stock,...change})]);
}

function pairs(seed){
 const random=rng(seed+"/stock"),identifiers=rng(seed+"/stock/ids"),order=rng(seed+"/stock/order");
 const scenarios=["events","count","quality","reservations"];
 const cases=scenarios.flatMap(scenario=>Array.from({length:12},(_,i)=>makePair(random,identifiers,order,scenario,i)));
 return order.shuffle(cases);
}

export const tools={
 id:"inventory",title:"Reconcile warehouse stock",label:"Tool use",metric:"Action and arguments",upstreamId:"upstream-bfcl",
 description:"Check repeated movements, packaging, quality holds and customer reservations before changing stock.",
 instructions:[
  "Make exactly one tool call for the given SKU. Use single units for all calculations.",
  "Start with the ledger. Group movements by event ID. If records for one ID disagree on direction, quantity after conversion or posting status, call request_review with reason conflict. Otherwise count each ID once. Posted movements are already included. Add pending receipts and subtract pending pickups.",
  "The physical count includes all held and reserved stock. Subtract only the units still on quality hold to get usable stock. Active reservations equal booked minus cancelled. Keep them in both totals.",
  "Subtract the updated ledger from usable stock to get the signed correction. Apply the first matching rule.",
  "1. If the absolute correction exceeds the limit, call request_review with reason over_limit.",
  "2. If usable stock falls short of active reservations, call leave_unchanged with reason reserved.",
  "3. For a zero correction, call leave_unchanged with reason balanced.",
  "4. Otherwise call post_adjustment with the signed correction and the available units left after subtracting active reservations from usable stock.",
 ].join("\n"),
 tools:[
  tool("post_adjustment","Post the signed correction and report remaining unreserved units.",{delta_units:{type:"integer"},available_units:{type:"integer"}}),
  tool("request_review","Route inconsistent or out-of-policy records to a supervisor.",{reason:{type:"string",enum:["conflict","over_limit"]}}),
  tool("leave_unchanged","Report why stock should stay unchanged without taking any action.",{reason:{type:"string",enum:["reserved","balanced"]}}),
 ],
 pairs,
};
