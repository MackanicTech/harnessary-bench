// Public comparison policy used by the hosted service and offline consumers.
// Query builders return parameterized SQL only. They never connect to a database.
import { createHash } from 'node:crypto';
import { canonicalJSON, hardwareMatch, executionKinds } from './core.mjs';
export class ComparisonQueryError extends Error {
}
export const comparisonPolicyVersion = '1';
const digest = (value) => createHash('sha256').update(canonicalJSON(value)).digest('hex');
const fail = (s) => { throw new ComparisonQueryError(s); };
const idOk = (s) => /^[a-f0-9]{64}$/.test(s);
export function parseLeaderboard(p) {
    const allowed = new Set(["protocolId", "metric", "direction", "execution", "origin", "limit", "cursor"]);
    for (const k of p.keys())
        if (!allowed.has(k) || p.getAll(k).length !== 1)
            fail("Unknown or duplicate parameter: " + k);
    const get = (k, max) => { const s = p.get(k)?.trim() || null; if (s && (s.length > max || s.includes("\u0000")))
        fail("Invalid " + k); return s; };
    const protocolId = get("protocolId", 64);
    if (!protocolId || !idOk(protocolId))
        return fail("Exact protocol ID required");
    let raw;
    try {
        raw = JSON.parse(get("metric", 3500) ?? "null");
    }
    catch {
        return fail("Invalid metric identity");
    }
    if (!Array.isArray(raw) || raw.length !== 4 || !raw.slice(0, 3).every(v => typeof v === "string" && v.trim() && v.length <= 500 && !v.includes("\u0000")) || raw[3] !== null && (!Number.isInteger(raw[3]) || raw[3] < 1 || raw[3] > 2147483647))
        return fail("Exact metric identity required");
    const metric = raw, direction = get("direction", 3);
    if (direction !== "max" && direction !== "min")
        return fail("Explicit max/min direction required");
    const execution = get("execution", 40), origin = get("origin", 40);
    if (execution && !executionKinds.includes(execution))
        fail("Invalid execution category");
    if (origin && !["manual", "runner", "external"].includes(origin))
        fail("Invalid source kind");
    const n = get("limit", 3), limit = n ? Number(n) : 50;
    if (n && !/^\d+$/.test(n) || !Number.isSafeInteger(limit) || limit < 1 || limit > 100)
        fail("Invalid page limit");
    const selection = { protocolId, metric, direction, execution, origin, limit }, scope = digest(selection);
    const cursor = get("cursor", 1024);
    let after = null;
    if (cursor) {
        try {
            const x = JSON.parse(Buffer.from(cursor, "base64url").toString("utf8"));
            if (x.v !== 1 || x.scope !== scope || !Number.isFinite(x.value) || typeof x.id !== "string" || (!idOk(x.id) && !/^demo-[1-3]$/.test(x.id)))
                return fail("Invalid or mismatched cursor");
            after = { value: x.value, id: x.id };
        }
        catch {
            return fail("Invalid or mismatched cursor");
        }
    }
    return { selection, scope, after };
}
const exactId = (x) => /^[a-f0-9]{64}$/.test(x);
const idOf = (m) => [m.id, m.unit, m.method, m.sampleSize];
const normalize = (s) => s.trim().toLowerCase().replace(/\s+/g, " ");
const positive = (x, max = 2147483647) => typeof x === "number" && Number.isSafeInteger(x) && x >= 1 && x <= max;
function parseIdentity(value) {
    if (!value || value.length > 3500)
        return fail("Select a complete metric identity");
    let x;
    try {
        x = JSON.parse(value);
    }
    catch {
        return fail("Invalid metric identity");
    }
    if (!Array.isArray(x) || x.length !== 4 || !x.slice(0, 3).every(v => typeof v === "string" && v.trim() && v.length <= 500 && !v.includes("\u0000")) || x[3] !== null && !positive(x[3]))
        return fail("Invalid metric identity");
    return x;
}
export function parseFrontier(p) {
    const allowed = ["protocolId", "quality", "resource", "qualityDirection", "resourceDirection", "execution", "gpu", "gpuCount", "ramMiB", "vramMiB", "machineMode", "limit", "cursor"];
    for (const key of p.keys())
        if (!allowed.includes(key) || p.getAll(key).length !== 1)
            fail("Unknown or duplicate frontier parameter: " + key);
    const get = (k, max = 160) => { const v = p.get(k)?.trim() || null; if (v && (v.length > max || v.includes("\u0000")))
        fail("Invalid " + k); return v; };
    const number = (k, max = 2147483647) => { const v = get(k, 16); if (v === null)
        return null; if (!/^\d+$/.test(v) || !positive(Number(v), max))
        fail("Invalid " + k); return Number(v); };
    const protocolId = get("protocolId", 64);
    if (!protocolId || !exactId(protocolId))
        return fail("Exact protocol ID required");
    const quality = parseIdentity(get("quality", 3500)), resource = parseIdentity(get("resource", 3500));
    if (quality[0] === resource[0])
        fail("Select distinct objective and trade-off metrics");
    const qd = get("qualityDirection", 3), rd = get("resourceDirection", 3);
    if (qd !== "max" && qd !== "min" || rd !== "max" && rd !== "min")
        return fail("Explicit min/max direction required for both metrics");
    const execution = get("execution", 40);
    if (execution && !executionKinds.includes(execution))
        fail("Invalid execution category");
    const mode = get("machineMode", 12), gpu = get("gpu", 500), count = number("gpuCount", 64), ramMiB = number("ramMiB", 1e9), vramMiB = number("vramMiB", 1e9);
    let machine = null;
    if (mode || gpu || count !== null || ramMiB !== null || vramMiB !== null) {
        if ((mode !== "inventory" && mode !== "capacity") || !gpu || count === null || ramMiB === null || vramMiB === null)
            return fail("Complete single-host GPU inventory and explicit matching mode required");
        machine = { mode, gpu, count, ramMiB, vramMiB };
    }
    const selection = { protocolId, quality, resource, qualityDirection: qd, resourceDirection: rd, execution, machine, limit: number("limit", 100) ?? 50 };
    const scope = digest(selection), raw = get("cursor", 1024);
    let after = null;
    if (raw) {
        try {
            const x = JSON.parse(Buffer.from(raw, "base64url").toString("utf8"));
            if (!x || x.v !== 1 || x.scope !== scope || !Number.isFinite(x.rr) || !Number.isFinite(x.rq) || typeof x.id !== "string" || (!exactId(x.id) && !/^demo-[1-3]$/.test(x.id)))
                return fail("Invalid or mismatched cursor");
            after = { rr: x.rr, rq: x.rq, id: x.id };
        }
        catch {
            return fail("Invalid or mismatched cursor");
        }
    }
    return { selection, scope, after };
}
function frontierScope(r, s) {
    if (digest(r.run.benchmark) !== s.protocolId || s.execution && r.run.stack.execution !== s.execution)
        return false;
    if (s.machine) {
        const { mode, ...m } = s.machine, match = hardwareMatch(r.run.stack, m);
        if (mode === "inventory" ? match !== "inventory-match" : !["inventory-match", "memory-fit-unverified"].includes(match))
            return false;
    }
    return true;
}
const frontierComparator = (a, b) => a.rr - b.rr || b.rq - a.rq || a.id.localeCompare(b.id);
const afterCursor = (a, b) => a.rr > b.rr || a.rr === b.rr && (a.rq < b.rq || a.rq === b.rq && a.id > b.id);
function repeatSummary(run) {
    const {evidence,metrics} = run;
    if (!["repeat-v1","repeat-v2","repeat-v3"].includes(evidence?.format)) return null;
    const fields = ["score_range","time_range","pair_success","answer_accuracy","task_success","response_success","format_compliance","length_limit_rate","route_credit",
        "feasible_route","optimal_route","route_deadline_miss_rate","route_window_miss_rate","route_cutoff_miss_rate","route_budget_error_rate","route_capacity_error_rate","route_missing_stop_rate","route_total_error_rate","route_unusable_rate"];
    const summary = Object.fromEntries(metrics.filter(m=>fields.includes(m.id)).map(m=>[m.id,m.value]));
    if (evidence.format==="repeat-v1" && Object.hasOwn(summary,"pair_success")) {
        const rows = evidence.passes.flatMap(p=>p.rows);
        summary.length_limit_rate = 100*rows.filter(r=>r[1]==="length_limit").length/rows.length;
        summary.format_compliance = 100*rows.filter(r=>["passed","miss"].includes(r[1])).length/rows.length;
    }
    return summary;
}
export function rankLeaderboard(records, s, after = null) {
    const points = records.filter(r => digest(r.run.benchmark) === s.protocolId && (!s.execution || r.run.stack.execution === s.execution) && (!s.origin || r.run.source.kind === s.origin)).flatMap(r => {
        const m = r.run.metrics.find(m => JSON.stringify([m.id, m.unit, m.method, m.sampleSize]) === JSON.stringify(s.metric));
        return m && m.value !== null && Number.isFinite(m.value) ? [{ id: r.id, name: r.run.stack.name, execution: r.run.stack.execution, value: m.value, rank: 0, tied: 1, summary: repeatSummary(r.run), verification: r.verification, origin: r.run.source.kind, evidenceFormat: r.run.evidence?.format ?? null }] : [];
    }).sort((a, b) => (s.direction === "max" ? b.value - a.value : a.value - b.value) || a.id.localeCompare(b.id));
    const eligibleCount = points.length;
    const counts = new Map();
    for (const p of points) counts.set(p.value,(counts.get(p.value)??0)+1);
    for (const p of points) p.tied=counts.get(p.value);
    points.forEach((x, i) => x.rank = i > 0 && points[i - 1].value === x.value ? points[i - 1].rank : i + 1);
    const rows = points.filter(x => !after || (s.direction === "max" ? x.value < after.value : x.value > after.value) || x.value === after.value && x.id > after.id).slice(0, s.limit + 1);
    return { eligibleCount, rows };
}
export function buildLeaderboardQuery(s, after = null) {
    const params = [s.protocolId, ...s.metric], where = ["r.protocol_id=$1", "m.metric_id=$2", "m.unit=$3", "m.method=$4", "m.sample_size IS NOT DISTINCT FROM $5::integer", "m.value IS NOT NULL", "m.value NOT IN ('NaN'::float8,'Infinity'::float8,'-Infinity'::float8)"];
    const bind = (v) => { params.push(v); return "$" + params.length; };
    if (s.execution)
        where.push("st.manifest->>'execution'=" + bind(s.execution));
    if (s.origin)
        where.push("r.source->>'kind'=" + bind(s.origin));
    const order = s.direction === "max" ? "DESC" : "ASC", op = s.direction === "max" ? "<" : ">";
    let pageWhere = "";
    if (after) {
        const v = bind(after.value), id = bind(after.id);
        pageWhere = " WHERE (value" + op + v + "::float8 OR (value=" + v + "::float8 AND id>" + id + "))";
    }
    const limit = bind(s.limit + 1);
    const sql = `WITH ranked AS MATERIALIZED (
   SELECT r.id,st.manifest->>'name' AS name,st.manifest->>'execution' AS execution,m.value,r.verification,r.source->>'kind' AS origin,r.evidence->>'format' AS "evidenceFormat",rank() OVER (ORDER BY m.value ${order})::int AS rank,
          count(*) OVER (PARTITION BY m.value)::int AS tied
   FROM runs r JOIN stacks st ON st.id=r.stack_id JOIN run_metrics m ON m.run_id=r.id
   WHERE ${where.join(" AND ")}
  ), selected AS MATERIALIZED (SELECT * FROM ranked${pageWhere} ORDER BY value ${order},id LIMIT ${limit}),
  page AS (
    SELECT s.*,CASE WHEN s."evidenceFormat" IN ('repeat-v1','repeat-v2','repeat-v3') THEN
      (SELECT jsonb_object_agg(m.metric_id,m.value) FROM run_metrics m
       WHERE m.run_id=s.id AND m.metric_id IN ('score_range','time_range','pair_success','answer_accuracy',
         'task_success','response_success','format_compliance','length_limit_rate','route_credit',
         'feasible_route','optimal_route','route_deadline_miss_rate','route_window_miss_rate','route_cutoff_miss_rate','route_budget_error_rate','route_capacity_error_rate','route_missing_stop_rate','route_total_error_rate','route_unusable_rate'))
      || CASE WHEN s."evidenceFormat"='repeat-v1' AND EXISTS
        (SELECT 1 FROM run_metrics m WHERE m.run_id=s.id AND m.metric_id='pair_success')
      THEN (SELECT jsonb_build_object(
         'length_limit_rate',100.0*count(*) FILTER (WHERE item->>1='length_limit')/nullif(count(*),0),
         'format_compliance',100.0*count(*) FILTER (WHERE item->>1 IN ('passed','miss'))/nullif(count(*),0))
        FROM runs r CROSS JOIN LATERAL jsonb_array_elements(r.evidence->'passes') pass
          CROSS JOIN LATERAL jsonb_array_elements(pass->'rows') item WHERE r.id=s.id)
      ELSE '{}'::jsonb END END AS summary
    FROM selected s
  )
  SELECT (SELECT count(*)::int FROM ranked) AS eligible,coalesce((SELECT jsonb_agg(to_jsonb(page) ORDER BY value ${order},id) FROM page),'[]'::jsonb) AS records`;
    return { text: sql, values: params };
}
export function rankFrontier(records, s, after = null) {
    const eligible = records.filter(r => frontierScope(r, s)).flatMap(r => {
        const q = r.run.metrics.find(m => JSON.stringify(idOf(m)) === JSON.stringify(s.quality)), c = r.run.metrics.find(m => JSON.stringify(idOf(m)) === JSON.stringify(s.resource));
        return q && c && q.value !== null && c.value !== null && Number.isFinite(q.value) && Number.isFinite(c.value) ? [{ id: r.id, name: r.run.stack.name, execution: r.run.stack.execution, quality: q.value, resource: c.value, verification: r.verification, rq: s.qualityDirection === "max" ? q.value : -q.value, rr: s.resourceDirection === "min" ? c.value : -c.value }] : [];
    });
    const front = eligible.filter(a => !eligible.some(b => b.rq >= a.rq && b.rr <= a.rr && (b.rq > a.rq || b.rr < a.rr))).sort(frontierComparator);
    const eligibleCount = eligible.length, nondominatedCount = front.length, rows = front.filter(r => !after || afterCursor(r, after)).slice(0, s.limit + 1);
    return { eligibleCount, nondominatedCount, rows };
}
export function buildFrontierQuery(s, after = null) {
    const values = [], where = [];
    const bind = (v) => { values.push(v); return "$" + values.length; };
    where.push("r.protocol_id=" + bind(s.protocolId));
    const metric = (alias, m) => [alias + ".metric_id=" + bind(m[0]), alias + ".unit=" + bind(m[1]), alias + ".method=" + bind(m[2]), alias + ".sample_size IS NOT DISTINCT FROM " + bind(m[3]) + "::integer", alias + ".value IS NOT NULL", alias + ".value NOT IN ('NaN'::float8,'Infinity'::float8,'-Infinity'::float8)"].join(" AND ");
    const qMatch = metric("q", s.quality), cMatch = metric("c", s.resource);
    if (s.execution)
        where.push("st.manifest->>'execution'=" + bind(s.execution));
    if (s.machine) {
        const m = s.machine, op = m.mode === "inventory" ? "=" : "<=";
        const h = ["(h->>'ramMiB')::bigint" + op + bind(m.ramMiB), "jsonb_array_length(h->'gpus')=1"];
        const g = ["(g->>'count')::bigint=" + bind(m.count), "(g->>'vramMiB')::bigint" + op + bind(m.vramMiB)];
        if (m.mode === "inventory")
            g.push("lower(regexp_replace(trim(g->>'name'),'[[:space:]]+',' ','g'))=" + bind(normalize(m.gpu)));
        h.push("EXISTS (SELECT 1 FROM jsonb_array_elements(h->'gpus') g WHERE " + g.join(" AND ") + ")");
        where.push("st.manifest->>'execution' IN ('fully-local','local-inference')", "jsonb_array_length(st.manifest->'hosts')=1", "EXISTS (SELECT 1 FROM jsonb_array_elements(st.manifest->'hosts') h WHERE " + h.join(" AND ") + ")");
    }
    const qr = s.qualityDirection === "max" ? "q.value" : "-q.value", rr = s.resourceDirection === "min" ? "c.value" : "-c.value";
    let pageWhere = "";
    if (after) {
        const a = bind(after.rr), b = bind(after.rq), id = bind(after.id);
        pageWhere = " WHERE (rr>" + a + "::float8 OR (rr=" + a + "::float8 AND (rq<" + b + "::float8 OR (rq=" + b + "::float8 AND id>" + id + "))))";
    }
    const limit = bind(s.limit + 1);
    // Group identical resource values, then compare against the running best
    // quality of all strictly better resource groups. Keep all exact ties.
    const sql = `WITH eligible AS MATERIALIZED (
    SELECT r.id,st.manifest->>'name' AS name,st.manifest->>'execution' AS execution,q.value AS quality,c.value AS resource,r.verification,${qr} AS rq,${rr} AS rr
    FROM runs r JOIN stacks st ON st.id=r.stack_id
    JOIN run_metrics q ON q.run_id=r.id AND ${qMatch}
    JOIN run_metrics c ON c.run_id=r.id AND ${cMatch}
    WHERE ${where.join(" AND ")}
   ), resource_groups AS (
    SELECT rr,max(rq) AS best FROM eligible GROUP BY rr
   ), ranked AS (
    SELECT rr,best,max(best) OVER (ORDER BY rr ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS previous_best FROM resource_groups
   ), frontier AS MATERIALIZED (
    SELECT e.* FROM eligible e JOIN ranked g ON g.rr=e.rr
    WHERE e.rq=g.best AND (g.previous_best IS NULL OR e.rq>g.previous_best)
   ), page AS (
    SELECT * FROM frontier${pageWhere} ORDER BY rr,rq DESC,id LIMIT ${limit}
   )
   SELECT (SELECT count(*)::int FROM eligible) AS eligible,(SELECT count(*)::int FROM frontier) AS nondominated,
   coalesce((SELECT jsonb_agg(to_jsonb(page) ORDER BY rr,rq DESC,id) FROM page),'[]'::jsonb) AS records`;
    return { text: sql, values };
}
