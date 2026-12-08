import {canonicalJSON,validateRun} from "./core.mjs";
import {validateEvidence} from "./evidence.mjs";
import {resolveSelection,DEFAULT_RATES} from "./benchmark-suite.mjs";
const object=x=>x!==null&&typeof x==="object"&&!Array.isArray(x);
const normalized=x=>String(x??"").trim().toLowerCase().replace(/\s+/g," ");
const positive=x=>typeof x==="number"&&Number.isFinite(x)&&x>0;
const median=xs=>{const s=[...xs].sort((a,b)=>a-b),i=Math.floor(s.length/2);return s.length%2?s[i]:(s[i-1]+s[i])/2};
export function validateEstimateRequest(input){
  if(!object(input)||Object.keys(input).some(k=>!["hardware","recipe","benchmarkIds"].includes(k)))throw new Error("Expected hardware, recipe and benchmarkIds");
  const hardware=input.hardware??{},recipe=input.recipe??{};
  if(!object(hardware)||!object(recipe)||Object.keys(hardware).some(k=>!["gpu","count","vramMiB","ramMiB"].includes(k))||Object.keys(recipe).some(k=>!["model","modelRevision","quantization","engine","contextTokens","outputClass","concurrency","cachePolicy"].includes(k)))throw new Error("Unsupported matching fields");
  for(const [key,value] of Object.entries({...hardware,...recipe})){
    if(["gpu","model","modelRevision","quantization","engine","outputClass","cachePolicy"].includes(key)){
      if(typeof value!=="string"||value.length>500||/[\x00-\x1f]/.test(value))throw new Error("Invalid identity field");
    }else if(!Number.isSafeInteger(value)||value<1||value>2147483647)throw new Error("Invalid numeric hardware/recipe field");
  }
  if(hardware.count!==undefined&&hardware.count>256)throw new Error("Unsupported accelerator count");
  return {hardware,recipe,benchmarkIds:resolveSelection({benchmarkIds:input.benchmarkIds??[]})};
}
export function defaultEstimateRates(reason="No compatible published measurements were found."){
  return {...DEFAULT_RATES,prefillIncludesOverhead:false,label:reason+" Using editable defaults: 1,000 prefill and 50 decode tokens/sec.",runCount:0,machineCount:null,hardwareProfileCount:0,
    uncertainty:"placeholder-assumptions",matches:[],coverage:"No measured contribution to these rate defaults."};
}
function modelMatch(run,recipe){
  const models=run.stack.components.filter(c=>c.kind==="model"),engines=run.stack.components.filter(c=>c.kind==="engine");
  if(models.length!==1||engines.length!==1)return false;
  const model=models[0],engine=engines[0];
  if(![model.name,model.config?.apiModel].some(n=>normalized(n)===normalized(recipe.model)))return false;
  if(recipe.modelRevision&&normalized(model.version)!==normalized(recipe.modelRevision))return false;
  if(![engine.name,engine.name+" "+(engine.version??"")].some(n=>normalized(n)===normalized(recipe.engine)))return false;
  const quants=run.stack.components.filter(c=>c.kind==="quantization").map(c=>c.name);
  const declared=model.config?.quantization;
  if(![...quants,declared].some(n=>normalized(n)===normalized(recipe.quantization)))return false;
  // Different adapters or draft models can dominate speed. Their composition
  // cannot be matched by this request's model/quantization/engine fields.
  if(run.stack.components.some(c=>c.kind==="lora"||c.kind==="router")||model.config?.draftModel||engine.config?.draftModel)return false;
  return true;
}
const metricValue=(metrics,id)=>metrics.find(metric=>metric.id===id)?.value??null;
const nearContext=(observed,requested)=>positive(observed)&&observed>=requested*.5&&observed<=requested*2;

function nativeShapes(run,recipe){
  const c=run.benchmark.constraints,e=run.evidence;
  if((recipe.concurrency??1)!==1||recipe.cachePolicy&&recipe.cachePolicy!=="native"||recipe.outputClass&&recipe.outputClass!=="synthetic")return [];
  // A listed GPU is not evidence that a CPU-only native run used it.
  if(e.settings.n_gpu_layers===0)return [];
  const prefill=metricValue(run.metrics,"native_prefill_tokens_per_s"),decode=metricValue(run.metrics,"native_generation_tokens_per_s");
  // Native TG begins at contextDepth; its output-token count is not a prompt.
  // PP appends promptTokens after contextDepth. Do not substitute a zero-depth
  // TG measurement for a requested long-context decode workload.
  const context=positive(prefill)?c.contextDepth+c.promptTokens:c.contextDepth;
  if(recipe.contextTokens!==undefined&&context!==recipe.contextTokens)return [];
  if(!positive(prefill)&&!positive(decode))return [];
  return [{identity:e.reportSha256+":"+e.rowIndex,runIdentity:e.reportSha256+":"+e.rowIndex,
    prefill:positive(prefill)?prefill:null,decode:positive(decode)?decode:null,includesOverhead:false}];
}

function performanceShapes(run,recipe){
  const r=run.evidence.result,s=r.settings,depth=recipe.contextTokens;
  // These registered probes always generate synthetic text. A declared-only
  // outputClass field cannot transform them into conversational/agentic data.
  if(recipe.outputClass&&recipe.outputClass!=="synthetic")return [];
  const concurrency=recipe.concurrency??1,cache=recipe.cachePolicy??"unique-prefix";
  const eligible=[];
  for(const cell of s.cells){
    if(cell.shape!=="uniform"||cell.contextTargets.length!==1||cell.concurrency!==concurrency||cell.cachePolicy!==cache)continue;
    const target=cell.contextTargets[0];
    if(depth!==undefined&&!nearContext(target,depth))continue;
    const attempts=r.attempts.filter(row=>row.cellId===cell.id&&!row.warmup),good=attempts.filter(row=>row.status==="ok");
    if(!attempts.length||good.length/attempts.length<.9)continue;
    // A unique request prefix does not prove an uncached backend. Never lend
    // this cell's pooled rate when any measured success reports cached input.
    if(cache==="unique-prefix"&&good.some(row=>positive(row.cachedPromptTokens)))continue;
    // Targets are approximate text lengths. Require compatible reported usage
    // too, so a truncated/short actual prompt cannot impersonate a long one.
    if(depth!==undefined&&good.some(row=>!nearContext(row.promptTokens,depth)))continue;
    const prefix=cell.id.replaceAll("-","_")+".",prefill=metricValue(run.metrics,prefix+"effective_prefill_tokens_per_second"),decode=metricValue(run.metrics,prefix+"decode_tokens_per_second");
    if(!positive(prefill)&&!positive(decode))continue;
    eligible.push({identity:run.evidence.resultSha256+":"+cell.id,runIdentity:run.evidence.resultSha256,
      prefill:positive(prefill)?prefill:null,decode:positive(decode)?decode:null,includesOverhead:true,
      context:target,distance:depth===undefined?0:Math.abs(Math.log(target/depth))});
  }
  if(!eligible.length)return [];
  // Without a requested depth, a sweep does not tell us which shape to borrow.
  // With one, select the closest compatible shape instead of averaging depths.
  if(depth===undefined)return new Set(eligible.map(row=>row.context)).size===1?eligible:[];
  const distance=Math.min(...eligible.map(row=>row.distance));
  const nearest=eligible.filter(row=>Math.abs(row.distance-distance)<1e-12);
  // Equidistant distinct targets are ambiguous; do not invent a blended depth.
  return new Set(nearest.map(row=>row.context)).size===1?nearest:[];
}

function candidates(entry,request,now){
  const run=entry.run;
  if(entry.verification!=="reported"||!run||validateRun(run).length||validateEvidence(run).length)return [];
  const recorded=Date.parse(run.recordedAt),age=now-recorded;
  if(!Number.isFinite(recorded)||age< -86400000||age>180*86400000||!["fully-local","local-inference"].includes(run.stack.execution)||run.stack.hosts.length!==1||!modelMatch(run,request.recipe))return [];
  const host=run.stack.hosts[0],h=request.hardware;
  if(host.gpus.length!==1)return [];
  const gpu=host.gpus[0];
  if(normalized(gpu.name)!==normalized(h.gpu)||gpu.count!==(h.count??1)||gpu.vramMiB!==h.vramMiB)return [];
  let shapes;
  if(run.evidence?.format==="llama-bench-json-v1"){
    shapes=nativeShapes(run,request.recipe);
  }else if(run.evidence?.format==="benchmark-suite-v1"&&run.evidence.result.kind==="performance"){
    shapes=performanceShapes(run,request.recipe);
  }else return []; // Legacy aggregate goodput must never become decode speed.
  // The request schema cannot bind offload, KV-cache or backend settings. Even
  // identical supplied fields (including engine name+build) are a similar
  // recipe prior, not an exact full-recipe calibration. Keep exact reserved for
  // a future request that can match those settings as well as every identity.
  return shapes.map(shape=>({...shape,id:entry.id,profile:canonicalJSON(host),exact:false,recordedAt:run.recordedAt}));
}
export function suggestEstimateRates(records,input,{now=Date.now()}={}){
  const request=validateEstimateRequest(input),{hardware:h,recipe:r}=request;
  if(!h.gpu||!h.vramMiB||!r.model||!r.quantization||!r.engine)return defaultEstimateRates("Provide GPU, VRAM, model, quantization and engine to match a recipe.");
  const seen=new Set(),samples=[];
  for(const entry of records){
    let rows;try{rows=candidates(entry,request,now)}catch{continue}
    for(const row of rows){
      if(seen.has(row.identity))continue;
      seen.add(row.identity);samples.push(row);
    }
  }
  const exact=samples.filter(s=>s.exact),cohort=exact.some(s=>s.prefill)&&exact.some(s=>s.decode)?exact:samples;
  // Never pool native and client-effective rate definitions into one median.
  const client=cohort.filter(s=>s.includesOverhead),native=cohort.filter(s=>!s.includesOverhead);
  const chosen=client.some(s=>s.prefill)&&client.some(s=>s.decode)?client:native;
  const p=chosen.map(s=>s.prefill).filter(positive),d=chosen.map(s=>s.decode).filter(positive);
  if(!p.length||!d.length)return defaultEstimateRates("No compatible pair of prefill and decode measurements was found for this recipe and workload.");
  const isExact=chosen.every(s=>s.exact),runs=[...new Map(chosen.map(row=>[row.runIdentity,row])).values()],n=runs.length;
  return {prefillTps:median(p),decodeTps:median(d),prefillIncludesOverhead:chosen[0].includesOverhead,source:isExact?"exact":"similar",
    label:"Based on "+n+" compatible, published reported runs. "+(isExact?"Declared recipe and hardware fields match.":"Matching GPU, model, quantization and engine; remaining recipe details may differ."),
    runCount:n,machineCount:null,hardwareProfileCount:new Set(chosen.map(s=>s.profile)).size,
    uncertainty:"reported-cohort; no calibrated prediction interval",coverage:"Rates use compatible individual workload shapes. Backend/offload settings and independent machine count are not matched. Synthetic output probes do not predict quality or task output lengths; unreported cache usage remains unknown.",
    ranges:{prefillTps:[Math.min(...p),Math.max(...p)],decodeTps:[Math.min(...d),Math.max(...d)]},
    matches:runs.map(s=>({runId:s.id,recordedAt:s.recordedAt})).slice(0,20)};
}
