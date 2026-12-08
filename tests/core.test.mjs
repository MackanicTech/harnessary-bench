import test from "node:test";
import assert from "node:assert/strict";
import {validateRun,canonicalJSON,protocolKey,hardwareMatch,filterRuns,demoRuns} from "../lib/core.mjs";
const records=demoRuns(),run={...records[0].run,source:{kind:"manual",reference:null}};
const machine={gpu:"NVIDIA RTX 5090",count:1,vramMiB:32768,ramMiB:65536};
test("fictional examples conform to schema and remain marked synthetic",()=>{for(const r of records){assert.deepEqual(validateRun(r.run,{allowSynthetic:true}),[]);assert.equal(r.verification,"synthetic")}});
test("client cannot assign verification or record ID",()=>{assert.ok(validateRun({...run,verification:"audited"}).length);assert.ok(validateRun({...run,id:"fake"}).length)});
test("reject dangling component edges and duplicate component IDs",()=>{assert.ok(validateRun({...run,stack:{...run.stack,edges:[{from:"nope",to:"model",relation:"uses"}]}}).length);assert.ok(validateRun({...run,stack:{...run.stack,components:[...run.stack.components,run.stack.components[0]]}}).length)});
test("unknown values are null; reject nonfinite or missing measurements",()=>{assert.ok(validateRun({...run,metrics:[{...run.metrics[0],value:NaN}]}).length);assert.ok(validateRun({...run,metrics:[{...run.metrics[0],value:undefined}]}).length);assert.equal(validateRun({...run,metrics:[{...run.metrics[0],value:null}]}).length,0)});
test("protocol identity includes constraints, task set and version",()=>{assert.notEqual(protocolKey(run),protocolKey({...run,benchmark:{...run.benchmark,constraints:{maxSeconds:60}}}));assert.notEqual(protocolKey(run),protocolKey({...run,benchmark:{...run.benchmark,version:"2"}}));assert.notEqual(protocolKey(run),protocolKey({...run,benchmark:{...run.benchmark,taskSet:"other"}}))});
test("canonical object keys do not change identity",()=>assert.equal(canonicalJSON({b:2,a:1}),canonicalJSON({a:1,b:2})));
test("matching declared inventory is distinct from an untested memory fit",()=>{assert.equal(hardwareMatch(records[0].run.stack,machine),"inventory-match");assert.equal(hardwareMatch(records[1].run.stack,machine),"memory-fit-unverified");assert.equal(hardwareMatch(records[2].run.stack,machine),"remote-or-hybrid")});
test("lower RAM and GPU topology are not matching inventory",()=>{assert.equal(hardwareMatch(run.stack,{...machine,ramMiB:32768}),"insufficient-recorded-memory");assert.equal(hardwareMatch(run.stack,{...machine,count:2}),"different-topology")});
test("filter stack components, execution, exact protocol and machine",()=>{assert.equal(filterRuns(records,{query:"alternative"}).length,1);assert.equal(filterRuns(records,{execution:"proprietary-agent"}).length,1);assert.equal(filterRuns(records,{protocol:protocolKey(run)}).length,3);assert.equal(filterRuns(records,{machine}).length,2)});
test("malformed nested input yields errors rather than crashing",()=>{assert.ok(validateRun({...run,stack:{...run.stack,components:[null],hosts:[null],edges:[null]}}).length)});

test("synthetic examples cannot enter live intake",()=>{assert.ok(validateRun(records[0].run).length);assert.deepEqual(validateRun(records[0].run,{allowSynthetic:true}),[])});
test("reject invalid calendar date, nonfinite nested config, overflowing sample count",()=>{assert.ok(validateRun({...run,recordedAt:"2026-02-30T00:00:00Z"}).length);assert.ok(validateRun({...run,benchmark:{...run.benchmark,constraints:{budget:Infinity}}}).length);assert.ok(validateRun({...run,metrics:[{...run.metrics[0],sampleSize:2147483648}]}).length)});
test("missing GPU observations are not proof of CPU-only compatibility",()=>{assert.equal(hardwareMatch({...run.stack,hosts:[{...run.stack.hosts[0],gpus:[]}]},{...machine,count:0}),"unknown")});
