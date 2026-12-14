import {createHash} from "node:crypto";
import {canonicalJSON,validateRun} from "./core.mjs";
import {residentPlacement,validBaseModelId} from "./memory.mjs";
import {rankedDefinition,rankedScore} from "./ranked.mjs";
import release from "../registry/bench-release.json" with {type:"json"};

export const practical=["coding","reschedule","evidence","inventory","dispatch-medium"];
const hash=value=>createHash("sha256").update(canonicalJSON(value)).digest("hex");
const sides=["A","B"];
export const context=stack=>stack.components.find(c=>c.kind==="engine")?.config.contextTokensPerSlot;
const validContext=n=>Number.isSafeInteger(n)&&n>0&&n<=2**24;

export function inspectStack(stack,modelId,memory=null) {
  const blockers=[],advice=[];
  if (!stack || typeof stack!=="object" || Array.isArray(stack)) return {blockers:["Supply a stack JSON object."],advice};
  // Reuse the schema without inventing a benchmark or a score.
  for(const error of validateRun({stack})) {
    if(error.path==="stack"||error.path.startsWith("stack.")) blockers.push(error.path+" · "+error.message);
  }
  if(stack.execution!=="fully-local") blockers.push("Confirm fully-local execution before ranked testing.");
  if(stack.hosts?.length!==1) blockers.push("Declare one local host for this comparison.");
  if(blockers.length) return {blockers,advice};
  const parts=stack.components;
  const model=parts.find(c=>c.id==="model"&&c.kind==="model");
  const engines=parts.filter(c=>c.kind==="engine"), engine=engines[0];
  if(!model) blockers.push('Include a model component with ID "model".');
  if(typeof modelId!=="string"||!modelId.trim()||model?.config.apiModel!==modelId)
    blockers.push("The model config.apiModel must match the server model ID exactly.");
  if(parts.some(c=>["ranked-v2","ranked-v3"].includes(c.id))) blockers.push("Remove reserved ranked-v2 and ranked-v3 clients. The combiner adds its own.");
  if(parts.length>=256||stack.edges.length>=1024) blockers.push("Leave space for the ranked client and edge.");
  if(engines.length!==1) blockers.push("Declare one serving engine.");
  for(const [label,c] of [["model",model],["engine",engine]]) {
    if(!c?.version) advice.push("Record the exact "+label+" revision.");
    if(!c?.hostId) (memory?blockers:advice).push("Link the "+label+" to its host.");
  }
  if(engine?.config.identityStatus==="not inventoried") advice.push("Replace the starter engine with the actual server.");
  if(!parts.some(c=>c.kind==="quantization")) advice.push("Record the quantization or native precision.");
  const host=stack.hosts[0];
  if(!host.cpu||!host.ramMiB||host.gpus.some(g=>!g.vramMiB)) advice.push("Complete the CPU, RAM and GPU inventory.");
  const slot=context(stack), placement=engine?.config.placement, base=model?.config.baseModelId;
  if(slot==null) (memory?blockers:advice).push("Record the active per-slot context in engine.config.contextTokensPerSlot.");
  else if(!validContext(slot)) blockers.push("The context per slot must be an integer between 1 and 16777216.");
  if(base!=null&&!validBaseModelId(base)) blockers.push("Use an owner/model identifier for config.baseModelId.");
  if(memory){
    if(!Object.hasOwn(residentPlacement,memory)||placement!==residentPlacement[memory])
      blockers.push("Declare resident engine placement matching ram (cpu), vram (gpu) or unified (unified).");
    if(!base) advice.push("Identify the original model with model.config.baseModelId for comparisons across models.");
    if(memory==="vram" && (host.gpus.length!==1||host.gpus[0].count!==1||!/NVIDIA|GeForce|Quadro|RTX/i.test(host.gpus[0].name)))
      blockers.push("VRAM measurement requires a single NVIDIA device.");
  }
  return {blockers,advice};
}

export function makePlan(task,profiles,reasoning="server",memory=null) {
  if(memory!==null && !Object.hasOwn(residentPlacement,memory)) throw Error("Select ram, vram or unified memory.");
  if(!["server","capped"].includes(reasoning)) throw Error("Choose server or capped reasoning.");
  const tasks=(task==="overall"?practical:[task]).map(id=>{
    const version=id==="dispatch-hard"?"3":"2";
    const limit=reasoning==="server"?null:version==="3"?12288:6144;
    const {source,cases}=rankedDefinition(id,limit,version);
    return {id,version,source,cases:cases.length};
  });
  const advice=[];
  for(const side of sides) {
    const {stack,model}=profiles[side];
    const report=inspectStack(stack,model,memory);
    if(report.blockers.length) throw Error(side+" · "+report.blockers.join(" "));
    for(const item of report.advice) advice.push(side+" · "+item);
    for(const {source} of tasks) if(context(stack)!=null && context(stack)<=source.settings.maxTokensPerTurn)
      throw Error(side+" needs room for the prompt in addition to the output allowance.");
  }
  if(hash(profiles.A.stack.hosts)!==hash(profiles.B.stack.hosts)) throw Error("Both setups must use the same host.");
  if(hash({...profiles.A.stack,name:""})===hash({...profiles.B.stack,name:""})) throw Error("Use two distinct setups.");
  if(context(profiles.A.stack)!==context(profiles.B.stack)) throw Error("Use the same per-slot context on both setups.");
  const steps=[];
  for(const round of [1,2,3]) for(const side of round===2?["B","A"]:sides) {
    for(const t of tasks) steps.push({round,side,task:t.id,file:side+"-"+round+"-"+t.id+".json"});
  }
  const plan={format:"harnessary-comparison-v1",bench:release.version,task,reasoning,memory,profiles,tasks,steps};
  return {plan,sha256:hash(plan),advice};
}

export function restorePlan(document){
  const {task,reasoning,memory,profiles}=document.plan;
  const result=makePlan(task,profiles,reasoning,memory);
  if(hash(document.plan)!==document.sha256||result.sha256!==document.sha256) throw Error("Comparison plan or protocol changed. Use the original plan and Bench version.");
  return result;
}

export function validateStep(plan,step,pass){
  const spec=plan.tasks.find(item=>item.id===step.task);
  const start=Date.parse(pass.startedAt);
  if(!Number.isFinite(start)||new Date(start).toISOString()!==pass.startedAt||
    pass.format!=="harnessary-ranked-v"+spec.version||pass.model!==plan.profiles[step.side].model||
    pass.task!==step.task||hash(pass.source)!==hash(spec.source))
    throw Error(step.file+" differs from the planned model, time, test or budget.");
  const {cases}=rankedDefinition(step.task,spec.source.settings.reasoningLimit,spec.version);
  rankedScore(step.task,pass.rows,cases,spec.source.settings.reasoningLimit,spec.version);
  return start;
}
