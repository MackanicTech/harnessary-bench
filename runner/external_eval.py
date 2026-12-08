"""External framework adapter SDK v1: bounded, local-only normalization; no execution or upload."""
import copy
import datetime
import hashlib
import importlib.metadata
import io
import json
import math
from pathlib import Path
from resource_paths import REGISTRY_DIR
import re
import zipfile

SPEC=json.loads((REGISTRY_DIR / "external-eval-v1.json").read_text())
LIMIT=64*1024*1024
def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode("utf-8")
def digest(value):return hashlib.sha256(canonical(value)).hexdigest()
def read(path,limit=LIMIT):
    p=Path(path)
    if not p.is_file() or p.is_symlink():raise ValueError("Expected regular local artifact file")
    with p.open("rb") as f:b=f.read(limit+1)
    if len(b)>limit:raise ValueError("Artifact exceeds byte limit")
    return b
def json_read(path,limit=LIMIT):return json.loads(read(path,limit))
def exact(x,keys):
    if not isinstance(x,dict) or set(x)!=set(keys):raise ValueError("Unexpected manifest fields")
def text(x):
    if not isinstance(x,str) or not x.strip() or len(x)>500 or "\x00" in x:raise ValueError("Invalid declared text")
    return x
def count(x):return x if type(x) is int and 0<=x<=2147483647 else None
def duration(x):
    return count(round(x*1000)) if type(x) in (int,float) and math.isfinite(x) and 0<=x<=2147483 else None
def score(x):
    if x=="C":return 1
    if x=="I":return 0
    if type(x) in (int,float) and math.isfinite(x) and 0<=x<=1:return x
    return None
def utc(x):
    if isinstance(x,datetime.datetime):v=x
    else:v=datetime.datetime.fromisoformat(text(x).replace("Z","+00:00"))
    if v.tzinfo is None:raise ValueError("Timezone required")
    return v.astimezone(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00","Z")
def key(sample_id,epoch):
    if type(sample_id) not in (str,int) or type(epoch) is not int or epoch<1:raise ValueError("Invalid sample identity")
    return digest([sample_id,epoch])
def sum_known(xs):
    if not xs or any(x is None for x in xs):return None
    n=sum(xs)
    return count(n)
def metrics(rows):
    n=len(rows);scored=[r[2] for r in rows if r[1]=="scored"]
    r=lambda x:math.floor(x*1000+.5)/1000
    def m(id,v,u,method,sample=n):return {"id":id,"value":v,"unit":u,"method":method,"sampleSize":sample}
    def total(i):return sum(row[i] for row in rows) if all(row[i] is not None for row in rows) else None
    elapsed=total(3)
    out=[m("task_success",r(100*sum(v==1 for v in scored)/n),"%","external declared unit-interval score equals 1; all scheduled attempts"),
         m("mean_reward",r(sum(scored)/n),"fraction","external declared unit-interval reward; unscored attempts contribute zero"),
         m("scored_attempts",len(scored),"count","external scored attempts, excluding missing/error/unscored"),
         m("mean_attempt_time",r(elapsed/n/1000) if elapsed is not None else None,"s","reported elapsed per scheduled attempt; null if incomplete",n if elapsed is not None else None)]
    for i,id,u,method in [(4,"reported_input_tokens","tokens","framework reported total input usage; null if incomplete"),(5,"reported_completion_tokens","tokens","framework reported output usage; null if incomplete"),(6,"reported_model_events","count","framework recorded model events; null if incomplete"),(7,"reported_tool_events","count","framework recorded tool events; null if incomplete")]:
        v=total(i);out.append(m(id,v,u,method,n if v is not None else None))
    return out
def expected(plan):
    exact(plan,["benchmarkId","benchmarkVersion","taskSet","protocol","task","taskRevision","scorer","policy","source","origin","frameworkVersion","expected"])
    for k in ("benchmarkId","benchmarkVersion","taskSet","task","taskRevision","scorer","source","frameworkVersion"):text(plan[k])
    if plan["protocol"] not in ("model","controlled-stack","open-frontier") or plan["origin"] not in ("external","runner") or not isinstance(plan["policy"],dict) or not plan["policy"]:raise ValueError("Declare protocol, origin and policy")
    if not isinstance(plan["expected"],list) or not 1<=len(plan["expected"])<=SPEC["maxRows"]:raise ValueError("Explicit expected schedule required (1–1024 attempts)")
    keys=[]
    for v in plan["expected"]:
        if not isinstance(v,dict) or not {"id","epoch"}<=set(v) or set(v)-{"id","epoch","directory"}:raise ValueError("Invalid expected entry")
        keys.append(key(v["id"],v["epoch"]))
    if len(set(keys))!=len(keys):raise ValueError("Duplicate planned sample identity")
    return keys
def envelope(plan,stack,framework,artifact_sha,kind,status,model,agent,recorded,rows):
    ids=expected(plan)
    if [r[0] for r in rows]!=ids:raise ValueError("Attempt schedule changed")
    if not isinstance(stack,dict) or not isinstance(stack.get("components"),list) or not isinstance(stack.get("edges"),list):raise ValueError("Expected reviewed stack manifest")
    stack=copy.deepcopy(stack);cs=stack["components"]
    if any(c.get("id")=="harnessary-external-evaluator" for c in cs):raise ValueError("Reserved evaluator ID already used")
    if not any(c.get("kind")=="harness" for c in cs):raise ValueError("Declare actual agent harness separately")
    if model is not None and not any(c.get("kind")=="model" and c.get("config",{}).get("externalModel")==model for c in cs):raise ValueError("Bind framework-reported model using model config.externalModel")
    if agent is not None and not any(c.get("kind")=="harness" and c.get("config",{}).get("externalAgent")==agent for c in cs):raise ValueError("Bind framework-reported agent using harness config.externalAgent")
    cs.append({"id":"harnessary-external-evaluator","kind":"environment","name":framework,"version":plan["frameworkVersion"],"hostId":None,"config":{"role":"evaluation-framework"}})
    cfg={"adapter":SPEC["frameworks"][framework]["adapter"],"framework":framework,"frameworkVersion":plan["frameworkVersion"],"task":plan["task"],"taskRevision":plan["taskRevision"],"scorer":plan["scorer"],"scoreMode":"unit-interval-all-scheduled-v1","scheduledCount":len(ids),"scheduleSha256":digest(ids),"policy":plan["policy"]}
    return {"schemaVersion":1,"recordedAt":utc(recorded),"stack":stack,"benchmark":{"id":plan["benchmarkId"],"version":plan["benchmarkVersion"],"taskSet":plan["taskSet"],"protocol":plan["protocol"],"constraints":cfg},"metrics":metrics(rows),"source":{"kind":plan["origin"],"reference":plan["source"]},"evidence":{"format":SPEC["version"],"artifactSha256":artifact_sha,"artifactKind":kind,"upstreamStatus":status,"observedModel":model,"observedAgent":agent,"rows":rows}}
def missing(k):return [k,"missing",None,None,None,None,None,None,None]
def inspect_convert(path,plan,stack,include_outline=False):
    keys=expected(plan)
    installed=importlib.metadata.version("inspect-ai")
    if installed!=SPEC["frameworks"]["inspect-ai"]["version"] or installed!=plan["frameworkVersion"]:raise ValueError("Use pinned inspect-ai version")
    from inspect_ai.log import read_eval_log
    raw=read(path)
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            if len(z.infolist())>20000 or sum(i.file_size for i in z.infolist())>256*1024*1024:raise ValueError("Expanded log exceeds limit")
    log=read_eval_log(io.BytesIO(raw),format="eval" if zipfile.is_zipfile(io.BytesIO(raw)) else "json",resolve_attachments=False)
    # Data model, never evaluate code or follow references in the log.
    d=log.model_dump(mode="json");header=d["eval"]
    if d.get("invalidated") or d.get("log_updates"):raise ValueError("Edited or invalidated Inspect logs require a separate reviewed adapter")
    if header.get("model_roles"):raise ValueError("Multi-role Inspect logs need explicit role-to-component mapping; not yet supported")
    if header["task"]!=plan["task"] or str(header.get("task_version"))!=plan["taskRevision"]:raise ValueError("Task name/version disagrees with log")
    packages=header.get("packages") or {}
    if packages.get("inspect_ai",packages.get("inspect-ai",installed))!=installed:raise ValueError("Logged Inspect version disagrees")
    if d["status"] not in ("success","error","cancelled"):raise ValueError("Only terminal log states supported")
    if (header.get("config") or {}).get("retry_on_error",0) not in (0,None):raise ValueError("Retried sample logs require a separate attempt-preserving adapter")
    model=text(header["model"])
    by={};outlines={}
    for s in d.get("samples") or []:
        k=key(s["id"],s["epoch"])
        if k not in keys or k in by:raise ValueError("Unexpected or duplicate logged sample")
        if s.get("model_fallbacks"):raise ValueError("Fallback model logs need explicit role mapping")
        chosen=(s.get("scores") or {}).get(plan["scorer"])
        v=score(chosen.get("value")) if isinstance(chosen,dict) else None
        state="error" if s.get("error") is not None else "scored" if v is not None else "unscored"
        usage=list((s.get("model_usage") or {}).values())
        inputs=[]
        for u in usage:
            full=count(u.get("input_tokens"));cache_read=count(u.get("input_tokens_cache_read") or 0);cache_write=count(u.get("input_tokens_cache_write") or 0)
            inputs.append(count(full+cache_read+cache_write) if None not in (full,cache_read,cache_write) else None)
        events=s.get("events")
        if include_outline and isinstance(events,list):
            allowed={"model","tool","score","solver","sample","state","input","approval","error","message","span_begin","span_end","store","sandbox","compaction"}
            outline=[ev.get("event") if ev.get("event") in allowed else "other" for ev in events[:64]]
            outlines[k]={"sampleSha256":k,"totalEvents":len(events),"events":outline}
        # Record counts and a digest, not event payloads or private messages.
        mc=sum(ev.get("event")=="model" for ev in events) if isinstance(events,list) else None
        tc=sum(ev.get("event")=="tool" for ev in events) if isinstance(events,list) else None
        by[k]=[k,state,v if state=="scored" else None,duration(s.get("total_time")),sum_known(inputs),sum_known([count(u.get("output_tokens")) for u in usage]),count(mc),count(tc),digest(events) if isinstance(events,list) else None]
    # Explicit expected schedule cannot be replaced by observed successes. If log
    # has exact dataset IDs and epochs, check that they agree with the plan.
    ds=header.get("dataset") or {};ids=ds.get("sample_ids")
    epochs=(header.get("config") or {}).get("epochs") or 1
    if isinstance(ids,list) and ids and type(epochs) is int and epochs>0:
        scheduled={key(i,ep) for i in ids for ep in range(1,epochs+1)}
        if scheduled!=set(keys):raise ValueError("Plan differs from logged sample selection")
    rows=[by.get(k,missing(k)) for k in keys]
    recorded=(d.get("stats") or {}).get("completed_at") or header.get("created")
    run=envelope(plan,stack,"inspect-ai",hashlib.sha256(raw).hexdigest(),"inspect-eval-log",d["status"],model,None,recorded,rows)
    if include_outline:run["evidence"]["eventOutline"]=[outlines.get(k) for k in keys]
    return run
def harbor_convert(directory,plan,stack):
    keys=expected(plan);root=Path(directory).resolve()
    if not root.is_dir():raise ValueError("Expected Harbor job directory")
    planned=set();rows=[];hashes=[];models=set();agents=set();times=[]
    for item,k in zip(plan["expected"],keys):
        name=item.get("directory")
        if not isinstance(name,str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,180}",name) or name in (".","..") or name in planned:raise ValueError("Unique explicit trial directories required")
        planned.add(name)
        folder=root/name
        if folder.is_symlink():raise ValueError("Symlink trial directory refused")
        path=folder/"result.json"
        if not path.exists():rows.append(missing(k));hashes.append([k,None]);continue
        raw=read(path,4*1024*1024);r=json.loads(raw)
        if r.get("task_name")!=item["id"]:raise ValueError("Harbor trial task identity disagrees")
        if r.get("schema_version",1)!=1 or r.get("step_results"):raise ValueError("Unsupported Harbor multi-step or result schema")
        ag=(r.get("config") or {}).get("agent") or {}
        observed=r.get("agent_info")
        if plan["frameworkVersion"]=="0.28.0":
            if not isinstance(observed,dict) or not observed.get("name") or not observed.get("version") or not r.get("task_checksum"):raise ValueError("Harbor 0.28 result requires recorded agent identity and task checksum")
            name=text(observed["name"])
            version=text(observed["version"])
            if ag.get("name") not in (None,name):raise ValueError("Harbor configured and recorded agent disagree")
            if not any(c.get("kind")=="harness" and c.get("version")==version and c.get("config",{}).get("externalAgent")==name for c in stack["components"]):raise ValueError("Bind recorded Harbor agent version to harness")
            if plan["policy"].get("taskChecksums",{}).get(str(item["id"]))!=r["task_checksum"]:raise ValueError("Harbor task checksum differs from declared policy")
            agents.add(name)
        if ag.get("model_name") is not None:models.add(text(ag["model_name"]))
        if ag.get("name") is not None:agents.add(text(ag["name"]))
        vr=r.get("verifier_result") or {}
        rewards=vr.get("rewards")
        v=score(rewards.get(plan["scorer"])) if isinstance(rewards,dict) else score(vr.get("reward")) if plan["scorer"]=="reward" else None
        state="error" if r.get("exception_info") is not None else "scored" if v is not None else "unscored"
        usage=r.get("agent_result") or {}
        start,end=r.get("started_at"),r.get("finished_at")
        elapsed=None
        if end:times.append(utc(end))
        if start and end:elapsed=duration((datetime.datetime.fromisoformat(utc(end).replace("Z","+00:00"))-datetime.datetime.fromisoformat(utc(start).replace("Z","+00:00"))).total_seconds())
        h=hashlib.sha256(raw).hexdigest();hashes.append([k,h])
        rows.append([k,state,v if state=="scored" else None,elapsed,count(usage.get("n_input_tokens")),count(usage.get("n_output_tokens")),None,None,h])
    extras=[p.name for p in root.iterdir() if p.is_dir() and (p/"result.json").is_file() and p.name not in planned]
    if extras:raise ValueError("Unplanned Harbor result directories exist")
    if len(models)>1 or len(agents)>1:raise ValueError("Separate heterogeneous agent/model runs")
    if not times:raise ValueError("No recorded trial completion time")
    return envelope(plan,stack,"harbor",digest(hashes),"harbor-result-set","incomplete" if any(r[1]=="missing" for r in rows) else "complete",next(iter(models),None),next(iter(agents),None),max(times),rows)
def add_parser(sub):
    for name in ("inspect-import","harbor-import"):
        p=sub.add_parser(name,help="Normalize reviewed external framework evidence; never uploads")
        p.add_argument("--artifact",required=True);p.add_argument("--plan",required=True);p.add_argument("--stack",required=True);p.add_argument("--output",required=True)
        if name=="inspect-import":p.add_argument("--event-outline",action="store_true",help="Retain only an allowlisted event-type prefix per sample (no event content)")
def execute(args):
    plan=json_read(args.plan,256*1024);stack=json_read(args.stack,256*1024)
    dest=Path(args.output)
    if dest.exists():raise ValueError("Output already exists")
    try:
        if args.command=="inspect-import":run=inspect_convert(args.artifact,plan,stack,args.event_outline)
        else:run=harbor_convert(args.artifact,plan,stack)
    except importlib.metadata.PackageNotFoundError:raise ValueError("Install pinned inspect-ai optional dependency") from None
    payload=canonical(run)+b"\n"
    if len(payload)>256*1024:raise ValueError("Normalized result exceeds intake size; use a separate declared selection")
    with dest.open("xb") as out:out.write(payload)
    print("Saved normalized reported evidence; review every field before submission. No upload.")
