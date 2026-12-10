"""Synthetic local SSE fixtures; no real model measurements or external requests."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runner"))
import suite_performance as p


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        with self.server.guard:
            self.server.payloads.append(request)
            self.server.active += 1
            self.server.peak = max(self.server.peak, self.server.active)
        mode = self.server.mode
        try:
            if mode == "http-error":
                self.send_error(503)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            def emit(value):
                raw = value if isinstance(value, str) else json.dumps(value)
                self.wfile.write(("data: " + raw + "\n\n").encode())
                self.wfile.flush()
            emit({"choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}]})
            time.sleep(.004)
            if mode == "invalid-json":
                emit("{broken")
                return
            if mode in ("exposed-reasoning", "exposed-zero"):
                for token in ("Consider ", "the input."):
                    emit({"choices": [{"delta": {"reasoning_content": token}, "finish_reason": None}]})
                    time.sleep(.004)
            visible = ["alpha ", "beta ", "gamma"]
            if mode == "credential-echo":
                key = os.environ["HARNESSARY_MODEL_API_KEY"]
                visible = [key[:len(key)//2], key[len(key)//2:]]
            for token in visible:
                emit({"choices": [{"delta": {"content": token}, "finish_reason": None}]})
                time.sleep(.006)
            if mode != "no-finish":
                emit({"choices": [{"delta": {}, "finish_reason": "length"}]})
            if mode != "no-usage":
                prompt = max(1, len(request["messages"][1]["content"]) // 4)
                reason = 8 if mode == "hidden-reasoning" else 4 if mode == "exposed-reasoning" else 0
                usage = {"prompt_tokens": prompt, "completion_tokens": 12 + reason,
                         "prompt_tokens_details": {"cached_tokens": 100 if "-shared-" in request["messages"][1]["content"] else 0}}
                if mode != "unknown-reasoning":
                    usage["completion_tokens_details"] = {"reasoning_tokens": reason}
                timing = {"prompt_n": prompt, "prompt_ms": 50, "predicted_n": 12 + reason, "predicted_ms": 40}
                if mode in ("native-rate-window", "window-without-rate"):
                    timing["decode_window_tokens"] = 8
                if mode == "native-rate-window":
                    timing.update(predicted_per_second=199.5, prompt_per_second=1337)
                if mode == "native-rate-only":
                    timing = {"predicted_per_second": 125.5}
                emit({"choices": [], "usage": usage, "timings": timing})
            if mode != "no-done":
                emit("[DONE]")
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            with self.server.guard:
                self.server.active -= 1


class SuitePerformanceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.server.guard = threading.Lock()
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        self.server.mode, self.server.payloads = "success", []
        self.server.active, self.server.peak = 0, 0
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config = {"endpoint": "http://127.0.0.1:%s/v1" % self.server.server_port, "apiModel": "fixture-model", "modelComponent": "model",
                       "stack": {"components": [{"id": "model", "kind": "model", "config": {"apiModel": "fixture-model"}}]},
                       "recipeId": "fixture-only", "settings": {"contexts": [64], "requests": 2, "warmups": 0, "concurrency": [1], "timeoutSeconds": 2}}

    def run_profile(self, benchmark="perf-decode", **settings):
        config = {**self.config, "settings": {**self.config["settings"], **settings}}
        return p.execute_performance(benchmark, config, Path(self.temp.name) / benchmark)

    def test_complete_stream_metrics_and_local_evidence(self):
        result = self.run_profile(warmups=1)
        self.assertEqual(result["kind"], "performance")
        self.assertEqual(len(result["attempts"]), 3)
        measured = [a for a in result["attempts"] if not a["warmup"]]
        self.assertTrue(all(a["status"] == "ok" for a in measured))
        self.assertTrue(all(a["outputEvents"] == 3 for a in measured))
        self.assertTrue(all(a["firstOutputMs"] >= 3 for a in measured))
        self.assertTrue(all(a["firstReasoningMs"] is None for a in measured))
        metrics = {m["id"]: m for m in result["metrics"]}
        self.assertEqual(metrics["response_success"]["value"], 100)
        self.assertGreater(metrics["decode_tokens_per_second"]["value"], 0)
        self.assertGreater(metrics["effective_prefill_tokens_per_second"]["value"], 0)
        self.assertIsNone(metrics["p50_endpoint_reported_decode_tokens_per_second"]["value"])
        self.assertEqual(metrics["p50_endpoint_derived_decode_tokens_per_second"]["value"], 300)
        self.assertEqual(metrics["response_success"]["sampleSize"], 2)
        self.assertIn("not native", metrics["decode_tokens_per_second"]["method"])
        artifact = result["artifacts"][0]
        raw = (Path(self.temp.name) / "perf-decode" / artifact["path"]).read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), artifact["sha256"])
        lines = [json.loads(line) for line in raw.splitlines()]
        self.assertEqual(lines[-1]["type"], "cell-summaries")
        self.assertEqual(lines[-1]["cells"], result["cellResults"])
        self.assertEqual(result["protocolVersion"], "2")
        self.assertEqual(measured[0]["endpointDecodeTokenScope"], "declared-completion-total")

    def test_explicit_native_rate_and_window_keep_distinct_meanings(self):
        self.server.mode = "native-rate-window"
        result = self.run_profile(requests=1)
        row = result["attempts"][0]
        self.assertEqual(row["endpointTimings"]["completionTokens"], 12)
        self.assertEqual(row["endpointTimings"]["decodeWindowTokens"], 8)
        self.assertEqual(row["endpointReportedDecodeTokensPerSecond"], 199.5)
        self.assertEqual(row["endpointDerivedDecodeTokensPerSecond"], 200)
        self.assertEqual(row["endpointReportedPrefillTokensPerSecond"], 1337)
        self.assertNotEqual(row["endpointDerivedPrefillTokensPerSecond"], 1337)
        self.assertEqual(row["endpointDecodeTokenScope"], "declared-decode-window")
        metrics = {m["id"]: m for m in result["metrics"]}
        self.assertEqual(metrics["p50_endpoint_reported_decode_tokens_per_second"]["value"], 199.5)
        self.assertIn("verbatim", metrics["p50_endpoint_reported_decode_tokens_per_second"]["method"])

    def test_native_rate_can_be_reported_without_inventing_counts_or_window(self):
        self.server.mode = "native-rate-only"
        result = self.run_profile(requests=1)
        row = result["attempts"][0]
        self.assertEqual(row["endpointReportedDecodeTokensPerSecond"], 125.5)
        self.assertIsNone(row["endpointDerivedDecodeTokensPerSecond"])
        self.assertIsNone(row["endpointTimings"]["decodeWindowTokens"])
        self.assertIsNone(row["endpointDecodeTokenScope"])

    def test_window_without_explicit_rate_is_only_a_derived_observation(self):
        self.server.mode = "window-without-rate"
        result = self.run_profile(requests=1)
        row = result["attempts"][0]
        self.assertIsNone(row["endpointReportedDecodeTokensPerSecond"])
        self.assertEqual(row["endpointDerivedDecodeTokensPerSecond"], 200)

    def test_every_profile_compiles_and_retains_cell_identity(self):
        for benchmark in p.SUPPORTED_PERFORMANCE_IDS:
            with self.subTest(benchmark=benchmark):
                settings = {"requests": 1, "warmups": 0}
                if benchmark == "perf-soak":
                    settings.update(durationSeconds=.1, maxRequests=2)
                result = self.run_profile(benchmark, **settings)
                self.assertTrue(result["attempts"])
                self.assertTrue(all(row["status"] == "ok" for row in result["attempts"]))
                self.assertTrue(all(row["cellId"] in {cell["id"] for cell in result["settings"]["cells"]} for row in result["attempts"]))
                self.assertLessEqual(len(result["metrics"]), 128)

    def test_concurrency_is_actual_and_aggregate_not_per_stream(self):
        result = self.run_profile("perf-concurrency", concurrency=[1, 3], requests=6)
        self.assertGreaterEqual(self.server.peak, 3)
        self.assertEqual(len(result["cellResults"]), 2)
        metrics = {m["id"]: m for m in result["metrics"]}
        self.assertEqual(metrics["response_success"]["sampleSize"], 12)
        self.assertIn("aggregate goodput", metrics["aggregate_output_tokens_per_second"]["method"])
        self.assertTrue(all(cell["measuredAttempts"] == 6 for cell in result["cellResults"]))

    def test_unique_shared_cache_policy_and_observed_hits(self):
        result = self.run_profile("perf-cache", requests=2, warmups=1)
        payloads = self.server.payloads
        unique = [p["messages"][1]["content"] for p in payloads[:3]]
        shared = [p["messages"][1]["content"] for p in payloads[3:]]
        self.assertEqual(len(set(unique)), 3)
        self.assertEqual(len(set(shared)), 1)
        self.assertEqual({row["cachedPromptTokens"] for row in result["attempts"] if row["cellId"] == "cell-02"}, {100})
        self.assertIn("unverified", result["settings"]["cacheState"])

    def test_reasoning_and_visible_latency_are_separate(self):
        self.server.mode = "exposed-reasoning"
        result = self.run_profile(requests=1)
        row = result["attempts"][0]
        self.assertLess(row["firstReasoningMs"], row["firstVisibleMs"])
        self.assertEqual(row["reasoningTokens"], 4)
        self.assertIsNotNone(row["decodeTokensPerSecond"])
        self.assertEqual(row["decodeTokenScope"], "reported-completion-inclusive")

    def test_hidden_reasoning_not_charged_to_visible_window(self):
        self.server.mode = "hidden-reasoning"
        result = self.run_profile(requests=1)
        row = result["attempts"][0]
        expected = 11 / ((row["lastVisibleMs"] - row["firstVisibleMs"]) / 1000)
        self.assertAlmostEqual(row["decodeTokensPerSecond"], expected, places=4)
        self.assertEqual(row["completionTokens"], 20)
        self.assertEqual(row["decodeTokenScope"], "reported-visible-completion-excluding-hidden-reasoning")

    def test_unknown_reasoning_accounting_never_invents_decode(self):
        self.server.mode = "unknown-reasoning"
        result = self.run_profile(requests=1)
        row = result["attempts"][0]
        self.assertIsNone(row["decodeTokensPerSecond"])
        self.assertEqual(row["decodeUnavailableReason"], "reasoning-token-accounting-unknown")
        self.assertIsNone(row["endpointReportedDecodeTokensPerSecond"])
        self.assertIsNotNone(row["endpointDerivedDecodeTokensPerSecond"])

    def test_inconsistent_exposed_reasoning_usage_has_no_decode_estimate(self):
        self.server.mode = "exposed-zero"
        result = self.run_profile(requests=1)
        row = result["attempts"][0]
        self.assertGreater(row["reasoningEvents"], 0)
        self.assertEqual(row["reasoningTokens"], 0)
        self.assertIsNone(row["decodeTokensPerSecond"])
        self.assertEqual(row["decodeUnavailableReason"], "reasoning-stream-usage-inconsistent")

    def test_missing_usage_stays_unknown(self):
        self.server.mode = "no-usage"
        result = self.run_profile(requests=1)
        metrics = {m["id"]: m for m in result["metrics"]}
        self.assertIsNone(metrics["decode_tokens_per_second"]["value"])
        self.assertIsNone(metrics["decode_tokens_per_second"]["sampleSize"])
        self.assertIsNone(metrics["aggregate_output_tokens_per_second"]["value"])
        self.assertGreater(result["attempts"][0]["visibleBytes"], 0)

    def test_stream_failures_remain_in_denominator(self):
        for mode, expected in [("http-error", "http-error"), ("invalid-json", "invalid-response"), ("no-done", "incomplete-stream"), ("no-finish", "incomplete-stream")]:
            with self.subTest(mode=mode):
                self.server.mode = mode
                result = p.execute_performance("perf-decode", self.config, Path(self.temp.name) / mode)
                self.assertEqual(len(result["attempts"]), 2)
                self.assertTrue(all(row["status"] == expected for row in result["attempts"]))
                self.assertEqual(result["metrics"][0]["value"], 0)
                self.assertEqual(result["metrics"][0]["sampleSize"], 2)

    def test_duration_window_and_hard_request_cap(self):
        result = self.run_profile("perf-soak", durationSeconds=.1, maxRequests=128, concurrency=[2])
        self.assertLess(len(result["attempts"]), 128)
        self.assertGreater(len(result["attempts"]), 0)
        self.assertEqual(result["cellResults"][0]["stopReason"], "duration-deadline")
        self.assertGreaterEqual(result["cellResults"][0]["batchWallSeconds"], .1)
        self.assertEqual(result["cellResults"][0]["coverage"]["state"], "complete")
        self.assertEqual(result["cellResults"][0]["coverage"]["reason"], "duration-window-completed")

    def test_early_request_cap_does_not_claim_duration_target_completed(self):
        result = self.run_profile("perf-soak", durationSeconds=120, maxRequests=2)
        cell = result["cellResults"][0]
        self.assertEqual(cell["coverage"]["state"], "incomplete")
        self.assertEqual(cell["coverage"]["targetSeconds"], 120)
        self.assertEqual(cell["coverage"]["observedSeconds"], cell["batchWallSeconds"])
        self.assertEqual(cell["coverage"]["reason"], "request-cap-before-duration")
        self.assertLess(cell["coverage"]["observedSeconds"], 120)

    def test_cell_summaries_use_actual_lengths_and_exclude_warmups(self):
        result = self.run_profile("perf-cache", requests=2, warmups=1)
        for cell in result["cellResults"]:
            self.assertEqual(cell["observedPromptTokens"]["sampleSize"], 2)
            self.assertEqual(cell["observedPromptTokens"]["missingCount"], 0)
            self.assertGreater(cell["observedPromptTokens"]["min"], cell["contextTargets"][0])
            self.assertEqual(cell["observations"]["sampleCounts"]["requestLatency"], 2)
            self.assertGreater(cell["observations"]["p50RequestLatencyMs"], cell["observations"]["p50FirstVisibleMs"])
        self.assertEqual(result["cellResults"][1]["observations"]["p50CachedPromptTokens"], 100)

    def test_maximum_request_budget_still_fits_bounded_result(self):
        result = self.run_profile("perf-soak", durationSeconds=120, maxRequests=128, concurrency=[8], warmups=1)
        self.assertEqual(len(result["attempts"]), 129)
        self.assertNotIn("attemptTable", result)
        self.assertLess(len(p.canonical(result).encode()), 240 * 1024)
        self.assertEqual(result["cellResults"][0]["coverage"]["state"], "incomplete")

    def test_reviewed_extended_duration_budget_retains_all_observations(self):
        self.server.mode = "native-rate-window"
        result = self.run_profile("perf-soak", durationSeconds=120, maxRequests=512, concurrency=[8], warmups=4)
        self.assertEqual(result["attempts"], [])
        table = result["attemptTable"]
        self.assertEqual(table["format"], "performance-attempt-table-v1")
        self.assertEqual(table["count"], 516)
        self.assertEqual(len(table["rows"]), 516)
        self.assertLess(len(p.canonical(result).encode()), 240 * 1024)
        metrics = {m["id"]: m for m in result["metrics"]}
        self.assertEqual(metrics["response_success"]["sampleSize"], 512)
        self.assertEqual(metrics["warmup_success"]["sampleSize"], 4)
        self.assertEqual(metrics["p50_endpoint_reported_decode_tokens_per_second"]["value"], 199.5)
        self.assertEqual(metrics["p50_endpoint_derived_decode_tokens_per_second"]["value"], 200)
        self.assertEqual(result["cellResults"][0]["coverage"]["state"], "incomplete")
        artifact = result["artifacts"][0]
        lines = [json.loads(line) for line in (Path(self.temp.name) / "perf-soak" / artifact["path"]).read_text().splitlines()]
        streams = [line for line in lines if line["type"] == "stream"]
        self.assertEqual(len(streams), 516)
        self.assertTrue(all("request" in line and "events" in line for line in streams))
        self.assertNotIn("request", table["constants"])
        self.assertNotIn("events", table["fields"])

    def test_extended_budget_is_explicit_duration_only_and_bounded(self):
        self.assertEqual(p.profile_settings("perf-soak", {})["maxRequests"], 128)
        self.assertEqual(p.profile_settings("perf-soak", {"maxRequests": 512})["maxRequests"], 512)
        for bid, settings in [("perf-soak", {"maxRequests": 513}), ("perf-soak", {"durationSeconds": None, "maxRequests": 129}),
                              ("perf-decode", {"maxRequests": 512})]:
            with self.subTest(benchmark=bid, settings=settings), self.assertRaises(ValueError):
                p.profile_settings(bid, settings)

    def test_recipe_options_and_cell_bounds(self):
        result = self.run_profile(requests=1, temperature=.3, topP=.8, seed=17, reasoningEffort="none", engineBatch=64)
        request = self.server.payloads[0]
        self.assertEqual(request["temperature"], .3)
        self.assertEqual(request["top_p"], .8)
        self.assertEqual(request["seed"], 17)
        self.assertEqual(request["reasoning_effort"], "none")
        self.assertNotIn("engineBatch", request)
        self.assertEqual(result["settings"]["declaredOnlySettings"], {"engineBatch": 64})
        before = len(self.server.payloads)
        with self.assertRaises(ValueError):
            self.run_profile("perf-context", contexts=[32, 64, 128, 256, 512, 1024, 2048, 4096], concurrency=[1, 2, 3, 4, 5, 6, 7, 8])
        self.assertEqual(len(self.server.payloads), before)

    def test_split_credential_echo_does_not_enter_raw_trace(self):
        old = os.environ.get("HARNESSARY_MODEL_API_KEY")
        key = "private-split-fixture-key-456"
        os.environ["HARNESSARY_MODEL_API_KEY"] = key
        self.addCleanup(lambda: os.environ.pop("HARNESSARY_MODEL_API_KEY", None) if old is None else os.environ.__setitem__("HARNESSARY_MODEL_API_KEY", old))
        self.server.mode = "credential-echo"
        result = self.run_profile(requests=1)
        self.assertEqual(result["attempts"][0]["status"], "credential-echo")
        raw = (Path(self.temp.name) / "perf-decode" / result["artifacts"][0]["path"]).read_text()
        self.assertNotIn(key, raw)
        self.assertNotIn(key[:len(key)//2], raw)


if __name__ == "__main__":
    unittest.main()
