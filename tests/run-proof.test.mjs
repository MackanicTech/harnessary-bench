import test from "node:test";
import assert from "node:assert/strict";
import {generateKeyPairSync} from "node:crypto";
import {demoRuns} from "../lib/core.mjs";
import {makeProof,verifyProof,runDigest,publicIdentity} from "../lib/run-proof.mjs";
test("signature binds normalized run digest and canonical public key",()=>{
 const {privateKey}=generateKeyPairSync("ed25519"),run=demoRuns()[0].run,p=makeProof(run,privateKey);
 assert.equal(p.runId,runDigest(run));assert.equal(publicIdentity(p.publicSpki).keyId,p.keyId);assert.ok(verifyProof(p,p.runId));
 const changed=structuredClone(run);changed.metrics[0].value+=1;assert.ok(!verifyProof(p,runDigest(changed)));
 assert.ok(!verifyProof({...p,signature:p.signature+"="},p.runId));assert.ok(!verifyProof({...p,keyId:"0".repeat(64)},p.runId));
});
