import {protocolKey} from "./core.mjs";
export function metricIdentity(m){return JSON.stringify([m.id,m.unit,m.method,m.sampleSize])}
export function observedFrontier(records,protocol,qualityKey,resourceKey){
  if(!protocol||!qualityKey||!resourceKey||qualityKey===resourceKey)return [];
  const eligible=records.filter(r=>protocolKey(r.run)===protocol).flatMap(r=>{
    const q=r.run.metrics.find(m=>metricIdentity(m)===qualityKey),c=r.run.metrics.find(m=>metricIdentity(m)===resourceKey);
    return q&&c&&Number.isFinite(q.value)&&Number.isFinite(c.value)&&c.value>=0?[{id:r.id,name:r.run.stack.name,quality:q.value,resource:c.value,verification:r.verification}]:[];
  });
  // Never collapse trials or report a best-of-many observation as an average.
  return eligible.map(p=>({...p,frontier:!eligible.some(other=>other.quality>=p.quality&&other.resource<=p.resource&&(other.quality>p.quality||other.resource<p.resource))})).sort((a,b)=>a.resource-b.resource||b.quality-a.quality||a.id.localeCompare(b.id));
}
