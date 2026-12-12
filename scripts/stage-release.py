"""Stage a reviewed beta for the public repository. No network or publishing."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--validation", required=True, type=Path)
    args = parser.parse_args()
    source = git("rev-parse", "HEAD")
    checks = json.loads(args.validation.read_bytes())
    if git("status", "--porcelain") or checks.get("sourceCommit") != source or not checks.get("checks"):
        parser.error("Use a clean checkout and a validation record for HEAD")
    for script in ("build-python-package", "build-test-kit", "write-source-manifest"):
        subprocess.run([sys.executable, str(ROOT / "scripts" / (script + ".py")), "--check"],
                       cwd=ROOT, check=True)
    versions = json.loads((ROOT / "registry/bench-release.json").read_bytes())
    version, kit, core = versions["version"], versions["portableKitVersion"], versions["coreVersion"]
    destination = ROOT / "releases" / ("v" + version)
    if destination.exists():
        parser.error("Refusing to replace a staged release")
    wheel = f"harnessary-{version}-py3-none-any.whl"
    archive = f"harnessary-bench-core-{core}.tgz"
    with tarfile.open(DIST / archive, "r:gz") as package:
        for path in ("package.json", "registry/bench-release.json", "bin/harnessary-verify.mjs"):
            if package.extractfile("package/" + path).read() != (ROOT / path).read_bytes():
                parser.error("Repack the JavaScript core from this checkout")
    portable = DIST / "release"
    public = portable / "public" / "test-kit"
    manifest = json.loads((public / "manifest.json").read_bytes())
    files = {
        wheel: DIST / "python" / wheel,
        archive: DIST / archive,
        f"harnessary-test-kit-{kit}.pyz": public / "harnessary-test-kit.pyz",
        "portable-release-manifest.json": portable / "release-manifest.json",
        "python-release-manifest.json": DIST / "python" / "python-release-manifest.json",
        "source-files.json": DIST / "source" / "source-files.json",
        "validation.json": args.validation,
        "test-kit-catalog.json": portable / "test-kit-catalog.json",
        "GETTING_STARTED.txt": public / "releases" / manifest["sourceSetId"] / "GETTING_STARTED.txt",
    }
    data = {name: path.read_bytes() for name, path in files.items()}
    release = {"schemaVersion": 1, "repository": "MackanicTech/harnessary-bench", **versions,
               "sourceCommit": source, "assets": [
                   {"name": name, "bytes": len(raw), "sha256": digest(raw)} for name, raw in data.items()
               ]}
    data["release.json"] = (json.dumps(release, indent=2) + "\n").encode()
    data["SHA256SUMS"] = "".join(f"{digest(raw)}  {name}\n" for name, raw in sorted(data.items())).encode()
    destination.mkdir()
    for name, raw in data.items():
        (destination / name).write_bytes(raw)
    print(f"Staged {len(data)} files in {destination.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
