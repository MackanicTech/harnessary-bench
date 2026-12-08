"""Normalize a genuine local Harbor oracle calibration, never model capability."""
import importlib.metadata
import json
from pathlib import Path
import subprocess
import sys
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/"runner"))
from external_eval import harbor_convert
assert importlib.metadata.version("harbor")=="0.28.0"
root=Path(sys.argv[1])
paths=[p for p in root.glob("*/result.json") if p.is_file()]
assert len(paths)==1,"Expected one actual trial"
r=json.loads(paths[0].read_text())
assert r["task_name"]=="reference-arithmetic"
agent=r["agent_info"]
assert agent["name"]=="oracle" and agent.get("model_info") is None
host=json.loads(subprocess.check_output([sys.executable,str(ROOT/"runner/harnessary.py"),"detect"],text=True))
stack={"name":"Harbor Oracle container/verifier calibration (no model)","execution":"fully-local","hosts":[host],"components":[{"id":"oracle","kind":"harness","name":"Harbor Oracle (reference solution)","version":agent["version"],"hostId":host["id"],"config":{"externalAgent":"oracle","modelExecution":False}},{"id":"docker","kind":"environment","name":"Docker","version":subprocess.check_output(["docker","version","--format","{{.Server.Version}}"],text=True).strip(),"hostId":host["id"],"config":{}}],"edges":[{"from":"oracle","to":"docker","relation":"uses"}]}
plan={"benchmarkId":"harnessary-harbor-oracle-calibration","benchmarkVersion":"1","taskSet":"reference-arithmetic","protocol":"controlled-stack","task":"reference-arithmetic","taskRevision":"1","scorer":"reward","policy":{"agent":"oracle-reference-solution-no-model","taskChecksums":{"reference-arithmetic":r["task_checksum"]},"network":"no-network","environment":"docker","selection":"one original task","purpose":"verifier and importer calibration only"},"source":"https://github.com/MackanicTech/harnessary-bench","origin":"runner","frameworkVersion":"0.28.0","expected":[{"id":"reference-arithmetic","epoch":1,"directory":paths[0].parent.name}]}
run=harbor_convert(root,plan,stack)
assert run["metrics"][0]["value"]==100 and run["evidence"]["rows"][0][1]=="scored"
Path("normalized.json").write_text(json.dumps(run,indent=2)+"\n")
Path("plan.json").write_text(json.dumps(plan,indent=2)+"\n")
