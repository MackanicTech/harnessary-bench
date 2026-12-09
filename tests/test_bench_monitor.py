"""Local monitor and dashboard qualification with constructed state, never a model."""
import copy
import http.client
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runner"))
import bench_monitor
import bench_dashboard


def state():
    return {"format": "harnessary-status-v1", "runId": "constructed-run", "state": "running", "currentCellId": "ifeval",
            "elapsedSeconds": 100, "activeSeconds": 60, "pausedSeconds": 40,
            "progress": {"completed": 1, "total": 3, "blocked": 1, "failed": 0, "pending": 0},
            "remainingEstimate": {"readySeconds": 12, "allSelectedSeconds": None, "unknownIds": ["gpqa"]},
            "telemetry": {"available": False, "gpus": []},
            "cells": [{"cellId": "done", "benchmarkId": "conversation", "recipeId": "fixture", "state": "complete", "activeSeconds": 3},
                      {"cellId": "ifeval", "benchmarkId": "upstream-ifeval", "recipeId": "fixture", "state": "running", "activeSeconds": 57,
                       "progress": {"completed": 501, "total": 541, "phase": "generation"}},
                      {"cellId": "gpqa", "benchmarkId": "upstream-gpqa", "recipeId": "fixture", "state": "blocked", "issues": ["Dataset authentication required"]}]}


class MonitorTests(unittest.TestCase):
    def test_progress_keeps_blocked_denominator_and_unknown_completion(self):
        rendered = bench_monitor.render_status(state(), 180)
        self.assertIn("1/3 completed (33%)", rendered)
        self.assertIn("1 blocked", rendered)
        self.assertIn("Known ready work: 12s + unestimated stages", rendered)
        self.assertIn("Successful completion of every selected benchmark: unknown", rendered)
        self.assertIn("501/541", rendered)
        self.assertIn("GPU utilization / memory: unavailable", rendered)
        self.assertNotIn("tok/s", rendered)

    def test_piped_monitor_takes_one_snapshot_without_starting_or_controlling_run(self):
        snapshot = state()
        runtime = types.SimpleNamespace(status=mock.Mock(return_value=snapshot), request_control=mock.Mock())
        output = io.StringIO()
        with mock.patch.object(bench_monitor, "_runtime", return_value=runtime):
            observed = bench_monitor.monitor("unused", stream=output)
        self.assertEqual(observed, snapshot)
        runtime.status.assert_called_once_with("unused")
        runtime.request_control.assert_not_called()
        self.assertIn("501/541", output.getvalue())
        self.assertNotIn("\x1b", output.getvalue())

    def test_checkpoint_token_counts_and_stale_gpu_are_visible_without_inventing_decode_rate(self):
        snapshot = state()
        snapshot["cells"][1]["progress"].update(promptTokens=120, completionTokens=80, reasoningTokens=None)
        snapshot["telemetry"] = {"available": True, "stale": True, "gpus": [{"name": "Constructed GPU", "utilizationPercent": 90, "memoryUsedMiB": 4096, "memoryTotalMiB": 8192}]}
        rendered = bench_monitor.render_status(snapshot, 180)
        self.assertIn("input 120, output 80, reasoning unknown", rendered)
        self.assertIn("last observation", rendered)
        self.assertNotIn("tok/s", rendered)
        public = bench_dashboard.public_snapshot(snapshot)
        self.assertEqual(public["cells"][1]["progress"]["tokens"], {"input": 120, "output": 80, "reasoning": None})

    def test_detach_does_not_cancel_and_save_requests_durable_stop(self):
        runtime = types.SimpleNamespace(status=mock.Mock(side_effect=[state(), {**state(), "state": "stopped"}]), request_control=mock.Mock())
        output = io.StringIO()
        output.isatty = lambda: True
        with mock.patch.object(bench_monitor, "_runtime", return_value=runtime), mock.patch.object(sys.stdin, "isatty", return_value=True), mock.patch.object(bench_monitor, "_keyboard", return_value=mock.MagicMock()), mock.patch.object(bench_monitor, "_key", return_value="s"):
            bench_monitor.monitor("fixture", stream=output)
        runtime.request_control.assert_called_once_with("fixture", "stop")
        runtime.status.reset_mock(side_effect=True)
        runtime.status.return_value = state()
        runtime.request_control.reset_mock()
        with mock.patch.object(bench_monitor, "_runtime", return_value=runtime), mock.patch.object(sys.stdin, "isatty", return_value=True), mock.patch.object(bench_monitor, "_keyboard", return_value=mock.MagicMock()), mock.patch.object(bench_monitor, "_key", return_value="q"):
            bench_monitor.monitor("fixture", stream=output)
        runtime.request_control.assert_not_called()

    def test_terminal_escapes_and_credential_echo_are_not_rendered(self):
        snapshot = state()
        snapshot["runId"] = "\x1b[2Jprivate-test-key"
        with mock.patch.dict(os.environ, {"HARNESSARY_MODEL_API_KEY": "private-test-key"}):
            rendered = bench_monitor.render_status(snapshot)
        self.assertNotIn("\x1b", rendered)
        self.assertNotIn("private-test-key", rendered)
        self.assertIn("[redacted]", rendered)

    def test_diagnose_preserves_unknowns_and_explains_budget_mismatch(self):
        snapshot = state()
        snapshot["cells"][1].update({"estimate": {"knownSeconds": 32400}, "timeoutSeconds": 3600})
        snapshot["telemetry"] = {"available": True, "gpus": [{"utilizationPercent": 1}]}
        report = bench_monitor.diagnose("unused", snapshot=snapshot)
        codes = {f["code"] for f in report["findings"]}
        self.assertIn("estimate-exceeds-budget", codes)
        self.assertIn("unmet-prerequisites", codes)
        self.assertIn("completion-time-unknown", codes)
        self.assertNotIn("low-observed-gpu-utilization", codes)
        self.assertIn("prefill", report["unknownStages"])
        self.assertEqual(report["measuredStages"], [])

    def test_gpu_diagnosis_needs_measured_span_and_does_not_assert_scheduling_cause(self):
        snapshot = state()
        snapshot["telemetry"] = {"available": True, "samples": [{"utilizationPercent": 20, "phase": "generation", "elapsedSeconds": i * 3} for i in range(5)]}
        report = bench_monitor.diagnose("unused", snapshot=snapshot)
        finding = next(f for f in report["findings"] if f["code"] == "low-observed-gpu-utilization")
        self.assertEqual(finding["evidence"]["observedSpanSeconds"], 12)
        self.assertIn("do not identify scheduling", finding["action"])

    def test_native_gpu_history_requires_phase_labels_and_keeps_devices_separate(self):
        snapshot = state()
        history = [{"gpus": [{"index": "0", "utilizationPercent": 20}, {"index": "1", "utilizationPercent": 99}], "elapsedSeconds": i * 3} for i in range(5)]
        snapshot["telemetry"] = {"available": True, "history": history}
        report = bench_monitor.diagnose("unused", snapshot=snapshot)
        self.assertFalse(any(f["code"] == "low-observed-gpu-utilization" for f in report["findings"]))
        for row in history:
            row["phase"] = "generation"
        report = bench_monitor.diagnose("unused", snapshot=snapshot)
        low = [f for f in report["findings"] if f["code"] == "low-observed-gpu-utilization"]
        self.assertEqual(len(low), 1)
        self.assertEqual(low[0]["evidence"]["id"], "0")

    def test_history_ignores_symlink_run_and_does_not_export_paths_or_settings(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            run = root / "a"; run.mkdir(); (run / "plan.json").write_text("{}")
            sibling = root / "b"; sibling.mkdir(); (sibling / "plan.json").write_text("{}")
            (root / "symlink").symlink_to(sibling, target_is_directory=True)
            snapshot = state()
            snapshot.update({"endpoint": "http://secret/path", "root": str(root), "settings": {"secret": "do-not-export"}})
            runtime = types.SimpleNamespace(status=mock.Mock(return_value=snapshot))
            with mock.patch.object(bench_monitor, "_runtime", return_value=runtime):
                rows = bench_monitor.history(run)
            self.assertEqual(len(rows), 2)
            encoded = json.dumps(rows)
            self.assertNotIn("do-not-export", encoded)
            self.assertNotIn(str(root), encoded)

    def test_private_log_tail_is_bounded_and_sanitized_only_on_request(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            snapshot = state()
            snapshot["cells"][1]["attemptCount"] = 1
            attempt = root / "ifeval" / "attempts" / "0001"
            attempt.mkdir(parents=True)
            (attempt / "process.log").write_text("earlier\n" * 6000 + "\x1b[2Jfixture-private-key\nlast line\n")
            with mock.patch.dict(os.environ, {"HARNESSARY_MODEL_API_KEY": "fixture-private-key"}):
                tail = bench_monitor.tail_logs(root, snapshot=snapshot, lines=2)
            self.assertEqual(tail["path"], "ifeval/attempts/0001/process.log")
            self.assertEqual(len(tail["lines"]), 2)
            self.assertIn("[redacted]", tail["lines"][0])
            self.assertNotIn("\x1b", tail["lines"][0])
            self.assertEqual(tail["lines"][1], "last line")


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = state()
        self.snapshot.update({"endpoint": "http://localhost/private", "apiKey": "concealed", "planPath": "/private/plan.json", "response": "private model response"})
        self.runtime = types.SimpleNamespace(status=mock.Mock(return_value=self.snapshot),
                                             events=mock.Mock(return_value=[{"seq": 1, "type": "cell-started", "cellId": "ifeval", "time": "2026-01-01T00:00:00Z", "details": {"phase": "generation", "prompt": "private prompt", "apiKey": "concealed", "path": "/private/output"}}]))
        self.patch = mock.patch.object(bench_dashboard, "_runtime", return_value=self.runtime)
        self.patch.start()
        self.server = bench_dashboard.make_server("unused")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True); self.thread.start()

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join(timeout=2)
        self.patch.stop()

    def request(self, path, method="GET", headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        conn.request(method, path, headers=headers or {})
        response = conn.getresponse(); body = response.read(); result = response.status, dict(response.headers), body
        conn.close()
        return result

    def test_snapshot_is_readable_and_allowlist_does_not_leak_private_evidence(self):
        code, headers, body = self.request("/api/status")
        self.assertEqual(code, 200)
        data = json.loads(body)
        self.assertEqual(data["cells"][1]["progress"]["completed"], 501)
        self.assertNotIn(b"private", body)
        self.assertNotIn(b"concealed", body)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        code, _, body = self.request("/api/events?after=0")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["events"][0]["details"], {"phase": "generation"})

    def test_cross_origin_rebinding_and_write_requests_are_rejected(self):
        cases = [("GET", {"Origin": "https://evil.example"}, 403),
                 ("GET", {"Host": "evil.example"}, 403),
                 ("GET", {"Sec-Fetch-Site": "cross-site"}, 403),
                 ("POST", {}, 405), ("OPTIONS", {}, 405)]
        for method, headers, expected in cases:
            with self.subTest(method=method, headers=headers):
                code, _, _ = self.request("/api/status", method, headers)
                self.assertEqual(code, expected)
        origin = "http://127.0.0.1:" + str(self.server.server_port)
        self.assertEqual(self.request("/api/status", headers={"Origin": origin, "Sec-Fetch-Site": "same-origin"})[0], 200)

    def test_invalid_routes_and_cursors_cannot_read_arbitrary_files(self):
        for path, code in [("/../../etc/passwd", 404), ("/api/events?after=-1", 400), ("/api/events?after=oops", 400), ("/api/events?after=0&path=secret", 400), ("/api/events?after=0&after=1", 400), ("/api/logs", 404)]:
            with self.subTest(path=path):
                self.assertEqual(self.request(path)[0], code)

    def test_page_is_self_contained_with_csp_and_no_remote_fetches(self):
        code, headers, body = self.request("/")
        self.assertEqual(code, 200)
        html = body.decode()
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertIn("connect-src 'self'", headers["Content-Security-Policy"])
        self.assertIn("LOCAL · NO UPLOADS", html)
        self.assertNotIn("__NONCE__", html)
        self.assertNotRegex(html, r'(?:src|href)=[\"\']https?://')
        self.assertNotIn("innerHTML", html)
        scripts = re.findall(r"<script[^>]*>([\s\S]*?)</script>", html)
        self.assertEqual(len(scripts), 1)
        if shutil.which("node"):
            checked = subprocess.run(["node", "--check"], input=scripts[0], text=True, capture_output=True)
            self.assertEqual(checked.returncode, 0, checked.stderr)

    def test_untrusted_bind_host_rejected_before_opening_socket(self):
        for host in ("0.0.0.0", "192.168.1.10", "example.com", "::"):
            with self.assertRaisesRegex(ValueError, "127.0.0.1"):
                bench_dashboard.make_server("unused", host=host)

    def test_head_has_no_body_and_unavailable_status_avoids_traceback(self):
        code, _, body = self.request("/api/status", "HEAD")
        self.assertEqual(code, 200); self.assertEqual(body, b"")
        self.runtime.status.side_effect = OSError("/private/path: credential-value")
        code, _, body = self.request("/api/status")
        self.assertEqual(code, 503)
        self.assertNotIn(b"credential-value", body)
        self.assertNotIn(b"/private", body)


if __name__ == "__main__":
    unittest.main()
