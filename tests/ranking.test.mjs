import test from "node:test";
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {demoRuns, canonicalJSON} from "../lib/core.mjs";
import {parseLeaderboard, parseFrontier, rankLeaderboard, rankFrontier, buildLeaderboardQuery, buildFrontierQuery} from "../lib/ranking.mjs";

const hash = value => createHash("sha256").update(canonicalJSON(value)).digest("hex");
const metric = ["task_success", "%", "fixture calculation", 20];
const resource = ["completion_time", "s", "fixture calculation", 20];
function record(id, quality, cost) {
  const run = structuredClone(demoRuns()[0].run);
  run.source = {kind: "runner", reference: "Illustrative ranking fixture"};
  run.metrics = [{id: metric[0], unit: metric[1], method: metric[2], sampleSize: metric[3], value: quality}, {id: resource[0], unit: resource[1], method: resource[2], sampleSize: resource[3], value: cost}];
  return {id: id.toString(16).padStart(64, "0"), verification: "reported", run};
}
const records = [record(1, 90, 10), record(2, 90, 10), record(3, 80, 5), record(4, 70, 20)];
function leaderboardParams(extra = {}) { return new URLSearchParams({protocolId: hash(records[0].run.benchmark), metric: JSON.stringify(metric), direction: "max", ...extra}); }
function frontierParams(extra = {}) { return new URLSearchParams({protocolId: hash(records[0].run.benchmark), quality: JSON.stringify(metric), resource: JSON.stringify(resource), qualityDirection: "max", resourceDirection: "min", ...extra}); }

test("ranking uses full metric/protocol identity, competition ranks and deterministic ties", () => {
  const differentProtocol = record(5, 100, 1); differentProtocol.run.benchmark.version = "other";
  const differentMethod = record(6, 100, 1); differentMethod.run.metrics[0].method = "different scoring";
  const missing = record(7, null, 1);
  const {selection} = parseLeaderboard(leaderboardParams());
  const result = rankLeaderboard([...records, differentProtocol, differentMethod, missing], selection);
  assert.equal(result.eligibleCount, 4);
  assert.deepEqual(result.rows.map(r=>r.tied),[2,2,1,1]);
  assert.equal(rankLeaderboard(records,selection,{value:90,id:records[0].id}).rows[0].tied,2);
  assert.deepEqual(result.rows.map(row => [row.id, row.rank]), [[records[0].id, 1], [records[1].id, 1], [records[2].id, 3], [records[3].id, 4]]);
  assert.deepEqual(rankLeaderboard(records, selection, {value: 90, id: records[0].id}).rows.map(row => row.rank), [1, 3, 4]);
  assert.deepEqual(rankLeaderboard(records, parseLeaderboard(leaderboardParams({direction: "min"})).selection).rows.map(row => row.value), [70, 80, 90, 90]);
});

test("frontier retains exact ties and excludes dominated records for either direction", () => {
  let result = rankFrontier(records, parseFrontier(frontierParams()).selection);
  assert.equal(result.eligibleCount, 4); assert.equal(result.nondominatedCount, 3);
  assert.deepEqual(result.rows.map(row => row.id), [records[2].id, records[0].id, records[1].id]);
  result = rankFrontier(records, parseFrontier(frontierParams({qualityDirection: "min", resourceDirection: "max"})).selection);
  assert.deepEqual(result.rows.map(row => row.id), [records[3].id]);
});

test("query parser rejects incomplete identities and mismatched cursor scopes", () => {
  assert.throws(() => parseLeaderboard(leaderboardParams({metric: '["task_success"]'})), /identity/);
  assert.throws(() => parseFrontier(frontierParams({resource: JSON.stringify(metric)})), /distinct/);
  const {scope} = parseLeaderboard(leaderboardParams());
  const cursor = Buffer.from(JSON.stringify({v: 1, scope, value: 90, id: records[0].id})).toString("base64url");
  assert.equal(parseLeaderboard(leaderboardParams({cursor})).after.id, records[0].id);
  assert.throws(() => parseLeaderboard(leaderboardParams({cursor, direction: "min"})), /mismatched/);
  assert.throws(() => parseLeaderboard(leaderboardParams({origin: "synthetic"})), /source/);
});

test("hosted query builders bind untrusted values and encode shared tie/frontier policy", () => {
  const injection = "'; DROP TABLE runs; --", hostileMetric = [...metric]; hostileMetric[2] = injection;
  const {selection} = parseLeaderboard(leaderboardParams({metric: JSON.stringify(hostileMetric), limit: "10"}));
  const query = buildLeaderboardQuery(selection);
  assert.equal(query.text.includes(injection), false); assert.ok(query.values.includes(injection));
  assert.match(query.text, /rank\(\) OVER \(ORDER BY m\.value DESC\)/);
  assert.match(query.text, /sample_size IS NOT DISTINCT FROM/);
  assert.equal(query.values.at(-1), 11);
  const f = buildFrontierQuery(parseFrontier(frontierParams()).selection);
  assert.match(f.text, /e\.rq=g\.best AND \(g\.previous_best IS NULL OR e\.rq>g\.previous_best\)/);
  assert.match(f.text, /ORDER BY rr,rq DESC,id/);
});
