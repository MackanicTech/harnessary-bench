"""Frozen benchmark suite plans, bounded execution, receipts and local estimates.

The web catalog and this runner use the same registry. No model is installed,
no engine configuration is changed, and no result is uploaded by these commands.
"""
import argparse
import copy
import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import statistics
import subprocess
import sys
import time
import zipfile

from chat_smoke import endpoint_url
from resource_paths import REGISTRY_DIR, RUNNER_DIR, registry_text
from suite_json import canonical_bytes
from suite_estimates import estimate_cell

CATALOG = json.loads(registry_text("benchmark-suite-v1.json"))
INDEX = {b["id"]: b for b in CATALOG["benchmarks"]}
FORMAT = "harnessary-suite-plan-v1"
TERMINAL = ("complete", "failed", "timed-out", "cancelled", "blocked", "interrupted")


def canonical(value):
    return canonical_bytes(value)


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def read_json(path, limit=4*1024*1024):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected a regular JSON file: " + path.name)
    with path.open("rb") as stream:
        raw = stream.read(limit+1)
    if len(raw) > limit:
        raise ValueError("JSON exceeds size limit: " + path.name)
    return json.loads(raw)


def write_json(path, value, replace=False):
    path = Path(path)
    if path.is_symlink() or (path.exists() and not replace):
        raise ValueError("Refusing to overwrite " + path.name)
    raw = canonical(value) + b"\n"
    secret = os.environ.get("HARNESSARY_MODEL_API_KEY", "")
    if secret and secret.encode() in raw:
        raise ValueError("Credential echo detected; refusing to save")
    temp = path.with_name(path.name + ".tmp")
    with temp.open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)


def number(value, low, high, name, integer=False):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high or (integer and type(value) is not int):
        raise ValueError("Invalid " + name)
    return value


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", value):
        raise ValueError("Use a 1–64 character alphanumeric identifier")
    return value


def text(value, label):
    if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 or 0xd800 <= ord(c) <= 0xdfff for c in value) or len(value.encode("utf-16-le")) // 2 > 500:
        raise ValueError("Invalid " + label)
    return value


def safe_settings(value, depth=0):
    if depth > 12:
        raise ValueError("Settings nesting exceeds limit")
    if isinstance(value, dict):
        for k, v in value.items():
            if not isinstance(k, str) or len(k) > 100 or re.sub(r"[^a-z]", "", k.lower()) in ("apikey", "authorization", "password", "secret", "accesstoken", "refreshtoken", "privatekey", "credentials"):
                raise ValueError("Keep credentials in the environment, outside plans and recipes")
            safe_settings(v, depth+1)
    elif isinstance(value, list):
        if len(value) > 4096:
            raise ValueError("Settings list exceeds limit")
        for v in value:
            safe_settings(v, depth+1)
    elif value is not None and type(value) not in (str, bool, int, float):
        raise ValueError("Settings must be JSON")
    elif isinstance(value, str) and ("\x00" in value or len(value) > 32000):
        raise ValueError("Invalid settings string")
    elif type(value) in (int, float) and not math.isfinite(value):
        raise ValueError("Nonfinite setting")


def validate_stack(stack):
    if not isinstance(stack, dict) or set(stack) != {"name", "execution", "hosts", "components", "edges"}:
        raise ValueError("Expected complete stack manifest")
    text(stack["name"], "stack name")
    if stack["execution"] not in ("fully-local", "local-inference", "self-hosted-remote", "hosted-open-weight", "proprietary-api", "proprietary-agent", "hybrid", "undisclosed"):
        raise ValueError("Invalid execution placement")
    hosts, components, edges = stack["hosts"], stack["components"], stack["edges"]
    if not isinstance(hosts, list) or len(hosts)>64 or not isinstance(components, list) or not 1<=len(components)<=255 or not isinstance(edges, list) or len(edges)>1023:
        raise ValueError("Invalid stack graph size")
    if stack["execution"]=="fully-local" and not hosts:
        raise ValueError("Fully local requires declared inference hardware")
    host_ids=set()
    for host in hosts:
        if not isinstance(host, dict) or set(host)!={"id","os","cpu","ramMiB","gpus"}:
            raise ValueError("Invalid host inventory")
        hid=text(host["id"], "host ID")
        if hid in host_ids:raise ValueError("Duplicate host ID")
        host_ids.add(hid);text(host["os"], "host OS")
        if host["cpu"] is not None:text(host["cpu"], "CPU")
        if host["ramMiB"] is not None:number(host["ramMiB"],1,2147483647,"RAM",True)
        if not isinstance(host["gpus"],list) or len(host["gpus"])>64:raise ValueError("Invalid GPU inventory")
        for gpu in host["gpus"]:
            if not isinstance(gpu,dict) or set(gpu)!={"name","vramMiB","count"}:raise ValueError("Invalid GPU group")
            text(gpu["name"],"GPU")
            number(gpu["count"],1,256,"GPU count",True)
            if gpu["vramMiB"] is not None:number(gpu["vramMiB"],1,2147483647,"VRAM",True)
    component_ids=set()
    for component in components:
        if not isinstance(component,dict) or set(component)!={"id","kind","name","version","hostId","config"}:
            raise ValueError("Invalid stack component")
        cid=text(component["id"],"component ID")
        if cid in component_ids or cid=="harnessary-suite-adapter":raise ValueError("Duplicate or reserved component ID")
        component_ids.add(cid);text(component["name"],"component name")
        if component["version"] is not None:text(component["version"],"component version")
        if component["kind"] not in ("model","quantization","lora","engine","harness","tool","plugin","mcp","memory","router","environment","other"):raise ValueError("Invalid component kind")
        if component["hostId"] is not None and component["hostId"] not in host_ids:raise ValueError("Unknown component host")
        if not isinstance(component["config"],dict):raise ValueError("Component config must be an object")
    for edge in edges:
        if not isinstance(edge,dict) or set(edge)!={"from","to","relation"} or edge["from"] not in component_ids or edge["to"] not in component_ids:
            raise ValueError("Invalid graph relationship")
        text(edge["relation"],"relationship")
    safe_settings(stack)
    if len(canonical(stack))>192*1024:raise ValueError("Stack manifest exceeds suite record budget")
    return stack


def runner_digest():
    archive = Path(sys.argv[0])
    if archive.is_file() and zipfile.is_zipfile(archive):
        from portable_kit import archive_identity
        return archive_identity()["sourceSetId"]
    rows = []
    for folder, prefix, pattern in ((RUNNER_DIR, "runner", "*.py"), (REGISTRY_DIR, "registry", "*.json")):
        for path in sorted(folder.glob(pattern)):
            rows.append([prefix+"/"+path.name, hashlib.sha256(path.read_bytes()).hexdigest()])
    return digest(rows)


def select(selection):
    if not isinstance(selection, dict) or set(selection)-{"all", "benchmarkIds", "preset"}:
        raise ValueError("Invalid selection")
    if selection.get("all") is True:
        return list(INDEX)
    if "benchmarkIds" in selection:
        ids = selection["benchmarkIds"]
        if not isinstance(ids, list) or any(not isinstance(k, str) or k not in INDEX for k in ids):
            raise ValueError("Select registered benchmark IDs")
        return list(dict.fromkeys(ids))
    preset = next((p for p in CATALOG["presets"] if p["id"] == selection.get("preset", "recommended")), None)
    if preset is None:
        raise ValueError("Unknown preset")
    return preset["benchmarkIds"][:]


def estimate(ids, rates=None, repeats=1, recipes=1, setup=0):
    rates = rates or CATALOG["defaults"]
    p = number(rates.get("prefillTps", 1000), .001, 1e9, "prefill rate")
    d = number(rates.get("decodeTps", 50), .001, 1e9, "decode rate")
    number(repeats, 1, 5, "repeats", True)
    number(recipes, 1, 16, "recipes", True)
    number(setup, 0, 604800, "setup duration")
    prefill = decode = other = calls = 0
    unknown = []
    for bid in ids:
        b = INDEX[bid]
        e = b["estimate"]
        if e.get("unknownEstimate") or b["executionMode"] in ("likelihood", "scoring"):
            unknown.append(bid)
            continue
        n = e["requests"] * e.get("expectedCalls", 1) * repeats * recipes
        prefill += n * e["inputTokens"] / p
        decode += n * e["outputTokens"] / d
        other += n * (e["otherSeconds"] + (0 if rates.get("prefillIncludesOverhead") else e.get("requestOverheadSeconds", 0))) + e["setupSeconds"] * recipes
        if "fixedSeconds" in e:
            other += (e["fixedSeconds"] + e["otherSeconds"]) * repeats * recipes
        calls += n
    setup = setup*recipes if ids else 0
    total = prefill + decode + other + setup
    return {"totalSeconds": total, "lowerSeconds": total*.6, "upperSeconds": total*1.8,
            "prefillSeconds": prefill, "decodeSeconds": decode, "otherSeconds": other,
            "setupSeconds": setup, "calls": calls, "unknownIds": unknown,
            "source": rates.get("source", "default"),
            "assumptionLabel": "Rough planning range, not a statistical confidence interval. Serial scheduling; expected lengths are assumptions. Unconfigured upstream work is excluded."}


def compile_plan(config_path):
    path = Path(config_path).resolve()
    config = read_json(path)
    allowed = {"schemaVersion", "selection", "repeats", "rates", "recipes", "settings", "estimates", "cellTimeoutSeconds", "setupSeconds"}
    if not isinstance(config, dict) or set(config)-allowed or config.get("schemaVersion") != 1:
        raise ValueError("Expected suite config schemaVersion 1")
    safe_settings(config)
    ids = select(config.get("selection", {}))
    if not ids:
        raise ValueError("Select at least one benchmark")
    repeats = number(config.get("repeats", 1), 1, 5, "repeats", True)
    timeout = number(config.get("cellTimeoutSeconds", 1800), 5, 604800, "cell deadline", True)
    raw_recipes = config.get("recipes")
    if not isinstance(raw_recipes, list) or not 1 <= len(raw_recipes) <= 16:
        raise ValueError("Declare 1–16 recipes")
    settings = config.get("settings", {})
    if not isinstance(settings, dict) or set(settings)-set(INDEX):
        raise ValueError("Settings must be keyed by registered benchmark ID")
    overrides = config.get("estimates", {})
    if not isinstance(overrides, dict) or set(overrides)-set(INDEX):
        raise ValueError("Estimate assumptions must be keyed by registered benchmark ID")
    setup_seconds = number(config.get("setupSeconds", 0), 0, 604800, "setup duration")
    recipes = []
    for raw in raw_recipes:
        if not isinstance(raw, dict) or set(raw)-{"id", "stack", "modelComponent", "apiModel", "endpoint", "settings", "label"}:
            raise ValueError("Invalid recipe")
        key = identifier(raw.get("id"))
        stack = copy.deepcopy(raw.get("stack"))
        if isinstance(stack, str):
            stack = read_json(path.parent/stack, 256*1024)
        validate_stack(stack)
        component = text(raw.get("modelComponent", "model"), "model component")
        model = text(raw.get("apiModel"), "API model")
        matches = [c for c in stack["components"] if c.get("id") == component and c.get("kind") == "model"]
        if len(matches) != 1 or not isinstance(matches[0].get("config"), dict) or matches[0]["config"].get("apiModel", model) != model:
            raise ValueError("Recipe model must match stack component and API model")
        endpoint = text(raw.get("endpoint"), "endpoint")
        endpoint_url(endpoint)
        recipe_settings = raw.get("settings", {})
        if not isinstance(recipe_settings, dict):
            raise ValueError("Recipe settings must be an object")
        recipes.append({"id": key, "label": text(raw.get("label", stack.get("name", key)), "recipe label"),
                        "stack": stack, "modelComponent": component, "apiModel": model,
                        "endpoint": endpoint, "settings": recipe_settings})
    if len({r["id"].lower() for r in recipes}) != len(recipes):
        raise ValueError("Recipe identifiers must be unique")
    if len(ids)*len(recipes)*repeats > 256:
        raise ValueError("Suite exceeds 256 cells; split the experiment into explicit plans")
    rates = config.get("rates", {"prefillTps": 1000, "decodeTps": 50, "source": "default"})
    if not isinstance(rates, dict) or rates.get("source", "default") not in ("default", "manual", "calibration", "exact", "similar"):
        raise ValueError("Invalid estimate rate provenance")
    cells = []
    readiness_cache = {}
    # Rotate recipes each repeat, retaining one fixed canonical workload order.
    for cycle in range(repeats):
        for bid in ids:
            for recipe in recipes[cycle % len(recipes):]+recipes[:cycle % len(recipes)]:
                merged = {**INDEX[bid]["settings"], **recipe["settings"], **settings.get(bid, {})}
                resolved_config={**recipe,"recipeId":recipe["id"],"settings":merged}
                cache_key=digest([bid,resolved_config])
                if cache_key not in readiness_cache:
                    if INDEX[bid]["runner"]=="upstream":
                        from suite_upstream import preflight
                        readiness_cache[cache_key]=preflight(bid,resolved_config)
                    else:
                        validate_native_config(bid,resolved_config)
                        readiness_cache[cache_key]={"ready":True,"requirements":INDEX[bid]["requirements"],"issues":[]}
                ready=readiness_cache[cache_key]
                if ready.get("ready") and INDEX[bid]["runner"]=="upstream":
                    task_hash=ready.get("resolved",{}).get("taskDefinitionsSha256")
                    if task_hash:merged["taskDefinitionsSha256"]=task_hash
                effective_timeout=timeout
                if INDEX[bid]["runner"]=="upstream" and "cellTimeoutSeconds" not in config:
                    effective_timeout=min(604800,number(merged.get("timeoutSeconds",3600),1,604800,"upstream duration",True)+15)
                cells.append({"id": str(len(cells)+1).zfill(3)+"-"+recipe["id"]+"-"+bid+"-r"+str(cycle+1),
                              "recipeId": recipe["id"], "benchmarkId": bid, "repeat": cycle+1,
                              "settings": merged, "requirements": INDEX[bid]["requirements"],
                              "timeoutSeconds":effective_timeout,
                              "estimate":estimate_cell(bid,resolved_config,rates,overrides.get(bid)),
                              "preflight":{"ready":bool(ready.get("ready")),"requirements":ready.get("requirements",[]),"issues":ready.get("issues",[])},
                              "externalIdentitySha256":digest(ready["resolved"]) if ready.get("ready") and "resolved" in ready else None})
    return {"schemaVersion": 1, "format": FORMAT, "catalogVersion": CATALOG["version"],
            "catalogSha256": digest(CATALOG), "runnerSha256": runner_digest(),
            "pythonVersion": sys.version.split()[0], "createdAt": stamp(), "selection": ids,
            "recipes": recipes, "repeats": repeats, "cellTimeoutSeconds": timeout, "rates": rates,
            "estimate": aggregate_estimates(cells,rates,setup_seconds*len(recipes)),
            "cells": cells}


def aggregate_estimates(cells, rates, setup_seconds=0):
    estimates = [cell["estimate"] for cell in cells]
    unknown = sorted({cell["benchmarkId"] for cell in cells if not cell["estimate"]["complete"]})
    known = sum(e["knownSeconds"] for e in estimates) + setup_seconds
    limited = [cell["id"] for cell in cells if cell["estimate"]["knownSeconds"] > cell["timeoutSeconds"]]
    return {"totalSeconds": None if unknown else known, "knownSeconds": known,
            "lowerSeconds": sum(e["lowerSeconds"] for e in estimates) + setup_seconds,
            "upperSeconds": None if unknown else sum(e["upperSeconds"] for e in estimates) + setup_seconds,
            "prefillSeconds": sum(e["prefillSeconds"] or 0 for e in estimates),
            "decodeSeconds": sum(e["decodeSeconds"] or 0 for e in estimates),
            "otherSeconds": sum(e["otherSeconds"] or 0 for e in estimates),
            "setupSeconds": sum(e["setupSeconds"] or 0 for e in estimates) + setup_seconds,
            "calls": None if any(e["calls"] is None for e in estimates) else sum(e["calls"] for e in estimates),
            "unknownIds": unknown, "complete": not unknown, "source": rates.get("source", "default"),
            "deadlineLimitedCells": limited,
            "maximumScheduledSeconds": sum(cell["timeoutSeconds"] for cell in cells),
            "warnings": (["Some estimated work exceeds its stop limit; those cells may time out. Stop limits do not estimate successful completion."] if limited else []),
            "assumptionLabel": "Estimates follow each frozen cell's actual settings. Expected token lengths are assumptions. Serial scheduling; no division by concurrency. Unknown stages are excluded from knownSeconds; the range is a rough scenario, not a confidence interval."}


def check_plan(plan, current=True):
    if not isinstance(plan, dict) or plan.get("format") != FORMAT or plan.get("schemaVersion") != 1:
        raise ValueError("Expected a frozen suite plan")
    if current and plan.get("catalogSha256") != digest(CATALOG):
        raise ValueError("Catalog changed; compile a new plan with this release")
    if current and (plan.get("runnerSha256") != runner_digest() or plan.get("pythonVersion") != sys.version.split()[0]):
        raise ValueError("Runner or Python changed; use the original release or compile a new plan")
    number(plan.get("cellTimeoutSeconds"),5,604800,"cell deadline",True)
    repeats=number(plan.get("repeats"),1,5,"repeats",True)
    selection=select({"benchmarkIds":plan.get("selection")}) if current else plan.get("selection")
    if not isinstance(selection,list) or len(selection)>256 or any(not isinstance(b,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}",b) for b in selection) or len(set(selection))!=len(selection):
        raise ValueError("Invalid frozen benchmark selection")
    recipes=plan.get("recipes")
    if not selection or not isinstance(recipes,list) or not 1<=len(recipes)<=16:
        raise ValueError("Invalid plan selection or recipes")
    recipe_ids=[]
    for recipe in recipes:
        if not isinstance(recipe,dict):raise ValueError("Invalid frozen recipe")
        recipe_ids.append(identifier(recipe.get("id")))
        validate_stack(recipe.get("stack"))
        endpoint_url(text(recipe.get("endpoint"),"endpoint"))
        model_id=text(recipe.get("modelComponent"),"model component")
        api_model=text(recipe.get("apiModel"),"API model")
        models=[c for c in recipe["stack"]["components"] if c["kind"]=="model" and c["id"]==model_id]
        if len(models)!=1 or models[0]["config"].get("apiModel",api_model)!=api_model:raise ValueError("Frozen recipe model mismatch")
    if len(set(r.lower() for r in recipe_ids))!=len(recipe_ids):raise ValueError("Duplicate frozen recipe IDs")
    cells = plan.get("cells")
    if not isinstance(cells, list) or not 1 <= len(cells) <= 256:
        raise ValueError("Invalid plan cells")
    if len(cells)!=len(selection)*len(recipes)*repeats:raise ValueError("Frozen plan has missing or extra cells")
    ids = set()
    assignments=set()
    for cell in cells:
        if not isinstance(cell, dict) or not re.fullmatch(r"[A-Za-z0-9_-]{1,180}", str(cell.get("id"))) or cell["id"] in ids or current and cell.get("benchmarkId") not in INDEX:
            raise ValueError("Invalid cell identity")
        ids.add(cell["id"])
        assignment=(cell.get("recipeId"),cell.get("benchmarkId"),cell.get("repeat"))
        if assignment in assignments or assignment[0] not in recipe_ids or assignment[1] not in selection or type(assignment[2]) is not int or not 1<=assignment[2]<=repeats or not isinstance(cell.get("settings"),dict):
            raise ValueError("Invalid or duplicated cell assignment")
        assignments.add(assignment)
        safe_settings(cell["settings"])
        if "timeoutSeconds" in cell:number(cell["timeoutSeconds"],5,604800,"cell execution deadline",True)
    return plan


def cell_config(plan, cell):
    recipe = next(r for r in plan["recipes"] if r["id"] == cell["recipeId"])
    return {**copy.deepcopy(recipe), "recipeId": recipe["id"], "settings": cell["settings"]}


def validate_native_config(benchmark_id, config):
    if INDEX[benchmark_id]["runner"]=="workload":
        from suite_workloads import plan_workload
        plan_workload(benchmark_id,config)
    elif INDEX[benchmark_id]["runner"]=="performance":
        from suite_workloads import validate_config
        from suite_performance import profile_settings,build_cells
        _,_,settings=validate_config(config)
        build_cells(benchmark_id,profile_settings(benchmark_id,settings))


def preflight_cell(plan, cell):
    if INDEX[cell["benchmarkId"]]["runner"] == "upstream":
        from suite_upstream import preflight
        frozen=cell.get("preflight",{})
        if not frozen.get("ready") or not cell.get("externalIdentitySha256"):
            return {"ready":False,"requirements":cell["requirements"],"issues":frozen.get("issues",[])+["This frozen plan has unresolved upstream prerequisites. Prepare them and compile a new plan."]}
        observed=preflight(cell["benchmarkId"], cell_config(plan, cell))
        if observed.get("ready") and digest(observed.get("resolved",{}))!=cell["externalIdentitySha256"]:
            return {"ready":False,"requirements":cell["requirements"],"issues":["Installed upstream identities changed after planning. Compile a new plan with the reviewed environment."]}
        return observed
    validate_native_config(cell["benchmarkId"],cell_config(plan,cell))
    return {"ready": True, "requirements": cell["requirements"], "issues": []}


def normalized_run(plan, cell, result):
    if not isinstance(result, dict) or result.get("benchmarkId") != cell["benchmarkId"] or result.get("schemaVersion") != 1 or result.get("kind") != INDEX[cell["benchmarkId"]]["runner"] or not isinstance(result.get("metrics"), list) or not result["metrics"]:
        raise ValueError("Adapter returned an invalid result")
    config = cell_config(plan, cell)
    stack = copy.deepcopy(config["stack"])
    reserved = "harnessary-suite-adapter"
    if any(c["id"] == reserved for c in stack["components"]):
        raise ValueError("Reserved suite adapter component already exists")
    provenance=result.get("provenance", {})
    resolved=provenance.get("resolved", {})
    stack["components"].append({"id": reserved, "kind": "harness", "name": "Harnessary benchmark suite",
                               "version": CATALOG["version"], "hostId": None,
                               "config": {"requestSettings": result.get("settings", {}).get("appliedRequestSettings", {}),
                                          "driver": result.get("settings", {}).get("driver", result["kind"]),
                                          "configuredAgent": provenance.get("configuredAgent"),
                                          "modelHandler": resolved.get("modelHandler")}})
    stack["edges"].append({"from": reserved, "to": config["modelComponent"], "relation": "invokes"})
    # Execution identities are evidence, not protocol grouping keys. Settings,
    # scorer, source and task-set revisions remain in the benchmark constraints.
    benchmark = INDEX[cell["benchmarkId"]]
    constraints = {"adapter": "benchmark-suite-v1", "catalogSha256": plan["catalogSha256"],
                   "runnerSha256": plan["runnerSha256"], "settings": result.get("settings", cell["settings"]),
                   "executionMode": benchmark["executionMode"], "scope": "upstream-adapter" if result["kind"] == "upstream" else "public-diagnostic"}
    # The complete adapter report stays local. Operational argv, interpreter,
    # checkout/output paths and provider configuration are not publication data.
    public_fields = ("schemaVersion", "kind", "benchmarkId", "protocolVersion", "startedAt", "finishedAt",
                     "settings", "metrics", "attempts", "attemptTable", "artifacts", "status", "cellResults", "evidenceSummary")
    retained = {key: copy.deepcopy(result[key]) for key in public_fields if key in result}
    evidence = {"format": "benchmark-suite-v1", "planSha256": digest(plan), "recipeSha256": digest(config["stack"]),
                "cellId": cell["id"], "repeat": cell["repeat"], "benchmarkId": cell["benchmarkId"],
                "plannedCellCount": len(plan["cells"]),
                "resultSha256": digest(retained), "result": retained}
    reference="Harnessary suite "+CATALOG["version"]+"; source "+plan["runnerSha256"]+"; plan "+digest(plan)
    if Path(sys.argv[0]).is_file() and zipfile.is_zipfile(sys.argv[0]):
        from portable_kit import archive_identity, source_reference
        reference=source_reference(archive_identity())
    run = {"schemaVersion": 1, "recordedAt": result["finishedAt"], "stack": stack,
           "benchmark": {"id": "harnessary-suite/"+cell["benchmarkId"], "version": str(result.get("protocolVersion", "1")),
                         "protocol": "controlled-stack", "taskSet": cell["benchmarkId"]+"-v"+str(result.get("protocolVersion", "1")),
                         "constraints": constraints},
           "metrics": result["metrics"], "source": {"kind": "runner", "reference": reference}, "evidence": evidence}
    if len(canonical(run)) > 256*1024:
        raise ValueError("Result exceeds bounded publication record; reduce explicit cell size")
    return run


def adapter_outcomes(result=None, state="unknown"):
    """Explain recorded stages without calling a failed import a failed evaluation."""
    result = result if isinstance(result, dict) else {}
    stages = {"execution": "unknown", "scoring": "unknown", "import": "unknown"}
    recovery = None
    if state == "blocked":
        stages["execution"] = "blocked"
        recovery = {"action": "resolve-access", "detail": "Resolve the recorded prerequisites, then compile and review a new plan."}
    elif state == "complete":
        stages = dict.fromkeys(stages, "complete")
    else:
        receipts = result.get("stages", [])
        receipts = receipts if isinstance(receipts, list) else []
        scoring_stages = {"evaluate", "official-verifier", "sandboxed-grading", "sandboxed-scoring-only", "agent-and-verifier", "agent-and-simulator"}
        completed = (bool(receipts) and all(isinstance(r, dict) and r.get("status") == "completed" and r.get("exitCode") == 0 for r in receipts)
                     and any(r.get("name") in scoring_stages for r in receipts))
        if completed or result.get("status") == "completed":
            stages.update(execution="complete", scoring="complete", **{"import": "failed"})
            is_lm = result.get("settings", {}).get("driver") == "lm-eval"
            recovery = {"action": "reprocess" if is_lm else "inspect", "detail": "The evaluator completed. " + ("Reprocess the retained aggregate into a new directory; no model requests are needed." if is_lm else "Inspect the retained artifact and import error before deciding whether any execution is needed.")}
        elif receipts:
            failed = next((r for r in receipts if isinstance(r, dict) and r.get("status") != "completed"), {})
            name = str(failed.get("name", ""))
            generated = any(isinstance(r, dict) and r.get("name") == "generate" and r.get("status") == "completed" and r.get("exitCode") == 0 for r in receipts)
            scoring = name in {"official-verifier", "sandboxed-grading", "sandboxed-scoring-only"} or name == "evaluate" and generated
            if failed:
                stages.update(execution="complete" if scoring else "failed", scoring="failed" if scoring else "unknown")
            elif generated:
                stages["execution"] = "complete"
        if recovery is None and state in ("interrupted", "cancelled", "pending"):
            recovery = {"action": "resume", "detail": "Continue the retained run with its original runner release and frozen plan."}
        elif recovery is None and state in ("failed", "timed-out"):
            recovery = {"action": "inspect", "detail": "Inspect the recorded failure and remaining active-time budget before explicitly retrying."}
    return {"stages": stages, **({"recovery": recovery} if recovery else {})}


def result_details(row, result):
    """Add optional report projections; original receipts and scores stay intact."""
    details = adapter_outcomes(result, row.get("state", "unknown"))
    recorded = row.get("stages") if isinstance(row.get("stages"), dict) else {}
    for stage, value in details["stages"].items():
        if value == "unknown" and recorded.get(stage) in ("complete", "failed", "blocked"):
            details["stages"][stage] = recorded[stage]
    if row.get("recovery") and any(value in ("complete", "failed", "blocked") for value in recorded.values()):
        details["recovery"] = row["recovery"]
    row.update(details)
    if isinstance(result, dict):
        if isinstance(result.get("error"), str) and result["error"]:
            row["issues"] = list(dict.fromkeys([*row.get("issues", []), result["error"][:1000]]))
        if result.get("kind") == "performance" and isinstance(result.get("cellResults"), list):
            row["performance"] = {"profiles": copy.deepcopy(result["cellResults"])}
            incomplete = [p for p in result["cellResults"] if isinstance(p, dict) and p.get("coverage", {}).get("state") == "incomplete"]
            if incomplete:
                row["coverageState"] = "incomplete"
                row["warnings"] = ["Execution completed, but the requested duration was not fully covered. Review observed duration, stop reason and request budget."]
            elif all(isinstance(p, dict) and p.get("coverage", {}).get("state") == "complete" for p in result["cellResults"]) and result["cellResults"]:
                row["coverageState"] = "complete"
    return row


def execute_cell(plan_path, cell_id, output_dir):
    if os.environ.get("HARNESSARY_MANAGED_CHILD") == "1":
        from bench_runtime import guard_child
        guard_child()
    plan = check_plan(read_json(plan_path))
    cell = next((c for c in plan["cells"] if c["id"] == cell_id), None)
    if cell is None:
        raise ValueError("Cell is not in frozen plan")
    dest = Path(output_dir)
    config = cell_config(plan, cell)
    ready=preflight_cell(plan,cell)
    if not ready.get("ready"):
        write_json(dest/"adapter-error.json",{"state":"blocked","issues":ready.get("issues",[]),"reason":"frozen-prerequisite-mismatch"})
        raise ValueError("Cell prerequisites do not match the frozen plan")
    kind = INDEX[cell["benchmarkId"]]["runner"]
    if kind == "performance":
        from suite_performance import execute_performance
        result = execute_performance(cell["benchmarkId"], config, dest)
    elif kind == "workload":
        from suite_workloads import execute_workload
        result = execute_workload(cell["benchmarkId"], config, dest)
    else:
        from suite_upstream import execute_upstream
        result = execute_upstream(cell["benchmarkId"], config, dest/"upstream")
        for artifact in result.get("artifacts", []):
            artifact["path"] = "upstream/" + artifact["path"]
    write_json(dest/"adapter-result.json", result)
    if result.get("status") in ("failed", "timed-out"):
        details = adapter_outcomes(result, "failed")
        phase = "import" if details["stages"]["import"] == "failed" else "scoring" if details["stages"]["scoring"] == "failed" else "execution"
        message = result.get("error") or "Recorded upstream " + phase + " did not complete"
        write_json(dest/"adapter-error.json", {"state": "failed", "reason": phase+"-failed", "phase": phase, "issues": [message], **details})
        raise ValueError("Benchmark " + phase + " failed; " + message)
    try:
        write_json(dest/"run.json", normalized_run(plan, cell, result))
    except (ValueError, OSError) as error:
        details = adapter_outcomes(result, "complete")
        details["stages"]["import"] = "failed"
        details["recovery"] = {"action": "inspect", "detail": "The adapter completed, but the normalized result could not be saved. Inspect the retained adapter report and import error before retrying."}
        write_json(dest/"adapter-error.json", {"state": "failed", "reason": "import-failed", "phase": "import", "issues": [str(error)[:1000]], **details})
        raise


def child_command(snapshot, cell_id, dest):
    running = Path(sys.argv[0])
    prefix = [sys.executable, str(running.resolve())] if running.is_file() and zipfile.is_zipfile(running) else [sys.executable, str(RUNNER_DIR/"harnessary.py")]
    return prefix + ["suite-cell", "--plan", str(snapshot), "--cell", cell_id, "--output-dir", str(dest)]


def terminate_tree(process):
    """Stop an owned cell process group, including children after leader exit.

    Cell launchers create a new POSIX session. A leader exiting on SIGTERM does
    not establish that its descendants stopped: an evaluator, shell, or worker
    may still hold an inference connection or write to the checkpoint. Always
    finish group cleanup before reporting pause/stop acknowledgement.
    """
    if os.name == "posix":
        try:
            # Python evaluators can flush journals and run named-container
            # cleanup in finally on SIGINT. A second bounded phase handles
            # evaluators that ignore it, before unconditional group cleanup.
            for sig in (signal.SIGINT, signal.SIGTERM):
                try:
                    os.killpg(process.pid, sig)
                except ProcessLookupError:
                    break
                try:
                    process.wait(timeout=1.5)
                    break
                except subprocess.TimeoutExpired:
                    pass
        finally:
            # This is necessary even when wait() returned immediately or the
            # leader had already exited before terminate_tree was called.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    else:
        if process.poll() is not None:
            return
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False)
    process.wait(timeout=10)


def suite_status(dest):
    dest = Path(dest)
    plan = check_plan(read_json(dest/"plan.json"), current=False)
    sha = digest(plan)
    rows = []
    for cell in plan["cells"]:
        folder = dest/cell["id"]
        if folder.is_symlink():
            raise ValueError("Symlink cell refused")
        receipt = folder/"receipt.json"
        row = {"cellId": cell["id"], "benchmarkId": cell["benchmarkId"], "recipeId": cell["recipeId"], "repeat": cell["repeat"]}
        if receipt.exists():
            retained = read_json(receipt, 256*1024)
            if retained.get("planSha256") != sha or retained.get("cellId") != cell["id"] or retained.get("state") not in TERMINAL:
                raise ValueError("Receipt does not match frozen plan")
            row.update(retained)
            if row["state"] == "complete":
                from bench_checkpoint import reject_symlinks
                reject_symlinks(folder/"run.json", dest)
                with (folder/"run.json").open("rb") as stream:
                    raw = stream.read(256*1024+1)
                if len(raw) > 256*1024:
                    raise ValueError("Completed result exceeds the bounded contribution size")
                if hashlib.sha256(raw).hexdigest() != row["runSha256"]:
                    raise ValueError("Completed run changed: "+cell["id"])
                run = json.loads(raw)
                row["metrics"] = run["metrics"]
                row["benchmark"] = run["benchmark"]
                row["protocolSha256"] = digest(run["benchmark"])
                row["resultPath"] = cell["id"]+"/run.json"
                result_details(row, run.get("evidence", {}).get("result", {}))
            else:
                # Managed runs retain results in immutable attempt folders;
                # legacy suite runs keep them beside the cell receipt.
                adapter = folder/"adapter-result.json"
                if not adapter.is_file() and type(row.get("attemptCount")) is int and 0 < row["attemptCount"] <= 100000:
                    adapter = folder/"attempts"/str(row["attemptCount"]).zfill(4)/"adapter-result.json"
                from bench_checkpoint import reject_symlinks
                reject_symlinks(adapter, dest)
                result_details(row, read_json(adapter, 64*1024*1024) if adapter.is_file() else None)
        else:
            row["state"] = "interrupted" if folder.exists() else "pending"
            result_details(row, None)
        rows.append(row)
    pending = [r for r in rows if r["state"] == "pending"]
    frozen_cells = {cell["id"]: cell for cell in plan["cells"]}
    def frozen_estimate(row):
        return frozen_cells[row["cellId"]].get("estimate", {"knownSeconds": 0, "complete": False})
    def initial_seconds(row):
        return number(frozen_estimate(row).get("knownSeconds", 0), 0, 1e18, "frozen estimate")
    remaining = sum(initial_seconds(r) for r in pending)
    # Update by observed cell durations for the same benchmark; failures and
    # timeouts are included as actual capped work, never treated as successes.
    observed = {}
    completed = set()
    for row in rows:
        if row.get("wallMs") is not None and row["state"] in ("complete", "failed", "timed-out"):
            observed.setdefault((row["benchmarkId"], row["recipeId"]), []).append(row["wallMs"]/1000)
        if row["state"]=="complete":
            completed.add((row["benchmarkId"],row["recipeId"]))
    for row in pending:
        previous = observed.get((row["benchmarkId"], row["recipeId"]))
        if previous:
            remaining += statistics.median(previous) - initial_seconds(row)
    unknown_ids = sorted({r["benchmarkId"] for r in pending if (not frozen_estimate(r).get("complete") or (r["benchmarkId"],r["recipeId"]) in observed) and (r["benchmarkId"],r["recipeId"]) not in completed})
    return {"schemaVersion": 1, "format": "harnessary-suite-report-v1", "planSha256": sha,
            "catalogVersion": plan["catalogVersion"], "updatedAt": stamp(), "cells": rows,
            "counts": {state: sum(r["state"] == state for r in rows) for state in ("pending",)+TERMINAL},
            "remainingEstimate": {"seconds": max(0, remaining), "source": "observed-capped-durations-and-assumptions" if observed else plan["rates"].get("source", "default"),
                                  "totalSeconds": None if unknown_ids else max(0,remaining),
                                  "complete": not unknown_ids, "unknownIds": unknown_ids,
                                  "completionUnknownIds": sorted({r["benchmarkId"] for r in pending if (r["benchmarkId"],r["recipeId"]) in observed and (r["benchmarkId"],r["recipeId"]) not in completed}),
                                  "cacheState": "unknown-after-resume", "intervalKind": "rough-scenario-range"},
            "coverage": {"incompleteCellIds": [r["cellId"] for r in rows if r.get("coverageState") == "incomplete"]},
            "note": "This report retains every selected cell. Execution completion does not imply complete duration coverage. Failed, blocked and interrupted cells are not silently retried. Use export-submission to prepare bounded local batches for review; no upload occurs."}


def write_report(dest):
    report = suite_status(dest)
    write_json(Path(dest)/"suite-report.json", report, replace=True)
    lines = ["# Harnessary benchmark suite", "", "Plan: "+report["planSha256"], "",
             "| Benchmark | Recipe | Repeat | State | Time (s) |", "| --- | --- | --- | --- | --- |"]
    for row in report["cells"]:
        elapsed = str(round(row["wallMs"]/1000, 2)) if "wallMs" in row else "—"
        lines.append("| "+row["benchmarkId"]+" | "+row["recipeId"]+" | "+str(row["repeat"])+" | "+row["state"]+" | "+elapsed+" |")
    lines += ["", "## Result metrics", ""]
    for row in report["cells"]:
        if row.get("resultPath"):
            lines += ["### "+row["cellId"], "", "[Review normalized result]("+row["resultPath"]+")", ""]
            for metric in row.get("metrics", []):
                lines.append("- "+metric["id"]+": "+str(metric["value"])+" "+metric["unit"]+" — "+metric["method"])
            lines.append("")
        elif row.get("issues"):
            lines += ["### "+row["cellId"], "", *["- "+str(issue) for issue in row["issues"]], ""]
        if row.get("stages"):
            lines += ["Stages: " + "; ".join(key + "=" + value for key, value in row["stages"].items()), ""]
        if row.get("recovery"):
            lines += ["Next action: " + row["recovery"]["detail"], ""]
        for warning in row.get("warnings", []):
            lines += ["Coverage: " + warning, ""]
    lines += ["## Remaining work", "", report["note"],
              "", "Estimated known remaining work: "+str(round(report["remainingEstimate"]["seconds"]))+" seconds. Unknown stages: "+(", ".join(report["remainingEstimate"]["unknownIds"]) or "none")+". Setup/downloads not represented by explicit assumptions remain unknown.",
              "A timed-out cell is capped observed runtime, not a measured successful completion. A resumed plan does not imply that the server retained its cache.", ""]
    path = Path(dest)/"report.md"
    if path.is_symlink():
        raise ValueError("Symlink report refused")
    path.write_text("\n".join(lines), encoding="utf-8")
    return report


def run_suite(plan_path, output_dir, resume=False):
    plan = check_plan(read_json(plan_path))
    dest = Path(output_dir)
    if dest.is_symlink():
        raise ValueError("Symlink output refused")
    dest=dest.resolve()
    snapshot = dest/"plan.json"
    if dest.exists():
        if not resume or not snapshot.is_file() or digest(read_json(snapshot)) != digest(plan):
            raise ValueError("Existing output needs --resume with the exact original plan")
    else:
        if resume:
            raise ValueError("Cannot resume absent suite")
        dest.mkdir(parents=True)
        write_json(snapshot, plan)
    lock = dest/".running"
    try:
        fd = os.open(lock, os.O_WRONLY|os.O_CREAT|os.O_EXCL, 0o600)
    except FileExistsError:
        raise ValueError("Suite is locked. Verify no active runner before removing a stale lock; interrupted cells remain retained.") from None
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        states = {row["cellId"]: row["state"] for row in suite_status(dest)["cells"]}
        for cell in plan["cells"]:
            if states[cell["id"]] != "pending":
                continue
            folder = dest/cell["id"]
            folder.mkdir()
            started, clock = stamp(), time.monotonic()
            write_json(folder/"started.json", {"cellId": cell["id"], "planSha256": digest(plan), "startedAt": started})
            state, reason, code, run_hash, issues = "failed", None, None, None, []
            process = None
            try:
                # Detailed installed-package checks execute inside the bounded
                # child. The frozen readiness gate itself has no side effects.
                ready = cell.get("preflight",{"ready":True})
                if not ready.get("ready"):
                    state, reason, issues = "blocked", "requirements", ready.get("issues", ready.get("requirements", []))
                else:
                    process = subprocess.Popen(child_command(snapshot, cell["id"], folder), stdin=subprocess.DEVNULL,
                                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                               start_new_session=os.name == "posix")
                    try:
                        code = process.wait(timeout=cell.get("timeoutSeconds",plan["cellTimeoutSeconds"]))
                    except subprocess.TimeoutExpired:
                        terminate_tree(process)
                        state, reason = "timed-out", "hard-cell-deadline"
                    else:
                        if code == 0 and (folder/"run.json").is_file():
                            run = read_json(folder/"run.json", 256*1024)
                            if run.get("evidence", {}).get("planSha256") != digest(plan):
                                raise ValueError("Child result does not bind plan")
                            run_hash = hashlib.sha256((folder/"run.json").read_bytes()).hexdigest()
                            state = "complete"
                        else:
                            reason = "adapter-exit"
                            if (folder/"adapter-error.json").is_file():
                                diagnostic=read_json(folder/"adapter-error.json",256*1024)
                                if diagnostic.get("state")=="blocked":state="blocked"
                                issues=diagnostic.get("issues",[])
                            if (folder/"adapter-result.json").is_file():
                                failed = read_json(folder/"adapter-result.json")
                                if failed.get("status") == "timed-out":
                                    state, reason = "timed-out", "upstream-stage-deadline"
                                if isinstance(failed.get("error"), str):
                                    issues = [failed["error"][:500]]
            except KeyboardInterrupt:
                if process is not None:
                    terminate_tree(process)
                state, reason = "cancelled", "user-interruption"
            except (OSError, ValueError, subprocess.SubprocessError):
                if process is not None:
                    terminate_tree(process)
                state, reason = "failed", "preflight-or-adapter-error"
            receipt = {"cellId": cell["id"], "planSha256": digest(plan), "state": state, "reason": reason,
                       "exitCode": code, "startedAt": started, "finishedAt": stamp(),
                       "wallMs": round((time.monotonic()-clock)*1000), "runSha256": run_hash, "issues": issues}
            write_json(folder/"receipt.json", receipt)
            report = write_report(dest)
            print(cell["id"]+": "+state+"; known remaining estimate "+str(round(report["remainingEstimate"]["seconds"]))+" seconds"+(" + unknown stages" if report["remainingEstimate"]["unknownIds"] else ""), flush=True)
            if state == "cancelled":
                break
        return write_report(dest)
    finally:
        lock.unlink(missing_ok=True)


def calibrate(args):
    from suite_performance import execute_performance
    endpoint_url(args.endpoint)
    dest = Path(args.output).resolve()
    if dest.exists():
        raise ValueError("Calibration output already exists")
    folder = dest.with_name(dest.stem+"-evidence")
    if folder.exists():
        raise ValueError("Calibration evidence directory already exists")
    folder.mkdir()
    observations = []
    for bid in ("perf-prefill", "perf-decode"):
        child = folder/bid
        child.mkdir()
        config = {"endpoint": args.endpoint, "apiModel": args.api_model, "modelComponent": "model",
                  "stack": {"name": "Endpoint calibration", "execution": "undisclosed", "hosts": [],
                            "components": [{"id": "model", "kind": "model", "name": args.api_model,
                                            "version": None, "hostId": None, "config": {"apiModel": args.api_model}}], "edges": []},
                  "recipeId": "calibration", "settings": {**INDEX[bid]["settings"], "requests": 3}}
        observations.append(execute_performance(bid, config, child))
    def rate(key):
        values = [m["value"] for result in observations for m in result["metrics"] if m["id"] == key and isinstance(m.get("value"), (int, float)) and m["value"] > 0]
        return statistics.median(values) if values else None
    value = {"schemaVersion": 1, "kind": "harnessary-calibration", "createdAt": stamp(), "endpoint": "loopback",
             "apiModel": args.api_model, "recipeSha256": None,
             "rates": {"prefillTps": rate("effective_prefill_tokens_per_second"), "decodeTps": rate("decode_tokens_per_second"), "source": "calibration", "prefillIncludesOverhead": True},
             "rateDefinitions": {"prefill": "client-effective; includes request overhead", "decode": "accepted reported output tokens / observed output interval"},
             "observations": observations, "warnings": ["Calibration describes this endpoint and settings. Hardware and actual inference placement were not inferred. Missing token usage leaves the rate unknown."]}
    write_json(dest, value)
    print("Saved "+str(dest)+"; missing rates remain unknown. No upload.")


def add_parser(sub):
    p = sub.add_parser("suite-init", help="Write a minimal stack for review; no hardware detection or model requests")
    p.add_argument("--api-model", required=True)
    p.add_argument("--endpoint", default="http://localhost:1234/v1")
    p.add_argument("--output", required=True)
    p = sub.add_parser("suite-catalog", help="List the versioned benchmark catalog; no requests")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("suite-plan", help="Freeze selected tests, recipes, budgets and estimates; no model requests")
    p.add_argument("--config", required=True)
    p.add_argument("--output", required=True)
    p = sub.add_parser("suite-run", help="Run an explicit suite with bounded cells; no upload")
    p.add_argument("--plan", required=True)
    p.add_argument("--output-dir", required=True)
    p.add_argument("--execute", required=True, action="store_true")
    p.add_argument("--resume", action="store_true")
    p = sub.add_parser("suite-status", help="Inspect receipts, results and remaining time")
    p.add_argument("--output-dir", required=True)
    p = sub.add_parser("suite-calibrate", help="Send small measured prefill/decode probes to a local endpoint")
    p.add_argument("--endpoint", required=True)
    p.add_argument("--api-model", required=True)
    p.add_argument("--output", required=True)
    p = sub.add_parser("suite-cell", help=argparse.SUPPRESS)
    p.add_argument("--plan", required=True)
    p.add_argument("--cell", required=True)
    p.add_argument("--output-dir", required=True)


def execute(args):
    if args.command == "suite-init":
        model = text(args.api_model, "API model")
        endpoint_url(args.endpoint)
        stack = {"name": "Suite recipe — inventory pending", "execution": "undisclosed", "hosts": [],
                 "components": [
                     {"id": "model", "kind": "model", "name": model, "version": None, "hostId": None, "config": {"apiModel": model}},
                     {"id": "engine", "kind": "engine", "name": "Unidentified OpenAI-compatible server", "version": None, "hostId": None,
                      "config": {"identityStatus": "not inventoried", "endpointPlacement": "loopback"}}],
                 "edges": [{"from": "engine", "to": "model", "relation": "serves"}]}
        write_json(args.output, validate_stack(stack))
        print("Created a minimal stack with unknown hardware and revisions. Review and fill the actual model, engine, quantization and hardware before comparison. The loopback endpoint does not establish where inference runs.")
    elif args.command == "suite-catalog":
        # JSON escapes keep catalog output portable on narrow Windows pipes.
        print(json.dumps(CATALOG, ensure_ascii=True, indent=2))
    elif args.command == "suite-plan":
        plan = compile_plan(args.config)
        write_json(args.output, plan)
        print(json.dumps({"planSha256": digest(plan), "cells": len(plan["cells"]), "estimate": plan["estimate"],
                          "requirements": [{"benchmarkId": bid, "requirements": INDEX[bid]["requirements"]} for bid in plan["selection"]]}, indent=2))
    elif args.command == "suite-status":
        print(json.dumps(suite_status(args.output_dir), indent=2))
    elif args.command == "suite-run":
        report = run_suite(args.plan, args.output_dir, args.resume)
        return 0 if report["counts"]["complete"] == len(report["cells"]) else 2
    elif args.command == "suite-calibrate":
        calibrate(args)
    else:
        try:
            execute_cell(args.plan, args.cell, args.output_dir)
        except (ValueError,OSError,KeyError) as error:
            dest=Path(args.output_dir)
            if dest.is_dir() and not (dest/"adapter-error.json").exists():
                message=str(error)[:500] if isinstance(error,ValueError) else "Adapter input or output is unavailable; inspect the private adapter report."
                secret=os.environ.get("HARNESSARY_MODEL_API_KEY","")
                if secret and secret in message:message="Adapter rejected a credential echo."
                write_json(dest/"adapter-error.json",{"state":"failed","issues":[message],"reason":"adapter-validation"})
            raise
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    add_parser(parser.add_subparsers(dest="command", required=True))
    args = parser.parse_args(argv)
    try:
        return execute(args)
    except (ValueError, OSError, KeyError) as error:
        # Do not print endpoint responses, credential echoes or raw subprocess logs.
        print(str(error) if isinstance(error, ValueError) else "Suite input/output is unavailable", file=sys.stderr)
        return 1
