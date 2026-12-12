"""Build a reproducible wheel without network access or modifying the checkout.

Python build tools must already be installed (setuptools>=77 and wheel).
The manifest pins every included input and the resulting wheel bytes.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE_REPOSITORY = "https://github.com/MackanicTech/harnessary-bench"
FIXED_FILES = ("pyproject.toml", "README.md", "LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md")
SOURCE_DIRECTORIES = ("runner", "sdk", "registry", "LICENSES")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def inputs():
    paths = [ROOT / name for name in FIXED_FILES]
    for name in SOURCE_DIRECTORIES:
        paths.extend(path for path in (ROOT / name).rglob("*") if path.is_file()
                     and "__pycache__" not in path.parts and not path.name.endswith(".pyc"))
    return sorted(paths, key=lambda item: item.relative_to(ROOT).as_posix())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist/python")
    parser.add_argument("--check", action="store_true", help="Rebuild in a disposable directory and check existing bytes")
    args = parser.parse_args()
    try:
        source_records = []
        with tempfile.TemporaryDirectory(prefix="harnessary-wheel-build-") as temp:
            work = Path(temp)
            source = work / "source"
            source.mkdir()
            for path in inputs():
                raw = path.read_bytes()
                relative = path.relative_to(ROOT)
                destination = source / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(raw)
                source_records.append({"path": relative.as_posix(), "sha256": sha(raw), "bytes": len(raw)})
            environment = {key: value for key, value in os.environ.items()
                           if not key.startswith("HARNESSARY_") and key not in
                           ("PYTHONPATH", "PIP_INDEX_URL", "PIP_EXTRA_INDEX_URL", "PIP_FIND_LINKS",
                            "HF_TOKEN", "HUGGING_FACE_HUB_TOKEN")}
            environment.update(SOURCE_DATE_EPOCH="315532800", PIP_NO_INDEX="1",
                               PIP_DISABLE_PIP_VERSION_CHECK="1", PIP_CONFIG_FILE=os.devnull,
                               PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
            result = subprocess.run([sys.executable, "-m", "pip", "wheel", "--no-index", "--no-deps",
                                     "--no-build-isolation", "--wheel-dir", str(work / "wheels"), str(source)],
                                    cwd=work, env=environment, text=True, capture_output=True, timeout=120)
            if result.returncode:
                raise ValueError("Offline wheel build failed. Install setuptools>=77 and wheel locally.\n" +
                                 result.stdout[-8000:] + result.stderr[-8000:])
            wheels = list((work / "wheels").glob("harnessary-*.whl"))
            if len(wheels) != 1:
                raise ValueError("Expected exactly one Harnessary wheel")
            filename = wheels[0].name
            raw = wheels[0].read_bytes()
            version = json.loads((source / "registry/bench-release.json").read_bytes())["version"]
            sdk = (source / "sdk/harnessary/__init__.py").read_text(encoding="utf-8")
            if (filename != f"harnessary-{version}-py3-none-any.whl" or
                    not re.search(r'^__version__\s*=\s*"' + re.escape(version) + r'"$', sdk, re.M)):
                raise ValueError("Wheel, SDK and Bench release versions must agree")
        manifest = {
            "schemaVersion": 1, "sourceRepository": SOURCE_REPOSITORY,
            "package": "harnessary", "version": version,
            "sourceDateEpoch": 315532800,
            "licenseExpression": "Apache-2.0 AND CC-BY-SA-4.0",
            "wheel": {"filename": filename, "sha256": sha(raw), "bytes": len(raw)},
            "sourceFiles": source_records,
        }
        artifacts = {args.output / filename: raw,
                     args.output / "python-release-manifest.json":
                     (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()}
        for path, data in artifacts.items():
            if path.is_file() and path.read_bytes() == data:
                continue
            if args.check:
                raise ValueError("Python release artifact drift: " + str(path))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        print(("Verified" if args.check else "Built") + " " + filename)
        print("SHA256: " + manifest["wheel"]["sha256"])
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, "Python package build failed: " + str(exc) + "\n")


if __name__ == "__main__":
    main()
