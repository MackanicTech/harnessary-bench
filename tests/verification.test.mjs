import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {generateKeyPairSync} from "node:crypto";
import {spawnSync} from "node:child_process";
import {fileURLToPath} from "node:url";
import {verifyDocument, verifyRun, validateResult} from "../lib/verification.mjs";
import {makeProof, runDigest} from "../lib/run-proof.mjs";
import {demoRuns} from "../lib/core.mjs";

const example = name => JSON.parse(readFileSync(new URL("../examples/verification/" + name + ".json", import.meta.url), "utf8"));
const cli = fileURLToPath(new URL("../bin/harnessary-verify.mjs", import.meta.url));

test("offline verifier checks fixture metrics without claiming independent execution", () => {
  const run = example("smoke-run"), report = verifyRun(run);
  assert.deepEqual(validateResult(run), {valid: true, schemaErrors: [], evidenceErrors: []});
  assert.equal(report.valid, true);
  assert.equal(report.evidenceStatus, "consistent");
  assert.equal(report.metricCheck, "registered-metrics-recomputed-from-retained-observations");
  assert.equal(report.payloadSha256, runDigest(run));
  assert.equal(report.executionVerified, false);
  assert.equal(report.admissionChecked, false);
});

test("forged metric, missing attempt and changed recipe fail registered validation", () => {
  for (const change of [run => run.metrics[0].value = 100, run => run.evidence.attempts.pop(), run => run.benchmark.constraints.retries = 1]) {
    const run = example("smoke-run"); change(run);
    const report = verifyRun(run);
    assert.equal(report.valid, false);
    assert.equal(report.evidenceStatus, "rejected");
    assert.ok(report.errors.length);
  }
});

test("manual records pass only schema and remain explicitly declared-only", () => {
  const run = structuredClone(demoRuns()[0].run);
  run.source = {kind: "manual", reference: null};
  const report = verifyRun(run);
  assert.equal(report.valid, true);
  assert.equal(report.evidenceStatus, "not-provided");
  assert.equal(report.metricCheck, "declared-only");
});

test("receipt and detached proof bind exact normalized content", () => {
  const run = example("smoke-run"), {privateKey} = generateKeyPairSync("ed25519");
  const proof = makeProof(run, privateKey), expectedSha256 = runDigest(run);
  assert.equal(verifyRun(run, {proof, expectedSha256}).valid, true);
  const changed = structuredClone(run); changed.stack.name += " changed";
  const report = verifyRun(changed, {proof, expectedSha256});
  assert.equal(report.valid, false);
  assert.equal(report.receiptStatus, "mismatch");
  assert.equal(report.signatureStatus, "invalid-signature");
});

test("malformed input yields bounded errors and synthetic opt-in is explicit", () => {
  for (const value of [null, 7, {}, {schemaVersion: 1}]) assert.equal(verifyRun(value).valid, false);
  assert.equal(verifyRun(demoRuns()[0].run).valid, false);
  assert.equal(verifyRun(demoRuns()[0].run, {allowSynthetic: true}).valid, true);
  assert.throws(() => verifyDocument([]), /1–256/);
  assert.throws(() => verifyDocument(Array(257).fill(null)), /1–256/);
  assert.throws(() => verifyDocument([null, null], {expectedSha256: "0".repeat(64)}), /exactly one/);
});

test("CLI exit codes distinguish success, tampering and malformed input; stdin accepts batches", () => {
  const invoke = (input, args = []) => spawnSync(process.execPath, [cli, "-", ...args], {input, encoding: "utf8"});
  let result = invoke(JSON.stringify(example("smoke-run")));
  assert.equal(result.status, 0, result.stderr); assert.equal(JSON.parse(result.stdout).valid, true);
  result = invoke(JSON.stringify(example("smoke-run-tampered")));
  assert.equal(result.status, 1, result.stderr); assert.equal(JSON.parse(result.stdout).valid, false);
  result = invoke("{"); assert.equal(result.status, 2);
  result = invoke(JSON.stringify({runs: [example("smoke-run"), example("smoke-run")]}));
  assert.equal(result.status, 0, result.stderr); assert.equal(JSON.parse(result.stdout).runCount, 2);
  result = invoke("{}", ["--unknown"]); assert.equal(result.status, 2);
});
