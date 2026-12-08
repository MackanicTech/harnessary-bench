"""Qualify suite commands in the already-built public .pyz.

Run after the final source build: python tests/benchmark_suite_kit.py
This test does not build the archive, install dependencies, download data or
contact a model/provider. Its only HTTP server is a disposable loopback fixture
that returns 503. Native evaluators and containers are never started.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import zipfile

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "dist/release/public/test-kit/harnessary-test-kit.pyz"
MANIFEST = ROOT / "dist/release/public/test-kit/manifest.json"
sys.path.insert(0, str(ROOT / "sdk"))
from harnessary.artifacts import check_all, normalize


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def sha(data):
    return hashlib.sha256(data).hexdigest()


class UnavailableEndpoint(BaseHTTPRequestHandler):
    """A transport failure is a completed evaluation with zero task success."""

    def log_message(self, *_):
        pass

    def do_POST(self):
        size = int(self.headers.get("Content-Length", "0"))
        if not 0 <= size <= 256 * 1024:
            self.send_error(413)
            return
        raw = self.rfile.read(size)
        try:
            body = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            body = None
        self.server.requests.append({"method": "POST", "path": self.path,
                                     "body": body, "authorization": self.headers.get("Authorization")})
        self.send_response(503)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        self.server.requests.append({"method": "GET", "path": self.path})
        self.send_error(405)


class PublicSuiteKitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not KIT.is_file() or not MANIFEST.is_file():
            raise AssertionError("Build the final public test kit before running this contract test")
        cls.manifest = json.loads(MANIFEST.read_bytes())
        with zipfile.ZipFile(KIT) as archive:
            cls.info = json.loads(archive.read("kit-info.json"))
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), UnavailableEndpoint)
        cls.server.requests = []
        cls.server.daemon_threads = True
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.endpoint = "http://127.0.0.1:" + str(cls.server.server_port) + "/v1"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="harnessary-public-suite-")
        self.directory = Path(self.temp.name)
        # Exercise a downloaded artifact outside the checkout, with spaces.
        self.download = self.directory / "downloaded suite kit.pyz"
        shutil.copyfile(KIT, self.download)
        self.cwd = self.directory / "operator working directory"
        self.cwd.mkdir()
        self.server.requests.clear()
        self.stack = {
            "name": "Synthetic fixture; hardware and revisions unknown",
            "execution": "undisclosed",
            "hosts": [],
            "components": [{"id": "model", "kind": "model", "name": "fixture-only",
                            "version": None, "hostId": None, "config": {"apiModel": "fixture-only"}}],
            "edges": [],
        }
        self.config = {
            "schemaVersion": 1,
            "selection": {"benchmarkIds": ["conversation"]},
            "repeats": 1,
            "cellTimeoutSeconds": 15,
            "rates": {"prefillTps": 1000, "decodeTps": 50, "source": "default"},
            "recipes": [{"id": "fixture-recipe", "stack": self.stack, "modelComponent": "model",
                         "apiModel": "fixture-only", "endpoint": self.endpoint, "settings": {}}],
            "settings": {"conversation": {"caseLimit": 1, "timeoutSeconds": 1}},
        }

    def tearDown(self):
        self.temp.cleanup()

    def invoke(self, args, expected=0):
        env = {key: value for key, value in os.environ.items()
               if key not in ("PYTHONPATH", "HARNESSARY_MODEL_API_KEY", "OPENAI_API_KEY")}
        # A stray environment proxy must not receive the fixture request.
        env.update(HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1", NO_PROXY="")
        result = subprocess.run([sys.executable, "-I", str(self.download), *map(str, args)],
                                cwd=self.cwd, env=env, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=35)
        self.assertEqual(result.returncode, expected,
                         {"argv": args, "stdout": result.stdout[-4000:], "stderr": result.stderr[-4000:]})
        return result

    def compile_plan(self, name="plan", config=None):
        config_path = self.directory / (name + "-config.json")
        config_path.write_bytes(canonical(self.config if config is None else config))
        plan_path = self.directory / (name + ".json")
        output = self.invoke(["suite-plan", "--config", config_path, "--output", plan_path])
        self.assertTrue(plan_path.is_file())
        plan = json.loads(plan_path.read_bytes())
        summary = json.loads(output.stdout)
        self.assertEqual(summary["cells"], len(plan["cells"]))
        self.assertEqual(summary["planSha256"], sha(canonical(plan)))
        self.assertEqual(plan["runnerSha256"], self.info["sourceSetId"])
        self.assertEqual(plan["recipes"][0]["stack"], self.stack)
        return plan_path, plan

    def status(self, output):
        return json.loads(self.invoke(["suite-status", "--output-dir", output]).stdout)

    def validate_javascript(self, run, expect_valid=True):
        script = """
          import {validateRun} from './lib/core.mjs';
          import {validateEvidence} from './lib/evidence.mjs';
          let raw=''; for await (const chunk of process.stdin) raw+=chunk;
          const run=JSON.parse(raw);
          const errors=[...validateRun(run),...validateEvidence(run)];
          console.log(JSON.stringify({errors}));
        """
        result = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT,
                                input=json.dumps(run), capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        validation = json.loads(result.stdout)
        if expect_valid:
            self.assertEqual(validation["errors"], [])
        else:
            self.assertTrue(validation["errors"])

    def assert_single_fixture_request(self):
        self.assertEqual(len(self.server.requests), 1, self.server.requests)
        request = self.server.requests[0]
        self.assertEqual(request["method"], "POST")
        self.assertEqual(request["path"], "/v1/chat/completions")
        self.assertEqual(request["body"]["model"], "fixture-only")
        self.assertFalse(request["body"]["stream"])
        self.assertIsNone(request["authorization"])

    def test_archive_and_source_identity_include_every_suite_resource(self):
        raw = self.download.read_bytes()
        self.assertEqual(sha(raw), self.manifest["download"]["sha256"])
        self.assertEqual(len(raw), self.manifest["download"]["bytes"])
        self.assertEqual(self.info["sourceSetId"], self.manifest["sourceSetId"])
        self.assertEqual(sha(canonical(self.info["runtimeFiles"])), self.info["sourceSetId"])
        required = {
            "runner/benchmark_suite.py", "runner/suite_json.py", "runner/resource_paths.py",
            "runner/suite_workloads.py", "runner/suite_performance.py", "runner/suite_upstream.py",
            "registry/__init__.py", "registry/benchmark-suite-v1.json",
            "registry/suite-workloads-v1.json", "registry/suite-upstream-v1.json",
            "docs/benchmark-suite.md", "docs/benchmark-upstream.md",
        }
        with zipfile.ZipFile(self.download) as archive:
            self.assertTrue(required <= set(archive.namelist()), "Build the final suite sources into the public kit")
            self.assertEqual(set(archive.namelist()), {row["archivePath"] for row in self.manifest["files"]})
            for row in self.manifest["files"]:
                data = archive.read(row["archivePath"])
                self.assertEqual(sha(data), row["sha256"], row["path"])
                self.assertEqual(len(data), row["bytes"], row["path"])
                if not row.get("generated"):
                    self.assertEqual(data, (ROOT / row["path"]).read_bytes(),
                                     "Public kit is stale relative to " + row["path"])
        self.assertEqual(self.server.requests, [])

    def test_catalog_and_individual_or_all_plans_are_offline(self):
        # Same-named local files must not shadow the downloaded runner.
        (self.cwd / "benchmark_suite.py").write_text("raise RuntimeError('working-directory module imported')\n")
        catalog = json.loads(self.invoke(["suite-catalog", "--json"]).stdout)
        self.assertEqual(catalog, json.loads((ROOT / "registry/benchmark-suite-v1.json").read_bytes()))
        self.assertEqual([p.name for p in self.cwd.iterdir()], ["benchmark_suite.py"])
        _, plan = self.compile_plan()
        self.assertEqual(plan["selection"], ["conversation"])
        self.assertEqual(len(plan["cells"]), 1)
        self.assertEqual(plan["cells"][0]["settings"]["caseLimit"], 1)
        self.assertEqual(plan["catalogSha256"], sha(canonical(catalog)))
        all_config = copy.deepcopy(self.config)
        all_config["selection"] = {"all": True}
        _, all_plan = self.compile_plan("all-plan", all_config)
        expected = [row["id"] for row in catalog["benchmarks"]]
        self.assertEqual(all_plan["selection"], expected)
        self.assertEqual(len(all_plan["cells"]), len(expected))
        self.assertIn("upstream-livecodebench", all_plan["estimate"]["unknownIds"])
        self.assertEqual(self.server.requests, [], "Catalog/plan must not issue model or discovery requests")

    def test_public_run_status_resume_validation_and_sdk_normalization(self):
        plan_path, plan = self.compile_plan()
        output = self.directory / "completed suite"
        self.invoke(["suite-run", "--plan", plan_path, "--output-dir", output, "--execute"])
        self.assert_single_fixture_request()
        report = self.status(output)
        self.assertEqual(report["counts"]["complete"], 1)
        self.assertEqual(report["counts"]["failed"], 0)
        self.assertEqual(report["counts"]["pending"], 0)
        cell = report["cells"][0]
        self.assertEqual(cell["state"], "complete")
        run_path = output / cell["resultPath"]
        receipt_path = output / cell["cellId"] / "receipt.json"
        original_run, original_receipt = run_path.read_bytes(), receipt_path.read_bytes()
        run = json.loads(original_run)
        metrics = {metric["id"]: metric for metric in run["metrics"]}
        self.assertEqual(metrics["task_success"]["value"], 0)
        self.assertEqual(metrics["task_success"]["sampleSize"], 1)
        self.assertEqual(metrics["response_success"]["value"], 0)
        attempt = run["evidence"]["result"]["attempts"][0]
        self.assertEqual(attempt["status"], "failed")
        self.assertEqual(attempt["requestStatuses"], ["http-error"])
        self.assertEqual(run["stack"]["execution"], "undisclosed")
        self.assertEqual(run["stack"]["hosts"], [])
        model = next(component for component in run["stack"]["components"] if component["id"] == "model")
        self.assertIsNone(model["version"])
        self.assertIsNone(model["hostId"])
        self.assertEqual(run["evidence"]["planSha256"], sha(canonical(plan)))
        self.assertEqual(run["benchmark"]["constraints"]["runnerSha256"], self.info["sourceSetId"])
        self.assertEqual(run["source"]["kind"], "runner")
        self.assertIn(self.info["sourceSetId"], run["source"]["reference"])
        self.assertIn(sha(self.download.read_bytes()), run["source"]["reference"])
        self.assertEqual(sha(original_run), cell["runSha256"])
        self.validate_javascript(run)
        changed = copy.deepcopy(run)
        next(metric for metric in changed["metrics"] if metric["id"] == "task_success")["value"] = 100
        self.validate_javascript(changed, expect_valid=False)
        rows, notes = normalize(output)
        self.assertEqual(check_all(rows), [run])
        self.assertIn('"complete": 1', notes[0])
        self.invoke(["suite-run", "--plan", plan_path, "--output-dir", output, "--execute", "--resume"])
        self.assert_single_fixture_request()
        self.assertEqual(run_path.read_bytes(), original_run)
        self.assertEqual(receipt_path.read_bytes(), original_receipt)
        resumed = self.status(output)
        self.assertEqual(resumed["counts"]["complete"], 1)
        self.assertEqual(resumed["remainingEstimate"]["seconds"], 0)

    def test_missing_upstream_is_blocked_retained_and_never_retried(self):
        cfg = copy.deepcopy(self.config)
        cfg["selection"] = {"benchmarkIds": ["conversation", "upstream-livecodebench"]}
        plan_path, plan = self.compile_plan("mixed-plan", cfg)
        output = self.directory / "mixed suite"
        self.invoke(["suite-run", "--plan", plan_path, "--output-dir", output, "--execute"], expected=2)
        self.assert_single_fixture_request()
        report = self.status(output)
        self.assertEqual(len(report["cells"]), 2)
        self.assertEqual(report["counts"]["complete"], 1)
        self.assertEqual(report["counts"]["blocked"], 1)
        self.assertEqual(report["counts"]["failed"], 0)
        blocked = next(cell for cell in report["cells"] if cell["benchmarkId"] == "upstream-livecodebench")
        self.assertEqual(blocked["state"], "blocked")
        self.assertEqual(blocked["reason"], "requirements")
        self.assertTrue(blocked["issues"])
        self.assertIn("containerImage", " ".join(blocked["issues"]))
        folder = output / blocked["cellId"]
        self.assertFalse((folder / "run.json").exists())
        receipt = (folder / "receipt.json").read_bytes()
        self.assertEqual(json.loads(receipt)["planSha256"], sha(canonical(plan)))
        self.assertIn("upstream-livecodebench", (output / "report.md").read_text())
        rows, notes = normalize(output)
        self.assertEqual(len(check_all(rows)), 1)
        self.assertEqual(rows[0]["benchmark"]["id"], "harnessary-suite/conversation")
        self.assertIn('"blocked": 1', notes[0])
        self.assertIn('"complete": 1', notes[0])
        self.invoke(["suite-run", "--plan", plan_path, "--output-dir", output, "--execute", "--resume"], expected=2)
        self.assert_single_fixture_request()
        self.assertEqual((folder / "receipt.json").read_bytes(), receipt)
        self.assertEqual(self.status(output)["counts"]["blocked"], 1)


if __name__ == "__main__":
    unittest.main()
