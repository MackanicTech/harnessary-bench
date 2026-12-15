"""Real detached-process recovery tests; local synthetic HTTP only."""
import contextlib
import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runner"))
import benchmark_suite as suite
import bench_runtime as runtime


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.bodies.append(body)
        time.sleep(self.server.delay)
        data = json.dumps({"choices": [{"message": {"role": "assistant", "content": "{}"}, "finish_reason": "stop"}],
                           "usage": {"prompt_tokens": 80, "completion_tokens": 4, "completion_tokens_details": {"reasoning_tokens": 1}}}).encode()
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers(); self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass


class RuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
        cls.server.bodies, cls.server.delay = [], .18
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close(); cls.thread.join()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        self.runs = []
        self.stack = {"name": "Synthetic endpoint", "execution": "undisclosed", "hosts": [],
                      "components": [{"id": "model", "kind": "model", "name": "fixture", "version": "test", "hostId": None, "config": {"apiModel": "fixture"}}], "edges": []}
        self.config = {"schemaVersion": 1, "selection": {"benchmarkIds": ["reasoning"]}, "recipes": [
            {"id": "fixture", "stack": self.stack, "apiModel": "fixture", "endpoint": f"http://127.0.0.1:{self.server.server_port}/v1"}],
            "settings": {"reasoning": {"caseLimit": 6, "timeoutSeconds": 3}}, "cellTimeoutSeconds": 20}

    def tearDown(self):
        for root in self.runs:
            if runtime.is_active(root):
                try:
                    runtime.request_control(root, "stop")
                except ValueError:
                    # The supervisor can commit its terminal state between
                    # the lock probe and the control request, before exiting.
                    if runtime.status(root)["state"] not in runtime.RUN_TERMINAL:
                        raise
                self.wait(root, lambda s: not s["supervisorActive"])
        self.temp.cleanup()

    def plan(self):
        path = self.root / "config.json"; path.write_text(json.dumps(self.config))
        return suite.compile_plan(path)

    def create(self, plan=None, **kwargs):
        path = runtime.create_run(plan or self.plan(), self.root / ("run-" + str(len(self.runs))), allow_over_budget=True, **kwargs)
        self.runs.append(path); return path

    def wait(self, root, predicate, timeout=15):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            state = runtime.status(root)
            if predicate(state):
                return state
            time.sleep(.05)
        self.fail("Timed out waiting for state: " + json.dumps(runtime.status(root)) + "\n" + (root / "supervisor.log").read_text())

    def test_detached_run_finishes_and_normalizes_without_account(self):
        root = self.create()
        result = runtime.launch(root)
        self.assertTrue(result["detached"])
        done = self.wait(root, lambda s: s["state"] == "completed")
        self.assertEqual(done["progress"]["completed"], 1)
        self.assertEqual(done["remainingEstimate"]["allSelectedSeconds"], 0)
        self.assertTrue(done["cells"][0]["metrics"])
        self.assertTrue((root / "suite-report.json").is_file())
        sys.path.insert(0, str(ROOT / "sdk"))
        from harnessary.artifacts import normalize
        rows, _ = normalize(root)
        self.assertEqual(len(rows), 1)
        before = len(self.server.bodies)
        runtime.launch(root, resume=True, foreground=True)
        self.assertEqual(len(self.server.bodies), before)

    def test_completed_resume_during_supervisor_exit_rechecks_results(self):
        from unittest.mock import patch
        root = self.create()
        runtime.launch(root, foreground=True)
        requests = len(self.server.bodies)
        # The supervisor publishes "completed" before the OS releases its lock.
        with runtime.exclusive(root):
            done = runtime.launch(root, resume=True, foreground=True)
            self.assertEqual(done["state"], "completed")
            with self.assertRaisesRegex(ValueError, "Run has ended"):
                runtime.request_control(root, "stop")
            with self.assertRaisesRegex(ValueError, "score-only"):
                runtime.launch(root, resume=True, score_only=True)
        # The lock may instead disappear between launch() and request_control().
        with patch.object(runtime, "is_active", side_effect=[True, False, False]):
            self.assertEqual(runtime.launch(root, resume=True)["state"], "completed")
        self.assertEqual(len(self.server.bodies), requests)
        (root / done["cells"][0]["resultPath"]).write_text("{}")
        with runtime.exclusive(root):
            with self.assertRaisesRegex(ValueError, "Completed result changed"):
                runtime.launch(root, resume=True)

    def test_pause_freezes_deadline_and_resume_reuses_completed_responses(self):
        root = self.create(); before = len(self.server.bodies)
        runtime.launch(root)
        self.wait(root, lambda s: s["cells"][0]["progress"].get("completed", 0) >= 1)
        runtime.request_control(root, "pause")
        paused = self.wait(root, lambda s: s["state"] == "paused")
        original = paused["activeSeconds"]; requests = len(self.server.bodies)
        time.sleep(.4)
        later = runtime.status(root)
        self.assertEqual(later["activeSeconds"], original)
        self.assertEqual(len(self.server.bodies), requests)
        runtime.request_control(root, "resume")
        done = self.wait(root, lambda s: s["state"] == "completed")
        self.assertGreaterEqual(done["cells"][0]["attemptCount"], 2)
        self.assertGreater(done["pausedSeconds"], .2)
        # Six completed samples, at most the single interrupted in-flight request repeated.
        self.assertLessEqual(len(self.server.bodies) - before, 7)
        self.assertGreaterEqual(done["activeSeconds"], 6 * self.server.delay)

    def test_save_exit_then_new_supervisor_resumes_same_plan(self):
        root = self.create(); runtime.launch(root)
        self.wait(root, lambda s: s["cells"][0]["progress"].get("completed", 0) >= 1)
        runtime.request_control(root, "stop")
        self.wait(root, lambda s: s["state"] == "stopped" and not s["supervisorActive"])
        before = runtime.status(root)["planSha256"]
        runtime.launch(root, resume=True)
        done = self.wait(root, lambda s: s["state"] == "completed")
        self.assertEqual(done["planSha256"], before)
        self.assertEqual(len(list((root / done["cells"][0]["cellId"] / "attempts").iterdir())), 2)

    @unittest.skipUnless(os.name == "posix", "POSIX crash injection")
    def test_supervisor_kill_cannot_leave_concurrent_checkpoint_writer(self):
        root = self.create(); launched = runtime.launch(root)
        self.wait(root, lambda s: s["cells"][0]["progress"].get("completed", 0) >= 1)
        os.kill(launched["pid"], signal.SIGKILL)
        self.wait(root, lambda s: not s["supervisorActive"])
        # Resume immediately: child lifetime lock/watchdog must prevent overlap.
        runtime.launch(root, resume=True)
        done = self.wait(root, lambda s: s["state"] == "completed")
        self.assertEqual(done["progress"]["failed"], 0)
        self.assertGreaterEqual(done["cells"][0]["attemptCount"], 2)

    def test_ready_only_retains_blocked_and_full_completion_unknown(self):
        self.config["selection"]["benchmarkIds"].append("upstream-livecodebench")
        plan = self.plan()
        with self.assertRaisesRegex(ValueError, "unmet prerequisites"):
            self.create(plan)
        root = self.create(plan, ready_only=True)
        value = runtime.status(root)
        self.assertEqual(value["progress"]["blocked"], 1)
        self.assertIsNone(value["remainingEstimate"]["allSelectedSeconds"])
        self.assertIn("upstream-livecodebench", value["remainingEstimate"]["blockedIds"])

    def test_changed_plan_fails_before_resume(self):
        root = self.create()
        plan = suite.read_json(root / "plan.json")
        plan["recipes"][0]["stack"]["components"][0]["version"] = "changed"
        runtime.atomic_json(root / "plan.json", plan)
        with self.assertRaisesRegex(ValueError, "changed"):
            runtime.status(root)

    def test_over_budget_work_is_not_a_successful_completion_estimate(self):
        row = {"state": "pending", "benchmarkId": "reasoning", "recipeId": "fixture",
               "estimate": {"knownSeconds": 100, "complete": True}, "timeoutSeconds": 10,
               "activeSeconds": 0, "progress": {}}
        value = runtime._remaining({"cells": [row]})
        self.assertEqual(value["knownSeconds"], 100)
        self.assertEqual(value["remainingActiveBudgetSeconds"], 10)
        self.assertEqual(value["overBudgetIds"], ["reasoning"])
        self.assertIsNone(value["readyCompletionSeconds"])
        self.assertIsNone(value["allSelectedSeconds"])
        # A matched successful measurement can replace a pessimistic assumption.
        observed = {**row, "state": "complete", "activeSeconds": 5}
        calibrated = runtime._remaining({"cells": [observed, row]})
        self.assertEqual(calibrated["readyCompletionSeconds"], 5)
        self.assertEqual(calibrated["overBudgetIds"], [])

    def test_controls_apply_in_order_and_score_only_rejects_live_generation(self):
        self.assertEqual(runtime._control_mode(["pause", "resume"]), (False, False))
        self.assertEqual(runtime._control_mode(["resume", "pause"]), (True, False))
        root = self.create(); runtime.launch(root)
        with self.assertRaisesRegex(ValueError, "Save and stop"):
            runtime.launch(root, resume=True, score_only=True)

    def test_promotion_crash_is_idempotent_but_mismatched_bytes_fail(self):
        root = self.create(); runtime.launch(root)
        done = self.wait(root, lambda s: s["state"] == "completed" and not s["supervisorActive"])
        row = done["cells"][0]
        attempt = root / row["cellId"] / "attempts" / "0001"
        runtime._promote(root, row, attempt, done["planSha256"])
        # Use replacement, not an in-place write through the promoted hardlink.
        runtime.atomic_json(root / row["cellId"] / "run.json", {"tampered": True})
        with self.assertRaisesRegex(ValueError, "differs"):
            runtime._promote(root, row, attempt, done["planSha256"])

    def test_save_resume_preserves_consumed_active_budget(self):
        self.config["cellTimeoutSeconds"] = 5
        original_delay = self.server.delay
        self.server.delay = .9
        self.addCleanup(setattr, self.server, "delay", original_delay)
        root = self.create(); runtime.launch(root)
        self.wait(root, lambda s: s["cells"][0]["progress"].get("completed", 0) >= 1)
        runtime.request_control(root, "stop")
        saved = self.wait(root, lambda s: s["state"] == "stopped" and not s["supervisorActive"])
        consumed = saved["cells"][0]["activeSeconds"]
        self.assertGreater(consumed, .9)
        time.sleep(.3)
        self.assertEqual(runtime.status(root)["cells"][0]["activeSeconds"], consumed)
        runtime.launch(root, resume=True)
        done = self.wait(root, lambda s: s["state"] == "completed-with-issues" and not s["supervisorActive"])
        self.assertEqual(done["cells"][0]["state"], "timed-out")
        self.assertEqual(done["cells"][0]["attemptCount"], 2)
        self.assertGreaterEqual(done["cells"][0]["activeSeconds"], 5)
        self.assertLess(done["cells"][0]["activeSeconds"], 5.8)
        self.assertIsNone(done["remainingEstimate"]["allSelectedSeconds"])

    def test_score_only_partial_run_blocks_missing_inference_then_explicit_retry_finishes(self):
        root = self.create(); runtime.launch(root)
        self.wait(root, lambda s: s["cells"][0]["progress"].get("completed", 0) >= 1)
        runtime.request_control(root, "stop")
        saved = self.wait(root, lambda s: s["state"] == "stopped" and not s["supervisorActive"])
        self.assertLess(saved["cells"][0]["progress"]["completed"], 6)
        requests = len(self.server.bodies)
        scored = runtime.launch(root, resume=True, foreground=True, score_only=True)
        self.assertEqual(scored["state"], "completed-with-issues")
        self.assertEqual(len(self.server.bodies), requests)
        self.assertEqual(scored["cells"][0]["state"], "failed")
        self.assertTrue(any("Scoring-only" in issue for issue in scored["cells"][0]["issues"]))
        self.assertGreaterEqual(scored["cells"][0]["progress"]["completed"], 1)
        runtime.launch(root, resume=True, retry_failed=True)
        done = self.wait(root, lambda s: s["state"] == "completed" and not s["supervisorActive"])
        self.assertEqual(done["cells"][0]["attemptCount"], 3)
        self.assertEqual(done["progress"]["completed"], 1)


if __name__ == "__main__":
    unittest.main()
