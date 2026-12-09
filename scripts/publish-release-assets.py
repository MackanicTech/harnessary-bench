#!/usr/bin/env python3
"""Verify and attach prebuilt release assets; never build, replace, or delete them."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import urllib.request

REPOSITORY = "MackanicTech/harnessary-bench"
ROOT = Path(__file__).resolve().parents[1]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_manifest(path, tag):
    require(re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag), "Invalid release tag")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    require(manifest.get("schemaVersion") == 1 and manifest.get("repository") == REPOSITORY,
            "Unexpected manifest schema or repository")
    require(manifest.get("tag") == tag, "Manifest tag differs from requested tag")
    require(re.fullmatch(r"[0-9a-f]{40}", manifest.get("sourceCommit", "")), "Invalid source commit")
    require(type(manifest.get("releaseId")) is int and manifest["releaseId"] > 0, "Invalid release ID")
    require(manifest.get("sourceBaseUrl") == f"https://harnessary.com/releases/{tag}/", "Unexpected artifact origin")
    assets = manifest.get("assets", [])
    require(isinstance(assets, list) and 1 <= len(assets) <= 20, "Expected 1–20 pinned artifacts")
    names = set()
    for asset in assets:
        name = asset.get("name", "")
        require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,160}", name) and name not in names,
                "Invalid or duplicate artifact name")
        names.add(name)
        require(type(asset.get("bytes")) is int and 0 < asset["bytes"] <= 16 * 1024 * 1024, "Invalid artifact size")
        require(re.fullmatch(r"[0-9a-f]{64}", asset.get("sha256", "")), "Invalid artifact digest")
    return manifest


def verify_bytes(raw, asset):
    require(len(raw) == asset["bytes"] and hashlib.sha256(raw).hexdigest() == asset["sha256"],
            "Artifact size or SHA-256 mismatch: " + asset["name"])


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def collect_payloads(manifest, directory=None):
    payloads = {}
    for asset in manifest["assets"]:
        if directory is not None:
            source = (directory / asset["name"]).open("rb")
        else:
            request = urllib.request.Request(manifest["sourceBaseUrl"] + asset["name"],
                                             headers={"User-Agent": "Harnessary-release-verifier/1"})
            source = urllib.request.build_opener(NoRedirect()).open(request, timeout=20)
        with source:
            raw = source.read(asset["bytes"] + 1)
        verify_bytes(raw, asset)
        payloads[asset["name"]] = raw
    return payloads


def gh(*arguments):
    result = subprocess.run(["gh", *arguments], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=45)
    require(result.returncode == 0, "GitHub CLI operation failed (exit " + str(result.returncode) + ")")
    return result.stdout


def api(path):
    return json.loads(gh("api", "--method", "GET", "repos/" + REPOSITORY + "/" + path))


def verify_tag(manifest):
    obj = api("git/ref/tags/" + manifest["tag"])["object"]
    for _ in range(4):
        if obj["type"] == "commit":
            break
        require(obj["type"] == "tag", "Unexpected Git tag object")
        obj = api("git/tags/" + obj["sha"])["object"]
    require(obj["type"] == "commit" and obj["sha"] == manifest["sourceCommit"], "Release tag points to a different commit")


def release_assets(manifest):
    release = api("releases/tags/" + manifest["tag"])
    require(release["id"] == manifest["releaseId"] and release["tag_name"] == manifest["tag"], "Release identity changed")
    require(release.get("draft") is False, "Release must already be published, not a draft")
    assets = api("releases/" + str(release["id"]) + "/assets?per_page=100")
    require(len(assets) < 100, "Release has too many assets for this bounded publisher")
    require(len({a["name"] for a in assets}) == len(assets), "Duplicate remote asset names")
    return {a["name"]: a for a in assets}


def verify_remote(remote, expected):
    require(remote.get("state") == "uploaded", "Existing GitHub asset is not uploaded: " + expected["name"])
    require(remote["name"] == expected["name"] and remote["size"] == expected["bytes"],
            "Existing GitHub asset size mismatch: " + expected["name"])
    if remote.get("digest"):
        require(remote["digest"] == "sha256:" + expected["sha256"], "Existing GitHub asset digest mismatch: " + expected["name"])
    else:
        raw = gh("api", "--method", "GET", "repos/" + REPOSITORY + "/releases/assets/" + str(remote["id"]),
                 "-H", "Accept: application/octet-stream")
        verify_bytes(raw, expected)


def publish(manifest, payloads):
    # Validate every local byte and every existing remote asset before any upload.
    for asset in manifest["assets"]:
        verify_bytes(payloads[asset["name"]], asset)
    verify_tag(manifest)
    existing = release_assets(manifest)
    for asset in manifest["assets"]:
        if asset["name"] in existing:
            verify_remote(existing[asset["name"]], asset)
    missing = [asset for asset in manifest["assets"] if asset["name"] not in existing]
    with tempfile.TemporaryDirectory(prefix="harnessary-release-") as temp:
        for asset in missing:
            path = Path(temp) / asset["name"]
            path.write_bytes(payloads[asset["name"]])
            gh("release", "upload", manifest["tag"], str(path), "--repo", REPOSITORY)
    verify_tag(manifest)
    final = release_assets(manifest)
    for asset in manifest["assets"]:
        require(asset["name"] in final, "Uploaded asset missing: " + asset["name"])
        verify_remote(final[asset["name"]], asset)
    return {"tag": manifest["tag"], "verified": len(manifest["assets"]), "uploaded": len(missing),
            "skipped": len(manifest["assets"]) - len(missing)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", default="v0.2.0")
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--artifact-dir", type=Path)
    parser.add_argument("--verify-only", action="store_true", help="Local verification only; requires --artifact-dir")
    args = parser.parse_args(argv)
    try:
        require(not args.verify_only or args.artifact_dir is not None, "--verify-only requires --artifact-dir")
        require(re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", args.tag), "Invalid release tag")
        manifest = read_manifest(args.manifest or ROOT / "releases" / (args.tag + "-assets.json"), args.tag)
        payloads = collect_payloads(manifest, args.artifact_dir)
        report = {"tag": args.tag, "verified": len(payloads), "mode": "local-only"} if args.verify_only else publish(manifest, payloads)
        print(json.dumps(report, sort_keys=True))
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as summary:
                summary.write("## Release asset verification\n\n```json\n" + json.dumps(report, sort_keys=True) + "\n```\n\n")
                summary.write("Source commit: `" + manifest["sourceCommit"] + "`\n\n")
                for asset in manifest["assets"]:
                    summary.write("- `" + asset["name"] + "`: " + str(asset["bytes"]) + " bytes, SHA-256 `" + asset["sha256"] + "`\n")
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        print("Release asset publication stopped: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
