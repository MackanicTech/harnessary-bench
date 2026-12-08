"""Harbor result-format fixture. Not a real upstream execution."""
import json,os,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/"runner"))
import external_eval as e
def main():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);(root/"task-one").mkdir()
        data={"task_name":"task-1","config":{"agent":{"name":"fixture-agent","model_name":"fixture-model"}},"verifier_result":{"rewards":{"reward":1.0}},"agent_result":{"n_input_tokens":12,"n_output_tokens":3},"started_at":"2026-12-04T00:00:00Z","finished_at":"2026-12-04T00:00:01Z","private_prompt":"do not retain"}
        (root/"task-one"/"result.json").write_text(json.dumps(data))
        stack=json.loads((ROOT/"examples/stack-template.json").read_text());stack["components"][0]["config"]["externalModel"]="fixture-model"
        stack["components"].append({"id":"agent","kind":"harness","name":"fixture agent","version":"1","hostId":None,"config":{"externalAgent":"fixture-agent"}})
        plan={"benchmarkId":"harbor-fixture","benchmarkVersion":"1","taskSet":"fixture","protocol":"controlled-stack","task":"fixture","taskRevision":"1","scorer":"reward","policy":{"network":"off","selection":"declared"},"source":"https://github.com/harbor-framework/harbor","origin":"external","frameworkVersion":"fixture-v1","expected":[{"id":"task-1","epoch":1,"directory":"task-one"},{"id":"task-2","epoch":1,"directory":"task-two"}]}
        run=e.harbor_convert(root,plan,stack)
        assert run["metrics"][0]["value"]==50
        assert run["evidence"]["rows"][1][1]=="missing"
        assert "do not retain" not in json.dumps(run)
        target=os.environ.get("HARNESSARY_EXTERNAL_TEST_RESULT")
        if target:Path(target).write_text(json.dumps(run))
if __name__=="__main__":main()
