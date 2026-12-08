"""Bounded, local artifact discovery. No uploads, code execution from artifacts or guessed hardware."""
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from .client import json_bytes,checked_runs

RUNNER=Path(__file__).resolve().parent/"_runner"/"harnessary.py"
# Source checkout support for tests and developers.
if not RUNNER.is_file():RUNNER=Path(__file__).resolve().parents[2]/"runner"/"harnessary.py"
LIMIT=64*1024*1024
def read(path,limit=LIMIT):
    p=Path(path)
    if p.is_symlink() or not p.is_file():raise ValueError("Expected a regular local file: "+p.name)
    with p.open("rb") as f:data=f.read(limit+1)
    if len(data)>limit:raise ValueError("Artifact too large: "+p.name)
    return data
def load(path,limit=LIMIT):return json.loads(read(path,limit))
def digest(x):return hashlib.sha256(json_bytes(x)).hexdigest()
def normalized(x):
    return isinstance(x,dict) and x.get("schemaVersion")==1 and {"recordedAt","stack","benchmark","metrics","source"}<=set(x)
def unwrap(x):
    if normalized(x):return [x]
    if isinstance(x,list) and x and all(normalized(r) for r in x):return x
    if isinstance(x,dict):
        if normalized(x.get("run")):return [x["run"]]
        if isinstance(x.get("runs"),list) and x["runs"] and all(normalized(r) for r in x["runs"]):return x["runs"]
    return None
def native(x):
    return isinstance(x,list) and bool(x) and all(isinstance(r,dict) and {"build_commit","samples_ns","n_prompt","n_gen"}<=set(r) for r in x)
def inspect_log(x):return isinstance(x,dict) and "eval" in x and "status" in x
def legacy(args):
    # Fixed executable and explicit argument vector, never a shell.
    result=subprocess.run([sys.executable,str(RUNNER),*map(str,args)],check=False)
    if result.returncode:raise ValueError("Local evaluator/importer failed (exit "+str(result.returncode)+")")
def matrix_rows(root):
    plan=load(root/"plan.json",4*1024*1024)
    if not isinstance(plan,dict) or not isinstance(plan.get("cells"),list) or not 1<=len(plan["cells"])<=128 or "runnerSha256" not in plan:raise ValueError("Not a frozen Harnessary matrix")
    sha=digest(plan);runs=[];states={};seen=set()
    for c in plan["cells"]:
        key=c.get("id")
        if not isinstance(key,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,150}",key) or key in seen:raise ValueError("Unsafe or duplicate matrix cell ID")
        seen.add(key);folder=root/key
        if folder.is_symlink():raise ValueError("Symlink matrix cell refused")
        p=folder/"receipt.json"
        if not p.exists():states["interrupted-or-pending"]=states.get("interrupted-or-pending",0)+1;continue
        rec=load(p,256*1024)
        if rec.get("cellId")!=key or rec.get("planSha256")!=sha:raise ValueError("Matrix receipt does not bind frozen plan")
        state=rec.get("state")
        if state not in ("complete","failed","timed-out"):raise ValueError("Unknown matrix receipt state")
        states[state]=states.get(state,0)+1
        if state!="complete":continue
        raw=read(folder/"run.json",256*1024)
        if hashlib.sha256(raw).hexdigest()!=rec.get("runSha256"):raise ValueError("Matrix run bytes changed")
        run=json.loads(raw)
        if not normalized(run):raise ValueError("Invalid matrix run envelope")
        runs.append(run)
    return runs,["Matrix cell states: "+json.dumps(states,sort_keys=True)+". Noncomplete cells are not fabricated as run observations."]
def suite_rows(root):
    plan=load(root/"plan.json",4*1024*1024)
    if not isinstance(plan,dict) or plan.get("format")!="harnessary-suite-plan-v1" or not isinstance(plan.get("cells"),list) or not 1<=len(plan["cells"])<=256:
        raise ValueError("Not a frozen Harnessary benchmark suite")
    spec=importlib.util.spec_from_file_location("harnessary_suite_json",RUNNER.parent/"suite_json.py")
    canonical_module=importlib.util.module_from_spec(spec);spec.loader.exec_module(canonical_module)
    sha=hashlib.sha256(canonical_module.canonical_bytes(plan)).hexdigest();runs=[];states={};seen=set()
    for cell in plan["cells"]:
        key=cell.get("id")
        if not isinstance(key,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,180}",key) or key in seen:raise ValueError("Unsafe or duplicate suite cell")
        seen.add(key);folder=root/key
        if folder.is_symlink():raise ValueError("Symlink suite cell refused")
        if not (folder/"receipt.json").exists():
            state="interrupted" if folder.exists() else "pending"
            states[state]=states.get(state,0)+1;continue
        receipt=load(folder/"receipt.json",256*1024)
        if receipt.get("cellId")!=key or receipt.get("planSha256")!=sha:raise ValueError("Suite receipt does not bind frozen plan")
        state=receipt.get("state")
        if state not in ("complete","failed","timed-out","cancelled","blocked","interrupted"):raise ValueError("Unknown suite state")
        states[state]=states.get(state,0)+1
        if state!="complete":continue
        raw=read(folder/"run.json",256*1024)
        if hashlib.sha256(raw).hexdigest()!=receipt.get("runSha256"):raise ValueError("Suite result bytes changed")
        run=json.loads(raw)
        if not normalized(run) or run.get("evidence",{}).get("planSha256")!=sha:raise ValueError("Suite result does not bind plan")
        runs.append(run)
    return runs,["Suite cell states: "+json.dumps(states,sort_keys=True)+". Every completed child is submitted separately; other outcomes remain in the local suite report."]
def choose(path,sidecar,label):
    if path:return Path(path)
    if sidecar.is_file() and not sidecar.is_symlink():return sidecar
    raise ValueError("Missing "+label+"; provide it explicitly or a reviewed sidecar "+sidecar.name)
def normalize(path,*,stack=None,plan=None,model_file=None,confirm_report_host=False,include_outline=False,profile=None):
    root=Path(path).expanduser()
    if root.is_symlink():raise ValueError("Symlink input refused")
    if root.is_dir() and (root/"plan.json").is_file():
        candidate=load(root/"plan.json",4*1024*1024)
        if isinstance(candidate,dict) and candidate.get("format")=="harnessary-suite-plan-v1":
            return suite_rows(root)
        if isinstance(candidate,dict) and "cells" in candidate and "runnerSha256" in candidate:
            return matrix_rows(root)
    parent=root if root.is_dir() else root.parent
    if root.is_dir():
        trials=[p for p in root.iterdir() if p.is_dir() and not p.is_symlink() and (p/"result.json").is_file()]
        if trials:kind="harbor"
        else:
            files=sorted(p for p in root.iterdir() if p.suffix.lower() in (".json",".eval") and p.name not in ("plan.json","stack.json","receipt.json","summary.json","started.json"))
            if not files or len(files)>128:raise ValueError("Directory needs 1–128 supported artifact files")
            rows=[];warnings=[]
            for p in files:
                part,notes=normalize(p,stack=stack,plan=plan,model_file=model_file,confirm_report_host=confirm_report_host,include_outline=include_outline,profile=profile)
                rows.extend(part);warnings.extend(notes)
                if len(rows)>128:raise ValueError("At most 128 observations per local submission")
            return rows,warnings
    else:
        if root.suffix.lower()==".eval":kind="inspect"
        else:
            x=load(root)
            rows=unwrap(x)
            if rows is not None:return rows,[]
            if native(x):kind="native"
            elif inspect_log(x):kind="inspect"
            elif isinstance(x,dict) and isinstance(x.get("results"),dict) and isinstance(x.get("versions"),dict):kind="lm-eval"
            else:raise ValueError("Unrecognized artifact format: "+root.name)
    with tempfile.TemporaryDirectory(prefix="harnessary-import-") as tmp:
        t=Path(tmp)
        if profile is not None:
            sp=t/"profile.json";sp.write_bytes(json_bytes(profile))
        elif kind=="lm-eval" and not stack and not (parent/"stack.json").is_file():sp=None
        else:sp=choose(stack,parent/"stack.json","actual reviewed stack")
        if kind=="lm-eval":
            from .lm_eval_import import convert
            return convert(root,load(sp) if sp is not None else None,plan),["lm-eval aggregate report only; raw samples omitted and protocol isolated by source artifact."]
        if kind=="native":
            if not model_file or not confirm_report_host:raise ValueError("Native report requires exact --model-file and --confirm-report-host; hardware is never inferred from submitter")
            out=t/"native"
            legacy(["llama-bench-import","--report",root,"--stack",sp,"--model-file",model_file,"--confirm-report-host","--output-dir",out])
            return [load(p,256*1024) for p in sorted(out.glob("run-*.json"))],[]
        pp=choose(plan,parent/"plan.json","explicit evaluation plan and scheduled attempts")
        out=t/"normalized.json";args=[kind+"-import","--artifact",root,"--plan",pp,"--stack",sp,"--output",out]
        if kind=="inspect" and include_outline:args.append("--event-outline")
        legacy(args)
        return [load(out,256*1024)],[]
def check_all(rows):
    if not 1<=len(rows)<=256:raise ValueError("No normalized runs, or more than 256 observations")
    for i in range(0,len(rows),10):checked_runs(rows[i:i+10])
    return rows
