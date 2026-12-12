import {rng} from "./random.mjs";

// Each function has two independent policy decisions. The four patches cover
// their cross product. A null policy simulates the original implementation.
const pagination = {
 scenario:"pagination",
 spec:"Rows are unique [minute, id] pairs sorted in ascending tuple order. Return at most n eligible IDs in that order.",
 rules:[
  ["Compare only the minute to the cursor minute.","Compare the whole pair to the cursor in tuple order."],
  ["Resume strictly after the cursor.","Include equality when resuming."]
 ],
 code:`def page(rows, cursor, n):
    result = []
    for row in rows:
        keep = row[1] > cursor[1]  # FIX
        if keep:
            result.append(row[1])
    return result[:n]`,
 bug:"The old filter compares IDs alone and ignores time.",
 patch:([full,equal])=>[full?"row":"row[0]",equal?">=":">",full?"cursor":"cursor[0]"].join(" "),
 calls({int}) {
  const t=int(20,500), k=int(20,90), c=[t,k];
  const rows=[[t-1,k+4],[t,k-2],c,[t,k+1],[t+1,k-4],[t+2,k+3]];
  return [[rows,c,int(2,4)],[rows.slice(1,4),c,2],[rows.slice(3),c,1],
   [rows.slice(4),c,2],[rows.slice(0,3),c,3]];
 },
 run([rows,[t,k],n],policy) {
  return rows.filter(([time,id])=>{
   if (!policy) return id>k;
   const diff=time-t || (policy[0]?id-k:0);
   return diff>0 || (diff===0 && policy[1]);
  }).slice(0,n).map(row=>row[1]);
 }
};

const batching = {
 scenario:"batching",
 spec:"Pack positive item sizes in order. Keep adding items until the next would violate the limit, then start a new batch. Every item fits alone. Return the item count of each batch.",
 rules:[
  ["Charge h bytes once per batch.","Charge h bytes for each item."],
  ["A batch must stay strictly below cap including overhead.","A batch may reach cap exactly including overhead."]
 ],
 code:`def pack(sizes, cap, h):
    counts = []
    count = used = 0
    for size in sizes:
        split = used + size > cap  # FIX
        if split:
            counts.append(count)
            count = used = 0
        used += size
        count += 1
    return counts + ([count] if count else [])`,
 bug:"The old split check counts only payload bytes.",
 patch:([each,exact])=>"used + size + "+(each?"h * (count + 1)":"h")+(exact?" > cap":" >= cap"),
 calls({int}) {
  const h=int(2,5), cap=int(7*h,10*h), a=int(2*h,3*h);
  return [0,h,h+1,2*h,2*h+1].map(gap=>[[a,cap-a-gap,int(1,a),int(h,3*h)],cap,h]);
 },
 run([sizes,cap,h],policy) {
  const counts=[];
  let used=0,count=0;
  for (const size of sizes) {
   const extra=policy?h*(policy[0]?count+1:1):0;
   if (used+size+extra>cap || (policy && !policy[1] && used+size+extra===cap)) {
    counts.push(count);
    count=used=0;
   }
   count++;
   used+=size;
  }
  return [...counts,count];
 }
};

const expiry = {
 scenario:"expiry",
 spec:"Return the keys of live entries in input order. Each entry gives its key, creation time, latest write and latest access (including writes). Times and ttl are in seconds.",
 rules:[
  ["Only writes renew the lifetime.","Every access renews the lifetime."],
  ["An entry expires exactly ttl seconds after renewal.","An entry is still live at age ttl and expires once older."]
 ],
 code:`def live(entries, now, ttl):
    keys = []
    for key, created, written, accessed in entries:
        valid = now - created < ttl  # FIX
        if valid:
            keys.append(key)
    return keys`,
 bug:"The old check measures age from creation and misses renewals.",
 patch:([read,equal])=>"now - "+(read?"accessed":"written")+(equal?" <= ttl":" < ttl"),
 calls({int,shuffle}) {
  const now=int(100,900), ttl=int(5,25), limit=now-ttl;
  const keys=shuffle([11,17,23,32,49,51,63,78]);
  const entry=(w,a)=>[keys.pop(),limit-int(3,4),limit+w,limit+a];
  const rows=[entry(-2,-1),entry(-1,0),entry(-1,1),entry(0,0),entry(0,1),entry(1,2),
   [keys.pop(),limit+1,limit+1,now]];
  return [[0,6],[1,3,4],[0,2,4,6],[1,5,6],[0,1,2,3,4,5,6]].map(ids=>
   [shuffle(ids.map(i=>rows[i])),now,ttl]);
 },
 run([rows,now,ttl],policy) {
  return rows.filter(row=>{
   const age=now-row[policy?(policy[0]?3:2):1];
   return age<ttl || (policy?.[1] && age===ttl);
  }).map(row=>row[0]);
 }
};

const readings = {
 scenario:"readings",
 spec:"Each row is [sensor, time, value]. Rows may arrive out of order. Select one reading per sensor and return its value in ascending sensor order.",
 rules:[
  ["Select the earliest time.","Select the latest time."],
  ["For tied times keep the first arrival.","For tied times keep the last arrival."]
 ],
 code:`def merge(rows):
    chosen = {}
    for sensor, time, value in rows:
        old = chosen.get(sensor)
        replace = old is None or value > old[1]  # FIX
        if replace:
            chosen[sensor] = (time, value)
    return [chosen[s][1] for s in sorted(chosen)]`,
 bug:"The old comparison picks the largest value regardless of time.",
 patch:([latest,last])=>"old is None or time "+(latest?">":"<")+(last?"=":"")+" old[0]",
 calls({int,shuffle}) {
  const t=int(10,300), a=int(1,8), b=a+int(1,6), v=int(10,80);
  const rows=[[b,t,v],[a,t+1,v+3],[b,t+2,v+1],[b,t,v+2],[b,t+1,v+9],[b,t+2,v+4]];
  return [[0,1],[0,1,3],[1,2,5],[0,1,2,4],[0,1,2,3,4,5]].map(ids=>[shuffle(ids.map(i=>rows[i]))]);
 },
 run([rows],policy) {
  const chosen=new Map();
  for (const [sensor,time,value] of rows) {
   const old=chosen.get(sensor);
   if (!old || (!policy ? value>old.value :
    time===old.time ? policy[1] : policy[0] ? time>old.time : time<old.time)) {
    chosen.set(sensor,{time,value});
   }
  }
  return [...chosen.keys()].sort((a,b)=>a-b).map(key=>chosen.get(key).value);
 }
};

const policies=[[false,false],[false,true],[true,false],[true,true]];
const json=JSON.stringify;

function pair(topic,seed,index) {
 const data=rng(seed+"/data"), labels=rng(seed+"/labels");
 const ids=labels.shuffle([..."ABCDEFGHJKLMNPQRSTUVWXYZ"]);
 const patches=labels.shuffle(policies.map(policy=>({id:ids.pop(),policy})));
 const calls=labels.shuffle(topic.calls(data)).map(args=>({id:ids.pop(),args,before:topic.run(args,null)}));
 // Traverse every edge of the policy square three times per topic.
 const variants=labels.shuffle(patches.filter(({policy})=>policy[index%2]===Boolean(index&2)));
 function failure({policy},call) {
  return json(call.before)!==json(topic.run(call.args,policy));
 }
 // Prefer a trace that changes with the requirement. Keep earlier passing
 // calls when possible, so the model has to locate the regression itself.
 const witness=calls.find(call=>variants.some(v=>failure(v,call)) &&
  json(topic.run(call.args,variants[0].policy))!==json(topic.run(call.args,variants[1].policy)));
 const first=calls.findIndex(call=>variants.some(v=>failure(v,call)));
 const pos=calls.indexOf(witness);
 [calls[first],calls[pos]]=[calls[pos],calls[first]];
 return variants.map(({id,policy})=>{
  const rules=topic.rules.map((choices,i)=>choices[Number(policy[i])]).join(" ");
  const input=[topic.spec,rules,topic.code,"Patches",
   ...patches.map(p=>p.id+" | "+topic.patch(p.policy)),
   "Calls",...calls.map(c=>c.id+" | "+json(c.args))].join("\n");
  const call=calls.find(c=>failure({policy},c)), output=topic.run(call.args,policy);
  const explanation=`${topic.bug} ${rules} Patch ${id} uses \`${topic.patch(policy)}\`. The first difference is call ${call.id}, from ${json(call.before)} to ${json(output)}.`;
  return {scenario:topic.scenario,input,answer:{patch:id,call:call.id,output},explanation};
 });
}

export const coding=Object.freeze({
 id:"coding",title:"Fix a Python bug",label:"Coding",metric:"Correct patches and regression traces",
 description:"Review a small Python function, choose a one-line repair and predict the result of the first call that exposes the bug.",
 instructions:'Choose the one patch that satisfies the requirements for all valid inputs. Replace only the right side of the assignment marked # FIX. Each call gives a JSON array of positional arguments, unpacked as f(*args) in Python 3. Calls are independent. In the displayed order, find the first call whose return value changes after the repair. Return only a JSON object with exactly three keys. Use "patch" for the patch letter, "call" for the call letter and "output" for the full list of integers returned by the repaired function on that call.',
 upstreamId:"upstream-evalplus",
 pairs(seed) {
  return [pagination,batching,expiry,readings].flatMap(topic=>
   Array.from({length:12},(_,i)=>pair(topic,seed+"/"+topic.scenario+"/"+i,i)));
 }
});
