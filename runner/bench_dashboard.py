"""Private, loopback-only dashboard for the same durable state as the CLI.

No remote assets, accounts, analytics, write endpoints, or evidence downloads.
The narrowly filtered API deliberately excludes stack settings, prompts,
responses, endpoint URLs, credentials, local file paths, and raw adapter logs.
"""
from __future__ import annotations

import importlib
import json
import math
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import secrets
import sys
from urllib.parse import parse_qs, urlsplit
import webbrowser

try:
    from . import bench_monitor as monitor
except ImportError:
    import bench_monitor as monitor


def _runtime():
    return importlib.import_module((__package__ + "." if __package__ else "") + "bench_runtime")


_TEXT_FIELDS = {"format", "runId", "state", "startedAt", "updatedAt", "currentCellId", "cellId", "benchmarkId", "recipeId", "phase", "name", "sampledAt", "source", "unit", "id", "protocolSha256", "recipeSha256", "stage", "basis", "type", "time", "reason", "code", "severity", "summary", "action", "note"}
_NUMBER_FIELDS = {"seq", "elapsedSeconds", "activeSeconds", "pausedSeconds", "completed", "total", "blocked", "failed", "pending", "readySeconds", "readyCompletionSeconds", "allSelectedSeconds", "seconds", "totalSeconds", "knownSeconds", "lowerSeconds", "upperSeconds", "timeoutSeconds", "budgetSeconds", "utilizationPercent", "memoryUsedMiB", "memoryTotalMiB", "outputTokensPerSecond", "input", "output", "reasoning", "retries", "sampleSize", "value", "estimatedSeconds", "observedActiveSeconds", "budgetSeconds", "ratio", "blockedCells", "reasoningTokens", "outputTokens", "meanUtilizationPercent", "samples", "observedSpanSeconds"}
_BOOL_FIELDS = {"available", "complete", "ready", "stale"}
_OBJECT_FIELDS = {"progress", "remainingEstimate", "telemetry", "tokens", "estimate", "preflight", "details", "evidence"}
_ARRAY_FIELDS = {"cells", "gpus", "stages", "metrics", "findings", "measuredStages"}
_TEXT_ARRAY_FIELDS = {"warnings", "unknownIds", "blockedIds", "issues", "recipes", "benchmarkIds", "unknownStages"}


def public_snapshot(value, depth=0):
    """Allowlist the monitor contract rather than recursively exposing runtime state."""
    if not isinstance(value, dict) or depth > 8:
        return {}
    result = {}
    for key, item in value.items():
        if key in _TEXT_FIELDS and (item is None or isinstance(item, str)):
            result[key] = monitor._clean(item, 1000) if item is not None else None
        elif key in _NUMBER_FIELDS and (item is None or type(item) in (int, float) and math.isfinite(item)):
            result[key] = item
        elif key in _BOOL_FIELDS and type(item) is bool:
            result[key] = item
        elif key in _OBJECT_FIELDS and isinstance(item, dict):
            result[key] = public_snapshot(item, depth + 1)
        elif key in _ARRAY_FIELDS and isinstance(item, list):
            result[key] = [public_snapshot(row, depth + 1) for row in item[:512] if isinstance(row, dict)]
        elif key in _TEXT_ARRAY_FIELDS and isinstance(item, list):
            result[key] = [monitor._clean(row, 500) for row in item[:100] if isinstance(row, str)]
    if any(key in value for key in ("promptTokens", "completionTokens", "reasoningTokens")):
        result["tokens"] = public_snapshot(monitor._tokens(value), depth + 1)
    return result


HTML = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Harnessary Bench · Local monitor</title>
<style nonce="__NONCE__">
:root{color-scheme:dark;--bg:#0a1018;--panel:#121c27;--line:#273646;--muted:#a4b2c4;--ink:#eef4fb;--accent:#8ce2be;--warn:#ffce82;--bad:#ff9d9d;--blue:#88c4fa}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}header,main{max-width:1440px;margin:auto;padding:24px 32px}header{display:flex;align-items:center;justify-content:space-between;border-bottom:1px solid var(--line);gap:16px}.brand{font-size:26px;font-weight:760;letter-spacing:-1px}.brand span{color:var(--accent)}.eyebrow{font-size:12px;font-weight:650;letter-spacing:.1em;text-transform:uppercase;color:var(--muted)}.pill{padding:5px 11px;background:#22382f;color:var(--accent);border:1px solid #355347;border-radius:40px;font-size:12px}.muted{color:var(--muted)}h1{font-size:28px;letter-spacing:-.7px;margin:4px 0 12px}h2{font-size:17px;letter-spacing:-.2px;margin:0 0 16px}h3{font-size:14px;margin:0 0 8px}p{margin:6px 0 12px}.lead{display:flex;justify-content:space-between;align-items:end;gap:20px;margin:12px 0 24px}.summary{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}.card{min-width:0;background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:20px}.value{font-size:31px;letter-spacing:-1px;font-weight:650;line-height:1.3;margin:5px 0}.sub{font-size:12px;color:var(--muted)}progress{display:block;appearance:none;width:100%;height:6px;margin:14px 0 0;border:0;border-radius:5px;background:#253340}progress::-webkit-progress-bar{background:#253340;border-radius:5px}progress::-webkit-progress-value{background:var(--accent);border-radius:5px}.grid{display:grid;grid-template-columns:minmax(0,1.65fr) minmax(300px,1fr);gap:16px;margin-top:16px}.stack{display:grid;gap:16px}.wide{margin-top:16px}table{width:100%;border-collapse:collapse;text-align:left;font-size:13px}th{color:var(--muted);font-weight:500;padding:10px 12px;border-bottom:1px solid var(--line);white-space:nowrap}td{padding:11px 12px;border-bottom:1px solid #202d3b;vertical-align:top}td:first-child{font-weight:550}tr:last-child td{border-bottom:none}.scroll{overflow:auto}.state{font-size:12px;display:inline-block;padding:2px 8px;background:#243344;border-radius:4px;white-space:nowrap}.state.complete,.state.completed{color:var(--accent)}.state.running,.state.generating,.state.scoring{color:var(--blue)}.state.blocked,.state.paused,.state.stopped,.state.interrupted{color:var(--warn)}.state.failed,.state.timed-out{color:var(--bad)}.statline{display:flex;justify-content:space-between;gap:18px;margin:7px 0;font-size:13px}.big-current{font-size:21px;font-weight:600;margin:7px 0;overflow-wrap:anywhere}.notice{border-left:3px solid var(--warn);padding:8px 12px;background:#2a251e;font-size:13px;margin:12px 0}.notice.error{border-color:var(--bad);background:#2d2027}.chart-wrap{position:relative;height:176px;margin:8px 0}canvas{width:100%;height:100%;display:block}.chart-note{font-size:12px;color:var(--muted)}.legend{font-size:12px;color:var(--muted);display:flex;gap:20px}.legend span::before{content:"";display:inline-block;width:8px;height:8px;background:var(--accent);border-radius:50%;margin-right:6px}.legend span:last-child::before{background:var(--blue)}.finding{margin:12px 0;padding:0 0 12px;border-bottom:1px solid var(--line)}.finding:last-child{border:0;padding-bottom:0}.finding .summary{display:block;font-size:13px;font-weight:550}.finding p{font-size:12px;color:var(--muted);margin:5px 0 0}.finding.warning .summary{color:var(--warn)}.finding.info .summary{color:var(--muted)}.foot{font-size:12px;color:var(--muted);margin:20px 0 8px}.control-note{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;color:var(--accent);font-size:12px;background:#0a121b;padding:12px;border-radius:6px;white-space:pre-wrap;overflow-wrap:anywhere}select,button{font:inherit;border:1px solid #3d5269;color:var(--ink);background:#172537;border-radius:6px;padding:7px 10px;max-width:100%}button{cursor:pointer}button:hover,select:hover{border-color:var(--accent)}button:focus-visible,select:focus-visible{outline:2px solid var(--accent);outline-offset:3px}.compare-controls{display:flex;gap:12px;flex-wrap:wrap;margin:8px 0 16px}label{font-size:12px;color:var(--muted)}label select{display:block;margin-top:5px}#connection{font-size:12px;text-align:right}#events{list-style:none;padding:0;margin:0;max-height:260px;overflow:auto;font:12px/1.6 ui-monospace,SFMono-Regular,Consolas,monospace}#events li{padding:5px 0;border-bottom:1px solid #20303f;overflow-wrap:anywhere}#events time{color:var(--muted);margin-right:8px}.hidden{display:none!important}.empty{color:var(--muted);font-size:13px;padding:14px 0}.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0)}@media(max-width:1000px){.summary{grid-template-columns:repeat(2,minmax(0,1fr))}.grid{grid-template-columns:1fr}}@media(max-width:560px){header,main{padding:18px 16px}.lead{display:block}.summary{gap:10px}.card{padding:16px}.value{font-size:26px}.brand{font-size:23px}h1{font-size:24px}.pill{font-size:11px}#connection{margin-top:10px;text-align:left}th,td{padding:9px 8px}}
</style></head><body>
<header><div class="brand">harnessary<span>.</span> <span class="eyebrow">bench</span></div><span class="pill">LOCAL · NO UPLOADS</span></header>
<main><section class="lead"><div><div class="eyebrow">Execution monitor</div><h1>Your benchmark, in view.</h1><div class="muted" id="run-title">Connecting to local runner…</div></div><div id="connection" role="status" aria-live="polite">Waiting for first snapshot</div></section>
<div id="error" class="notice error hidden" role="alert"></div>
<section class="summary" aria-label="Run summary">
<div class="card"><div class="eyebrow">Completed benchmarks</div><div class="value" id="completed">—</div><div class="sub" id="coverage">Coverage is measured against every selected cell.</div><progress id="overall" value="0" max="100" aria-label="Completed benchmark cells"></progress></div>
<div class="card"><div class="eyebrow" id="eta-label">Ready work remaining</div><div class="value" id="eta">Unknown</div><div class="sub" id="eta-note">Successful completion estimate pending.</div></div>
<div class="card"><div class="eyebrow">Active execution</div><div class="value" id="active">—</div><div class="sub" id="paused">Paused time excluded from execution budgets.</div></div>
<div class="card"><div class="eyebrow">GPU memory</div><div class="value" id="vram">Unknown</div><div class="sub" id="gpu-name">Waiting for observed hardware telemetry.</div></div>
</section>
<section class="grid"><div class="card"><h2>Selected benchmarks</h2><div class="scroll"><table><thead><tr><th>Benchmark</th><th>Recipe</th><th>State</th><th>Progress / stage</th><th>Active time</th></tr></thead><tbody id="cells"></tbody></table></div><p class="foot">Completed, blocked, failed and pending cells remain in the denominator. A successful evaluator process is not a perfect benchmark score.</p></div>
<div class="stack"><div class="card"><div class="eyebrow">Current benchmark</div><div class="big-current" id="current">Waiting</div><div class="statline"><span class="muted">Stage</span><span id="phase">Unknown</span></div><div class="statline"><span class="muted">Completed samples / tasks</span><span id="samples">Unknown</span></div><div class="statline"><span class="muted">Input / output tokens</span><span id="tokens">Unknown</span></div><div class="statline"><span class="muted">Reasoning tokens</span><span id="reasoning">Unknown</span></div><div class="statline"><span class="muted">Evaluation throughput</span><span id="throughput">Unknown</span></div><div class="sub">Evaluation throughput is distinct from single-user answer latency.</div></div>
<div class="card"><h2>Observed GPU activity</h2><div class="legend"><span>Utilization</span><span>Memory used</span></div><div class="chart-wrap"><canvas id="gpu-chart" role="img" aria-label="Observed GPU utilization and memory used as percentages over this monitoring session"></canvas></div><p id="chart-description" class="chart-note">Unobserved measurements are shown as gaps.</p></div></div></section>
<section class="grid"><div class="card"><h2>Diagnostics</h2><div id="diagnostics" class="empty">Loading measured diagnostics…</div><p class="foot" id="stage-coverage">Engine internals remain unknown unless directly measured.</p></div><div class="card"><h2>Execution events</h2><ul id="events" aria-label="Recent execution events"></ul><div class="empty" id="events-empty">No recorded events yet.</div><p class="foot">Structured lifecycle events only. Raw prompts, responses and private logs are kept off this page.</p></div></section>
<section class="card wide"><h2>Local run history</h2><div class="scroll"><table><thead><tr><th>Run</th><th>State</th><th>Completed</th><th>Blocked / failed</th><th>Active time</th></tr></thead><tbody id="history"></tbody></table></div><p class="foot">Nearby runs on this machine. Different depths, recipes and selected work can have different durations.</p><h3>Compare reported metrics</h3><div class="compare-controls"><label>First run<select id="left" aria-label="First run for comparison"></select></label><label>Second run<select id="right" aria-label="Second run for comparison"></select></label></div><div id="comparison" class="empty">Two runs with matching protocol identities are needed for metric comparison.</div></section>
<section class="card wide"><h2>Control from any terminal</h2><p class="muted">This dashboard is read-only. Attach the terminal monitor to pause, resume, save and exit, or inspect private local logs.</p><div class="control-note">harnessary monitor
P pause · R resume · S save and exit · D diagnostics · Q detach</div><p class="foot">The runner continues independently when this page or the monitor closes. No account is required.</p></section>
<p class="foot">Harnessary Bench · Local observation · No remote assets, analytics, or automatic telemetry uploads</p>
</main>
<script nonce="__NONCE__">
'use strict';
const byId=id=>document.getElementById(id), n=v=>typeof v==='number'&&Number.isFinite(v), txt=(id,v)=>{byId(id).textContent=v;};
const fmt=v=>!n(v)?'Unknown':v<60?Math.round(v)+'s':v<3600?Math.floor(v/60)+'m '+Math.round(v%60)+'s':v<172800?Math.floor(v/3600)+'h '+Math.floor(v%3600/60)+'m':Math.floor(v/86400)+'d '+Math.floor(v%86400/3600)+'h';
const count=v=>n(v)?v.toLocaleString():'Unknown';
let snapshots=[], runs=[], lastEvent=0, eventRows=[], iterations=0;
function element(tag,text,cls){const x=document.createElement(tag);if(text!==undefined)x.textContent=String(text);if(cls)x.className=cls;return x;}
function stateCell(s){const td=element('td');const safe=String(s||'unknown');const badge=element('span',safe,'state');if(/^[a-z-]+$/.test(safe))badge.classList.add(safe);td.append(badge);return td;}
function update(snapshot){const p=snapshot.progress||{}, cells=snapshot.cells||[], eta=snapshot.remainingEstimate||{}, t=snapshot.telemetry||{}, gpu=(t.gpus||[])[0];
txt('run-title',(snapshot.runId||'Local run')+' · '+(snapshot.state||'unknown'));
txt('completed',(p.completed??0)+' / '+(p.total??cells.length));txt('coverage',(p.blocked??0)+' blocked · '+(p.failed??0)+' failed · '+(p.pending??0)+' pending');
byId('overall').value=p.total?100*(p.completed||0)/p.total:0;
const unknownReady=(eta.unknownIds||[]).length||('readyCompletionSeconds' in eta&&eta.readyCompletionSeconds===null);txt('eta-label',unknownReady?'Known ready work':'Ready work remaining');txt('eta',fmt(eta.readySeconds??eta.seconds)+(unknownReady?' + ?':''));txt('eta-note',p.blocked||unknownReady||!n(eta.allSelectedSeconds)?'Full selected suite completion: unknown.':'All selected work: '+fmt(eta.allSelectedSeconds));
txt('active',fmt(snapshot.activeSeconds));txt('paused','Paused '+fmt(snapshot.pausedSeconds)+' · elapsed '+fmt(snapshot.elapsedSeconds));
txt('vram',gpu&&n(gpu.memoryUsedMiB)&&n(gpu.memoryTotalMiB)?(gpu.memoryUsedMiB/1024).toFixed(1)+' / '+(gpu.memoryTotalMiB/1024).toFixed(1)+' GiB':'Unknown');
txt('gpu-name',gpu?(gpu.name||'GPU')+' · '+(n(gpu.utilizationPercent)?gpu.utilizationPercent.toFixed(0)+'% utilization':'utilization unknown')+(t.stale?' · last observation':''):'GPU telemetry unavailable');
byId('cells').replaceChildren();for(const c of cells){const row=element('tr'), cp=c.progress||{};row.append(element('td',c.benchmarkId||c.cellId),element('td',c.recipeId||'—'),stateCell(c.state),element('td',n(cp.completed)&&n(cp.total)?cp.completed+' / '+cp.total+(cp.phase?' · '+cp.phase:''):cp.phase||'—'),element('td',fmt(c.activeSeconds)));byId('cells').append(row);}
const current=cells.find(c=>c.cellId===snapshot.currentCellId), cp=current?.progress||{}, tokens=cp.tokens||{};txt('current',current?.benchmarkId||'No active benchmark');txt('phase',cp.phase||current?.state||'—');txt('samples',n(cp.completed)&&n(cp.total)?cp.completed+' / '+cp.total:'Unknown');txt('tokens',count(tokens.input)+' / '+count(tokens.output));txt('reasoning',count(tokens.reasoning));txt('throughput',n(cp.outputTokensPerSecond)?cp.outputTokensPerSecond.toFixed(1)+' tok/s':'Unknown');
const stamp=t.sampledAt||snapshot.updatedAt;if(snapshots.at(-1)?.stamp!==stamp){snapshots.push({stamp,time:Date.now(),util:gpu?.utilizationPercent??null,mem:gpu&&n(gpu.memoryUsedMiB)&&n(gpu.memoryTotalMiB)&&gpu.memoryTotalMiB>0?gpu.memoryUsedMiB/gpu.memoryTotalMiB*100:null});snapshots=snapshots.slice(-180);}
draw();txt('connection','Live · updated '+new Date().toLocaleTimeString());}
function draw(){const canvas=byId('gpu-chart'),rect=canvas.getBoundingClientRect(),scale=window.devicePixelRatio||1;canvas.width=rect.width*scale;canvas.height=rect.height*scale;const c=canvas.getContext('2d');c.scale(scale,scale);const w=rect.width,h=rect.height,pad=27;c.clearRect(0,0,w,h);c.font='11px system-ui';c.fillStyle='#a4b2c4';c.strokeStyle='#263644';for(const y of [0,50,100]){let yy=h-pad-y/100*(h-2*pad);c.beginPath();c.moveTo(pad,yy);c.lineTo(w-8,yy);c.stroke();c.fillText(y+'%',0,yy-4);}
if(!snapshots.some(s=>n(s.util)||n(s.mem))){c.fillText('No GPU measurements available',pad+15,h/2);txt('chart-description','GPU utilization and memory remain unknown. No engine-level timing is inferred.');return;}
for(const [key,color] of [['util','#8ce2be'],['mem','#88c4fa']]){c.strokeStyle=color;c.lineWidth=2;c.beginPath();let active=false;snapshots.forEach((v,i)=>{if(!n(v[key])){active=false;return;}const x=pad+i/Math.max(1,snapshots.length-1)*(w-pad-8),y=h-pad-Math.max(0,Math.min(100,v[key]))/100*(h-2*pad);if(active)c.lineTo(x,y);else c.moveTo(x,y);active=true;});c.stroke();}
txt('chart-description',snapshots.length+' local observations · gaps mean unavailable data. GPU use alone does not identify a bottleneck.');}
function diagnostics(report){const box=byId('diagnostics');box.className='';box.replaceChildren();for(const f of report.findings||[]){const node=element('div',undefined,'finding '+(f.severity||'info'));node.append(element('div',f.summary,'summary'));if(f.action)node.append(element('p',f.action));box.append(node);}const stages=(report.measuredStages||[]).map(s=>s.stage+' '+fmt(s.seconds));txt('stage-coverage','Measured stages: '+(stages.join(', ')||'none')+'. Unknown stages: '+(report.unknownStages||[]).join(', ')+'. Stage times may overlap.');}
function events(rows){for(const row of rows){if(n(row.seq)&&row.seq<=lastEvent)continue;eventRows.push(row);if(n(row.seq))lastEvent=Math.max(lastEvent,row.seq);}eventRows=eventRows.slice(-80);byId('events').replaceChildren();for(const row of eventRows.slice().reverse()){const li=element('li');li.append(element('time',row.time?new Date(row.time).toLocaleTimeString():'—'),element('span',(row.type||'event')+(row.cellId?' · '+row.cellId:'')));byId('events').append(li);}byId('events-empty').classList.toggle('hidden',eventRows.length>0);}
function history(rows){runs=rows;byId('history').replaceChildren();for(const r of rows){const p=r.progress||{},tr=element('tr');tr.append(element('td',r.runId||'Local run'),stateCell(r.state),element('td',(p.completed??0)+' / '+(p.total??0)),element('td',(p.blocked??0)+' / '+(p.failed??0)),element('td',fmt(r.activeSeconds)));byId('history').append(tr);}
for(const id of ['left','right']){const select=byId(id),old=select.value;select.replaceChildren();rows.forEach((r,i)=>{const o=element('option',r.runId||'Run '+(i+1));o.value=String(i);select.append(o);});select.value=old&&Number(old)<rows.length?old:id==='right'&&rows.length>1?'1':'0';}compare();}
function compare(){const a=runs[Number(byId('left').value)],b=runs[Number(byId('right').value)],box=byId('comparison');box.replaceChildren();if(!a||!b||a===b){box.textContent='Select two different runs to compare reported metrics.';return;}const table=element('table'),head=element('thead'),header=element('tr');for(const title of ['Benchmark / metric','First recipe · value','Second recipe · value'])header.append(element('th',title));head.append(header);table.append(head);const body=element('tbody');let count=0;for(const ac of a.cells||[]){if(!/^[a-f0-9]{64}$/.test(ac.protocolSha256||''))continue;for(const bc of b.cells||[]){if(ac.protocolSha256!==bc.protocolSha256)continue;for(const am of ac.metrics||[]){const bm=(bc.metrics||[]).find(m=>m.id===am.id&&m.unit===am.unit);if(!bm)continue;const tr=element('tr');tr.append(element('td',ac.benchmarkId+' / '+am.id),element('td',ac.recipeId+' · '+(n(am.value)?am.value:'Unknown')+' '+(am.unit||'')),element('td',bc.recipeId+' · '+(n(bm.value)?bm.value:'Unknown')+' '+(bm.unit||'')));body.append(tr);count++;}}}if(!count){box.textContent='No completed cells with matching protocol identities and metric units. No cross-protocol ranking is inferred.';return;}table.append(body);const wrap=element('div',undefined,'scroll');wrap.append(table);box.append(wrap,element('p','Matched protocol identity and metric units only. Recipe, hardware, depth, sampling and execution settings remain part of interpreting differences.','foot'));}
async function get(path){const response=await fetch(path,{cache:'no-store',credentials:'omit'});if(!response.ok)throw new Error('Local monitor returned HTTP '+response.status);return response.json();}
async function poll(){try{const snapshot=await get('/api/status');update(snapshot);const ev=await get('/api/events?after='+lastEvent);events(ev.events||[]);if(iterations%5===0){diagnostics(await get('/api/diagnostics'));const h=await get('/api/history');history(h.runs||[]);}iterations++;byId('error').classList.add('hidden');}catch(error){txt('connection','Disconnected · retrying');txt('error','Local status is unavailable. The runner may still be active; check harnessary status --json.');byId('error').classList.remove('hidden');}setTimeout(poll,2000);}
byId('left').addEventListener('change',compare);byId('right').addEventListener('change',compare);window.addEventListener('resize',draw);poll();
</script></body></html>'''


def make_server(run_dir, host="127.0.0.1", port=0):
    """Build a read-only HTTP server, rejecting LAN binding and DNS rebinding."""
    if host not in ("127.0.0.1", "localhost"):
        raise ValueError("The local dashboard binds only to 127.0.0.1 or localhost")
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError("Dashboard port must be between 0 and 65535")
    runtime = _runtime()
    # Fail before opening a socket when the supplied run cannot be inspected.
    runtime.status(run_dir)
    nonce = secrets.token_urlsafe(24)
    document = HTML.replace("__NONCE__", nonce).encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        server_version = "HarnessaryLocal/1"

        def log_message(self, *args):
            pass

        def _send(self, code, payload, content_type="application/json; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'nonce-" + nonce + "'; style-src 'nonce-" + nonce + "'; connect-src 'self'; img-src 'none'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(payload)

        def _json(self, code, value):
            self._send(code, json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8"))

        def _allowed(self):
            # Reject duplicate header ambiguity as well as forged Host values.
            hosts = self.headers.get_all("Host", [])
            allowed_hosts = {"127.0.0.1:" + str(self.server.server_port), "localhost:" + str(self.server.server_port)}
            if len(hosts) != 1 or hosts[0].lower() not in allowed_hosts:
                return False
            origins = self.headers.get_all("Origin", [])
            if len(origins) > 1 or origins and origins[0] != "http://" + hosts[0].lower():
                return False
            if self.headers.get("Sec-Fetch-Site") not in (None, "none", "same-origin"):
                return False
            return True

        def do_GET(self):
            if not self._allowed():
                self._json(403, {"error": "Local same-origin requests only"})
                return
            try:
                parsed = urlsplit(self.path)
                if parsed.scheme or parsed.netloc or parsed.fragment:
                    self._json(400, {"error": "Expected a local path"})
                elif parsed.path == "/":
                    self._send(200, document, "text/html; charset=utf-8")
                elif parsed.path == "/api/status":
                    self._json(200, public_snapshot(runtime.status(run_dir)))
                elif parsed.path == "/api/events":
                    query = parse_qs(parsed.query, strict_parsing=True, max_num_fields=2)
                    if set(query) - {"after"} or len(query.get("after", ["0"])) != 1:
                        raise ValueError("Invalid event cursor")
                    after = int(query.get("after", ["0"])[0])
                    if not 0 <= after <= 2 ** 63 - 1:
                        raise ValueError("Invalid event cursor")
                    result = runtime.events(run_dir, after=after)
                    if isinstance(result, dict):
                        result = result.get("events", [])
                    self._json(200, {"events": [public_snapshot(row) for row in list(result)[:500]]})
                elif parsed.path == "/api/history":
                    self._json(200, {"runs": [public_snapshot(row) for row in monitor.history(run_dir)]})
                elif parsed.path == "/api/diagnostics":
                    self._json(200, public_snapshot(monitor.diagnose(run_dir)))
                else:
                    self._json(404, {"error": "No such local observation route"})
            except (ValueError, TypeError, KeyError):
                self._json(400, {"error": "Invalid request or unavailable run state"})
            except OSError:
                self._json(503, {"error": "Local run state temporarily unavailable"})

        def do_HEAD(self):
            self.do_GET()

        def _readonly(self):
            if not self._allowed():
                self._json(403, {"error": "Local same-origin requests only"})
            else:
                self._json(405, {"error": "Read-only local dashboard; control the run through the CLI"})

        do_POST = _readonly
        do_PUT = _readonly
        do_PATCH = _readonly
        do_DELETE = _readonly
        do_OPTIONS = _readonly

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    server.timeout = 1
    server.run_dir = run_dir
    return server


def serve(run_dir, host="127.0.0.1", port=0, open_browser=False):
    server = make_server(run_dir, host=host, port=port)
    url = "http://127.0.0.1:" + str(server.server_port) + "/"
    print("Local Harnessary dashboard: " + url, flush=True)
    print("Read-only; closing this monitor does not stop the benchmark.", file=sys.stderr, flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever(poll_interval=.25)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0

