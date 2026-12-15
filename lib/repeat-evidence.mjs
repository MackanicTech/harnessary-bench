// A new comparison protocol. A single earlier run never becomes a repeated score.
import {createHash} from "node:crypto";
import {canonicalJSON, validateRun} from "./core.mjs";
import {selectField, promptRows, fieldDownload} from "./challenges-v3/index.mjs";
import {arcSpec, deriveArcMetrics, validateArcEvidence} from "./arc-evidence.mjs";

import {rankedDefinition, rankedScore, rankedMetrics} from "./ranked.mjs";
const full = "arc-challenge-full";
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

function definition(task, version, limit) {
  const ranked = (version==="2" && task!==full) || (version==="3" && task==="dispatch-hard");
  requireThat(ranked || (version==="1" && tasks.includes(task)) || (version==="2" && task===full),
    "Unknown repeat task or version");
  const key = JSON.stringify([task,version,limit]);
  if (cache.has(key)) return cache.get(key);
  let source, cases;
  if (ranked) {
    ({source,cases}=rankedDefinition(task,limit,version));
  } else if (task === arc || task===full) {
    const split = "ARC-Challenge";
    source = {id:arcSpec.id, version:arcSpec.version, protocol:"model", taskSet:split+"-test",
      constraints:{adapter:arcSpec.version, datasetRevision:arcSpec.revision,
        datasetSha256:arcSpec.splits[split].sha256, split, selection:"contiguous-file-order",
        offset:0, count:task===full?arcSpec.splits[split].count:64, temperature:0, maxTokens:task===full?4096:1024, timeoutSeconds:60, stream:false, concurrency:1, retries:0}};
  } else {
    const field = selectField(task, "standard", "reference");
    const scorer = fieldDownload(field).split("\n").filter(line => !line.startsWith("SETS = ")).join("\n");
    const hashes = {promptSha256:hash(promptRows(field)), datasetSha256:hash(canonicalJSON(field)), scorerSha256:hash(scorer)};
    source = {version:3, depth:"standard", variant:"reference", settings, ...hashes,
              protocolSha256:hash(canonicalJSON({hashes,settings}))};
    cases = field.cases;
  }
  const benchmark = {id:"harnessary-repeat/"+task, version, protocol:"controlled-stack", taskSet:task,
    constraints:{passes:3, warmupsPerLoad:2, order:"rotating-loads", source}};
  const client=ranked ? {id:"ranked-v"+version,name:"Harnessary ranked tests",version} :
    cases ? {id:"paired-v3",name:"Harnessary paired tests",version:"3"} :
      {id:"harnessary-arc-choice-adapter",name:"Harnessary direct ARC choice client",version:arcSpec.version};
  const spec = {benchmark, cases, source, ranked, client};
  cache.set(key,spec);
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
  requireThat(Array.isArray(rows) && rows.length===source.constraints.count,"Expected every selected ARC-Challenge row");
  const errors = validateArcEvidence({stack, benchmark:source, source:{kind:"runner"},
    evidence:{format:"arc-choice-v1",attempts:rows}, metrics:deriveArcMetrics(rows)});
  requireThat(!errors.length, errors[0]?.message);
  requireThat(rows.every(row=>["ok","invalid-answer"].includes(row[0])), "ARC transport or server failure");
  return {primary:rows.filter(row=>row[0]==="ok" && row[2]===row[3]).length,
          valid:rows.filter(row=>row[0]==="ok").length,ms:rows.reduce((n,row)=>n+row[1],0)};
}

function derive(run) {
  const {benchmark,stack,evidence:e}=run, task=benchmark.taskSet;
  const {benchmark:expected,cases,source,ranked,client}=definition(task,benchmark.version,benchmark.constraints.source?.settings?.reasoningLimit);
  requireThat(same(benchmark,expected) && run.source.kind==="runner" && stack.execution==="fully-local",
    "Use the pinned local repeat protocol");
  requireThat(own(e,["format","passes"]) && e.format==="repeat-v"+benchmark.version && Array.isArray(e.passes) && e.passes.length===3,
    "Three measured passes are required");
  if (cases) {
    const h=stack.components.find(c=>c.id===client.id);
    requireThat(h?.kind==="harness" && h.version===client.version && stack.edges.some(edge=>
      edge.from===h.id && edge.relation==="invokes" && stack.components.some(c=>c.kind==="model" && c.id===edge.to)),
      "Missing paired or ranked client graph");
  }
  let previous=-Infinity;
  const scores=e.passes.map(pass=>{
    requireThat(own(pass,["startedAt","rows"]) && typeof pass.startedAt==="string" &&
      Date.parse(pass.startedAt)>previous && new Date(pass.startedAt).toISOString()===pass.startedAt,
      "Use distinct chronological UTC pass timestamps");
    previous=Date.parse(pass.startedAt);
    if (ranked) return rankedScore(task,pass.rows,cases,source.settings.reasoningLimit,benchmark.version);
    return !cases ? arcScore(pass.rows,stack,source) : pairedScore(pass.rows,cases);
  });
  requireThat(Date.parse(run.recordedAt)===previous,"Record the final pass start");
  const n=cases?.length??source.constraints.count, units=cases?n/2:n;
  const success=scores.map(s=>100*s.primary/units);
  const times=scores.map(s=>s.ms/n/1000).sort((a,b)=>a-b);
  const percent=key=>100*scores.reduce((a,s)=>a+s[key],0)/(3*n);
  const metric=(id,value,unit,method,sampleSize=n)=>({id,value:round(value),unit,method,sampleSize});
  return [
    metric(cases?"pair_success":"task_success",success.reduce((a,b)=>a+b,0)/3,"%",
      cases?"Mean of three pass rates, both sides strictly correct within each matched pair":
        "Mean of three exact choice rates on ARC-Challenge test rows 0–"+(n-1),units),
    ...(cases ? [metric("task_success",percent("strict"),"%","Mean strict case success across three passes"),
      metric("answer_accuracy",percent("content"),"%","Mean answer correctness including recognized formatting errors across three passes")]
      : [metric("response_success",percent("valid"),"%","Mean valid single-letter response rate across three passes")]),
    ...(ranked ? rankedMetrics(task,metric,percent,units,benchmark.version) : []),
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
  requireThat(Array.isArray(reports) && reports.length===3,"Provide three chronological reports");
  const version = reports[0]?.format==="harnessary-ranked-v3" ? "3" :
    task===full || reports[0]?.format==="harnessary-ranked-v2" ? "2" : "1";
  const {benchmark,source,cases,ranked,client}=definition(task,version,reports[0]?.source?.settings?.reasoningLimit);
  stack=structuredClone(stack);
  const model=stack.components.find(c=>c.kind==="model" && c.id==="model");
  requireThat(typeof model?.config?.apiModel==="string" && model.config.apiModel.length, "Declare the API model on the model component");
  stack.components.push({...client,kind:"harness",hostId:null,config:cases?{}:{stream:false,tools:false}});
  stack.edges.push({from:client.id,to:model.id,relation:"invokes"});
  const passes=reports.map(report=>{
    if (!cases) {
      requireThat(!validateRun(report).length && same(report.stack,stack) && same(report.benchmark,source) &&
        !validateArcEvidence(report).length, "ARC input, stack, settings or evidence differ");
      return {startedAt:new Date(report.recordedAt).toISOString(),rows:structuredClone(report.evidence.attempts)};
    }
    if (ranked) {
      requireThat(report.format==="harnessary-ranked-v"+version && report.model===model.config.apiModel &&
        report.task===task && same(report.source,source), "Mismatched ranked model, task, inputs or budget");
      return {startedAt:report.startedAt,rows:structuredClone(report.rows)};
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
    source:{kind:"runner",reference:version==="3"?"https://github.com/MackanicTech/harnessary-bench/blob/v0.1.4/docs/release-0.1.4.md":
      ranked?"https://github.com/MackanicTech/harnessary-bench/blob/v0.1.3/docs/release-0.1.3.md":
      cases?"https://github.com/MackanicTech/harnessary-bench/blob/v0.1.1/docs/paired-tests.md":arcSpec.source},
    evidence:{format:"repeat-v"+version,passes}};
  run.metrics=derive(run);
  const errors=validateRun(run);
  requireThat(!errors.length,errors[0]?.message);
  return run;
}

// Keep historical evidence, metric lists and their hashes intact. Join both
// sides within one pass before pooling counts or measuring run-to-run spread.
export function pairDiagnostics(run) {
  const {benchmark:{taskSet:task,version,constraints},evidence}=run;
  const {cases}=definition(task,version,constraints.source?.settings?.reasoningLimit);
  requireThat(cases && !validateRepeatEvidence(run).length,"Expected a consistent three-pass paired result");
  let strict=0,content=0,completed=0;
  const scenarios=new Map(),passScores=[];
  for (const pass of evidence.passes) {
    const pairs=new Map();
    for (const [i,row] of pass.rows.entries()) {
      const {pairId,scenario}=cases[i];
      if (!pairs.has(pairId)) pairs.set(pairId,{scenario,rows:[]});
      pairs.get(pairId).rows.push(row);
      if (!["turn_limit","length_limit"].includes(row[1])) completed++;
    }
    let passed=0;
    for (const {scenario,rows} of pairs.values()) {
      requireThat(rows.length===2,"Incomplete pair definition");
      if (!scenarios.has(scenario)) scenarios.set(scenario,{scenario,observations:0,strict:0,content:0});
      const group=scenarios.get(scenario);
      group.observations++;
      if (rows.every(r=>r[1]==="passed")) { strict++; group.strict++; passed++; }
      if (rows.every(r=>r[2])) { content++; group.content++; }
    }
    passScores.push(round(100*passed/pairs.size));
  }
  const observations=cases.length/2*evidence.passes.length;
  return {observations,strict,content,completed,passScores,scenarios:[...scenarios.values()]};
}
