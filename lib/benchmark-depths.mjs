import depths from "../registry/benchmark-depths-v1.json" with {type: "json"};
import {benchmarkCatalog, resolveSelection} from "./benchmark-suite.mjs";

// Browser-safe presentation of the same versioned depth policy as the runner.
// Execution settings and their exact estimates remain compiled by Python.
export const depthCatalog = depths;

export function depthSelection(preset) {
  const policy = depths.presets[preset];
  if (!policy) throw new Error("Choose quick, standard, extended or full");
  return policy.all ? benchmarkCatalog.benchmarks.map(benchmark => benchmark.id) : resolveSelection({benchmarkIds: policy.benchmarkIds});
}

function seconds(value, name, nullable = false) {
  if (nullable && value === null) return null;
  if (typeof value !== "number" || !Number.isFinite(value) || value < 0 || value > 1e12) throw new Error("Invalid " + name);
  return value;
}

export function summarizePreparedPlan(plan) {
  if (!plan || plan.format !== "harnessary-suite-plan-v1" || plan.schemaVersion !== 1 || !Array.isArray(plan.cells) || !plan.cells.length || plan.cells.length > 256) throw new Error("Expected a frozen Harnessary suite plan");
  const selection = resolveSelection({benchmarkIds: plan.selection});
  if (!selection.length || selection.length !== plan.selection.length || !Array.isArray(plan.recipes) || !plan.recipes.length || plan.recipes.length > 16 || !Number.isInteger(plan.repeats) || plan.repeats < 1 || plan.repeats > 5 || plan.cells.length !== selection.length * plan.recipes.length * plan.repeats) throw new Error("Incomplete frozen plan");
  const recipeIds = plan.recipes.map(recipe => recipe.id);
  if (recipeIds.some(id => typeof id !== "string" || !/^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(id)) || new Set(recipeIds).size !== recipeIds.length) throw new Error("Invalid recipe identity");
  const seen = new Set(), seenIds = new Set(), blocked = [], limited = [], unknown = new Set();
  let knownSeconds = 0, lowerSeconds = 0, upperSeconds = 0, stopLimitSeconds = 0, readyCells = 0;
  for (const cell of plan.cells) {
    if (!cell || typeof cell.id !== "string" || !/^[A-Za-z0-9_-]{1,180}$/.test(cell.id) || seenIds.has(cell.id) || !selection.includes(cell.benchmarkId) || !recipeIds.includes(cell.recipeId) || !Number.isInteger(cell.repeat) || cell.repeat < 1 || cell.repeat > plan.repeats || typeof cell.preflight?.ready !== "boolean") throw new Error("Invalid frozen cell");
    const assignment = JSON.stringify([cell.benchmarkId, cell.recipeId, cell.repeat]);
    if (seen.has(assignment)) throw new Error("Repeated frozen cell");
    seen.add(assignment); seenIds.add(cell.id);
    const timeout = seconds(cell.timeoutSeconds, "cell stop limit");
    if (timeout < 5 || timeout > 604800) throw new Error("Invalid cell stop limit");
    const estimate = cell.estimate;
    if (!estimate || typeof estimate.complete !== "boolean") throw new Error("Missing cell estimate");
    const known = seconds(estimate.knownSeconds, "known work"), low = seconds(estimate.lowerSeconds, "lower estimate"), high = seconds(estimate.upperSeconds, "upper estimate", true);
    seconds(estimate.totalSeconds, "total estimate", true);
    if (!cell.preflight.ready) {
      blocked.push({cellId: cell.id, benchmarkId: cell.benchmarkId, issues: Array.isArray(cell.preflight.issues) ? cell.preflight.issues.filter(issue => typeof issue === "string").map(issue => issue.slice(0, 1000)).slice(0, 20) : []});
      continue;
    }
    readyCells++; knownSeconds += known; lowerSeconds += low; stopLimitSeconds += timeout;
    if (!estimate.complete || high === null || estimate.totalSeconds === null) unknown.add(cell.benchmarkId);
    else upperSeconds += high;
    if (known > timeout) limited.push(cell.id);
  }
  const allReadyEstimated = unknown.size === 0;
  const complete = blocked.length === 0 && limited.length === 0 && allReadyEstimated;
  return {format: "harnessary-imported-plan-summary-v1", selectedCells: plan.cells.length, readyCells, blockedCells: blocked.length,
    selection, recipeCount: plan.recipes.length, repeats: plan.repeats,
    readyEstimate: {knownSeconds, totalSeconds: allReadyEstimated ? knownSeconds : null, lowerSeconds, upperSeconds: allReadyEstimated ? upperSeconds : null, unknownIds: [...unknown]},
    successfulSuiteCompletionSeconds: complete ? knownSeconds : null, stopLimitSeconds,
    deadlineLimitedCells: limited, blocked,
    note: "Locally imported plan, not independent verification. Ready estimates exclude blocked work. Stop limits do not estimate successful completion."};
}
