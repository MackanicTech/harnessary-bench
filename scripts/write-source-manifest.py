"""Pin canonical toolkit source files for downstream vendoring and drift checks.

The hosted application may retain these exact files for compatibility, but this
public repository is their source of truth. No application or operational files
are part of this manifest. The manifest is generated into dist/source by default.
"""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIRECTORIES = ("runner", "sdk", "registry", "evals", "examples", "LICENSES")
FILES = ("pyproject.toml", "README.md", "LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md",
         "scripts/bfcl-reference.py", "scripts/harbor-reference.py",
         "scripts/build-test-kit.py", "scripts/build-python-package.py",
         "scripts/derive-arc-ground-truth.py", "scripts/write-source-manifest.py")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist/source/source-files.json")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    try:
        selected = [ROOT / name for name in FILES]
        for name in DIRECTORIES:
            selected.extend(path for path in (ROOT / name).rglob("*") if path.is_file()
                            and "__pycache__" not in path.parts and not path.name.endswith(".pyc"))
        entries = []
        for path in sorted(selected, key=lambda item: item.relative_to(ROOT).as_posix()):
            if path.is_symlink():
                raise ValueError("Source symlinks are not allowed: " + str(path))
            raw = path.read_bytes()
            entries.append({"path": path.relative_to(ROOT).as_posix(),
                            "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)})
        source_set = hashlib.sha256(canonical(entries)).hexdigest()
        manifest = {"schemaVersion": 1, "sourceRepository": "https://github.com/MackanicTech/harnessary-bench",
                    "sourceSetId": source_set, "sourceSetHashAlgorithm": "SHA256 of canonical sorted-key UTF-8 JSON files array with no whitespace",
                    "files": entries}
        data = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
        if args.check:
            if args.output.read_bytes() != data:
                raise ValueError("Canonical toolkit source manifest drift")
        else:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_bytes(data)
        print(("Verified" if args.check else "Pinned") + " " + str(len(entries)) + " toolkit source files")
        print("Source set: " + source_set)
    except (OSError, ValueError) as exc:
        parser.exit(1, "Toolkit source manifest failed: " + str(exc) + "\n")


if __name__ == "__main__":
    main()
