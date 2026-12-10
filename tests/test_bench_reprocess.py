"""Artifact-only recovery contracts using constructed, shareable reports."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runner"))
import benchmark_suite as suite
import bench_reprocess as recovery
import suite_upstream as upstream


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()
    path.write_bytes(raw)
    return raw


def hash_bytes(raw):
    return hashlib.sha256(raw).hexdigest()


class ReprocessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="harnessary-reprocess-fixture-")
        self.root = Path(self.temp.name)
        self.source = self.root / "export" / "retained-run"
        self.dest = self.root / "reprocessed"
        self.resolved = {"driver": "lm-eval", "executionMode": "generation", "frameworkVersion": "0.4.13",
                         "tasks": ["ifeval"], "taskDefinitionsSha256": "a" * 64,
                         "pythonExecutable": "/synthetic/prepared/python"}
        stack = {"name": "Constructed fixture", "execution": "undisclosed", "hosts": [],
                 "components": [{"id": "model", "kind": "model", "name": "fixture", "version": None,
                                  "hostId": None, "config": {"apiModel": "fixture-model"}}], "edges": []}
        config = {"schemaVersion": 1, "selection": {"benchmarkIds": ["upstream-ifeval"]}, "repeats": 1,
                  "recipes": [{"id": "fixture", "stack": stack, "modelComponent": "model",
                               "apiModel": "fixture-model", "endpoint": "http://127.0.0.1:1/v1", "settings": {}}],
                  "settings": {"upstream-ifeval": {"variant": "diagnostic", "limit": 2}}}
        config_path = self.root / "config.json"
        write(config_path, config)
        ready = {"ready": True, "issues": [], "requirements": [], "resolved": self.resolved}
        with mock.patch.object(upstream, "preflight", return_value=ready):
            self.plan = suite.compile_plan(config_path)
        # This is a retained run from a different release/Python. Normal resume
        # must still reject it, while artifact-only reprocessing is allowed.
        self.plan["runnerSha256"] = "e" * 64
        self.plan["pythonVersion"] = "3.10.0"
        self.cell = self.plan["cells"][0]
        self.attempt = self.source / self.cell["id"] / "attempts" / "0001"
        self.report_path = self.attempt / "upstream" / "results" / "fixture" / "results_fixture.json"
        self.report = {"lm_eval_version": "0.4.13",
                       "results": {"ifeval": {"name": "ifeval", "alias": "IFEval fixture", "sample_len": 2,
                                               "prompt_level_strict_acc,none": 0.5, "prompt_level_strict_acc_stderr,none": 0.25}},
                       "versions": {"ifeval": 4.0}, "n-samples": {"ifeval": {"original": 541, "effective": 2}},
                       "configs": {"ifeval": {"task": "ifeval", "metric_list": [{"metric": "prompt_level_strict_acc"}]}},
                       "config": {"limit": 2.0, "model": "local-chat-completions",
                                  "model_args": {"model": "fixture-model", "base_url": "http://127.0.0.1:1/fixture-gateway/chat/completions"}}}
        report_raw = write(self.report_path, self.report)
        resolved_config = suite.cell_config(self.plan, self.cell)
        self.adapter = {"schemaVersion": 1, "kind": "upstream", "benchmarkId": "upstream-ifeval", "protocolVersion": "1",
                        "startedAt": "2026-01-01T00:00:00.000Z", "finishedAt": "2026-01-01T00:00:02.000Z",
                        "status": "failed", "error": "Invalid upstream metric value", "attempts": [],
                        "settings": upstream._public_settings(upstream.BENCHMARKS["upstream-ifeval"], resolved_config, self.resolved),
                        "metrics": [{"id": "upstream_execution_time", "value": 2.0, "unit": "s", "method": "Original active execution", "sampleSize": None}],
                        "provenance": {"apiModel": "fixture-model", "recipeId": "fixture", "resolved": self.resolved},
                        "stages": [{"name": "evaluate", "status": "completed", "exitCode": 0, "elapsedSeconds": 1.8}],
                        "artifacts": [{"path": self.report_path.relative_to(self.attempt).as_posix(), "bytes": len(report_raw),
                                       "sha256": hash_bytes(report_raw), "mediaType": "application/json", "sensitivity": "private"}]}
        self.receipt = {"cellId": self.cell["id"], "planSha256": suite.digest(self.plan), "attemptCount": 1,
                        "state": "failed", "reason": "adapter-validation", "activeSeconds": 2.5}
        write(self.source / "plan.json", self.plan)
        write(self.source / self.cell["id"] / "receipt.json", self.receipt)
        write(self.attempt / "adapter-result.json", self.adapter)

    def tearDown(self):
        self.temp.cleanup()

    def recover(self, **kwargs):
        # The implementation must not accidentally fall back to execution or
        # environment probes while recovering a previously completed report.
        with mock.patch("socket.create_connection", side_effect=AssertionError("Unexpected endpoint request")), \
             mock.patch("subprocess.Popen", side_effect=AssertionError("Unexpected child process")), \
             mock.patch.object(upstream, "preflight", side_effect=AssertionError("Unexpected evaluator preflight")), \
             mock.patch.object(upstream, "execute_upstream", side_effect=AssertionError("Unexpected evaluator run")):
            return recovery.reprocess_run(self.source, self.dest, **kwargs)

    def test_original_bytes_recover_with_new_normalizer_and_unchanged_execution(self):
        before = {p: p.read_bytes() for p in self.source.rglob("*") if p.is_file()}
        with self.assertRaisesRegex(ValueError, "Runner or Python changed"):
            suite.check_plan(self.plan)
        result = self.recover()
        self.assertEqual(result["counts"], {"reprocessed": 1, "publicationEligible": 1})
        self.assertEqual(result["newInferenceRequests"], 0)
        self.assertEqual(result["newEvaluatorExecutions"], 0)
        folder = self.dest / self.cell["id"]
        normalized = json.loads((folder / "run.json").read_bytes())
        receipt = json.loads((folder / "normalization.json").read_bytes())
        adapter = json.loads((folder / "adapter-result.json").read_bytes())
        self.assertEqual(normalized["recordedAt"], self.adapter["finishedAt"])
        self.assertEqual(receipt["original"]["runnerSha256"], "e" * 64)
        self.assertNotEqual(receipt["normalizer"]["runnerSha256"], "e" * 64)
        self.assertEqual(receipt["originalState"], "failed")
        self.assertEqual(adapter["metrics"][-1], self.adapter["metrics"][0])
        self.assertEqual(adapter["stages"], self.adapter["stages"])
        self.assertTrue(all(path.read_bytes() == raw for path, raw in before.items()))
        code = "import {validateRun} from './lib/core.mjs';import {validateEvidence} from './lib/evidence.mjs';let s='';for await(const c of process.stdin)s+=c;const r=JSON.parse(s);console.log(JSON.stringify([...validateRun(r),...validateEvidence(r)]));"
        checked = subprocess.run(["node", "--input-type=module", "-e", code], input=json.dumps(normalized), text=True, capture_output=True, cwd=ROOT)
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertEqual(json.loads(checked.stdout), [])
        for artifact in adapter["artifacts"]:
            self.assertEqual(hash_bytes((folder / artifact["path"]).read_bytes()), artifact["sha256"])
        with mock.patch("socket.create_connection", side_effect=AssertionError("Unexpected request")), \
             mock.patch("subprocess.Popen", side_effect=AssertionError("Unexpected process")):
            verified = recovery.verified_reprocessed_runs(self.dest, self.source)
        self.assertEqual(len(verified), 1)
        self.assertEqual(verified[0]["run"], normalized)
        self.assertEqual(receipt["derived"]["runSha256"], hash_bytes((folder / "run.json").read_bytes()))
        self.assertEqual(receipt["derived"]["adapterSha256"], hash_bytes((folder / "adapter-result.json").read_bytes()))

    def test_derived_verifier_rejects_changed_records_and_duplicate_cells(self):
        result = self.recover()
        folder = self.dest / self.cell["id"]
        path = folder / "run.json"
        original = path.read_bytes()
        path.write_bytes(original + b" ")
        with self.assertRaisesRegex(ValueError, "Derived artifact bytes"):
            recovery.verified_reprocessed_runs(self.dest, self.source)
        path.write_bytes(original)
        result["cells"].append(copy.deepcopy(result["cells"][0]))
        write(self.dest / "reprocess-report.json", result)
        with self.assertRaisesRegex(ValueError, "duplicate reprocessed cell"):
            recovery.verified_reprocessed_runs(self.dest, self.source)

    def test_derived_verifier_rejects_rehashed_fake_scores(self):
        result = self.recover()
        row = result["cells"][0]
        folder = self.dest / self.cell["id"]
        path = folder / "run.json"
        run = json.loads(path.read_bytes())
        run["metrics"][0]["value"] = 0.99
        row["runSha256"] = hash_bytes(write(path, run))
        write(self.dest / "reprocess-report.json", result)
        with self.assertRaisesRegex(ValueError, "Derived metrics or envelope"):
            recovery.verified_reprocessed_runs(self.dest, self.source)

    def test_changed_bytes_are_not_repaired_by_ignoring_hashes(self):
        self.report_path.write_bytes(self.report_path.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "source hash"):
            self.recover()
        self.assertFalse(self.dest.exists())

    def test_failed_evaluator_and_mismatched_model_refuse_without_execution(self):
        self.adapter["stages"][0]["exitCode"] = 1
        write(self.attempt / "adapter-result.json", self.adapter)
        with self.assertRaisesRegex(ValueError, "Evaluator did not complete"):
            self.recover()
        self.assertFalse(self.dest.exists())
        self.adapter["stages"][0]["exitCode"] = 0
        self.adapter["provenance"]["apiModel"] = "other-model"
        write(self.attempt / "adapter-result.json", self.adapter)
        with self.assertRaisesRegex(ValueError, "model/recipe"):
            self.recover()
        self.assertFalse(self.dest.exists())

    def test_plan_changes_and_unsafe_artifact_paths_refuse(self):
        altered = copy.deepcopy(self.plan)
        altered["recipes"][0]["stack"]["name"] = "changed recipe"
        write(self.source / "plan.json", altered)
        with self.assertRaisesRegex(ValueError, "frozen plan"):
            self.recover()
        write(self.source / "plan.json", self.plan)
        self.adapter["artifacts"][0]["path"] = "../../results_escape.json"
        write(self.attempt / "adapter-result.json", self.adapter)
        with self.assertRaisesRegex(ValueError, "relative retained artifact"):
            self.recover()
        self.assertFalse(self.dest.exists())

    def make_redacted_export(self):
        source_hashes = {p: hash_bytes(p.read_bytes()) for p in self.source.rglob("*") if p.is_file()}
        self.report["config"]["model_args"]["base_url"] = "http://127.0.0.1:1/[redacted-gateway]/chat/completions"
        write(self.report_path, self.report)
        entries = [{"path": p.relative_to(self.source.parent).as_posix(), "bytes": p.stat().st_size,
                    "sha256": hash_bytes(p.read_bytes()), "sourceSha256": source_hashes[p]} for p in sorted(source_hashes)]
        manifest = {"runDirectory": self.source.name, "planIdentitySha256": suite.digest(self.plan),
                    "redaction": "Constructed gateway-path redaction fixture", "files": entries}
        path = self.source.parent / "diagnostics-manifest.json"
        write(path, manifest)
        return path, manifest

    def test_redacted_export_needs_explicit_derivative_mode_and_preserves_both_hashes(self):
        manifest_path, manifest = self.make_redacted_export()
        with self.assertRaisesRegex(ValueError, "explicit --allow-redacted"):
            self.recover(diagnostics_manifest=manifest_path)
        self.assertFalse(self.dest.exists())
        result = self.recover(diagnostics_manifest=manifest_path, allow_redacted=True)
        self.assertEqual(result["scope"], "redacted-diagnostic-derivative")
        self.assertEqual(result["counts"]["publicationEligible"], 0)
        self.assertEqual(list(self.dest.rglob("run.json")), [])
        folder = self.dest / self.cell["id"]
        normalized = json.loads((folder / "normalization.json").read_bytes())
        pin = normalized["original"]["aggregate"]
        self.assertNotEqual(pin["sha256"], pin["sourceSha256"])
        self.assertFalse(pin["originalBytesVerified"])
        self.assertEqual(pin["sourceSha256"], self.adapter["artifacts"][0]["sha256"])
        adapter = json.loads((folder / "adapter-result.json").read_bytes())
        self.assertNotIn("upstreamAggregateSha256", adapter["provenance"]["observed"])
        self.assertIn("exportAggregateCanonicalSha256", adapter["provenance"]["observed"])
        with self.assertRaisesRegex(ValueError, "redacted diagnostic derivatives"):
            recovery.verified_reprocessed_runs(self.dest, self.source)

    def test_export_manifest_missing_required_artifact_is_precise(self):
        path, manifest = self.make_redacted_export()
        manifest["files"] = [item for item in manifest["files"] if item["path"] != self.report_path.relative_to(self.source.parent).as_posix()]
        write(path, manifest)
        with self.assertRaisesRegex(ValueError, "absent from the diagnostics manifest"):
            self.recover(diagnostics_manifest=path, allow_redacted=True)
        self.assertFalse(self.dest.exists())

    def test_unknown_catalog_is_reviewable_without_inventing_current_identity(self):
        self.plan["catalogSha256"] = "d" * 64
        self.receipt["planSha256"] = suite.digest(self.plan)
        write(self.source / "plan.json", self.plan)
        write(self.source / self.cell["id"] / "receipt.json", self.receipt)
        result = self.recover()
        self.assertEqual(result["counts"]["publicationEligible"], 0)
        self.assertIn("original catalog", result["cells"][0]["issue"])
        self.assertEqual(list(self.dest.rglob("run.json")), [])
        self.assertTrue((self.dest / self.cell["id"] / "adapter-result.json").is_file())

    def test_outputs_cannot_replace_originals_or_prior_reprocessing(self):
        with self.assertRaisesRegex(ValueError, "outside the original"):
            recovery.reprocess_run(self.source, self.source / "derived")
        self.dest.mkdir()
        with self.assertRaisesRegex(ValueError, "new output directory"):
            self.recover()

    def test_parent_traversal_cannot_alias_output_inside_original_run_or_export(self):
        alias = self.root / "alias"
        alias.mkdir()
        aliased_source = alias / ".." / "export" / self.source.name
        nested = alias / ".." / "export" / self.source.name / "derived"
        for source, output in ((self.source, nested), (aliased_source, self.source / "derived")):
            with self.subTest(source=source, output=output):
                with self.assertRaisesRegex(ValueError, "outside the original"):
                    recovery.reprocess_run(source, output)
        manifest, _ = self.make_redacted_export()
        with self.assertRaisesRegex(ValueError, "outside the original"):
            recovery.reprocess_run(aliased_source, alias / ".." / "export" / "derived",
                                   diagnostics_manifest=alias / ".." / "export" / manifest.name,
                                   allow_redacted=True)
        self.assertFalse((self.source / "derived").exists())
        self.assertFalse((self.source.parent / "derived").exists())

    def test_no_symlink_or_duplicate_json_input(self):
        original = self.report_path.read_bytes()
        target = self.root / "outside.json"
        target.write_bytes(original)
        self.report_path.unlink()
        self.report_path.symlink_to(target)
        with self.assertRaisesRegex(ValueError, "Symlink"):
            self.recover()
        self.report_path.unlink()
        self.report_path.write_bytes(b'{"results":{},"results":{}}')
        with self.assertRaisesRegex(ValueError, "Duplicate JSON"):
            self.recover()
        self.assertFalse(self.dest.exists())


if __name__ == "__main__":
    unittest.main()
