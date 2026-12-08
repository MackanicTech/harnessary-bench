// Shared, dependency-free schema and explorer logic. See docs/data-model.md.
const executionKinds=["fully-local","local-inference","self-hosted-remote","hosted-open-weight","proprietary-api","proprietary-agent","hybrid","undisclosed"];
const componentKinds=["model","quantization","lora","engine","harness","tool","plugin","mcp","memory","router","environment","other"];
const protocols=["model","controlled-stack","open-frontier","published-summary","framework-summary"];
const runFixture={
  "schemaVersion": 1,
  "recordedAt": "2026-12-04T00:00:00Z",
  "stack": {
    "name": "Example local stack A",
    "execution": "fully-local",
    "hosts": [
      {
        "id": "workstation",
        "os": "Linux",
        "cpu": null,
        "ramMiB": 65536,
        "gpus": [
          {
            "name": "NVIDIA RTX 5090",
            "vramMiB": 32768,
            "count": 1
          }
        ]
      }
    ],
    "components": [
      {
        "id": "model",
        "kind": "model",
        "name": "Example model",
        "version": "example-v1",
        "hostId": "workstation",
        "config": {}
      },
      {
        "id": "engine",
        "kind": "engine",
        "name": "Example engine",
        "version": "example-v1",
        "hostId": "workstation",
        "config": {}
      },
      {
        "id": "harness",
        "kind": "harness",
        "name": "Example harness",
        "version": "example-v1",
        "hostId": "workstation",
        "config": {}
      },
      {
        "id": "search",
        "kind": "mcp",
        "name": "Example search MCP",
        "version": "example-v1",
        "hostId": "workstation",
        "config": {}
      }
    ],
    "edges": [
      {
        "from": "harness",
        "to": "model",
        "relation": "invokes"
      },
      {
        "from": "model",
        "to": "engine",
        "relation": "served-by"
      },
      {
        "from": "harness",
        "to": "search",
        "relation": "uses"
      }
    ]
  },
  "benchmark": {
    "id": "example-agent-tasks",
    "version": "demo-1",
    "protocol": "controlled-stack",
    "taskSet": "fictional-20",
    "constraints": {
      "maxSeconds": 300
    }
  },
  "metrics": [
    {
      "id": "task_success",
      "value": 55,
      "unit": "%",
      "method": "fictional demo",
      "sampleSize": 20
    },
    {
      "id": "completion_time",
      "value": 96,
      "unit": "s",
      "method": "fictional demo",
      "sampleSize": 20
    },
    {
      "id": "peak_vram",
      "value": null,
      "unit": "MiB",
      "method": "not recorded",
      "sampleSize": null
    }
  ],
  "source": {
    "kind": "synthetic",
    "reference": null
  }
};
function isObject(x){return x!==null&&typeof x==="object"&&!Array.isArray(x)}

function nonempty(x){return typeof x==="string"&&x.trim().length>0&&x.length<=500}

function positiveInteger(x){return Number.isSafeInteger(x)&&x>0}

function validKeys(x,keys){return isObject(x)&&Object.keys(x).every(k=>keys.includes(k))}

function uniqueIds(list){return new Set(list.map(x=>x.id)).size===list.length}

function jsonValue(x,depth=0){
  if(depth>24)return false;
  if(x===null||typeof x==="string"||typeof x==="boolean")return true;
  if(typeof x==="number")return Number.isFinite(x);
  if(Array.isArray(x))return x.every(v=>jsonValue(v,depth+1));
  if(isObject(x))return Object.values(x).every(v=>jsonValue(v,depth+1));
  return false;
}
function validTimestamp(x){
  if(typeof x!=="string"||!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,3})?Z$/.test(x)||!Number.isFinite(Date.parse(x)))return false;
  const normalized=x.includes(".")?x.replace(/\.(\d+)Z$/,(_,d)=>"."+d.padEnd(3,"0")+"Z"):x.replace(/Z$/,".000Z");
  return new Date(x).toISOString()===normalized;
}
function validateRun(x,{allowSynthetic=false}={}){
  const errors=[]; const fail=(path,message)=>errors.push({path,message});
  if(!validKeys(x,["schemaVersion","recordedAt","stack","benchmark","metrics","source","evidence"]))return [{path:"run",message:"Expected a run object with only documented fields; verification and IDs are assigned by the server."}];
  if(x.schemaVersion!==1)fail("schemaVersion","Must be 1");
  if(!validTimestamp(x.recordedAt))fail("recordedAt","Use UTC ISO 8601");
  const s=x.stack;
  if(!validKeys(s,["name","execution","hosts","components","edges"])||!nonempty(s.name)||!executionKinds.includes(s.execution))fail("stack","Invalid stack name or execution category");
  else{
    if(!Array.isArray(s.hosts)||s.hosts.length>64)fail("stack.hosts","Expected up to 64 hosts");
    else{
      if(s.execution==="fully-local"&&!s.hosts.length)fail("stack.hosts","Fully local requires at least one host");
      s.hosts.forEach((h,i)=>{
        if(!validKeys(h,["id","os","cpu","ramMiB","gpus"])||!nonempty(h.id)||!nonempty(h.os)||!(h.cpu===null||nonempty(h.cpu))||!(h.ramMiB===null||positiveInteger(h.ramMiB))||!Array.isArray(h.gpus)||h.gpus.length>64){fail("stack.hosts."+i,"Invalid host inventory");return}
        h.gpus.forEach((g,j)=>{if(!validKeys(g,["name","vramMiB","count"])||!nonempty(g.name)||!(g.vramMiB===null||positiveInteger(g.vramMiB))||!positiveInteger(g.count))fail("stack.hosts."+i+".gpus."+j,"Invalid GPU group")})
      });
      if(s.hosts.every(isObject)&&!uniqueIds(s.hosts))fail("stack.hosts","Duplicate host IDs");
    }
    const hosts=new Set(Array.isArray(s.hosts)?s.hosts.filter(isObject).map(h=>h.id):[]);
    if(!Array.isArray(s.components)||s.components.length===0||s.components.length>256)fail("stack.components","Expected 1–256 components");
    else{
      s.components.forEach((c,i)=>{if(!validKeys(c,["id","kind","name","version","hostId","config"])||!nonempty(c.id)||!componentKinds.includes(c.kind)||!nonempty(c.name)||!(c.version===null||nonempty(c.version))||!(c.hostId===null||hosts.has(c.hostId))||(!isObject(c.config)||!jsonValue(c.config)))fail("stack.components."+i,"Invalid component or host reference")});
      if(s.components.every(isObject)&&!uniqueIds(s.components))fail("stack.components","Duplicate component IDs");
      if(!s.components.some(c=>isObject(c)&&(c.kind==="model"||c.kind==="harness")))fail("stack.components","At least one model or harness must be declared");
    }
    const nodes=new Set(Array.isArray(s.components)?s.components.filter(isObject).map(c=>c.id):[]);
    if(!Array.isArray(s.edges)||s.edges.length>1024)fail("stack.edges","Expected up to 1024 component relationships");
    else s.edges.forEach((e,i)=>{if(!validKeys(e,["from","to","relation"])||!nodes.has(e.from)||!nodes.has(e.to)||!nonempty(e.relation))fail("stack.edges."+i,"Invalid component relationship")});
  }
  const b=x.benchmark;
  if(!validKeys(b,["id","version","protocol","taskSet","constraints"])||!nonempty(b.id)||!nonempty(b.version)||!protocols.includes(b.protocol)||!nonempty(b.taskSet)||(!isObject(b.constraints)||!jsonValue(b.constraints)))fail("benchmark","Benchmark ID, version, protocol, task set and constraints are required");
  if(!Array.isArray(x.metrics)||!x.metrics.length||x.metrics.length>128)fail("metrics","Expected 1–128 metric observations");
  else{
    x.metrics.forEach((m,i)=>{if(!validKeys(m,["id","value","unit","method","sampleSize"])||!nonempty(m.id)||!(m.value===null||(typeof m.value==="number"&&Number.isFinite(m.value)))||!nonempty(m.unit)||!nonempty(m.method)||!(m.sampleSize===null||(positiveInteger(m.sampleSize)&&m.sampleSize<=2147483647)))fail("metrics."+i,"Invalid metric; unknown value must be null")});
    if(x.metrics.every(isObject)&&!uniqueIds(x.metrics))fail("metrics","Duplicate metric IDs");
  }
  if(x.evidence!==undefined&&(!isObject(x.evidence)||!jsonValue(x.evidence)))fail("evidence","Invalid evidence object");
  if(!validKeys(x.source,["kind","reference"])||!["manual","runner","external",...(allowSynthetic?["synthetic"]:[])].includes(x.source.kind)||!(x.source.reference===null||nonempty(x.source.reference)))fail("source","Invalid source");
  return errors;
}

function canonicalJSON(x){if(Array.isArray(x))return "["+x.map(canonicalJSON).join(",")+"]";if(isObject(x))return "{"+Object.keys(x).sort().map(k=>JSON.stringify(k)+":"+canonicalJSON(x[k])).join(",")+"}";return JSON.stringify(x)}

function protocolKey(run){return canonicalJSON(run.benchmark)}

function normalizeName(s){return s.toLowerCase().replace(/\s+/g," ").trim()}

function hardwareMatch(stack,machine){
  if(!["fully-local","local-inference"].includes(stack.execution))return "remote-or-hybrid";
  if(stack.hosts.length!==1)return "topology-unknown";
  const h=stack.hosts[0];
  if(!h.ramMiB||!positiveInteger(machine.ramMiB))return "unknown";
  if(h.ramMiB>machine.ramMiB)return "insufficient-recorded-memory";
  if(h.gpus.length===0)return "unknown"; // Empty inventory may mean undetected hardware.
  if(h.gpus.length!==1||!positiveInteger(machine.count))return "different-topology";
  const g=h.gpus[0];
  if(g.vramMiB===null||!positiveInteger(machine.vramMiB))return "unknown";
  if(g.count!==machine.count)return "different-topology";
  if(g.vramMiB>machine.vramMiB)return "insufficient-recorded-memory";
  return normalizeName(g.name)===normalizeName(machine.gpu)&&g.vramMiB===machine.vramMiB&&h.ramMiB===machine.ramMiB?"inventory-match":"memory-fit-unverified";
}

function filterRuns(records,filters){
  const q=normalizeName(filters.query||"");
  return records.filter(r=>{
    if(filters.benchmark&&r.run.benchmark.id!==filters.benchmark)return false;
    if(filters.protocol&&protocolKey(r.run)!==filters.protocol)return false;
    if(filters.execution&&r.run.stack.execution!==filters.execution)return false;
    if(q&&!normalizeName([r.run.stack.name,r.run.benchmark.id,...r.run.stack.components.map(c=>[c.name,c.kind,c.version].join(" ")),...r.run.stack.hosts.flatMap(h=>h.gpus.map(g=>g.name))].join(" ")).includes(q))return false;
    if(filters.machine&&!["inventory-match","memory-fit-unverified"].includes(hardwareMatch(r.run.stack,filters.machine)))return false;
    return true;
  });
}

function demoRuns(){
  const a=JSON.parse(JSON.stringify(runFixture)); const b=JSON.parse(JSON.stringify(runFixture));const c=JSON.parse(JSON.stringify(runFixture));
  b.stack.name="Example local stack B";b.stack.hosts[0].gpus=[{name:"NVIDIA RTX 4090",vramMiB:24576,count:1}];b.stack.hosts[0].ramMiB=32768;b.stack.components[1].name="Alternative example engine";b.metrics[0].value=45;b.metrics[1].value=120;
  c.stack={name:"Example hosted agent",execution:"proprietary-agent",hosts:[],components:[{id:"agent",kind:"harness",name:"Opaque example hosted agent",version:null,hostId:null,config:{}}],edges:[]};c.metrics[0].value=65;c.metrics[1].value=70;
  return [a,b,c].map((run,i)=>({id:"demo-"+(i+1),verification:"synthetic",run}));
}
function machineFromInventory(value){
  if(!isObject(value)||!positiveInteger(value.ramMiB)||!Array.isArray(value.gpus)||value.gpus.length!==1)return null;
  const g=value.gpus[0];
  if(!isObject(g)||!nonempty(g.name)||!positiveInteger(g.vramMiB)||!positiveInteger(g.count)||g.count>64)return null;
  return {gpu:g.name,count:g.count,vramMiB:g.vramMiB,ramMiB:value.ramMiB};
}
export {machineFromInventory,executionKinds,componentKinds,protocols,validateRun,canonicalJSON,protocolKey,hardwareMatch,filterRuns,demoRuns};
