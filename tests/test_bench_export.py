"""Constructed local evidence only: export privacy, integrity and batch boundaries."""
import copy
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runner"))
import benchmark_suite as suite
import bench_export as export


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.run = self.root / "synthetic-run"
        self.run.mkdir()
        stack = {"name": "Constructed export fixture", "execution": "undisclosed", "hosts": [], "components": [{"id": "model", "kind": "model", "name": "fixture", "version": None, "hostId": None, "config": {"apiModel": "fixture"}}], "edges": []}
        self.config = {"schemaVersion": 1, "selection": {"benchmarkIds": ["conversation"]}, "repeats": 4,
                       "recipes": [{"id": "recipe-" + str(i), "stack": copy.deepcopy(stack), "modelComponent": "model", "apiModel": "fixture", "endpoint": "http://127.0.0.1:1/v1", "settings": {}} for i in range(3)],
                       "settings": {"conversation": {"caseLimit": 1}}}
        config_path = self.root / "config.json"
        config_path.write_text(json.dumps(self.config))
        self.plan = suite.compile_plan(config_path)
        suite.write_json(self.run / "plan.json", self.plan)
        for cell in self.plan["cells"]:
            folder = self.run / cell["id"]
            folder.mkdir()
            result = {"schemaVersion": 1, "kind": "workload", "benchmarkId": cell["benchmarkId"], "protocolVersion": "1", "startedAt": "2026-01-01T00:00:00Z", "finishedAt": "2026-01-01T00:00:01Z", "settings": cell["settings"], "metrics": [{"id": "synthetic_count", "value": 1, "unit": "count", "method": "constructed fixture, not a benchmark measurement", "sampleSize": 1}]}
            run = suite.normalized_run(self.plan, cell, result)
            suite.write_json(folder / "run.json", run)
            suite.write_json(folder / "receipt.json", {"cellId": cell["id"], "planSha256": suite.digest(self.plan), "state": "complete", "runSha256": hashlib.sha256((folder / "run.json").read_bytes()).hexdigest()})

    def tearDown(self):
        self.temp.cleanup()

    def test_submission_batches_are_local_bounded_and_keep_noncomplete_outcomes(self):
        last = self.run / self.plan["cells"][-1]["id"] / "receipt.json"
        receipt = json.loads(last.read_text()); receipt.update(state="blocked", runSha256=None)
        last.write_text(json.dumps(receipt))
        with mock.patch("socket.create_connection", side_effect=AssertionError("No network")), mock.patch("subprocess.run", side_effect=AssertionError("No evaluator")):
            result = export.export_submission(self.run, self.root / "review")
        self.assertFalse(result["uploaded"])
        self.assertEqual(result["selectedCellCount"], 12)
        self.assertEqual(result["recordCount"], 11)
        self.assertEqual([b["recordCount"] for b in result["batches"]], [10, 1])
        self.assertEqual(result["outcomes"][-1]["originalState"], "blocked")
        self.assertFalse(result["outcomes"][-1]["exported"])
        for batch in result["batches"]:
            raw = (self.root / "review" / batch["path"]).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), batch["sha256"])
            self.assertLessEqual(len(raw), export.MAX_BATCH)

    def test_diagnostics_redact_credentials_and_pin_original_bytes(self):
        folder = self.run / self.plan["cells"][0]["id"]
        gateway = "http://127.0.0.1:54321/" + "a" * 48 + "/v1"
        raw = json.dumps({"config": {"api_key": "synthetic-gateway-secret"}, "argv": ["--api-key", "synthetic-argv-secret", "api_key=synthetic-inline-secret"], "message": "configured-value-synthetic", "gateway": gateway}).encode()
        (folder / "adapter-result.json").write_bytes(raw)
        (folder / "checkpoint").mkdir()
        (folder / "checkpoint" / "private.json").write_text('{"notExported":true}')
        with mock.patch.dict(os.environ, {"HARNESSARY_TEST_API_KEY": "configured-value-synthetic"}):
            result = export.export_diagnostics(self.run, self.root / "review.zip")
        self.assertFalse(result["uploaded"])
        with zipfile.ZipFile(result["output"]) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            name = "synthetic-run/" + self.plan["cells"][0]["id"] + "/adapter-result.json"
            exported = archive.read(name)
            for secret in (b"synthetic-gateway-secret", b"synthetic-argv-secret", b"synthetic-inline-secret", b"configured-value-synthetic"):
                self.assertNotIn(secret, exported)
            entry = next(item for item in manifest["files"] if item["path"] == name)
            self.assertEqual(entry["sourceSha256"], hashlib.sha256(raw).hexdigest())
            self.assertEqual(entry["sha256"], hashlib.sha256(exported).hexdigest())
            self.assertTrue(entry["redacted"])
            self.assertNotIn(("a" * 48).encode(), exported)
            self.assertIn(b"redacted-checkpoint-gateway", exported)
            self.assertFalse(any("checkpoint" in name for name in archive.namelist()))
        self.assertEqual((folder / "adapter-result.json").read_bytes(), raw)

    def test_export_rejects_tampering_and_existing_destinations(self):
        export.export_submission(self.run, self.root / "review")
        with self.assertRaisesRegex(ValueError, "new destination"):
            export.export_submission(self.run, self.root / "review")
        path = self.run / self.plan["cells"][0]["id"] / "run.json"
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "changed"):
            export.export_submission(self.run, self.root / "tampered")
        self.assertFalse((self.root / "tampered").exists())

    def test_interrupted_structured_files_still_redact_known_credentials(self):
        for raw, suffix in ((b'{"api_key":"synthetic-not-in-environment","unfinished":', ".json"),
                            (b'{"api_key":"synthetic-not-in-environment"}\n{"password":"unfinished-secret', ".jsonl")):
            redacted = export._redacted(raw, suffix, [])
            self.assertNotIn(b"synthetic-not-in-environment", redacted)
            self.assertNotIn(b"unfinished-secret", redacted)
            self.assertIn(b"[redacted]", redacted)

    def test_native_envelope_failure_records_and_preserves_explicit_stage(self):
        cell = self.plan["cells"][0]
        result = json.loads((self.run / cell["id"] / "run.json").read_text())["evidence"]["result"]
        destination = self.root / "failed-envelope"
        destination.mkdir()
        with mock.patch("suite_workloads.execute_workload", return_value=result), mock.patch.object(suite, "normalized_run", side_effect=ValueError("constructed envelope failure")):
            with self.assertRaisesRegex(ValueError, "constructed envelope"):
                suite.execute_cell(self.run / "plan.json", cell["id"], destination)
        error = json.loads((destination / "adapter-error.json").read_text())
        self.assertEqual(error["stages"], {"execution": "complete", "scoring": "complete", "import": "failed"})
        projected = suite.result_details(error, result)
        self.assertEqual(projected["stages"]["import"], "failed")
        self.assertEqual(projected["recovery"]["action"], "inspect")

    def test_exports_refuse_symlinks_and_input_nested_destinations(self):
        with self.assertRaisesRegex(ValueError, "outside"):
            export.export_diagnostics(self.run, self.run / "review.zip")
        (self.root / "alias").mkdir()
        traversal = self.root / "alias" / ".." / "synthetic-run" / "review.zip"
        with self.assertRaisesRegex(ValueError, "outside"):
            export.export_diagnostics(self.run, traversal)
        with self.assertRaisesRegex(ValueError, "outside"):
            export.export_submission(self.run, traversal.with_suffix(""))
        if hasattr(os, "symlink"):
            (self.run / "linked").symlink_to(self.root, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "Symlink"):
                export.export_diagnostics(self.run, self.root / "review.zip")

    def test_stage_outcomes_do_not_treat_import_as_execution_failure(self):
        report = {"kind": "upstream", "status": "failed", "settings": {"driver": "lm-eval"}, "stages": [{"name": "evaluate", "status": "completed", "exitCode": 0}]}
        detail = suite.adapter_outcomes(report, "failed")
        self.assertEqual(detail["stages"], {"execution": "complete", "scoring": "complete", "import": "failed"})
        self.assertEqual(detail["recovery"]["action"], "reprocess")
        report["stages"][0].update(status="failed", exitCode=1)
        self.assertEqual(suite.adapter_outcomes(report, "failed")["stages"]["execution"], "failed")
        report["stages"] = [{"name": "generate", "status": "completed", "exitCode": 0}]
        generated = suite.adapter_outcomes(report, "failed")
        self.assertEqual(generated["stages"], {"execution": "complete", "scoring": "unknown", "import": "unknown"})
        self.assertEqual(generated["recovery"]["action"], "inspect")
        report["stages"].append({"name": "sandboxed-grading", "status": "failed", "exitCode": 1})
        self.assertEqual(suite.adapter_outcomes(report, "failed")["stages"]["scoring"], "failed")

    def test_versioned_task_set_and_incomplete_coverage_are_explicit(self):
        cell = self.plan["cells"][0]
        run = json.loads((self.run / cell["id"] / "run.json").read_text())
        result = run["evidence"]["result"]
        result["protocolVersion"] = "2"
        normalized = suite.normalized_run(self.plan, cell, result)
        self.assertEqual(normalized["benchmark"]["version"], "2")
        self.assertEqual(normalized["benchmark"]["taskSet"], "conversation-v2")
        details = suite.result_details({"state": "complete"}, {"kind": "performance", "cellResults": [{"coverage": {"state": "incomplete", "reason": "request-cap-before-duration"}}]})
        self.assertEqual(details["state"], "complete")
        self.assertEqual(details["coverageState"], "incomplete")
        self.assertTrue(details["warnings"])


if __name__ == "__main__":
    unittest.main()
