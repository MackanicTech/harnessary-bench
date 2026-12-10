"""Offline normalization of retained upstream reports, without rerunning a model.

The original run is read-only. A new directory contains linked normalization
receipts and derived results. Redacted exports are explicitly diagnostic and
never acquire an original-byte-verified contribution record.
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys

import benchmark_suite as suite
from bench_checkpoint import reject_symlinks
from suite_upstream import BENCHMARKS, SPEC, LM_EVAL_NORMALIZATION_VERSION, MAX_JSON_BYTES, parse_lm_eval

FORMAT = "harnessary-reprocess-report-v1"
NORMALIZATION_FORMAT = "harnessary-normalization-v1"
_SHA = re.compile(r"[a-f0-9]{64}\Z")


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def _sha(value, label):
    if not isinstance(value, str) or not _SHA.fullmatch(value):
        raise ValueError("Invalid " + label + " SHA-256")
    return value


def _json(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("Duplicate JSON object key")
            result[key] = value
        return result
    def invalid(value):
        raise ValueError("Non-finite JSON value: " + value)
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid)


def _relative(value):
    if not isinstance(value, str) or not value or len(value) > 1000 or "\\" in value:
        raise ValueError("Invalid relative retained artifact path")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in ("", ".", "..") for part in value.split("/")):
        raise ValueError("Invalid relative retained artifact path")
    return value


class _Inputs:
    def __init__(self, run_dir, manifest_path, allow_redacted):
        self.root = Path(run_dir).expanduser().absolute()
        reject_symlinks(self.root)
        self.root = self.root.resolve()
        if not self.root.is_dir():
            raise ValueError("Expected a retained local run directory")
        self.snapshots = {}
        self.entries = None
        self.export_root = None
        self.allow_redacted = allow_redacted
        self.redacted = False
        self.manifest = None
        if manifest_path is not None:
            path = Path(manifest_path).expanduser().absolute()
            self.manifest = self.read(path)[0]
            self.export_root = path.resolve().parent
            if self.root != self.export_root / _relative(self.manifest.get("runDirectory")):
                raise ValueError("Diagnostics manifest identifies a different run directory")
            entries = self.manifest.get("files")
            if not isinstance(entries, list) or not 1 <= len(entries) <= 20000:
                raise ValueError("Expected a bounded diagnostics manifest")
            self.entries = {}
            for item in entries:
                if not isinstance(item, dict):
                    raise ValueError("Invalid diagnostics file entry")
                name = _relative(item.get("path"))
                if name in self.entries:
                    raise ValueError("Duplicate diagnostics manifest path")
                _sha(item.get("sha256"), "export artifact")
                _sha(item.get("sourceSha256"), "original artifact")
                if type(item.get("bytes")) is not int or not 0 <= item["bytes"] <= 1024 * 1024 * 1024:
                    raise ValueError("Invalid diagnostics artifact size")
                self.entries[name] = item
        elif allow_redacted:
            raise ValueError("Redacted reprocessing requires --diagnostics-manifest")

    def read(self, path):
        path = Path(path).absolute()
        reject_symlinks(path)
        path = path.resolve()
        if not path.is_file():
            raise ValueError("Required retained artifact is missing: " + str(path))
        with path.open("rb") as stream:
            raw = stream.read(MAX_JSON_BYTES + 1)
        if len(raw) > MAX_JSON_BYTES:
            raise ValueError("Retained JSON artifact exceeds the bounded size limit")
        digest = _hash(raw)
        if path in self.snapshots and self.snapshots[path] != digest:
            raise ValueError("Retained input changed during reprocessing")
        self.snapshots[path] = digest
        original_digest = digest
        if self.entries is not None:
            try:
                relative = path.relative_to(self.export_root).as_posix()
            except ValueError:
                raise ValueError("Retained artifact is outside the diagnostics export") from None
            entry = self.entries.get(relative)
            if entry is None:
                raise ValueError("Required artifact is absent from the diagnostics manifest: " + relative)
            if entry["sha256"] != digest or entry["bytes"] != len(raw):
                raise ValueError("Diagnostics export bytes differ from their manifest: " + relative)
            original_digest = entry["sourceSha256"]
            if original_digest != digest:
                if not self.allow_redacted:
                    raise ValueError("Redacted artifacts require explicit --allow-redacted; original-byte verification is unavailable")
                self.redacted = True
        data = _json(raw)
        if not isinstance(data, dict):
            raise ValueError("Expected a retained JSON object: " + str(path))
        return data, raw, {"sha256": digest, "bytes": len(raw), "sourceSha256": original_digest,
                           "originalBytesVerified": original_digest == digest}

    def unchanged(self):
        for path, digest in self.snapshots.items():
            reject_symlinks(path)
            with path.open("rb") as stream:
                raw = stream.read(MAX_JSON_BYTES + 1)
            if len(raw) > MAX_JSON_BYTES or _hash(raw) != digest:
                raise ValueError("Retained input changed during reprocessing")


def _artifact(name, raw):
    return {"path": name, "sha256": _hash(raw), "bytes": len(raw),
            "mediaType": "application/json", "sensitivity": "private"}


def _bytes(value):
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()


def _timestamp(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,3})?Z", value):
        raise ValueError("Invalid original evaluation timestamp")
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("Invalid original evaluation timestamp") from None


def _prepare_cell(inputs, plan, cell, normalizer, recorded_at):
    cell_dir = inputs.root / cell["id"]
    receipt, receipt_raw, receipt_pin = inputs.read(cell_dir / "receipt.json")
    plan_sha = suite.digest(plan)
    if receipt.get("cellId") != cell["id"] or receipt.get("planSha256") != plan_sha:
        raise ValueError("Original receipt does not match the frozen plan/cell: " + cell["id"])
    attempt = receipt.get("attemptCount")
    if type(attempt) is not int or not 1 <= attempt <= 999999:
        raise ValueError("Original receipt has no valid retained attempt: " + cell["id"])
    if receipt.get("state") not in ("failed", "complete"):
        raise ValueError("Cell has no finished evaluation to reprocess: " + cell["id"])
    attempt_dir = cell_dir / "attempts" / str(attempt).zfill(4)
    adapter, adapter_raw, adapter_pin = inputs.read(attempt_dir / "adapter-result.json")
    if adapter.get("schemaVersion") != 1 or adapter.get("kind") != "upstream" or adapter.get("benchmarkId") != cell["benchmarkId"] or adapter.get("protocolVersion") != "1":
        raise ValueError("Original adapter identity differs from the selected cell")
    provenance = adapter.get("provenance")
    resolved = provenance.get("resolved") if isinstance(provenance, dict) else None
    if not isinstance(resolved, dict) or suite.digest(resolved) != cell.get("externalIdentitySha256"):
        raise ValueError("Original evaluator identity differs from the frozen plan")
    if resolved.get("driver") != "lm-eval" or resolved.get("frameworkVersion") != SPEC["frameworks"]["lm-eval"]["version"]:
        raise ValueError("Reprocessing supports the pinned lm-eval framework only")
    recipe = suite.cell_config(plan, cell)
    if provenance.get("apiModel") != recipe["apiModel"] or provenance.get("recipeId") != cell["recipeId"]:
        raise ValueError("Original adapter model/recipe identity differs from the plan")
    settings = adapter.get("settings")
    if not isinstance(settings, dict) or settings.get("variant", "full") != cell["settings"].get("variant", "full") or settings.get("limit") != cell["settings"].get("limit"):
        raise ValueError("Original adapter diagnostic scope differs from the plan")
    stages = adapter.get("stages")
    if not isinstance(stages, list) or not stages or not any(stage.get("name") == "evaluate" for stage in stages if isinstance(stage, dict)) or any(not isinstance(stage, dict) or stage.get("status") != "completed" or stage.get("exitCode") != 0 for stage in stages):
        raise ValueError("Evaluator did not complete successfully; reprocessing cannot create missing scores")
    if _timestamp(adapter.get("finishedAt")) < _timestamp(adapter.get("startedAt")):
        raise ValueError("Original evaluation timestamps are reversed")
    artifacts = adapter.get("artifacts")
    if not isinstance(artifacts, list) or len(artifacts) > 20000:
        raise ValueError("Original adapter has no bounded artifact inventory")
    candidates = []
    for item in artifacts:
        if not isinstance(item, dict):
            raise ValueError("Invalid original artifact reference")
        name = _relative(item.get("path"))
        _sha(item.get("sha256"), "original artifact")
        if type(item.get("bytes")) is not int or item["bytes"] < 0:
            raise ValueError("Invalid original artifact size")
        if PurePosixPath(name).name.startswith("results") and name.endswith(".json") and "/results/" in "/" + name:
            candidates.append(item)
    if len(candidates) != 1:
        raise ValueError("Expected one retained native lm-eval aggregate for " + cell["id"])
    original_artifact = candidates[0]
    report, report_raw, report_pin = inputs.read(attempt_dir / original_artifact["path"])
    if report_pin["sourceSha256"] != original_artifact["sha256"]:
        raise ValueError("Native aggregate source hash differs from the original adapter receipt")
    if report_pin["originalBytesVerified"] and report_pin["bytes"] != original_artifact["bytes"]:
        raise ValueError("Native aggregate byte size differs from the original adapter receipt")
    model_args = report.get("config", {}).get("model_args", {})
    if not isinstance(model_args, dict) or model_args.get("model") != recipe["apiModel"]:
        raise ValueError("Native aggregate model identity differs from the frozen recipe")
    if report.get("lm_eval_version") != resolved["frameworkVersion"]:
        raise ValueError("Native aggregate version differs from the original evaluator identity")
    metrics, attempts, observed = parse_lm_eval(report, resolved.get("tasks"), settings.get("variant", "full"), settings.get("limit"))
    # Execution timing remains evidence of the old attempt, never of fast import.
    timing = [copy.deepcopy(metric) for metric in adapter.get("metrics", []) if isinstance(metric, dict) and metric.get("id") == "upstream_execution_time"]
    if len(timing) != 1 or type(timing[0].get("value")) not in (int, float) or not 0 <= timing[0]["value"] <= 604800 * 256:
        raise ValueError("Original execution timing is missing or invalid")
    original = {"planSha256": plan_sha, "runnerSha256": _sha(plan.get("runnerSha256"), "original runner"),
                "catalogSha256": _sha(plan.get("catalogSha256"), "original catalog"), "cellId": cell["id"], "attempt": attempt,
                "evaluatorIdentitySha256": cell["externalIdentitySha256"], "receipt": receipt_pin, "adapter": adapter_pin,
                "aggregate": {**report_pin, "sourceBytes": original_artifact["bytes"]}}
    normalization = {"format": NORMALIZATION_FORMAT, "normalizationVersion": LM_EVAL_NORMALIZATION_VERSION,
                     "reprocessedAt": recorded_at, "phase": "normalization", "original": original, "normalizer": normalizer,
                     "originalState": receipt["state"], "originalError": adapter.get("error"), "originalReceiptRetained": True,
                     "newInferenceRequests": 0, "newEvaluatorExecutions": 0,
                     "inputMode": "redacted-export" if inputs.redacted else "original", "executionTimingsPreserved": True}
    normalization["id"] = suite.digest({"original": original, "normalizer": normalizer, "metrics": metrics,
                                        "inputMode": normalization["inputMode"]})
    derived = copy.deepcopy(adapter)
    derived.update(status="completed", metrics=metrics + timing, attempts=attempts)
    derived.pop("error", None)
    derived.pop("evidenceSummary", None)
    derived["settings"]["aggregateNormalization"] = LM_EVAL_NORMALIZATION_VERSION
    derived["provenance"]["originalArtifacts"] = copy.deepcopy(artifacts)
    if inputs.redacted:
        # These canonical hashes identify exported JSON, not unrecoverable
        # original bytes. The original byte hashes remain in the linked receipt.
        observed["exportAggregateCanonicalSha256"] = observed.pop("upstreamAggregateSha256")
        observed["exportConfigCanonicalSha256"] = observed.pop("upstreamConfigSha256")
    derived["provenance"]["observed"] = observed
    derived["provenance"]["normalization"] = normalization
    files = {"native-aggregate.json": report_raw, "source-adapter.json": adapter_raw, "source-receipt.json": receipt_raw,
             "normalization-provenance.json": _bytes(normalization)}
    derived["artifacts"] = [_artifact(name, raw) for name, raw in files.items()]
    return {"cell": cell, "adapter": derived, "normalization": normalization, "files": files}


def _publication_run(plan, item):
    """Wrap only recognized, original-byte-verified derived results."""
    if item["normalization"]["inputMode"] != "original":
        return None, "Redacted exports remain diagnostic derivatives; use the original retained files for contribution recovery."
    if plan["catalogSha256"] != suite.digest(suite.CATALOG):
        return None, "The original catalog is not recognized by this release; the derived adapter is retained for review."
    metrics = item["adapter"]["metrics"]
    if (not 1 <= len(metrics) <= 128 or len({metric.get("id") for metric in metrics}) != len(metrics)
            or any(set(metric) != {"id", "value", "unit", "method", "sampleSize"}
                   or any(not isinstance(metric.get(key), str) or not metric[key].strip() or len(metric[key]) > 500 for key in ("id", "unit", "method"))
                   or not (metric.get("sampleSize") is None or type(metric["sampleSize"]) is int and 1 <= metric["sampleSize"] <= 2147483647)
                   for metric in metrics)):
        return None, "Derived metrics exceed the public observation contract; complete normalized metrics remain local."
    run = suite.normalized_run(plan, item["cell"], item["adapter"])
    normalization = item["normalization"]
    run["evidence"]["normalization"] = {"format": NORMALIZATION_FORMAT, "id": normalization["id"],
                                         "normalizationVersion": LM_EVAL_NORMALIZATION_VERSION,
                                         "originalPlanSha256": normalization["original"]["planSha256"],
                                         "originalRunnerSha256": normalization["original"]["runnerSha256"],
                                         "normalizerRunnerSha256": normalization["normalizer"]["runnerSha256"],
                                         "originalAggregateSha256": normalization["original"]["aggregate"]["sourceSha256"],
                                         "provenanceSha256": _hash(item["files"]["normalization-provenance.json"]),
                                         "inputMode": "original", "newInferenceRequests": 0, "newEvaluatorExecutions": 0}
    run["source"]["reference"] = ("Harnessary retained evaluation; executed source " + plan["runnerSha256"]
                                    + "; artifact normalizer " + normalization["normalizer"]["runnerSha256"]
                                    + "; normalization " + normalization["id"])
    if len(suite.canonical(run)) > 256 * 1024 or len(run["metrics"]) > 128:
        return None, "Derived contribution exceeds the bounded public record; complete normalized metrics remain local."
    return run, None


def verified_reprocessed_runs(reprocessed_dir, original_run_dir):
    """Read eligible derived records, bound to unchanged original artifacts.

    Exporters must use this verifier instead of trusting publicationEligible in
    an editable summary. Native parsing is repeated locally; no inference,
    evaluator process, package probe or supervisor is started.
    """
    derived_inputs = _Inputs(reprocessed_dir, None, False)
    original_inputs = _Inputs(original_run_dir, None, False)
    report = derived_inputs.read(derived_inputs.root / "reprocess-report.json")[0]
    if report.get("format") != FORMAT or report.get("scope") != "retained-artifact-reprocessing":
        raise ValueError("Only original-byte-verified reprocessing can supply contribution records; redacted diagnostic derivatives are ineligible")
    plan = original_inputs.read(original_inputs.root / "plan.json")[0]
    suite.check_plan(plan, current=False)
    if suite.digest(plan) != report.get("originalPlanSha256"):
        raise ValueError("Reprocessed results belong to a different original plan")
    cells = report.get("cells")
    if not isinstance(cells, list) or not 1 <= len(cells) <= 256:
        raise ValueError("Expected bounded reprocessing cells")
    by_id = {cell["id"]: cell for cell in plan["cells"]}
    seen, verified = set(), []
    eligible = 0
    for row in cells:
        if not isinstance(row, dict) or not isinstance(row.get("cellId"), str) or row["cellId"] not in by_id or row["cellId"] in seen:
            raise ValueError("Unknown or duplicate reprocessed cell")
        cell_id = row["cellId"]
        seen.add(cell_id)
        if row.get("benchmarkId") != by_id[cell_id]["benchmarkId"] or row.get("state") != "reprocessed" or type(row.get("publicationEligible")) is not bool:
            raise ValueError("Reprocessed cell identity or eligibility is invalid")
        if not row["publicationEligible"]:
            if row.get("runPath") is not None or row.get("runSha256") is not None:
                raise ValueError("Ineligible reprocessing advertises a contribution record")
            continue
        eligible += 1
        for field, filename in (("runPath", "run.json"), ("adapterResultPath", "adapter-result.json"), ("normalizationPath", "normalization.json")):
            if row.get(field) != cell_id + "/" + filename:
                raise ValueError("Reprocessed artifact path differs from its cell identity")
        folder = derived_inputs.root / cell_id
        normalization, norm_raw, _ = derived_inputs.read(folder / "normalization.json")
        adapter, adapter_raw, _ = derived_inputs.read(folder / "adapter-result.json")
        run, run_raw, _ = derived_inputs.read(folder / "run.json")
        for field, raw in (("normalizationSha256", norm_raw), ("adapterResultSha256", adapter_raw), ("runSha256", run_raw)):
            if _sha(row.get(field), "derived artifact") != _hash(raw):
                raise ValueError("Derived artifact bytes differ from the reprocessing report")
        if normalization.get("format") != NORMALIZATION_FORMAT or normalization.get("normalizationVersion") != LM_EVAL_NORMALIZATION_VERSION or normalization.get("inputMode") != "original":
            raise ValueError("Unsupported or redacted normalization receipt")
        normalizer = normalization.get("normalizer")
        if not isinstance(normalizer, dict) or normalizer.get("version") != LM_EVAL_NORMALIZATION_VERSION or normalizer != report.get("normalizer"):
            raise ValueError("Normalizer identity differs across derived receipts")
        _sha(normalizer.get("runnerSha256"), "normalizer runner")
        _timestamp(normalization.get("reprocessedAt"))
        expected = _prepare_cell(original_inputs, plan, by_id[cell_id], normalizer, normalization["reprocessedAt"])
        expected_run, issue = _publication_run(plan, expected)
        if expected_run is None:
            raise ValueError("Reprocessed contribution is ineligible: " + issue)
        if suite.canonical(adapter) != suite.canonical(expected["adapter"]) or suite.canonical(run) != suite.canonical(expected_run):
            raise ValueError("Derived metrics or envelope differ from the unchanged original native report")
        for filename, expected_raw in expected["files"].items():
            actual_raw = derived_inputs.read(folder / filename)[1]
            if actual_raw != expected_raw:
                raise ValueError("Copied source/provenance bytes differ from the original evaluation")
        expected_receipt = {**expected["normalization"], "provenanceSha256": _hash(expected["files"]["normalization-provenance.json"]),
                            "derived": {"adapterSha256": _hash(adapter_raw), "adapterBytes": len(adapter_raw),
                                        "runSha256": _hash(run_raw), "runBytes": len(run_raw)}}
        if suite.canonical(normalization) != suite.canonical(expected_receipt) or row.get("normalizationId") != normalization["id"] or suite.canonical(row.get("metrics")) != suite.canonical(adapter["metrics"]):
            raise ValueError("Normalization output pins or summary metrics differ")
        verified.append({"cellId": cell_id, "benchmarkId": row["benchmarkId"], "run": run,
                         "runSha256": _hash(run_raw), "normalizationId": normalization["id"]})
    counts = report.get("counts")
    if not isinstance(counts, dict) or counts.get("reprocessed") != len(cells) or counts.get("publicationEligible") != eligible:
        raise ValueError("Reprocessing summary counts differ from its records")
    original_inputs.unchanged()
    derived_inputs.unchanged()
    return verified


def reprocess_run(run_dir, output_dir, *, cell_ids=None, diagnostics_manifest=None, allow_redacted=False):
    """Reimport finished native aggregates into a new, reviewable directory.

    This function never calls preflight, a model endpoint, an evaluator, resume,
    or the supervisor. It does not change the original run's terminal state.
    """
    inputs = _Inputs(run_dir, diagnostics_manifest, allow_redacted)
    destination = Path(output_dir).expanduser().absolute()
    reject_symlinks(destination)
    destination = destination.resolve()
    boundary = inputs.export_root or inputs.root
    if destination == boundary or boundary in destination.parents:
        raise ValueError("Reprocessing output must be outside the original run/export")
    if destination.exists():
        raise ValueError("Reprocessing requires a new output directory; original and prior derived results are immutable")
    plan, _, _ = inputs.read(inputs.root / "plan.json")
    suite.check_plan(plan, current=False)
    if inputs.manifest is not None and inputs.manifest.get("planIdentitySha256") != suite.digest(plan):
        raise ValueError("Diagnostics plan identity differs from the original frozen plan")
    status = None
    if (inputs.root / "status.json").is_file():
        status = inputs.read(inputs.root / "status.json")[0]
        if status.get("state") in ("running", "paused", "ready"):
            raise ValueError("Stop and save the active run before artifact reprocessing")
        if status.get("planSha256") != suite.digest(plan):
            raise ValueError("Original status differs from the frozen plan")
    if cell_ids is not None and (not isinstance(cell_ids, (list, tuple)) or not cell_ids or len(set(cell_ids)) != len(cell_ids)):
        raise ValueError("Choose unique retained cell IDs")
    by_id = {cell["id"]: cell for cell in plan["cells"]}
    if cell_ids is not None and any(cell_id not in by_id for cell_id in cell_ids):
        raise ValueError("A selected cell is absent from the original frozen plan")
    selected = []
    for cell in plan["cells"]:
        supported = BENCHMARKS.get(cell["benchmarkId"], {}).get("driver") == "lm-eval"
        if cell_ids is not None:
            if cell["id"] not in cell_ids:
                continue
            if not supported:
                raise ValueError("Selected cell does not use a supported lm-eval aggregate: " + cell["id"])
        else:
            if not supported or not (inputs.root / cell["id"] / "receipt.json").is_file():
                continue
            receipt = inputs.read(inputs.root / cell["id"] / "receipt.json")[0]
            if receipt.get("state") != "failed":
                continue
        selected.append(cell)
    if not selected:
        raise ValueError("No retained failed lm-eval cells are available; select a finished cell explicitly if needed")
    normalizer = {"name": "Harnessary artifact reprocessor", "version": LM_EVAL_NORMALIZATION_VERSION,
                  "runnerSha256": suite.runner_digest(), "pythonVersion": sys.version.split()[0]}
    recorded_at = dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    prepared = [_prepare_cell(inputs, plan, cell, normalizer, recorded_at) for cell in selected]
    # Any redacted input makes the entire operation a diagnostic derivative,
    # including earlier cells prepared before the first redacted file was read.
    if inputs.redacted:
        prepared = [_prepare_cell(inputs, plan, cell, normalizer, recorded_at) for cell in selected]
    cells = []
    for item in prepared:
        run, issue = _publication_run(plan, item)
        item["run"] = run
        adapter_raw = _bytes(item["adapter"])
        run_raw = _bytes(run) if run is not None else None
        final_receipt = {**item["normalization"], "provenanceSha256": _hash(item["files"]["normalization-provenance.json"]),
                         "derived": {"adapterSha256": _hash(adapter_raw), "adapterBytes": len(adapter_raw),
                                     "runSha256": _hash(run_raw) if run_raw is not None else None,
                                     "runBytes": len(run_raw) if run_raw is not None else None}}
        item["files"]["normalization.json"] = _bytes(final_receipt)
        item["files"]["adapter-result.json"] = adapter_raw
        if run_raw is not None:
            item["files"]["run.json"] = run_raw
        cells.append({"cellId": item["cell"]["id"], "benchmarkId": item["cell"]["benchmarkId"],
                      "state": "reprocessed", "phase": "normalization", "originalState": item["normalization"]["originalState"],
                      "publicationEligible": run is not None, "issue": issue, "normalizationId": item["normalization"]["id"],
                      "metrics": item["adapter"]["metrics"], "adapterResultPath": item["cell"]["id"] + "/adapter-result.json",
                      "adapterResultSha256": _hash(adapter_raw), "normalizationSha256": _hash(item["files"]["normalization.json"]),
                      "normalizationPath": item["cell"]["id"] + "/normalization.json",
                      "runSha256": _hash(run_raw) if run_raw is not None else None,
                      "runPath": item["cell"]["id"] + "/run.json" if run is not None else None})
    summary = {"format": FORMAT, "schemaVersion": 1, "state": "reprocessed", "phase": "normalization",
               "scope": "redacted-diagnostic-derivative" if inputs.redacted else "retained-artifact-reprocessing",
               "recordedAt": recorded_at, "originalRunState": status.get("state") if status else None,
               "originalPlanSha256": suite.digest(plan), "originalPlannedCellCount": len(plan["cells"]),
               "normalizer": normalizer, "originalRunUnchanged": True, "newInferenceRequests": 0, "newEvaluatorExecutions": 0,
               "counts": {"reprocessed": len(cells), "publicationEligible": sum(cell["publicationEligible"] for cell in cells)},
               "cells": cells, "note": "Derived normalization only. Original execution, failed attempts, times and receipts are retained. No upload occurred."}
    inputs.unchanged()
    destination.mkdir(parents=True, mode=0o700)
    for item in prepared:
        folder = destination / item["cell"]["id"]
        folder.mkdir(mode=0o700)
        for name, raw in item["files"].items():
            fd = os.open(folder / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(raw)
    fd = os.open(destination / "reprocess-report.json", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(_bytes(summary))
    rows = ["# Retained result reprocessing", "", summary["note"], "",
            "| Cell | Original outcome | Derived result | Contribution record |", "| --- | --- | --- | --- |"]
    rows += ["| " + cell["cellId"] + " | " + cell["originalState"] + " | Reprocessed | " + ("Available for review" if cell["publicationEligible"] else "Diagnostic only") + " |" for cell in cells]
    fd = os.open(destination / "report.md", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write("\n".join(rows) + "\n")
    return summary
