import {rng} from "./random.mjs";
import {planning} from "./planning.mjs";
import {tools} from "./tools.mjs";
import {booking} from "./booking.mjs";
import {evidence} from "./evidence.mjs";
import {coding} from "./coding.mjs";
import {runner} from "./runner.mjs";

const definitions=[planning,tools,booking,evidence,coding];
export const fieldLibrary=definitions.map(({pairs,...summary})=>summary);
export function promptRows(set){
 return set.cases.map(({id,input})=>JSON.stringify({id,instructions:set.instructions,input,tools:set.tools})).join("\n")+"\n";
}
const sizes={quick:8,standard:32,extended:96};

// Balance coverage when only four pairs are requested. Draw identifiers and
// presentation order independently of case content. Both sides run in new sessions.
export function selectField(id,depth="quick",variant="reference"){
 const task=definitions.find(x=>x.id===id);
 if(!task||!Object.hasOwn(sizes,depth)||typeof variant!=="string"||!(/^(reference|[a-f0-9]{8})$/).test(variant))
  throw new RangeError("Unknown local task, depth or variant");
 const seed=["v3",id,variant].join("/");
 const {pairs,...meta}=task;
 const groups=new Map(),tags=rng(seed+"/labels"),used=new Set();
 function tag(){
  let t;
  do{t=tags.token(10)}while(used.has(t));
  used.add(t);
  return t;
 }
 const population=pairs(seed);
 if(population.length!==48)throw new Error("Expected 48 scenario pairs");
 for(const pair of population){
  const key=pair[0].scenario,pairId=tag();
  if(pair.length!==2||!key||key!==pair[1].scenario)throw new Error("Invalid scenario pair");
  if(!groups.has(key))groups.set(key,[]);
  groups.get(key).push(pair.map(c=>({...c,id:id+"-"+tag(),pairId})));
 }
 const draw=rng(seed+"/draw");
 const queues=[...groups.values()].map(group=>draw.shuffle(group));
 const selected=[];
 while(selected.length<sizes[depth]){
  for(const queue of draw.shuffle(queues)){
   if(queue.length)selected.push(...queue.pop());
   if(selected.length===sizes[depth])break;
  }
 }
 return {...meta,version:3,depth,variant,cases:rng(seed+"/order/"+depth).shuffle(selected)};
}

export function fieldDownload(selection){
 const sets=Array.isArray(selection)?selection:[selection];
 if(!sets.length||new Set(sets.map(t=>t.id)).size!==sets.length||
  sets.some(t=>t.version!==3||t.depth!==sets[0].depth||t.variant!==sets[0].variant))
  throw new Error("Choose distinct v3 tests of the same depth and variant");
 return runner(sets);
}
