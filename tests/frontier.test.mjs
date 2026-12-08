import test from "node:test";
import assert from "node:assert/strict";
import {demoRuns,protocolKey} from "../lib/core.mjs";
import {metricIdentity,observedFrontier} from "../lib/frontier.mjs";
test("frontier compares only exact protocol and metric definitions; skips missing",()=>{
 const rec=demoRuns(),r=rec[0].run;
 const q=metricIdentity(r.metrics[0]),c=metricIdentity(r.metrics[1]);
 const other=structuredClone(rec[0]);other.id="other";other.run.benchmark.version="v2";other.run.metrics[0].value=100;other.run.metrics[1].value=1;
 const missing=structuredClone(rec[0]);missing.id="missing";missing.run.metrics[1].value=null;
 const mismatched=structuredClone(rec[0]);mismatched.id="method";mismatched.run.metrics[0].method="another method";
 const rows=observedFrontier([...rec,other,missing,mismatched],protocolKey(r),q,c);
 assert.equal(rows.length,3);assert.equal(rows.filter(x=>x.frontier).length,1);assert.equal(rows[0].id,"demo-3");
});
test("ties survive, trade-offs remain nondominated",()=>{
 const records=demoRuns().slice(0,2),r=records[0].run;
 records[1].run.metrics[1].value=50;
 const tie=structuredClone(records[0]);tie.id="tie";
 const rows=observedFrontier([...records,tie],protocolKey(r),metricIdentity(r.metrics[0]),metricIdentity(r.metrics[1]));
 assert.equal(rows.length,3);assert.ok(rows.every(x=>x.frontier));
});
