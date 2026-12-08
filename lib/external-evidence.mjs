import {createHash} from "node:crypto";
import {canonicalJSON} from "./core.mjs";
import spec from "../registry/external-eval-v1.json" with {type:"json"};
const own=(x,ks)=>x!==null&&typeof x==="object"&&!Array.isArray(x)&&Object.keys(x).length===ks.length&&ks.every(k=>Object.hasOwn(x,k));
const sha=x=>typeof x==="string"&&/^[a-f0-9]{64}$/.test(x);
const str=x=>typeof x==="string"&&x.trim().length>0&&x.length<=500&&!x.includes("\u0000");
const integer=x=>Number.isSafeInteger(x)&&x>=0&&x<=2147483647;
const nullable=x=>x===null||integer(x);
const number=x=>typeof x==="number"&&Number.isFinite(x)&&x>=0&&x<=1;
const digest=x=>createHash("sha256").update(canonicalJSON(x)).digest("hex");
const round=x=>Math.round(x*1000)/1000;
export function deriveExternalMetrics(rows){
 const n=rows.length,scored=rows.filter(r=>r[1]==="scored");
 const values=scored.map(r=>r[2]);
 const m=(id,value,unit,method,sampleSize=n)=>({id,value,unit,method,sampleSize});
 const totals=(i)=>rows.every(r=>r[i]!==null)?rows.reduce((s,r)=>s+r[i],0):null;
 const elapsed=totals(3),input=totals(4),output=totals(5),models=totals(6),tools=totals(7);
 return [m("task_success",round(100*values.filter(v=>v===1).length/n),"%","external declared unit-interval score equals 1; all scheduled attempts"),
 m("mean_reward",round(values.reduce((s,v)=>s+v,0)/n),"fraction","external declared unit-interval reward; unscored attempts contribute zero"),
 m("scored_attempts",scored.length,"count","external scored attempts, excluding missing/error/unscored"),
 m("mean_attempt_time",elapsed===null?null:round(elapsed/n/1000),"s","reported elapsed per scheduled attempt; null if incomplete",elapsed===null?null:n),
 m("reported_input_tokens",input,"tokens","framework reported total input usage; null if incomplete",input===null?null:n),
 m("reported_completion_tokens",output,"tokens","framework reported output usage; null if incomplete",output===null?null:n),
 m("reported_model_events",models,"count","framework recorded model events; null if incomplete",models===null?null:n),
 m("reported_tool_events",tools,"count","framework recorded tool events; null if incomplete",tools===null?null:n)];
}
export function validateExternalEvidence(run){
 const e=run.evidence,b=run.benchmark,c=b.constraints,fail=message=>[{path:"evidence",message}];
 if(!["runner","external"].includes(run.source.kind)||!str(run.source.reference))return fail("External framework requires declared source provenance");
 try{const u=new URL(run.source.reference);if(u.protocol!=="https:"||u.username||u.password||u.search||u.hash)return fail("Use a public HTTPS source URL without secrets or query")}catch{return fail("Invalid source URL")}
 if(!own(c,["adapter","framework","frameworkVersion","task","taskRevision","scorer","scoreMode","scheduledCount","scheduleSha256","policy"])||!Object.hasOwn(spec.frameworks,c.framework)||c.adapter!==spec.frameworks[c.framework].adapter||!str(c.frameworkVersion)||(spec.frameworks[c.framework].version!==null&&c.frameworkVersion!==spec.frameworks[c.framework].version)||!str(c.task)||!str(c.taskRevision)||!str(c.scorer)||c.scoreMode!=="unit-interval-all-scheduled-v1"||!integer(c.scheduledCount)||c.scheduledCount<1||c.scheduledCount>spec.maxRows||!sha(c.scheduleSha256)||!c.policy||typeof c.policy!=="object"||Array.isArray(c.policy)||!Object.keys(c.policy).length)return fail("Invalid framework protocol");
 if(!(own(e,["format","artifactSha256","artifactKind","upstreamStatus","observedModel","observedAgent","rows"])||own(e,["format","artifactSha256","artifactKind","upstreamStatus","observedModel","observedAgent","rows","eventOutline"]))||e.format!==spec.version||!sha(e.artifactSha256)||!["inspect-eval-log","harbor-result-set"].includes(e.artifactKind)||(c.framework==="inspect-ai")!==(e.artifactKind==="inspect-eval-log")||!["success","error","cancelled","complete","incomplete"].includes(e.upstreamStatus)||!(e.observedModel===null||str(e.observedModel))||!(e.observedAgent===null||str(e.observedAgent))||!Array.isArray(e.rows)||e.rows.length!==c.scheduledCount)return fail("Invalid external artifact envelope");
 const seen=new Set();
 for(const r of e.rows){
  if(!Array.isArray(r)||r.length!==9||!sha(r[0])||seen.has(r[0])||!["scored","error","missing","unscored"].includes(r[1])||r.slice(3,8).some(v=>!nullable(v))||!(r[8]===null||sha(r[8])))return fail("Invalid or duplicate external attempt");
  seen.add(r[0]);
  if(r[1]==="scored"?!number(r[2]):r[2]!==null)return fail("Score must be unit-interval only on scored attempts");
  if(r[1]==="missing"&&r.slice(2).some(v=>v!==null))return fail("Missing attempts cannot claim observations");
 }
 if(digest(e.rows.map(r=>r[0]))!==c.scheduleSha256)return fail("Attempt schedule differs from protocol");
 if(Object.hasOwn(e,"eventOutline")){
  const allowed=new Set(["model","tool","score","solver","sample","state","input","approval","error","message","span_begin","span_end","store","sandbox","compaction","other"]);
  if(c.framework!=="inspect-ai"||!Array.isArray(e.eventOutline)||e.eventOutline.length!==e.rows.length)return fail("Event outline requires aligned Inspect rows");
  for(const [i,o] of e.eventOutline.entries()){
   const row=e.rows[i];if(o===null)continue;
   if(!own(o,["sampleSha256","totalEvents","events"])||o.sampleSha256!==row[0]||row[1]==="missing"||row[8]===null||!integer(o.totalEvents)||o.totalEvents>1000000||!Array.isArray(o.events)||o.events.length!==Math.min(o.totalEvents,64)||o.events.some(v=>!allowed.has(v)))return fail("Invalid allowlisted event outline at sample "+i);
   for(const [kind,index] of [["model",6],["tool",7]]){
    const n=o.events.filter(v=>v===kind).length;
    if(row[index]===null||n>row[index]||o.totalEvents<=64&&n!==row[index])return fail("Event outline count disagrees with sample metrics");
   }
   if(row[6]+row[7]>o.totalEvents)return fail("Event count exceeds reported total");
  }
 }
 const evaluator=run.stack.components.find(x=>x.id==="harnessary-external-evaluator");
 if(evaluator?.kind!=="environment"||evaluator.name!==c.framework||evaluator.version!==c.frameworkVersion||evaluator.config.role!=="evaluation-framework"||run.stack.components.filter(x=>x.kind==="harness").length<1)return fail("Declare actual harness separately from evaluation framework");
 if(e.observedModel!==null&&!run.stack.components.some(x=>x.kind==="model"&&x.config.externalModel===e.observedModel))return fail("Reported model is not bound to declared stack");
 if(e.observedAgent!==null&&!run.stack.components.some(x=>x.kind==="harness"&&x.config.externalAgent===e.observedAgent))return fail("Reported agent is not bound to declared stack");
 const expected=deriveExternalMetrics(e.rows);
 if(expected.length!==run.metrics.length||expected.some((m,i)=>{const a=run.metrics[i];return a.id!==m.id||a.unit!==m.unit||a.method!==m.method||a.sampleSize!==m.sampleSize||(m.value===null?a.value!==null:typeof a.value!=="number"||Math.abs(a.value-m.value)>0.000001)}))return fail("Metrics disagree with retained external attempts");
 return [];
}
