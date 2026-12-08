import catalog from "../registry/published-reports-v1.json" with {type:"json"};
import {createHash} from "node:crypto";
import {canonicalJSON} from "./core.mjs";
export const publishedCatalog=catalog;
const hash=x=>createHash("sha256").update(canonicalJSON(x)).digest("hex");
const comp=(id,kind,name,config)=>({id,kind,name,version:null,hostId:null,config});
export function publishedRun(recordId){
 const r=catalog.records.find(x=>x.id===recordId);if(!r)return null;
 const p=catalog.reports.find(x=>x.id===r.reportId);if(!p)throw Error("Catalog report missing");
 const components=[comp("model","model",r.model,{provider:r.provider,revisionDisclosure:"publisher model label only"})],edges=[];
 if(r.harness){components.push(comp("harness","harness",r.harness,{revisionDisclosure:"publisher agent label only"}));edges.push({from:"harness",to:"model",relation:"invokes"})}
 if(p.publisher==="Inspect Evals")components.push(comp("evaluator","environment","Inspect AI",{role:"evaluation-framework",revisionDisclosure:"unknown"}));
 if(r.tool){const kind=r.tool.startsWith("KV memory")?"memory":"tool";components.push(comp("reported-integration",kind,r.tool,{configurationDisclosure:"unknown"}));if(r.harness)edges.push({from:"harness",to:"reported-integration",relation:"uses"})}
 const metrics=[{id:"published_accuracy",value:r.accuracy,unit:"%",method:p.method,sampleSize:p.sampleSize}];
 if(r.stderr!==null)metrics.push({id:"published_accuracy_stderr",value:r.stderr,unit:"percentage points",method:"publisher reported standard error converted to percentage points",sampleSize:p.sampleSize});
 return {schemaVersion:1,recordedAt:(p.date??catalog.observedDate)+"T00:00:00.000Z",stack:{name:r.model+(r.harness?" · "+r.harness:""),execution:"undisclosed",hosts:[],components,edges},
 benchmark:{id:p.benchmark,version:p.version??"reported-unknown",protocol:"published-summary",taskSet:p.scope,constraints:{reportId:p.id,publisher:p.publisher,source:p.source,reportedDate:p.date,retrievedDate:catalog.observedDate,recordedAtMeaning:p.date?"reported evaluation date only":"retrieval date; execution date unknown",taskIdsKnown:false,rawEvidenceAvailable:false,reportedSampleSize:p.sampleSize,aggregation:"publisher-native summary; not Harnessary scoring"}},
 metrics,source:{kind:"external",reference:p.source},evidence:{format:"published-report-v1",recordId:r.id,extractionSha256:hash({report:p,record:r,observedDate:catalog.observedDate})}};
}
export function validatePublished(run){
 const e=run.evidence,expected=e?.format==="published-report-v1"&&typeof e.recordId==="string"?publishedRun(e.recordId):null;
 if(!expected||canonicalJSON(expected)!==canonicalJSON(run))return [{path:"evidence",message:"Published summary must exactly match a reviewed catalog record"}];
 return [];
}
