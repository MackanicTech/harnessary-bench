import {rng} from "./random.mjs";

const rules = [
 "Plan one van trip from the depot at (0,0) and back. Visit every required stop and any optional stops you choose, each at most once. No reloads.",
 "Start at minute 0 with exactly the crates to deliver to the chosen stops. At each stop unload its delivery before collecting its returns. Keep all returns until you reach the depot. Never exceed capacity.",
 "Each grid block takes one minute and costs one dollar. Travel the shortest distance between stops, adding the horizontal and vertical distances. Include both depot legs.",
 "Times are in minutes. Wait if early. Start service at or after open and finish by close. Waiting and service cost nothing. Pay each visited stop's fee once. Return by the cutoff and stay within budget. All limits are inclusive.",
 "Maximize total points. Break ties by spending fewer dollars, then returning earlier, then choosing the alphabetically first route (a shorter prefix comes first).",
 'Return only a bare JSON object with exactly four keys. Use "route" for the stop letters in order without spaces or depot, "points" for total points, "cost" for total dollars and "finish" for the minute back at the depot. Use integers for the three totals. If impossible return {"route":"","points":0,"cost":null,"finish":null}.',
].join(" ");

const depot = {x:0,y:0};
const distance = (a,b) => Math.abs(a.x-b.x)+Math.abs(a.y-b.y);
const rank = (a,b) => b.points-a.points || a.cost-b.cost || a.finish-b.finish ||
 (a.route<b.route ? -1 : a.route>b.route ? 1 : 0);

// Keep every feasible tour so that we can tighten one limit and independently
// select the best remaining tour. A prefix violating a limit cannot be rescued
// by adding stops, even when its direct trip home is replaced by a detour.
function tours({stops,capacity,budget,cutoff}) {
 const routes = [];
 const required = stops.filter(stop=>stop.required).length;
 function extend(last,route,needed,minute,cost,points,returns,peak,times) {
  if (!needed) {
   const home = distance(last,depot);
   routes.push({route,points,cost:cost+home,finish:minute+home,peak,times});
  }
  for (const stop of stops) {
   if (route.includes(stop.id)) continue;
   // New outbound crates ride through every earlier stop. After this
   // delivery the only load left on this prefix is the cumulative returns.
   const collected = returns+stop.collect;
   const load = Math.max(peak+stop.deliver,collected);
   if (load>capacity) continue;
   const drive = distance(last,stop), home = distance(stop,depot);
   const end = Math.max(minute+drive,stop.open)+stop.service;
   const paid = cost+drive+stop.fee;
   if (end>stop.close || end+home>cutoff || paid+home>budget) continue;
   extend(stop,route+stop.id,needed-Number(stop.required),end,paid,
    points+stop.points,collected,load,[...times,end]);
  }
 }
 extend(depot,"",required,0,0,0,0,0,[]);
 return routes.sort(rank);
}

function manifest(random,size) {
 const {int,shuffle} = random;
 const required = size ? 2 : int(2,3);
 const letters = shuffle([..."ABCDEFGHJKLMNPQRSTUVWXYZ"]).slice(0,size ?? int(6,7));
 const sites = new Set(["0,0"]);
 const stops = letters.map((id,i)=>{
  let x,y;
  do { x=int(-6,6); y=int(-6,6); } while (sites.has([x,y].join()));
  sites.add([x,y].join());
  const open = int(0,24);
  return {id,x,y,required:i<required,deliver:int(1,4),collect:int(0,4),
   open,close:open+int(17,40),service:int(1,5),fee:int(1,6),points:int(1,9)};
 });
 return {capacity:int(10,17),budget:int(41,69),cutoff:int(43,66),stops:shuffle(stops)};
}

// Each limit can be checked from a completed tour, including the service
// deadline of a stop that an alternative tour might skip entirely.
function limitFor(scenario,best,random) {
 if (scenario==="capacity") return {key:"capacity",usage:t=>t.peak};
 if (scenario==="budget") return {key:"budget",usage:t=>t.cost};
 if (scenario==="cutoff") return {key:"cutoff",usage:t=>t.finish};
 const id = random.pick([...best.route]);
 return {key:"close",id,usage:t=>t.times[t.route.indexOf(id)] ?? 0};
}

function makeCase(data,scenario,tour,reason) {
 const input = JSON.stringify(data);
 if (!tour) return {input,scenario,answer:{route:"",points:0,cost:null,finish:null},explanation:reason};
 const {route,points,cost,finish,peak,times} = tour;
 const visits = [...route].map((id,i)=>id+" by "+times[i]).join(", ");
 const fees = data.stops.reduce((sum,s)=>sum+(route.includes(s.id)?s.fee:0),0);
 const explanation = `Finish service at ${visits}. Peak load is ${peak} crates. ${cost-fees} blocks plus $${fees} in fees gives $${cost}. Return at minute ${finish} with ${points} points.`;
 return {input,scenario,answer:{route,points,cost,finish},explanation};
}

function matchedPair(random,scenario,impossible,size) {
 for (let attempt=0;attempt<(size ? 5000 : 500);attempt++) {
  const data = manifest(random,size);
  const options = tours(data);
  const best = options[0];
  if (options.length<(size ? 3 : 5) || best.route.length<(size ? 3 : 4)) continue;
  const {key,id,usage} = limitFor(scenario,best,random);
  const minimum = impossible ? Math.min(...options.map(usage)) : undefined;
  const limit = (minimum ?? usage(best))-1;
  if (limit<1) continue;
  // Avoid impossible cases that can be spotted from an unusually low cap,
  // without even examining the stops.
  if ((key==="budget" || key==="cutoff") && limit<30) continue;
  if (key==="capacity" && limit<(size ? 6 : 8)) continue;
  const alternative = options.find(t=>usage(t)<=limit);
  if (!impossible && (!alternative || alternative.route.length<(size ? 2 : 3))) continue;
  const changed = structuredClone(data);
  const target = id ? changed.stops.find(s=>s.id===id) : changed;
  target[key] = limit;
  if (id && limit<Math.max(target.open,distance(depot,target))+target.service) continue;
  const resource = id ? `finish service at ${id} no earlier than minute` :
   {capacity:"carry a peak load of at least",budget:"spend at least",cutoff:"return no earlier than minute"}[key];
  const reason = `Every route meeting the other rules must ${resource} ${minimum}. The limit is ${limit}.`;
  return random.shuffle([makeCase(data,scenario,best),makeCase(changed,scenario,alternative,reason)]);
 }
 throw new Error("Could not construct a dispatch pair for "+scenario);
}

// Separate draw for the graduated three-pass protocols. Legacy draws use
// the original defaults, seeds, thresholds and random call sequence.
export function routePairs(level) {
 const random = rng("ranked/v2/dispatch/"+level);
 const size = {easy:4,medium:5,hard:undefined}[level];
 return ["capacity","budget","cutoff","appointment"].flatMap(scenario=>
  random.shuffle([true,false,false,false]).map(impossible=>matchedPair(random,scenario,impossible,size))
 );
}

export const planning = Object.freeze({
 id:"dispatch",title:"Plan a courier route",label:"Reasoning",metric:"Optimal routes",
 description:"Fit deliveries and pickups into one van trip. Earn the most points while meeting appointments and staying within budget.",
 instructions:rules,upstreamId:"upstream-math500",
 pairs(seed) {
  const random = rng(seed+"/dispatch");
  return ["capacity","budget","cutoff","appointment"].flatMap(scenario=>
   random.shuffle([true,true,...Array(10).fill(false)]).map(impossible=>matchedPair(random,scenario,impossible))
  );
 },
});
