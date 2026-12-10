"""Bounded local evidence exports. Nothing is sent to Harnessary or another service."""
from __future__ import annotations

import hashlib
import copy
import json
import math
import os
from pathlib import Path
import re
import zipfile

import benchmark_suite as suite
from bench_checkpoint import reject_symlinks

MAX_FILE = 64 * 1024 * 1024
MAX_TOTAL = 256 * 1024 * 1024
MAX_FILES = 20000
MAX_RUN = 256 * 1024
MAX_BATCH = 2700 * 1024
_CREDENTIAL_KEYS = {"apikey", "authorization", "password", "secret", "accesstoken", "refreshtoken", "authtoken", "privatekey", "credentials", "token"}


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def _bytes(value):
    return suite.canonical(value) + b"\n"


def _read(path, limit=MAX_FILE):
    reject_symlinks(path)
    if not path.is_file():
        raise ValueError("Expected a regular retained artifact: " + path.name)
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Retained artifact exceeds export size limit: " + path.name)
    return raw


def _root(path):
    root = Path(path).expanduser().absolute()
    reject_symlinks(root)
    root = root.resolve()
    if not root.is_dir():
        raise ValueError("Expected a retained run directory")
    plan = suite.check_plan(suite.read_json(root / "plan.json"), current=False)
    if (root / "runtime.sqlite3").exists():
        from bench_runtime import is_active
        if is_active(root):
            raise ValueError("Stop and save the active run before exporting a stable snapshot")
    if (root / "status.json").is_file():
        status = suite.read_json(root / "status.json")
        if status.get("planSha256") != suite.digest(plan):
            raise ValueError("Run status does not bind the frozen plan")
        if status.get("state") in ("running", "paused", "ready"):
            raise ValueError("Stop and save the active run before exporting a stable snapshot")
    return root, plan


def _destination(path, roots):
    destination = Path(path).expanduser().absolute()
    reject_symlinks(destination)
    destination = destination.resolve()
    roots = [root.resolve() for root in roots]
    if destination.exists():
        raise ValueError("Export requires a new destination; retained files are never overwritten")
    if any(destination == root or root in destination.parents for root in roots):
        raise ValueError("Export destination must be outside its input directories")
    if not destination.parent.is_dir():
        raise ValueError("Export parent directory must already exist")
    return destination


def _redact_text(value, secrets):
    for secret in secrets:
        value = value.replace(secret, "[redacted]")
    value = re.sub(r"(?i)([\"'](?:api[_-]?key|authorization|access[_-]?token|refresh[_-]?token|auth[_-]?token|password|secret|private[_-]?key|credentials|token)[\"']\s*:\s*)([\"'])(?:\\.|(?!\2).)*?(?:\2|$)", r"\1\2[redacted]\2", value)
    value = re.sub(r"(?i)(\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|auth[_-]?token|password|secret)\s*[=:]\s*[\"']?)([^\s,;\"'\}\]]+)", r"\1[redacted]", value)
    value = re.sub(r"(?i)(\bauthorization\s*[=:]\s*)(?:Bearer\s+)?[^\r\n,;\"'}]+", r"\1[redacted]", value)
    value = re.sub(r"(?i)(\bBearer\s+)[A-Za-z0-9_.~+/-]{8,}=*", r"\1[redacted]", value)
    value = re.sub(r"(https?://)[^/@\s]+:[^/@\s]+@", r"\1[redacted]@", value)
    value = re.sub(r"(http://127\.0\.0\.1:\d+)/[0-9a-f]{48}(?=/|$|[\s,\"'])", r"\1/[redacted-checkpoint-gateway]", value)
    return value


def _redact_value(value, secrets):
    if isinstance(value, dict):
        return {key: "[redacted]" if re.sub(r"[^a-z]", "", key.lower()) in _CREDENTIAL_KEYS and item is not None and isinstance(item, (str, dict, list))
                else _redact_value(item, secrets) for key, item in value.items()}
    if isinstance(value, list):
        result = []
        redact_next = False
        for item in value:
            result.append("[redacted]" if redact_next and isinstance(item, str) else _redact_value(item, secrets))
            redact_next = isinstance(item, str) and item.lower().lstrip("-").replace("-", "").replace("_", "") in _CREDENTIAL_KEYS
        return result
    return _redact_text(value, secrets) if isinstance(value, str) else value


def _redacted(raw, suffix, secrets):
    text = raw.decode("utf-8", errors="strict")
    try:
        if suffix == ".json":
            value = json.loads(text)
            redacted = _redact_value(value, secrets)
            return raw if value == redacted else _bytes(redacted)
        if suffix == ".jsonl":
            lines = []
            for line in text.splitlines(keepends=True):
                try:
                    value = json.loads(line)
                    redacted = _redact_value(value, secrets)
                    lines.append(line.encode() if value == redacted else _bytes(redacted))
                except (ValueError, TypeError):
                    lines.append(_redact_text(line, secrets).encode())
            return b"".join(lines)
    except (ValueError, TypeError):
        # Malformed retained JSON can itself be useful diagnostic evidence.
        pass
    return _redact_text(text, secrets).encode("utf-8")


def export_diagnostics(run_dir, output):
    """Archive selected evidence with original/export hashes and credential redaction."""
    root, plan = _root(run_dir)
    destination = _destination(output, [root])
    if destination.suffix.lower() != ".zip":
        raise ValueError("Diagnostics output must use the .zip extension")
    secrets = sorted({value for name, value in os.environ.items() if len(value) >= 4 and re.search(r"TOKEN|PASSWORD|SECRET|API_KEY|CREDENTIAL", name, re.I)}, key=len, reverse=True)
    selected = []
    root_files = {"plan.json", "preflight.json", "status.json", "suite-report.json", "report.md", "RUN.md"}
    cells = {cell["id"] for cell in plan["cells"]}
    total = 0
    for folder, directories, files in os.walk(root, followlinks=False):
        relative = Path(folder).relative_to(root)
        for name in [*directories, *files]:
            reject_symlinks(Path(folder) / name, root)
        directories[:] = [name for name in directories if name not in ("checkpoint", "__pycache__") and not name.startswith(".") and (relative.parts or name in cells)]
        for name in sorted(files):
            path = Path(folder) / name
            if not relative.parts and name not in root_files:
                continue
            if path.suffix.lower() not in (".json", ".jsonl", ".md", ".log") or name.startswith("."):
                continue
            raw = _read(path)
            total += len(raw)
            if total > MAX_TOTAL or len(selected) >= MAX_FILES:
                raise ValueError("Diagnostics export exceeds its bounded file or byte budget")
            exported = _redacted(raw, path.suffix.lower(), secrets)
            selected.append((path, raw, exported))
    files = [{"path": root.name + "/" + path.relative_to(root).as_posix(), "bytes": len(exported), "sha256": _hash(exported),
              "sourceBytes": len(raw), "sourceSha256": _hash(raw), "redacted": raw != exported} for path, raw, exported in selected]
    manifest = {"schemaVersion": 1, "format": "harnessary-diagnostics-v1", "createdAt": suite.stamp(), "runDirectory": root.name,
                "planIdentitySha256": suite.digest(plan), "files": files,
                "redactionPolicy": "recognized-credential-fields-and-values-v1",
                "excluded": ["checkpoint replay databases", "runtime SQLite and lock files", "binary artifacts", "environment files"],
                "reviewRequired": True, "note": "May contain prompts, answers, logs, local paths and dataset material. Review before sharing. Redacted copies do not establish original-byte verification. No upload occurred."}
    for path, raw, _ in selected:
        if _hash(_read(path)) != _hash(raw):
            raise ValueError("Retained artifact changed during export: " + path.name)
    # Exclusive creation prevents a concurrent exporter replacing a prior ZIP.
    created = False
    try:
        fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        created = True
        with os.fdopen(fd, "wb") as stream, zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for item, (_, _, raw) in zip(files, selected):
                info = zipfile.ZipInfo(item["path"], date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o600 << 16
                archive.writestr(info, raw)
            archive.writestr("manifest.json", _bytes(manifest))
    except BaseException:
        if created:
            destination.unlink(missing_ok=True)
        raise
    return {"format": manifest["format"], "output": str(destination), "files": len(files), "redactedFiles": sum(item["redacted"] for item in files),
            "sha256": _hash(_read(destination, MAX_TOTAL)), "reviewRequired": True, "uploaded": False, "note": manifest["note"]}


def _check_run(run, plan_sha, cell_id):
    if not isinstance(run, dict) or run.get("schemaVersion") != 1 or not {"stack", "benchmark", "metrics", "recordedAt", "source", "evidence"} <= set(run):
        raise ValueError("Expected normalized suite result")
    if run["evidence"].get("planSha256") != plan_sha or run["evidence"].get("cellId") != cell_id:
        raise ValueError("Contribution result does not bind its frozen cell")
    stack = copy.deepcopy(run["stack"])
    adapters = [component for component in stack.get("components", []) if component.get("id") == "harnessary-suite-adapter"]
    if len(adapters) != 1 or adapters[0].get("kind") != "harness":
        raise ValueError("Contribution is missing its suite adapter identity")
    stack["components"] = [component for component in stack["components"] if component["id"] != "harnessary-suite-adapter"]
    stack["edges"] = [edge for edge in stack["edges"] if edge.get("from") != "harnessary-suite-adapter" and edge.get("to") != "harnessary-suite-adapter"]
    suite.validate_stack(stack)
    if suite.digest(stack) != run["evidence"].get("recipeSha256"):
        raise ValueError("Contribution recipe differs from its retained evidence")
    if not isinstance(run["metrics"], list) or not 1 <= len(run["metrics"]) <= 128:
        raise ValueError("Contribution result has an invalid metric count")
    if len(_bytes(run)) > MAX_RUN:
        raise ValueError("Normalized contribution exceeds 256 KiB")
    if any(not isinstance(m, dict) or not {"id", "value", "unit", "method", "sampleSize"} <= set(m) or m["value"] is not None and (type(m["value"]) not in (int, float) or not math.isfinite(m["value"])) for m in run["metrics"]):
        raise ValueError("Contribution result has malformed metrics")


def export_submission(run_dir, output_dir, *, reprocessed_dir=None):
    """Prepare reviewed batches of at most ten records, preserving all cell outcomes."""
    root, plan = _root(run_dir)
    extra = Path(reprocessed_dir).expanduser().absolute() if reprocessed_dir else None
    if extra:
        reject_symlinks(extra)
        extra = extra.resolve()
    destination = _destination(output_dir, [root, *([extra] if extra else [])])
    report = suite.suite_status(root)
    plan_sha = suite.digest(plan)
    recovered = {}
    if extra:
        from bench_reprocess import verified_reprocessed_runs
        recovered = {item["cellId"]: item for item in verified_reprocessed_runs(extra, root)}
    rows, outcomes = [], []
    snapshots = {}
    for cell in report["cells"]:
        cell_id = cell["cellId"]
        outcome = {"cellId": cell_id, "benchmarkId": cell["benchmarkId"], "originalState": cell["state"], "exported": False}
        run = None
        if cell_id in recovered:
            run = recovered[cell_id]["run"]
            outcome.update(normalizationId=recovered[cell_id]["normalizationId"], recovered=True)
        elif cell["state"] == "complete":
            path = root / cell_id / "run.json"
            raw = _read(path, MAX_RUN)
            if _hash(raw) != cell.get("runSha256"):
                raise ValueError("Completed run bytes changed during export")
            snapshots[path] = _hash(raw)
            run = json.loads(raw)
        if run is not None:
            _check_run(run, plan_sha, cell_id)
            rows.append((cell_id, run))
            outcome["exported"] = True
        outcomes.append(outcome)
    if not rows:
        raise ValueError("No completed, eligible records to export; inspect the retained stage outcomes")
    batches, current = [], []
    for cell_id, run in rows:
        candidate = [*current, (cell_id, run)]
        if current and (len(candidate) > 10 or len(_bytes({"runs": [r for _, r in candidate]})) > MAX_BATCH):
            batches.append(current)
            current = []
        current.append((cell_id, run))
    if current:
        batches.append(current)
    pending, batch_refs = {}, []
    for ordinal, batch in enumerate(batches, 1):
        name = f"batch-{ordinal:03d}.json"
        raw = _bytes({"runs": [run for _, run in batch]})
        if len(raw) > MAX_BATCH:
            raise ValueError("Contribution batch exceeds the API size budget")
        pending[name] = raw
        batch_refs.append({"path": name, "sha256": _hash(raw), "bytes": len(raw), "cellIds": [cell_id for cell_id, _ in batch], "recordCount": len(batch)})
    for cell_id, run in rows:
        pending["records/" + cell_id + ".json"] = _bytes(run)
    manifest = {"format": "harnessary-submission-export-v1", "schemaVersion": 1, "createdAt": suite.stamp(), "planSha256": plan_sha,
                "selectedCellCount": len(plan["cells"]), "recordCount": len(rows), "batches": batch_refs, "outcomes": outcomes,
                "reviewRequired": True, "uploaded": False,
                "validation": "retained-plan-and-receipt-bindings; full public evidence verification remains part of submission review"}
    pending["submission-manifest.json"] = _bytes(manifest)
    pending["README.md"] = ("# Review your suite contribution\n\n" + str(len(rows)) + " eligible records from " + str(len(plan["cells"])) + " selected cells.\n\n"
        "Review each batch and the manifest. Original failed, blocked and interrupted outcomes remain visible; exports do not change the original run.\n\n"
        "Open https://harnessary.com/submit#sub-prepare and preview one batch at a time. The installed CLI also accepts `harnessary submit batch-001.json` for a local preview. Publication requires a separate explicit action. Nothing was uploaded.\n\n"
        "Individual records are in records/. The original raw evidence remains local. Checksums bind bytes and do not prove that a model executed.\n").encode()
    for path, sha in snapshots.items():
        if _hash(_read(path, MAX_RUN)) != sha:
            raise ValueError("Completed result changed before export commit")
    destination.mkdir(mode=0o700)
    for name, raw in pending.items():
        path = destination / name
        path.parent.mkdir(exist_ok=True, mode=0o700)
        with path.open("xb") as stream:
            stream.write(raw)
    return {**manifest, "outputDirectory": str(destination)}
