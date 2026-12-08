"""Estimate exact local schedules without network, subprocesses or model runs."""
import copy
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runner"))
import suite_estimates as e


class EstimateTests(unittest.TestCase):
    def config(self, benchmark, **settings):
        return {"endpoint": "http://127.0.0.1:9999/v1", "apiModel": "fixture",
                "modelComponent": "model", "recipeId": "fixture-only",
                "stack": {"components": [{"id": "model", "kind": "model", "config": {"apiModel": "fixture"}}]},
                "settings": {**copy.deepcopy(e.INDEX[benchmark]["settings"]), **settings}}

    def estimate(self, benchmark, override=None, rates=None, **settings):
        return e.estimate_cell(benchmark, self.config(benchmark, **settings), rates, override)

    def test_case_limit_and_repeats_follow_real_conversation_schedule(self):
        one = self.estimate("conversation", caseLimit=1)
        eight = self.estimate("conversation", caseLimit=8)
        repeated = self.estimate("conversation", caseLimit=1, repeats=3)
        self.assertEqual(one["calls"], 4)
        self.assertEqual(eight["calls"], 32)
        self.assertAlmostEqual(eight["totalSeconds"], one["totalSeconds"] * 8)
        self.assertAlmostEqual(repeated["totalSeconds"], one["totalSeconds"] * 3)
        self.assertEqual(one["callBounds"], {"minimum": 1, "maximum": 4, "expected": 4})

    def test_modes_repeats_and_repair_bounds_are_expanded(self):
        value = self.estimate("structured-output", caseLimit=1, repeats=3,
                              structuredModes=["json", "schema"], repairAttempts=2)
        self.assertEqual(value["calls"], 6)
        self.assertEqual(value["callBounds"], {"minimum": 6, "maximum": 18, "expected": 6})
        self.assertEqual(value["schedule"]["structuredModes"], ["json", "schema"])
        repaired = self.estimate("structured-output", {"expectedCalls": 1.5}, caseLimit=1, structuredModes=["json"])
        self.assertEqual(repaired["calls"], 1.5)
        with self.assertRaises(ValueError):
            self.estimate("structured-output", {"expectedCalls": 2}, repairAttempts=0)

    def test_agent_expected_calls_fit_configured_tool_budget(self):
        value = self.estimate("agentic", caseLimit=2, maxToolCalls=2)
        self.assertEqual(value["calls"], 6)
        self.assertEqual(value["callBounds"]["maximum"], 6)
        with self.assertRaises(ValueError):
            self.estimate("agentic", {"expectedCalls": 4}, maxToolCalls=2)

    def test_output_cap_is_separate_from_expected_output(self):
        value = self.estimate("conversation", caseLimit=1, maxTokens=512)
        self.assertEqual(value["assumptions"]["expectedOutputTokensPerCall"], 96)
        self.assertEqual(value["assumptions"]["outputCapTokensPerCall"], 512)
        limited = self.estimate("conversation", caseLimit=1, maxTokens=32)
        self.assertEqual(limited["assumptions"]["expectedOutputTokensPerCall"], 32)
        with self.assertRaises(ValueError):
            self.estimate("conversation", {"outputTokens": 100}, maxTokens=32)

    def test_performance_contexts_requests_and_warmups_are_exact(self):
        value = self.estimate("perf-context", contexts=[512, 2048], requests=3, warmups=2, concurrency=[1, 4])
        self.assertEqual(value["calls"], 20)
        self.assertEqual(value["schedule"]["warmupRequests"], 8)
        self.assertEqual(value["schedule"]["measuredRequests"], 12)
        self.assertEqual(value["assumptions"]["totalInputTokens"], (512 + 2048) * 2 * 5)
        self.assertAlmostEqual(value["prefillSeconds"], 25.6)
        serial = self.estimate("perf-decode", contexts=[512], requests=3, warmups=0, concurrency=[1])
        concurrent = self.estimate("perf-decode", contexts=[512], requests=3, warmups=0, concurrency=[8])
        self.assertEqual(serial["totalSeconds"], concurrent["totalSeconds"])

    def test_cache_pair_and_mixed_context_cycles_include_warmups(self):
        cache = self.estimate("perf-cache", contexts=[512], requests=3, warmups=1)
        self.assertEqual(cache["calls"], 8)
        self.assertEqual([cell["cachePolicy"] for cell in cache["schedule"]["cells"]], ["unique-prefix", "shared-prefix"])
        mixed = self.estimate("perf-mixed", contexts=[512, 2048, 8192], requests=4, warmups=2, concurrency=[4])
        # Uniform cell: 6*512. Alternating measured 512+2048+8192+512,
        # warmups restart their own context cycle at 512+2048.
        self.assertEqual(mixed["assumptions"]["totalInputTokens"], 6 * 512 + 512 + 2048 + 8192 + 512 + 512 + 2048)

    def test_soak_has_warmup_launch_window_and_drain_without_double_count(self):
        value = self.estimate("perf-soak", durationSeconds=20, warmups=2, timeoutSeconds=30, maxRequests=10)
        self.assertEqual(value["estimateKind"], "fixed-window")
        self.assertIsNone(value["calls"])
        self.assertEqual(value["callBounds"], {"minimum": 3, "maximum": 12, "expected": None})
        one = 2048 / 1000 + 256 / 50 + .2
        self.assertAlmostEqual(value["totalSeconds"], 2 * one + 20 + one)
        self.assertEqual(value["assumptions"]["drainAllowanceSeconds"], one)
        self.assertGreaterEqual(value["upperSeconds"], value["totalSeconds"])
        self.assertEqual(self.estimate("perf-soak", {"expectedRequests": 5}, maxRequests=10)["calls"], 5)
        with self.assertRaises(ValueError):
            self.estimate("perf-soak", {"expectedRequests": 1000}, maxRequests=10)

    def test_recognized_upstream_full_counts_and_explicit_tasks(self):
        for benchmark, count in (("upstream-ifeval", 541), ("upstream-mmlu-pro", 12032),
                                 ("upstream-gpqa", 198), ("upstream-math500", 500), ("upstream-aime", 30)):
            with self.subTest(benchmark=benchmark):
                value = self.estimate(benchmark)
                self.assertEqual(value["calls"], count)
                self.assertIsNone(value["totalSeconds"])
                self.assertGreater(value["knownSeconds"], 0)
                self.assertIn("setup-and-data-loading", value["unknownComponents"])
                self.assertIn("grading-and-harness-overhead", value["unknownComponents"])
                self.assertAlmostEqual(value["prefillSeconds"], count * 1024 / 1000)
        both = self.estimate("upstream-aime", tasks=["aime24", "aime25"])
        self.assertEqual(both["calls"], 60)
        self.assertEqual(both["schedule"]["tasks"], ["aime24", "aime25"])
        with self.assertRaises(ValueError):
            self.estimate("upstream-aime", tasks=["aime99"])

    def test_group_diagnostic_limits_are_never_global_counts(self):
        for benchmark in ("upstream-mmlu-pro", "upstream-math500"):
            value = self.estimate(benchmark, variant="diagnostic", limit=2)
            self.assertIsNone(value["calls"])
            self.assertIsNone(value["schedule"]["requests"])
            self.assertEqual(value["schedule"]["limitPerLeaf"], 2)
            self.assertIn("leaf", value["schedule"]["countUncertainty"])
        leaf = self.estimate("upstream-gpqa", tasks=["gpqa_diamond_cot_zeroshot", "gpqa_diamond_generative_n_shot"], variant="diagnostic", limit=3)
        self.assertEqual(leaf["calls"], 6)
        with self.assertRaises(ValueError):
            self.estimate("upstream-ifeval", limit=2)

    def test_unknown_upstream_stages_and_likelihood_do_not_use_chat_rates(self):
        for benchmark in ("upstream-arc", "upstream-livecodebench"):
            value = self.estimate(benchmark, {"expectedRequests": 10, "inputTokens": 100, "outputTokens": 100})
            self.assertIsNone(value["totalSeconds"])
            self.assertIsNone(value["prefillSeconds"])
            self.assertIsNone(value["decodeSeconds"])
            declared = self.estimate(benchmark, {"declaredDurationSeconds": 120})
            self.assertEqual(declared["totalSeconds"], 120)
            self.assertEqual(declared["unknownComponents"], [])
            self.assertEqual(declared["estimateKind"], "declared-total")
        agent = self.estimate("upstream-swe-bench", expectedTaskIds=["a", "b"], trials=3)
        self.assertEqual(agent["schedule"]["requests"], 6)
        self.assertIsNone(agent["calls"])
        self.assertIn("tools-and-environment", agent["unknownComponents"])
        supplied = self.estimate("upstream-ifeval", {"setupSeconds": 10, "otherSeconds": .5})
        self.assertTrue(supplied["complete"])

    def test_validation_is_pure_and_bounded(self):
        with mock.patch("socket.create_connection", side_effect=AssertionError("network")), mock.patch("subprocess.run", side_effect=AssertionError("process")), mock.patch.object(Path, "write_text", side_effect=AssertionError("write")):
            self.estimate("conversation", caseLimit=1)
            self.estimate("perf-context", contexts=[32], requests=1, warmups=0)
            self.estimate("upstream-mmlu-pro", variant="diagnostic", limit=1)
            for setting in ({"caseLimit": 0}, {"caseLimit": 9}, {"caseLimit": None}, {"repeats": 6}, {"structuredModes": []}):
                with self.assertRaises(ValueError):
                    self.estimate("conversation", **setting)
        for override in ({"inputTokens": -1}, {"outputTokens": float("nan")}, {"expectedRequests": True},
                         {"setupSeconds": float("inf")}, {"declaredDurationSeconds": -1}, {"unknown": 5},
                         {"expectedRequests": 999}, {"expectedCalls": 2}):
            with self.subTest(override=override), self.assertRaises(ValueError):
                self.estimate("conversation", override)
        for rate in (0, float("nan"), float("inf"), True):
            with self.assertRaises(ValueError):
                self.estimate("conversation", rates={"prefillTps": rate})
        with self.assertRaises(ValueError):
            self.estimate("perf-context", contexts=[512, 2048], durationSeconds=1)

    def test_client_effective_prefill_does_not_double_count_request_overhead(self):
        plain = self.estimate("conversation", caseLimit=1)
        effective = self.estimate("conversation", rates={"prefillTps": 1000, "decodeTps": 50, "source": "calibration", "prefillIncludesOverhead": True}, caseLimit=1)
        self.assertAlmostEqual(plain["totalSeconds"] - effective["totalSeconds"], .8)
        self.assertEqual(effective["source"], "calibration")
        json.dumps(effective, allow_nan=False)

    def test_every_catalog_entry_serializes_and_keeps_partial_totals_honest(self):
        for benchmark in e.INDEX:
            with self.subTest(benchmark=benchmark):
                value = self.estimate(benchmark)
                json.dumps(value, allow_nan=False)
                self.assertGreaterEqual(value["knownSeconds"], 0)
                if value["unknownComponents"]:
                    self.assertIsNone(value["totalSeconds"])
                    self.assertIsNone(value["upperSeconds"])
                else:
                    self.assertLessEqual(value["lowerSeconds"], value["totalSeconds"])
                    self.assertGreaterEqual(value["upperSeconds"], value["totalSeconds"])
                    self.assertAlmostEqual(value["totalSeconds"], sum(value[key] or 0 for key in ("prefillSeconds", "decodeSeconds", "otherSeconds", "setupSeconds")))


if __name__ == "__main__":
    unittest.main()
