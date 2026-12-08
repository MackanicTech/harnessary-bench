"""Import lm-eval native aggregate metrics without copying private configs or samples."""
import copy
import datetime
import hashlib
import math
import re
from .artifacts import read,load,digest
from .client import json_bytes
import json

SOURCE="https://github.com/EleutherAI/lm-evaluation-harness"
def text(x):
    return x if isinstance(x,str) and 0<len(x)<=200 and re.fullmatch(r"[A-Za-z0-9_.:/@+ ,()-]+",x) else None
def count(x):return x if type(x) is int and 0<x<=2147483647 else None
def infer_stack(report):
    model=text(report.get("model_name"))
    if not model:raise ValueError("lm-eval report lacks a safe declared model label; provide --stack")
    # A backend adapter is not necessarily the inference engine. Keep placement unknown.
    return {"name":model+" · lm-eval aggregate","execution":"undisclosed","hosts":[],"components":[{"id":"model","kind":"model","name":model,"version":None,"hostId":None,"config":{"identityDisclosure":"report label only"}}],"edges":[]}
def convert(path,stack=None,plan=None):
    raw=read(path);report=json.loads(raw);artifact=hashlib.sha256(raw).hexdigest()
    if not isinstance(report,dict) or not isinstance(report.get("results"),dict) or not isinstance(report.get("versions"),dict):raise ValueError("Expected lm-eval results and versions objects")
    spec=load(plan,256*1024) if plan else {}
    if not isinstance(spec,dict) or set(spec)-{"recordedAt","frameworkVersion"}:raise ValueError("lm-eval optional plan only accepts recordedAt/frameworkVersion")
    version=text(report.get("lm_eval_version")) or text(spec.get("frameworkVersion")) or "unknown"
    if spec.get("frameworkVersion") and report.get("lm_eval_version") and spec["frameworkVersion"]!=report["lm_eval_version"]:raise ValueError("Declared framework version conflicts with log")
    date=report.get("date")
    if type(date) in (int,float) and math.isfinite(date):
        dt=datetime.datetime.fromtimestamp(date,datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00","Z")
    elif isinstance(spec.get("recordedAt"),str):
        dt=datetime.datetime.fromisoformat(spec["recordedAt"].replace("Z","+00:00")).astimezone(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00","Z")
        if not spec["recordedAt"].endswith("Z"):raise ValueError("Use UTC recordedAt")
    else:raise ValueError("Unknown execution date; supply a reviewed --plan with recordedAt")
    base=copy.deepcopy(stack if stack is not None else infer_stack(report))
    if not isinstance(base,dict) or not isinstance(base.get("components"),list) or not isinstance(base.get("edges"),list):raise ValueError("Invalid reviewed stack")
    if any(c.get("id")=="harnessary-lm-eval" for c in base["components"]):raise ValueError("Reserved evaluator node already exists")
    base["components"].append({"id":"harnessary-lm-eval","kind":"environment","name":"lm-evaluation-harness","version":None if version=="unknown" else version,"hostId":None,"config":{"role":"evaluation-framework"}})
    out=[]
    for task,values in sorted(report["results"].items()):
        if not text(task) or not isinstance(values,dict):raise ValueError("Unsupported task name or metrics")
        task_version=report["versions"].get(task)
        task_version=str(task_version) if type(task_version) in (int,float) else text(task_version) or "unknown"
        n=(report.get("n-samples") or {}).get(task) or {}
        sample=count(n.get("effective")) if isinstance(n,dict) else None
        original=count(n.get("original")) if isinstance(n,dict) else None
        if original is not None and sample is not None and sample>original:raise ValueError("Effective sample count exceeds original")
        shot=(report.get("n-shot") or {}).get(task);shot=shot if type(shot) is int and 0<=shot<=2147483647 else None
        directions=(report.get("higher_is_better") or {}).get(task) or {}
        rows=[]
        for key,value in sorted(values.items()):
            if key=="alias":continue
            if not text(key):raise ValueError("Unsupported lm-eval metric name")
            if type(value) in (int,float) and math.isfinite(value):pass
            elif value in (None,"N/A","nan"):value=None
            else:raise ValueError("Unsupported metric value for "+key)
            # Never assume arbitrary native metric units or compare to normalized scores.
            direction=directions.get(key.split(",")[0]) if isinstance(directions,dict) else None
            if type(direction) is not bool:direction=None
            rows.append({"id":key,"value":value,"higherIsBetter":direction})
        if not rows:continue
        if len(rows)>128:raise ValueError("Too many metrics in task")
        metrics=[{"id":r["id"],"value":r["value"],"unit":"native score","method":"lm-eval reported aggregate (not recomputed)","sampleSize":sample} for r in rows]
        # Include the original artifact hash in scope: exact task selection, prompt,
        # reducer and config equivalence are not established across arbitrary logs.
        b={"id":"lm-eval/"+task,"version":task_version,"protocol":"framework-summary","taskSet":task,"constraints":{"adapter":"lm-eval-summary-v1","frameworkVersion":version,"artifactSha256":artifact,"sampleCount":sample,"originalCount":original,"fewshot":shot,"comparability":"artifact-scoped"}}
        out.append({"schemaVersion":1,"recordedAt":dt,"stack":copy.deepcopy(base),"benchmark":b,"metrics":metrics,"source":{"kind":"external","reference":SOURCE},"evidence":{"format":"lm-eval-summary-v1","artifactSha256":artifact,"rows":rows}})
    if not out or len(out)>128:raise ValueError("Expected 1–128 reported task summaries")
    return out
