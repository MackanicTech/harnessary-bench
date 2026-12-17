"""Qualify the real public zipapp offline and against a fake loopback endpoint.

No live model, account, public benchmark or external endpoint is used. Outputs
are disposable test fixtures, and the server rejects any unexpected request.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import zipfile

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "dist/release/public/test-kit/harnessary-test-kit.pyz"
MANIFEST = json.loads((ROOT / "dist/release/public/test-kit/manifest.json").read_bytes())
CHAT = json.loads((ROOT / "registry/chat-smoke-v1.json").read_bytes())
TOOLS = json.loads((ROOT / "registry/tool-smoke-v1.json").read_bytes())
CHAT_ANSWERS = {item["prompt"]: item["answer"] for item in CHAT["tasks"]}
TOOL_RECORDS = {item["prompt"]: item["recordId"] for item in TOOLS["tasks"]}
DECLARATIONS = ["--api-model", "fixture-only", "--model-revision", "unknown", "--engine-name", "fixture-engine",
                "--engine-revision", "unknown", "--placement", "unknown"]


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.server.requests.append({"method": "GET", "path": self.path})
        self.send_error(405)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append({"method": "POST", "path": self.path, "body": body,
                                     "authorization": self.headers.get("Authorization")})
        if self.path != "/v1/chat/completions":
            self.send_error(404)
            return
        prompt = body["messages"][1]["content"]
        mode = self.server.mode
        if mode == "redirect":
            self.send_response(307)
            self.send_header("Location", self.server.redirect_to)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if mode == "fail" and prompt == CHAT["tasks"][0]["prompt"]:
            self.send_error(503)
            return
        if "tools" in body:
            record_id = TOOL_RECORDS[prompt]
            name = "run_shell" if mode == "bad-tool" else "lookup_record"
            arguments = {"record_id": record_id} if mode != "bad-tool" else {"command": "do not execute this fixture text"}
            message = {"content": None, "tool_calls": [{"id": "fixture-call", "type": "function",
                       "function": {"name": name, "arguments": json.dumps(arguments)}}]}
        elif len(body["messages"]) == 4:
            message = {"content": TOOLS["records"][TOOL_RECORDS[prompt]]}
        else:
            answer = CHAT_ANSWERS[prompt]
            if mode == "echo-secret":
                answer = self.headers.get("Authorization", "").removeprefix("Bearer ")
            elif mode == "nul":
                answer = "bad\u0000answer"
            elif mode == "long-answer":
                answer = "x" * 513
            message = {"content": answer}
        data = json.dumps({"choices": [{"message": message}], "usage": {"prompt_tokens": 8, "completion_tokens": 2}}).encode()
        if mode == "oversize":
            data = b" " * (262144 + 1)
        elif mode == "deep-json":
            data = b"[" * 2000 + b"0" + b"]" * 2000
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass


class PortableKitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
        cls.server.requests = []
        cls.server.mode = "ok"
        cls.server.daemon_threads = True
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.endpoint = "http://127.0.0.1:" + str(cls.server.server_port) + "/v1"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="harnessary-kit-test-")
        self.directory = Path(self.temp.name)
        self.server.mode = "ok"
        self.server.requests.clear()
        # Test the download outside the checkout, including paths with spaces.
        self.download = self.directory / "downloaded kit.pyz"
        shutil.copyfile(KIT, self.download)

    def tearDown(self):
        self.temp.cleanup()

    def invoke(self, flags, expected=0, stdin=None, env=None, isolated=True):
        environment = {k: v for k, v in os.environ.items() if k not in ("HARNESSARY_MODEL_API_KEY", "PYTHONPATH")}
        environment.update(env or {})
        command = [sys.executable, "-X", "utf8"] + (["-I"] if isolated else []) + [str(self.download)] + flags
        result = subprocess.run(command, cwd=self.directory, env=environment, input=stdin, encoding="utf-8",
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, expected, (result.stdout[-2000:], result.stderr))
        return result

    def run_flags(self, output="result", suite="chat", additional=None):
        return ["run", "--suite", suite, "--endpoint", self.endpoint, *DECLARATIONS,
                "--timeout", "2", "--output-dir", str(self.directory / output), "--confirm-run", *(additional or [])]

    def load_result(self, output="result"):
        return json.loads((self.directory / output / "result.json").read_bytes())

    def validate_submission(self, value):
        # Exercise the same public schema/evidence validators used by the hosted service.
        script = """
          import assert from 'node:assert/strict';
          import {validateRun} from './lib/core.mjs';
          import {validateEvidence} from './lib/evidence.mjs';
          let raw='';for await(const chunk of process.stdin)raw+=chunk;
          const value=JSON.parse(raw), records=Array.isArray(value)?value:[value];
          for(const record of records){assert.deepEqual(validateRun(record),[]);assert.deepEqual(validateEvidence(record),[])}
        """
        result = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT, input=json.dumps(value),
                                text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_help_plan_and_cancel_are_offline_and_do_not_write(self):
        self.assertIn("--confirm-run", self.invoke(["--help"]).stdout)
        plan = self.invoke(["--plan", "--suite", "both", "--endpoint", self.endpoint]).stdout
        self.assertIn("18–24", plan)
        self.assertIn(CHAT["tasks"][0]["prompt"], plan)
        self.assertIn("not a hard total-duration limit", plan)
        self.assertIn(TOOLS["tool"]["function"]["name"], plan)
        self.assertIn("HARNESSARY_MODEL_API_KEY is not set", plan)
        # Fully specified wizard still demands typed RUN; --confirm-run cannot bypass it.
        cancelled = self.invoke(["start", "--suite", "tools", "--endpoint", self.endpoint, *DECLARATIONS,
                                 "--model-name", "Fixture", "--confirm-run"], stdin="\nCANCEL\n")
        self.assertIn("Cancelled", cancelled.stdout)
        self.assertNotIn("EXACT REQUEST RECIPE", cancelled.stdout, "wizard is concise until PLAN is requested")
        self.assertEqual(self.server.requests, [])
        self.assertEqual(sorted(p.name for p in self.directory.iterdir()), [self.download.name])

    def test_no_arguments_is_a_friendly_wizard_and_can_cancel(self):
        answers = "\nfixture-only\n\n\nno\n"
        result = self.invoke([], stdin=answers)
        self.assertIn("type RUN", result.stdout)
        self.assertIn("Cancelled", result.stdout)
        self.assertEqual(self.server.requests, [])
        self.assertEqual(len(list(self.directory.iterdir())), 1)

    def test_wizard_plan_then_cancel_is_still_offline(self):
        result = self.invoke(["start", "--endpoint", self.endpoint, *DECLARATIONS, "--model-name", "Fixture"], stdin="\nPLAN\nCANCEL\n")
        self.assertEqual(result.stdout.count("EXACT REQUEST RECIPE"), 1)
        self.assertIn(CHAT["tasks"][0]["prompt"], result.stdout)
        self.assertEqual(result.stdout.count("Type RUN to start"), 2)
        self.assertEqual(self.server.requests, [])
        self.assertEqual(len(list(self.directory.iterdir())), 1)

    def test_missing_consent_unknown_declarations_and_bad_destination_fail_closed(self):
        flags = self.run_flags()
        flags.remove("--confirm-run")
        self.assertIn("--confirm-run", self.invoke(flags, expected=2).stderr)
        self.invoke(["run", "--endpoint", self.endpoint, "--api-model", "fixture-only", "--confirm-run"], expected=2)
        for endpoint in ("https://example.com/v1", "http://user:password@localhost/v1", self.endpoint + "?key=x", "http://127.0.0.1:99999/v1", "http://127.0.0.1\n:8000/v1"):
            self.invoke(["--plan", "--endpoint", endpoint], expected=2)
        self.invoke(self.run_flags(additional=["--repeats", "6"]), expected=2)
        existing = self.directory / "result"
        existing.mkdir()
        marker = existing / "preserve.txt"
        marker.write_text("keep")
        self.invoke(self.run_flags(), expected=2)
        self.assertEqual(marker.read_text(), "keep")
        self.assertEqual(self.server.requests, [])

    def test_real_chat_runner_saves_valid_result_and_actual_archive_provenance(self):
        key = "fixture-only-not-a-real-secret-93"
        result = self.invoke(self.run_flags(), env={"HARNESSARY_MODEL_API_KEY": key,
                            "HTTP_PROXY": "http://127.0.0.1:1", "HTTPS_PROXY": "http://127.0.0.1:1", "NO_PROXY": ""})
        value = self.load_result()
        self.assertEqual(len(self.server.requests), 12)
        for request, task in zip(self.server.requests, CHAT["tasks"]):
            self.assertEqual(request["path"], "/v1/chat/completions")
            self.assertEqual(request["method"], "POST")
            self.assertEqual(request["authorization"], "Bearer " + key)
            self.assertEqual(request["body"], {"model": "fixture-only", "messages": [
                {"role": "system", "content": CHAT["system"]}, {"role": "user", "content": task["prompt"]}],
                "temperature": 0, "max_tokens": 128, "stream": False})
        actual = hashlib.sha256(self.download.read_bytes()).hexdigest()
        self.assertIn("bundle-sha256=" + actual, value["source"]["reference"])
        self.assertIn("source-set=" + MANIFEST["sourceSetId"], value["source"]["reference"])
        self.assertIn(MANIFEST["sourceSetManifestUrl"], value["source"]["reference"])
        self.assertLessEqual(len(value["source"]["reference"]), 500)
        self.assertEqual(value["stack"]["execution"], "undisclosed")
        self.assertIsNone(value["stack"]["components"][0]["hostId"])
        self.assertIsNone(value["stack"]["components"][0]["version"])
        self.assertIsNone(value["stack"]["hosts"][0]["cpu"])
        self.assertIsNone(value["stack"]["hosts"][0]["ramMiB"])
        self.assertEqual(value["stack"]["hosts"][0]["gpus"], [])
        self.assertEqual(value["stack"]["components"][-1]["hostId"], "runner-host")
        self.assertIn("/submit#sub-prepare", result.stdout)
        report = (self.directory / "result/report.md").read_text()
        self.assertIn("## Result summary", report)
        instructions = (ROOT / "dist/release" / ("public" + MANIFEST["instructionsUrl"])).read_text(encoding="utf-8")
        for name, text in (("GETTING_STARTED.txt", instructions), ("report.md", report)):
            with self.subTest(document=name):
                self.assertIn("https://harnessary.com/submit#sub-prepare", text)
                self.assertIn("https://harnessary.com/sign-up", text)
                self.assertIn("verify your email", text)
                self.assertIn("before publication", text)
                self.assertNotRegex(text, r"(?i)invit(?:e|ation)[- ]only|requires an invitation|invitation is needed")
                self.assertLess(text.index("Choose JSON file"), text.index("Validate with Harnessary"))
                self.assertLess(text.index("give consent"), text.index("Submit my result"))
        for content in (result.stdout, result.stderr, report, json.dumps(value)):
            self.assertNotIn(key, content)
        self.validate_submission(value)
        printed = self.invoke(["--print-json", str(self.directory / "result/result.json")]).stdout
        self.assertEqual(json.loads(printed), value)
        self.assertEqual(len(self.server.requests), 12, "printing a result makes no new request")

    def test_both_suites_tool_payloads_and_repeat_bounds_match_public_plan(self):
        self.invoke(self.run_flags(suite="both", additional=["--repeats", "2", "--placement", "local",
                    "--model-name", "Fixture model", "--model-revision", "fixture-rev", "--engine-revision", "fixture-build"]))
        results = self.load_result()
        self.assertEqual(len(results), 2)
        self.assertEqual(len(self.server.requests), 48)
        self.assertEqual([len(r["evidence"]["attempts"]) for r in results], [24, 12])
        self.assertEqual(results[0]["stack"]["execution"], "fully-local")
        self.assertEqual(results[0]["stack"]["components"][0]["version"], "fixture-rev")
        self.assertEqual(results[0]["stack"]["components"][0]["hostId"], "runner-host")
        for index, task in enumerate(TOOLS["tasks"] * 2):
            first = self.server.requests[24 + 2 * index]["body"]
            second = self.server.requests[25 + 2 * index]["body"]
            self.assertEqual(first, {"model": "fixture-only", "temperature": 0, "max_tokens": 128, "stream": False,
                "messages": [{"role": "system", "content": TOOLS["system"]}, {"role": "user", "content": task["prompt"]}],
                "tools": [TOOLS["tool"]], "tool_choice": "required"})
            self.assertEqual(set(second), {"model", "temperature", "max_tokens", "stream", "messages"})
            self.assertEqual(second["messages"][:2], first["messages"])
            self.assertEqual(second["messages"][2], {"role": "assistant", "content": None, "tool_calls": [{"id": "fixture-call", "type": "function",
                "function": {"name": "lookup_record", "arguments": json.dumps({"record_id": task["recordId"]}, separators=(",", ":"))}}]})
            self.assertEqual(second["messages"][3], {"role": "tool", "tool_call_id": "fixture-call", "content": TOOLS["records"][task["recordId"]]})
        self.validate_submission(results)

    def test_invalid_tool_never_executes_or_makes_a_second_request(self):
        self.server.mode = "bad-tool"
        self.invoke(self.run_flags(suite="tools"))
        result = self.load_result()
        self.assertEqual(len(self.server.requests), 6)
        for attempt in result["evidence"]["attempts"]:
            self.assertEqual(attempt["status"], "unexpected-tool-call")
            self.assertEqual(attempt["requestCount"], 1)
            self.assertIsNone(attempt["toolRecordId"])
        self.validate_submission(result)

    def test_errors_missing_usage_and_retained_text_limits_remain_submittable(self):
        for mode, first_status in (("fail", "http-error"), ("nul", "invalid-response"), ("long-answer", "answer-too-long"), ("oversize", "invalid-response"), ("deep-json", "invalid-response")):
            self.server.mode = mode
            self.server.requests.clear()
            # "nul" is a reserved device name on Windows.
            self.invoke(self.run_flags(output="case-" + mode))
            result = self.load_result("case-" + mode)
            self.assertEqual(len(self.server.requests), 12)
            self.assertEqual(result["evidence"]["attempts"][0]["status"], first_status)
            self.assertIsNone(result["metrics"][4]["value"])
            self.assertEqual(result["metrics"][0]["value"], 91.667 if mode == "fail" else 0)
            self.validate_submission(result)

    def test_redirects_never_forward_credentials_or_create_extra_requests(self):
        target = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
        target.requests, target.mode = [], "ok"
        threading.Thread(target=target.serve_forever, daemon=True).start()
        try:
            self.server.mode = "redirect"
            self.server.redirect_to = "http://127.0.0.1:" + str(target.server_port) + "/v1/chat/completions"
            self.invoke(self.run_flags(), env={"HARNESSARY_MODEL_API_KEY": "fixture-credential"})
            self.assertEqual(len(self.server.requests), 12)
            self.assertEqual(target.requests, [])
            self.assertTrue(all(a["status"] == "http-error" for a in self.load_result()["evidence"]["attempts"]))
        finally:
            target.shutdown()
            target.server_close()

    def test_echoed_credential_is_not_written_or_displayed(self):
        self.server.mode = "echo-secret"
        # A quote ensures the check works on parsed strings, not serialized escapes.
        key = 'fixture-credential-with-"quote'
        result = self.invoke(self.run_flags(), expected=2, env={"HARNESSARY_MODEL_API_KEY": key})
        self.assertNotIn(key, result.stdout + result.stderr)
        self.assertIn("No result/report was saved", result.stderr)
        self.assertEqual(list((self.directory / "result").iterdir()), [])
        self.assertEqual(len(self.server.requests), 12)

    def test_wizard_records_a_new_timestamped_folder_and_prints_its_paths(self):
        result = self.invoke(["start", "--suite", "chat", "--endpoint", self.endpoint, *DECLARATIONS,
                              "--model-name", "Fixture"], stdin="\nRUN\n")
        outputs = list(self.directory.glob("harnessary-results-*/result.json"))
        self.assertEqual(len(outputs), 1)
        self.assertRegex(outputs[0].parent.name, r"^harnessary-results-\d{8}-\d{6}-[0-9a-f]{6}$")
        self.assertIn(str(outputs[0]), result.stdout)
        self.assertEqual(sorted(p.name for p in outputs[0].parent.iterdir()), ["report.md", "result.json"])

    def test_unicode_identity_boundary_matches_the_submission_schema(self):
        self.invoke(self.run_flags(additional=["--model-name", "\U0001f642" * 250]))
        result = self.load_result()
        self.validate_submission(result)
        before = len(self.server.requests)
        self.invoke(self.run_flags(output="too-long", additional=["--model-name", "\U0001f642" * 251]), expected=2)
        self.assertEqual(len(self.server.requests), before)

    def test_os_declaration_uses_python_platform_without_probes(self):
        # Exercise the packaged declaration function with every supported OS ID.
        # Fail if it invokes a general platform probe, shell, or subprocess. This
        # catches the Windows-only shell fallback hidden inside platform.system().
        script = """
import os, platform, runpy, subprocess, sys
archive = sys.argv[1]
sys.path.insert(0, archive)
sys.path.insert(0, archive + '/runner')
import portable_kit
def forbidden(*args, **kwargs):
    raise AssertionError('The kit must not probe the host or spawn a process')
for name in ('system', 'uname', 'machine', 'processor', 'win32_ver'):
    setattr(platform, name, forbidden)
for name in ('Popen', 'run', 'check_output', 'check_call', 'call'):
    setattr(subprocess, name, forbidden)
os.system = forbidden
def audit(event, args):
    if event in ('os.system', 'os.posix_spawn', 'os.spawn', 'subprocess.Popen'):
        forbidden()
sys.addaudithook(audit)
args = portable_kit.parser().parse_args(['run', '--api-model', 'fixture-only', '--model-revision', 'unknown', '--engine-name', 'unknown', '--engine-revision', 'unknown', '--placement', 'unknown'])
original = sys.platform
try:
    for identifier, expected in [('win32', 'Windows'), ('darwin', 'Darwin'), ('linux', 'Linux'), ('freebsd14', 'Python platform: freebsd14')]:
        sys.platform = identifier
        stack = portable_kit.declared_stack(args)
        if stack['hosts'][0]['os'] != expected:
            raise AssertionError('OS declaration disagrees with Python platform identifier')
        if stack['hosts'][0]['cpu'] is not None or stack['hosts'][0]['ramMiB'] is not None or stack['hosts'][0]['gpus'] != []:
            raise AssertionError('Unknown inventory was inferred')
finally:
    sys.platform = original
"""
        result = subprocess.run([sys.executable, "-I", "-c", script, str(self.download)], cwd=self.directory,
                                text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.server.requests, [])


class ArtifactTests(unittest.TestCase):
    def test_archive_sources_suites_and_manifest_are_exact_and_deterministic(self):
        raw = KIT.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), MANIFEST["download"]["sha256"])
        self.assertEqual(len(raw), MANIFEST["download"]["bytes"])
        with zipfile.ZipFile(KIT) as archive:
            self.assertEqual(archive.namelist(), sorted(archive.namelist()))
            self.assertTrue(all(item.date_time == (1980, 1, 1, 0, 0, 0) for item in archive.infolist()))
            for item in MANIFEST["files"]:
                public_source = (ROOT / "dist/release" / ("public" + item["url"])).read_bytes()
                self.assertEqual(archive.read(item["archivePath"]), public_source)
                self.assertEqual(hashlib.sha256(public_source).hexdigest(), item["sha256"])
                if not item.get("generated"):
                    self.assertEqual(public_source, (ROOT / item["path"]).read_bytes())
            self.assertNotIn("sdk", " ".join(archive.namelist()))
        for suite in MANIFEST["suites"]:
            actual = CHAT if suite["id"] == "chat" else TOOLS
            canonical = json.dumps(actual, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
            self.assertEqual(suite["suiteSha256"], hashlib.sha256(canonical).hexdigest())
            self.assertEqual(suite["taskCount"], len(actual["tasks"]))
            for task, source in zip(suite["tasks"], actual["tasks"]):
                self.assertEqual(task["prompt"], source["prompt"])
                self.assertEqual(task["expectedAnswer"], source.get("answer", actual.get("records", {}).get(source.get("recordId"))))
                unhashed = {key: value for key, value in task.items() if key != "sha256"}
                self.assertEqual(task["sha256"], hashlib.sha256(json.dumps(unhashed, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest())
        # Two independent in-memory builds must match even in a different cwd.
        spec = importlib.util.spec_from_file_location("build_test_kit", ROOT / "scripts/build-test-kit.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        a, _ = module.build()
        b, _ = module.build()
        self.assertEqual(a, b)
        self.assertEqual(a[KIT], raw)
        for path, expected in a.items():
            self.assertEqual(path.read_bytes(), expected, str(path))

    def test_drift_gate_detects_changes_and_retains_previous_release(self):
        with tempfile.TemporaryDirectory(prefix="harnessary-kit-build-") as temp:
            root = Path(temp)
            spec = importlib.util.spec_from_file_location("build_fixture", ROOT / "scripts/build-test-kit.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            for relative, _ in module.SOURCES:
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes((ROOT / relative).read_bytes())
            command = [sys.executable, str(root / "scripts/build-test-kit.py")]
            subprocess.run(command, check=True, capture_output=True, timeout=20)
            first = json.loads((root / "dist/release/public/test-kit/manifest.json").read_bytes())
            old_bundle = root / "dist/release" / ("public" + first["download"]["url"])
            old_bytes = old_bundle.read_bytes()
            path = root / "docs/portable-test-kit.md"
            path.write_text(path.read_text() + "\nDisposable build fixture change.\n")
            failed = subprocess.run(command + ["--check"], capture_output=True, text=True, timeout=20)
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("artifact drift", failed.stderr)
            subprocess.run(command, check=True, capture_output=True, timeout=20)
            second = json.loads((root / "dist/release/public/test-kit/manifest.json").read_bytes())
            self.assertNotEqual(first["sourceSetId"], second["sourceSetId"])
            self.assertEqual(old_bundle.read_bytes(), old_bytes)
            self.assertTrue((root / "dist/release" / ("public" + first["sourceSetManifestUrl"])).is_file())
            subprocess.run(command + ["--check"], check=True, capture_output=True, timeout=20)


if __name__ == "__main__":
    unittest.main(verbosity=2)
