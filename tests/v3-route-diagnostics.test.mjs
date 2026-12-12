import assert from "node:assert/strict";
import {spawnSync} from "node:child_process";
import test from "node:test";
import {planning} from "../lib/challenges-v3/planning.mjs";
import {routeDiagnostics} from "../lib/challenges-v3/route-diagnostics.mjs";
import {runner} from "../lib/challenges-v3/runner.mjs";

function diagnose(inputs) {
 const source = runner([]);
 const program = source.slice(0,source.indexOf("def digest(")) + routeDiagnostics + `
print(json.dumps([route_issues(case, actual) for case, actual in json.load(sys.stdin)]))
`;
 const run = spawnSync(process.platform==="win32"?"python":"python3",["-c",program],
  {input:JSON.stringify(inputs),encoding:"utf8",timeout:10000});
 assert.equal(run.status,0,run.stderr);
 return JSON.parse(run.stdout);
}

test("swapping courier answers isolates the one constraint that invalidates each route",()=>{
 const inputs = [],expected = [];
 const flags = {capacity:"over_capacity",budget:"over_budget",cutoff:"missed_cutoff",appointment:"missed_appointment"};
 for (const pair of planning.pairs("diagnose")) {
  const {scenario} = pair[0];
  const limits = pair.map(c=>{
   const trip = JSON.parse(c.input);
   return scenario==="appointment" ? trip.stops.reduce((sum,s)=>sum+s.close,0) : trip[scenario];
  });
  const [tight,loose] = limits[0]<limits[1] ? pair : [...pair].reverse();
  inputs.push([tight,loose.answer],[loose,tight.answer]);
  expected.push([flags[scenario]],[tight.answer.route?"feasible_not_optimal":"false_impossible"]);
  for (const c of pair) {
   inputs.push([c,c.answer]);
   expected.push([]);
  }
 }
 assert.deepEqual(diagnose(inputs),expected);
});

test("route diagnostics handle malformed fields and compute totals from the submitted route",()=>{
 const c = planning.pairs("errors").flat().find(c=>c.answer.route);
 const {answer} = c;
 const trip = JSON.parse(c.input);
 const stop = trip.stops.find(s=>s.id===answer.route[0]);
 const drive = Math.abs(stop.x)+Math.abs(stop.y);
 const first = {route:stop.id,points:stop.points,cost:2*drive+stop.fee,
  finish:Math.max(drive,stop.open)+stop.service+drive};
 const malformed = [null,[],true,0,{}, {route:[]},{route:null},{route:{}}];
 const replies = [
  ...malformed,{...answer,route:"!"},{...answer,route:answer.route.repeat(2)},
  {...answer,points:true,cost:[],finish:null},{...answer,extra:0},{route:answer.route},
  first,{...first,cost:0},{route:"",points:false,cost:null},
 ];
 assert.deepEqual(diagnose(replies.map(reply=>[c,reply])),[
  ...malformed.map(()=>["invalid_route_format"]),["unknown_stop"],["repeated_stop"],
  ["optimal_route_wrong_totals","wrong_points","wrong_cost","wrong_finish"],["wrong_route_fields"],
  ["wrong_route_fields","optimal_route_wrong_totals","wrong_points","wrong_cost","wrong_finish"],
  ["missing_required_stop"],["missing_required_stop","wrong_cost"],
  ["wrong_route_fields","false_impossible","wrong_points","wrong_finish"],
 ]);
});
