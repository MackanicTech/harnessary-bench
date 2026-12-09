"""Offline contract tests: no GitHub writes, artifact requests, or credentials."""
import copy
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("publisher", ROOT / "scripts/publish-release-assets.py")
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)


class PublisherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.payloads = {"one.pyz": b"first synthetic artifact", "two.json": b'{"fixture":true}\n'}
        self.manifest = {"schemaVersion": 1, "repository": publisher.REPOSITORY, "tag": "v0.2.0",
                         "releaseId": 123, "sourceCommit": "a" * 40,
                         "sourceBaseUrl": "https://harnessary.com/releases/v0.2.0/",
                         "assets": [{"name": name, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
                                    for name, raw in self.payloads.items()]}
        self.path = self.directory / "manifest.json"
        self.path.write_text(json.dumps(self.manifest))
        for name, raw in self.payloads.items():
            (self.directory / name).write_bytes(raw)
        self.remotes = []
        self.calls = []

    def remote(self, expected, identifier=1, digest=True):
        return {"id": identifier, "name": expected["name"], "size": expected["bytes"], "state": "uploaded",
                "digest": "sha256:" + expected["sha256"] if digest else None}

    def api(self, path):
        if path == "git/ref/tags/v0.2.0":
            return {"object": {"type": "commit", "sha": self.manifest["sourceCommit"]}}
        if path == "releases/tags/v0.2.0":
            return {"id": self.manifest["releaseId"], "tag_name": "v0.2.0", "draft": False}
        if path == "releases/123/assets?per_page=100":
            return copy.deepcopy(self.remotes)
        raise AssertionError("Unexpected GitHub read: " + path)

    def gh(self, *arguments):
        self.calls.append(arguments)
        if arguments[:2] == ("release", "upload"):
            self.assertNotIn("--clobber", arguments)
            file = Path(arguments[3])
            self.assertEqual(file.read_bytes(), self.payloads[file.name])
            expected = next(a for a in self.manifest["assets"] if a["name"] == file.name)
            self.remotes.append(self.remote(expected, len(self.remotes) + 1))
            return b""
        if arguments[0] == "api":
            identifier = int(arguments[3].rsplit("/", 1)[1])
            return self.payloads[next(a["name"] for a in self.remotes if a["id"] == identifier)]
        raise AssertionError("Unexpected GitHub operation")

    def publish(self):
        with patch.object(publisher, "api", side_effect=self.api), patch.object(publisher, "gh", side_effect=self.gh):
            return publisher.publish(self.manifest, self.payloads)

    def test_local_verify_only_never_calls_github_or_network(self):
        with patch.object(publisher, "gh", side_effect=AssertionError("GitHub called")), \
             patch.object(publisher.urllib.request, "build_opener", side_effect=AssertionError("Network called")), \
             patch.dict(publisher.os.environ, {}, clear=True), redirect_stdout(io.StringIO()) as output:
            status = publisher.main(["--verify-only", "--artifact-dir", str(self.directory), "--manifest", str(self.path)])
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(output.getvalue())["verified"], 2)

    def test_invalid_manifest_names_origins_and_duplicates_rejected(self):
        for change in (lambda m: m.update(sourceBaseUrl="http://localhost/"),
                       lambda m: m["assets"][0].update(name="../escape"),
                       lambda m: m["assets"].append(m["assets"][0]),
                       lambda m: m.update(repository="someone/else")):
            value = copy.deepcopy(self.manifest)
            change(value)
            self.path.write_text(json.dumps(value))
            with self.assertRaises(ValueError):
                publisher.read_manifest(self.path, "v0.2.0")

    def test_wrong_local_bytes_stop_before_any_github_operation(self):
        (self.directory / "two.json").write_bytes(b"tampered")
        with patch.object(publisher, "gh", side_effect=AssertionError("GitHub called")), \
             redirect_stderr(io.StringIO()):
            status = publisher.main(["--artifact-dir", str(self.directory), "--manifest", str(self.path)])
        self.assertEqual(status, 1)

    def test_uploads_only_missing_assets_and_second_run_is_idempotent(self):
        self.remotes = [self.remote(self.manifest["assets"][0])]
        first = self.publish()
        self.assertEqual(first, {"tag": "v0.2.0", "verified": 2, "uploaded": 1, "skipped": 1})
        self.assertEqual(sum(c[0] == "release" for c in self.calls), 1)
        self.calls.clear()
        self.assertEqual(self.publish()["uploaded"], 0)
        self.assertEqual(self.calls, [])

    def test_existing_mismatch_refuses_all_uploads_even_when_other_asset_missing(self):
        bad = self.remote(self.manifest["assets"][1])
        bad["digest"] = "sha256:" + "0" * 64
        self.remotes = [bad]
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            self.publish()
        self.assertEqual(self.calls, [])

    def test_missing_digest_downloads_and_verifies_existing_bytes(self):
        self.remotes = [self.remote(asset, i + 1, digest=False) for i, asset in enumerate(self.manifest["assets"])]
        self.assertEqual(self.publish()["uploaded"], 0)
        self.assertEqual(len(self.calls), 4)  # Preflight and final verification for both assets.
        self.assertTrue(all(c[0] == "api" and "Accept: application/octet-stream" in c for c in self.calls))

    def test_remote_asset_must_be_uploaded_before_any_write(self):
        self.remotes = [self.remote(self.manifest["assets"][1])]
        self.remotes[0]["state"] = "starter"
        with self.assertRaisesRegex(ValueError, "not uploaded"):
            self.publish()
        self.assertEqual(self.calls, [])

    def test_draft_release_stops_before_upload(self):
        def draft_api(path):
            result = self.api(path)
            if path == "releases/tags/v0.2.0":
                result["draft"] = True
            return result
        with patch.object(publisher, "api", side_effect=draft_api), patch.object(publisher, "gh") as gh:
            with self.assertRaisesRegex(ValueError, "already be published"):
                publisher.publish(self.manifest, self.payloads)
        gh.assert_not_called()

    def test_wrong_tag_commit_stops_before_upload(self):
        with patch.object(publisher, "api", return_value={"object": {"type": "commit", "sha": "b" * 40}}), \
             patch.object(publisher, "gh") as gh:
            with self.assertRaisesRegex(ValueError, "different commit"):
                publisher.publish(self.manifest, self.payloads)
        gh.assert_not_called()

    def test_uploaded_bytes_are_rechecked(self):
        def corrupt_upload(*args):
            result = self.gh(*args)
            if args[0] == "release":
                self.remotes[-1]["digest"] = "sha256:" + "0" * 64
            return result
        with patch.object(publisher, "api", side_effect=self.api), patch.object(publisher, "gh", side_effect=corrupt_upload):
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                publisher.publish(self.manifest, self.payloads)
        self.assertFalse(any("delete" in c or "--clobber" in c for c in self.calls))


if __name__ == "__main__":
    unittest.main(verbosity=2)
