import registry from "../registry/ranked-v2.json" with {type:"json"};

import hard from "../registry/ranked-v3.json" with {type:"json"};

function check(condition, message) {
  if (!condition) throw Error(message);
}

export function rankedDefinition(task, limit, version="2") {
  const extended=version==="3";
  check(version==="2" || (extended && task===hard.task), "Unknown ranked protocol");
  const item = registry.tasks.find(t=>t.test.id===task);
  check(item && (limit===null || limit===(extended?hard.reasoning:6144)), "Unknown ranked task or reasoning budget");
  const source = {
    settings:{mode:"loopback",temperature:0,maxTokensPerTurn:extended?hard.output:8192,reasoningLimit:limit},
    scorerSha256:extended?hard.scorerSha256:registry.scorerSha256,datasetSha256:item.datasetSha256,promptSha256:item.promptSha256
  };
  return {source,cases:item.test.cases};
}

// Retain every violation even on an infeasible trip. Count a rule at most once per case.
function replay({input,answer}, route) {
  if (route===null) return {credit:0};
  const trip=JSON.parse(input);
  const stops=new Map(trip.stops.map(s=>[s.id,s]));
  check(typeof route==="string" && route.length<=stops.size && new Set(route).size===route.length &&
    [...route].every(id=>stops.has(id)), "Invalid retained route");
  if (!route) return {credit:Number(!answer.route), totals:[0,null,null]};
  const path=[...route].map(id=>stops.get(id));
  let load=path.reduce((n,s)=>n+s.deliver,0);
  let capacity=load>trip.capacity, late=false;
  let x=0, y=0, time=0, cost=0, points=0;
  for (const s of path) {
    const distance=Math.abs(x-s.x)+Math.abs(y-s.y);
    time=Math.max(time+distance,s.open)+s.service;
    load+=s.collect-s.deliver;
    capacity ||= load>trip.capacity;
    late ||= time>s.close;
    cost+=distance+s.fee;
    points+=s.points;
    x=s.x;
    y=s.y;
  }
  const home=Math.abs(x)+Math.abs(y);
  cost+=home;
  time+=home;
  const missing=trip.stops.some(s=>s.required && !route.includes(s.id));
  const budget=cost>trip.budget, cutoff=time>trip.cutoff;
  const valid=answer.route && !(missing || capacity || late || budget || cutoff);
  return {credit:valid ? points/answer.points : 0, totals:[points,cost,time],late,cutoff,missing,capacity,budget};
}

const diagnostics = [
  ["route_deadline_miss_rate","deadline","Missed a service deadline or depot cutoff"],
  ["route_window_miss_rate","late","Finished service after a stop closed"],
  ["route_cutoff_miss_rate","cutoff","Returned to the depot too late"],
  ["route_budget_error_rate","budget","Exceeded the trip budget"],
  ["route_capacity_error_rate","capacity","Exceeded van capacity"],
  ["route_missing_stop_rate","missing","Omitted a required stop from a proposed trip"],
  ["route_total_error_rate","wrongTotals","Missing or incorrect points, cost or finish for a replayable answer"],
  ["route_unusable_rate","unusable","No replayable stop sequence or impossibility claim"]
];

function auditAnswer(counts, c, row, trip) {
  const [,status,correct,,route,,details]=row;
  if (route===null) {
    check(details===null && !correct && status!=="fenced","Unexpected totals without a route");
    counts.unusable++;
    return;
  }
  check(Array.isArray(details) && details.length===4 && typeof details[0]==="boolean" &&
    details.slice(1).every(v=>v===null || (Number.isSafeInteger(v) && v>=-1 && v<=1000000)),
    "Expected a field check and three bounded route totals");
  const wrong=trip.totals.some((n,i)=>details[i+1]!==n);
  check(correct===(route===c.answer.route && details[0] && !wrong),
    "Route and reported totals disagree with the grade");
  counts.wrongTotals+=Number(wrong);
  if (trip.late || trip.cutoff) counts.deadline++;
  for (const key of ["late","cutoff","missing","capacity","budget"]) if (trip[key]) counts[key]++;
}

export function rankedScore(task, rows, cases, limit, version="2") {
  const extended=version==="3";
  check(Array.isArray(rows) && rows.length===cases.length, "Expected all 32 ranked cases");
  const routeTask = task.startsWith("dispatch-");
  const pairs = new Map();
  const counts = {primary:0,strict:0,content:0,formatted:0,completed:0,capped:0,ms:0,
    credit:0,optimal:0,feasible:0,contentPairs:0};
  if (extended) for (const [,key] of diagnostics) counts[key]=0;
  for (const [i,row] of rows.entries()) {
    const c=cases[i];
    check(Array.isArray(row) && row.length===(extended?7:6) && row[0]===c.id, "Wrong ranked case order or shape");
    const [,status,correct,ms,route,peak]=row;
    const pass = status==="passed", fenced = status==="fenced";
    check(["passed","miss","invalid_output","length_limit","turn_limit","fenced"].includes(status) &&
      (status!=="turn_limit" || task==="reschedule") && (!fenced || task!=="inventory"),
      "Invalid ranked outcome");
    check(typeof correct==="boolean" && (fenced || correct===pass), "Inconsistent ranked grade");
    check(Number.isFinite(ms) && ms>=0 && ms<=2147483647, "Invalid case time");
    check((limit===null && peak===null) || (Number.isSafeInteger(peak) && peak>=0 && peak<=(limit??(extended?hard.output:8192))),
      "Missing or excessive reasoning usage");
    const formatted = pass || status==="miss";
    check(route===null || (routeTask && (formatted || fenced)), "Unexpected retained route");
    if (routeTask) {
      check(!correct || route===c.answer.route, "Correct answer requires the optimal route");
      const trip = replay(c,route);
      if (extended) auditAnswer(counts,c,row,trip);
      const earned=trip.credit;
      counts.credit += earned;
      counts.optimal += Number(route===c.answer.route);
      counts.feasible += Number(earned>0);
    }
    const pair = pairs.get(c.pairId) ?? {strict:0,correct:0};
    pair.strict += Number(pass);
    pair.correct += Number(correct);
    pairs.set(c.pairId,pair);
    counts.strict += Number(pass);
    counts.content += Number(correct);
    counts.formatted += Number(formatted);
    counts.completed += Number(status!=="length_limit" && status!=="turn_limit");
    counts.capped += Number(status==="length_limit");
    counts.ms += ms;
  }
  counts.primary = [...pairs.values()].filter(p=>p.strict===2).length;
  counts.contentPairs = [...pairs.values()].filter(p=>p.correct===2).length;
  return counts;
}

export function rankedMetrics(task, metric, percent, units, version="2") {
  return [
    metric("content_pair_success",percent("contentPairs")*2,"%","Both answers correct within a pair, allowing one JSON fence per answer",units),
    metric("format_compliance",percent("formatted"),"%","Parsed bare objects or tool actions without a formatting failure across all attempts"),
    metric("completion_rate",percent("completed"),"%","Attempts ending within the completion and turn limits, including malformed answers"),
    metric("length_limit_rate",percent("capped"),"%","Attempts cut off by the completion token limit"),
    ...(task.startsWith("dispatch-") ? [
      metric("route_credit",percent("credit"),"%","Feasible points divided by optimal points, full credit for correct impossibility, ignoring submitted totals"),
      metric("feasible_route",percent("feasible"),"%","Feasible stop sequences or correct impossibility, ignoring submitted totals"),
      metric("optimal_route",percent("optimal"),"%","Optimal stop sequences including all tie breakers or correct impossibility, ignoring submitted totals")
    ] : []),
    ...(version==="3" ? diagnostics.map(([id,key,label])=>metric(id,percent(key),"%",label+" across all attempts")) : [])
  ];
}
