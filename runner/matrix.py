"""Explicit local experiment matrix; fixed adapters only, hard per-cell process timeout, no upload."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import datetime
from chat_smoke import endpoint_url

from resource_paths import ROOT, RUNNER_DIR, REGISTRY_DIR
def canonical(x):
    return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode("utf-8")
def digest(x):
    return hashlib.sha256(canonical(x)).hexdigest()
def code_digest():
    paths=[("runner/"+p.name,p) for p in RUNNER_DIR.glob("*.py") if p.name!="__init__.py"]+[("registry/"+p.name,p) for p in REGISTRY_DIR.glob("*.json")]
    return digest([[name,hashlib.sha256(p.read_bytes()).hexdigest()] for name,p in sorted(paths)])
def read_json(p,max_bytes=256*1024):
    with Path(p).open("rb") as f:
        data=f.read(max_bytes+1)
    if len(data)>max_bytes:raise ValueError("JSON file exceeds size limit")
    return json.loads(data)
def exact(x,required,optional=()):
    if not isinstance(x,dict) or not set(required)<=set(x) or set(x)-set(required)-set(optional):
        raise ValueError("Invalid plan object fields")
def integer(x,lo,hi,field):
    if type(x) is not int or not lo<=x<=hi:raise ValueError("Invalid "+field)
    return x
def identifier(x):
    if not isinstance(x,str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}",x):raise ValueError("Invalid matrix identifier")
    return x
def string(x,field):
    if not isinstance(x,str) or not x.strip() or len(x)>500:raise ValueError("Invalid "+field)
    return x
def flag(x,field):
    if type(x) is not bool:raise ValueError("Invalid "+field)
    return x
def normalize_plan(path):
    path=Path(path).resolve()
    raw=read_json(path)
    exact(raw,["schemaVersion","variants","workloads","cycles","cellTimeoutSeconds"])
    if raw["schemaVersion"]!=1:raise ValueError("Unsupported plan version")
    cycles=integer(raw["cycles"],1,5,"cycles")
    hard=integer(raw["cellTimeoutSeconds"],5,7200,"cell timeout")
    variants=[];workloads=[]
    if not isinstance(raw["variants"],list) or not 1<=len(raw["variants"])<=16 or not isinstance(raw["workloads"],list) or not 1<=len(raw["workloads"])<=32:raise ValueError("Invalid variant or workload count")
    for v in raw["variants"]:
        exact(v,["id","stack","modelComponent","apiModel","endpoint"])
        stack=read_json(path.parent/string(v["stack"],"stack path"))
        if not isinstance(stack,dict) or not isinstance(stack.get("components"),list) or not isinstance(stack.get("hosts"),list) or not isinstance(stack.get("edges"),list):raise ValueError("Expected stack manifest")
        model_id=string(v["modelComponent"],"model component");api_model=string(v["apiModel"],"endpoint model")
        models=[c for c in stack["components"] if isinstance(c,dict) and c.get("id")==model_id and c.get("kind")=="model"]
        if len(models)!=1 or not isinstance(models[0].get("config"),dict) or models[0]["config"].get("apiModel",api_model)!=api_model:raise ValueError("Invalid model binding")
        endpoint=string(v["endpoint"],"endpoint");endpoint_url(endpoint)
        variants.append({"id":identifier(v["id"]),"stack":stack,"modelComponent":model_id,"apiModel":api_model,"endpoint":endpoint})
    for w in raw["workloads"]:
        exact(w,["id","kind","settings"])
        kind=w["kind"];s=w["settings"]
        if kind in ("chat","tool"):
            exact(s,[],["repeats","maxTokens","timeout"])
            settings={"repeats":integer(s.get("repeats",1),1,5,"repeats"),"maxTokens":integer(s.get("maxTokens",128),1,4096,"max tokens"),"timeout":integer(s.get("timeout",60),1,300,"request timeout")}
        elif kind=="perf":
            exact(s,[],["promptRepeat","maxTokens","requests","warmups","concurrency","timeout","includeUsage","sampleHost"])
            requests=integer(s.get("requests",8),1,32,"requests")
            settings={"promptRepeat":integer(s.get("promptRepeat",16),1,1024,"prompt repeat"),"maxTokens":integer(s.get("maxTokens",256),1,8192,"max tokens"),"requests":requests,"warmups":integer(s.get("warmups",1),0,4,"warmups"),"concurrency":integer(s.get("concurrency",1),1,min(8,requests),"concurrency"),"timeout":integer(s.get("timeout",60),1,300,"request timeout"),"includeUsage":flag(s.get("includeUsage",True),"usage flag"),"sampleHost":flag(s.get("sampleHost",False),"host sampling flag")}
            if settings["sampleHost"] and any(v["stack"].get("execution") not in ("fully-local","local-inference") or len(v["stack"]["hosts"])!=1 for v in variants):raise ValueError("Host telemetry requires a single local inference host for every variant")
        elif kind=="arc":
            exact(s,["dataset","split","count"],["offset","maxTokens","timeout"])
            from arc_eval import SPEC
            split=s["split"]
            if not isinstance(split,str) or split not in SPEC["splits"]:raise ValueError("Invalid ARC split")
            info=SPEC["splits"][split];offset=integer(s.get("offset",0),0,info["count"]-1,"ARC offset")
            p=(path.parent/string(s["dataset"],"dataset path")).resolve()
            sha=hashlib.sha256(p.read_bytes()).hexdigest()
            if sha!=info["sha256"]:raise ValueError("ARC file does not match pinned SHA")
            settings={"dataset":str(p),"datasetSha256":sha,"split":split,"count":integer(s["count"],1,info["count"]-offset,"ARC count"),"offset":offset,"maxTokens":integer(s.get("maxTokens",32),1,4096,"max tokens"),"timeout":integer(s.get("timeout",60),1,300,"request timeout")}
        else:raise ValueError("Only chat, tool, perf and ARC workloads are supported")
        workloads.append({"id":identifier(w["id"]),"kind":kind,"settings":settings})
    if len({v["id"].lower() for v in variants})!=len(variants) or len({w["id"].lower() for w in workloads})!=len(workloads):raise ValueError("Duplicate variant or workload ID")
    if cycles*len(variants)*len(workloads)>128:raise ValueError("Matrix exceeds 128 cells")
    # Order cycles, workloads, then rotate variants each cycle to reduce fixed ordering effects.
    cells=[]
    for cycle in range(cycles):
        for w in workloads:
            for v in variants[cycle%len(variants):]+variants[:cycle%len(variants)]:
                cells.append({"id":f"{len(cells)+1:03d}-{v['id']}-{w['id']}-c{cycle+1}","variant":v["id"],"workload":w["id"],"cycle":cycle+1})
    return {"schemaVersion":1,"runnerSha256":code_digest(),"pythonVersion":sys.version.split()[0],"cycles":cycles,"cellTimeoutSeconds":hard,"variants":variants,"workloads":workloads,"cells":cells}
def write_new(path,x):
    # Atomic commit to an absent path while the exclusive matrix lock is held.
    path=Path(path);temp=path.with_name(path.name+".tmp")
    if path.exists():raise ValueError("Refusing to overwrite "+path.name)
    with temp.open("x",encoding="utf-8") as out:
        json.dump(x,out,ensure_ascii=False,indent=2,allow_nan=False);out.write("\n");out.flush();os.fsync(out.fileno())
    os.replace(temp,path)
def command(v,w,stack_path,output):
    sub={"chat":"run","tool":"tool-run","perf":"perf-run","arc":"arc-run"}[w["kind"]]
    args=[sys.executable,str(RUNNER_DIR/"harnessary.py"),sub,"--stack",str(stack_path),"--model-component",v["modelComponent"],"--api-model",v["apiModel"],"--endpoint",v["endpoint"],"--output",str(output)]
    for k,value in w["settings"].items():
        if k=="datasetSha256":continue
        if k=="includeUsage":
            if not value:args.append("--no-usage-request")
        elif k=="sampleHost":
            if value:args.append("--sample-host")
        else:args.extend(["--"+re.sub(r"([A-Z])",lambda m:"-"+m.group(1).lower(),k),str(value)])
    return args
def stamp():return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00","Z")
def summary(dest,plan):
    rows=[]
    for cell in plan["cells"]:
        folder=dest/cell["id"];receipt=folder/"receipt.json"
        if receipt.exists():
            row=read_json(receipt)
            if row.get("cellId")!=cell["id"] or row.get("planSha256")!=digest(plan):raise ValueError("Receipt does not match plan")
            if row.get("state")=="complete":
                run_path=folder/"run.json"
                raw=run_path.read_bytes()
                if hashlib.sha256(raw).hexdigest()!=row.get("runSha256"):raise ValueError("Completed result changed: "+cell["id"])
                run=json.loads(raw)
                row={**row,"benchmark":run["benchmark"]["id"],"protocolSha256":digest(run["benchmark"]),"metrics":run["metrics"]}
            rows.append(row)
        elif folder.exists():rows.append({"cellId":cell["id"],"state":"interrupted"})
        else:rows.append({"cellId":cell["id"],"state":"pending"})
    return {"planSha256":digest(plan),"cells":rows}
def run_matrix(path,dest,resume):
    plan=normalize_plan(path);dest=Path(dest).resolve();snapshot=dest/"plan.json"
    if dest.exists():
        if not resume or not snapshot.is_file():raise ValueError("Existing output requires --resume and original plan snapshot")
        if digest(read_json(snapshot,4*1024*1024))!=digest(plan):raise ValueError("Plan, stack inputs, runner or Python changed; create a new output directory")
    else:
        if resume:raise ValueError("Cannot resume absent matrix")
        dest.mkdir(parents=True)
        write_new(snapshot,plan)
    lock=dest/".running"
    try:fd=os.open(lock,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    except FileExistsError:raise ValueError("Matrix lock exists. Verify no active process before removing stale lock; interrupted cells are never auto-retried.") from None
    try:
        os.write(fd,str(os.getpid()).encode());os.close(fd)
        existing={r["cellId"]:r["state"] for r in summary(dest,plan)["cells"]}
        variants={v["id"]:v for v in plan["variants"]};workloads={w["id"]:w for w in plan["workloads"]}
        for cell in plan["cells"]:
            if existing[cell["id"]]!="pending":continue
            folder=dest/cell["id"];folder.mkdir()
            stack_path=folder/"stack.json";run_path=folder/"run.json"
            v,w=variants[cell["variant"]],workloads[cell["workload"]]
            write_new(stack_path,v["stack"])
            started=stamp();clock=time.monotonic()
            write_new(folder/"started.json",{"cellId":cell["id"],"planSha256":digest(plan),"startedAt":started})
            # Keep credentials and raw endpoint stderr out of receipts. Never execute plan-supplied commands.
            state="failed";reason=None;code=None;run_hash=None
            try:
                done=subprocess.run(command(v,w,stack_path,run_path),timeout=plan["cellTimeoutSeconds"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=False)
                code=done.returncode
                if code==0 and run_path.is_file():
                    run=read_json(run_path)
                    if not isinstance(run,dict) or run.get("schemaVersion")!=1 or not isinstance(run.get("metrics"),list) or not isinstance(run.get("benchmark"),dict):reason="invalid-output"
                    else:state="complete";run_hash=hashlib.sha256(run_path.read_bytes()).hexdigest()
                else:reason="adapter-exit"
            except subprocess.TimeoutExpired:state="timed-out";reason="hard-cell-deadline"
            except (OSError,ValueError):reason="adapter-or-output-error"
            receipt={"cellId":cell["id"],"planSha256":digest(plan),"state":state,"reason":reason,"exitCode":code,"startedAt":started,"finishedAt":stamp(),"wallMs":round((time.monotonic()-clock)*1000),"runSha256":run_hash}
            write_new(folder/"receipt.json",receipt)
            print(cell["id"]+": "+state,flush=True)
        return summary(dest,plan)
    finally:
        lock.unlink()
def add_parser(sub):
    for name,helptext in [("matrix-plan","Validate and expand a local experiment without running it"),("matrix-run","Execute an explicit local experiment; never uploads")]:
        p=sub.add_parser(name,help=helptext);p.add_argument("--plan",required=True)
        if name=="matrix-run":
            p.add_argument("--output-dir",required=True);p.add_argument("--execute",required=True,action="store_true");p.add_argument("--resume",action="store_true")
    p=sub.add_parser("matrix-status",help="Read local matrix receipts and metric summary");p.add_argument("--output-dir",required=True)
def execute(args):
    if args.command=="matrix-plan":
        p=normalize_plan(args.plan);print(json.dumps({"planSha256":digest(p),"runnerSha256":p["runnerSha256"],"cellTimeoutSeconds":p["cellTimeoutSeconds"],"cells":p["cells"]},indent=2));return 0
    if args.command=="matrix-status":
        d=Path(args.output_dir);print(json.dumps(summary(d,read_json(d/"plan.json",4*1024*1024)),indent=2));return 0
    out=run_matrix(args.plan,args.output_dir,args.resume)
    counts={s:sum(r["state"]==s for r in out["cells"]) for s in ("complete","failed","timed-out","interrupted","pending")}
    print(json.dumps({"planSha256":out["planSha256"],"states":counts,"note":"Complete means adapter emitted a result, not that tasks passed. Review and validate before submitting."},indent=2))
    return 0 if counts["complete"]==len(out["cells"]) else 2
