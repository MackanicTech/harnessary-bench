// A new comparison protocol. A single earlier run never becomes a repeated score.
import {createHash} from "node:crypto";
import {canonicalJSON, validateRun} from "./core.mjs";
import {selectField, promptRows, fieldDownload} from "./challenges-v3/index.mjs";
import {arcSpec, deriveArcMetrics, validateArcEvidence} from "./arc-evidence.mjs";

const arc = "arc-challenge";
const tasks = ["coding", "evidence", "inventory", "reschedule", "dispatch", arc];
const settings = {mode:"loopback", repeats:1, temperature:0, maxTokensPerTurn:4096};
const hash = text => createHash("sha256").update(text).digest("hex");
const same = (a,b) => canonicalJSON(a) === canonicalJSON(b);
const own = (o, keys) => !!o && typeof o === "object" && !Array.isArray(o) &&
  Object.keys(o).length === keys.length && keys.every(k => Object.hasOwn(o,k));
const requireThat = (condition, message) => { if (!condition) throw new Error(message); };
const round = x => Math.round(x*1e6)/1e6;
const cache = new Map();

function definition(task) {
  requireThat(tasks.includes(task), "Unknown repeat task");
  if (cache.has(task)) return cache.get(task);
  let source, cases;
  if (task === arc) {
    const split = "ARC-Challenge";
    source = {id:arcSpec.id, version:arcSpec.version, protocol:"model", taskSet:split+"-test",
      constraints:{adapter:arcSpec.version, datasetRevision:arcSpec.revision,
        datasetSha256:arcSpec.splits[split].sha256, split, selection:"contiguous-file-order",
        offset:0, count:64, temperature:0, maxTokens:1024, timeoutSeconds:60, stream:false, concurrency:1, retries:0}};
  } else {
    const field = selectField(task, "standard", "reference");
    const scorer = fieldDownload(field).split("\n").filter(line => !line.startsWith("SETS = ")).join("\n");
    const hashes = {promptSha256:hash(promptRows(field)), datasetSha256:hash(canonicalJSON(field)), scorerSha256:hash(scorer)};
    source = {version:3, depth:"standard", variant:"reference", settings, ...hashes,
              protocolSha256:hash(canonicalJSON({hashes,settings}))};
    cases = field.cases;
  }
  const benchmark = {id:"harnessary-repeat/"+task, version:"1", protocol:"controlled-stack", taskSet:task,
    constraints:{passes:3, warmupsPerLoad:2, order:"rotating-loads", source}};
  const spec = {benchmark, cases, source};
  cache.set(task,spec);
  return spec;
}

function pairedScore(rows, cases) {
  requireThat(Array.isArray(rows) && rows.length===cases.length,"Expected all 32 Standard cases");
  const pairs = new Map();
  let strict=0, content=0, ms=0;
  for (const [i,row] of rows.entries()) {
    const {id,pairId}=cases[i];
    requireThat(Array.isArray(row) && row.length===4 && row[0]===id, "Case missing, duplicated or out of order");
    const [,status,correct,time]=row;
    requireThat(["passed","miss","length_limit","invalid_output"].includes(status), "Incomplete case or server error");
    requireThat(typeof correct==="boolean" && (status==="passed" ? correct : !correct || status==="invalid_output"),
      "Inconsistent strict and content outcomes");
    requireThat(Number.isFinite(time) && time>=0 && time<=2147483647, "Invalid case time");
    if (status==="passed") {
      strict++;
      pairs.set(pairId,1+(pairs.get(pairId)??0));
    }
    if (correct) content++;
    ms+=time;
  }
  return {primary:[...pairs.values()].filter(n=>n===2).length,strict,content,ms};
}

function arcScore(rows, stack, source) {
  requireThat(Array.isArray(rows) && rows.length===64,"Expected ARC-Challenge rows 0 through 63");
  const errors = validateArcEvidence({stack, benchmark:source, source:{kind:"runner"},
    evidence:{format:"arc-choice-v1",attempts:rows}, metrics:deriveArcMetrics(rows)});
  requireThat(!errors.length, errors[0]?.message);
  requireThat(rows.every(row=>["ok","invalid-answer"].includes(row[0])), "ARC transport or server failure");
  return {primary:rows.filter(row=>row[0]==="ok" && row[2]===row[3]).length,
          valid:rows.filter(row=>row[0]==="ok").length,ms:rows.reduce((n,row)=>n+row[1],0)};
}

function derive(run) {
  const {benchmark,stack,evidence:e}=run, task=benchmark.taskSet;
  const {benchmark:expected,cases,source}=definition(task);
  requireThat(same(benchmark,expected) && run.source.kind==="runner" && stack.execution==="fully-local",
    "Use the pinned local repeat protocol");
  requireThat(own(e,["format","passes"]) && e.format==="repeat-v1" && Array.isArray(e.passes) && e.passes.length===3,
    "Three measured passes are required");
  if (task!==arc) {
    const h=stack.components.find(c=>c.id==="paired-v3");
    requireThat(h?.kind==="harness" && h.version==="3" && stack.edges.some(edge=>
      edge.from===h.id && edge.relation==="invokes" && stack.components.some(c=>c.kind==="model" && c.id===edge.to)),
      "Missing paired v3 client graph");
  }
  let previous=-Infinity;
  const scores=e.passes.map(pass=>{
    requireThat(own(pass,["startedAt","rows"]) && typeof pass.startedAt==="string" &&
      Date.parse(pass.startedAt)>previous && new Date(pass.startedAt).toISOString()===pass.startedAt,
      "Use distinct chronological UTC pass timestamps");
    previous=Date.parse(pass.startedAt);
    return task===arc ? arcScore(pass.rows,stack,source) : pairedScore(pass.rows,cases);
  });
  requireThat(Date.parse(run.recordedAt)===previous,"Record the final pass start");
  const n=cases?.length??64, units=cases?n/2:n;
  const success=scores.map(s=>100*s.primary/units);
  const times=scores.map(s=>s.ms/n/1000).sort((a,b)=>a-b);
  const percent=key=>100*scores.reduce((a,s)=>a+s[key],0)/(3*n);
  const metric=(id,value,unit,method,sampleSize=n)=>({id,value:round(value),unit,method,sampleSize});
  return [
    metric(cases?"pair_success":"task_success",success.reduce((a,b)=>a+b,0)/3,"%",
      cases?"Mean of three pass rates, both sides strictly correct within each matched pair":
        "Mean of three exact choice rates on ARC-Challenge test rows 0–63",units),
    ...(cases ? [metric("task_success",percent("strict"),"%","Mean strict case success across three passes"),
      metric("answer_accuracy",percent("content"),"%","Mean answer correctness including recognized formatting errors across three passes")]
      : [metric("response_success",percent("valid"),"%","Mean valid single-letter response rate across three passes")]),
    metric("score_range",Math.max(...success)-Math.min(...success),"pp","Highest minus lowest primary pass score",units),
    metric("mean_attempt_time",times[1],"s","Median of three mean client times per case, excluding warmups"),
    metric("time_range",times[2]-times[0],"s","Highest minus lowest mean client time per case")
  ];
}

export function validateRepeatEvidence(run) {
  try {
    requireThat(same(derive(run),run.metrics),"Metrics disagree with the three measured passes");
    return [];
  } catch (err) {
    return [{path:"evidence",message:err instanceof Error ? err.message : "Invalid repeat evidence"}];
  }
}

/** Convert reviewed local outputs. Only fixed fields cross the report boundary. */
export function combinePasses(stack, task, reports) {
  const {benchmark,source,cases}=definition(task);
  requireThat(Array.isArray(reports) && reports.length===3,"Provide three chronological reports");
  stack=structuredClone(stack);
  const model=stack.components.find(c=>c.kind==="model" && c.id==="model");
  requireThat(typeof model?.config?.apiModel==="string" && model.config.apiModel.length, "Declare the API model on the model component");
  const client=cases ? {id:"paired-v3",name:"Harnessary paired tests",version:"3"} :
    {id:"harnessary-arc-choice-adapter",name:"Harnessary direct ARC choice client",version:arcSpec.version};
  stack.components.push({...client,kind:"harness",hostId:null,config:cases?{}:{stream:false,tools:false}});
  stack.edges.push({from:client.id,to:model.id,relation:"invokes"});
  const passes=reports.map(report=>{
    if (!cases) {
      requireThat(!validateRun(report).length && same(report.stack,stack) && same(report.benchmark,source) &&
        !validateArcEvidence(report).length, "ARC input, stack, settings or evidence differ");
      return {startedAt:new Date(report.recordedAt).toISOString(),rows:structuredClone(report.evidence.attempts)};
    }
    const t=report.tasks?.[0];
    requireThat(report.format==="harnessary-local-challenge-v3" && report.model===model.config.apiModel &&
      report.tasks.length===1 && report.stopped===null && t?.id===task &&
      ["version","depth","variant","settings"].every(k=>same(report[k],source[k])) &&
      ["protocolSha256","promptSha256","datasetSha256","scorerSha256"].every(k=>t[k]===source[k]),
      "Use one matching Standard reference task per pass");
    const rows=t.cases.map((row,i)=>{
      requireThat(row.repeat===1 && row.pairId===cases[i]?.pairId && row.scenario===cases[i]?.scenario &&
        Array.isArray(row.flags) && (row.status!=="passed" || row.flags.length===0) &&
        (!row.answerCorrect || row.status==="passed" || row.flags.includes("markdown_fence")),
        "Mismatched case or inconsistent flags");
      return [row.id,row.status,row.answerCorrect,row.elapsedMs];
    });
    const score=pairedScore(rows,cases);
    requireThat(t.summary?.planned===32 && t.summary.scored===32 && t.summary.pairs===16 &&
      score.strict===t.summary.strictPasses && score.primary===t.summary.pairsPassed && score.content===t.summary.answersCorrect,
      "Local summary disagrees with retained outcomes");
    requireThat(typeof report.startedAt==="string" && /(Z|\+00:00)$/.test(report.startedAt),"Missing UTC start");
    return {startedAt:new Date(report.startedAt).toISOString(),rows};
  });
  const run={schemaVersion:1,recordedAt:passes[2].startedAt,stack,benchmark:structuredClone(benchmark),
    source:{kind:"runner",reference:cases?"https://github.com/MackanicTech/harnessary-bench/blob/v0.1.1/docs/paired-tests.md":arcSpec.source},
    evidence:{format:"repeat-v1",passes}};
  run.metrics=derive(run);
  const errors=validateRun(run);
  requireThat(!errors.length,errors[0]?.message);
  return run;
}
