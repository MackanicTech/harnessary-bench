import {canonicalJSON} from "./core.mjs";
export function projectedStack(stack,componentId){
 const selected=stack.components.filter(c=>c.id===componentId);
 if(selected.length!==1)throw Error("Select exactly one declared component ID");
 const {name:_,...shape}=stack;
 return {...shape,components:stack.components.map(c=>c.id===componentId?{id:c.id,kind:c.kind,hostId:c.hostId}:c)};
}
export function neighborContext(run,componentId,metricId){
 if(["published-summary","framework-summary"].includes(run.benchmark.protocol))throw Error("Aggregate publisher reports do not qualify for matched stack comparisons");
 const component=run.stack.components.find(c=>c.id===componentId),metric=run.metrics.find(m=>m.id===metricId);
 if(!component||!metric||metric.value===null||!Number.isFinite(metric.value))throw Error("Choose a declared component and a nonmissing metric");
 return {projection:projectedStack(run.stack,componentId),component,metric,benchmark:run.benchmark,origin:run.source.kind,evidenceFormat:run.evidence?.format??null};
}
export function isNeighbor(a,b,componentId,metricId){
 try{
 const x=neighborContext(a,componentId,metricId),y=neighborContext(b,componentId,metricId);
 return canonicalJSON(x.projection)===canonicalJSON(y.projection)&&canonicalJSON(x.benchmark)===canonicalJSON(y.benchmark)&&x.origin===y.origin&&x.evidenceFormat===y.evidenceFormat&&canonicalJSON([x.metric.id,x.metric.unit,x.metric.method,x.metric.sampleSize])===canonicalJSON([y.metric.id,y.metric.unit,y.metric.method,y.metric.sampleSize]);
 }catch{return false}
}
