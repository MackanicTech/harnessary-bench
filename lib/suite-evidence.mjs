import {createHash} from "node:crypto";
import {canonicalJSON} from "./core.mjs";
import catalog from "../registry/benchmark-suite-v1.json" with {type:"json"};
import {validatePerformanceResult} from "./suite-performance-evidence.mjs";
import {validateToolWorkloadResult} from "./suite-workload-evidence.mjs";

export const suiteCatalogSha256=createHash("sha256").update(canonicalJSON(catalog)).digest("hex");
const hash=x=>createHash("sha256").update(canonicalJSON(x)).digest("hex");
const object=x=>x!==null&&typeof x==="object"&&!Array.isArray(x);
const sha=x=>typeof x==="string"&&/^[a-f0-9]{64}$/.test(x);
const bounded=(v,max=2147483647)=>typeof v==="number"&&Number.isFinite(v)&&v>=0&&v<=max;
const validDate=x=>typeof x==="string"&&Number.isFinite(Date.parse(x))&&/^\d{4}-\d{2}-\d{2}T.*Z$/.test(x);
const matches=new Map(catalog.benchmarks.map(b=>[b.id,b]));

// Compact summaries preserve source artifacts and declared outcome rows.
// These checks establish internal consistency, not independent execution or
// upstream leaderboard qualification. Raw answer/tool logs remain private.
export function validateSuiteEvidence(run){
  const fail=message=>[{path:"evidence",message}];
  const e=run.evidence,b=run.benchmark,c=b?.constraints;
  if(!object(e)||e.format!=="benchmark-suite-v1"||!sha(e.planSha256)||!sha(e.recipeSha256)||!sha(e.resultSha256)||!Number.isSafeInteger(e.plannedCellCount)||e.plannedCellCount<1||e.plannedCellCount>256||typeof e.cellId!=="string"||!/^[A-Za-z0-9_-]{1,180}$/.test(e.cellId)||!Number.isSafeInteger(e.repeat)||e.repeat<1||e.repeat>5)return fail("Invalid suite receipt identity");
  const spec=matches.get(e.benchmarkId),r=e.result;
  const version=r?.protocolVersion;
  const supported=version==="1"||version==="2"&&(spec?.runner==="performance"||["tool-use","agentic"].includes(spec?.id));
  if(!spec||!supported||b.id!=="harnessary-suite/"+spec.id||b.version!==version||b.protocol!=="controlled-stack"||b.taskSet!==spec.id+"-v"+version||run.source.kind!=="runner")return fail("Unsupported suite benchmark identity");
  if(!object(c)||c.adapter!=="benchmark-suite-v1"||c.catalogSha256!==suiteCatalogSha256||!sha(c.runnerSha256)||c.executionMode!==spec.executionMode||c.scope!==(spec.runner==="upstream"?"upstream-adapter":"public-diagnostic"))return fail("Invalid suite protocol constraints");
  if(!object(r)||r.schemaVersion!==1||r.kind!==spec.runner||r.benchmarkId!==spec.id||!validDate(r.startedAt)||!validDate(r.finishedAt)||Date.parse(r.finishedAt)<Date.parse(r.startedAt)||run.recordedAt!==r.finishedAt)return fail("Invalid adapter result identity or timestamps");
  if(!object(r.settings)||canonicalJSON(c.settings)!==canonicalJSON(r.settings)||hash(r)!==e.resultSha256||canonicalJSON(run.metrics)!==canonicalJSON(r.metrics))return fail("Retained adapter summary does not match metrics or protocol");
  if(!Array.isArray(r.attempts)||r.attempts.length>4096||!Array.isArray(r.artifacts)||r.artifacts.length>128)return fail("Unbounded adapter evidence");
  if(r.artifacts.some(a=>!object(a)||typeof a.path!=="string"||a.path.length>500||a.path.startsWith("/")||a.path.includes("\\")||a.path.split("/").some(p=>p===".."||p==="")||!sha(a.sha256)||!Number.isSafeInteger(a.bytes)||a.bytes<0))return fail("Invalid relative artifact reference");
  if(r.kind!=="upstream"&&!r.attempts.length&&!(r.kind==="performance"&&version==="2"&&object(r.attemptTable)))return fail("Native suite result needs retained attempts");
  if(r.kind==="upstream"&&r.status!=="completed")return fail("Upstream scores require a completed evaluation; unsuccessful stages remain receipts");
  if(r.evidenceSummary!==undefined){
    const s=r.evidenceSummary;
    if(r.kind!=="upstream"||!object(s)||s.format!=="upstream-evidence-summary-v1"||s.detailMode!=="private-artifacts"
      ||![s.attemptCount,s.retainedAttemptCount,s.metricCount,s.retainedMetricCount,s.nativeArtifactCount,s.nativeArtifactBytes].every(n=>Number.isSafeInteger(n)&&n>=0)
      ||s.retainedAttemptCount!==r.attempts.length||s.retainedAttemptCount>s.attemptCount||s.retainedMetricCount!==r.metrics.length||s.retainedMetricCount>s.metricCount
      ||!object(s.attemptStatusCounts)||Object.keys(s.attemptStatusCounts).length>128
      ||Object.values(s.attemptStatusCounts).some(n=>!Number.isSafeInteger(n)||n<0)
      ||Object.values(s.attemptStatusCounts).reduce((a,b)=>a+b,0)!==s.attemptCount
      ||!(s.passedAttemptCount===null||Number.isSafeInteger(s.passedAttemptCount)&&s.passedAttemptCount>=0&&s.passedAttemptCount<=s.attemptCount)
      ||!sha(s.fullResultSha256)||!sha(s.artifactIndexSha256)
      ||!r.artifacts.some(a=>a.sha256===s.fullResultSha256)||!r.artifacts.some(a=>a.sha256===s.artifactIndexSha256))return fail("Invalid bounded upstream evidence summary");
  }
  if(r.kind==="performance"){
    const problems=validatePerformanceResult(r);
    if(problems.length)return problems;
  }
  if(r.kind==="workload"){
    const statuses=version==="2"?["passed","failed","invalid-tool-call","tool-budget-exhausted"]:["passed","repaired","failed"];
    if(r.attempts.some(a=>!object(a)||typeof a.taskId!=="string"||typeof a.success!=="boolean"||!statuses.includes(a.status)||!bounded(a.elapsedMs)||!Number.isSafeInteger(a.requestCount)||a.requestCount<1||!Number.isSafeInteger(a.responseSuccessCount)||a.responseSuccessCount<0||a.responseSuccessCount>a.requestCount||!Array.isArray(a.requestStatuses)||a.requestStatuses.length!==a.requestCount))return fail("Invalid workload outcome summary");
    const n=r.attempts.length,success=r.attempts.filter(a=>a.success).length;
    const metric=run.metrics.find(m=>m.id==="task_success");
    if(!metric||metric.sampleSize!==n||metric.value===null||Math.abs(metric.value-100*success/n)>.00051)return fail("Workload success does not agree with retained outcomes");
    const expected=r.settings.caseLimit*r.settings.repeats*(spec.id==="structured-output"?r.settings.structuredModes?.length:1);
    if(n!==expected)return fail("Every selected case, mode and repeat must remain present");
    if(version==="2"){
      const problems=validateToolWorkloadResult(r);
      if(problems.length)return problems;
    }
  }
  const harness=run.stack.components.find(x=>x.id==="harnessary-suite-adapter");
  if(harness?.kind!=="harness"||harness.version!==catalog.version||!run.stack.edges.some(edge=>edge.from===harness.id&&edge.relation==="invokes"&&run.stack.components.some(m=>m.id===edge.to&&m.kind==="model")))return fail("Suite adapter graph is missing");
  const harnessEdges=run.stack.edges.filter(edge=>edge.from===harness.id||edge.to===harness.id);
  if(harnessEdges.length!==1)return fail("Unexpected suite adapter relationships");
  const originalStack={...run.stack,components:run.stack.components.filter(x=>x.id!==harness.id),edges:run.stack.edges.filter(edge=>edge.from!==harness.id&&edge.to!==harness.id)};
  if(hash(originalStack)!==e.recipeSha256)return fail("Declared recipe no longer matches the retained recipe identity");
  return [];
}
