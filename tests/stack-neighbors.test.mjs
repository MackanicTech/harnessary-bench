import test from "node:test";import assert from "node:assert/strict";
import {demoRuns} from "../lib/core.mjs";import {isNeighbor,neighborContext} from "../lib/stack-neighbors.mjs";
test("component-swap comparison rejects protocol, origin, metric, topology and unrelated changes",()=>{
 const a=structuredClone(demoRuns()[0].run);a.source.kind="runner";const b=structuredClone(a);b.stack.components[1].name="alternative";b.stack.components[1].config={threads:2};b.stack.name="cosmetic";assert.ok(isNeighbor(a,b,"engine","task_success"));
 const bad=change=>{const x=structuredClone(b);change(x);assert.equal(isNeighbor(a,x,"engine","task_success"),false)};
 bad(x=>x.stack.hosts[0].ramMiB+=1);bad(x=>x.stack.components[0].version="other");bad(x=>x.stack.edges.pop());bad(x=>x.benchmark.version="other");bad(x=>x.source.kind="manual");bad(x=>x.metrics[0].sampleSize=99);bad(x=>x.metrics[0].method="different");bad(x=>x.metrics[0].value=null);bad(x=>x.stack.components[1].hostId=null);
 a.benchmark.protocol="published-summary";assert.throws(()=>neighborContext(a,"engine","task_success"));
});
