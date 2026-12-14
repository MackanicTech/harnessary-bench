import suite from "../registry/chat-smoke-v1.json" with {type:"json"};
import {createHash} from "node:crypto";
import {canonicalJSON} from "./core.mjs";
import {toolSuite,validateToolEvidence} from "./tool-evidence.mjs";
import {nativeSpec,validateNativeEvidence} from "./native-evidence.mjs";
import {perfSpec,validatePerfEvidence} from "./perf-evidence.mjs";
import {arcSpec,validateArcEvidence} from "./arc-evidence.mjs";
import {validateExternalEvidence} from "./external-evidence.mjs";
import {validatePublished} from "./published.mjs";
import {validateLmEval} from "./lm-eval-evidence.mjs";
import {validateSuiteEvidence} from "./suite-evidence.mjs";
import {validateRepeatEvidence} from "./repeat-evidence.mjs";
const statuses=["ok","http-error","timeout","network-error","invalid-response","answer-too-long"];
const own=(x,ks)=>x!==null&&typeof x==="object"&&!Array.isArray(x)&&Object.keys(x).length===ks.length&&ks.every(k=>Object.hasOwn(x,k));
const uint=x=>Number.isSafeInteger(x)&&x>=0&&x<=2147483647;
const token=x=>x===null||uint(x);
const round=x=>Math.round(x*1000)/1000;
export const smokeSuite=suite;
export const suiteDigest=createHash("sha256").update(canonicalJSON(suite)).digest("hex");
export function deriveSmokeMetrics(attempts){
  const n=attempts.length,ok=attempts.filter(x=>x.status==="ok"),correct=ok.filter(x=>x.answer.replace(/^[ \t\r\n]+|[ \t\r\n]+$/g,"")===suite.tasks.find(t=>t.id===x.taskId).answer).length;
  const time=attempts.reduce((s,x)=>s+x.elapsedMs,0);
  const tokensKnown=attempts.every(x=>x.status==="ok"&&x.completionTokens!==null);
  const completions=tokensKnown?attempts.reduce((s,x)=>s+x.completionTokens,0):null;
  const m=(id,value,unit,method,sampleSize=n)=>({id,value,unit,method,sampleSize});
  return [m("task_success",round(100*correct/n),"%","exact ASCII-trimmed answer; all attempts including failures"),
    m("response_success",round(100*ok.length/n),"%","valid response; all attempts"),
    m("mean_attempt_time",round(time/n/1000),"s","client wall time; all attempts"),
    m("total_attempt_time",round(time/1000),"s","sum of client wall times; sequential requests"),
    m("reported_completion_tokens",completions,"tokens","endpoint usage; null unless all attempts report usage",completions===null?null:n),
    m("reported_end_to_end_token_rate",completions!==null&&time>0?round(completions/(time/1000)):null,"tokens/s","endpoint completion tokens / client wall time; not decode throughput",completions!==null&&time>0?n:null)];
}
export function validateEvidence(run){
  const e=run.evidence,b=run.benchmark;
  if(b.id.startsWith("harnessary-repeat/")||["repeat-v1","repeat-v2","repeat-v3"].includes(e?.format))return validateRepeatEvidence(run);
  if(b.id.startsWith("harnessary-suite/")||e?.format==="benchmark-suite-v1")return validateSuiteEvidence(run);
  if(b.protocol==="framework-summary"||b.id.startsWith("lm-eval/")||e?.format==="lm-eval-summary-v1")return validateLmEval(run);
  if(b.protocol==="published-summary"||e?.format==="published-report-v1")return validatePublished(run);
  if(b.id===arcSpec.id)return validateArcEvidence(run);
  if(b.id===perfSpec.id)return validatePerfEvidence(run);
  if(b.id===nativeSpec.id)return validateNativeEvidence(run);
  if(b.id===toolSuite.id)return validateToolEvidence(run);
  if(b.id!==suite.id&&e?.format==="external-eval-v1")return validateExternalEvidence(run);
  if(b.id!==suite.id)return e===undefined?[]:[{path:"evidence",message:"Evidence format is not registered for this benchmark"}];
  const fail=message=>[{path:"evidence",message}];
  if(b.version!==suite.version||b.protocol!=="model"||b.taskSet!==suite.taskSet)return fail("Unsupported smoke protocol");
  if(!own(e,["format","suiteSha256","attempts"])||e.format!=="chat-smoke-v1"||e.suiteSha256!==suiteDigest||!Array.isArray(e.attempts))return fail("Expected pinned smoke evidence and matching suite digest");
  const c=b.constraints;
  if(!own(c,["repeats","temperature","maxTokens","timeoutSeconds","stream","concurrency","retries","suiteSha256","adapter"])||!Number.isInteger(c.repeats)||c.repeats<1||c.repeats>5||c.temperature!==0||!Number.isInteger(c.maxTokens)||c.maxTokens<1||c.maxTokens>4096||!Number.isInteger(c.timeoutSeconds)||c.timeoutSeconds<1||c.timeoutSeconds>300||c.stream!==false||c.concurrency!==1||c.retries!==0||c.suiteSha256!==suiteDigest||c.adapter!=="openai-chat-v1")return fail("Invalid smoke constraints");
  if(e.attempts.length!==suite.tasks.length*c.repeats)return fail("Every scheduled task and repeat must be present");
  for(const [i,a] of e.attempts.entries()){
    const task=suite.tasks[i%suite.tasks.length],repeat=Math.floor(i/suite.tasks.length)+1;
    if(!own(a,["taskId","repeat","status","elapsedMs","answer","promptTokens","completionTokens"])||a.taskId!==task.id||a.repeat!==repeat||!statuses.includes(a.status)||!uint(a.elapsedMs)||!token(a.promptTokens)||!token(a.completionTokens))return fail("Invalid attempt or order at index "+i);
    if(a.status==="ok"){
      if(typeof a.answer!=="string"||Array.from(a.answer).length>512)return fail("Invalid answer at index "+i);
    }else if(a.answer!==null||a.promptTokens!==null||a.completionTokens!==null)return fail("Failed attempts cannot assert response or usage");
  }
  if(run.source.kind!=="runner")return fail("Built-in smoke submissions must use runner source");
  const expected=deriveSmokeMetrics(e.attempts),actual=run.metrics;
  if(expected.length!==actual.length||expected.some((m,i)=>{const a=actual[i];return m.id!==a.id||m.unit!==a.unit||m.method!==a.method||m.sampleSize!==a.sampleSize||(m.value===null?a.value!==null:typeof a.value!=="number"||Math.abs(a.value-m.value)>0.000001)}))return fail("Metrics do not agree with retained attempts");
  return [];
}
