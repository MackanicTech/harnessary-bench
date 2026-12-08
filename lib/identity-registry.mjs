import data from "../registry/component-identities-v1.json" with {type:"json"};
import {componentKinds} from "./core.mjs";
export const identityKinds=[...componentKinds,"gpu","cpu","os"];
const key=(kind,name)=>JSON.stringify([kind,name]);
export function buildRegistry(registry){
 if(registry.schemaVersion!==1||!Array.isArray(registry.entries))throw Error("Invalid identity registry");
 const ids=new Map(),labels=new Map();
 for(const e of registry.entries){
  if(!e||!identityKinds.includes(e.kind)||typeof e.id!=="string"||!/^[a-z0-9][a-z0-9-]{0,79}$/.test(e.id)||ids.has(e.id)||typeof e.name!=="string"||!e.name.trim()||!Array.isArray(e.labels)||!e.labels.length||e.labels.length>32)throw Error("Invalid curated component");
  for(const label of e.labels){
   if(typeof label!=="string"||!label.trim()||label.length>500||/[\u0000-\u001f]/.test(label)||labels.has(key(e.kind,label)))throw Error("Duplicate or invalid exact component alias");
   labels.set(key(e.kind,label),e);
  }
  ids.set(e.id,e);
 }
 return {ids,labels};
}
const index=buildRegistry(data);
export const identityCatalog=data.entries;
export const identityAliases=identityCatalog.flatMap(e=>e.labels.map(label=>({kind:e.kind,id:e.id,name:e.name,label})));
export function identityById(id){return index.ids.get(id)??null}
export function resolveIdentity(kind,label){
 if(!identityKinds.includes(kind)||typeof label!=="string"||!label.trim()||label.length>500||/[\u0000-\u001f]/.test(label))throw Error("Invalid component label");
 return index.labels.get(key(kind,label))??{id:null,kind,name:label,labels:[label],group:null,reference:null,note:"Exact observed label; identity has not been curated."};
}
export function stackLabels(stack){
 const out=stack.components.map(c=>({kind:c.kind,name:c.name,version:c.version}));
 for(const h of stack.hosts){
  if(h.cpu)out.push({kind:"cpu",name:h.cpu,version:null});
  out.push({kind:"os",name:h.os,version:null});
  for(const g of h.gpus)out.push({kind:"gpu",name:g.name,version:null});
 }
 return out;
}
export function matchesIdentity(stack,identity){return stackLabels(stack).some(c=>c.kind===identity.kind&&identity.labels.includes(c.name))}
