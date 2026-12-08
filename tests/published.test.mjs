import test from "node:test";
import assert from "node:assert/strict";
import {publishedCatalog,publishedRun} from "../lib/published.mjs";
import {validateRun,protocolKey} from "../lib/core.mjs";
import {validateEvidence} from "../lib/evidence.mjs";
test("curated publisher records retain opaque hardware and strict exact envelopes",()=>{for(const r of publishedCatalog.records){const run=publishedRun(r.id);assert.deepEqual(validateRun(run),[]);assert.deepEqual(validateEvidence(run),[]);assert.equal(run.stack.hosts.length,0);assert.equal(run.stack.execution,"undisclosed");assert.equal(run.source.kind,"external");assert.equal(run.benchmark.protocol,"published-summary")}});
test("publisher scores cannot impersonate raw evidence, change facts or combine versions/subsets",()=>{const r=publishedRun("bfcl-haiku"),r2=publishedRun("bfcl-mini");assert.equal(protocolKey(r),protocolKey(r2));assert.notEqual(protocolKey(publishedRun("bfcl-multi-haiku")),protocolKey(publishedRun("bfcl-multi-gpt51")));assert.notEqual(protocolKey(publishedRun("tb20-codex53-cli")),protocolKey(publishedRun("tb21-codex53-cli")));r.metrics[0].value=100;assert.ok(validateEvidence(r).length);const other=publishedRun("bfcl-haiku");delete other.evidence;assert.ok(validateEvidence(other).length)});
