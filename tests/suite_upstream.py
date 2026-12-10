"""Fast upstream contracts. No model, dataset download, Docker run or install.

Run: python tests/suite_upstream.py
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runner import suite_upstream as upstream


def config(**settings):
    return {"endpoint": "http://127.0.0.1:1/v1", "apiModel": "local/model",
            "recipeId": "test-recipe", "settings": settings}


def lm_report(n=541, original=541, limit=None, task="ifeval"):
    return {"results": {task: {"name": task, "alias": "display label", "sample_len": n, "prompt_level_strict_acc,none": 0.75,
                               "prompt_level_strict_acc_stderr,none": 0.01}},
            "lm_eval_version": "0.4.13",
            "versions": {task: 4.0}, "config": {"limit": limit},
            "configs": {task: {"task": task, "version": 4}},
            "n-samples": {task: {"original": original, "effective": n}},
            "n-shot": {task: 0}, "higher_is_better": {task: {"prompt_level_strict_acc": True}}}


class UpstreamContracts(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="harnessary-upstream-test-")
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def fake_python(self, mode="success"):
        """Executable fixture covering metadata, actual spawn, artifact parsing."""
        path = self.root / ("prepared-python-" + mode)
        script = "#!" + sys.executable + "\n" + '''import json,pathlib,sys
mode = MODE
if 'HARNESSARY_PROBE=' in sys.argv[2]:
 print('HARNESSARY_PROBE='+json.dumps({'version':'0.4.13','entryPoints':['lm-eval'],
  'tasks':['ifeval','arc_challenge'],'taskDefinitionsSha256':'a'*64}))
 raise SystemExit(0)
if mode=='failure':
 print('simulated evaluator failure')
 raise SystemExit(17)
args=sys.argv
out=pathlib.Path(args[args.index('--output_path')+1]);out.mkdir(parents=True)
limit=int(args[args.index('--limit')+1]) if '--limit' in args else None
n=limit or 541
if mode=='partial':n=10
report={'results':{'ifeval':{'name':'ifeval','alias':'ifeval','sample_len':n,'prompt_level_strict_acc,none':0.75}},
 'lm_eval_version':'0.4.13',
 'versions':{'ifeval':4},'config':{'limit':limit},'configs':{'ifeval':{'version':4}},
 'n-samples':{'ifeval':{'original':541,'effective':n}}}
(out/'results_fixture.json').write_text(json.dumps(report))
print('fixture evaluator completed')
'''.replace("mode = MODE", "mode = " + repr(mode))
        path.write_text(script, encoding="utf-8")
        path.chmod(0o700)
        return str(path)

    def test_manifest_all_ids_have_real_modes(self):
        self.assertEqual(len(upstream.BENCHMARKS), 18)
        self.assertEqual(upstream.BENCHMARKS["upstream-arc"]["executionMode"], "likelihood")
        self.assertEqual(upstream.BENCHMARKS["upstream-livecodebench"]["executionMode"], "scoring")
        self.assertEqual(upstream.BENCHMARKS["upstream-longbench"]["defaultTasks"], ["longbench2"])
        self.assertTrue(upstream.SPEC["frameworks"]["tau"]["sourceCheckout"])
        self.assertNotIn("distribution", upstream.SPEC["frameworks"]["tau"])

    def test_unknown_and_malformed_preflight_return_issues(self):
        self.assertFalse(upstream.preflight("not-real", {})["ready"])
        self.assertFalse(upstream.preflight("upstream-ifeval", {"settings": []})["ready"])

    def test_full_cannot_silently_take_diagnostic_limit(self):
        result = upstream.preflight("upstream-ifeval", config(limit=5))
        self.assertFalse(result["ready"])
        self.assertIn("full", result["issues"][0])
        result = upstream.preflight("upstream-ifeval", config(variant="diagnostic"))
        self.assertFalse(result["ready"])
        self.assertIn("diagnostic limit", result["issues"][0])

    def test_exact_installed_version_and_task_inventory(self):
        with mock.patch.object(upstream, "_small_command", return_value='HARNESSARY_PROBE={"version":"0.4.12","entryPoints":["lm-eval"]}'):
            result = upstream.preflight("upstream-ifeval", config())
        self.assertFalse(result["ready"])
        self.assertIn("0.4.13", result["issues"][0])
        probe = {"version": "0.4.13", "entryPoints": ["lm-eval"], "tasks": [], "taskDefinitionsSha256": "a" * 64}
        with mock.patch.object(upstream, "_probe_install", return_value=probe):
            result = upstream.preflight("upstream-ifeval", config())
        self.assertFalse(result["ready"])
        self.assertIn("registry", result["issues"][0])

    def test_pinned_task_definition_drift_is_blocked(self):
        result = upstream.preflight("upstream-ifeval", config(pythonExecutable=self.fake_python(), taskDefinitionsSha256="b" * 64))
        self.assertFalse(result["ready"])
        self.assertIn("changed", result["issues"][0])

    def test_bfcl_cannot_silently_target_another_model_or_provider(self):
        probe = {"version": "2026.3.23", "models": {"model-FC": {
            "apiModel": "local/model", "supportsRemoteEndpoint": True, "handler": "bfcl_eval.model_handler.local_inference.example.Handler"}}}
        cfg = config(bfclModel="model-FC")
        with mock.patch.object(upstream, "_probe_install", return_value=probe):
            self.assertTrue(upstream.preflight("upstream-bfcl", cfg)["ready"])
            cfg["apiModel"] = "different/model"
            result = upstream.preflight("upstream-bfcl", cfg)
            self.assertFalse(result["ready"])
            self.assertIn("differs", result["issues"][0])
            cfg["apiModel"] = "local/model"
            probe["models"]["model-FC"]["supportsRemoteEndpoint"] = False
            result = upstream.preflight("upstream-bfcl", cfg)
            self.assertFalse(result["ready"])
            self.assertIn("remote endpoint", result["issues"][0])

    def test_arc_likelihood_requires_explicit_supported_endpoint(self):
        python = self.fake_python()
        result = upstream.preflight("upstream-arc", config(pythonExecutable=python))
        self.assertFalse(result["ready"])
        self.assertIn("chat-only", result["issues"][0])
        cfg = config(pythonExecutable=python, supportsPromptLogprobs=True, tokenizer="org/tokenizer")
        self.assertTrue(upstream.preflight("upstream-arc", cfg)["ready"])
        argv = upstream._lm_command(upstream.BENCHMARKS["upstream-arc"], cfg, self.root)
        self.assertEqual(argv[argv.index("--model") + 1], "local-completions")
        args = argv[argv.index("--model_args") + 1]
        self.assertIn("base_url=http://127.0.0.1:1/v1/completions", args)
        self.assertIn("tokenized_requests=True", args)
        self.assertNotIn("--apply_chat_template", argv)

    def test_command_has_exact_chat_endpoint_and_explicit_diagnostic(self):
        cfg = config(variant="diagnostic", limit=7, maxOutputTokens=200)
        cfg["endpoint"] = "http://127.0.0.1:1/v1/chat/completions"
        argv = upstream._lm_command(upstream.BENCHMARKS["upstream-ifeval"], cfg, self.root)
        self.assertIn("base_url=http://127.0.0.1:1/v1/chat/completions", argv[argv.index("--model_args") + 1])
        self.assertEqual(argv[argv.index("--limit") + 1], "7")
        self.assertEqual(argv[argv.index("--gen_kwargs") + 1], "max_gen_toks=200")

    def test_endpoint_rejects_embedded_credentials_and_extra_model_args(self):
        for url in ("https://user:secret@example.test/v1", "https://example.test/v1?key=secret", "http://localhost/v1,model=other"):
            cfg = config()
            cfg["endpoint"] = url
            self.assertFalse(upstream.preflight("upstream-ifeval", cfg)["ready"])

    def test_lm_preserves_native_scores_counts_and_versions(self):
        metrics, attempts, observed = upstream.parse_lm_eval(lm_report(), ["ifeval"])
        self.assertEqual(attempts, [])
        self.assertEqual(metrics[0]["value"], 0.75)
        self.assertEqual(metrics[0]["unit"], "native score")
        self.assertEqual(metrics[0]["sampleSize"], 541)
        self.assertEqual(observed["taskVersions"]["ifeval"], 4.0)

    def test_lm_rejects_partial_or_wrong_original_population(self):
        for report in (lm_report(n=50), lm_report(n=50, original=50), lm_report(limit=1), lm_report(n=2, limit=3)):
            with self.assertRaises(ValueError):
                upstream.parse_lm_eval(report, ["ifeval"])
        with self.assertRaises(ValueError):
            upstream.parse_lm_eval(lm_report(n=2, limit=3), ["ifeval"], "diagnostic", 3)
        upstream.parse_lm_eval(lm_report(n=3, limit=3), ["ifeval"], "diagnostic", 3)

    def test_lm_group_expansion_and_known_total(self):
        report = {"results": {"part_a": {"acc,none": 0.5}, "part_b": {"acc,none": 0.4}},
                  "versions": {"part_a": 1, "part_b": 1}, "config": {},
                  "group_subtasks": {"minerva_math500": ["part_a", "part_b"]},
                  "n-samples": {"part_a": {"original": 200, "effective": 200}, "part_b": {"original": 300, "effective": 300}}}
        metrics, _, _ = upstream.parse_lm_eval(report, ["minerva_math500"])
        self.assertEqual(len(metrics), 2)
        report["n-samples"]["part_b"] = {"original": 200, "effective": 200}
        with self.assertRaises(ValueError):
            upstream.parse_lm_eval(report, ["minerva_math500"])
        report["group_subtasks"] = {"minerva_math500": ["minerva_math500"]}
        with self.assertRaises(ValueError):
            upstream.parse_lm_eval(report, ["minerva_math500"])

    def test_lm_native_metadata_is_not_a_score_and_instruction_counts_are_separate(self):
        report = lm_report(n=4, limit=4)
        row = report["results"]["ifeval"]
        row.update({"inst_level_strict_acc,none": 0.5, "inst_level_strict_acc_stderr,none": "N/A"})
        metrics, _, observed = upstream.parse_lm_eval(report, ["ifeval"], "diagnostic", 4)
        self.assertFalse(any(m["id"].endswith(("/name", "/alias", "/sample_len")) for m in metrics))
        instruction = next(m for m in metrics if m["id"] == "ifeval/inst_level_strict_acc,none")
        self.assertEqual(instruction["value"], 0.5)
        self.assertIsNone(instruction["sampleSize"])
        self.assertEqual(observed["metricDenominators"][instruction["id"]]["documentCount"], 4)
        self.assertEqual(observed["metricDenominators"][instruction["id"]]["unit"], "instructions")
        self.assertEqual(observed["taskMetadata"]["ifeval"]["sample_len"], 4)
        row["sample_count"] = {"inst_level_strict_acc,none": 8}
        metrics, _, _ = upstream.parse_lm_eval(report, ["ifeval"], "diagnostic", 4)
        self.assertEqual(next(m for m in metrics if m["id"] == instruction["id"])["sampleSize"], 8)

    def test_lm_native_group_scores_are_preserved_once_without_reaveraging(self):
        group = {"name": "minerva_math500", "alias": "group", "sample_len": 500,
                 "acc,none": 0.44, "acc_stderr,none": 0.02, "sample_count": {"acc,none": 500}}
        report = {"lm_eval_version": "0.4.13", "results": {"minerva_math500": group,
                   "part_a": {"name": "part_a", "sample_len": 200, "acc,none": 0.5},
                   "part_b": {"name": "part_b", "sample_len": 300, "acc,none": 0.4}},
                  "groups": {"minerva_math500": copy.deepcopy(group)},
                  "versions": {"minerva_math500": "2.0", "part_a": 1, "part_b": 1},
                  "group_subtasks": {"minerva_math500": ["part_a", "part_b"]},
                  "n-samples": {"part_a": {"original": 200, "effective": 200}, "part_b": {"original": 300, "effective": 300}}}
        metrics, _, observed = upstream.parse_lm_eval(report, ["minerva_math500"])
        aggregates = [m for m in metrics if m["id"] == "minerva_math500/acc,none"]
        self.assertEqual(len(aggregates), 1)
        self.assertEqual(aggregates[0]["value"], 0.44)
        self.assertEqual(aggregates[0]["sampleSize"], 500)
        self.assertEqual(observed["groupCoverage"]["minerva_math500"]["effective"], 500)
        self.assertEqual(observed["taskVersions"]["minerva_math500"], "2.0")
        report["groups"]["minerva_math500"]["acc,none"] = 0.45
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            upstream.parse_lm_eval(report, ["minerva_math500"])
        report["groups"]["minerva_math500"] = group
        group["sample_count"]["acc,none"] = 400
        with self.assertRaisesRegex(ValueError, "group metric count"):
            upstream.parse_lm_eval(report, ["minerva_math500"])

    def test_lm_metadata_and_declared_metrics_fail_closed(self):
        mutations = [
            lambda r: r["results"]["ifeval"].update(name="different-task"),
            lambda r: r["results"]["ifeval"].update(alias={"untrusted": "object"}),
            lambda r: r["results"]["ifeval"].update(sample_len=540),
            lambda r: r["results"]["ifeval"].update(sample_count={"absent,none": 541}),
            lambda r: r["results"]["ifeval"].update(sample_count={"prompt_level_strict_acc,none": True}),
            lambda r: r["results"]["ifeval"].update(sample_count={"prompt_level_strict_acc,none": 540}),
            lambda r: r.update(lm_eval_version="0.4.14"),
            lambda r: r["versions"].update(ifeval=float("nan")),
            lambda r: r["configs"]["ifeval"].update(task="different-task"),
            lambda r: r["configs"]["ifeval"].update(metric_list=[{"metric": "different_score"}]),
            lambda r: r["results"]["ifeval"].update({"prompt_level_strict_acc,none": "wrong"}),
        ]
        for mutate in mutations:
            report = lm_report()
            mutate(report)
            with self.subTest(mutation=repr(mutate)), self.assertRaises(ValueError):
                upstream.parse_lm_eval(report, ["ifeval"])
    def test_nonfinite_native_metric_rejected(self):
        report = lm_report()
        report["results"]["ifeval"]["prompt_level_strict_acc,none"] = float("nan")
        with self.assertRaises(ValueError):
            upstream.parse_lm_eval(report, ["ifeval"])

    def test_evalplus_plus_score_requires_both_base_and_extended_tests(self):
        report = {"eval": {"HumanEval/0": [{"base_status": "pass", "plus_status": "fail"}],
                           "HumanEval/1": [{"base_status": "fail", "plus_status": "pass"}],
                           "HumanEval/2": [{"base_status": "pass", "plus_status": "pass"}]}}
        metrics, attempts, _ = upstream.parse_evalplus(report, list(report["eval"]))
        self.assertAlmostEqual(metrics[0]["value"], 2 / 3)
        self.assertAlmostEqual(metrics[1]["value"], 1 / 3)
        self.assertEqual([x["passed"] for x in attempts], [False, False, True])
        with self.assertRaises(ValueError):
            upstream.parse_evalplus(report, ["HumanEval/0"])

    def test_ifbench_strict_loose_and_prompt_identity(self):
        strict = [{"prompt": "one", "follow_all_instructions": False, "follow_instruction_list": [True, False]}]
        loose = [{"prompt": "one", "follow_all_instructions": True, "follow_instruction_list": [True, True]}]
        metrics, attempts, _ = upstream.parse_ifbench(strict, loose, ["one"])
        self.assertEqual([m["value"] for m in metrics], [0, 0.5, 1, 1])
        self.assertTrue(attempts[0]["passed"])
        with self.assertRaises(ValueError):
            upstream.parse_ifbench(strict, loose, ["another"])

    def test_tau_all_k_success_is_not_at_least_one_success(self):
        simulations = [{"task_id": task, "reward_info": {"reward": passed}}
                       for task, rewards in (("A", [1, 1, 1, 0]), ("B", [1, 1, 1, 1])) for passed in rewards]
        metrics, attempts, details = upstream.parse_tau({"simulations": simulations}, ["A", "B"], 4)
        self.assertEqual({m["id"]: m["value"] for m in metrics}, {"pass^1": 0.875, "pass^4": 0.5})
        self.assertEqual(len(attempts), 8)
        self.assertTrue(details["coverageComplete"])
        _, attempts, details = upstream.parse_tau({"simulations": simulations[:-1]}, ["A", "B"], 4)
        self.assertEqual(attempts[-1]["status"], "missing")
        self.assertFalse(details["coverageComplete"])

    def test_harbor_missing_trial_keeps_denominator_and_is_incomplete(self):
        row = {"task_name": "case-a", "verifier_result": {"rewards": {"reward": 1}},
               "started_at": "2026-01-01T00:00:00Z", "finished_at": "2026-01-01T00:00:02Z"}
        metrics, attempts, details = upstream.parse_harbor([row], ["case-a", "case-b"])
        self.assertEqual(metrics[0]["value"], 50)
        self.assertEqual(metrics[0]["sampleSize"], 2)
        self.assertEqual(attempts[0]["elapsedSeconds"], 2)
        self.assertEqual(attempts[1]["status"], "missing")
        self.assertFalse(details["coverageComplete"])
        with self.assertRaises(ValueError):
            upstream.parse_harbor([row], ["other"])

    def test_livecodebench_scores_are_scoring_only(self):
        metrics, attempts, _ = upstream.parse_livecodebench([{"pass@1": 0.25, "pass@5": 0.5}, {}], ["q1", "q2"])
        self.assertEqual(attempts, [])
        self.assertIn("excludes generation", metrics[0]["method"])
        with self.assertRaises(ValueError):
            upstream.parse_livecodebench([{"pass@1": 25}], ["q1"])

    def test_tree_and_file_content_pins_reject_mutation(self):
        bundle = self.root / "bundle"
        bundle.mkdir()
        data = bundle / "data.json"
        data.write_bytes(b"{}")
        initial = upstream._tree_hash(bundle)
        upstream._pinned_file({"datasetFile": str(data), "datasetSha256": hashlib.sha256(b"{}").hexdigest()})
        data.write_bytes(b'{"changed":true}')
        self.assertNotEqual(initial, upstream._tree_hash(bundle))
        with self.assertRaises(ValueError):
            upstream._pinned_file({"datasetFile": str(data), "datasetSha256": hashlib.sha256(b"{}").hexdigest()})

    def test_container_argv_requires_pinned_local_image_and_disables_network(self):
        image = "sha256:" + "b" * 64
        with mock.patch.object(upstream.shutil, "which", return_value="/bin/docker"), mock.patch.object(upstream, "_small_command", return_value=json.dumps(image)) as call:
            self.assertEqual(upstream._docker_image({"containerImage": image}), image)
        self.assertEqual(call.call_args.args[0][:3], ["docker", "image", "inspect"])
        argv = upstream._docker_command(self.root, {}, image, "test", ["python", "-m", "official"])
        self.assertEqual(argv[argv.index("--pull") + 1], "never")
        self.assertEqual(argv[argv.index("--network") + 1], "none")
        self.assertNotIn("--privileged", argv)
        with self.assertRaises(ValueError):
            upstream._docker_image({"containerImage": "mutable:latest"})

    def test_artifacts_are_private_and_reject_symlinks(self):
        upstream._private_write(self.root / "trace.json", b"{}")
        refs = upstream._artifact_refs(self.root)
        self.assertEqual(refs[0]["path"], "trace.json")
        self.assertEqual(refs[0]["sensitivity"], "private")
        (self.root / "link.json").symlink_to(self.root / "trace.json")
        with self.assertRaises(ValueError):
            upstream._artifact_refs(self.root)

    def test_local_tokenizer_identity_is_content_based_and_path_private(self):
        first = self.root / "private-operator" / "tokenizer"
        second = self.root / "another-operator" / "tokenizer"
        for path in (first, second):
            path.mkdir(parents=True)
            (path / "tokenizer.json").write_bytes(b'{"model":"fixture"}')
            (path / "tokenizer_config.json").write_bytes(b'{"model_max_length":4096}')
        (first / "model.safetensors").write_bytes(b"weights are not tokenizer source")
        _, identity = upstream._tokenizer_info(str(first))
        self.assertEqual(identity, upstream._tokenizer_info(str(second))[1])
        cfg = config(pythonExecutable=self.fake_python(), tokenizer=str(first), tokenizerSha256=identity["sha256"])
        observed = upstream.preflight("upstream-ifeval", cfg)
        self.assertTrue(observed["ready"], observed["issues"])
        result = upstream.execute_upstream("upstream-ifeval", cfg, self.root / "tokenizer-result")
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["settings"]["tokenizer"], identity)
        self.assertNotIn(str(first), json.dumps(result["settings"]))
        self.assertEqual(result["provenance"]["configuredTokenizer"], str(first))
        (first / "tokenizer.json").write_bytes(b'{"model":"changed"}')
        observed = upstream.preflight("upstream-ifeval", cfg)
        self.assertFalse(observed["ready"])
        self.assertIn("changed", observed["issues"][0])

    def test_livecodebench_output_hash_is_evidence_not_protocol_identity(self):
        results = []

        def fake_score(argv, cwd, env, log_path, timeout_seconds, max_log_bytes):
            root = Path(cwd)
            Path(log_path).write_text("local scorer fixture\n")
            (root / "generation_eval_all.json").write_text(json.dumps([{"question_id": "q1"}]))
            (root / "generation_eval.json").write_text(json.dumps([{"pass@1": 0.5}, {}]))
            return {"status": "completed", "exitCode": 0, "elapsedSeconds": 0.01, "logTruncated": False}

        for number in (1, 2):
            path = self.root / ("samples-" + str(number) + ".json")
            path.write_bytes(upstream._canonical([{"question_id": "q1", "code_list": ["print(" + str(number) + ")"]}]))
            sample_hash = hashlib.sha256(path.read_bytes()).hexdigest()
            cfg = config(samplesFile=str(path), samplesSha256=sample_hash, expectedTaskIds=["q1"],
                         releaseVersion="release_v6", startDate="2025-01-01", endDate="2025-01-31",
                         containerImage="sha256:" + "a" * 64)
            cfg["apiModel"] = "recipe-model-" + str(number)
            readiness = {"ready": True, "requirements": [], "issues": [],
                         "resolved": {"releaseVersion": "release_v6", "expectedCount": 1, "stage": "scoring-only"}}
            with mock.patch.object(upstream, "preflight", return_value=readiness), mock.patch.object(upstream, "_run_command", side_effect=fake_score), mock.patch.object(upstream.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)):
                result = upstream.execute_upstream("upstream-livecodebench", cfg, self.root / ("lcb-" + str(number)))
            self.assertEqual(result["status"], "completed", result.get("error"))
            self.assertEqual(result["provenance"]["inputSamplesSha256"], sample_hash)
            self.assertEqual(next(row for row in result["artifacts"] if row["path"] == "generations.json")["sha256"], sample_hash)
            self.assertNotIn("samplesSha256", result["settings"])
            self.assertNotIn("expectedTaskIds", result["settings"])
            results.append(result)
        self.assertEqual(results[0]["settings"], results[1]["settings"])
        self.assertNotEqual(results[0]["provenance"]["inputSamplesSha256"], results[1]["provenance"]["inputSamplesSha256"])

    def test_ten_thousand_attempts_and_artifacts_keep_full_scores_and_normalize(self):
        root = self.root / "large-native-result"
        native = root / "native"
        native.mkdir(parents=True)
        count = 10000
        for i in range(count):
            (native / ("case-%05d.json" % i)).write_bytes(upstream._canonical({"ordinal": i, "response": "PRIVATE-RAW-GENERATION"}))
        artifacts = upstream._artifact_refs(root)
        attempts = [{"taskId": "task-%05d" % i, "status": "scored", "passed": i % 4 != 0,
                     "reward": int(i % 4 != 0), "elapsedSeconds": 2} for i in range(count)]
        # Put aggregate metrics last to prove selection is not a prefix of rows.
        metrics = [upstream._metric("category-%03d/score" % i, i / 200, "fraction", "native fixture category score", 50) for i in range(150)]
        metrics += [upstream._metric("task_success", 75, "%", "all scheduled native fixture attempts", count),
                    upstream._metric("mean_reward", 0.75, "fraction", "all scheduled native fixture rewards", count),
                    upstream._metric("upstream_execution_time", 20000, "s", "fixture wall time", None)]
        configured = config(expectedTaskIds=[row["taskId"] for row in attempts], taskSetRevision="fixture-v1")
        spec = upstream.BENCHMARKS["upstream-terminal-bench"]
        result = {"schemaVersion": 1, "kind": "upstream", "benchmarkId": spec["id"], "protocolVersion": "1",
                  "startedAt": "2026-01-01T00:00:00Z", "finishedAt": "2026-01-01T06:00:00Z", "status": "completed",
                  "settings": upstream._public_settings(spec, configured, {"driver": "harbor", "frameworkVersion": "0.28.0"}),
                  "metrics": metrics, "attempts": attempts, "artifacts": artifacts,
                  "provenance": {"expectedTaskIds": configured["settings"]["expectedTaskIds"], "privatePath": "/PRIVATE-OPERATOR-PATH/model"},
                  "stages": [{"name": "fixture", "argv": ["PRIVATE-STAGE-DETAIL"]}]}
        original = copy.deepcopy(result)
        upstream._compact_public_evidence(result, root)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["attempts"], [])
        self.assertEqual(len(result["artifacts"]), 2)
        self.assertLessEqual(len(result["metrics"]), 128)
        summary = result["evidenceSummary"]
        self.assertEqual(summary["attemptCount"], count)
        self.assertEqual(summary["retainedAttemptCount"], 0)
        self.assertEqual(summary["attemptStatusCounts"], {"scored": count})
        self.assertEqual(summary["passedAttemptCount"], 7500)
        self.assertEqual(summary["nativeArtifactCount"], count)
        self.assertEqual(summary["metricCount"], len(metrics))
        self.assertEqual(summary["retainedMetricCount"], len(result["metrics"]))
        for key in ("task_success", "mean_reward", "upstream_execution_time"):
            self.assertEqual(next(row for row in result["metrics"] if row["id"] == key),
                             next(row for row in metrics if row["id"] == key))
        self.assertLessEqual(upstream._public_contribution_bytes(result), upstream.MAX_PUBLIC_CONTRIBUTION_BYTES)
        full_path = root / next(row["path"] for row in result["artifacts"] if row["sha256"] == summary["fullResultSha256"])
        self.assertEqual(json.loads(full_path.read_bytes()), original)
        index_path = root / next(row["path"] for row in result["artifacts"] if row["sha256"] == summary["artifactIndexSha256"])
        index = json.loads(index_path.read_bytes())
        self.assertEqual(index["artifacts"], artifacts)
        self.assertEqual(index["artifactCount"], count)
        self.assertEqual(index["totalBytes"], sum(row["bytes"] for row in artifacts))
        for descriptor in result["artifacts"]:
            raw = (root / descriptor["path"]).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), descriptor["sha256"])
            self.assertEqual(len(raw), descriptor["bytes"])

        # Exercise the actual normalizer and server-side JS evidence contract.
        project = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(project / "runner"))
        import benchmark_suite as suite
        stack = {"name": "Synthetic compaction fixture", "execution": "undisclosed", "hosts": [],
                 "components": [{"id": "model", "kind": "model", "name": "fixture", "version": None,
                                 "hostId": None, "config": {"apiModel": "fixture"}}], "edges": []}
        recipe = {"id": "fixture", "stack": stack, "modelComponent": "model", "apiModel": "fixture",
                  "endpoint": "http://127.0.0.1:1/v1", "settings": {}}
        cell = {"id": "001-fixture-upstream-terminal-bench-r1", "recipeId": "fixture",
                "benchmarkId": spec["id"], "repeat": 1, "settings": {}}
        plan = {"catalogVersion": suite.CATALOG["version"], "catalogSha256": suite.digest(suite.CATALOG),
                "runnerSha256": "a" * 64, "recipes": [recipe], "cells": [cell]}
        normalized = suite.normalized_run(plan, cell, result)
        public = suite.canonical(normalized)
        self.assertLess(len(public), 180 * 1024)
        self.assertNotIn(b"PRIVATE-RAW-GENERATION", public)
        self.assertNotIn(b"PRIVATE-OPERATOR-PATH", public)
        self.assertNotIn(b"PRIVATE-STAGE-DETAIL", public)
        self.assertEqual(normalized["evidence"]["result"]["evidenceSummary"], summary)
        code = "import {validateRun} from './lib/core.mjs';import {validateEvidence} from './lib/evidence.mjs';let s='';for await(const c of process.stdin)s+=c;const r=JSON.parse(s);console.log(JSON.stringify([...validateRun(r),...validateEvidence(r)]));"
        checked = subprocess.run(["node", "--input-type=module", "-e", code], cwd=project,
                                 input=public.decode(), text=True, capture_output=True, timeout=20)
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertEqual(json.loads(checked.stdout), [])

    def test_compaction_preserves_failed_status_and_complete_private_rows(self):
        root = self.root / "failed-large"
        root.mkdir()
        result = {"schemaVersion": 1, "kind": "upstream", "benchmarkId": "upstream-tau-bench", "protocolVersion": "1",
                  "startedAt": "2026-01-01T00:00:00Z", "finishedAt": "2026-01-01T00:00:01Z",
                  "status": "failed", "error": "Incomplete native trials", "settings": {}, "artifacts": [],
                  "attempts": [{"taskId": str(i), "status": "missing", "passed": False} for i in range(5000)],
                  "metrics": [upstream._metric("upstream_execution_time", 1, "s", "fixture", None)]}
        upstream._compact_public_evidence(result, root)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["error"], "Incomplete native trials")
        self.assertEqual(result["evidenceSummary"]["attemptStatusCounts"], {"missing": 5000})
        full = json.loads((root / result["artifacts"][0]["path"]).read_bytes())
        self.assertEqual(len(full["attempts"]), 5000)
        self.assertEqual(full["status"], "failed")

    def test_fake_executable_complete_pipeline_and_stable_protocol_identity(self):
        python = self.fake_python()
        cfg = config(pythonExecutable=python, apiKeyEnv="HARNESSARY_FIXTURE_API_KEY")
        with mock.patch.dict(os.environ, {"HARNESSARY_FIXTURE_API_KEY": "test-secret-not-in-receipt"}):
            result = upstream.execute_upstream("upstream-ifeval", cfg, self.root / "out-a")
        self.assertEqual(result["status"], "completed", result.get("error"))
        self.assertEqual(result["metrics"][0]["value"], 0.75)
        self.assertEqual(result["attempts"], [])
        self.assertEqual(result["stages"][0]["status"], "completed")
        self.assertTrue(result["artifacts"])
        self.assertNotIn("test-secret-not-in-receipt", json.dumps(result))
        cfg2 = copy.deepcopy(cfg)
        cfg2.update(apiModel="another/model", recipeId="other-recipe")
        result2 = upstream.execute_upstream("upstream-ifeval", cfg2, self.root / "out-b")
        self.assertEqual(result["settings"], result2["settings"])
        self.assertNotEqual(result["provenance"]["apiModel"], result2["provenance"]["apiModel"])
        self.assertNotIn("stages", result["settings"])
        self.assertNotIn("pythonExecutable", result["settings"]["resolved"])

    def test_failed_process_and_partial_result_do_not_publish_quality(self):
        for mode in ("failure", "partial"):
            cfg = config(pythonExecutable=self.fake_python(mode))
            result = upstream.execute_upstream("upstream-ifeval", cfg, self.root / ("out-" + mode))
            self.assertEqual(result["status"], "failed")
            self.assertEqual([m["id"] for m in result["metrics"]], ["upstream_execution_time"])
            self.assertTrue(result["artifacts"])

    def test_fake_executable_diagnostic_receipt(self):
        cfg = config(pythonExecutable=self.fake_python(), variant="diagnostic", limit=3)
        result = upstream.execute_upstream("upstream-ifeval", cfg, self.root / "diag")
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["metrics"][0]["sampleSize"], 3)
        self.assertEqual(result["settings"]["scope"], "diagnostic")

    def test_subprocess_timeout_and_output_budget(self):
        started = time.monotonic()
        receipt = upstream._run_command([sys.executable, "-c", "import time;time.sleep(10)"], self.root,
                                       os.environ.copy(), self.root / "timeout.log", 0.05, 1024)
        self.assertEqual(receipt["status"], "timed-out")
        self.assertLess(time.monotonic() - started, 5)
        receipt = upstream._run_command([sys.executable, "-c", "print('x'*262144)"], self.root,
                                       os.environ.copy(), self.root / "overflow.log", 5, 1024)
        self.assertEqual(receipt["status"], "output-limit")
        self.assertEqual((self.root / "overflow.log").stat().st_size, 1024)


if __name__ == "__main__":
    unittest.main()
