import spec from "../registry/arc-v1.json" with {type:"json"};
import groundTruth from "../registry/arc-ground-truth-v1.json" with {type:"json"};
const own=(x,ks)=>x!==null&&typeof x==="object"&&!Array.isArray(x)&&Object.keys(x).length===ks.length&&ks.every(k=>Object.hasOwn(x,k));
const int=(x,lo=0,hi=2147483647)=>Number.isSafeInteger(x)&&x>=lo&&x<=hi;
const nullable=x=>x===null||int(x);
const round=x=>Math.round(x*1000)/1000;
export const arcSpec=spec;
export function deriveArcMetrics(attempts){
 const n=attempts.length,ok=attempts.filter(a=>a[0]==="ok"),correct=ok.filter(a=>a[2]===a[3]).length,elapsed=attempts.reduce((s,a)=>s+a[1],0);
 const known=attempts.every(a=>a[0]==="ok"&&a[5]!==null),tokens=known?attempts.reduce((s,a)=>s+a[5],0):null;
 const m=(id,value,unit,method,sampleSize=n)=>({id,value,unit,method,sampleSize});
 return [m("task_success",round(100*correct/n),"%","strict single-letter exact choice; all scheduled ARC rows"),m("response_success",round(100*ok.length/n),"%","valid choice; all scheduled ARC rows"),m("mean_attempt_time",round(elapsed/n/1000),"s","client wall time; all scheduled ARC rows"),m("total_attempt_time",round(elapsed/1000),"s","sum of client wall times; sequential requests"),m("reported_completion_tokens",tokens,"tokens","endpoint usage; null unless all choices valid with usage",known?n:null)];
}
export function validateArcEvidence(run){
 const c=run.benchmark.constraints,e=run.evidence,b=run.benchmark,fail=message=>[{path:"evidence",message}];
 if(b.id!==spec.id||b.version!==spec.version||b.protocol!=="model"||run.source.kind!=="runner")return fail("Unsupported ARC protocol");
 const split=typeof c.split==="string"&&Object.hasOwn(spec.splits,c.split)?spec.splits[c.split]:null;
 if(!split||b.taskSet!==c.split+"-test"||!own(c,["adapter","datasetRevision","datasetSha256","split","selection","offset","count","temperature","maxTokens","timeoutSeconds","stream","concurrency","retries"])||c.adapter!==spec.version||c.datasetRevision!==spec.revision||c.datasetSha256!==split.sha256||c.selection!=="contiguous-file-order"||!int(c.offset,0,split.count-1)||!int(c.count,1,split.count)||c.offset+c.count>split.count||c.temperature!==0||!int(c.maxTokens,1,4096)||!int(c.timeoutSeconds,1,300)||c.stream!==false||c.concurrency!==1||c.retries!==0)return fail("Invalid pinned ARC dataset, selection or workload");
 if(!own(e,["format","attempts"])||e.format!=="arc-choice-v1"||!Array.isArray(e.attempts)||e.attempts.length!==c.count)return fail("Every scheduled ARC row must be present");
 const key=groundTruth.splits[c.split];
 if(groundTruth.revision!==spec.revision||!key||key.sha256!==split.sha256||key.answers.length!==split.count||key.choiceCounts.length!==split.count)return fail("Server ground truth unavailable for pinned dataset");
 for(const [i,a] of e.attempts.entries()){
  if(!Array.isArray(a)||a.length!==7||!["ok","invalid-answer","http-error","timeout","network-error","invalid-response"].includes(a[0])||!int(a[1])||!int(a[6],2,8)||typeof a[3]!=="string"||a[3].length!==1||!"ABCDEFGH".slice(0,a[6]).includes(a[3])||!nullable(a[4])||!nullable(a[5]))return fail("Malformed ARC attempt");
  if(a[3]!==key.answers[c.offset+i]||a[6]!==Number(key.choiceCounts[c.offset+i]))return fail("Submitted target or choice count differs from pinned ground truth at row "+(c.offset+i));
  if(a[0]==="ok"){if(typeof a[2]!=="string"||a[2].length!==1||!"ABCDEFGH".slice(0,a[6]).includes(a[2]))return fail("Invalid predicted choice")}
  else if(a[2]!==null||a[4]!==null||a[5]!==null)return fail("Failed attempts cannot assert choice or usage");
 }
 const adapter=run.stack.components.find(c=>c.id==="harnessary-arc-choice-adapter");
 if(adapter?.kind!=="harness"||adapter.version!==spec.version||!run.stack.edges.some(x=>x.from===adapter.id&&x.relation==="invokes"&&run.stack.components.some(m=>m.kind==="model"&&m.id===x.to)))return fail("Missing declared ARC adapter graph");
 const expected=deriveArcMetrics(e.attempts);
 if(expected.length!==run.metrics.length||expected.some((m,i)=>{const a=run.metrics[i];return m.id!==a.id||m.unit!==a.unit||m.method!==a.method||m.sampleSize!==a.sampleSize||(m.value===null?a.value!==null:typeof a.value!=="number"||Math.abs(a.value-m.value)>0.000001)}))return fail("Metrics disagree with retained ARC choices");
 return [];
}
