import suite from "../registry/tool-smoke-v1.json" with {type:"json"};
import {createHash} from "node:crypto";
import {canonicalJSON} from "./core.mjs";
const own=(x,ks)=>x!==null&&typeof x==="object"&&!Array.isArray(x)&&Object.keys(x).length===ks.length&&ks.every(k=>Object.hasOwn(x,k));
const uint=x=>Number.isSafeInteger(x)&&x>=0&&x<=2147483647;
const token=x=>x===null||uint(x);
const round=x=>Math.round(x*1000)/1000;
const statuses=["ok","http-error","timeout","network-error","invalid-response","unexpected-tool-call","answer-too-long"];
export const toolSuite=suite;
export const toolSuiteDigest=createHash("sha256").update(canonicalJSON(suite)).digest("hex");
export function deriveToolMetrics(attempts){
 const n=attempts.length,ok=attempts.filter(a=>a.status==="ok"),called=attempts.filter(a=>a.toolRecordId!==null),correct=ok.filter(a=>{const t=suite.tasks.find(t=>t.id===a.taskId);return a.toolRecordId===t.recordId&&a.answer.replace(/^[ \t\r\n]+|[ \t\r\n]+$/g,"")===suite.records[t.recordId]}).length;
 const elapsed=attempts.reduce((s,a)=>s+a.elapsedMs,0),requests=attempts.reduce((s,a)=>s+a.requestCount,0);
 const tokensKnown=attempts.every(a=>a.status==="ok"&&a.completionTokens!==null),tokens=tokensKnown?attempts.reduce((s,a)=>s+a.completionTokens,0):null;
 const m=(id,value,unit,method,sampleSize=n)=>({id,value,unit,method,sampleSize});
 return [m("task_success",round(100*correct/n),"%","required record lookup and exact ASCII-trimmed answer; all attempts"),
 m("response_success",round(100*ok.length/n),"%","valid final response; all attempts"),
 m("tool_execution_rate",round(100*called.length/n),"%","one allowed lookup executed; all attempts"),
 m("mean_attempt_time",round(elapsed/n/1000),"s","client wall time including tool loop; all attempts"),
 m("total_attempt_time",round(elapsed/1000),"s","sum of client wall times; sequential attempts"),
 m("model_requests",requests,"requests","sum of initiated model requests"),
 m("tool_calls",called.length,"calls","sum of executed allowlisted tool calls"),
 m("reported_completion_tokens",tokens,"tokens","endpoint usage; null unless every attempt completed with usage",tokens===null?null:n)];
}
export function validateToolEvidence(run){
 const b=run.benchmark,e=run.evidence,c=b.constraints,fail=message=>[{path:"evidence",message}];
 if(b.version!==suite.version||b.taskSet!==suite.taskSet||b.protocol!=="controlled-stack"||run.source.kind!=="runner")return fail("Unsupported tool smoke protocol or source");
 if(!own(c,["repeats","temperature","maxTokens","timeoutSeconds","stream","concurrency","retries","maxRequestsPerTask","suiteSha256","adapter"])||!Number.isInteger(c.repeats)||c.repeats<1||c.repeats>5||c.temperature!==0||!Number.isInteger(c.maxTokens)||c.maxTokens<1||c.maxTokens>4096||!Number.isInteger(c.timeoutSeconds)||c.timeoutSeconds<1||c.timeoutSeconds>300||c.stream!==false||c.concurrency!==1||c.retries!==0||c.maxRequestsPerTask!==2||c.suiteSha256!==toolSuiteDigest||c.adapter!=="openai-tool-loop-v1")return fail("Invalid tool smoke constraints");
 if(!own(e,["format","suiteSha256","attempts"])||e.format!=="tool-smoke-v1"||e.suiteSha256!==toolSuiteDigest||!Array.isArray(e.attempts)||e.attempts.length!==suite.tasks.length*c.repeats)return fail("Missing or incomplete pinned tool evidence");
 const nodes=run.stack.components;
 const adapter=nodes.find(x=>x.id==="harnessary-tool-smoke-adapter");
 const tool=nodes.find(x=>x.id==="harnessary-fixture-lookup");
 if(adapter?.kind!=="harness"||adapter.version!=="tool-smoke-v1"||tool?.kind!=="tool"||tool.version!=="tool-smoke-v1"||!run.stack.edges.some(x=>x.from===adapter.id&&x.to===tool.id&&x.relation==="uses")||!run.stack.edges.some(x=>x.from===adapter.id&&x.relation==="invokes"&&nodes.some(n=>n.id===x.to&&n.kind==="model")))return fail("Required adapter, model and tool graph missing");
 for(const [i,a] of e.attempts.entries()){
   const task=suite.tasks[i%suite.tasks.length],repeat=Math.floor(i/suite.tasks.length)+1;
   if(!own(a,["taskId","repeat","status","elapsedMs","answer","promptTokens","completionTokens","requestCount","toolRecordId","toolResult"])||a.taskId!==task.id||a.repeat!==repeat||!statuses.includes(a.status)||!uint(a.elapsedMs)||!token(a.promptTokens)||!token(a.completionTokens)||![1,2].includes(a.requestCount))return fail("Invalid attempt at index "+i);
   if(a.toolRecordId===null){if(a.toolResult!==null||a.requestCount!==1||a.status==="ok"||a.status==="answer-too-long")return fail("Inconsistent missing tool result at "+i)}
   else if(typeof a.toolRecordId!=="string"||!Object.hasOwn(suite.records,a.toolRecordId)||a.toolResult!==suite.records[a.toolRecordId]||a.requestCount!==2||a.status==="unexpected-tool-call")return fail("Invalid executed tool result at "+i);
   if(a.status==="ok"){if(typeof a.answer!=="string"||Array.from(a.answer).length>512)return fail("Invalid answer at "+i)}
   else if(a.answer!==null||a.promptTokens!==null||a.completionTokens!==null)return fail("Failed attempts cannot assert final answer or complete usage");
 }
 const expected=deriveToolMetrics(e.attempts),actual=run.metrics;
 if(expected.length!==actual.length||expected.some((m,i)=>{const a=actual[i];return m.id!==a.id||m.unit!==a.unit||m.method!==a.method||m.sampleSize!==a.sampleSize||(m.value===null?a.value!==null:typeof a.value!=="number"||Math.abs(a.value-m.value)>0.000001)}))return fail("Metrics do not agree with retained tool attempts");
 return [];
}
