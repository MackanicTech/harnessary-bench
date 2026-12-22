import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";

const read = path => readFileSync(new URL("../" + path, import.meta.url), "utf8");
const rows = JSON.parse(read("docs/ranked-v4-rtx-5090.json"));
const panel = JSON.parse(read("registry/ranked-panel-v4-pilot-r4.json"));
const readme = read("README.md");
const report = read("docs/ranked-v4-standings.md");

function time(seconds) {
  const total = Math.round(seconds);
  const two = n => String(n).padStart(2, "0");
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor(total / 60) % 60;
  return (hours ? hours + "h " + two(minutes) : minutes) + "m " + two(total % 60) + "s";
}

test("v4 standings match the published first passes and separate follow-ups", () => {
  assert.deepEqual(rows.map(r => [r.temperature, r.setup, r.pairs, r.correctCases]), [
    [0, "Glimmer 1.5", 52, 123], [0, "NemoChonk High", 36, 95], [0, "Qwen4", 6, 25],
    [1, "Glimmer 1.5", 57, 133],
    [1, "Glimmer 1.5 128K", 47, 123],
    [1, "NemoChonk Max", 42, 111],
    [1, "NemoChonk High", 37, 98],
  ]);
  assert.match(report, /131,072 tokens allocated/);
  assert.match(report, /top-p 0[.]95 and top-k 64/);
  for (const r of rows) {
    assert.equal(r.revision, panel.revision);
    assert.equal(r.caseCount, panel.full.cases);
    assert.equal(r.pairCount * 2, r.caseCount);
    const tasks = [r.coding, r.scheduling, r.evidence, r.inventory, r.dispatch];
    assert.ok(tasks.every(n => Number.isInteger(n) && n >= 0 && n <= 16));
    assert.equal(r.pairs, tasks.reduce((sum, n) => sum + n, 0));
    assert.equal(r.strictPercent, 100 * r.pairs / r.pairCount);
    assert.equal(r.outputTokensPerSecond, Number((r.outputTokens / r.requestSeconds).toFixed(1)));
    assert.equal(r.correctPairsPerMinute, Number((60 * r.pairs / r.clientSeconds).toFixed(2)));
    const setup = r.setup === "Glimmer 1.5" ? "Glimmer 1.5 32K" : r.setup;
    const temp = r.temperature === 0 ? "0" : "1.0";
    const score = [setup, r.pairs + "/80", r.strictPercent + "%", r.correctCases + "/160", time(r.clientSeconds)];
    const line = fields => "| " + fields.join(" | ") + " |";
    assert.ok(readme.includes(line(score)));
    assert.ok(report.includes(line([...score, r.outputTokensPerSecond, r.correctPairsPerMinute.toFixed(2)])));
    assert.ok(report.includes(line([setup, temp, ...tasks])));
    assert.ok(report.includes(line([setup, temp, r.cutoffs, r.invalid, r.wrongLookups,
      r.startupSeconds.toFixed(1), r.peakVramGiB.toFixed(2), r.peakRamGiB.toFixed(2)])));
  }
});
