const sizes = {quick: 8, standard: 32, extended: 96};
const unscored = new Set(["api_error", "skipped", "interrupted", "missing"]);
const statuses = new Set([...unscored, "passed", "miss", "invalid_output", "length_limit"]);
const label = (s, max = 128) => typeof s === "string" && s.length <= max && s.trim().length > 0;
const identifier = s => label(s) && /^[a-zA-Z0-9-]+$/.test(s);
const integer = (n, min, max = Number.MAX_SAFE_INTEGER) => Number.isSafeInteger(n) && n >= min && n <= max;

export class ReportError extends Error {}

export async function readReport(file) {
  if (file.size > 4 * 1024 * 1024) throw new ReportError("Choose a report under 4 MB.");
  return parseReport(await file.text());
}

export function parseReport(text) {
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    throw new ReportError("This file isn’t valid JSON. Check that the runner finished writing the report.");
  }
  if (data?.format !== "harnessary-local-challenge-v3" || data.version !== 3) {
    throw new ReportError("Choose the JSON report from a v3 challenge run. Answer files and older reports won’t open here.");
  }
  const {depth, variant, model, settings, tasks} = data;
  if (!label(depth) || !Object.hasOwn(sizes, depth) || !label(variant) || !/^(reference|[a-f0-9]{8})$/.test(variant)
    || !(model === null || label(model, 512)) || !["loopback", "offline"].includes(settings?.mode)
    || !integer(settings.repeats, 1, 5) || !(settings.maxTokensPerTurn === undefined || integer(settings.maxTokensPerTurn, 1))
    || !(settings.temperature === undefined || Number.isFinite(settings.temperature) && settings.temperature >= 0)) {
    throw new ReportError("The report has missing or invalid run settings.");
  }
  if (!Array.isArray(tasks) || !integer(tasks.length, 1, 16) || new Set(tasks.map(t => t?.id)).size !== tasks.length) {
    throw new ReportError("Choose a report with 1 to 16 distinct tasks.");
  }
  // Retain only the fields needed for review. Never use supplied score totals.
  const {mode, repeats, maxTokensPerTurn, temperature} = settings;
  return {depth, variant, model, label: label(data.label, 160) ? data.label : null, mode, repeats, maxTokensPerTurn, temperature,
    tasks: tasks.map(task => summarize(task, sizes[depth], repeats))};
}

function summarize(task, size, repeats) {
  if (!identifier(task?.id) || !label(task.title) || !label(task.protocolSha256) || !/^[0-9a-f]{64}$/.test(task.protocolSha256)) {
    throw new ReportError("Check the task names, IDs and protocol hashes in the report.");
  }
  const {id, title, protocolSha256, cases} = task;
  const total = size * repeats;
  if (!Array.isArray(cases) || cases.length !== total) {
    throw new ReportError(`Expected ${total} case results per task, including skipped cases.`);
  }
  const outcomes = new Map(), definitions = new Map(), pairs = new Map();
  const byCase = new Map();
  const scenarios = new Map(), categories = new Map(), issues = new Map(), counts = new Map();
  let passed = 0, correct = 0, incomplete = 0, timed = 0, elapsed = 0;
  function record(group, name, pass) {
    const score = group.get(name) ?? {passed: 0, total: 0};
    score.total++;
    if (pass) score.passed++;
    group.set(name, score);
  }
  for (const row of cases) {
    if (!identifier(row?.id) || !identifier(row.pairId) || !label(row.scenario)
      || !integer(row.repeat, 1, repeats) || !statuses.has(row.status)
      || typeof row.answerCorrect !== "boolean" || (row.status === "passed" && !row.answerCorrect)
      || (row.answerCorrect && !["passed", "invalid_output"].includes(row.status))
      || !(row.elapsedMs === null || Number.isFinite(row.elapsedMs) && row.elapsedMs >= 0 && row.elapsedMs <= Number.MAX_SAFE_INTEGER)
      || !(row.requests === null || integer(row.requests, 0))
      || ![undefined, "move", "hold"].includes(row.category)
      || !Array.isArray(row.flags) || row.flags.length > 32 || !row.flags.every(flag => label(flag))) {
      throw new ReportError("A case result is missing details or has conflicting scores.");
    }
    const key = row.id + "/" + row.repeat;
    const definition = JSON.stringify([row.pairId, row.scenario, row.category]);
    if (outcomes.has(key) || definitions.has(row.id) && definitions.get(row.id) !== definition) {
      throw new ReportError("A case is duplicated or changed between repeats.");
    }
    definitions.set(row.id, definition);
    const pass = row.status === "passed";
    outcomes.set(key, pass);
    const pairKey = row.pairId + "/" + row.repeat;
    const pair = pairs.get(pairKey) ?? {key: pairKey, repeat: row.repeat, sides: []};
    pair.sides.push({id: row.id, scenario: row.scenario, status: row.status, category: row.category,
      flags: [...new Set(row.flags)], answerCorrect: row.answerCorrect});
    pairs.set(pairKey, pair);
    if (!unscored.has(row.status)) record(byCase, row.id, pass);
    record(scenarios, row.scenario, pass);
    if (row.category) record(categories, row.category, pass);
    if (pass) passed++;
    if (row.answerCorrect) correct++;
    counts.set(row.status, (counts.get(row.status) ?? 0) + 1);
    for (const flag of new Set(row.flags)) issues.set(flag, (issues.get(flag) ?? 0) + 1);
    if (issues.size > 128) throw new ReportError("A task has too many distinct issue flags to display.");
    if (unscored.has(row.status)) incomplete++;
    else if (row.elapsedMs !== null) {
      elapsed += row.elapsedMs;
      timed++;
    }
  }
  if (definitions.size !== size || [...pairs.values()].some(pair => pair.sides.length !== 2)) {
    throw new ReportError("Each repeat needs the same cases with two results per pair.");
  }
  const missedPairs = [...pairs.values()].filter(pair => pair.sides.some(side => side.status !== "passed"));
  const complete = [...byCase.values()].filter(score => score.total === repeats);
  const consistency = repeats > 1 ? {
    always: complete.filter(score => score.passed === repeats).length,
    mixed: complete.filter(score => score.passed > 0 && score.passed < repeats).length,
    never: complete.filter(score => score.passed === 0).length,
    incomplete: size - complete.length,
  } : null;
  const promptSha256 = typeof task.promptSha256 === "string" && /^[a-f0-9]{64}$/.test(task.promptSha256) ? task.promptSha256 : undefined;
  return {id, title, protocolSha256, promptSha256, outcomes, definitions, passed, correct, total, incomplete,
    pairsPassed: pairs.size - missedPairs.length, missedPairs, consistency,
    scenarios, categories, issues, counts, timed, meanMs: timed ? elapsed / timed : null};
}

export function compareReports(a, b) {
  const ids = new Set([...a.tasks, ...b.tasks].map(task => task.id));
  return Array.from(ids, id => {
    const left = a.tasks.find(task => task.id === id);
    const right = b.tasks.find(task => task.id === id);
    const title = (left ?? right).title;
    if (!left || !right) return {id, title, reason: `Only in report ${left ? "A" : "B"}`};
    if (left.incomplete || right.incomplete) return {id, title, reason: "Incomplete task"};
    if (["depth", "variant", "mode", "repeats", "maxTokensPerTurn", "temperature"].some(key => a[key] !== b[key])
      || left.protocolSha256 !== right.protocolSha256) {
      return {id, title, reason: "Different protocol or settings"};
    }
    for (const [key, definition] of left.definitions) {
      if (right.definitions.get(key) !== definition) return {id, title, reason: "Different cases"};
    }
    // Validation guarantees each case is present once for each repeat.
    let aWins = 0, bWins = 0, ties = 0;
    for (const [key, pass] of left.outcomes) {
      if (pass === right.outcomes.get(key)) ties++;
      else if (pass) aWins++;
      else bWins++;
    }
    return {id, title, aWins, bWins, ties};
  });
}
