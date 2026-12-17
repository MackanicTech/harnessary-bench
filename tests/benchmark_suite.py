"""Exercise suite lifecycle with real subprocesses and local synthetic HTTP only."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"runner"))
import benchmark_suite as suite
sys.path.insert(0,str(ROOT/"sdk"))
from harnessary.artifacts import normalize,check_all


def prepared_upstream(task_hash="a"*64):
    """A preflight receipt only: no installed evaluator or real dataset."""
    return {"ready": True, "requirements": ["Synthetic prepared evaluator"], "issues": [],
            "resolved": {"driver": "lm-eval", "executionMode": "generation", "version": "0.4.13",
                         "tasks": ["ifeval"], "taskDefinitionsSha256": task_hash,
                         "pythonExecutable": "/private/synthetic-evaluator/bin/python"}}

class Fixture(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.server.requests+=1
        self.send_response(503);self.send_header("Content-Length","0");self.end_headers()

class SuiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=ThreadingHTTPServer(("127.0.0.1",0),Fixture)
        cls.server.requests=0
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close();cls.thread.join()
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.stack={"name":"Synthetic test recipe","execution":"undisclosed","hosts":[],"components":[{"id":"model","kind":"model","name":"fixture","version":None,"hostId":None,"config":{"apiModel":"fixture"}}],"edges":[]}
        self.config={"schemaVersion":1,"selection":{"benchmarkIds":["conversation"]},"repeats":1,"rates":{"prefillTps":1000,"decodeTps":50,"source":"default"},"recipes":[{"id":"recipe-1","stack":self.stack,"modelComponent":"model","apiModel":"fixture","endpoint":"http://127.0.0.1:"+str(self.server.server_port)+"/v1","settings":{}}],"settings":{"conversation":{"caseLimit":1,"timeoutSeconds":1}}}
    def tearDown(self):self.temp.cleanup()
    def plan(self):
        p=self.root/"config.json";p.write_text(json.dumps(self.config))
        plan=suite.compile_plan(p);suite.write_json(self.root/"plan.json",plan);return plan
    def test_all_and_recipe_rotation_are_explicit(self):
        self.config["selection"]={"all":True};self.config["repeats"]=2
        second=copy.deepcopy(self.config["recipes"][0]);second["id"]="recipe-2";self.config["recipes"].append(second)
        plan=self.plan();self.assertEqual(len(plan["cells"]),132)
        self.assertEqual(plan["cells"][0]["recipeId"],"recipe-1")
        self.assertEqual(plan["cells"][66]["recipeId"],"recipe-2")
        self.assertEqual(len(plan["estimate"]["unknownIds"]),18)
    def test_invalid_recipe_endpoint_and_secrets_rejected(self):
        for field,value in [("endpoint","https://example.com/v1"),("settings",{"apiKey":"example"})]:
            config=copy.deepcopy(self.config);config["recipes"][0][field]=value
            p=self.root/"bad.json";p.write_text(json.dumps(config))
            with self.assertRaises(ValueError):suite.compile_plan(p)
    def test_run_failures_retained_resume_does_not_repeat_and_sdk_imports(self):
        plan=self.plan();dest=self.root/"results"
        before=self.server.requests
        report=suite.run_suite(self.root/"plan.json",dest)
        self.assertEqual(report["counts"]["complete"],1)
        self.assertEqual(self.server.requests,before+1)
        run=suite.read_json(dest/plan["cells"][0]["id"]/"run.json")
        self.assertEqual(run["metrics"][0]["value"],0)
        self.assertEqual(run["evidence"]["result"]["attempts"][0]["status"],"failed")
        resumed=suite.run_suite(self.root/"plan.json",dest,True)
        self.assertEqual(resumed["counts"]["complete"],1);self.assertEqual(self.server.requests,before+1)
        rows,notes=normalize(dest);self.assertEqual(len(check_all(rows)),1);self.assertIn("complete",notes[0])
        code="import {validateRun} from './lib/core.mjs';import {validateEvidence} from './lib/evidence.mjs';let s='';for await(const c of process.stdin)s+=c;const r=JSON.parse(s);console.log(JSON.stringify([...validateRun(r),...validateEvidence(r)]))"
        checked=subprocess.run(["node","--input-type=module","-e",code],input=json.dumps(run),text=True,capture_output=True,cwd=ROOT)
        self.assertEqual(checked.returncode,0,checked.stderr);self.assertEqual(json.loads(checked.stdout),[])
        altered=copy.deepcopy(run);altered["metrics"][0]["value"]=100
        checked=subprocess.run(["node","--input-type=module","-e",code],input=json.dumps(altered),text=True,capture_output=True,cwd=ROOT)
        self.assertTrue(json.loads(checked.stdout))
        altered=copy.deepcopy(run);altered["evidence"]["recipeSha256"]="f"*64
        checked=subprocess.run(["node","--input-type=module","-e",code],input=json.dumps(altered),text=True,capture_output=True,cwd=ROOT)
        self.assertEqual(checked.returncode,0,checked.stderr)
        self.assertTrue(any("recipe" in issue["message"].lower() for issue in json.loads(checked.stdout)))
        altered=copy.deepcopy(run);altered["stack"]["components"][0]["config"]["quantization"]="changed-after-run"
        checked=subprocess.run(["node","--input-type=module","-e",code],input=json.dumps(altered),text=True,capture_output=True,cwd=ROOT)
        self.assertEqual(checked.returncode,0,checked.stderr)
        self.assertTrue(any("recipe" in issue["message"].lower() for issue in json.loads(checked.stdout)))
    def test_changed_completed_result_blocks_resume(self):
        plan=self.plan();dest=self.root/"results";suite.run_suite(self.root/"plan.json",dest)
        path=dest/plan["cells"][0]["id"]/"run.json";path.write_bytes(path.read_bytes()+b" ")
        with self.assertRaisesRegex(ValueError,"changed"):suite.run_suite(self.root/"plan.json",dest,True)
    def test_interrupted_cells_are_preserved(self):
        plan=self.plan();dest=self.root/"results";dest.mkdir();suite.write_json(dest/"plan.json",plan)
        (dest/plan["cells"][0]["id"]).mkdir()
        before=self.server.requests
        report=suite.run_suite(self.root/"plan.json",dest,True)
        self.assertEqual(report["counts"]["interrupted"],1);self.assertEqual(self.server.requests,before)
    def test_blocked_upstream_is_never_silently_omitted(self):
        self.config["selection"]={"benchmarkIds":["upstream-livecodebench"]}
        plan=self.plan();dest=self.root/"results";report=suite.run_suite(self.root/"plan.json",dest)
        self.assertEqual(len(report["cells"]),1);self.assertEqual(report["counts"]["blocked"],1)
        self.assertTrue(report["cells"][0]["issues"])
    def test_plan_changes_and_output_overwrites_fail_closed(self):
        plan=self.plan()
        with self.assertRaises(ValueError):suite.write_json(self.root/"plan.json",plan)
        changed=copy.deepcopy(plan);changed["runnerSha256"]="0"*64
        with self.assertRaises(ValueError):suite.check_plan(changed)
        changed=copy.deepcopy(plan);changed["catalogSha256"]="0"*64
        with self.assertRaises(ValueError):suite.check_plan(changed)
        changed=copy.deepcopy(plan);changed["cells"][0]["id"]="../escape"
        with self.assertRaises(ValueError):suite.check_plan(changed)
    def test_stale_lock_requires_explicit_resolution(self):
        plan=self.plan();dest=self.root/"results";dest.mkdir();suite.write_json(dest/"plan.json",plan);(dest/".running").write_text("0")
        with self.assertRaisesRegex(ValueError,"locked"):suite.run_suite(self.root/"plan.json",dest,True)

    def test_invalid_native_settings_are_rejected_before_any_request(self):
        cases = [("conversation", {"caseLimit": 0}), ("conversation", {"caseLimit": 9}),
                 ("conversation", {"caseLimit": None}), ("conversation", {"repeats": 6}),
                 ("structured-output", {"structuredModes": ["json", "json"]}),
                 ("tool-use", {"maxToolCalls": 1}), ("reasoning", {"maxTokens": 0}),
                 ("perf-context", {"contexts": [512, 512]}),
                 ("perf-context", {"contexts": [512, 2048], "durationSeconds": 1}),
                 ("perf-decode", {"concurrency": [0]})]
        before = self.server.requests
        with mock.patch("socket.create_connection", side_effect=AssertionError("Unexpected request during planning")):
            for benchmark, settings in cases:
                with self.subTest(benchmark=benchmark, settings=settings):
                    config = copy.deepcopy(self.config)
                    config["selection"] = {"benchmarkIds": [benchmark]}
                    config["settings"] = {benchmark: settings}
                    path = self.root / "invalid-native.json"
                    path.write_text(json.dumps(config))
                    with self.assertRaises(ValueError):
                        suite.compile_plan(path)
        self.assertEqual(self.server.requests, before)

    def test_case_limit_changes_frozen_cell_estimate_and_status_uses_it(self):
        one = self.plan()
        config = copy.deepcopy(self.config)
        config["settings"]["conversation"]["caseLimit"] = 8
        path = self.root / "eight-config.json"
        path.write_text(json.dumps(config))
        eight = suite.compile_plan(path)
        self.assertEqual(one["cells"][0]["estimate"]["calls"], 4)
        self.assertEqual(eight["cells"][0]["estimate"]["calls"], 32)
        self.assertAlmostEqual(eight["cells"][0]["estimate"]["totalSeconds"], 8 * one["cells"][0]["estimate"]["totalSeconds"])
        self.assertEqual(one["estimate"]["knownSeconds"], one["cells"][0]["estimate"]["knownSeconds"])
        dest = self.root / "pending"
        dest.mkdir()
        suite.write_json(dest / "plan.json", one)
        report = suite.suite_status(dest)
        self.assertEqual(report["remainingEstimate"]["seconds"], one["cells"][0]["estimate"]["knownSeconds"])
        self.assertTrue(report["remainingEstimate"]["complete"])

    def test_blocked_preflight_cannot_become_runnable_without_new_plan(self):
        self.config["selection"] = {"benchmarkIds": ["upstream-ifeval"]}
        blocked = {"ready": False, "requirements": ["Prepared evaluator"], "issues": ["Evaluator is missing"]}
        with mock.patch("suite_upstream.preflight", return_value=blocked):
            plan = self.plan()
        cell = plan["cells"][0]
        self.assertFalse(cell["preflight"]["ready"])
        self.assertIsNone(cell["externalIdentitySha256"])
        with mock.patch("suite_upstream.preflight", return_value=prepared_upstream()) as now_ready, mock.patch.object(suite.subprocess, "Popen") as spawn:
            observed = suite.preflight_cell(plan, cell)
            self.assertFalse(observed["ready"])
            self.assertTrue(any("new plan" in issue for issue in observed["issues"]))
            report = suite.run_suite(self.root / "plan.json", self.root / "blocked-results")
            self.assertEqual(report["counts"]["blocked"], 1)
            now_ready.assert_not_called()
            spawn.assert_not_called()

    def test_prepared_upstream_identity_is_frozen_and_child_rejects_drift(self):
        self.config["selection"] = {"benchmarkIds": ["upstream-ifeval"]}
        prepared = prepared_upstream()
        with mock.patch("suite_upstream.preflight", return_value=prepared):
            plan = self.plan()
        cell = plan["cells"][0]
        self.assertEqual(cell["settings"]["taskDefinitionsSha256"], "a" * 64)
        self.assertEqual(cell["externalIdentitySha256"], suite.digest(prepared["resolved"]))
        with mock.patch("suite_upstream.preflight", return_value=prepared) as unchanged:
            self.assertTrue(suite.preflight_cell(plan, cell)["ready"])
            self.assertEqual(unchanged.call_args.args[1]["settings"]["taskDefinitionsSha256"], "a" * 64)
        dest = self.root / "drifted-child"
        dest.mkdir()
        with mock.patch("suite_upstream.preflight", return_value=prepared_upstream("b" * 64)), mock.patch("suite_upstream.execute_upstream", side_effect=AssertionError("Drifted evaluator must not run")) as execute:
            with self.assertRaisesRegex(ValueError, "frozen plan"):
                suite.execute_cell(self.root / "plan.json", cell["id"], dest)
            execute.assert_not_called()
        diagnostic = suite.read_json(dest / "adapter-error.json")
        self.assertEqual(diagnostic["state"], "blocked")
        self.assertEqual(diagnostic["reason"], "frozen-prerequisite-mismatch")
        self.assertTrue(any("identities changed" in issue for issue in diagnostic["issues"]))
        self.assertFalse((dest / "run.json").exists())

    def test_upstream_parent_timeout_allows_adapter_cleanup_unless_explicit(self):
        self.config["selection"] = {"benchmarkIds": ["upstream-ifeval"]}
        for settings, global_timeout, expected in (({}, None, 3615), ({"timeoutSeconds": 4200}, None, 4215), ({"timeoutSeconds": 4200}, 35, 35)):
            with self.subTest(settings=settings, global_timeout=global_timeout):
                config = copy.deepcopy(self.config)
                config["settings"] = {"upstream-ifeval": settings}
                if global_timeout is not None:
                    config["cellTimeoutSeconds"] = global_timeout
                path = self.root / "timeout-config.json"
                path.write_text(json.dumps(config))
                with mock.patch("suite_upstream.preflight", return_value=prepared_upstream()):
                    plan = suite.compile_plan(path)
                self.assertEqual(plan["cells"][0]["timeoutSeconds"], expected)

    def test_archived_status_uses_old_frozen_estimate_and_recomputed_receipt_digest(self):
        self.config["repeats"] = 2
        archived = self.plan()
        archived["catalogSha256"] = "1" * 64
        archived["runnerSha256"] = "2" * 64
        archived["catalogVersion"] = "archived-test-version"
        dest = self.root / "archived"
        dest.mkdir()
        suite.write_json(dest / "plan.json", archived)
        first = archived["cells"][0]
        folder = dest / first["id"]
        folder.mkdir()
        suite.write_json(folder / "receipt.json", {"cellId": first["id"], "planSha256": suite.digest(archived),
                                                  "state": "blocked", "issues": ["Archived prerequisite state"]})
        with self.assertRaises(ValueError):
            suite.check_plan(archived)
        report = suite.suite_status(dest)
        self.assertEqual(report["planSha256"], suite.digest(archived))
        self.assertEqual(report["counts"]["blocked"], 1)
        self.assertEqual(report["counts"]["pending"], 1)
        self.assertEqual(report["remainingEstimate"]["seconds"], archived["cells"][1]["estimate"]["knownSeconds"])

    def test_normalized_upstream_keeps_operational_paths_in_private_adapter_report(self):
        import suite_upstream as upstream
        self.config["selection"] = {"benchmarkIds": ["upstream-ifeval"]}
        private = str(self.root / "private-operator-data")
        self.config["settings"] = {"upstream-ifeval": {"pythonExecutable": private + "/python",
                                   "sourceCheckout": private + "/source", "datasetFile": private + "/dataset.jsonl",
                                   "samplesFile": private + "/samples.json", "taskPath": private + "/tasks",
                                   "dataRoot": private + "/data", "apiKeyEnv": "FIXTURE_API_KEY"}}
        prepared = prepared_upstream()
        prepared["resolved"]["pythonExecutable"] = private + "/python"
        with mock.patch("suite_upstream.preflight", return_value=prepared):
            plan = self.plan()
        cell = plan["cells"][0]
        config = suite.cell_config(plan, cell)
        settings = upstream._public_settings(upstream.BENCHMARKS["upstream-ifeval"], config, prepared["resolved"])
        timestamp = suite.stamp()
        result = {"schemaVersion": 1, "kind": "upstream", "benchmarkId": "upstream-ifeval", "protocolVersion": "1",
                  "startedAt": timestamp, "finishedAt": timestamp, "status": "completed", "settings": settings,
                  "metrics": [{"id": "ifeval/prompt_level_strict_acc", "value": .75, "unit": "fraction", "method": "synthetic upstream aggregate", "sampleSize": 541}],
                  "attempts": [], "artifacts": [], "stages": [{"argv": [private + "/python", private + "/evaluate.py"], "cwd": private}],
                  "provenance": {"resolved": prepared["resolved"], "providerConfig": {"path": private}}}
        run = suite.normalized_run(plan, cell, result)
        # JSON escapes backslashes in Windows paths, including path prefixes.
        encoded_private = json.dumps(private)[1:-1]
        self.assertIn(encoded_private, json.dumps(result))
        self.assertNotIn(encoded_private, json.dumps(run))
        self.assertNotIn("FIXTURE_API_KEY", json.dumps(run))
        self.assertNotIn("stages", run["evidence"]["result"])
        self.assertNotIn("provenance", run["evidence"]["result"])
        self.assertEqual(run["benchmark"]["constraints"]["settings"], settings)
        self.assertEqual(run["evidence"]["resultSha256"], suite.digest(run["evidence"]["result"]))
        code = "import {validateRun} from './lib/core.mjs';import {validateEvidence} from './lib/evidence.mjs';let s='';for await(const c of process.stdin)s+=c;const r=JSON.parse(s);console.log(JSON.stringify([...validateRun(r),...validateEvidence(r)]))"
        checked = subprocess.run(["node", "--input-type=module", "-e", code], input=json.dumps(run), text=True, capture_output=True, cwd=ROOT)
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertEqual(json.loads(checked.stdout), [])

    def test_failed_adapter_details_and_timeout_outcomes_are_retained(self):
        self.config["selection"] = {"benchmarkIds": ["upstream-ifeval"]}
        with mock.patch("suite_upstream.preflight", return_value=prepared_upstream()):
            plan = self.plan()
        before = self.server.requests
        for outcome, expected_reason in (("failed", "adapter-exit"), ("timed-out", "upstream-stage-deadline")):
            with self.subTest(outcome=outcome):
                detail = "Synthetic evaluator stage " + outcome
                payload = {"schemaVersion": 1, "kind": "upstream", "benchmarkId": "upstream-ifeval", "status": outcome,
                           "error": detail, "stages": [{"name": "evaluate", "status": outcome, "exitCode": 17}]}
                def spawn(argv, **kwargs):
                    output = Path(argv[argv.index("--output-dir") + 1])
                    suite.write_json(output / "adapter-result.json", payload)
                    process = mock.Mock()
                    process.wait.return_value = 17
                    return process
                dest = self.root / ("result-" + outcome)
                with mock.patch.object(suite.subprocess, "Popen", side_effect=spawn) as child:
                    report = suite.run_suite(self.root / "plan.json", dest)
                child.assert_called_once()
                row = report["cells"][0]
                self.assertEqual(row["state"], outcome)
                self.assertEqual(row["reason"], expected_reason)
                self.assertEqual(row["issues"], [detail])
                folder = dest / plan["cells"][0]["id"]
                self.assertEqual(suite.read_json(folder / "adapter-result.json"), payload)
                self.assertFalse((folder / "run.json").exists())
        self.assertEqual(self.server.requests, before)

    def test_capped_history_keeps_successful_completion_unknown(self):
        self.config["repeats"] = 2
        plan = self.plan()
        dest = self.root / "capped-history"
        dest.mkdir()
        suite.write_json(dest / "plan.json", plan)
        first = plan["cells"][0]
        folder = dest / first["id"]
        folder.mkdir()
        suite.write_json(folder / "receipt.json", {"cellId": first["id"], "planSha256": suite.digest(plan),
                                                  "state": "timed-out", "wallMs": 1000, "issues": []})
        report = suite.suite_status(dest)
        self.assertEqual(report["remainingEstimate"]["seconds"], 1)
        self.assertIsNone(report["remainingEstimate"]["totalSeconds"])
        self.assertFalse(report["remainingEstimate"]["complete"])
        self.assertEqual(report["remainingEstimate"]["completionUnknownIds"], ["conversation"])

    def test_suite_init_writes_unknown_inventory_without_requests(self):
        path = self.root / "starter-stack.json"
        before = self.server.requests
        endpoint = self.config["recipes"][0]["endpoint"]
        with mock.patch("socket.create_connection", side_effect=AssertionError("Initialization must not contact an endpoint")):
            self.assertEqual(suite.main(["suite-init", "--api-model", "fixture", "--endpoint", endpoint, "--output", str(path)]), 0)
        stack = suite.read_json(path)
        self.assertEqual(stack["execution"], "undisclosed")
        self.assertEqual(stack["hosts"], [])
        self.assertEqual({component["kind"] for component in stack["components"]}, {"model", "engine"})
        self.assertTrue(all(component["version"] is None and component["hostId"] is None for component in stack["components"]))
        self.assertEqual(stack["components"][0]["config"]["apiModel"], "fixture")
        self.assertEqual(stack["components"][1]["config"]["identityStatus"], "not inventoried")
        self.assertEqual(self.server.requests, before)

if __name__=="__main__":unittest.main()
