"""Execute the unmodified pinned Inspect BFCL task on a predeclared tiny CPU subset."""
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/"runner"))
from external_eval import inspect_convert
from inspect_ai import eval as evaluate
from inspect_ai.log import read_eval_log
from inspect_evals.bfcl.bfcl import bfcl, BFCL_GITHUB_COMMIT
spec=json.loads((ROOT/"registry/bfcl-reference-v1.json").read_text())
assert importlib.metadata.version("inspect-evals")==spec["packageVersion"]
assert importlib.metadata.version("inspect-ai")==spec["frameworkVersion"]
assert BFCL_GITHUB_COMMIT==spec["dataRevision"],"Unexpected dataset revision"
task=bfcl(categories=spec["category"])
ids=[s.id for s in task.dataset][:spec["count"]]
assert len(ids)==spec["count"] and len(set(ids))==len(ids)
plan={"benchmarkId":"bfcl","benchmarkVersion":spec["release"]+"-inspect-evals-0.19.0","taskSet":"simple_python-first-5","protocol":"controlled-stack","task":"bfcl","taskRevision":str(task.version),"scorer":spec["scorer"],"policy":{**spec["policy"],"datasetRevision":spec["dataRevision"],"inspectEvalsVersion":spec["packageVersion"],"category":spec["category"],"selection":spec["selection"]},"source":spec["source"],"origin":"runner","frameworkVersion":spec["frameworkVersion"],"expected":[{"id":i,"epoch":1} for i in ids]}
Path("plan.json").write_text(json.dumps(plan,indent=2)+"\n")
logs=evaluate(task,model="openai-api/harnessary/harnessary-reference",sample_id=ids,epochs=1,temperature=0,max_tokens=256,max_connections=1,max_retries=0,retry_on_error=0,time_limit=60,fail_on_error=False,log_dir="logs",log_images=False)
assert len(logs)==1
paths=list(Path("logs").glob("*.eval"))
assert len(paths)==1
# The task must retain its upstream identity. Never infer expected samples from successful rows.
header=read_eval_log(str(paths[0]),header_only=True).eval
assert header.task.rsplit("/",1)[-1]=="bfcl" and str(header.task_version)==plan["taskRevision"]
plan["task"]=header.task
Path("plan.json").write_text(json.dumps(plan,indent=2)+"\n")
stack=json.loads(Path("stack.json").read_text())
run=inspect_convert(paths[0],plan,stack,include_outline=True)
Path("normalized.json").write_text(json.dumps(run,indent=2)+"\n")
