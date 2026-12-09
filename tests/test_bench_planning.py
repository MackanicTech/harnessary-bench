"""Standalone planning/probe/preparation behavior with local synthetic fixtures."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runner"))
import benchmark_suite as suite
import bench_config as config
import bench_doctor as doctor


class Endpoint(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.payloads.append({"get": self.path})
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.payloads.append(payload)
        if self.server.reject:
            self.send_response(400)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.server.delay:
            time.sleep(self.server.delay)
        usage = {"prompt_tokens": 42, "completion_tokens": 3, "completion_tokens_details": {"reasoning_tokens": 1}}
        if payload.get("stream"):
            events = [{"choices": [{"delta": {"content": "OK"}, "finish_reason": None}]},
                      {"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": usage}]
            raw = b"".join(b"data: " + json.dumps(item).encode() + b"\n\n" for item in events) + b"data: [DONE]\n\n"
            kind = "text/event-stream"
        else:
            message = {"content": '{"ok":true}' if payload.get("response_format") else "OK"}
            if payload.get("tools"):
                message["tool_calls"] = [{"id": "fixture", "type": "function", "function": {"name": "ping", "arguments": "{}"}}]
            choice = {"message": message, "finish_reason": "stop"}
            if "prompt" in payload:
                choice.update(text="fixture", logprobs={"token_logprobs": [None, -.4, -.2]})
            raw = json.dumps({"choices": [choice], "usage": usage}).encode()
            kind = "application/json"
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass


def ready_upstream(*args):
    return {"ready": True, "requirements": ["fixture"], "issues": [],
            "resolved": {"driver": "lm-eval", "frameworkVersion": "0.4.13", "taskDefinitionsSha256": "f" * 64}}


class PlanningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Endpoint)
        cls.server.payloads, cls.server.reject, cls.server.delay = [], False, 0
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "harnessary.json"
        self.endpoint = "http://127.0.0.1:" + str(self.server.server_port) + "/v1"
        with mock.patch.object(config, "detect_hardware", return_value={"id": "runner", "os": "fixture", "cpu": None, "ramMiB": None, "gpus": []}):
            config.init_config(self.path, self.endpoint, "fixture", "quick")
        self.server.payloads.clear()
        self.server.reject, self.server.delay = False, 0

    def tearDown(self):
        self.temp.cleanup()

    def edit(self, fn):
        value = json.loads(self.path.read_text())
        fn(value)
        self.path.write_text(json.dumps(value))

    def test_depths_keep_deterministic_task_selection_and_identity(self):
        a, b = config.load_config(self.path), config.load_config(self.path)
        self.assertEqual(a, b)
        self.assertEqual(a["settings"]["conversation"]["caseLimit"], 2)
        self.assertNotIn("depth", a)
        self.assertEqual(a["settings"]["conversation"]["depthSelection"]["version"], "1")
        plan = config.compile_config(self.path)
        self.assertEqual(len(plan["cells"]), 11)
        self.assertTrue(all(cell["preflight"]["ready"] for cell in plan["cells"]))
        full = config.load_config(self.path, "full")
        self.assertEqual(len(suite.select(full["selection"])), 33)
        self.assertEqual(full["settings"]["upstream-mmlu-pro"]["variant"], "full")
        self.assertGreater(full["settings"]["upstream-mmlu-pro"]["timeoutSeconds"], 9 * 3600)

    def test_explicit_selection_preserved_while_depth_changes(self):
        self.edit(lambda value: value.update(selection={"benchmarkIds": ["upstream-ifeval"]}))
        loaded = config.load_config(self.path, "standard")
        self.assertEqual(suite.select(loaded["selection"]), ["upstream-ifeval"])
        self.assertEqual(loaded["settings"]["upstream-ifeval"]["limit"], 64)
        self.assertEqual(loaded["settings"]["upstream-ifeval"]["variant"], "diagnostic")

    def test_full_refuses_sampling_and_recipe_override(self):
        self.edit(lambda value: value.update(settings={"upstream-ifeval": {"limit": 3, "variant": "diagnostic"}}))
        with self.assertRaisesRegex(ValueError, "Full depth"):
            config.load_config(self.path, "full")
        self.edit(lambda value: value.update(settings={"conversation": {"caseLimit": 1}}))
        with self.assertRaisesRegex(ValueError, "Full depth"):
            config.load_config(self.path, "full")
        self.edit(lambda value: value.update(settings={}))
        self.edit(lambda value: value["recipes"][0].update(settings={"limit": 3, "variant": "diagnostic"}))
        with self.assertRaisesRegex(ValueError, "Full depth"):
            config.load_config(self.path, "full")

    def test_blocked_and_deadline_work_is_not_a_completion_eta(self):
        self.edit(lambda value: value.update(selection={"benchmarkIds": ["conversation", "upstream-mmlu-pro"]}, cellTimeoutSeconds=5))
        with mock.patch("suite_upstream.preflight", return_value={"ready": False, "issues": ["missing evaluator"], "requirements": ["Install pinned evaluator"]}):
            plan = config.compile_config(self.path)
        summary = config.summarize_plan(plan)
        self.assertEqual(summary["readyCells"], 1)
        self.assertEqual(summary["blockedCells"], 1)
        self.assertIsNone(summary["successfulSuiteCompletionSeconds"])
        self.assertTrue(summary["deadlineLimitedCells"])
        self.assertNotIn("upstream-mmlu-pro", summary["readyEstimate"]["unknownIds"])

    def test_secret_environment_and_model_identity_are_guarded(self):
        with mock.patch.dict(os.environ, {"HARNESSARY_MODEL_API_KEY": "fixture-do-not-save", "HARNESSARY_MODEL": "other-model"}):
            with self.assertRaisesRegex(ValueError, "differs"):
                config.load_config(self.path)
            self.assertNotIn("fixture-do-not-save", self.path.read_text())
        self.edit(lambda value: value["recipes"][0]["settings"].update(apiKey="secret"))
        with self.assertRaisesRegex(ValueError, "credentials"):
            config.load_config(self.path)

    def test_doctor_performs_real_bounded_probes(self):
        result = doctor.doctor(config.load_config(self.path), timeout=1, max_seconds=10)
        self.assertTrue(result["ready"])
        names = {check["id"]: check for check in result["checks"]}
        self.assertEqual(names["streaming"]["status"], "passed")
        self.assertEqual(names["usage"]["measurement"]["reasoningTokens"], 1)
        self.assertEqual(names["concurrency"]["status"], "passed")
        self.assertEqual(names["tool_calls"]["status"], "passed")
        self.assertGreater(len(self.server.payloads), 4)

    def test_doctor_retains_missing_endpoint_as_blocked(self):
        self.server.reject = True
        result = doctor.doctor(config.load_config(self.path), timeout=1, max_seconds=3)
        self.assertFalse(result["ready"])
        self.assertEqual(result["blockedCount"], 11)
        self.assertEqual(len(self.server.payloads), 1)

    def test_doctor_offline_performs_no_endpoint_calls(self):
        result = doctor.doctor(config.load_config(self.path), probe=False)
        self.assertEqual(self.server.payloads, [])
        self.assertFalse(result["probesEnabled"])
        self.assertTrue(any(row["id"] == "endpoint" and row["status"] == "unknown" for row in result["checks"]))

    def test_doctor_does_not_treat_installed_package_as_prepared_data(self):
        self.edit(lambda value: value.update(selection={"benchmarkIds": ["upstream-ifeval"]}))
        with mock.patch.object(doctor, "preflight", side_effect=ready_upstream), mock.patch.object(doctor, "_cached_dataset_check", return_value={"ready": False, "status": "blocked", "message": "dataset not cached"}):
            result = doctor.doctor(config.load_config(self.path), probe=False)
        self.assertFalse(result["ready"])
        self.assertIn("dataset not cached", result["benchmarks"][0]["issues"])

    def test_offline_dataset_probe_blocks_import_time_downloads(self):
        wrapper = self.path.parent / "fake-interpreter"
        wrapper.write_text("#!" + sys.executable + "\n" + '''import importlib.metadata,json,sys,types,urllib.request
importlib.metadata.version=lambda _: '0.4.13'
class TaskManager:
 def __init__(self,**kwargs):pass
 def load(self,tasks):
  urllib.request.urlopen(''' + repr(self.endpoint) + ''',timeout=.5)
module=types.ModuleType('lm_eval.tasks');module.TaskManager=TaskManager
sys.modules['lm_eval']=types.ModuleType('lm_eval');sys.modules['lm_eval.tasks']=module
script=sys.argv[2];sys.argv=['-c']+sys.argv[3:]
exec(script)
''')
        wrapper.chmod(0o700)
        result = doctor._cached_dataset_check({"settings": {"pythonExecutable": str(wrapper), "tasks": ["mmlu_pro"]}}, {"id": "upstream-mmlu-pro", "defaultTasks": ["mmlu_pro"]}, timeout=2)
        self.assertFalse(result["ready"])
        self.assertEqual(self.server.payloads, [])

    def test_prepare_preview_never_installs_and_does_not_accept_terms(self):
        self.edit(lambda value: value.update(depth="standard"))
        with mock.patch.object(doctor, "_prepare_step", side_effect=AssertionError("preview executed a command")):
            report = doctor.prepare(self.path)
        self.assertFalse(report["execute"])
        operation = report["operations"][0]
        self.assertIn("==0.4.13", operation["requirement"])
        self.assertIn("api", operation["requirement"])
        self.assertIn("upstream-gpqa", operation["gatedDatasetsSkipped"])
        self.assertFalse((self.path.parent / ".harnessary").exists())

    def test_prepare_updates_interpreter_only_after_successful_checks(self):
        self.edit(lambda value: value.update(selection={"benchmarkIds": ["upstream-ifeval"]}))
        with mock.patch.object(doctor, "_prepare_step", return_value={"state": "complete", "exitCode": 0}) as prepare_step:
            report = doctor.prepare(self.path, execute=True, offline=True)
        for call in prepare_step.call_args_list:
            self.assertEqual(call.args[2]["HF_HUB_DISABLE_TELEMETRY"], "1")
            self.assertEqual(call.args[2]["DO_NOT_TRACK"], "1")
            self.assertEqual(call.args[2]["WANDB_MODE"], "disabled")
        self.assertTrue(report["configUpdated"])
        updated = json.loads(self.path.read_text())
        self.assertTrue(updated["settings"]["upstream-ifeval"]["pythonExecutable"].endswith("python.exe" if os.name == "nt" else "python"))
        self.assertIn("--no-index", report["operations"][0]["commands"][1])
        self.assertTrue(Path(report["receiptPath"]).is_file())

    def test_calibration_measures_concurrency_and_binds_recipe(self):
        self.server.delay = .015
        loaded = config.load_config(self.path)
        result = doctor.calibrate_concurrency(loaded, levels=(1, 2, 4), requests_per_level=8, max_seconds=10)
        self.assertEqual([row["concurrency"] for row in result["levels"]], [1, 2, 4])
        self.assertEqual(result["levels"][0]["completed"], 8)
        self.assertIn(result["recommendedConcurrency"], (2, 4))
        self.assertGreater(result["levels"][-1]["completedRequestsPerSecond"], result["levels"][0]["completedRequestsPerSecond"])
        upstream = copy.deepcopy(loaded)
        upstream["selection"] = {"benchmarkIds": ["upstream-ifeval"]}
        config.apply_calibration(upstream, result)
        self.assertEqual(upstream["settings"]["upstream-ifeval"]["concurrency"], result["recommendedConcurrency"])
        upstream["recipes"][0]["apiModel"] = "changed"
        with self.assertRaisesRegex(ValueError, "different recipe"):
            config.apply_calibration(upstream, result)

    def test_calibration_stops_after_failure_without_inventing_recommendation(self):
        self.server.reject = True
        result = doctor.calibrate_concurrency(config.load_config(self.path), levels=(1, 2), requests_per_level=2, max_seconds=5)
        self.assertEqual(len(result["levels"]), 1)
        self.assertIsNone(result["recommendedConcurrency"])
        self.assertEqual(result["levels"][0]["failures"], 2)

    def test_preparation_step_kills_timeout_and_redacts_private_log(self):
        path = self.path.parent / "prepare.log"
        report = doctor._prepare_step([sys.executable, "-c", "import os,time;print(os.environ['HF_TOKEN'],flush=True);time.sleep(10)"], self.path.parent, {**os.environ, "HF_TOKEN": "private-fixture-token"}, .1, path)
        self.assertEqual(report["state"], "timed-out")
        self.assertNotIn("private-fixture-token", path.read_text())
        self.assertIn("REDACTED", path.read_text())


if __name__ == "__main__":
    unittest.main()
