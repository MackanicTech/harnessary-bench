"""Exercise supervised commands from both shipped distributions outside checkout."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]


class LocalModel(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.server.requests += 1
        body = json.dumps({"choices": [{"message": {"role": "assistant", "content": "{}"}, "finish_reason": "stop"}],
                           "usage": {"prompt_tokens": 10, "completion_tokens": 1}}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)


class DistributionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(); cls.work = Path(cls.temp.name)
        cls.addClassCleanup(cls.temp.cleanup)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), LocalModel); cls.server.requests = 0
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True); cls.thread.start()
        cls.env = {key: value for key, value in os.environ.items() if not key.startswith("HARNESSARY_") and key != "PYTHONPATH"}
        for script in ("build-test-kit.py", "build-python-package.py"):
            build = subprocess.run([sys.executable, str(ROOT / "scripts" / script)], cwd=cls.work,
                                   capture_output=True, text=True, timeout=120, env=cls.env)
            if build.returncode:
                raise AssertionError(build.stdout + build.stderr)
        version = json.loads((ROOT / "registry/bench-release.json").read_bytes())["version"]
        catalog = json.loads((ROOT / "dist/release/test-kit-catalog.json").read_text(encoding="utf-8"))
        if catalog["manifest"]["bench"]["version"] != version:
            raise AssertionError("Portable catalog and executable Bench versions differ")
        if not {"reprocess", "export-diagnostics", "export-submission"} <= set(catalog["manifest"]["bench"]["commands"]):
            raise AssertionError("Portable catalog is missing recovery/export commands")
        wheel = ROOT / ("dist/python/harnessary-" + version + "-py3-none-any.whl")
        cls.installed = cls.work / "installed"
        install = subprocess.run([sys.executable, "-m", "pip", "install", "--no-index", "--no-deps", "--target", str(cls.installed), str(wheel)],
                                 capture_output=True, text=True, timeout=60, env=cls.env)
        if install.returncode:
            raise AssertionError(install.stdout + install.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close(); cls.thread.join()

    def exercise(self, command, environment):
        folder = self.work / self.id().rsplit(".", 1)[-1]; folder.mkdir()
        def invoke(*args, expected=0):
            result = subprocess.run([*command, *args], cwd=folder, env=environment,
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
            return result.stdout
        invoke("init", "--api-model", "fixture", "--endpoint", f"http://127.0.0.1:{self.server.server_port}/v1", "--preset", "quick")
        config_path = folder / "harnessary.json"
        config = json.loads(config_path.read_text())
        config["selection"] = {"benchmarkIds": ["reasoning"]}
        config["settings"] = {"reasoning": {"caseLimit": 1, "timeoutSeconds": 2}}
        config_path.write_text(json.dumps(config))
        summary = json.loads(invoke("plan", "--output", "frozen.json"))
        self.assertEqual(summary["selectedCells"], 1)
        before = self.server.requests
        invoke("run", "--plan", "frozen.json", "--output-dir", "run", "--offline-checks", "--offline")
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            report = json.loads(invoke("status", "--run-dir", "run", "--json"))
            if report["state"] in ("completed", "completed-with-issues", "interrupted") and not report["supervisorActive"]:
                break
            time.sleep(.1)
        self.assertEqual(report["state"], "completed", report)
        self.assertEqual(self.server.requests - before, 1)
        self.assertEqual(report["progress"]["completed"], 1)
        self.assertTrue(report["offline"])
        invoke("monitor", "--run-dir", "run", "--once")
        diagnostics = json.loads(invoke("diagnose", "--run-dir", "run", "--json"))
        self.assertTrue(diagnostics)
        exported = json.loads(invoke("export-submission", "--run-dir", "run", "--output-dir", "review"))
        self.assertFalse(exported["uploaded"])
        self.assertEqual(exported["recordCount"], 1)
        archive = json.loads(invoke("export-diagnostics", "--run-dir", "run", "--output", "diagnostics.zip"))
        self.assertFalse(archive["uploaded"])
        self.assertGreater(archive["files"], 1)
        invoke("reprocess", "--help")

    def test_portable_kit_supervisor(self):
        self.exercise([sys.executable, str(ROOT / "dist/release/public/test-kit/harnessary-test-kit.pyz")], self.env)

    def test_installed_wheel_supervisor(self):
        entry = next(self.installed / name for name in ("bin/harnessary", "Scripts/harnessary.exe", "bin/harnessary.exe")
                     if (self.installed / name).is_file())
        self.exercise([str(entry)], {**self.env, "PYTHONPATH": str(self.installed)})


if __name__ == "__main__":
    unittest.main()
