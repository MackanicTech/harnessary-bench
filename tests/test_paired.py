"""Offline acceptance checks against the built wheel and the built zipapp."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "dist/release/public/test-kit/harnessary-test-kit.pyz"
# Pinned reference downloads. A different hash requires a compatibility review.
SCRIPTS = {
    "quick": "ec8554f62ad67d1f479c1f25755a385cea0798bb5d070af5362e76c2357b96cb",
    "standard": "092f2fc4d50985c32a193d9fc1fb6bf5f359d7d376374befeb910cb26e2dee51",
    "extended": "7f4ba27ae5cf5c1352576599b0df73912fffbe3324b463c1464a87c3a7317a23",
}


class PairedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="paired packaging ")
        cls.addClassCleanup(cls.temp.cleanup)
        cls.work = Path(cls.temp.name)
        installed = cls.work / "installed wheel"
        manifest = json.loads((ROOT / "dist/python/python-release-manifest.json").read_bytes())
        wheel = ROOT / "dist/python" / manifest["wheel"]["filename"]
        cls.env = {k: v for k, v in os.environ.items() if not k.startswith("HARNESSARY_") and k != "PYTHONPATH"}
        subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-index",
                        "--no-deps", "--target", str(installed), str(wheel)], check=True, env=cls.env,
                       cwd=cls.work, capture_output=True, timeout=90)
        cls.env["PYTHONPATH"] = str(installed)
        entry = next(installed / name for name in ("bin/harnessary", "Scripts/harnessary.exe", "bin/harnessary.exe")
                     if (installed / name).is_file())
        cls.wheel = [str(entry)]
        cls.kit = [sys.executable, "-I", str(KIT)]
        for module in ("paired", "paired_engine"):
            (cls.work / (module + ".py")).write_text("raise RuntimeError('Loaded current directory')\n")

    def invoke(self, command, *args, fail=False):
        result = subprocess.run([*command, "paired", *args], cwd=self.work, env=self.env, capture_output=True,
                                encoding="utf-8", timeout=35)
        if fail:
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("Traceback", result.stderr)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_ranked_distributions(self):
        for command in (self.wheel, self.kit):
            output = subprocess.check_output([*command, "ranked", "plan"], cwd=self.work, env=self.env,
                                             encoding="utf8", timeout=20)
            self.assertIn("dispatch-easy", output)
            self.assertIn("dispatch-hard", output)
            self.assertIn("1172", output)
            arc = subprocess.check_output([*command, "arc-run", "--help"], cwd=self.work, env=self.env,
                                          encoding="utf8", timeout=20)
            self.assertIn("--count", arc)
            work = self.work / ("kit" if command == self.kit else "wheel")
            work.mkdir()
            for args in (["suite-init", "--api-model", "demo", "--output", "stack.json"],
                         ["ranked", "public-plan", "--model", "demo", "--port", "8080",
                          "--stack", "stack.json", "--output", "plan.json"]):
                subprocess.run([*command, *args], check=True, cwd=work, env=self.env, capture_output=True, timeout=45)
            plan = json.loads((work / "plan.json").read_bytes())
            self.assertEqual([c["settings"]["tasks"] for c in plan["cells"]],
                             [["aime25"], ["minerva_math500"], ["mmlu_pro"]])
            self.assertTrue(all(c["settings"]["variant"] == "full" for c in plan["cells"]))

    def test_distribution_versions(self):
        release = json.loads((ROOT / "registry/bench-release.json").read_bytes())
        def version(command, flag="--version"):
            return subprocess.check_output([*command, flag], cwd=self.work, env=self.env, timeout=20,
                                           encoding="utf-8").strip()

        for command in (self.wheel, self.kit, [sys.executable, str(ROOT / "runner/harnessary.py")],
                        ["node", str(ROOT / "bin/harnessary-verify.mjs")]):
            self.assertEqual(version(command), "Harnessary Bench " + release["version"])
        self.assertEqual(version(self.kit, "--kit-version"), release["portableKitVersion"])
        manifest = json.loads((ROOT / "dist/release/public/test-kit/manifest.json").read_bytes())
        self.assertEqual(manifest["bench"]["version"], release["version"])
        self.assertEqual(manifest["version"], release["portableKitVersion"])

    def test_reference_download_identity(self):
        for depth, expected in SCRIPTS.items():
            for name, command in (("kit", self.kit), ("wheel", self.wheel)):
                with self.subTest(command=name, depth=depth):
                    file = self.work / (name + depth + ".py")
                    self.invoke(command, "export", "--format", "python", "--depth", depth, "--output", file)
                    self.assertEqual(hashlib.sha256(file.read_bytes()).hexdigest(), expected)

    def test_catalog_and_plan(self):
        tasks = json.loads(self.invoke(self.kit, "list", "--json"))
        self.assertEqual(len(tasks), 5)
        self.assertEqual([t["id"] for t in tasks if t["nativeTools"]], ["inventory", "reschedule"])
        a = json.loads(self.invoke(self.kit, "plan", "--repeats", "3", "--json"))
        b = json.loads(self.invoke(self.wheel, "plan", "--repeats", "3", "--json"))
        self.assertEqual(a, b)
        self.assertEqual((a["cases"], a["pairs"], a["maxChatRequests"]), (120, 60, 336))
        self.assertFalse(a["uploads"])
        self.invoke(self.kit, "plan", "--task", "coding", "--task", "coding", fail=True)
        self.invoke(self.wheel, "run", "--answers", "a.jsonl", "--port", "8000", fail=True)

    def test_bundled_loopback_execution(self):
        requests = []

        class Fixture(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                requests.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                response = {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]}
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(response).encode())

        with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                for name, command in (("kit", self.kit), ("wheel", self.wheel)):
                    file = self.work / ("loopback-" + name + ".json")
                    self.invoke(command, "run", "--task", "coding", "--report", file,
                                "--port", str(server.server_port), "--model", "fixture", "--max-tokens", "100")
                    summary = json.loads(file.read_bytes())["tasks"][0]["summary"]
                    self.assertEqual(summary["counts"], {"miss": 8})
                    self.assertEqual(summary["accuracy"], 0)
            finally:
                server.shutdown()
                thread.join(5)
        self.assertEqual(len(requests), 16)
        for path, body in requests:
            self.assertEqual(path, "/v1/chat/completions")
            self.assertEqual(body["model"], "fixture")
            self.assertEqual(body["max_tokens"], 100)
            self.assertEqual(set(body), {"model", "temperature", "messages", "max_tokens"})

    def test_all_answers_and_matching_reports(self):
        options = ["--depth", "extended"]
        self.invoke(self.wheel, "export", *options, "--format", "answers", "--output", "answers.jsonl")
        self.invoke(self.kit, "export", *options, "--output", "inputs.jsonl")
        prompts = (self.work / "inputs.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(prompts), 480)
        for line in prompts:
            self.assertLessEqual(set(json.loads(line)), {"id", "instructions", "input", "tools"})
        plan = json.loads(self.invoke(self.kit, "plan", *options, "--offline", "--json"))
        self.assertEqual(plan["maxChatRequests"], 0)
        for name, command in (("a", self.kit), ("b", self.wheel)):
            self.invoke(command, "run", *options, "--answers", "answers.jsonl", "--report", name + ".json")
            data = json.loads((self.work / (name + ".json")).read_bytes())
            for expected, task in zip(plan["tasks"], data["tasks"], strict=True):
                self.assertEqual(task["protocolSha256"], expected["protocolSha256"])
                self.assertEqual(task["summary"]["pairsPassed"], 48)
                self.assertEqual(task["summary"]["strictPasses"], 96)
        self.invoke(self.kit, "export", "--output", "a.json", fail=True)
        # Never trust a supplied total or align by array order.
        first = data["tasks"][0]
        first["summary"]["strictPasses"] = -1
        first["cases"].reverse()
        first["cases"][0].update(status="miss", answerCorrect=False)
        report = self.work / "changed.json"
        report.write_text(json.dumps(data), encoding="utf-8")
        result = json.loads(self.invoke(self.wheel, "compare", "a.json", report, "--json"))["tasks"][0]
        self.assertEqual((result["aWins"], result["bWins"], result["ties"]), (1, 0, 95))
        self.assertEqual(result["b"]["pairsPassed"], 47)
        for change in ({"status": "missing"}, {"repeat": True}, {"id": first["cases"][1]["id"]}):
            bad = json.loads(json.dumps(data))
            bad["tasks"][0]["cases"][0].update(change)
            report.write_text(json.dumps(bad), encoding="utf-8")
            self.invoke(self.kit, "compare", "a.json", report, fail=True)
        first["protocolSha256"] = "0" * 64
        report.write_text(json.dumps(data), encoding="utf-8")
        self.invoke(self.wheel, "compare", report, report, fail=True)


if __name__ == "__main__":
    unittest.main()
