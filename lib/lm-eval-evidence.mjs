import {canonicalJSON} from "./core.mjs";
const own=(x,keys)=>x&&typeof x==="object"&&!Array.isArray(x)&&Object.keys(x).length===keys.length&&keys.every(k=>Object.hasOwn(x,k));
const hash=x=>typeof x==="string"&&/^[a-f0-9]{64}$/.test(x);
const count=x=>x===null||Number.isInteger(x)&&x>0&&x<=2147483647;
const safe=x=>typeof x==="string"&&x.length>0&&x.length<=200&&/^[A-Za-z0-9_.:/@+ ,()-]+$/.test(x);
export function validateLmEval(run){
 const fail=message=>[{path:"evidence",message}],b=run.benchmark,c=b.constraints,e=run.evidence;
 if(b.protocol!=="framework-summary"||!b.id.startsWith("lm-eval/")||b.id!=="lm-eval/"+b.taskSet||!safe(b.taskSet)||!safe(b.version))return fail("Expected artifact-scoped lm-eval task summary");
 if(!own(c,["adapter","frameworkVersion","artifactSha256","sampleCount","originalCount","fewshot","comparability"])||c.adapter!=="lm-eval-summary-v1"||!safe(c.frameworkVersion)||!hash(c.artifactSha256)||!count(c.sampleCount)||!count(c.originalCount)||c.sampleCount!==null&&c.originalCount!==null&&c.sampleCount>c.originalCount||!(c.fewshot===null||Number.isInteger(c.fewshot)&&c.fewshot>=0&&c.fewshot<=2147483647)||c.comparability!=="artifact-scoped")return fail("Incomplete summary protocol");
 if(run.source.kind!=="external"||run.source.reference!=="https://github.com/EleutherAI/lm-evaluation-harness")return fail("Invalid framework provenance");
 if(!run.stack.components.some(x=>x.id==="harnessary-lm-eval"&&x.kind==="environment"&&x.name==="lm-evaluation-harness"&&x.version===(c.frameworkVersion==="unknown"?null:c.frameworkVersion)&&x.config.role==="evaluation-framework"))return fail("Framework component missing");
 if(!own(e,["format","artifactSha256","rows"])||e.format!=="lm-eval-summary-v1"||e.artifactSha256!==c.artifactSha256||!Array.isArray(e.rows)||e.rows.length<1||e.rows.length>128)return fail("Invalid aggregate evidence");
 const seen=new Set();
 for(const row of e.rows){if(!own(row,["id","value","higherIsBetter"])||!safe(row.id)||seen.has(row.id)||!(row.value===null||typeof row.value==="number"&&Number.isFinite(row.value))||!(row.higherIsBetter===null||typeof row.higherIsBetter==="boolean"))return fail("Invalid reported metric");seen.add(row.id)}
 const expected=e.rows.map(r=>({id:r.id,value:r.value,unit:"native score",method:"lm-eval reported aggregate (not recomputed)",sampleSize:c.sampleCount}));
 if(canonicalJSON(expected)!==canonicalJSON(run.metrics))return fail("Metrics disagree with imported aggregate");
 return [];
}
