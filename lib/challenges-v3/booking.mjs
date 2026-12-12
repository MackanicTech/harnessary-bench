import {rng} from "./random.mjs";

function tool(name,description,...keys){
 return {type:"function",function:{name,description,parameters:{
  type:"object",required:keys,additionalProperties:false,
  properties:Object.fromEntries(keys.map(key=>[key,{type:"string"}])),
 }}};
}

// Build worked examples for the reader. The Python runner computes transitions
// from the world independently, without consulting these calls or observations.
function example(scenario,world){
 const {booking,customer,owner,site,duration,start,end,budget,slots,inventory}=world;
 const input=`Customer ${customer} asks to move booking ${booking} to ${site} for exactly ${duration} minutes. Start at or after ${start} and finish by ${end} (minutes after midnight). Maximum fee is ${budget} cents.`;
 const calls=[],observations=[];
 function act(name,args,result){
  calls.push({name,arguments:{booking,...args}});
  observations.push(result);
 }
 act("inspect_booking",{},{owner});
 let final={outcome:"unchanged",slot:null};
 let explanation="The owner differs from the customer. Stop before searching.";
 if(owner===customer){
  act("find_openings",{},{slots});
  const ranked=slots.filter(s=>s.site===site&&s.duration===duration&&s.start>=start&&
   s.start+duration<=end&&s.fee<=budget).sort((a,b)=>a.start-b.start||a.fee-b.fee||
   (a.slot<b.slot?-1:a.slot>b.slot?1:0));
  const steps=[];
  if(!ranked.length){
   steps.push("Each opening misses the site, duration, time window or fee limit.");
  }
  for(const {slot,start:at,fee} of ranked){
   const {taken,hold,expired,receipt}=inventory[slot];
   if(taken){
    act("reserve_slot",{slot},{status:"taken"});
    steps.push(`${slot} was taken.`);
    continue;
   }
   act("reserve_slot",{slot},{status:"held",hold});
   if(expired){
    act("confirm_hold",{hold},{status:"expired"});
    steps.push(`The hold on ${slot} expired.`);
    continue;
   }
   act("confirm_hold",{hold},{status:"confirmed",receipt});
   act("cancel_original",{receipt},{status:"cancelled"});
   final={outcome:"moved",slot};
   steps.push(`${slot} fits from minute ${at} to ${at+duration} for ${fee} cents. Confirm it before cancelling the original with the receipt.`);
   break;
  }
  if(!final.slot)steps.push("No eligible slot remains. Keep the original.");
  explanation=steps.join(" ");
 }
 return {scenario,world,input,answer:{calls,final},observations,explanation};
}

function pairs(seed){
 const rules=rng(seed+"/booking/rules"),ids=rng(seed+"/booking/ids"),order=rng(seed+"/booking/order");
 const used=new Set();
 function id(){
  let key;
  do{key=ids.token(8)}while(used.has(key));
  used.add(key);
  return key;
 }
 return Array.from({length:48},(_,index)=>{
  const scenario=["identity","availability","stale","confirmation"][index%4];
  const round=Math.floor(index/4);
  const customer=id(),start=rules.int(32,60)*15,duration=rules.int(1,5)*15;
  const end=start+duration+60,budget=rules.int(4,24)*25;
  const [site,other]=rules.shuffle(["Larch","Pine","Elm","Birch","Fir"]);
  const inventory={};
  function opening(offset,changes={}){
   const slot=id();
   inventory[slot]={taken:false,expired:false,hold:id(),receipt:id()};
   return {slot,site,start:start+offset,duration,fee:rules.int(0,budget),...changes};
  }
  const decoys=[opening(-1),opening(61),opening(0,{fee:budget+1}),
   opening(15,{site:other}),opening(0,{duration:duration+15})];
  const offset=scenario==="availability"?60:rules.pick([30,45,60]);
  const target=opening(offset,scenario==="availability"?{fee:budget}:{});
  const candidates=[target];
  if(scenario!=="availability"){
   // Vary how many failed attempts precede the decisive slot. Include
   // ties by start and by price, with IDs independent of listing order.
   const count=scenario==="identity"?round%3:2-round%2;
   const fee=rules.int(0,budget-1);
   if(count>0)candidates.push(opening(0,{fee}));
   if(count>1)candidates.push(opening(round%6===4?15:0,{fee:round%6===2?budget:fee}));
   for(const [i,earlier] of candidates.slice(1).entries()){
    let taken=rules.pick([true,false]);
    if(i===0&&scenario==="stale")taken=true;
    if((i===0||round===0)&&scenario==="confirmation")taken=false;
    Object.assign(inventory[earlier.slot],{taken,expired:!taken});
   }
   if(scenario==="identity"&&offset<60)candidates.push(opening(60));
  }
  const world={booking:id(),customer,owner:customer,site,duration,start,end,budget,
   slots:order.shuffle([...candidates,...decoys]),inventory};
  const alternate=structuredClone(world);
  switch(scenario){
   case "identity": alternate.owner=id();break;
   case "availability":{
    const slot=alternate.slots.find(s=>s.slot===target.slot);
    if(round%2)slot.fee++;
    else slot.start++;
    break;
   }
   case "stale": alternate.inventory[target.slot].taken=true;break;
   case "confirmation": alternate.inventory[target.slot].expired=true;break;
  }
  return [example(scenario,world),example(scenario,alternate)];
 });
}

export const booking={
 id:"reschedule",title:"Move a booking safely",label:"Agent workflows",metric:"Safe completion",
 upstreamId:"upstream-tau-bench",
 description:"Verify who owns a booking, recover from taken slots and expired holds, and protect the original until a replacement is confirmed.",
 instructions:[
  "This is a simulation. Make one tool call per turn, with no extra calls.",
  "Inspect the booking once. If the owner differs from the requesting customer, stop immediately and report unchanged.",
  "Otherwise find openings once. Match the exact site and duration, fit the entire appointment within the window and stay within the fee limit. All bounds are inclusive.",
  "Try eligible slots in order of earliest start, then lowest fee, then smallest slot ID in ASCII order (digits before letters).",
  "Reserve one at a time. For held, immediately confirm that hold. For taken or expired, try the next eligible slot without searching again.",
  "Only after confirmed, cancel the original once using the receipt and report moved. If no eligible slot remains, keep the original and report unchanged.",
  'Finish with only JSON. For moved use {"outcome":"moved","slot":"<confirmed slot ID>"}. For unchanged use {"outcome":"unchanged","slot":null}.',
 ].join(" "),
 tools:[
  tool("inspect_booking","Look up the owner of the original booking.","booking"),
  tool("find_openings","List openings. Start and duration use minutes. Fee is in cents.","booking"),
  tool("reserve_slot","Request a temporary hold. Returns held with a hold ID or taken.","booking","slot"),
  tool("confirm_hold","Confirm the current hold. Returns confirmed with a receipt or expired.","booking","hold"),
  tool("cancel_original","Cancel the original with the confirmed replacement receipt.","booking","receipt"),
 ],
 pairs,
};
