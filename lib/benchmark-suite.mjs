import catalog from "../registry/benchmark-suite-v1.json" with {type:"json"};

// This module is shared with the browser. No network, node APIs or host inventory.
export const benchmarkCatalog=catalog;
export const DEFAULT_RATES=Object.freeze({prefillTps:1000,decodeTps:50,source:"default"});
const finite=(v,min,max,name)=>{if(typeof v!=="number"||!Number.isFinite(v)||v<min||v>max)throw new Error("Invalid "+name);return v};
const integer=(v,min,max,name)=>{finite(v,min,max,name);if(!Number.isSafeInteger(v))throw new Error("Invalid "+name);return v};
const known=new Map(catalog.benchmarks.map(b=>[b.id,b]));
export function resolveSelection(selection={}){
  if(selection.all===true)return catalog.benchmarks.map(b=>b.id);
  if(selection.benchmarkIds!==undefined){
    if(!Array.isArray(selection.benchmarkIds)||selection.benchmarkIds.length>catalog.benchmarks.length||selection.benchmarkIds.some(id=>typeof id!=="string"||!known.has(id)))throw new Error("Select registered benchmarks");
    return [...new Set(selection.benchmarkIds)];
  }
  const preset=catalog.presets.find(p=>p.id===(selection.preset||"recommended"));
  if(!preset)throw new Error("Unknown benchmark preset");
  return [...preset.benchmarkIds];
}
export function estimateSuite({benchmarkIds=[],prefillTps=1000,decodeTps=50,repeats=1,setupSeconds=0,recipeCount=1,overrides={},prefillIncludesOverhead=false}={}){
  finite(prefillTps,0.001,1e9,"prefill rate");finite(decodeTps,0.001,1e9,"decode rate");
  integer(repeats,1,5,"repeat count");integer(recipeCount,1,16,"recipe count");finite(setupSeconds,0,604800,"setup duration");
  const ids=resolveSelection({benchmarkIds});
  let prefillSeconds=0,decodeSeconds=0,otherSeconds=0,calls=0;
  const unknownIds=[],rows=[];
  for(const id of ids){
    const benchmark=known.get(id),e={...benchmark.estimate,...(overrides[id]||{})};
    if(e.unknownEstimate===true||benchmark.executionMode==="likelihood"||benchmark.executionMode==="scoring"){
      const measured=e.measuredSeconds;
      if(typeof measured==="number"&&Number.isFinite(measured)&&measured>=0){otherSeconds+=measured*repeats*recipeCount;rows.push({id,totalSeconds:measured*repeats*recipeCount,source:"measured-duration"});}
      else{unknownIds.push(id);rows.push({id,totalSeconds:null,source:"configuration-required"});}
      continue;
    }
    const n=finite(e.requests,0,1e7,"request estimate")*finite(e.expectedCalls??1,0,1000,"call estimate")*repeats*recipeCount;
    const p=n*finite(e.inputTokens,0,1e8,"input token estimate")/prefillTps;
    const d=n*finite(e.outputTokens,0,1e8,"output token estimate")/decodeTps;
    const o=(e.fixedSeconds!==undefined?finite(e.fixedSeconds,0,604800,"fixed duration")*repeats*recipeCount:0)+n*(finite(e.otherSeconds,0,604800,"other work")+(prefillIncludesOverhead?0:finite(e.requestOverheadSeconds??0,0,60,"request overhead")))+(e.fixedSeconds!==undefined?e.otherSeconds*repeats*recipeCount:0)+finite(e.setupSeconds,0,604800,"benchmark setup")*recipeCount;
    prefillSeconds+=p;decodeSeconds+=d;otherSeconds+=o;calls+=n;
    rows.push({id,totalSeconds:p+d+o,source:e.fixedSeconds!==undefined?"fixed-window":"token-assumptions"});
  }
  const setup=ids.length?setupSeconds*recipeCount:0;
  const totalSeconds=prefillSeconds+decodeSeconds+otherSeconds+setup;
  if(!Number.isFinite(totalSeconds))throw new Error("Estimate exceeds supported range");
  return {totalSeconds,lowerSeconds:totalSeconds*.6,upperSeconds:totalSeconds*1.8,prefillSeconds,decodeSeconds,otherSeconds,setupSeconds:setup,calls,unknownIds,rows,
    assumptionLabel:"Rough planning range, not a statistical confidence interval. Serial scheduling; expected output lengths, not token limits. Setup applies once per recipe. Unconfigured upstream work is excluded."};
}
export function formatSuiteDuration(seconds){
  if(seconds===null||!Number.isFinite(seconds))return "Needs configuration";
  if(seconds<60)return Math.ceil(seconds)+" sec";
  if(seconds<3600)return Math.ceil(seconds/60)+" min";
  const hours=Math.floor(seconds/3600),minutes=Math.ceil((seconds%3600)/60);
  return hours+" hr"+(minutes?" "+minutes+" min":"");
}
