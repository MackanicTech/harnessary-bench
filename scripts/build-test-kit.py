"""Build or verify the deterministic, public, dependency-free Harnessary zipapp."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import sys
import zipfile

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "dist" / "release"
PUBLIC = OUTPUT / "public" / "test-kit"
SOURCE_REPOSITORY = "https://github.com/MackanicTech/harnessary-bench"
# Every executable source, recipe, and build instruction is public and bundled.
# __main__.py is a zipapp convention; its source keeps an ordinary checkout path.
SOURCES = [
    ("LICENSE", "LICENSE"),
    ("NOTICE", "NOTICE"),
    ("THIRD_PARTY_NOTICES.md", "THIRD_PARTY_NOTICES.md"),
    ("LICENSES/CC-BY-SA-4.0.md", "LICENSES/CC-BY-SA-4.0.md"),
    ("runner/kit_main.py", "__main__.py"),
    ("runner/portable_kit.py", "runner/portable_kit.py"),
    ("runner/chat_smoke.py", "runner/chat_smoke.py"),
    ("runner/tool_smoke.py", "runner/tool_smoke.py"),
    ("runner/resource_paths.py", "runner/resource_paths.py"),
    ("runner/benchmark_suite.py", "runner/benchmark_suite.py"),
    ("runner/arc_eval.py", "runner/arc_eval.py"),
    ("registry/arc-v1.json", "registry/arc-v1.json"),
    ("runner/ranked.py", "runner/ranked.py"),
    ("runner/ranked_v2.py", "runner/ranked_v2.py"),
    ("registry/ranked-v2.json", "registry/ranked-v2.json"),
    ("registry/ranked-v3.json", "registry/ranked-v3.json"),
    ("docs/release-0.1.6.md", "docs/release-0.1.6.md"),
    ("docs/release-0.1.5.md", "docs/release-0.1.5.md"),
    ("docs/release-0.1.4.md", "docs/release-0.1.4.md"),
    ("docs/release-0.1.3.md", "docs/release-0.1.3.md"),
    ("docs/memory.md", "docs/memory.md"),
    ("runner/paired.py", "runner/paired.py"),
    ("runner/paired_engine.py", "runner/paired_engine.py"),
    ("registry/paired-v3.json", "registry/paired-v3.json"),
    ("docs/paired-tests.md", "docs/paired-tests.md"),
    ("runner/bench_cli.py", "runner/bench_cli.py"),
    ("runner/bench_memory.py", "runner/bench_memory.py"),
    ("runner/bench_runtime.py", "runner/bench_runtime.py"),
    ("runner/bench_config.py", "runner/bench_config.py"),
    ("runner/bench_reprocess.py", "runner/bench_reprocess.py"),
    ("runner/bench_export.py", "runner/bench_export.py"),
    ("runner/bench_doctor.py", "runner/bench_doctor.py"),
    ("runner/bench_checkpoint.py", "runner/bench_checkpoint.py"),
    ("runner/bench_monitor.py", "runner/bench_monitor.py"),
    ("runner/bench_dashboard.py", "runner/bench_dashboard.py"),
    ("runner/suite_json.py", "runner/suite_json.py"),
    ("runner/suite_estimates.py", "runner/suite_estimates.py"),
    ("runner/suite_workloads.py", "runner/suite_workloads.py"),
    ("runner/suite_performance.py", "runner/suite_performance.py"),
    ("runner/suite_upstream.py", "runner/suite_upstream.py"),
    ("registry/__init__.py", "registry/__init__.py"),
    ("registry/bench-release.json", "registry/bench-release.json"),
    ("registry/chat-smoke-v1.json", "registry/chat-smoke-v1.json"),
    ("registry/tool-smoke-v1.json", "registry/tool-smoke-v1.json"),
    ("registry/benchmark-suite-v1.json", "registry/benchmark-suite-v1.json"),
    ("registry/benchmark-depths-v1.json", "registry/benchmark-depths-v1.json"),
    ("registry/suite-workloads-v1.json", "registry/suite-workloads-v1.json"),
    ("registry/suite-upstream-v1.json", "registry/suite-upstream-v1.json"),
    ("scripts/build-test-kit.py", "scripts/build-test-kit.py"),
    ("docs/portable-test-kit.md", "docs/portable-test-kit.md"),
    ("docs/benchmark-suite.md", "docs/benchmark-suite.md"),
    ("docs/standalone-bench.md", "docs/standalone-bench.md"),
    ("docs/benchmark-upstream.md", "docs/benchmark-upstream.md"),
    ("docs/retained-result-recovery.md", "docs/retained-result-recovery.md"),
]


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def encoded(value, pretty=False):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, indent=2 if pretty else None,
                       separators=None if pretty else (",", ":"), allow_nan=False) + ("\n" if pretty else "")).encode("utf-8")


def descriptor(path, archive_path, raw):
    sha = digest(raw)
    return {"path": path, "archivePath": archive_path, "sha256": sha, "bytes": len(raw),
            "url": "/test-kit/source/" + sha + "/" + Path(path).name + ".txt",
            "language": {".py": "python", ".json": "json", ".md": "markdown"}.get(Path(path).suffix, "text")}


def instructions(manifest):
    return ("Harnessary Bench " + manifest["bench"]["version"] + "\nPortable kit " + manifest["version"] + "\n\n"
            "Python 3.10 or newer; no package installation. Start your own OpenAI-compatible model server first.\n"
            "Download: https://harnessary.com" + manifest["download"]["url"] + "\n"
            "Save as: harnessary-test-kit.pyz\n"
            "SHA256: " + manifest["download"]["sha256"] + "\n"
            "Exact source manifest: https://harnessary.com" + manifest["sourceSetManifestUrl"] + "\n"
            "Browse prompts/source: https://harnessary.com/test/audit\n"
            "Open-source repository: " + SOURCE_REPOSITORY + "\n"
            "License: Apache-2.0; see bundled LICENSE, NOTICE and THIRD_PARTY_NOTICES.md.\n\n"
            "1. Verify the downloaded file against the SHA256 above.\n"
            "   Linux: sha256sum harnessary-test-kit.pyz\n"
            "   macOS: shasum -a 256 harnessary-test-kit.pyz\n"
            "   Windows PowerShell: Get-FileHash -Algorithm SHA256 .\\harnessary-test-kit.pyz\n\n"
            "2. Open the guide (these commands do not install/start a model).\n"
            "   macOS/Linux: python3 harnessary-test-kit.pyz start --suite chat\n"
            "   Windows: py -3 harnessary-test-kit.pyz start --suite chat\n"
            "   Use --suite tools for the six-task bounded tool check, or --suite both for both.\n"
            "   Offline plan: python3 harnessary-test-kit.pyz --plan --suite both\n\n"
            "3. Enter your endpoint and exact model ID; optional identity details default to unknown.\n"
            "   Review the summary. Type PLAN to see every payload, then return to confirmation.\n"
            "   Only type RUN if you want those requests sent.\n"
            "   No upload or login occurs. A fresh harnessary-results-<UTC timestamp>-<random> directory\n"
            "   contains result.json and report.md. The guide prints their exact paths.\n\n"
            "4. Optional local preview at https://harnessary.com/submit#sub-prepare\n"
            "   Use \"Choose JSON file\" to open result.json, or select \"Paste JSON\".\n"
            "   You can preview without an account. To copy JSON locally, run\n"
            "   python3 harnessary-test-kit.pyz --print-json \"PATH/TO/result.json\"\n"
            "   Windows uses py -3 instead of python3.\n\n"
            "5. Optional submission for review\n"
            "   Create an account at https://harnessary.com/sign-up and verify your email, or sign in.\n"
            "   Check for private information. \"Validate with Harnessary\" sends the result for checks.\n"
            "   Read the publication terms, give consent and select \"Submit my result\".\n"
            "   Harnessary reviews the score before publication.\n\n"
            "Only loopback endpoints are accepted; they may themselves forward requests remotely.\n"
            "The legacy starter does not infer hardware or revisions. Request counts are bounded; socket timeout is\n"
            "not a hard total-duration limit, and a server may ignore max_tokens. Ctrl+C stops this client.\n"
            "The start --suite / run --suite / --plan --suite commands above are small public smoke checks.\n\n"
            "STANDALONE BENCH (new supervised local workflow)\n"
            "  python3 harnessary-test-kit.pyz init --endpoint http://127.0.0.1:8000/v1 --api-model MODEL_ID --preset standard\n"
            "  Review harnessary.json and exact recipe revisions. Keep credentials in environment variables.\n"
            "  python3 harnessary-test-kit.pyz prepare\n"
            "  python3 harnessary-test-kit.pyz prepare --execute\n"
            "  python3 harnessary-test-kit.pyz doctor\n"
            "  python3 harnessary-test-kit.pyz plan --output suite-plan.json\n"
            "  python3 harnessary-test-kit.pyz run --plan suite-plan.json\n"
            "  python3 harnessary-test-kit.pyz monitor\n"
            "Use pause/resume, stop to save and exit, status --json, diagnose, or dashboard.\n"
            "The background supervisor continues without an agent. Active deadlines exclude paused time.\n"
            "Missing prerequisites block the run unless --ready-only is explicit. Full-suite ETA remains unknown for blocked work.\n"
            "Full guide: https://github.com/MackanicTech/harnessary-bench/blob/main/docs/standalone-bench.md\n\n"
            "PAIRED TESTS (five local diagnostics, no upload)\n"
            "python3 harnessary-test-kit.pyz ranked plan\n"
            "python3 harnessary-test-kit.pyz paired list\n"
            "python3 harnessary-test-kit.pyz paired plan --depth quick\n"
            "python3 harnessary-test-kit.pyz paired run --depth quick --port 11434\n\n"
            "MEMORY COMPARISONS (optional, one local model server)\n"
            "python3 harnessary-test-kit.pyz memory --help\n"
            "Follow the three-pass instructions at https://github.com/MackanicTech/harnessary-bench/blob/v" + manifest["bench"]["version"] + "/docs/memory.md\n\n"
            "FULL SUITE (explicit commands; no automatic upload)\n"
            "Use https://harnessary.com/test#benchmark-suite to choose tests, recipes and estimate rates.\n"
            "Download suite-config.json, fill reviewed stack files and model IDs, then:\n"
            "  If a stack file is absent: python3 harnessary-test-kit.pyz suite-init --api-model MODEL_ID --output stack.json\n"
            "  Review that unknown-inventory starter and add the actual recipe configuration.\n"
            "  python3 harnessary-test-kit.pyz suite-plan --config suite-config.json --output suite-plan.json\n"
            "  python3 harnessary-test-kit.pyz suite-run --plan suite-plan.json --output-dir suite-results --execute\n"
            "  python3 harnessary-test-kit.pyz suite-status --output-dir suite-results\n"
            "Read report.md, suite-report.json and every child run.json before sharing.\n"
            "Suite commands create bounded child processes; upstream integrations require installed\n"
            "pinned tools/data and can run configured containers and contact upstream services.\n"
            "Missing requirements remain blocked. No benchmark is silently replaced by a subset.\n"
            "Use --resume with the exact plan/release to continue pending cells; prior outcomes remain.\n"
            "Hashes identify code bytes, not proof of execution.\n").encode("utf-8")


def build():
    entries = {}
    source_records = []
    for path, archive_path in sorted(SOURCES):
        raw = (ROOT / path).read_bytes()
        raw.decode("utf-8", errors="strict")
        entries[archive_path] = raw
        source_records.append(descriptor(path, archive_path, raw))
    release = json.loads(entries["registry/bench-release.json"])
    version, bench_version = release["portableKitVersion"], release["version"]
    for number in (version, bench_version, release["coreVersion"]):
        if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", number):
            raise ValueError("Expected three numeric version components in bench-release.json")
    source_set = digest(encoded([{k: item[k] for k in ("path", "archivePath", "sha256", "bytes")} for item in source_records]))
    info = {"schemaVersion": 1, "version": version, "benchVersion": bench_version, "sourceSetId": source_set,
            "runtimeFiles": [{k: item[k] for k in ("path", "archivePath", "sha256", "bytes")} for item in source_records]}
    entries["kit-info.json"] = encoded(info, pretty=True)
    generated = descriptor("kit-info.json", "kit-info.json", entries["kit-info.json"])
    generated["generated"] = True
    all_files = source_records + [generated]
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED, strict_timestamps=True) as archive:
        for path, raw in sorted(entries.items()):
            entry = zipfile.ZipInfo(path, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (0o100644 << 16)
            entry.compress_type = zipfile.ZIP_STORED
            archive.writestr(entry, raw)
    bundle = output.getvalue()
    sha = digest(bundle)
    suites = []
    for suite_id, filename, label in (("chat", "chat-smoke-v1.json", "Response check"), ("tools", "tool-smoke-v1.json", "Tool-use check")):
        suite = json.loads((ROOT / "registry" / filename).read_bytes())
        value = {"id": suite_id, "label": label, "benchmarkId": suite["id"], "version": suite["version"],
                 "taskSet": suite["taskSet"], "taskCount": len(suite["tasks"]), "maxRequestsPerTask": 1 if suite_id == "chat" else 2,
                 "suiteSha256": digest(encoded(suite)), "systemPrompt": suite["system"], "tasks": []}
        for task in suite["tasks"]:
            entry = {"id": task["id"], "prompt": task["prompt"],
                     "expectedAnswer": task["answer"] if suite_id == "chat" else suite["records"][task["recordId"]],
                     **({"recordId": task["recordId"]} if suite_id == "tools" else {})}
            entry["sha256"] = digest(encoded(entry))
            value["tasks"].append(entry)
        if suite_id == "tools":
            value.update({"toolDefinition": suite["tool"], "records": suite["records"]})
        suites.append(value)
    release_path = "/test-kit/releases/" + source_set
    manifest = {
        "schemaVersion": 1, "name": "Harnessary public test kit", "version": version, "pythonMinimum": "3.10",
        "sourceRepository": SOURCE_REPOSITORY, "codeLicense": "Apache-2.0",
        "sourceSetId": source_set, "sourceSetManifestUrl": release_path + "/manifest.json",
        "sourceSetHashAlgorithm": "SHA256 of canonical UTF-8 JSON array of source path, archivePath, sha256 and bytes, sorted by source path; excludes generated kit-info.json.",
        "taskHashAlgorithm": "SHA256 of canonical UTF-8 JSON task object (id, prompt, expectedAnswer, optional recordId), excluding sha256; canonical JSON sorts object keys with no extra whitespace.",
        "instructionsUrl": release_path + "/GETTING_STARTED.txt",
        "download": {"url": "/test-kit/harnessary-test-kit-" + sha + ".pyz", "filename": "harnessary-test-kit.pyz", "sha256": sha, "bytes": len(bundle)},
        "stableDownloadUrl": "/test-kit/harnessary-test-kit.pyz", "suites": suites,
        "paired": {"protocol": 3, "variant": "reference", "depths": {"quick": 8, "standard": 32, "extended": 96},
                   "tasks": [item["id"] for item in json.loads(entries["registry/paired-v3.json"])["tasks"]],
                   "commands": ["list", "plan", "run", "export", "compare"],
                   "scope": "Local diagnostics only. No uploads. Separate from supervised suites and ranked results.",
                   "network": "Run uses loopback HTTP with optional /v1/models discovery unless --answers is supplied.",
                   "processes": "Run starts the bundled scorer in a temporary directory with the current Python interpreter.",
                   "writes": "Local JSON report or explicitly requested export. No model responses stored."},
        "bench": {"version": bench_version, "guide": "https://github.com/MackanicTech/harnessary-bench/blob/main/docs/standalone-bench.md",
                  "commands": ["memory", "ranked", "paired", "init", "doctor", "prepare", "plan", "run", "monitor", "status", "pause", "resume", "stop", "score", "reprocess", "export-diagnostics", "export-submission", "diagnose", "calibrate", "dashboard", "history"],
                  "memory": "When requested, sample a specified local server process during a paired or ranked pass. VRAM sampling calls nvidia-smi. Write a local companion report without uploading.",
                  "depths": json.loads((ROOT / "registry/benchmark-depths-v1.json").read_text()),
                  "defaultDetached": True, "deadlineBasis": "cumulative-active-execution", "uploads": "explicit-only",
                  "scope": "init/doctor/prepare/plan/run (without --suite), monitoring and lifecycle commands use the standalone supervisor. Legacy starter bounds and disclosures below do not apply to these commands.",
                  "reads": ["Reviewed configuration, local hardware inventory and optional NVIDIA telemetry", "Pinned evaluator/data environments and explicitly selected input artifacts", "Optional endpoint/data credentials from environment"],
                  "writes": ["Configuration, prepared isolated environments when --execute is explicit", "Frozen plan, durable state/events, private checkpoints/responses, attempt logs and normalized results"],
                  "processes": "Detached supervisor and managed evaluator process groups. Explicit preparation installs pinned Python evaluators; configured agent benchmarks can use installed tools and containers.",
                  "network": "Doctor/calibration and execution contact the configured endpoint. Explicit preparation may retrieve dependencies and datasets. Prepared offline mode disables known downloader/telemetry paths but is not an operating-system network sandbox."},
        "defaults": {"suite": "chat", "endpoint": "http://127.0.0.1:8000/v1", "repeats": 1, "maxTokens": 128,
                     "timeoutSeconds": 30, "temperature": 0, "stream": False, "concurrency": 1, "retries": 0},
        "bounds": {"repeats": {"min": 1, "max": 5}, "maxTokens": {"min": 1, "max": 4096},
                   "timeoutSeconds": {"min": 1, "max": 300}, "responseBytes": 262144, "answerCharacters": 512,
                   "resultBytesPerRecord": 262144, "hardWallClockDeadline": False,
                   "timeoutMeaning": "Per blocking socket operation; not a hard total-duration bound. Server may continue computing after client timeout.",
                   "tokenLimitMeaning": "Requested max_tokens per response; the endpoint controls whether it honors the request."},
        "network": {"method": "POST", "path": "/v1/chat/completions", "allowedHosts": ["127.0.0.1", "localhost", "::1"],
                    "schemes": ["http", "https"], "redirects": False, "environmentProxies": False,
                    "modelDiscovery": False, "telemetry": False, "uploads": False,
                    "headers": ["Content-Type: application/json", "Optional Authorization: Bearer from HARNESSARY_MODEL_API_KEY", "Python urllib standard request/connection headers"],
                    "endpointCaveat": "A loopback server can itself log or forward requests. Endpoint location does not prove inference placement."},
        "files": all_files,
        "disclosures": {
            "reads": ["Its own archive and bundled Python/task resources", "Python standard-library runtime and operating-system name", "Optional HARNESSARY_MODEL_API_KEY environment value", "With --print-json only: the explicitly selected result file (at most 512 KiB)"],
            "writes": ["After explicit run confirmation: a new harnessary-results-<UTC timestamp>-<random>/ directory", "result.json: normalized record or two-record array", "report.md: readable plan, declarations, scores and answers"],
            "doesNot": ["Install/start/download a model", "Run shell commands, subprocesses, arbitrary Python, or user-supplied tools", "Probe hardware, scan directories, or read credential files", "Contact Harnessary, upload a result, log in, or publish"],
            "sensitiveData": "Answers and declared identities are retained. The configured request credential is never intentionally printed or serialized; exact credential echoes abort saving. Review all content before sharing.",
            "scoring": "Exact expected answer after ASCII space/tab/CR/LF trim; all attempts including failures. Tools also require the expected record ID. Usage is endpoint-reported; missing usage stays null.",
            "provenance": "source.reference records actual running archive SHA256 and sourceSetId. Hashes identify bytes; they do not prove execution or independent verification.",
            "scope": "These starter disclosures apply only to start --suite, run --suite and --plan --suite. Standalone commands have the bench disclosures above; legacy suite-* commands have the benchmarkSuite disclosures below."}}
    suite_catalog = json.loads((ROOT / "registry/benchmark-suite-v1.json").read_bytes())
    manifest["benchmarkSuite"] = {
        "version": suite_catalog["version"], "catalogSha256": digest(encoded(suite_catalog)),
        "benchmarkIds": [b["id"] for b in suite_catalog["benchmarks"]],
        "commands": ["suite-init", "suite-catalog", "suite-plan", "suite-run", "suite-status", "suite-calibrate"],
        "defaults": suite_catalog["defaults"], "maximumCells": 256,
        "reads": ["Explicit config and reviewed stack manifests", "Pinned upstream packages, task/data files and configured artifact inputs", "Optional model/provider credentials from environment; never included in plans"],
        "writes": ["Frozen plan, per-cell receipts and normalized run.json files", "Private raw request/response evidence files", "suite-report.json and report.md"],
        "processes": "suite-run uses isolated child process groups and hard cell deadlines. Optional upstream commands execute installed evaluators or configured containers; full instructions and source are bundled.",
        "network": "Native probes use loopback endpoints with redirects and proxies disabled. Optional upstream runners may contact configured model, dataset, simulator or environment services.",
        "scope": "Native workloads are original public diagnostic fixtures. Upstream integrations declare the exact stage, task set, version and coverage; configured conversions are not automatically canonical scores.",
        "estimates": "1,000 prefill and 50 decode tokens/sec are editable defaults, never measurements. Similar-result suggestions come only from eligible published evidence. Unknown upstream work is excluded explicitly.",
        "publication": "No suite command uploads. Review child results and use the existing contributor workflow or installed SDK with explicit publication consent."
    }
    instruction_bytes = instructions(manifest)
    manifest["instructions"] = {"url": manifest["instructionsUrl"], "sha256": digest(instruction_bytes), "bytes": len(instruction_bytes)}
    artifacts = {PUBLIC / "manifest.json": encoded(manifest, pretty=True),
                 PUBLIC / "harnessary-test-kit.pyz": bundle,
                 OUTPUT / ("public" + manifest["download"]["url"]): bundle,
                 OUTPUT / ("public" + manifest["sourceSetManifestUrl"]): encoded(manifest, pretty=True),
                 OUTPUT / ("public" + manifest["instructionsUrl"]): instruction_bytes}
    sources = []
    for item in all_files:
        raw = entries[item["archivePath"]]
        artifacts[OUTPUT / ("public" + item["url"])] = raw
        sources.append({**item, "content": raw.decode("utf-8")})
    artifacts[OUTPUT / "test-kit-catalog.json"] = encoded({"manifest": manifest, "sources": sources}, pretty=True)
    release_files = [{"path": path.relative_to(OUTPUT).as_posix(), "sha256": digest(raw), "bytes": len(raw)}
                     for path, raw in sorted(artifacts.items())]
    artifacts[OUTPUT / "release-manifest.json"] = encoded({
        "schemaVersion": 1, "sourceRepository": SOURCE_REPOSITORY, "kitVersion": version, "benchVersion": bench_version,
        "sourceSetId": source_set, "artifacts": release_files,
        "scope": "Exact standalone portable-kit release outputs; no application checkout required."
    }, pretty=True)
    return artifacts, manifest


def check_retained_releases():
    """Old hash-addressed releases stay available and internally consistent."""
    for path in sorted((PUBLIC / "releases").glob("*/manifest.json")):
        manifest = json.loads(path.read_bytes())
        if path.parent.name != manifest["sourceSetId"]:
            raise ValueError("Retained release ID does not match its path: " + str(path))
        download = OUTPUT / ("public" + manifest["download"]["url"])
        raw = download.read_bytes()
        if digest(raw) != manifest["download"]["sha256"] or len(raw) != manifest["download"]["bytes"]:
            raise ValueError("Retained bundle checksum mismatch: " + str(download))
        source_set_records = []
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            for item in manifest["files"]:
                source = (OUTPUT / ("public" + item["url"])).read_bytes()
                if digest(source) != item["sha256"] or len(source) != item["bytes"] or archive.read(item["archivePath"]) != source:
                    raise ValueError("Retained source checksum/archive mismatch: " + item["path"])
                if not item.get("generated"):
                    source_set_records.append({k: item[k] for k in ("path", "archivePath", "sha256", "bytes")})
        if digest(encoded(source_set_records)) != manifest["sourceSetId"]:
            raise ValueError("Retained source set checksum mismatch: " + str(path))
        instruction_path = OUTPUT / ("public" + manifest["instructionsUrl"])
        if not instruction_path.is_file():
            raise ValueError("Retained instructions are missing: " + str(path))
        if manifest.get("instructions") and (digest(instruction_path.read_bytes()) != manifest["instructions"]["sha256"] or instruction_path.stat().st_size != manifest["instructions"]["bytes"]):
            raise ValueError("Retained instructions checksum mismatch: " + str(path))


def main():
    global OUTPUT, PUBLIC
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail on drift without writing any file")
    parser.add_argument("--output", type=Path, default=OUTPUT, help="Standalone release directory (default: dist/release)")
    args = parser.parse_args()
    OUTPUT = args.output.resolve()
    PUBLIC = OUTPUT / "public" / "test-kit"
    try:
        artifacts, manifest = build()
        mismatches = []
        for path, expected in artifacts.items():
            if path.is_file() and path.read_bytes() == expected:
                continue
            if args.check:
                mismatches.append(path.relative_to(OUTPUT).as_posix())
                continue
            # Only the two stable aliases and catalog may change in place.
            stable = path in (PUBLIC / "manifest.json", PUBLIC / "harnessary-test-kit.pyz", OUTPUT / "test-kit-catalog.json", OUTPUT / "release-manifest.json")
            if path.exists() and not stable:
                raise ValueError("Refusing to replace an immutable artifact: " + str(path))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(expected)
        if mismatches:
            raise ValueError("Test-kit artifact drift; run python3 scripts/build-test-kit.py and review: " + ", ".join(mismatches))
        check_retained_releases()
        print(("Verified" if args.check else "Built") + " Harnessary kit " + manifest["version"] + " (" + str(manifest["download"]["bytes"]) + " bytes)")
        print("Bundle SHA256: " + manifest["download"]["sha256"])
        print("Source set: " + manifest["sourceSetId"])
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        print("Test-kit build failed: " + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
