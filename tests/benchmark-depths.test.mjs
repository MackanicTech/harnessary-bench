import test from "node:test";
import assert from "node:assert/strict";
import {depthSelection, depthCatalog, summarizePreparedPlan} from "../lib/benchmark-depths.mjs";

function plan() {
  return {format: "harnessary-suite-plan-v1", schemaVersion: 1, selection: ["conversation", "upstream-ifeval"], recipes: [{id: "local"}], repeats: 1,
    cells: [
      {id: "one", benchmarkId: "conversation", recipeId: "local", repeat: 1, timeoutSeconds: 300, preflight: {ready: true}, estimate: {complete: true, knownSeconds: 100, lowerSeconds: 60, upperSeconds: 180, totalSeconds: 100}},
      {id: "two", benchmarkId: "upstream-ifeval", recipeId: "local", repeat: 1, timeoutSeconds: 21600, preflight: {ready: false, issues: ["Prepared data missing"]}, estimate: {complete: false, knownSeconds: 1000, lowerSeconds: 600, upperSeconds: null, totalSeconds: null}},
    ]};
}

test("depth defaults are public policy and leave every catalog entry selectable", () => {
  assert.equal(depthSelection("quick").length, 11);
  assert.equal(depthSelection("standard").length, 20);
  assert.equal(depthSelection("full").length, 33);
  assert.deepEqual(depthSelection("extended"), depthSelection("full"));
  assert.equal(depthCatalog.version, "1");
  assert.throws(() => depthSelection("approximate"));
});

test("blocked work is excluded and cannot produce a whole-suite ETA", () => {
  const value = summarizePreparedPlan(plan());
  assert.equal(value.readyCells, 1);
  assert.equal(value.blockedCells, 1);
  assert.equal(value.readyEstimate.knownSeconds, 100);
  assert.equal(value.readyEstimate.totalSeconds, 100);
  assert.equal(value.successfulSuiteCompletionSeconds, null);
});

test("ready unknown stages and over-budget work stay unknown", () => {
  const input = plan(); input.cells[1].preflight.ready = true;
  input.cells[0].timeoutSeconds = 60;
  const value = summarizePreparedPlan(input);
  assert.equal(value.readyEstimate.totalSeconds, null);
  assert.equal(value.readyEstimate.knownSeconds, 1100);
  assert.deepEqual(value.deadlineLimitedCells, ["one"]);
  assert.equal(value.successfulSuiteCompletionSeconds, null);
});

test("malformed imported plans cannot inflate readiness or overwrite counts", () => {
  for (const mutate of [
    value => value.cells.push(value.cells[0]),
    value => value.cells[1].benchmarkId = "conversation",
    value => value.cells[0].estimate.knownSeconds = NaN,
    value => value.cells[0].preflight.ready = "yes",
    value => value.cells[0].timeoutSeconds = -1,
    value => value.selection = ["unknown", "upstream-ifeval"],
  ]) { const value = plan(); mutate(value); assert.throws(() => summarizePreparedPlan(value)); }
});
