import test from "node:test";
import assert from "node:assert/strict";
import {demoRuns} from "../lib/core.mjs";
import {compareReproduction,metricIdentity} from "../lib/reproduction.mjs";
function pair(){
 const a=structuredClone(demoRuns()[0].run);a.source={kind:"runner",reference:"fixture"};a.evidence={format:"fixture",artifactSha256:"a".repeat(64)};
 const b=structuredClone(a);b.recordedAt="2026-12-04T01:00:00Z";b.evidence.artifactSha256="b".repeat(64);b.metrics[0].value=a.metrics[0].value+3;return [a,b];
}
test("comparison retains both agreement and disagreement at predeclared tolerance",()=>{const [a,b]=pair();const m=metricIdentity(a.metrics[0]);assert.equal(compareReproduction(a,b,m,3).agreement,"within-tolerance");assert.equal(compareReproduction(a,b,m,2).agreement,"outside-tolerance")});
test("reject protocol mismatch, hardware changes, reused artifact, noncomparable metrics and preexisting attempts",()=>{let [a,b]=pair();const m=metricIdentity(a.metrics[0]);b.stack.hosts[0].ramMiB=999;assert.throws(()=>compareReproduction(a,b,m,5));[a,b]=pair();b.evidence.artifactSha256=a.evidence.artifactSha256;assert.throws(()=>compareReproduction(a,b,m,5));[a,b]=pair();b.metrics[0].method="other";assert.throws(()=>compareReproduction(a,b,m,5));[a,b]=pair();b.recordedAt=a.recordedAt;assert.throws(()=>compareReproduction(a,b,m,5));});
