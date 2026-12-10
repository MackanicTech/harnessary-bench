"""Optional, versioned upstream evaluators for the Harnessary suite.

No dependencies are installed, datasets downloaded, or containers pulled by
preflight. Execution uses fixed upstream entry points and argument vectors,
never a shell command supplied in a plan. Native artifacts stay private/local.
"""
from __future__ import annotations

import copy
import csv
import datetime as dt
import gzip
import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit, urlunsplit
import urllib.request
import uuid

try:
    from .bench_checkpoint import Checkpoint, ResponseGateway, previous_active_seconds, reject_symlinks
except ImportError:
    from bench_checkpoint import Checkpoint, ResponseGateway, previous_active_seconds, reject_symlinks

try:
    from .resource_paths import registry_text
except ImportError:
    try:
        from resource_paths import registry_text
    except ImportError:
        def registry_text(name):
            return (Path(__file__).resolve().parent.parent / "registry" / name).read_text(encoding="utf-8")

SPEC = json.loads(registry_text("suite-upstream-v1.json"))
BENCHMARKS = {entry["id"]: entry for entry in SPEC["benchmarks"]}
MAX_JSON_BYTES = 64 * 1024 * 1024
MAX_ARTIFACT_BYTES = 256 * 1024 * 1024
MAX_TOTAL_ARTIFACT_BYTES = 1024 * 1024 * 1024
MAX_ARTIFACTS = 20000
MAX_PUBLIC_ARTIFACTS = 128
MAX_PUBLIC_ATTEMPTS = 4096
MAX_PUBLIC_METRICS = 128
# A normalized record repeats metrics and settings outside the adapter evidence.
# Reserve the remaining record budget for the declared stack and envelope.
MAX_PUBLIC_CONTRIBUTION_BYTES = 180 * 1024
_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/@+\-]{0,499}\Z")
_HEX = re.compile(r"[0-9a-f]{64}\Z")
_GIT = re.compile(r"[0-9a-f]{40}\Z")
_IMAGE = re.compile(r"(?:[a-zA-Z0-9][a-zA-Z0-9._:/\-]*@)?sha256:[0-9a-f]{64}\Z")

# lm-eval 0.4.13 hashes original Instance args before filtering its SQLite cache.
# Keep its request ordering, kwargs grouping and cache hooks unchanged. A
# context-local stable native sample identity is added only after construction
# of an HTTP payload, and removed by the loopback gateway before forwarding.
_LM_CHECKPOINT_HOOK = """import os
if package=='lm-eval' and os.environ.get('HARNESSARY_LM_CHECKPOINT_GATEWAY')=='1':
 import contextvars,hashlib,json
 from collections import deque
 from lm_eval.models.api_models import TemplateAPI
 from lm_eval.models.openai_completions import LocalCompletionsAPI,LocalChatCompletion
 from lm_eval.api.model import hash_args
 _original_generate=TemplateAPI.generate_until
 _original_sync=TemplateAPI.model_call
 _original_async=TemplateAPI.amodel_call
 _request_context=contextvars.ContextVar('harnessary_native_request',default=None)
 _marker='__harnessary_request_id'
 def _identity(value):
  return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()
 def _indexed_generate(self,requests,*args,**kwargs):
  index={};ordinals={}
  for request in requests:
   original=request.args
   if len(original)!=2 or not isinstance(original[1],dict) or _marker in original[1]:
    raise ValueError('Unexpected pinned lm-eval text request contract')
   native=hash_args('generate_until',original)
   sample=_identity([native,request.task_name,request.doc_id,request.idx])
   ordinal=ordinals.get(sample,0);ordinals[sample]=ordinal+1
   index.setdefault(native,deque()).append(_identity([sample,ordinal]))
  self._harnessary_request_index=index
  try:
   return _original_generate(self,requests,*args,**kwargs)
  finally:
   self._harnessary_request_index={}
 def _take_identity(self,request):
  native=hash_args('generate_until',request)
  pending=getattr(self,'_harnessary_request_index',{}).get(native)
  if not pending:raise ValueError('Native request identity is unavailable; refusing ambiguous checkpoint replay')
  return pending.popleft()
 def _identified_sync(self,messages,*args,**kwargs):
  identity=None
  if kwargs.get('generate',True):
   if len(messages)!=1:raise ValueError('Checkpoint gateway requires the configured batch_size=1')
   identity=_take_identity(self,(messages[0],kwargs.get('gen_kwargs') or {}))
  token=_request_context.set(identity)
  try:return _original_sync(self,messages,*args,**kwargs)
  finally:_request_context.reset(token)
 async def _identified_async(self,*args,**kwargs):
  identity=None
  if kwargs.get('generate',True):
   keys=kwargs.get('cache_keys')
   if not keys or len(keys)!=1:raise ValueError('Checkpoint gateway requires one stable native cache key')
   identity=_take_identity(self,keys[0])
  token=_request_context.set(identity)
  try:return await _original_async(self,*args,**kwargs)
  finally:_request_context.reset(token)
 def _payload_wrapper(original):
  def wrapped(self,*args,**kwargs):
   result=original(self,*args,**kwargs)
   identity=_request_context.get()
   if identity is not None:result={**result,_marker:identity}
   return result
  return wrapped
 TemplateAPI.generate_until=_indexed_generate
 TemplateAPI.model_call=_identified_sync
 TemplateAPI.amodel_call=_identified_async
 for cls in (LocalCompletionsAPI,LocalChatCompletion):
  cls._create_payload=_payload_wrapper(cls._create_payload)
"""

# Resolve the console entry point from the exact installed distribution. This
# works in a selected virtualenv without trusting an unrelated PATH executable.
_ENTRY_SCRIPT = """import importlib.metadata as m,sys
package,version,name=sys.argv[1:4]
d=m.distribution(package)
if d.version != version: raise SystemExit('Installed evaluator version changed')
e=[x for x in d.entry_points if x.group=='console_scripts' and x.name==name]
if len(e)!=1: raise SystemExit('Expected upstream console entry point')
import os
if package=='lm-eval' and any(os.environ.get(k)=='1' for k in ('HF_HUB_OFFLINE','HF_DATASETS_OFFLINE','TRANSFORMERS_OFFLINE')):
 tasks=sys.argv[sys.argv.index('--tasks')+1].split(',') if '--tasks' in sys.argv else []
 if 'ifeval' in tasks:
  import nltk
  try:nltk.data.find('tokenizers/punkt_tab/english/')
  except LookupError:raise SystemExit('Offline IFEval requires prepared NLTK punkt_tab data; run harnessary prepare with network access before retrying')
""" + _LM_CHECKPOINT_HOOK + """
sys.argv=[name]+sys.argv[4:]
e[0].load()()
"""

# Inventory discovery does not construct a task or load any dataset. Hash the
# installed task definitions, including their scorer Python files, for receipts.
_PROBE_SCRIPT = """import importlib.metadata as m,sys,json,hashlib,pathlib
package=sys.argv[1]
try:
 d=m.distribution(package)
 r={'version':d.version,'entryPoints':[e.name for e in d.entry_points if e.group=='console_scripts']}
 inventory=sorted([(str(x.metadata.get('Name','')).lower().replace('_','-'),x.version) for x in m.distributions()])
 r['environmentSha256']=hashlib.sha256(json.dumps(inventory,separators=(',',':')).encode()).hexdigest()
 r['environmentDistributionCount']=len(inventory)
 if package=='lm-eval':
  h=hashlib.sha256();size=0
  for f in sorted(d.files or [],key=str):
   name=str(f)
   if name.startswith('lm_eval/tasks/') and name.endswith(('.yaml','.yml','.py')):
    p=d.locate_file(f);b=p.read_bytes();size+=len(b)
    if size>134217728:raise ValueError('Task definition files exceed limit')
    h.update(json.dumps([name,hashlib.sha256(b).hexdigest()],separators=(',',':')).encode())
  r['taskDefinitionsSha256']=h.hexdigest()
  from lm_eval.tasks import TaskManager
  r['tasks']=sorted(TaskManager().all_tasks)
 if package=='bfcl-eval':
  from bfcl_eval.constants.model_config import MODEL_CONFIG_MAPPING
  from bfcl_eval.model_handler.local_inference.base_oss_handler import OSSHandler
  r['models']={name:{'apiModel':c.model_name,
   'supportsRemoteEndpoint':isinstance(c.model_handler,type) and issubclass(c.model_handler,OSSHandler),
   'handler':c.model_handler.__module__+'.'+c.model_handler.__name__}
   for name,c in MODEL_CONFIG_MAPPING.items()}
 print('HARNESSARY_PROBE='+json.dumps(r))
except Exception as e:
 print('HARNESSARY_PROBE='+json.dumps({'error':type(e).__name__+': '+str(e)[:300]}))
"""

# Sierra's repository shares a distribution name with an unrelated PyPI
# project. Import only the pinned source tree, then verify its actual location.
_TAU_ENTRY_SCRIPT = """import pathlib,sys
root=pathlib.Path(sys.argv[1]).resolve()
sys.path.insert(0,str(root/'src'))
from tau2 import cli
if pathlib.Path(cli.__file__).resolve() != root/'src/tau2/cli.py':
 raise SystemExit('Expected Sierra tau2-bench checkout entry point')
sys.argv=['tau2']+sys.argv[2:]
cli.main()
"""

_LM_KNOWN_COUNTS = {
    "ifeval": 541, "arc_challenge": 1172, "arc_easy": 2376,
    "mmlu_pro": 12032, "longbench2": 503,
    "gpqa_diamond_cot_zeroshot": 198, "gpqa_diamond_generative_n_shot": 198,
    "minerva_math500": 500, "hendrycks_math500": 500,
    "aime24": 30, "aime25": 30,
}


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def _sha(value):
    return hashlib.sha256(value).hexdigest()


def _integer(value, label, low=1, high=1000000):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{label} must be an integer from {low} to {high}")
    return value


def _label(value, label):
    if not isinstance(value, str) or not _LABEL.fullmatch(value):
        raise ValueError(f"Invalid {label}")
    return value


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _metric(identifier, value, unit, method, count=None):
    if value is not None and not _number(value):
        raise ValueError("Non-finite upstream metric")
    return {"id": identifier, "value": value, "unit": unit,
            "method": method, "sampleSize": count}


def _settings(config):
    if not isinstance(config, dict) or not isinstance(config.get("settings", {}), dict):
        raise ValueError("Expected a configuration with a settings object")
    return config.get("settings", {})


def _spec(benchmark_id):
    if benchmark_id not in BENCHMARKS:
        raise ValueError("Unknown upstream benchmark: " + str(benchmark_id))
    return BENCHMARKS[benchmark_id]


def _python(settings):
    value = settings.get("pythonExecutable", sys.executable)
    if not isinstance(value, str) or not value or "\x00" in value:
        raise ValueError("Invalid pythonExecutable")
    path = Path(value).expanduser()
    if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError("pythonExecutable must be an absolute path to the prepared Python interpreter")
    return str(path.resolve())


def _endpoint(config):
    value = config.get("endpoint")
    if not isinstance(value, str) or len(value) > 2000 or any(c in value for c in (",", "\n", "\r", "\x00")):
        raise ValueError("A credential-free endpoint URL is required")
    u = urlsplit(value)
    if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password or u.query or u.fragment:
        raise ValueError("Endpoint must be HTTP(S), without credentials, query or fragment")
    path = u.path.rstrip("/")
    for suffix in ("/chat/completions", "/completions"):
        if path.endswith(suffix):
            path = path[:-len(suffix)]
            break
    return urlunsplit((u.scheme, u.netloc, path, "", ""))


def _private_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as f:
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        f.write(data)


def _file(path, limit=MAX_JSON_BYTES):
    p = Path(path).expanduser()
    if p.is_symlink() or not p.is_file():
        raise ValueError("Expected a regular local file")
    if p.stat().st_size > limit:
        raise ValueError("Local artifact exceeds size limit")
    return p.resolve()


def _pinned_file(settings, field="datasetFile", hash_field="datasetSha256"):
    expected = settings.get(hash_field)
    if not isinstance(expected, str) or not _HEX.fullmatch(expected):
        raise ValueError(f"{hash_field} must pin the exact file bytes with SHA-256")
    p = _file(settings.get(field, ""), MAX_ARTIFACT_BYTES)
    h = hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    if h.hexdigest() != expected:
        raise ValueError(f"{field} differs from its pinned SHA-256")
    return p


def _tokenizer_info(value):
    """Resolve a tokenizer input without publishing an operator's local path.

    Hash prepared source bytes, never caches or artifacts emitted by a run.
    Hub identifiers remain explicit identifiers with an unknown revision.
    """
    if not isinstance(value, str) or not value or len(value) > 4000 or any(c in value for c in (",", "\n", "\r", "\x00")):
        raise ValueError("A valid tokenizer identifier or prepared local path is required")
    path = Path(value).expanduser()
    local = path.exists() or path.is_absolute() or value.startswith(("./", "../", "~")) or bool(re.match(r"^[A-Za-z]:[\\/]", value))
    if not local:
        return _label(value, "tokenizer identifier"), {"kind": "upstream-identifier", "id": value, "revision": None}
    if not path.exists():
        raise ValueError("The prepared local tokenizer path is unavailable")
    path = path.resolve()
    if path.is_file():
        files = [("tokenizer", path)]
    elif path.is_dir():
        names = {"config.json", "tokenizer.json", "tokenizer.model", "tokenizer_config.json",
                 "special_tokens_map.json", "added_tokens.json", "merges.txt", "tekken.json",
                 "spiece.model", "sentencepiece.bpe.model", "chat_template.jinja"}
        files = [(p.name, p.resolve()) for p in sorted(path.iterdir())
                 if p.is_file() and (p.name in names or p.name.startswith(("vocab.", "tokenizer.", "tokenization_", "configuration_", "chat_template."))
                                    or p.name.endswith(".tiktoken"))]
        if not files or not any(name != "config.json" for name, _ in files):
            raise ValueError("No supported tokenizer source files were found in the prepared directory")
    else:
        raise ValueError("Tokenizer source must be a file or directory")
    if len(files) > 256:
        raise ValueError("Tokenizer source inventory exceeds its file limit")
    records, size = [], 0
    for name, source in files:
        if not source.is_file():
            raise ValueError("Tokenizer source is not a regular file")
        size += source.stat().st_size
        if size > 128 * 1024 * 1024:
            raise ValueError("Tokenizer source inventory exceeds its byte limit")
        digest = hashlib.sha256()
        with source.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        records.append([name, digest.hexdigest(), source.stat().st_size])
    return str(path), {"kind": "local-content", "identityVersion": 1,
                       "sha256": _sha(_canonical(records)), "fileCount": len(records), "bytes": size}


def _read_json(path):
    return json.loads(_file(path).read_bytes())


def _read_jsonl(path):
    p = _file(path, MAX_ARTIFACT_BYTES)
    if p.suffix == ".gz":
        with gzip.open(p, "rb") as f:
            raw = f.read(MAX_JSON_BYTES + 1)
    else:
        raw = p.read_bytes()
    if len(raw) > MAX_JSON_BYTES:
        raise ValueError("Expanded JSONL exceeds size limit")
    rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
    if not rows or len(rows) > 100000 or any(not isinstance(row, dict) for row in rows):
        raise ValueError("Expected 1–100000 JSONL objects")
    return rows


def _task_ids(values):
    if not isinstance(values, list) or not 1 <= len(values) <= 100000:
        raise ValueError("Explicit expectedTaskIds are required")
    ids = []
    for value in values:
        if not isinstance(value, (str, int)) or isinstance(value, bool):
            raise ValueError("Task IDs must be strings or integers")
        text = str(value)
        if not text or len(text) > 500 or any(c in text for c in ("\n", "\r", "\x00")):
            raise ValueError("Invalid task ID")
        ids.append(text)
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate task IDs")
    return ids


def _selection(settings):
    variant = settings.get("variant", "full")
    if variant not in ("full", "diagnostic"):
        raise ValueError("variant must be full or diagnostic")
    limit = settings.get("limit")
    if variant == "full" and limit is not None:
        raise ValueError("A full upstream run cannot have a sample limit")
    if variant == "diagnostic":
        _integer(limit, "diagnostic limit", 1, 100000)
    return variant, limit


def _tree_hash(root):
    root = Path(root).resolve()
    if not root.is_dir():
        raise ValueError("Expected local task bundle directory")
    h = hashlib.sha256()
    size = count = 0
    for p in sorted(root.rglob("*")):
        if any(part in (".git", "__pycache__", ".pytest_cache") for part in p.relative_to(root).parts):
            continue
        if p.is_symlink():
            raise ValueError("Task bundle must not contain symlinks")
        if not p.is_file():
            continue
        count += 1
        size += p.stat().st_size
        if count > MAX_ARTIFACTS or size > MAX_TOTAL_ARTIFACT_BYTES:
            raise ValueError("Task bundle exceeds inventory limits")
        file_hash = hashlib.sha256()
        with p.open("rb") as f:
            for block in iter(lambda: f.read(1024 * 1024), b""):
                file_hash.update(block)
        h.update(_canonical([p.relative_to(root).as_posix(), file_hash.hexdigest()]))
    if not count:
        raise ValueError("Empty task bundle")
    return h.hexdigest()


def _small_command(argv, cwd=None, timeout=20):
    """Read-only metadata commands; never shell=True or user command strings."""
    try:
        r = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ValueError("Prerequisite check failed: " + type(e).__name__) from None
    if len(r.stdout) > 2 * 1024 * 1024 or len(r.stderr) > 2 * 1024 * 1024:
        raise ValueError("Prerequisite check exceeded output limit")
    if r.returncode:
        raise ValueError("Prerequisite command failed (exit " + str(r.returncode) + ")")
    return r.stdout.decode("utf-8", errors="replace")


def _probe_install(python, driver):
    info = SPEC["frameworks"][driver]
    raw = _small_command([python, "-c", _PROBE_SCRIPT, info["distribution"]])
    lines = [line[len("HARNESSARY_PROBE="):] for line in raw.splitlines() if line.startswith("HARNESSARY_PROBE=")]
    if len(lines) != 1:
        raise ValueError("Evaluator metadata probe did not return one record")
    observed = json.loads(lines[0])
    if observed.get("error"):
        raise ValueError("Prepared evaluator is unavailable: " + observed["error"])
    if observed.get("version") != info["version"]:
        raise ValueError(f"Install {info['distribution']}=={info['version']}; observed {observed.get('version', 'unknown')}")
    if info["entryPoint"] not in observed.get("entryPoints", []):
        raise ValueError("Expected evaluator entry point is missing")
    return observed


def _entry(python, driver, args):
    f = SPEC["frameworks"][driver]
    return [python, "-c", _ENTRY_SCRIPT, f["distribution"], f["version"], f["entryPoint"], *args]


def _git_checkout(settings, required_file):
    root = Path(settings.get("checkoutPath", "")).expanduser().resolve()
    expected = settings.get("checkoutRevision")
    if not isinstance(expected, str) or not _GIT.fullmatch(expected):
        raise ValueError("checkoutRevision must be the complete 40-character commit ID")
    if not root.is_dir() or not (root / required_file).is_file():
        raise ValueError("Required upstream checkout files are missing")
    head = _small_command(["git", "rev-parse", "HEAD"], root).strip()
    if head != expected:
        raise ValueError("Upstream checkout revision differs from the plan")
    if _small_command(["git", "status", "--porcelain", "--untracked-files=no"], root).strip():
        raise ValueError("Upstream checkout has tracked changes; use a clean pinned checkout")
    return root


def _docker_image(settings):
    image = settings.get("containerImage")
    if not isinstance(image, str) or not _IMAGE.fullmatch(image):
        raise ValueError("containerImage must use an immutable sha256 digest")
    if not shutil.which("docker"):
        raise ValueError("Docker CLI is required")
    raw = _small_command(["docker", "image", "inspect", image, "--format", "{{json .Id}}"])
    if not re.fullmatch(r'"sha256:[0-9a-f]{64}"', raw.strip()):
        raise ValueError("Pinned container image is not available locally")
    return image


def _common_validate(config, spec):
    s = _settings(config)
    if spec["driver"] == "bfcl":
        if s.get("variant", "full") not in ("full", "diagnostic") or s.get("limit") is not None:
            raise ValueError("BFCL accepts full/all or diagnostic/category selection, without an arbitrary sample limit")
    else:
        _selection(s)
    _integer(s.get("timeoutSeconds", 3600), "timeoutSeconds", 1, 604800)
    _integer(s.get("maxLogBytes", 16 * 1024 * 1024), "maxLogBytes", 1024, 64 * 1024 * 1024)
    _integer(s.get("concurrency", 1), "concurrency", 1, 64)
    _integer(s.get("seed", 0), "seed", 0, 2147483647)
    if "maxOutputTokens" in s:
        _integer(s["maxOutputTokens"], "maxOutputTokens", 1, 131072)
    if "requestTimeoutSeconds" in s:
        _integer(s["requestTimeoutSeconds"], "requestTimeoutSeconds", 1, 3600)
    if spec["driver"] != "livecodebench":
        _label(config.get("apiModel"), "apiModel")
    if spec["driver"] in ("lm-eval", "ifbench", "evalplus", "bfcl"):
        _endpoint(config)
    if spec.get("gated") and s.get("gatedDataAccepted") is not True:
        raise ValueError("Dataset access terms must be accepted before running this gated benchmark")
    if "apiKeyEnv" in s and not re.fullmatch(r"[A-Z][A-Z0-9_]{0,99}", str(s["apiKeyEnv"])):
        raise ValueError("apiKeyEnv must name an environment variable, not contain a key")


def preflight(benchmark_id, config):
    """Return prerequisite issues without running a model, pulling or installing.

    The returned resolved block identifies the installed task definitions. A
    frozen plan can copy its taskDefinitionsSha256 into settings to reject drift.
    Readiness does not certify endpoint availability or benchmark equivalence.
    """
    try:
        spec = _spec(benchmark_id)
    except ValueError as e:
        return {"ready": False, "requirements": [], "issues": [str(e)], "resolved": {}}
    issues, resolved = [], {"driver": spec["driver"], "executionMode": spec["executionMode"]}
    try:
        s = _settings(config)
        _common_validate(config, spec)
        driver = spec["driver"]
        if driver in SPEC["frameworks"] and not SPEC["frameworks"][driver].get("sourceCheckout"):
            python = _python(s)
            observed = _probe_install(python, driver)
            resolved["frameworkVersion"] = observed["version"]
            resolved["pythonExecutable"] = python
            resolved["environmentSha256"] = observed.get("environmentSha256")
            resolved["environmentDistributionCount"] = observed.get("environmentDistributionCount")
        if driver == "lm-eval":
            tasks = s.get("tasks", spec["defaultTasks"])
            if not isinstance(tasks, list) or not tasks or len(tasks) > 32 or len(tasks) != len(set(tasks)):
                raise ValueError("Select distinct explicit upstream tasks")
            if any(task not in spec["allowedTasks"] for task in tasks):
                raise ValueError("Task is outside this benchmark's allowlisted protocol family")
            missing = sorted(set(tasks) - set(observed.get("tasks", [])))
            if missing:
                raise ValueError("Installed upstream task registry does not contain: " + ", ".join(missing))
            task_hash = observed["taskDefinitionsSha256"]
            if s.get("taskDefinitionsSha256", task_hash) != task_hash:
                raise ValueError("Installed task definitions changed since the plan was frozen")
            resolved.update(tasks=tasks, taskDefinitionsSha256=task_hash)
            if s.get("tokenizer") is not None:
                tokenizer, identity = _tokenizer_info(s["tokenizer"])
                if s.get("tokenizerSha256") is not None and s["tokenizerSha256"] != identity.get("sha256"):
                    raise ValueError("Prepared tokenizer source changed since its content identity was frozen")
                resolved.update(tokenizerIdentity=identity, tokenizerResolvedPath=tokenizer)
            if spec["executionMode"] == "likelihood":
                if s.get("supportsPromptLogprobs") is not True:
                    raise ValueError("ARC likelihood requires explicit prompt-logprob and token-ID support; a chat-only endpoint is not compatible")
                if "tokenizerIdentity" not in resolved:
                    raise ValueError("ARC likelihood requires a matching tokenizer")
            if benchmark_id in ("upstream-ruler", "upstream-longbench"):
                capacity = _integer(s.get("contextTokens"), "declared contextTokens", 1024, 8388608)
                if benchmark_id == "upstream-ruler":
                    if "tokenizerIdentity" not in resolved:
                        raise ValueError("RULER requires a matching tokenizer")
                    lengths = s.get("sequenceLengths", [4096])
                    if not isinstance(lengths, list) or not 1 <= len(lengths) <= 12:
                        raise ValueError("RULER sequenceLengths must list 1–12 lengths")
                    for length in lengths:
                        _integer(length, "RULER sequence length", 1024, 8388608)
                        if length + s.get("maxOutputTokens", 1024) > capacity:
                            raise ValueError("Requested RULER length plus output reserve exceeds declared context capacity")
                elif s.get("truncationPolicy") != "upstream-recorded":
                    raise ValueError("LongBench requires truncationPolicy='upstream-recorded'; scores retain upstream truncation configuration")
            if benchmark_id == "upstream-gpqa" and not (os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN") or s.get("gatedDataCached") is True):
                raise ValueError("GPQA requires Hugging Face authentication or an explicitly prepared gated cache")
        elif driver == "ifbench":
            root = _git_checkout(s, "run_eval.py")
            data = _pinned_file(s)
            if root not in data.parents:
                raise ValueError("IFBench data must be tracked inside the pinned upstream checkout")
            _small_command(["git", "ls-files", "--error-unmatch", data.relative_to(root).as_posix()], root)
            rows = _read_jsonl(data)
            _task_ids([row.get("key", i) for i, row in enumerate(rows)])
            if any(not isinstance(r.get("prompt"), str) or not isinstance(r.get("instruction_id_list"), list) for r in rows):
                raise ValueError("Expected original IFBench prompt/constraint JSONL")
            if len({r["prompt"] for r in rows}) != len(rows):
                raise ValueError("Duplicate IFBench prompts cannot be matched by the upstream scorer")
            _python(s)
            resolved.update(checkoutRevision=s["checkoutRevision"], datasetSha256=s["datasetSha256"], originalCount=len(rows))
        elif driver == "evalplus":
            dataset = s.get("dataset", "humaneval")
            if dataset not in ("humaneval", "mbpp"):
                raise ValueError("EvalPlus dataset must be humaneval or mbpp")
            rows = _read_jsonl(_pinned_file(s))
            ids = _task_ids([r.get("task_id") for r in rows])
            if any(not task.startswith("HumanEval/" if dataset == "humaneval" else "Mbpp/") for task in ids):
                raise ValueError("EvalPlus task ID prefix does not match selected dataset")
            if len(rows) != (164 if dataset == "humaneval" else 378):
                raise ValueError("Provide the complete pinned upstream dataset; diagnostic selection is applied explicitly by Harnessary")
            _docker_image(s)
            resolved.update(dataset=dataset, datasetSha256=s["datasetSha256"], originalCount=len(rows))
        elif driver == "livecodebench":
            _docker_image(s)
            samples = _read_json(_pinned_file(s, "samplesFile", "samplesSha256"))
            if s.get("variant", "full") != "full":
                raise ValueError("LiveCodeBench scoring uses the complete pinned release/date window; diagnostic task slicing is not supported by its official custom evaluator")
            expected = _task_ids(s.get("expectedTaskIds"))
            if not isinstance(samples, list) or any(not isinstance(x, dict) for x in samples):
                raise ValueError("LiveCodeBench samples must be a JSON list with question_id and code_list")
            ids = _task_ids([x.get("question_id") for x in samples])
            if set(ids) != set(expected):
                raise ValueError("Supplied generations differ from expectedTaskIds")
            if any(not isinstance(x.get("code_list"), list) or not x["code_list"] or any(not isinstance(code, str) for code in x["code_list"]) for x in samples):
                raise ValueError("Each LiveCodeBench question requires code_list strings")
            release = s.get("releaseVersion")
            if not isinstance(release, str) or not re.fullmatch(r"release_v[1-9][0-9]*", release):
                raise ValueError("Pin releaseVersion (for example release_v6); moving latest is refused")
            for key in ("startDate", "endDate"):
                if not isinstance(s.get(key), str):
                    raise ValueError("LiveCodeBench requires an explicit date window")
                dt.date.fromisoformat(s[key])
            if s["startDate"] > s["endDate"]:
                raise ValueError("Invalid LiveCodeBench date window")
            resolved.update(releaseVersion=release, expectedCount=len(expected), stage="scoring-only")
        elif driver == "bfcl":
            model = _label(s.get("bfclModel"), "registered BFCL model handler")
            if model not in observed.get("models", []):
                raise ValueError("bfclModel is not registered in the pinned upstream model registry")
            model_info = observed["models"][model]
            if not isinstance(model_info, dict) or model_info.get("supportsRemoteEndpoint") is not True:
                raise ValueError("BFCL requires a registered OSSHandler that uses the configured remote endpoint")
            if model_info.get("apiModel") != config["apiModel"]:
                raise ValueError("BFCL registered API model differs from this recipe's apiModel; use the exact served model name")
            categories = s.get("testCategories", ["all"])
            if not isinstance(categories, list) or not categories or len(categories) > 32:
                raise ValueError("Explicit BFCL testCategories are required")
            for category in categories:
                if not re.fullmatch(r"[a-z][a-z0-9_]{0,79}", str(category)):
                    raise ValueError("Invalid BFCL category")
            if s.get("variant", "full") == "full" and categories != ["all"]:
                raise ValueError("BFCL full requires all categories; use diagnostic for a category selection")
            if s.get("variant") == "diagnostic" and categories == ["all"]:
                raise ValueError("BFCL diagnostic requires an explicit non-all category selection")
            resolved.update(bfclModel=model, apiModel=model_info["apiModel"], modelHandler=model_info["handler"], testCategories=categories)
        elif driver == "harbor":
            root = Path(s.get("taskPath", "")).expanduser().resolve()
            expected = _task_ids(s.get("expectedTaskIds"))
            if any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.\-]{0,199}", item) for item in expected):
                raise ValueError("Harbor task names must be simple directory names")
            observed_hash = _tree_hash(root)
            if s.get("taskBundleSha256") != observed_hash:
                raise ValueError("taskBundleSha256 must pin every local task-bundle file")
            available = sorted(p.parent.name for p in root.glob("*/task.toml"))
            if set(available) != set(expected):
                raise ValueError("Task bundle directories differ from expectedTaskIds")
            _label(s.get("agent"), "registered Harbor agent")
            if ":" in s["agent"] or "/" in s["agent"]:
                raise ValueError("Use a registered Harbor agent name, not a Python import path")
            _label(s.get("taskSetRevision"), "task-set revision")
            _integer(s.get("trials", 1), "trials", 1, 20)
            if not shutil.which("docker"):
                raise ValueError("Docker is required for local Harbor environments")
            _small_command(["docker", "info", "--format", "{{.ServerVersion}}"])
            if benchmark_id == "upstream-gaia" and s.get("split") != "validation":
                raise ValueError("GAIA adapter supports public validation tasks only")
            if benchmark_id == "upstream-webarena" and s.get("environmentResetPrepared") is not True:
                raise ValueError("Prepare isolated websites and their reset policy for WebArena")
            resolved.update(taskBundleSha256=observed_hash, expectedCount=len(expected), scope="configured-task-set")
        elif driver == "tau":
            checkout = _git_checkout(s, "src/tau2/cli.py")
            python = _python(s)
            help_text = _small_command([python, "-c", _TAU_ENTRY_SCRIPT, str(checkout), "run", "--help"], checkout)
            for flag in ("--domain", "--agent-llm", "--user-llm", "--task-ids", "--num-trials", "--max-concurrency", "--save-to", "--seed"):
                if flag not in help_text:
                    raise ValueError("Pinned Sierra checkout does not support the required text CLI contract: " + flag)
            _label(s.get("domain"), "tau domain")
            _label(s.get("userModel"), "tau user simulator model")
            _label(s.get("taskSetRevision"), "tau task-set revision")
            bundle = Path(s.get("dataRoot", "")).expanduser().resolve()
            bundle_hash = _tree_hash(bundle)
            if s.get("taskBundleSha256") != bundle_hash:
                raise ValueError("taskBundleSha256 must pin the prepared Sierra dataRoot")
            expected = _task_ids(s.get("expectedTaskIds"))
            if any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:\-]{0,199}", item) for item in expected):
                raise ValueError("Tau task IDs must be simple identifiers, not CLI options")
            _integer(s.get("trials", 1), "trials", 1, 20)
            if s.get("simulatorCostsAccepted") is not True:
                raise ValueError("Configure simulatorCostsAccepted after reviewing user-simulator/judge calls in the plan")
            resolved.update(expectedCount=len(expected), scope="declared-task-ids", checkoutRevision=s["checkoutRevision"],
                            taskBundleSha256=bundle_hash, pythonExecutable=python, supportsBenchmarkSelection="--benchmark" in help_text,
                            supportsAutoResume="--auto-resume" in help_text)
        return {"ready": True, "requirements": list(spec["requirements"]), "issues": [], "resolved": resolved}
    except (ValueError, OSError, TypeError, KeyError, json.JSONDecodeError) as e:
        issues.append(str(e))
    return {"ready": False, "requirements": list(spec["requirements"]), "issues": issues, "resolved": resolved}


def _environment(config):
    # Credentials travel in environment variables only. Neither the values nor
    # the full inherited environment are included in commands/receipts.
    env = os.environ.copy()
    s = _settings(config)
    key_name = s.get("apiKeyEnv", "OPENAI_API_KEY")
    env["OPENAI_API_KEY"] = (os.environ.get(key_name, "EMPTY") if "apiKeyEnv" in s else
                             os.environ.get("HARNESSARY_MODEL_API_KEY") or os.environ.get("OPENAI_API_KEY") or "EMPTY")
    env["PYTHONUNBUFFERED"] = "1"
    env["TOKENIZERS_PARALLELISM"] = "false"
    env["HF_HUB_DISABLE_TELEMETRY"] = "1"
    env["WANDB_MODE"] = "disabled"
    return env


def _terminate_tree(process):
    """Terminate only this subprocess tree, retaining the suite's process group.

    Root orchestration can therefore also terminate the whole cell group. Docker
    daemons are outside that group and have separate named-container cleanup.
    """
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            process.kill()
        return
    children = []
    try:
        raw = subprocess.run(["ps", "-eo", "pid=,ppid="], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=3, check=False).stdout
        pairs = [tuple(map(int, line.split())) for line in raw.splitlines() if len(line.split()) == 2]
        parents = {process.pid}
        while True:
            new = {pid for pid, ppid in pairs if ppid in parents and pid not in parents}
            if not new:
                break
            children.extend(sorted(new))
            parents |= new
    except (OSError, subprocess.TimeoutExpired, ValueError):
        pass
    for pid in [*reversed(children), process.pid]:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass
    for pid in [*reversed(children), process.pid]:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def _run_command(argv, cwd, env, log_path, timeout_seconds, max_log_bytes):
    """Run a fixed argument vector with bounded logs, deadline and tree cleanup."""
    start = time.monotonic()
    process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    overflow = threading.Event()
    io_error = []

    def drain():
        try:
            with Path(log_path).open("xb") as out:
                try:
                    os.chmod(log_path, 0o600)
                except OSError:
                    pass
                written = 0
                private_values = [value.encode() for name, value in env.items()
                                  if value and value != "EMPTY" and (name.endswith("API_KEY") or name in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN"))]
                pending = b""
                keep = max((len(value) for value in private_values), default=1) - 1
                while True:
                    block = process.stdout.read(16384)
                    if not block:
                        break
                    written += len(block)
                    pending += block
                    for value in private_values:
                        pending = pending.replace(value, b"[REDACTED]")
                    if len(pending) > keep:
                        safe, pending = (pending[:-keep], pending[-keep:]) if keep else (pending, b"")
                        room = max(0, max_log_bytes - out.tell())
                        out.write(safe[:room])
                    if written > max_log_bytes:
                        overflow.set()
                        _terminate_tree(process)
                        break
                for value in private_values:
                    pending = pending.replace(value, b"[REDACTED]")
                out.write(pending[:max(0, max_log_bytes - out.tell())])
                out.flush()
                os.fsync(out.fileno())
        except (OSError, ValueError) as e:
            io_error.append(type(e).__name__)
            _terminate_tree(process)

    thread = threading.Thread(target=drain, daemon=True)
    thread.start()
    timed_out = False
    try:
        process.wait(timeout=max(0.01, timeout_seconds))
    except subprocess.TimeoutExpired:
        timed_out = True
        _terminate_tree(process)
    except BaseException:
        _terminate_tree(process)
        raise
    finally:
        thread.join(timeout=3)
        if thread.is_alive():
            _terminate_tree(process)
            thread.join(timeout=2)
        if process.stdout:
            process.stdout.close()
    status = "timed-out" if timed_out else "output-limit" if overflow.is_set() else "log-error" if io_error else "completed" if process.returncode == 0 else "failed"
    return {"status": status, "exitCode": process.returncode,
            "elapsedSeconds": round(time.monotonic() - start, 6), "logTruncated": overflow.is_set()}


def _lm_command(spec, config, root):
    s = _settings(config)
    tasks = s.get("tasks", spec["defaultTasks"])
    likelihood = spec["executionMode"] == "likelihood"
    backend = "local-completions" if likelihood else "local-chat-completions"
    args = {"model": config["apiModel"], "base_url": _endpoint(config) + ("/completions" if likelihood else "/chat/completions"),
            "num_concurrent": s.get("concurrency", 1), "max_retries": 0,
            "timeout": s.get("requestTimeoutSeconds", 300), "tokenized_requests": likelihood}
    if s.get("tokenizer"):
        args["tokenizer"] = _tokenizer_info(s["tokenizer"])[0]
    if s.get("contextTokens"):
        args["max_length"] = _integer(s["contextTokens"], "contextTokens", 1024, 8388608)
    model_args = ",".join(key + "=" + (str(value) if type(value) is not bool else str(value)) for key, value in args.items())
    command = ["run", "--model", backend, "--model_args", model_args, "--tasks", ",".join(tasks),
               "--batch_size", "1", "--seed", str(_integer(s.get("seed", 0), "seed", 0, 2147483647)),
               "--output_path", str(root / "results"), "--log_samples",
               "--use_cache", str(Path(os.environ.get("HARNESSARY_CHECKPOINT_DIR", root)) / "lm-eval-responses")]
    if not likelihood:
        command += ["--apply_chat_template"]
    if s.get("variant", "full") == "diagnostic":
        command += ["--limit", str(s["limit"])]
    if "maxOutputTokens" in s:
        if likelihood:
            raise ValueError("Autoregressive output caps do not apply to likelihood scoring")
        command += ["--gen_kwargs", "max_gen_toks=" + str(_integer(s["maxOutputTokens"], "maxOutputTokens", 1, 131072))]
    if spec["id"] == "upstream-ruler":
        command += ["--metadata", json.dumps({"max_seq_lengths": s.get("sequenceLengths", [4096])}, separators=(",", ":"))]
    return _entry(_python(s), "lm-eval", command)


def _only_file(root, pattern, predicate=None):
    paths = sorted(p for p in Path(root).rglob(pattern) if p.is_file() and (predicate is None or predicate(p)))
    if len(paths) != 1:
        raise ValueError(f"Expected one {pattern} artifact, found {len(paths)}")
    return paths[0]


LM_EVAL_NORMALIZATION_VERSION = "lm-eval-aggregate-v2"
_LM_RESULT_METADATA = frozenset(("name", "alias", "sample_len", "sample_count"))


def _lm_version(value):
    if not (_number(value) or isinstance(value, str) and 0 < len(value) <= 128):
        raise ValueError("Invalid upstream task version")
    return value


def _lm_metadata(task, values, documents):
    """Validate native result metadata without treating counts as scores."""
    if not isinstance(values, dict) or any(not isinstance(key, str) for key in values):
        raise ValueError("Invalid upstream task result")
    if "name" in values and values["name"] != task:
        raise ValueError("Upstream result name differs from its task identity")
    if "alias" in values and (not isinstance(values["alias"], str) or len(values["alias"]) > 500):
        raise ValueError("Invalid upstream task alias")
    if "sample_len" in values and _integer(values["sample_len"], "sample_len", 1, 10000000) != documents:
        raise ValueError("Upstream sample_len differs from document coverage")
    counts = values.get("sample_count", {})
    if not isinstance(counts, dict):
        raise ValueError("Invalid upstream per-metric sample_count")
    for key, count in counts.items():
        if not isinstance(key, str) or key not in values or key in _LM_RESULT_METADATA or "_stderr" in key:
            raise ValueError("Upstream sample_count references an unknown score")
        _integer(count, "metric sample count", 1, 100000000)
    return {key: copy.deepcopy(value) for key, value in values.items() if key in _LM_RESULT_METADATA}


def parse_lm_eval(report, tasks, variant="full", limit=None):
    """Normalize the pinned native aggregate without changing native scores.

    Document coverage and metric denominators are separate: instruction-level
    IFEval scores do not acquire a prompt-count denominator. Native group scores
    are preserved, never reconstructed from an unweighted mean of leaf scores.
    """
    if not isinstance(report, dict) or not isinstance(report.get("results"), dict) or not isinstance(report.get("versions"), dict):
        raise ValueError("Expected upstream lm-eval results and versions")
    if report.get("lm_eval_version", SPEC["frameworks"]["lm-eval"]["version"]) != SPEC["frameworks"]["lm-eval"]["version"]:
        raise ValueError("Unsupported upstream lm-eval aggregate version")
    if not isinstance(tasks, list) or not tasks or len(tasks) > 256 or any(not isinstance(task, str) or not _LABEL.fullmatch(task) for task in tasks) or len(set(tasks)) != len(tasks):
        raise ValueError("Expected bounded unique upstream task identities")
    if variant not in ("full", "diagnostic"):
        raise ValueError("Unknown upstream aggregate scope")
    if variant == "diagnostic":
        _integer(limit, "diagnostic limit", 1, 10000000)
    config = report.get("config") or {}
    if not isinstance(config, dict):
        raise ValueError("Invalid upstream evaluation configuration")
    recorded_limit = config.get("limit")
    if variant == "full" and recorded_limit is not None:
        raise ValueError("Upstream report applies a limit to a requested full run")
    if variant == "diagnostic" and (not _number(recorded_limit) or recorded_limit != limit):
        raise ValueError("Upstream report does not match the diagnostic limit")
    samples = report.get("n-samples") or {}
    group_map = report.get("group_subtasks") or {}
    groups = report.get("groups") or {}
    configs = report.get("configs") or {}
    if any(not isinstance(value, dict) for value in (samples, group_map, groups, configs)):
        raise ValueError("Invalid upstream task coverage or group metadata")
    expected_leaves = set()
    selected_groups = set()

    def leaves(name, seen=None):
        seen = set() if seen is None else seen
        if name in seen:
            raise ValueError("Cyclic upstream task group")
        children = group_map.get(name)
        if children:
            if not isinstance(children, list) or len(children) > 512 or any(not isinstance(child, str) or not _LABEL.fullmatch(child) for child in children) or len(set(children)) != len(children):
                raise ValueError("Invalid upstream task group")
            selected_groups.add(name)
            out = set()
            for child in children:
                nested = leaves(child, seen | {name})
                if out & nested:
                    raise ValueError("Upstream task group repeats a leaf task")
                out |= nested
            return out
        if children is not None and children != []:
            raise ValueError("Invalid upstream task group")
        return {name}

    for task in tasks:
        expected_leaves |= leaves(task)
    if any(task not in report["results"] for task in expected_leaves):
        raise ValueError("Upstream report is missing a requested task or group")
    metrics, coverage, versions, metadata, denominators, group_coverage = [], {}, {}, {}, {}, {}

    def append_metrics(task, values, documents, group=False):
        metadata[task] = _lm_metadata(task, values, documents)
        task_config = configs.get(task, {})
        if not isinstance(task_config, dict) or "task" in task_config and task_config["task"] != task:
            raise ValueError("Upstream configuration task identity differs")
        declared = task_config.get("metric_list")
        if declared is not None:
            if not isinstance(declared, list) or any(not isinstance(row, dict) or not isinstance(row.get("metric"), str) for row in declared):
                raise ValueError("Invalid upstream declared metric list")
            declared = {row["metric"] for row in declared}
        found = 0
        for key, value in sorted(values.items()):
            if key in _LM_RESULT_METADATA:
                continue
            if len(key) > 160 or not re.fullmatch(r"[A-Za-z0-9_@., /+\-]+", key):
                raise ValueError("Invalid upstream metric name")
            metric_name, separator, metric_filter = key.partition(",")
            score_name = metric_name.removesuffix("_stderr")
            if declared is not None and score_name not in declared:
                raise ValueError("Upstream metric is absent from the task definition")
            if value in (None, "N/A", "nan"):
                value = None
            if value is not None and not _number(value):
                raise ValueError("Invalid upstream metric value")
            score_key = score_name + (separator + metric_filter if separator else "")
            instruction_score = score_name.startswith("inst_level_")
            count = values.get("sample_count", {}).get(score_key)
            if count is not None and not instruction_score and count != documents:
                raise ValueError("Upstream " + ("group " if group else "") + "metric count differs from document coverage")
            if count is None and not instruction_score:
                count = documents
            identifier = task + "/" + key
            denominators[identifier] = {"unit": "instructions" if instruction_score else "documents", "count": count,
                                       "documentCount": documents, "source": "native sample_count" if score_key in values.get("sample_count", {}) else "unknown" if instruction_score else "validated document coverage"}
            method = "lm-eval reported aggregate; exact task/version and sample coverage retained"
            if group:
                method = "lm-eval reported native group aggregate; exact task/version and metric sample coverage retained"
            if instruction_score:
                method = "lm-eval reported instruction-level aggregate; instruction denominator " + ("reported" if count is not None else "unavailable") + "; document coverage retained separately"
            metrics.append(_metric(identifier, value, "native score", method, count))
            found += 1
        if not found:
            raise ValueError("Upstream task result has no metrics")

    for task in sorted(expected_leaves):
        values = report["results"][task]
        counts = samples.get(task)
        if not isinstance(values, dict) or not isinstance(counts, dict):
            raise ValueError("Missing task metrics or original/effective sample counts")
        n = _integer(counts.get("effective"), "effective sample count", 1, 10000000)
        total = _integer(counts.get("original"), "original sample count", 1, 10000000)
        if task in _LM_KNOWN_COUNTS and total != _LM_KNOWN_COUNTS[task]:
            raise ValueError("Upstream original sample count differs from the pinned recognized task: " + task)
        if n > total or (variant == "full" and n != total) or (variant == "diagnostic" and n != min(limit, total)):
            raise ValueError("Upstream task coverage differs from the selected full/diagnostic scope")
        if task not in report["versions"]:
            raise ValueError("Upstream task version is missing")
        versions[task] = _lm_version(report["versions"][task])
        coverage[task] = {"effective": n, "original": total}
        append_metrics(task, values, n)
    for task in tasks:
        if task in _LM_KNOWN_COUNTS and sum(coverage[leaf]["original"] for leaf in leaves(task)) != _LM_KNOWN_COUNTS[task]:
            raise ValueError("Upstream task-group population differs from the pinned recognized protocol: " + task)
    for task in sorted(selected_groups):
        values, alternate = report["results"].get(task), groups.get(task)
        if values is None:
            values = alternate
        elif alternate is not None and _canonical(values) != _canonical(alternate):
            raise ValueError("Conflicting native upstream group aggregates")
        if values is None:
            continue  # An aggregate missing upstream is not synthesized.
        if task not in report["versions"]:
            raise ValueError("Upstream group version is missing")
        versions[task] = _lm_version(report["versions"][task])
        members = leaves(task)
        counts = {key: sum(coverage[leaf][key] for leaf in members) for key in ("effective", "original")}
        if task in samples and samples[task] != counts:
            raise ValueError("Upstream group coverage differs from its leaves")
        group_coverage[task] = {**counts, "leaves": sorted(members)}
        append_metrics(task, values, counts["effective"], group=True)
    if not metrics or len(metrics) > 512:
        raise ValueError("Expected a bounded nonempty upstream metric set")
    provenance = {"taskVersions": versions, "coverage": coverage, "fewshot": report.get("n-shot", {}),
                  "normalizationVersion": LM_EVAL_NORMALIZATION_VERSION, "groupCoverage": group_coverage,
                  "taskMetadata": metadata, "metricDenominators": denominators,
                  "higherIsBetter": report.get("higher_is_better", {}),
                  "upstreamConfigSha256": _sha(_canonical(report.get("configs", {}))),
                  "upstreamAggregateSha256": _sha(_canonical(report))}
    return metrics, [], provenance


def parse_evalplus(report, expected_ids):
    rows = report.get("eval") if isinstance(report, dict) else None
    if not isinstance(rows, dict) or set(rows) != set(expected_ids):
        raise ValueError("EvalPlus result task IDs differ from the frozen schedule")
    attempts = []
    for task in expected_ids:
        samples = rows[task]
        if not isinstance(samples, list) or len(samples) != 1 or not isinstance(samples[0], dict):
            raise ValueError("This EvalPlus protocol requires exactly one greedy sample per task")
        row = samples[0]
        base, plus = row.get("base_status"), row.get("plus_status")
        valid_states = {"pass", "fail", "timeout"}
        if base not in valid_states or plus not in valid_states:
            raise ValueError("Missing or unsupported EvalPlus test status")
        attempts.append({"taskId": task, "status": "scored", "basePassed": base == "pass",
                         "passed": base == plus == "pass", "elapsedSeconds": None})
    n = len(attempts)
    method = "one greedy sample; upstream recorded test outcomes; all frozen task IDs"
    return [_metric("base/pass@1", sum(a["basePassed"] for a in attempts) / n, "fraction", method, n),
            _metric("plus/pass@1", sum(a["passed"] for a in attempts) / n, "fraction", method, n)], attempts, {"datasetHashReported": report.get("hash"), "sampleCount": n}


def parse_ifbench(strict_rows, loose_rows, expected_prompts):
    metrics = []
    by_mode = {}
    for mode, rows in (("strict", strict_rows), ("loose", loose_rows)):
        if len(rows) != len(expected_prompts) or [r.get("prompt") for r in rows] != expected_prompts:
            raise ValueError("IFBench scored prompt order differs from the frozen selection")
        if any(type(r.get("follow_all_instructions")) is not bool or not isinstance(r.get("follow_instruction_list"), list) or not r["follow_instruction_list"] or any(type(x) is not bool for x in r["follow_instruction_list"]) for r in rows):
            raise ValueError("Unsupported IFBench verifier output")
        instructions = [flag for row in rows for flag in row["follow_instruction_list"]]
        metrics += [_metric("prompt_level_" + mode, sum(r["follow_all_instructions"] for r in rows) / len(rows), "fraction", "official IFBench verifier; all selected prompts", len(rows)),
                    _metric("instruction_level_" + mode, sum(instructions) / len(instructions), "fraction", "official IFBench verifier; all selected instructions", len(instructions))]
        by_mode[mode] = rows
    attempts = [{"taskOrdinal": i, "status": "scored", "passed": loose_rows[i]["follow_all_instructions"],
                 "strictPassed": strict_rows[i]["follow_all_instructions"], "elapsedSeconds": None} for i in range(len(expected_prompts))]
    return metrics, attempts, {"sampleCount": len(expected_prompts)}


def parse_livecodebench(report, expected_ids):
    if not isinstance(report, list) or not report or not isinstance(report[0], dict):
        raise ValueError("Expected LiveCodeBench metrics tuple/list")
    values = report[0]
    scores = {key: value for key, value in values.items() if re.fullmatch(r"pass@[1-9][0-9]*", key)}
    if not scores or any(not _number(v) or not 0 <= v <= 1 for v in scores.values()):
        raise ValueError("LiveCodeBench did not produce recognized fraction pass@k metrics")
    return [_metric(k, v, "fraction", "official LiveCodeBench scorer; supplied generations; scoring time excludes generation", len(expected_ids)) for k, v in sorted(scores.items())], [], {"sampleCount": len(expected_ids)}


def parse_harbor(trial_reports, expected_ids, trials=1, scorer="reward"):
    expected = {task: [] for task in expected_ids}
    for report in trial_reports:
        task = report.get("task_name")
        if task not in expected:
            raise ValueError("Unplanned Harbor task result")
        expected[task].append(report)
    attempts = []
    for task in expected_ids:
        observed = expected[task]
        if len(observed) > trials:
            raise ValueError("Harbor returned more attempts than the frozen trial schedule")
        for index in range(trials):
            if index >= len(observed):
                attempts.append({"taskId": task, "trial": index + 1, "status": "missing", "reward": None, "passed": False, "elapsedSeconds": None})
                continue
            row = observed[index]
            vr = row.get("verifier_result") or {}
            rewards = vr.get("rewards")
            reward = rewards.get(scorer) if isinstance(rewards, dict) else vr.get("reward") if scorer == "reward" else None
            if reward is not None and (not _number(reward) or not 0 <= reward <= 1):
                raise ValueError("Only explicit unit-interval Harbor rewards are supported")
            status = "error" if row.get("exception_info") else "scored" if reward is not None else "unscored"
            elapsed = None
            try:
                if row.get("started_at") and row.get("finished_at"):
                    elapsed = (dt.datetime.fromisoformat(row["finished_at"].replace("Z", "+00:00")) - dt.datetime.fromisoformat(row["started_at"].replace("Z", "+00:00"))).total_seconds()
                    if elapsed < 0:
                        raise ValueError("Negative trial duration")
            except (ValueError, TypeError):
                raise ValueError("Invalid Harbor trial timestamps") from None
            attempts.append({"taskId": task, "trial": index + 1, "status": status, "reward": reward if status == "scored" else None,
                             "passed": status == "scored" and reward == 1, "elapsedSeconds": elapsed,
                             "taskChecksum": row.get("task_checksum"),
                             "agentInfo": {key: str(value)[:200] for key, value in (row.get("agent_info") or {}).items() if key in ("name", "version")}})
    n = len(attempts)
    if not any(a["status"] == "scored" for a in attempts):
        raise ValueError("No Harbor trial produced a verifiable reward")
    complete = all(a["status"] == "scored" for a in attempts)
    metrics = [_metric("task_success", 100 * sum(a["passed"] for a in attempts) / n, "%", "configured Harbor verifier reward equals 1; all scheduled attempts including errors/missing", n),
               _metric("mean_reward", sum(a["reward"] or 0 for a in attempts) / n, "fraction", "configured unit-interval verifier reward; unscored attempts contribute zero", n)]
    return metrics, attempts, {"sampleCount": n, "coverageComplete": complete, "scope": "configured-task-set"}


def parse_tau(report, expected_ids, trials=1):
    rows = report.get("simulations") if isinstance(report, dict) else report
    if not isinstance(rows, list):
        raise ValueError("Expected tau simulation results")
    by_task = {task: [] for task in expected_ids}
    for row in rows:
        if not isinstance(row, dict) or str(row.get("task_id")) not in by_task:
            raise ValueError("Unexpected tau task in simulation artifact")
        by_task[str(row["task_id"])].append(row)
    attempts = []
    for task in expected_ids:
        if len(by_task[task]) > trials:
            raise ValueError("Too many tau trials for the frozen task schedule")
        for index in range(trials):
            row = by_task[task][index] if index < len(by_task[task]) else None
            reward = (row.get("reward_info") or {}).get("reward") if row else None
            if reward is not None and (not _number(reward) or not 0 <= reward <= 1):
                raise ValueError("Unsupported tau task reward")
            elapsed = row.get("duration") if row else None
            if elapsed is not None and (not _number(elapsed) or elapsed < 0):
                raise ValueError("Invalid tau simulation duration")
            attempts.append({"taskId": task, "trial": index + 1, "status": "scored" if reward is not None else "missing" if row is None else "unscored",
                             "reward": reward, "passed": reward == 1, "elapsedSeconds": elapsed})
    if not any(row["status"] == "scored" for row in attempts):
        raise ValueError("No tau simulation has a task reward")
    scores = {task: sum(row["passed"] for row in attempts if row["taskId"] == task) for task in expected_ids}
    metrics = []
    for k in sorted({1, trials}):
        value = sum(math.comb(count, k) / math.comb(trials, k) if count >= k else 0 for count in scores.values()) / len(scores)
        metrics.append(_metric("pass^" + str(k), value, "fraction", "all-k-success reliability estimator; scheduled trials, missing/unscored count as failure; not pass@k", len(scores)))
    return metrics, attempts, {"sampleCount": len(attempts), "coverageComplete": all(a["status"] == "scored" for a in attempts)}


def _parse_bfcl(path):
    raw = _file(path, 4 * 1024 * 1024).read_text(encoding="utf-8-sig")
    rows = list(csv.DictReader(raw.splitlines()))
    if len(rows) != 1:
        raise ValueError("Expected one model row in the isolated BFCL score file")
    row = rows[0]
    metrics = []
    for key, value in row.items():
        if not key or not re.fullmatch(r"[A-Za-z0-9_ @()./\-]{1,100}", key) or key.lower() in ("rank", "model", "organization", "license"):
            continue
        if value is None or value.strip() in ("", "N/A", "NA", "-", "nan"):
            continue
        try:
            v = float(value.strip().rstrip("%"))
        except ValueError:
            continue
        if not math.isfinite(v):
            raise ValueError("Non-finite BFCL score")
        metrics.append(_metric("bfcl/" + key, v, "native score", "official BFCL CSV aggregate; original column and units retained; no recomputation", None))
    if not metrics:
        raise ValueError("BFCL CSV contains no recognized numeric scores")
    return metrics, [], {"observedModelLabel": (row.get("Model") or row.get("model") or "unknown")[:300], "coverage": "upstream-reported"}


def _docker_command(root, settings, image, name, command, extra_env=None):
    if "," in str(root):
        raise ValueError("Container output path must not contain a comma")
    cpus = _integer(settings.get("containerCpus", 2), "containerCpus", 1, 64)
    memory = _integer(settings.get("containerMemoryMiB", 4096), "containerMemoryMiB", 256, 262144)
    args = ["docker", "run", "--rm", "--pull", "never", "--name", name,
            "--network", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--pids-limit", "256", "--cpus", str(cpus), "--memory", str(memory) + "m",
            "--mount", "type=bind,src=" + str(root) + ",dst=/work", "--workdir", "/work"]
    for key, value in (extra_env or {}).items():
        args += ["--env", key + "=" + value]
    return [*args, image, *command]


def _artifact_refs(root):
    artifacts, total = [], 0
    for path in sorted(Path(root).rglob("*")):
        if path.is_symlink():
            raise ValueError("Upstream emitted a symlink artifact; refused")
        if not path.is_file():
            continue
        size = path.stat().st_size
        total += size
        if size > MAX_ARTIFACT_BYTES or total > MAX_TOTAL_ARTIFACT_BYTES or len(artifacts) >= MAX_ARTIFACTS:
            raise ValueError("Upstream artifact set exceeds evidence limits")
        digest = hashlib.sha256()
        with path.open("rb") as f:
            for block in iter(lambda: f.read(1024 * 1024), b""):
                digest.update(block)
        suffix = path.suffix
        media = "application/json" if suffix == ".json" else "application/x-ndjson" if suffix == ".jsonl" else "text/plain" if suffix in (".log", ".csv", ".txt") else "application/octet-stream"
        artifacts.append({"path": path.relative_to(root).as_posix(), "sha256": digest.hexdigest(),
                          "bytes": size, "mediaType": media, "sensitivity": "private"})
    return artifacts


def _public_contribution_bytes(result):
    """Estimate the portion of a normalized publication occupied by this result."""
    fields = ("schemaVersion", "kind", "benchmarkId", "protocolVersion", "startedAt", "finishedAt",
              "settings", "metrics", "attempts", "artifacts", "status", "evidenceSummary")
    public = {key: result[key] for key in fields if key in result}
    return len(_canonical(public)) + len(_canonical(result["metrics"])) + len(_canonical(result["settings"]))


def _private_document(root, path, value):
    """Stream a complete private document; return its non-self-referential pin."""
    encoder = json.JSONEncoder(sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    digest, size = hashlib.sha256(), 0
    with path.open("xb") as stream:
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        for fragment in encoder.iterencode(value):
            raw = fragment.encode("utf-8")
            size += len(raw)
            if size > MAX_ARTIFACT_BYTES:
                raise ValueError("Complete private adapter document exceeds its byte limit")
            stream.write(raw)
            digest.update(raw)
    return {"path": path.relative_to(root).as_posix(), "sha256": digest.hexdigest(),
            "bytes": size, "mediaType": "application/json", "sensitivity": "private"}


def _metric_priority(metric, result):
    """Prefer existing native aggregates; never manufacture a new aggregate."""
    identifier = metric["id"]
    if identifier == "upstream_execution_time":
        return 0
    low = identifier.lower()
    if "stderr" in low or "standard_error" in low:
        return 4
    requested = result.get("settings", {}).get("resolved", {}).get("tasks", [])
    if any(identifier.startswith(task + "/") for task in requested):
        return 1
    if "/" not in identifier or any(word in low for word in ("overall", "aggregate", "macro", "micro", "mean_reward", "pass@", "pass^")):
        return 1
    return 2


def _compact_public_evidence(result, root):
    """Keep large native results reviewable without making a biased row sample.

    The private full report preserves *every* metric, attempt, artifact pointer,
    stage and provenance field. The public summary keeps native metric values
    and their original denominators, and explicitly discloses any metric-column
    selection. Private hashes identify bytes, not independent verification.
    """
    artifacts, attempts, metrics = result["artifacts"], result["attempts"], result["metrics"]
    safe_paths = all(isinstance(row.get("path"), str) and len(row["path"]) <= 500
                     and not row["path"].startswith("/") and "\\" not in row["path"]
                     and not any(part in ("", "..") for part in row["path"].split("/")) for row in artifacts)
    if (len(artifacts) <= MAX_PUBLIC_ARTIFACTS and len(attempts) <= MAX_PUBLIC_ATTEMPTS
            and len(metrics) <= MAX_PUBLIC_METRICS and safe_paths
            and _public_contribution_bytes(result) <= MAX_PUBLIC_CONTRIBUTION_BYTES):
        return result
    native_bytes = sum(row["bytes"] for row in artifacts)
    private_dir = Path(root) / "harnessary-upstream-evidence"
    private_dir.mkdir(mode=0o700)
    # Capture the unmodified report before replacing its publication fields.
    full = _private_document(root, private_dir / "full-result.json", result)
    index = _private_document(root, private_dir / "artifact-index.json", {
        "schemaVersion": 1, "format": "harnessary-upstream-artifact-index-v1",
        "benchmarkId": result["benchmarkId"], "artifactCount": len(artifacts),
        "totalBytes": native_bytes, "artifacts": artifacts,
    })
    if native_bytes + full["bytes"] + index["bytes"] > MAX_TOTAL_ARTIFACT_BYTES:
        raise ValueError("Native evidence plus its private indexes exceeds the total evidence byte limit")
    statuses = {}
    for row in attempts:
        status = row.get("status", "unknown")
        if not isinstance(status, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", status):
            status = "unknown"
        statuses[status] = statuses.get(status, 0) + 1
    # No arbitrary first-N attempts: a subset would invite a false denominator.
    result["attempts"] = []
    result["artifacts"] = [full, index]
    summary = {
        "format": "upstream-evidence-summary-v1", "detailMode": "private-artifacts",
        "attemptCount": len(attempts), "retainedAttemptCount": 0,
        "attemptStatusCounts": statuses,
        "passedAttemptCount": sum(row["passed"] for row in attempts) if attempts and all(type(row.get("passed")) is bool for row in attempts) else None,
        "metricCount": len(metrics), "retainedMetricCount": len(metrics),
        "nativeArtifactCount": len(artifacts), "nativeArtifactBytes": native_bytes,
        "fullResultSha256": full["sha256"], "artifactIndexSha256": index["sha256"],
        "verification": "Upstream-reported metrics; private artifact hashes identify bytes, not independent benchmark verification.",
    }
    result["evidenceSummary"] = summary
    ranked = sorted(range(len(metrics)), key=lambda i: (_metric_priority(metrics[i], result), i))
    keep = set(ranked[:MAX_PUBLIC_METRICS])
    while True:
        result["metrics"] = [metric for i, metric in enumerate(metrics) if i in keep]
        summary["retainedMetricCount"] = len(keep)
        if _public_contribution_bytes(result) <= MAX_PUBLIC_CONTRIBUTION_BYTES:
            break
        if len(keep) <= min(2, len(metrics)):
            raise ValueError("Stable upstream protocol settings exceed the bounded public record budget")
        # Remove the lowest-priority retained metric; preserve native values and
        # sampleSize for every surviving metric, including full aggregate scores.
        keep.remove(next(index for index in reversed(ranked) if index in keep))
    return result


class _StageFailure(Exception):
    def __init__(self, stage, status):
        self.status = status
        super().__init__(stage + " did not complete (" + status + "); inspect the private stage log")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _ifbench_generate(config, rows, root, deadline, checkpoint=None):
    s = _settings(config)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    responses, attempts = [], []
    headers = {"Content-Type": "application/json"}
    key = (os.environ.get(s["apiKeyEnv"]) if "apiKeyEnv" in s else
           os.environ.get("HARNESSARY_MODEL_API_KEY") or os.environ.get("OPENAI_API_KEY"))
    if key:
        headers["Authorization"] = "Bearer " + key
    cap = _integer(s.get("maxOutputTokens", 4096), "maxOutputTokens", 1, 131072)
    request_timeout = _integer(s.get("requestTimeoutSeconds", 180), "requestTimeoutSeconds", 1, 3600)
    delimiter = s.get("thinkEndToken")
    if delimiter is not None and (not isinstance(delimiter, str) or not 1 <= len(delimiter) <= 100):
        raise ValueError("Invalid explicitly configured thinkEndToken")
    for i, row in enumerate(rows):
        cache_key = ["ifbench-response-v1", i, row]
        retained = checkpoint.get(cache_key) if checkpoint else None
        if retained is not None:
            responses.append(retained["response"])
            attempts.append(retained["attempt"])
            checkpoint.progress("generation", len(responses), len(rows), requestCount=len(responses))
            continue
        if checkpoint:
            checkpoint.require_inference()
        if time.monotonic() >= deadline:
            raise _StageFailure("IFBench generation", "timed-out")
        payload = {"model": config["apiModel"], "messages": [{"role": "user", "content": row["prompt"]}],
                   "temperature": 0, "max_tokens": cap, "stream": False}
        start = time.monotonic()
        response, status = "", "completed"
        usage = {}
        try:
            req = urllib.request.Request(_endpoint(config) + "/chat/completions", data=_canonical(payload), headers=headers)
            with opener.open(req, timeout=min(request_timeout, max(0.01, deadline - time.monotonic()))) as incoming:
                raw = incoming.read(16 * 1024 * 1024 + 1)
            if len(raw) > 16 * 1024 * 1024:
                raise ValueError("Response exceeds byte limit")
            if key and key.encode() in raw:
                raise ValueError("Endpoint response contains a credential")
            data = json.loads(raw)
            response = data["choices"][0]["message"]["content"]
            if not isinstance(response, str):
                raise ValueError("Expected textual completion")
            usage = data.get("usage") or {}
            if delimiter is not None and delimiter in response:
                response = response.split(delimiter, 1)[1]
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            status = "failed"
        responses.append({"prompt": row["prompt"], "response": response})
        attempts.append({"taskId": str(row.get("key", i)), "status": status, "elapsedSeconds": round(time.monotonic() - start, 6),
                         "inputTokens": usage.get("prompt_tokens") if type(usage.get("prompt_tokens")) is int else None,
                         "outputTokens": usage.get("completion_tokens") if type(usage.get("completion_tokens")) is int else None})
        # Commit before progressing. A failed response remains a failed scheduled
        # attempt, never silently replaced with a new sample on resume.
        if checkpoint:
            checkpoint.put(cache_key, {"response": responses[-1], "attempt": attempts[-1]})
            checkpoint.progress("generation", len(responses), len(rows), requestCount=len(responses))
        with (root / "generation.jsonl").open("ab") as out:
            out.write(_canonical({**responses[-1], "measurement": attempts[-1]}) + b"\n")
            out.flush()
            os.fsync(out.fileno())
    _private_write(root / "responses.jsonl", b"".join(_canonical(r) + b"\n" for r in responses))
    if any(attempt["status"] != "completed" for attempt in attempts):
        raise _StageFailure("IFBench generation", "failed")
    return attempts


def _public_settings(spec, config, resolved):
    s = _settings(config)
    # Only explicit noncredential protocol settings are copied to the receipt.
    keys = ("variant", "limit", "seed", "concurrency", "timeoutSeconds", "maxOutputTokens", "requestTimeoutSeconds",
            "contextTokens", "sequenceLengths", "truncationPolicy", "thinkEndToken",
            "dataset", "datasetSha256", "containerImage", "containerCpus", "containerMemoryMiB",
            "checkoutRevision", "taskSetRevision", "taskBundleSha256", "trials",
            "domain", "userModel", "language", "benchmarkRelease", "releaseVersion", "startDate", "endDate",
            "fullTestCases", "testCategories", "scorer", "split", "depthSelection")
    result = {key: copy.deepcopy(s[key]) for key in keys if key in s}
    stable_resolved = {key: copy.deepcopy(value) for key, value in resolved.items()
                       if key not in ("pythonExecutable", "bfclModel", "apiModel", "modelHandler", "tokenizerResolvedPath", "tokenizerIdentity")}
    if s.get("tokenizer") is not None:
        result["tokenizer"] = copy.deepcopy(resolved.get("tokenizerIdentity") or _tokenizer_info(s["tokenizer"])[1])
    if s.get("expectedTaskIds") is not None:
        ids = _task_ids(s["expectedTaskIds"])
        result["taskSelection"] = {"count": len(ids), "sha256": _sha(_canonical(ids)), "ordered": True}
    result.update({"driver": spec["driver"], "executionMode": spec["executionMode"],
                   "variant": s.get("variant", "full"), "seed": s.get("seed", 0),
                   "concurrency": s.get("concurrency", 1),
                   "scope": "diagnostic" if s.get("variant") == "diagnostic" else "requested-full",
                   "source": spec["source"], "resolved": stable_resolved, "officialLeaderboardSubmission": False,
                   "measurementBoundary": "cumulative active adapter wall time across attempts; includes replay/preparation/grading, excludes pauses; not inference decode speed",
                   "executionTimingPolicy": "cumulative-active-attempts-v1"})
    if spec["driver"] in ("harbor", "tau"):
        result["scope"] = "diagnostic-configured-task-set" if s.get("variant") == "diagnostic" else "full-configured-task-set"
    if spec["driver"] == "evalplus":
        result["scope"] = "diagnostic-pinned-dataset" if s.get("variant") == "diagnostic" else "full-pinned-dataset"
    if spec["driver"] == "ifbench":
        result.update(maxOutputTokens=s.get("maxOutputTokens", 4096),
                      requestTimeoutSeconds=s.get("requestTimeoutSeconds", 180), temperature=0,
                      generationConcurrency=1)
    if spec["driver"] == "lm-eval":
        result["aggregateNormalization"] = LM_EVAL_NORMALIZATION_VERSION
    if spec.get("scopeNote"):
        result["scopeNote"] = spec["scopeNote"]
    if spec.get("stage"):
        result["stage"] = spec["stage"]
    if s.get("maxOutputTokens") is not None:
        result["generationBudgetOverride"] = True
    return result


def execute_upstream(benchmark_id, config, output_dir):
    """Execute a prepared upstream adapter and return honest normalized evidence.

    Failures retain raw private artifacts and stage receipts and never qualify
    as a completed benchmark. Incomplete agent coverage can retain conservative
    denominator-aware diagnostics. Command completion is not model task success.
    """
    spec = _spec(benchmark_id)
    check = preflight(benchmark_id, config)
    if not check["ready"]:
        raise ValueError("Upstream prerequisites: " + "; ".join(check["issues"]))
    root = Path(output_dir).expanduser().resolve()
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise ValueError("Upstream output directory must be new or empty")
    root.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(root, 0o700)
    except OSError:
        pass
    s = _settings(config)
    checkpoint = Checkpoint(benchmark_id, config)
    started_at = _now()
    start = time.monotonic()
    deadline = start + s.get("timeoutSeconds", 3600)
    result = {"schemaVersion": 1, "kind": "upstream", "benchmarkId": benchmark_id, "protocolVersion": "1",
              "startedAt": started_at, "finishedAt": started_at, "settings": _public_settings(spec, config, check["resolved"]),
              "metrics": [], "attempts": [], "artifacts": [], "status": "failed",
              "provenance": {"apiModel": config.get("apiModel"), "recipeId": config.get("recipeId"),
                             "configuredAgent": s.get("agent"), "configuredTokenizer": s.get("tokenizer"),
                             "expectedTaskIds": copy.deepcopy(s.get("expectedTaskIds")),
                             "inputSamplesSha256": s.get("samplesSha256"),
                             "resolved": copy.deepcopy(check["resolved"])}}
    stages, containers = [], []
    env = _environment(config)
    generation_stages = {"generate", "agent-and-verifier", "agent-and-simulator"}
    native_work = checkpoint.directory / "native-work" if checkpoint.enabled and spec["driver"] in ("harbor", "tau", "bfcl") else None
    native_poll = None
    if native_work:
        reject_symlinks(native_work, checkpoint.directory)
        native_work.mkdir(mode=0o700, exist_ok=True)

    def retain_native_work():
        if native_work and native_work.exists():
            target = root / "native-task-evidence"
            if target.exists():
                return
            total_bytes = 0
            for path in native_work.rglob("*"):
                if path.is_symlink():
                    raise ValueError("Symlink native checkpoint evidence refused")
                if path.is_file():
                    total_bytes += path.stat().st_size
            if total_bytes > MAX_TOTAL_ARTIFACT_BYTES:
                raise ValueError("Native checkpoint artifacts exceed evidence budget")
            shutil.copytree(native_work, target)

    def stage(name, argv, cwd=root, custom_env=None):
        # The snapshot is bound to the original cell/configuration, not its
        # temporary loopback gateway or attempt directory. Scorers can consume
        # completed generation without contacting a model.
        if name in generation_stages and checkpoint.restore_files(["stage", name], root):
            saved = checkpoint.get(["files", ["stage", name]])["metadata"]
            if saved is None:
                raise ValueError("Generation snapshot has no execution receipt")
            stages.append({**saved, "reusedFromCheckpoint": True})
            checkpoint.progress("scoring", cachedGenerationStages=sum(bool(r.get("reusedFromCheckpoint")) for r in stages))
            return
        if checkpoint.score_only and name in generation_stages:
            raise ValueError("Scoring-only mode requires a completed generation-stage checkpoint")
        checkpoint.progress("scoring" if name not in generation_stages and name != "evaluate" else "generation", stage=name)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise _StageFailure(name, "timed-out")
        log = root / ("stage-" + str(len(stages) + 1) + ".log")
        polling_done = threading.Event()
        def observe():
            while not polling_done.is_set():
                try:
                    native_poll()
                except (ValueError, OSError, KeyError, TypeError):
                    # Native files may be between writes. Final parsers and
                    # checkpoint hash validation remain the authority.
                    pass
                polling_done.wait(.5)
        observer = threading.Thread(target=observe, daemon=True) if native_poll else None
        if observer:
            observer.start()
        try:
            receipt = _run_command(argv, cwd, custom_env or env, log, remaining, s.get("maxLogBytes", 16 * 1024 * 1024))
        finally:
            polling_done.set()
            if observer:
                observer.join(timeout=2)
        receipt.update(name=name, argv=argv, log=log.relative_to(root).as_posix())
        stages.append(receipt)
        if receipt["status"] != "completed":
            raise _StageFailure(name, receipt["status"])
        if name in generation_stages:
            retain_native_work()
            checkpoint.save_files(["stage", name], root, receipt)

    gateway = None
    try:
        driver = spec["driver"]
        if checkpoint.enabled and driver in ("lm-eval", "evalplus"):
            total = spec.get("taskCount")
            if s.get("variant") == "diagnostic":
                total = min(total, s["limit"]) if type(total) is int and benchmark_id != "upstream-mmlu-pro" and s.get("limit") else None
            gateway = ResponseGateway(checkpoint, _endpoint(config), api_key=env["OPENAI_API_KEY"],
                                      timeout=s.get("requestTimeoutSeconds", 300), total=total,
                                      require_stable_identity=driver == "lm-eval" and spec["executionMode"] == "generation")
            if driver == "lm-eval":
                env["HARNESSARY_LM_CHECKPOINT_GATEWAY"] = "1"
            gateway.__enter__()
            config = {**config, "endpoint": gateway.url}
        elif checkpoint.score_only and driver not in ("ifbench", "livecodebench") and not checkpoint.enabled:
            raise ValueError("Scoring-only mode requires a retained checkpoint")
        result["provenance"]["checkpoint"] = {"enabled": checkpoint.enabled,
            "responseReplay": bool(gateway), "nativeResponseCache": driver == "lm-eval",
            "generationScoringSeparated": driver in ("ifbench", "evalplus", "bfcl", "livecodebench"),
            "resumeGranularity": "response" if driver in ("lm-eval", "ifbench", "evalplus") else "completed-native-trial" if driver in ("harbor", "tau", "bfcl") and native_work else "completed-generation-stage",
            "inFlightAgentTaskResume": False if driver in ("harbor", "tau", "bfcl") else None,
            "agentResumeNote": "Completed native trials survive; an unfinished trial may restart its environment" if driver in ("harbor", "tau", "bfcl") else None}
        if driver == "lm-eval":
            stage("evaluate", _lm_command(spec, config, root))
            path = _only_file(root / "results", "results*.json")
            metrics, attempts, details = parse_lm_eval(_read_json(path), check["resolved"]["tasks"], s.get("variant", "full"), s.get("limit"))
        elif driver == "ifbench":
            rows = _read_jsonl(_pinned_file(s))
            if s.get("variant") == "diagnostic":
                rows = rows[:s["limit"]]
            _private_write(root / "selected-data.jsonl", b"".join(_canonical(r) + b"\n" for r in rows))
            generation = _ifbench_generate(config, rows, root, deadline, checkpoint)
            stage("official-verifier", [_python(s), "-m", "run_eval", "--input_data", str(root / "selected-data.jsonl"),
                                        "--input_response_data", str(root / "responses.jsonl"), "--output_dir", str(root / "scores")],
                  _git_checkout(s, "run_eval.py"))
            strict = _read_jsonl(_only_file(root / "scores", "*eval_results_strict.jsonl"))
            loose = _read_jsonl(_only_file(root / "scores", "*eval_results_loose.jsonl"))
            metrics, attempts, details = parse_ifbench(strict, loose, [r["prompt"] for r in rows])
            for attempt, timing in zip(attempts, generation):
                attempt.update({key: timing[key] for key in ("taskId", "elapsedSeconds", "inputTokens", "outputTokens")})
        elif driver == "evalplus":
            rows = _read_jsonl(_pinned_file(s))
            if s.get("variant") == "diagnostic":
                rows = rows[:s["limit"]]
            ids = [r["task_id"] for r in rows]
            _private_write(root / "dataset.jsonl", b"".join(_canonical(r) + b"\n" for r in rows))
            dataset = s.get("dataset", "humaneval")
            override = "HUMANEVAL_OVERRIDE_PATH" if dataset == "humaneval" else "MBPP_OVERRIDE_PATH"
            generation_env = dict(env, **{override: str(root / "dataset.jsonl")})
            stage("generate", _entry(_python(s), "evalplus", ["--model", config["apiModel"], "--dataset", dataset,
                   "--backend", "openai", "--base-url", _endpoint(config), "--greedy", "--n-samples", "1", "--bs", "1",
                   "--resume", "False", "--root", str(root / "generated")]), custom_env=generation_env)
            samples = _only_file(root / "generated", "*.jsonl", lambda p: not p.name.endswith(".raw.jsonl"))
            generated = _read_jsonl(samples)
            if [r.get("task_id") for r in generated] != ids:
                raise ValueError("EvalPlus generation is incomplete or out of schedule")
            name = "harnessary-evalplus-" + uuid.uuid4().hex[:16]
            containers.append(name)
            inside = "/work/" + samples.relative_to(root).as_posix()
            command = ["python", "-c", _ENTRY_SCRIPT, "evalplus", "0.3.1", "evalplus.evaluate", "--dataset", dataset,
                       "--samples", inside, "--parallel", str(s.get("concurrency", 1))]
            stage("sandboxed-grading", _docker_command(root, s, s["containerImage"], name, command, {override: "/work/dataset.jsonl"}))
            score_path = _only_file(root / "generated", "*_eval_results.json")
            metrics, attempts, details = parse_evalplus(_read_json(score_path), ids)
        elif driver == "livecodebench":
            source = _pinned_file(s, "samplesFile", "samplesSha256")
            _private_write(root / "generations.json", source.read_bytes())
            name = "harnessary-lcb-" + uuid.uuid4().hex[:16]
            containers.append(name)
            command = ["python", "-m", "lcb_runner.runner.custom_evaluator", "--scenario", "codegeneration", "--custom_output_file", "/work/generations.json",
                       "--release_version", s["releaseVersion"], "--start_date", s["startDate"], "--end_date", s["endDate"],
                       "--num_process_evaluate", str(s.get("concurrency", 1)), "--timeout", str(s.get("testTimeoutSeconds", 6))]
            if s.get("fullTestCases", False):
                command += ["--not_fast"]
            stage("sandboxed-scoring-only", _docker_command(root, s, s["containerImage"], name, command,
                  {"HF_HUB_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1"}))
            all_path = _only_file(root, "*_eval_all.json")
            all_rows = _read_json(all_path)
            if not isinstance(all_rows, list) or set(_task_ids([row.get("question_id") for row in all_rows])) != set(_task_ids(s["expectedTaskIds"])):
                raise ValueError("LiveCodeBench graded task identities differ from the plan")
            score = _read_json(_only_file(root, "*_eval.json"))
            metrics, attempts, details = parse_livecodebench(score, s["expectedTaskIds"])
        elif driver == "bfcl":
            # BFCL's pinned generator skips IDs already in its result files
            # unless --allow-overwrite is passed. Keep those native task files
            # across attempts; concurrent identical prompts must not be matched
            # to independent trials by HTTP arrival order.
            bfcl_results = (native_work if native_work else root) / "result"
            def bfcl_progress():
                completed = set()
                for path in sorted(bfcl_results.rglob("*.json")):
                    if "memory_snapshot" in path.parts:
                        continue
                    try:
                        rows = _read_jsonl(path)
                        completed.update(str(row["id"]) for row in rows if isinstance(row, dict) and "id" in row)
                        with path.open("rb") as stream:
                            os.fsync(stream.fileno())
                    except (OSError, ValueError, KeyError, TypeError):
                        pass
                checkpoint.progress("generation", len(completed), taskCount=len(completed),
                                    resumeGranularity="completed native BFCL task; in-flight task may restart")
            native_poll = bfcl_progress if native_work else None
            bfcl_env = dict(env, BFCL_PROJECT_ROOT=str(root), REMOTE_OPENAI_BASE_URL=_endpoint(config),
                            REMOTE_OPENAI_API_KEY=env["OPENAI_API_KEY"])
            common = ["--model", s["bfclModel"], "--test-category", ",".join(s.get("testCategories", ["all"]))]
            stage("generate", _entry(_python(s), "bfcl", ["generate", *common, "--skip-server-setup", "--num-threads", str(s.get("concurrency", 1)), "--result-dir", str(bfcl_results)]), custom_env=bfcl_env)
            stage("evaluate", _entry(_python(s), "bfcl", ["evaluate", *common, "--result-dir", str(bfcl_results), "--score-dir", str(root / "score")]), custom_env=bfcl_env)
            metrics, attempts, details = _parse_bfcl(root / "score" / "data_overall.csv")
        elif driver == "harbor":
            ids = _task_ids(s["expectedTaskIds"])
            if s.get("variant") == "diagnostic":
                ids = ids[:s["limit"]]
            # Harbor --path is scalar. Its repeatable include-name filter is
            # used for the explicit frozen task IDs (glob characters refused).
            jobs_root = native_work / "jobs" if native_work else root / "jobs"
            job_path = jobs_root / "harnessary"
            command = ["run", "--agent", s["agent"], "--model", config["apiModel"], "--env", "docker",
                       "--n-concurrent", str(s.get("concurrency", 1)), "--n-samples", str(s.get("trials", 1)),
                       "--max-retries", "0", "--job-name", "harnessary", "--jobs-dir", str(jobs_root),
                       "--path", str(Path(s["taskPath"]).expanduser().resolve())]
            for task in ids:
                command += ["--include-task-name", task]
            def harbor_progress():
                job_config = job_path / "config.json"
                if job_config.is_file():
                    observed = _sha(_canonical(_read_json(job_config)))
                    pinned = checkpoint.get(["harbor-native-config-v1"])
                    if pinned is None:
                        checkpoint.put(["harbor-native-config-v1"], observed)
                    elif pinned != observed:
                        raise ValueError("Native Harbor job configuration changed after checkpointing")
                completed = 0
                for result_path in job_path.glob("*/result.json"):
                    try:
                        trial = _read_json(result_path)
                        if trial.get("task_name") in ids and trial.get("finished_at"):
                            completed += 1
                    except (ValueError, OSError):
                        pass
                checkpoint.progress("agent-execution", completed, len(ids) * s.get("trials", 1), taskCount=completed,
                                    resumeGranularity="completed native trial")
            native_poll = harbor_progress if native_work else None
            if native_work and (job_path / "config.json").is_file():
                harbor_progress()  # Refuse configuration drift before executing.
                # Preserve prior interrupted trial artifacts before native resume
                # removes only its CancelledError records. Model failures stay.
                retained_path = root / "prior-native-interruption"
                retained_bytes = 0
                for native_path in job_path.rglob("*"):
                    if native_path.is_symlink():
                        raise ValueError("Symlink native trial artifacts refused")
                    if native_path.is_file():
                        retained_bytes += native_path.stat().st_size
                if retained_bytes > MAX_TOTAL_ARTIFACT_BYTES:
                    raise ValueError("Native interrupted trial artifacts exceed evidence budget")
                shutil.copytree(job_path, retained_path)
                command = ["jobs", "resume", "--job-path", str(job_path), "--filter-error-type", "CancelledError"]
            harbor_env = dict(env)
            if config.get("endpoint"):
                harbor_env["OPENAI_BASE_URL"] = _endpoint(config)
            stage("agent-and-verifier", _entry(_python(s), "harbor", command), custom_env=harbor_env)
            reports = []
            for path in sorted(jobs_root.rglob("result.json")):
                row = _read_json(path)
                if isinstance(row, dict) and "task_name" in row:
                    reports.append(row)
            metrics, attempts, details = parse_harbor(reports, ids, s.get("trials", 1), s.get("scorer", "reward"))
        elif driver == "tau":
            ids = _task_ids(s["expectedTaskIds"])
            if s.get("variant") == "diagnostic":
                ids = ids[:s["limit"]]
            tau_output = (native_work if native_work else root) / "tau-results"
            command = ["run", "--domain", s["domain"], "--agent-llm", config["apiModel"], "--user-llm", s["userModel"],
                       "--num-trials", str(s.get("trials", 1)), "--max-concurrency", str(s.get("concurrency", 1)),
                       "--seed", str(s.get("seed", 0)), "--save-to", str(tau_output), "--task-ids", *ids]
            if native_work:
                if check["resolved"].get("supportsAutoResume"):
                    command += ["--auto-resume"]
                elif tau_output.exists() or tau_output.with_suffix(".json").exists():
                    raise ValueError("This pinned Sierra checkout lacks --auto-resume; retain its artifacts and prepare a supported checkout in a new plan")
                def tau_progress():
                    for path in (tau_output, tau_output.with_suffix(".json"), tau_output / "results.json"):
                        if path.is_file():
                            report = _read_json(path)
                            simulations = report.get("simulations", []) if isinstance(report, dict) else report
                            completed = len(simulations) if isinstance(simulations, list) else 0
                            checkpoint.progress("agent-execution", completed, len(ids) * s.get("trials", 1), taskCount=completed,
                                                resumeGranularity="completed native simulation")
                native_poll = tau_progress
            if check["resolved"].get("supportsBenchmarkSelection"):
                command += ["--benchmark", "none"]
            tau_env = dict(env)
            tau_env["TAU2_DATA_DIR"] = str(Path(s["dataRoot"]).expanduser().resolve())
            if config.get("endpoint"):
                tau_env["OPENAI_API_BASE"] = _endpoint(config)
            checkout = Path(s["checkoutPath"]).expanduser().resolve()
            stage("agent-and-simulator", [_python(s), "-c", _TAU_ENTRY_SCRIPT, str(checkout), *command], cwd=checkout, custom_env=tau_env)
            candidates = [p for p in (tau_output, tau_output.with_suffix(".json"), tau_output / "results.json") if p.is_file()]
            if len(candidates) != 1:
                raise ValueError("Expected one monolithic Sierra text simulation artifact under the local output directory")
            metrics, attempts, details = parse_tau(_read_json(candidates[0]), ids, s.get("trials", 1))
        else:
            raise ValueError("Unsupported upstream driver")
        result["metrics"] = metrics
        result["attempts"] = attempts
        result["provenance"]["observed"] = details
        result["status"] = "completed" if details.get("coverageComplete", True) else "failed"
        if result["status"] != "completed":
            result["error"] = "Upstream task coverage is incomplete; every scheduled missing/error attempt is retained"
    except _StageFailure as e:
        result["status"] = "timed-out" if e.status == "timed-out" else "failed"
        result["error"] = str(e)
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as e:
        result["status"] = "failed"
        result["error"] = "Upstream artifact or execution contract failed: " + str(e)[:500]
    finally:
        if gateway is not None:
            gateway.__exit__()
        try:
            retain_native_work()
        except (ValueError, OSError):
            result["provenance"].setdefault("cleanupIssues", []).append("Native trial evidence remains in the cell checkpoint; artifact copy was unavailable")
        for name in containers:
            try:
                subprocess.run(["docker", "rm", "--force", name], stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False)
            except (OSError, subprocess.TimeoutExpired):
                result["provenance"].setdefault("cleanupIssues", []).append("Named evaluation container cleanup could not be confirmed")
        result["finishedAt"] = _now()
        result["stages"] = stages
        result["metrics"].append(_metric("upstream_execution_time", round(checkpoint.previous_active_seconds + time.monotonic() - start, 6), "s", "cumulative active adapter wall time across attempts; includes preparation, replay and grading; excludes pauses and earlier setup/install", None))
        try:
            result["artifacts"] = _artifact_refs(root)
            _compact_public_evidence(result, root)
        except (ValueError, OSError) as e:
            result["status"] = "failed"
            result["error"] = str(e) if isinstance(e, ValueError) else "Private evidence index could not be saved"
            result["metrics"] = [m for m in result["metrics"] if m["id"] == "upstream_execution_time"]
    checkpoint.progress("complete" if result["status"] == "completed" else result["status"],
                        status=result["status"], stage="result-processing")
    return result
