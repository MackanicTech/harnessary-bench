import test from "node:test";
import assert from "node:assert/strict";
import {compareReports, parseReport, readReport, ReportError} from "../lib/challenges-v3/read-report.mjs";

function fixture(repeats = 1, depth = "quick") {
  const size = {quick: 8, standard: 32, extended: 96}[depth];
  const cases = Array.from({length: repeats * size}, (_, n) => {
    const i = n % size;
    return {
      id: "case-" + i, pairId: "pair-" + Math.floor(i / 2), repeat: 1 + Math.floor(n / size),
      scenario: i < 4 ? "Changed date" : "Changed room", category: i % 2 ? "move" : "hold",
      status: "passed", answerCorrect: true, elapsedMs: 120, requests: 1, flags: [],
    };
  });
  return {
    format: "harnessary-local-challenge-v3", version: 3, model: "A", depth, variant: "reference",
    settings: {mode: "loopback", repeats, temperature: 0, maxTokensPerTurn: 4096},
    tasks: [{id: "reschedule", title: "Booking", protocolSha256: "a".repeat(64), cases}],
  };
}
const parse = data => parseReport(JSON.stringify(data));
const miss = {status: "miss", answerCorrect: false};

test("scores, pairs and timing derive from case rows in each repeat", async () => {
  const data = fixture(2);
  const [task] = data.tasks;
  task.summary = {strictPasses: 16};
  Object.assign(task.cases[0], {status: "invalid_output", flags: ["markdown_fence"], elapsedMs: 280});
  Object.assign(task.cases[9], miss, {flags: ["wrong_tool", "wrong_tool"]});
  const [result] = (await readReport(new Blob([JSON.stringify(data)]))).tasks;
  assert.equal(result.passed, 14);
  assert.equal(result.correct, 15);
  assert.equal(result.total, 16);
  assert.equal(result.meanMs, 130);
  assert.equal(result.pairsPassed, 6);
  assert.equal(result.issues.get("wrong_tool"), 1);
  assert.equal(result.issues.get("markdown_fence"), 1);
  assert.deepEqual(result.categories.get("move"), {passed: 7, total: 8});
  assert.deepEqual(result.categories.get("hold"), {passed: 7, total: 8});
  assert.deepEqual(result.scenarios.get("Changed date"), {passed: 6, total: 8});
});

test("offline saved answers have no measured time", () => {
  const data = fixture(1, "standard");
  data.model = null;
  data.settings = {mode: "offline", repeats: 1};
  for (const row of data.tasks[0].cases) Object.assign(row, {elapsedMs: null, requests: null});
  const [result] = parse(data).tasks;
  assert.equal(result.meanMs, null);
  assert.equal(result.total, 32);
  assert.equal(result.consistency, null);
  assert.deepEqual(result.missedPairs, []);
});

test("pair review keeps each repeat together and excludes unscored cases from consistency", () => {
  const data = fixture(2);
  const rows = data.tasks[0].cases;
  Object.assign(rows[0], {status: "invalid_output", flags: ["markdown_fence"]});
  Object.assign(rows[1], miss);
  Object.assign(rows[9], miss);
  Object.assign(rows[10], {status: "skipped", answerCorrect: false});
  rows.reverse();
  const [result] = parse(data).tasks;
  assert.deepEqual(result.consistency, {always: 5, mixed: 1, never: 1, incomplete: 1});
  assert.equal(result.missedPairs.length, 3);
  const pair = result.missedPairs.find(p => p.key === "pair-0/2");
  assert.equal(pair.repeat, 2);
  assert.deepEqual(pair.sides.map(s => [s.id, s.status]), [["case-1", "miss"], ["case-0", "passed"]]);
  const fenced = result.missedPairs.find(p => p.repeat === 1).sides.find(s => s.id === "case-0");
  assert.deepEqual(fenced, {id: "case-0", status: "invalid_output", scenario: "Changed date", category: "hold",
    flags: ["markdown_fence"], answerCorrect: true});
});

test("five extended tasks with per-turn usage fit the local import limit", async () => {
  const data = fixture(5, "extended");
  const [template] = data.tasks;
  data.tasks = ["reschedule", "inventory", "evidence", "dispatch", "coding"].map(id => {
    const task = structuredClone(template);
    task.id = id;
    for (const row of task.cases) {
      row.id = id + "-EXAMPLE-" + row.id;
      row.requests = id === "reschedule" ? 10 : 1;
      row.usage = Array.from({length: row.requests}, (_, i) => ({
        turn: i + 1, promptTokens: 100000, completionTokens: 32768, reasoningTokens: 23456,
      }));
    }
    return task;
  });
  const file = new Blob([JSON.stringify(data, null, 2)]);
  const result = await readReport(file);
  assert.equal(result.tasks.reduce((total, task) => total + task.total, 0), 2400);
});

test("matches by case ID and repeat regardless of file order", () => {
  const data = fixture(5, "extended");
  Object.assign(data.tasks[0].cases[0], miss);
  const a = parse(data);
  data.model = "B";
  Object.assign(data.tasks[0].cases[0], {status: "passed", answerCorrect: true});
  Object.assign(data.tasks[0].cases[96], miss);
  Object.assign(data.tasks[0].cases[97], miss);
  data.tasks[0].cases.reverse();
  assert.deepEqual(compareReports(a, parse(data)), [
    {id: "reschedule", title: "Booking", aWins: 2, bWins: 1, ties: 477},
  ]);
});

test("unscored cases block just the affected task", () => {
  const data = fixture();
  data.tasks.push({...structuredClone(data.tasks[0]), id: "other"});
  const a = parse(data);
  for (const status of ["api_error", "missing", "skipped", "interrupted"]) {
    Object.assign(data.tasks[0].cases[0], {status, answerCorrect: false});
    const b = parse(data);
    assert.equal(b.tasks[0].total, 8);
    assert.equal(b.tasks[0].incomplete, 1);
    const [blocked, complete] = compareReports(a, b);
    assert.match(blocked.reason, /Incomplete/);
    assert.equal(complete.ties, 8);
  }
});

test("protocol, settings, selection and task mismatches prevent comparison", () => {
  const a = parse(fixture());
  for (const change of [
    d => d.tasks[0].protocolSha256 = "b".repeat(64),
    d => d.settings.maxTokensPerTurn = 512,
    d => d.settings.mode = "offline",
    d => d.variant = "cbabab12",
    d => d.tasks[0].cases[0].id = "case-extra",
    d => d.tasks[0].id = "other",
  ]) {
    const data = fixture();
    change(data);
    for (const result of compareReports(a, parse(data))) assert.ok(result.reason);
  }
  assert.ok(compareReports(a, parse(fixture(2)))[0].reason);
});

test("malformed, truncated or ambiguous reports fail with readable errors", async () => {
  await assert.rejects(readReport({size: 5_000_000}), /4 MB/);
  for (const text of ["", "null", "[]", "{}", "not JSON"]) assert.throws(() => parseReport(text), ReportError);
  for (const change of [
    d => d.version = 2,
    d => d.depth = "__proto__",
    d => d.settings.repeats = 6,
    d => d.tasks.push(d.tasks[0]),
    d => d.tasks[0].cases.pop(),
    d => d.tasks[0].cases[0] = null,
    d => d.tasks[0].cases[0].repeat = 2,
    d => d.tasks[0].cases[0].id = "case-1",
    d => d.tasks[0].cases[0].pairId = "pair-1",
    d => d.tasks[0].cases[0].status = "unknown",
    d => d.tasks[0].cases[0].answerCorrect = false,
    d => d.tasks[0].cases[0].flags = [null],
    d => d.tasks[0].cases[0].elapsedMs = -1,
  ]) {
    const data = fixture(2);
    change(data);
    assert.throws(() => parse(data), ReportError);
  }
});
