"""Offline wheel/installed suite CLI qualification, outside the source checkout.

Run after freezing runner/registry sources: python tests/benchmark_suite_wheel.py
Build tools must already be installed. No dependencies, evaluator data, models,
containers, external services or credentials are used. Build/install directories
are disposable; the source checkout is not modified by setuptools.
"""
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]


class InstalledSuiteWheelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="harnessary-suite-wheel-")
        cls.addClassCleanup(cls.temp.cleanup)
        cls.work = Path(cls.temp.name)
        source = cls.work / "package source"
        source.mkdir()
        shutil.copy2(ROOT / "pyproject.toml", source / "pyproject.toml")
        for name in ("README.md", "LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md"):
            shutil.copy2(ROOT / name, source / name)
        if (ROOT / "LICENSES").is_dir():
            shutil.copytree(ROOT / "LICENSES", source / "LICENSES")
        for name in ("runner", "registry", "sdk"):
            shutil.copytree(ROOT / name, source / name,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.egg-info"))
        cls.expected_catalog = json.loads((source / "registry/benchmark-suite-v1.json").read_text(encoding="utf-8"))
        cls.environment = {key: value for key, value in os.environ.items()
                           if not key.startswith("HARNESSARY_") and key not in
                           ("PYTHONPATH", "PIP_INDEX_URL", "PIP_EXTRA_INDEX_URL", "PIP_FIND_LINKS",
                            "HF_TOKEN", "HUGGING_FACE_HUB_TOKEN")}
        cls.environment.update(PIP_NO_INDEX="1", PIP_DISABLE_PIP_VERSION_CHECK="1",
                               PIP_CONFIG_FILE=os.devnull, PYTHONNOUSERSITE="1",
                               PYTHONDONTWRITEBYTECODE="1")
        wheels = cls.work / "wheels"
        wheels.mkdir()
        commands = [
            [sys.executable, "-m", "pip", "wheel", "--no-index", "--no-deps", "--no-build-isolation",
             "--wheel-dir", str(wheels), str(source)],
        ]
        for command in commands:
            result = subprocess.run(command, cwd=cls.work, env=cls.environment,
                                    text=True, capture_output=True, timeout=120)
            if result.returncode:
                raise AssertionError("Offline wheel build failed:\n" + result.stdout[-12000:] + result.stderr[-12000:])
        wheel_paths = list(wheels.glob("harnessary-*.whl"))
        if len(wheel_paths) != 1:
            raise AssertionError("Expected one Harnessary wheel")
        cls.wheel = wheel_paths[0]
        cls.wheel_sha = hashlib.sha256(cls.wheel.read_bytes()).hexdigest()
        cls.installed = cls.work / "installed distribution"
        result = subprocess.run([sys.executable, "-m", "pip", "install", "--no-index", "--no-deps",
                                 "--target", str(cls.installed), str(cls.wheel)],
                                cwd=cls.work, env=cls.environment, text=True, capture_output=True, timeout=120)
        if result.returncode:
            raise AssertionError("Offline wheel install failed:\n" + result.stdout[-12000:] + result.stderr[-12000:])
        cls.console = next((cls.installed / name for name in ("bin/harnessary", "Scripts/harnessary.exe", "bin/harnessary.exe")
                            if (cls.installed / name).is_file()), None)
        if cls.console is None:
            raise AssertionError("Installed harnessary console entry point is missing")
        guard = cls.work / "network guard"
        guard.mkdir()
        (guard / "sitecustomize.py").write_text(
            "import os,socket\nfrom pathlib import Path\n"
            "def blocked(*args,**kwargs):\n"
            " Path(os.environ['HARNESSARY_WHEEL_TEST_NETWORK_LOG']).write_text('unexpected connection attempt\\n')\n"
            " raise OSError('Network is forbidden during installed planning qualification')\n"
            "socket.socket.connect=blocked\nsocket.socket.connect_ex=blocked\nsocket.create_connection=blocked\n",
            encoding="utf-8")
        cls.environment["PYTHONPATH"] = os.pathsep.join((str(guard), str(cls.installed)))
        print("Offline wheel built and installed:", cls.wheel.name, "sha256=" + cls.wheel_sha, flush=True)

    def setUp(self):
        self.directory = self.work / self.id().rsplit(".", 1)[-1] / "operator working directory"
        self.directory.mkdir(parents=True)
        self.assertNotIn(ROOT, self.directory.parents)
        self.network_log = self.directory / "unexpected-network.log"
        self.environment = {**type(self).environment, "HARNESSARY_WHEEL_TEST_NETWORK_LOG": str(self.network_log)}

    def cli(self, *arguments):
        result = subprocess.run([str(self.console), *map(str, arguments)], cwd=self.directory,
                                env=self.environment, text=True, capture_output=True, timeout=90)
        self.assertFalse(self.network_log.exists(), "Planning tried to open a network connection")
        self.assertEqual(result.returncode, 0, result.stdout[-4000:] + result.stderr[-8000:])
        return result.stdout

    def starter(self):
        self.cli("suite-init", "--api-model", "offline-fixture-model", "--endpoint", "http://127.0.0.1:1/v1",
                 "--output", "stack.json")
        return json.loads((self.directory / "stack.json").read_text())

    def plan(self, selection):
        self.starter()
        config = {"schemaVersion": 1, "selection": selection,
                  "recipes": [{"id": "offline-recipe", "stack": "stack.json", "apiModel": "offline-fixture-model",
                               "modelComponent": "model", "endpoint": "http://127.0.0.1:1/v1", "settings": {}}],
                  "settings": {"conversation": {"caseLimit": 1}}}
        (self.directory / "config.json").write_text(json.dumps(config), encoding="utf-8")
        output = self.cli("suite-plan", "--config", "config.json", "--output", "plan.json")
        return json.loads((self.directory / "plan.json").read_text()), json.loads(output)

    def test_arc_reader_is_patched_and_optional(self):
        from packaging.requirements import Requirement
        from packaging.version import Version

        dist = next(d for d in importlib.metadata.distributions(path=[str(self.installed)])
                    if d.name == "harnessary")
        dependencies = [Requirement(s) for s in dist.requires or []]
        reader, = [d for d in dependencies if d.name == "pyarrow"]
        self.assertIsNotNone(reader.marker)
        self.assertFalse(reader.marker.evaluate({"extra": ""}))
        self.assertTrue(reader.marker.evaluate({"extra": "arc"}))
        pin, = reader.specifier
        self.assertEqual(pin.operator, "==")
        self.assertGreaterEqual(Version(pin.version), Version("23.0.1"))

    def test_installed_entrypoint_and_every_suite_resource_resolve_from_target(self):
        check = subprocess.run([sys.executable, "-c",
                                "import json,harnessary,harnessary.artifacts as a;print(json.dumps({'package':harnessary.__file__,'runner':str(a.RUNNER)}))"],
                               cwd=self.directory, env=self.environment, text=True, capture_output=True, timeout=15)
        self.assertEqual(check.returncode, 0, check.stderr)
        paths = json.loads(check.stdout)
        self.assertTrue(Path(paths["package"]).is_relative_to(self.installed))
        self.assertEqual(Path(paths["runner"]), self.installed / "harnessary/_runner/harnessary.py")
        self.assertFalse(self.network_log.exists())
        with zipfile.ZipFile(self.wheel) as archive:
            bundled = set(archive.namelist())
            for legal in ("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md"):
                self.assertTrue(any(path.endswith("/" + legal) and ".dist-info/" in path for path in bundled), legal)
            for module in ("benchmark_suite", "suite_estimates", "suite_json", "suite_workloads", "suite_performance", "suite_upstream", "resource_paths"):
                self.assertIn("harnessary/_runner/" + module + ".py", bundled)
            for resource in ("benchmark-suite-v1.json", "suite-workloads-v1.json", "suite-upstream-v1.json"):
                self.assertIn("harnessary/_registry/" + resource, bundled)
        catalog = json.loads(self.cli("suite-catalog", "--json"))
        self.assertEqual(catalog, self.expected_catalog)
        self.assertEqual(len(catalog["benchmarks"]), 33)
        self.assertEqual({kind: sum(row["runner"] == kind for row in catalog["benchmarks"])
                          for kind in ("performance", "workload", "upstream")},
                         {"performance": 7, "workload": 8, "upstream": 18})

    def test_installed_suite_init_preserves_unknown_inventory(self):
        stack = self.starter()
        self.assertEqual(stack["execution"], "undisclosed")
        self.assertEqual(stack["hosts"], [])
        self.assertEqual({component["kind"] for component in stack["components"]}, {"model", "engine"})
        self.assertTrue(all(component["version"] is None and component["hostId"] is None for component in stack["components"]))
        self.assertEqual(stack["components"][0]["config"]["apiModel"], "offline-fixture-model")

    def test_installed_individual_plan_uses_bundled_workload_and_estimator(self):
        plan, receipt = self.plan({"benchmarkIds": ["conversation"]})
        self.assertEqual(len(plan["cells"]), 1)
        self.assertEqual(receipt["cells"], 1)
        self.assertEqual(plan["selection"], ["conversation"])
        self.assertTrue(plan["cells"][0]["preflight"]["ready"])
        self.assertEqual(plan["cells"][0]["estimate"]["calls"], 4)
        self.assertGreater(plan["estimate"]["totalSeconds"], 0)
        self.assertEqual(plan["estimate"]["knownSeconds"], plan["cells"][0]["estimate"]["knownSeconds"])
        self.assertRegex(plan["runnerSha256"], r"^[a-f0-9]{64}$")

    def test_installed_all_plan_keeps_unprepared_upstream_cells_and_partial_estimates(self):
        plan, receipt = self.plan({"all": True})
        expected_ids = [row["id"] for row in self.expected_catalog["benchmarks"]]
        self.assertEqual(plan["selection"], expected_ids)
        self.assertEqual([cell["benchmarkId"] for cell in plan["cells"]], expected_ids)
        self.assertEqual(receipt["cells"], 33)
        native = {row["id"] for row in self.expected_catalog["benchmarks"] if row["runner"] != "upstream"}
        self.assertTrue(all(cell["preflight"]["ready"] for cell in plan["cells"] if cell["benchmarkId"] in native))
        upstream = [cell for cell in plan["cells"] if cell["benchmarkId"] not in native]
        self.assertEqual(len(upstream), 18)
        self.assertTrue(any(not cell["preflight"]["ready"] for cell in upstream))
        self.assertTrue(all(cell["preflight"]["issues"] for cell in upstream if not cell["preflight"]["ready"]))
        self.assertEqual(len(plan["estimate"]["unknownIds"]), 18)
        self.assertIsNone(plan["estimate"]["totalSeconds"])
        self.assertGreater(plan["estimate"]["knownSeconds"], 0)
        self.assertTrue(all(cell["timeoutSeconds"] >= 3615 for cell in upstream))


if __name__ == "__main__":
    unittest.main()
