import {canonicalJSON} from "./core.mjs";
import {createHash} from "node:crypto";
const hash=x=>createHash("sha256").update(canonicalJSON(x)).digest("hex");
export function metricIdentity(m){return [m.id,m.unit,m.method,m.sampleSize]}
export function compareReproduction(a,b,metric,tolerance){
 if(!Array.isArray(metric)||metric.length!==4||typeof tolerance!=="number"||!Number.isFinite(tolerance)||tolerance<0)throw Error("Invalid predetermined metric or tolerance");
 if(a.source.kind!=="runner"||b.source.kind!=="runner"||!a.evidence||!b.evidence)throw Error("Reproduction requires separately recorded runner evidence");
 if(canonicalJSON(a.stack)!==canonicalJSON(b.stack)||canonicalJSON(a.benchmark)!==canonicalJSON(b.benchmark))throw Error("Exact declared stack and protocol required");
 if(new Date(b.recordedAt).getTime()<=new Date(a.recordedAt).getTime())throw Error("Candidate must be recorded after baseline");
 if(hash(a.evidence)===hash(b.evidence))throw Error("Identical evidence cannot be a reproduction");
 if(["repeat-v1","repeat-v2","repeat-v3"].includes(a.evidence.format) && a.evidence.format===b.evidence.format){
  // Compare identical pass observations including durations, independent of dates and pass order.
  const observations=e=>hash(e.passes.map(p=>hash(p.rows)).sort());
  if(observations(a.evidence)===observations(b.evidence))
   throw Error("Identical retained observations cannot establish a new reproduction");
 }
 for(const key of ["artifactSha256","reportSha256"]){if(a.evidence[key]&&a.evidence[key]===b.evidence[key])throw Error("Reused original artifact cannot be a reproduction")}
 const get=r=>r.metrics.find(m=>canonicalJSON(metricIdentity(m))===canonicalJSON(metric));
 const left=get(a),right=get(b);
 if(!left||!right||!Number.isFinite(left.value)||!Number.isFinite(right.value))throw Error("Comparable nonmissing metric required");
 const delta=right.value-left.value;
 if(!Number.isFinite(delta))throw Error("Unrepresentable metric delta");
 return {metric,tolerance,baseline:left.value,candidate:right.value,delta,agreement:Math.abs(delta)<=tolerance?"within-tolerance":"outside-tolerance",baselineEvidenceSha256:hash(a.evidence),candidateEvidenceSha256:hash(b.evidence),stackSha256:hash(a.stack),protocolSha256:hash(a.benchmark),scope:"matching declared stack and protocol; separate contributor accounts; no identity or execution attestation"};
}
