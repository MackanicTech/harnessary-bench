import spec from "../registry/llama-bench-v1.json" with {type:"json"};
import {canonicalJSON} from "./core.mjs";
const own=(x,ks)=>x!==null&&typeof x==="object"&&!Array.isArray(x)&&Object.keys(x).length===ks.length&&ks.every(k=>Object.hasOwn(x,k));
const int=(x,lo,hi)=>Number.isSafeInteger(x)&&x>=lo&&x<=hi;
const sha=x=>typeof x==="string"&&/^[a-f0-9]{64}$/.test(x);
const revision=x=>typeof x==="string"&&/^[a-f0-9]{7,40}$/.test(x);
const configValue=x=>x===null||typeof x==="boolean"||(typeof x==="number"&&Number.isFinite(x))||(typeof x==="string"&&x.length<=500);
const round=x=>Math.round(x*1000)/1000;
export const nativeSpec=spec;
export function deriveNativeMetrics(e,c){
 const n=e.samplesNs.length,tokens=c.promptTokens+c.generationTokens;
 const seconds=e.samplesNs.map(ns=>ns/1e9),rates=seconds.map(s=>tokens/s);
 const mean=rates.reduce((a,b)=>a+b,0)/n,sd=n>1?Math.sqrt(rates.reduce((a,b)=>a+(b-mean)**2,0)/(n-1)):null;
 const sorted=[...seconds].sort((a,b)=>a-b),mid=Math.floor(n/2);
 const median=n%2?sorted[mid]:(sorted[mid-1]+sorted[mid])/2;
 const id=c.promptTokens&&c.generationTokens?"native_combined_tokens_per_s":c.promptTokens?"native_prefill_tokens_per_s":"native_generation_tokens_per_s";
 const m=(id,value,unit,method,sampleSize=n)=>({id,value,unit,method,sampleSize});
 return [m(id,round(mean),"tokens/s","mean of per-repetition tokens / native elapsed time; excludes tokenization and sampling"),
   m("native_throughput_sample_sd",sd===null?null:round(sd),"tokens/s","sample standard deviation of per-repetition throughput",sd===null?null:n),
   m("native_median_elapsed",round(median),"s","median native repetition elapsed time"),
   m("native_total_elapsed",round(seconds.reduce((a,b)=>a+b,0)),"s","sum of native repetition elapsed times")];
}
export function validateNativeEvidence(run){
 const e=run.evidence,b=run.benchmark,c=b.constraints,fail=message=>[{path:"evidence",message}];
 if(b.id!==spec.id||!revision(b.version)||b.protocol!=="model"||b.taskSet!=="native-token-workload-v1"||run.source.kind!=="runner")return fail("Unsupported native benchmark identity");
 if(!own(c,["adapter","promptTokens","generationTokens","contextDepth","repetitions"])||c.adapter!==spec.adapter||!int(c.promptTokens,0,1048576)||!int(c.generationTokens,0,1048576)||c.promptTokens+c.generationTokens===0||!int(c.contextDepth,0,1048576)||!int(c.repetitions,1,100))return fail("Invalid native workload");
 if(!own(e,["format","reportSha256","rowIndex","modelSha256","modelFileBytes","buildCommit","testTime","settings","samplesNs"])||e.format!==spec.adapter||!sha(e.reportSha256)||!sha(e.modelSha256)||!int(e.modelFileBytes,1,Number.MAX_SAFE_INTEGER)||!int(e.rowIndex,0,9999)||e.buildCommit!==b.version||typeof e.testTime!=="string"||!Number.isFinite(Date.parse(e.testTime))||new Date(e.testTime).toISOString()!==new Date(run.recordedAt).toISOString())return fail("Invalid native evidence provenance");
 if(!e.settings||typeof e.settings!=="object"||Array.isArray(e.settings)||Object.keys(e.settings).some(k=>!spec.configKeys.includes(k)||!configValue(e.settings[k]))||!int(e.settings.model_size,1,Number.MAX_SAFE_INTEGER)||!int(e.settings.model_n_params,1,Number.MAX_SAFE_INTEGER)||!int(e.settings.n_threads,1,65536))return fail("Invalid native settings");
 if(e.settings.embeddings||![null,undefined,"","none"].includes(e.settings.rpc_servers))return fail("Unsupported embedding or distributed RPC workload");
 if(!Array.isArray(e.samplesNs)||e.samplesNs.length!==c.repetitions||e.samplesNs.some(v=>!int(v,1,86400000000000)))return fail("Invalid or incomplete native duration samples");
 const models=run.stack.components.filter(x=>x.kind==="model"&&x.config.artifactSha256===e.modelSha256&&x.config.artifactSizeBytes===e.modelFileBytes);
 const engines=run.stack.components.filter(x=>x.kind==="engine"&&x.name==="llama.cpp"&&typeof x.version==="string"&&x.version.startsWith(e.buildCommit)&&canonicalJSON(x.config.llamaBench)===canonicalJSON(e.settings));
 if(models.length!==1||engines.length!==1||!run.stack.edges.some(x=>x.from===models[0].id&&x.to===engines[0].id&&x.relation==="served-by"))return fail("Declared model artifact and native engine settings must match evidence");
 const expected=deriveNativeMetrics(e,c);
 if(expected.length!==run.metrics.length||expected.some((m,i)=>{const a=run.metrics[i];return m.id!==a.id||m.unit!==a.unit||m.method!==a.method||m.sampleSize!==a.sampleSize||(m.value===null?a.value!==null:typeof a.value!=="number"||Math.abs(a.value-m.value)>0.000001)}))return fail("Metrics disagree with native duration samples");
 return [];
}
