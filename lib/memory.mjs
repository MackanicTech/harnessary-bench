import {createHash} from "node:crypto";
import {canonicalJSON} from "./core.mjs";

const methods = new Map([
  ["linux-rss-v1","ram"], ["windows-working-set-v1","ram"],
  ["nvidia-process-v1","vram"], ["apple-footprint-v1","unified"],
]);
const hash = data => createHash("sha256").update(data).digest("hex");
const digest = value => hash(canonicalJSON(value));
export const residentPlacement=Object.freeze({ram:"cpu",vram:"gpu",unified:"unified"});
export const validBaseModelId=id=>typeof id==="string" && /^[a-zA-Z0-9][a-zA-Z0-9._/-]{0,199}$/.test(id);
const bounded = (value,min,max) => Number.isSafeInteger(value) && value >= min && value <= max;

// Only call on the result of combinePasses with those exact input bytes.
// Preserve the existing run and protocol digests, including for repeat-v1.
export function memoryReport(run, inputs, samples) {
  const {stack,benchmark,metrics}=run;
  if (stack.execution!=="fully-local" || stack.hosts.length!==1 || samples.length!==3 ||
      inputs.length!==3 || !metrics.some(m=>m.id==="pair_success")) {
    throw Error("Memory comparisons require three paired or ranked passes on a single local host");
  }
  const {kind,method,contextTokens}=samples[0];
  if (!methods.has(method) || methods.get(method)!==kind || !bounded(contextTokens,1,2**24))
    throw Error("Unknown memory method or invalid context");
  // The model may advertise a larger maximum than the configured per-slot runtime.
  const engines=stack.components.filter(c=>c.kind==="engine");
  if (engines.length!==1) throw Error("Declare a single serving engine for memory comparisons");
  const {contextTokensPerSlot:declared,placement}=engines[0].config;
  const baseModelId=stack.components.find(c=>c.id==="model")?.config?.baseModelId;
  if (placement!=null && placement!==residentPlacement[kind])
    throw Error("Use a fully resident placement matching the memory method. Offload and streaming are separate workloads.");
  if (baseModelId!=null && !validBaseModelId(baseModelId)) throw Error("Use a stable base model identifier");
  if (declared!=null && declared!==contextTokens)
    throw Error("Sampled context differs from the declared engine context per slot");
  const host=stack.hosts[0];
  const gpu=host.gpus[0];
  if (kind==="vram" && (host.gpus.length!==1 || gpu.count!==1 || !/NVIDIA|GeForce|Quadro|RTX/i.test(gpu.name)))
    throw Error("Declare a single NVIDIA GPU for per-process VRAM");
  const capacity=kind==="vram"?gpu.vramMiB:host.ramMiB;
  const passes=samples.map((sample,index)=>{
    if (sample.format!=="harnessary-memory-pass-v1" || sample.reportSha256!==hash(inputs[index]) ||
        sample.kind!==kind || sample.method!==method || sample.contextTokens!==contextTokens ||
        !bounded(sample.samples,2,2**31-1) || !bounded(sample.peakMiB,1,2**30) ||
        (capacity!=null && sample.peakMiB>capacity))
      throw Error("Memory sample does not match the pass, context, method or host capacity");
    return {peakMiB:sample.peakMiB,samples:sample.samples};
  });
  const component = k => stack.components.find(c=>k==="model"?c.id==="model":c.kind===k)?.name;
  const metric = id => metrics.find(m=>m.id===id).value;
  if (!component("engine")) throw Error("Declare the inference engine for memory comparisons");
  return {format:"harnessary-memory-v1",runId:digest(run),stackId:digest(stack),protocolId:digest(benchmark),
    ...(placement!=null?{placement}:{}),...(baseModelId!=null?{baseModelId}:{}),
    ...(declared!=null?{contextDeclared:true}:{}),
    kind,method,contextTokens,passes,task:benchmark.taskSet,version:benchmark.version,
    reasoningLimit:benchmark.constraints.source.settings.reasoningLimit??null,
    model:component("model"),quant:component("quantization")??null,engine:component("engine"),
    score:metric("pair_success"),seconds:metric("mean_attempt_time")};
}
