"""Synthetic report conversion fixture. No native measurements or publishable results."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parent.parent
def main():
    with tempfile.TemporaryDirectory() as d:
        root=Path(d); model=root/"private-model.gguf";model.write_bytes(b"fixture-not-a-model")
        stack=json.loads((ROOT/"examples/stack-template.json").read_text())
        engine=next(c for c in stack["components"] if c["kind"]=="engine");engine.update(name="llama.cpp",version="abc1234")
        (root/"stack.json").write_text(json.dumps(stack))
        report=[{"build_commit":"abc1234","build_number":1,"cpu_info":"fixture","gpu_info":"","backends":"CPU","model_filename":"/private/location/model.gguf","model_type":"fixture","model_size":model.stat().st_size,"model_n_params":100,"n_threads":2,"n_prompt":128,"n_gen":0,"n_depth":0,"test_time":"2026-12-04T00:00:00Z","samples_ns":[1000000000,2000000000],"samples_ts":[128,64]},
                {"build_commit":"abc1234","model_size":model.stat().st_size,"model_n_params":100,"n_threads":2,"n_prompt":0,"n_gen":32,"n_depth":0,"test_time":"2026-12-04T00:00:01Z","samples_ns":[1000000000,1000000000],"samples_ts":[32,32]}]
        (root/"report.json").write_text(json.dumps(report))
        subprocess.run([sys.executable,str(ROOT/"runner/harnessary.py"),"llama-bench-import","--report",str(root/"report.json"),"--stack",str(root/"stack.json"),"--model-file",str(model),"--confirm-report-host","--output-dir",str(root/"out")],check=True)
        runs=[json.loads(p.read_text()) for p in sorted((root/"out").glob("*.json"))]
        assert len(runs)==2 and runs[0]["metrics"][0]["value"]==96 and runs[1]["metrics"][0]["value"]==32
        assert "/private/location" not in json.dumps(runs)
        assert runs[0]["benchmark"]["constraints"]!=runs[1]["benchmark"]["constraints"]
        target=os.environ.get("HARNESSARY_NATIVE_TEST_RESULT")
        if target: Path(target).write_text(json.dumps(runs),encoding="utf-8")
if __name__=="__main__":main()
