import spec from "../registry/stream-performance-v1.json" with {type:"json"};
import {createHash} from "node:crypto";
import {canonicalJSON} from "./core.mjs";
const own=(x,ks)=>x!==null&&typeof x==="object"&&!Array.isArray(x)&&Object.keys(x).length===ks.length&&ks.every(k=>Object.hasOwn(x,k));
const int=(x,lo=0,hi=2147483647)=>Number.isSafeInteger(x)&&x>=lo&&x<=hi;
const nullable=x=>x===null||int(x);
const round=x=>Math.round(x*1000)/1000;
const statuses=["ok","http-error","timeout","network-error","invalid-response","incomplete-stream","oversize"];
const finishReasons=["stop","length","content_filter","other"];
export const perfSpec=spec;
export const perfDigest=createHash("sha256").update(canonicalJSON(spec)).digest("hex");
const rank=(xs,p)=>xs.length?[...xs].sort((a,b)=>a-b)[Math.ceil(p*xs.length)-1]:null;
const median=xs=>{if(!xs.length)return null;const s=[...xs].sort((a,b)=>a-b),i=Math.floor(s.length/2);return s.length%2?s[i]:(s[i-1]+s[i])/2};
export function derivePerfMetrics(e){
 const a=e.attempts,n=a.length,ok=a.filter(x=>x.status==="ok"),w=e.warmups,wall=e.batchWallMs/1000;
 const first=ok.map(x=>x.firstOutputMs).filter(x=>x!==null),visible=ok.map(x=>x.firstVisibleMs).filter(x=>x!==null),lat=ok.map(x=>x.elapsedMs);
 const prompt=ok.map(x=>x.promptTokens).filter(x=>x!==null),completion=ok.map(x=>x.completionTokens).filter(x=>x!==null),reasoning=ok.map(x=>x.reasoningTokens).filter(x=>x!==null);
 const ram=e.telemetry.samples.map(x=>x.ramUsedMiB).filter(x=>x!==null),gpu=e.telemetry.samples.filter(x=>x.gpuUsedMiB!==null);
 const metricValues=[
  [100*ok.length/n,n],[w.length?100*w.filter(x=>x.status==="ok").length/w.length:null,w.length||null],[a.reduce((s,x)=>s+x.elapsedMs,0)/n/1000,n],
  [rank(first,.5),first.length||null],[rank(first,.95),first.length||null],[rank(visible,.5),visible.length||null],[rank(lat,.95),lat.length||null],
  [median(prompt),prompt.length||null],[median(completion),completion.length||null],[median(reasoning),reasoning.length||null],
  [wall>0?ok.length/wall:null,wall>0?n:null],
  [wall>0&&ok.length>0&&completion.length===ok.length?completion.reduce((s,x)=>s+x,0)/wall:null,wall>0&&ok.length>0&&completion.length===ok.length?ok.length:null],
  [ram.length?Math.max(...ram):null,ram.length||null],
  [gpu.length?Math.max(...gpu.map(x=>x.gpuUsedMiB.reduce((s,v)=>s+v,0))):null,gpu.length||null],
  [gpu.length?Math.max(...gpu.flatMap(x=>x.gpuUsedMiB)):null,gpu.length||null],
  [e.telemetry.samples.length,e.telemetry.samples.length||null]];
 return spec.metrics.map(([id,unit,method],i)=>({id,unit,method,value:metricValues[i][0]===null?null:round(metricValues[i][0]),sampleSize:metricValues[i][1]}));
}
export function validatePerfEvidence(run){
 const b=run.benchmark,c=b.constraints,e=run.evidence,fail=message=>[{path:"evidence",message}];
 if(b.id!==spec.id||b.version!==spec.version||b.protocol!=="model"||b.taskSet!==spec.taskSet||run.source.kind!=="runner")return fail("Unsupported streaming performance protocol");
 if(!own(c,["adapter","suiteSha256","promptRepeat","maxTokens","temperature","requests","warmups","concurrency","timeoutSeconds","includeUsage","telemetry","cacheState","retries"])||c.adapter!==spec.adapter||c.suiteSha256!==perfDigest||!int(c.promptRepeat,1,1024)||!int(c.maxTokens,1,8192)||c.temperature!==0||!int(c.requests,1,32)||!int(c.warmups,0,4)||!int(c.concurrency,1,8)||c.concurrency>c.requests||!int(c.timeoutSeconds,1,300)||typeof c.includeUsage!=="boolean"||!["off","host-sampled-v1"].includes(c.telemetry)||c.cacheState!=="uncontrolled-repeated-prompt"||c.retries!==0)return fail("Invalid performance workload parameters");
 if(!own(e,["format","suiteSha256","batchWallMs","warmups","attempts","telemetry"])||e.format!==spec.adapter||e.suiteSha256!==perfDigest||!int(e.batchWallMs)||!Array.isArray(e.attempts)||e.attempts.length!==c.requests||!Array.isArray(e.warmups)||e.warmups.length!==c.warmups)return fail("Incomplete streaming evidence");
 const fields=["request","startMs","elapsedMs","status","firstOutputMs","firstVisibleMs","lastOutputMs","outputEvents","visibleBytes","reasoningBytes","finishReason","promptTokens","completionTokens","reasoningTokens"];
 function attempt(a,i,warm){
  if(!own(a,fields)||a.request!==i+1||!int(a.startMs)||!int(a.elapsedMs)||!statuses.includes(a.status)||!nullable(a.firstOutputMs)||!nullable(a.firstVisibleMs)||!nullable(a.lastOutputMs)||!int(a.outputEvents)||!int(a.visibleBytes)||!int(a.reasoningBytes)||!(a.finishReason===null||finishReasons.includes(a.finishReason))||!nullable(a.promptTokens)||!nullable(a.completionTokens)||!nullable(a.reasoningTokens))return false;
  if(!warm&&a.startMs+a.elapsedMs>e.batchWallMs+2)return false;
  if(a.firstOutputMs!==null&&(a.firstOutputMs>a.elapsedMs||a.lastOutputMs===null||a.lastOutputMs<a.firstOutputMs||a.lastOutputMs>a.elapsedMs||a.outputEvents===0||a.visibleBytes+a.reasoningBytes===0))return false;
  if(a.firstOutputMs===null&&(a.lastOutputMs!==null||a.outputEvents!==0||a.visibleBytes!==0||a.reasoningBytes!==0))return false;
  if(a.firstVisibleMs!==null&&(a.firstOutputMs===null||a.firstVisibleMs<a.firstOutputMs||a.firstVisibleMs>a.lastOutputMs||a.visibleBytes===0))return false;
  if(a.firstVisibleMs===null&&a.visibleBytes!==0)return false;
  if(a.reasoningTokens!==null&&(a.completionTokens===null||a.reasoningTokens>a.completionTokens))return false;
  if(a.status==="ok"&&(a.firstOutputMs===null||a.finishReason===null))return false;
  if(a.status!=="ok"&&(a.promptTokens!==null||a.completionTokens!==null||a.reasoningTokens!==null))return false;
  return true;
 }
 if(e.attempts.some((a,i)=>!attempt(a,i,false))||e.warmups.some((a,i)=>!attempt(a,i,true)))return fail("Invalid timing or incomplete request evidence");
 const intervals=e.attempts.flatMap(a=>[[a.startMs,1],[a.startMs+a.elapsedMs,-1]]).sort((x,y)=>x[0]-y[0]||x[1]-y[1]);let active=0;
 // Millisecond rounding makes zero-length requests and equal boundaries ambiguous; use positive intervals only.
 const positive=e.attempts.filter(a=>a.elapsedMs>2).flatMap(a=>[[a.startMs+1,1],[a.startMs+a.elapsedMs-1,-1]]).sort((x,y)=>x[0]-y[0]||x[1]-y[1]);
 for(const [,delta] of positive){active+=delta;if(active>c.concurrency)return fail("Measured request intervals exceed declared concurrency")}
 const t=e.telemetry;
 if(!own(t,["method","samples","truncated"])||t.method!==c.telemetry||typeof t.truncated!=="boolean"||!Array.isArray(t.samples)||t.samples.length>256||c.telemetry==="off"&&(t.samples.length!==0||t.truncated))return fail("Invalid telemetry envelope");
 if(t.samples.some((s,i)=>!own(s,["elapsedMs","ramUsedMiB","gpuUsedMiB"])||!int(s.elapsedMs)||s.elapsedMs>e.batchWallMs||i>0&&s.elapsedMs<t.samples[i-1].elapsedMs||!nullable(s.ramUsedMiB)||!(s.gpuUsedMiB===null||Array.isArray(s.gpuUsedMiB)&&s.gpuUsedMiB.length>=1&&s.gpuUsedMiB.length<=64&&s.gpuUsedMiB.every(v=>int(v)))))return fail("Invalid host sample");
 const adapter=run.stack.components.find(x=>x.id==="harnessary-stream-adapter");
 if(adapter?.kind!=="harness"||adapter.version!==spec.adapter||!run.stack.edges.some(x=>x.from===adapter.id&&x.relation==="invokes"&&run.stack.components.some(m=>m.kind==="model"&&m.id===x.to)))return fail("Required streaming adapter graph missing");
 if(c.telemetry==="host-sampled-v1"&&(!["fully-local","local-inference"].includes(run.stack.execution)||run.stack.hosts.length!==1))return fail("Host telemetry requires declared single local inference host");
 const expected=derivePerfMetrics(e);
 if(expected.length!==run.metrics.length||expected.some((m,i)=>{const a=run.metrics[i];return m.id!==a.id||m.unit!==a.unit||m.method!==a.method||m.sampleSize!==a.sampleSize||(m.value===null?a.value!==null:typeof a.value!=="number"||Math.abs(a.value-m.value)>0.000001)}))return fail("Metrics disagree with retained streaming evidence");
 return [];
}
