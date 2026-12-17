"""Private durable execution checkpoints, bound to one immutable suite cell.

Records are committed before their response is returned to an evaluator. They
are execution evidence, never a proof that a remote engine actually ran. Native
performance measurements do not use the response gateway: replay is restricted
to quality evaluation and retains its original timing separately.
"""
from __future__ import annotations

import base64
import copy
import datetime
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit


MAX_RECORD_BYTES = 32 * 1024 * 1024
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
MAX_SNAPSHOT_BYTES = 1024 * 1024 * 1024


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _fsync_dir(path):
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _read(path, limit=MAX_RECORD_BYTES):
    path = Path(path)
    reject_symlinks(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("Checkpoint must be a regular file")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Checkpoint exceeds size limit")
    return json.loads(raw)


def reject_symlinks(path, boundary=None):
    """Check every traversed component, including not-yet-created leaf paths."""
    path = Path(path).absolute()
    boundary = Path(boundary).absolute() if boundary else None
    if boundary is not None and path != boundary and boundary not in path.parents:
        raise ValueError("Checkpoint path escapes its directory")
    for item in (path, *path.parents):
        if item.is_symlink():
            raise ValueError("Symlink checkpoint path refused")
        if boundary is not None and item == boundary:
            break


def atomic_write(path, value):
    """Commit one record, including a directory fsync on POSIX."""
    path = Path(path)
    reject_symlinks(path)
    raw = canonical(value) + b"\n"
    if len(raw) > MAX_RECORD_BYTES:
        raise ValueError("Checkpoint exceeds size limit")
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    temp = path.with_name("." + path.name + "." + secrets.token_hex(8) + ".tmp")
    try:
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
        _fsync_dir(path.parent)
    finally:
        temp.unlink(missing_ok=True)


def read_progress(directory):
    path = Path(directory) / "progress.json"
    if not path.exists():
        return None
    return _read(path, 1024 * 1024)


def previous_active_seconds():
    try:
        value = float(os.environ.get("HARNESSARY_PREVIOUS_ACTIVE_SECONDS", "0"))
        if not 0 <= value <= 604800 * 256:
            raise ValueError()
        return value
    except ValueError:
        raise ValueError("Invalid prior active execution time") from None


class Checkpoint:
    """A single-writer cell journal; thread-safe across concurrent requests."""

    def __init__(self, benchmark_id, config, *, directory=None, identity=None):
        directory = directory or os.environ.get("HARNESSARY_CHECKPOINT_DIR")
        identity = identity or os.environ.get("HARNESSARY_CHECKPOINT_ID")
        self.enabled = bool(directory)
        self.score_only = os.environ.get("HARNESSARY_SCORE_ONLY") == "1"
        self.directory = Path(directory).expanduser().absolute() if directory else None
        self.lock = threading.RLock()
        self.benchmark_id = benchmark_id
        self.identity = {"format": "harnessary-cell-checkpoint-v1", "cellIdentity": identity,
                         "benchmarkId": benchmark_id, "configurationSha256": digest(config)}
        self.started = time.monotonic()
        self.progress_state = {}
        self.previous_active_seconds = previous_active_seconds()
        if not self.enabled:
            return
        if not isinstance(identity, str) or not re.fullmatch(r"[0-9a-f]{64}", identity):
            raise ValueError("Checkpoint requires the exact frozen cell SHA-256 identity")
        if self.directory.is_symlink() or any(p.is_symlink() for p in self.directory.parents):
            raise ValueError("Symlink checkpoint directory refused")
        self.directory.mkdir(parents=True, mode=0o700, exist_ok=True)
        manifest = self.directory / "identity.json"
        if manifest.exists():
            if _read(manifest) != self.identity:
                raise ValueError("Checkpoint recipe, benchmark, source or settings identity changed")
        else:
            atomic_write(manifest, self.identity)
        (self.directory / "records").mkdir(mode=0o700, exist_ok=True)
        self.progress_state = read_progress(self.directory) or {}
        if "HARNESSARY_PREVIOUS_ACTIVE_SECONDS" not in os.environ:
            self.previous_active_seconds = max(0.0, float(self.progress_state.get("activeSeconds", 0)))

    def get(self, key):
        if not self.enabled:
            return None
        path = self._record_path(key)
        with self.lock:
            reject_symlinks(path, self.directory)
            if not path.exists():
                return None
            record = _read(path)
            if record.get("identity") != digest(self.identity) or record.get("key") != key or record.get("sha256") != digest(record.get("value")):
                raise ValueError("Checkpoint integrity validation failed")
            return copy.deepcopy(record["value"])

    def _record_path(self, key):
        directory = "responses" if isinstance(key, list) and key and key[0] == "upstream-response-v1" else "records"
        return self.directory / directory / (digest(key) + ".json")

    def put(self, key, value):
        if not self.enabled:
            return
        with self.lock:
            existing = self.get(key)
            if existing is not None:
                if existing != value:
                    raise ValueError("Refusing to replace committed checkpoint evidence")
                return
            atomic_write(self._record_path(key),
                         {"identity": digest(self.identity), "key": key, "sha256": digest(value), "value": value})

    def note_response(self, key, value):
        """Small durable observation index; reconstructible from the response."""
        if not self.enabled:
            return None
        identifier = digest(key)
        usage = value.get("usage") if isinstance(value.get("usage"), dict) else {}
        details = usage.get("completion_tokens_details") if isinstance(usage.get("completion_tokens_details"), dict) else {}
        observation = {"requestId": identifier, "elapsedSeconds": value["elapsedSeconds"],
                       "promptTokens": usage.get("prompt_tokens"), "completionTokens": usage.get("completion_tokens"),
                       "reasoningTokens": details.get("reasoning_tokens")}
        for name in ("promptTokens", "completionTokens", "reasoningTokens"):
            if type(observation[name]) is not int or observation[name] < 0:
                observation[name] = None
        self.put(["response-observation-v1", identifier], observation)
        return observation

    def response_observations(self):
        """Reconcile crashes between response commit and progress/index writes."""
        if not self.enabled:
            return []
        observations = []
        for path in sorted((self.directory / "responses").glob("*.json")):
            reject_symlinks(path, self.directory)
            key = ["response-observation-v1", path.stem]
            observation = self.get(key)
            if observation is None:
                record = _read(path)
                value = self.get(record["key"])
                if value is None or digest(record["key"]) != path.stem:
                    raise ValueError("Response checkpoint index does not match its record")
                observation = self.note_response(record["key"], value)
            observations.append(observation)
        return observations

    def require_inference(self):
        if self.score_only:
            raise ValueError("Scoring-only mode needs a retained response; new inference is disabled")

    def progress(self, phase, completed=None, total=None, **fields):
        if not self.enabled:
            return
        with self.lock:
            self.progress_state.update({"phase": phase, "benchmarkId": self.benchmark_id,
                                        "sampledAt": now(), **fields})
            if completed is not None:
                self.progress_state["completed"] = completed
            if total is not None:
                self.progress_state["total"] = total
            self.progress_state["activeSeconds"] = round(self.previous_active_seconds + time.monotonic() - self.started, 6)
            atomic_write(self.directory / "progress.json", self.progress_state)

    def save_files(self, key, source, metadata=None):
        """Commit a verified generation-stage snapshot for independent scoring."""
        if not self.enabled:
            return
        if self.get(["files", key]) is not None:
            return
        source = Path(source).resolve()
        snapshot = self.directory / "snapshots" / digest(key)
        reject_symlinks(snapshot, self.directory)
        snapshot.mkdir(parents=True, mode=0o700, exist_ok=True)
        inventory, total = [], 0
        for path in sorted(source.rglob("*")):
            if path.is_symlink():
                raise ValueError("Symlink upstream evidence refused")
            if not path.is_file():
                continue
            size = path.stat().st_size
            total += size
            if total > MAX_SNAPSHOT_BYTES:
                raise ValueError("Upstream checkpoint artifact budget exceeded")
            relative = path.relative_to(source).as_posix()
            target = snapshot / relative
            reject_symlinks(target, self.directory)
            target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            shutil.copyfile(path, target)
            os.chmod(target, 0o600)
            # Windows requires write access to flush the copied snapshot.
            with target.open("r+b") as stream:
                sha = hashlib.file_digest(stream, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else hashlib.sha256(stream.read()).hexdigest()
                os.fsync(stream.fileno())
            inventory.append({"path": relative, "sha256": sha, "bytes": size})
        _fsync_dir(snapshot)
        self.put(["files", key], {"inventory": inventory, "metadata": metadata})

    def restore_files(self, key, destination):
        saved = self.get(["files", key])
        if saved is None:
            return False
        inventory = saved["inventory"]
        destination = Path(destination).resolve()
        snapshot = self.directory / "snapshots" / digest(key)
        verified = []
        for item in inventory:
            relative = Path(item["path"])
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError("Invalid checkpoint artifact path")
            source = snapshot / relative
            target = destination / relative
            reject_symlinks(source, self.directory)
            reject_symlinks(target, destination)
            if source.is_symlink() or target.is_symlink() or not source.is_file():
                raise ValueError("Invalid checkpoint artifact")
            with source.open("rb") as stream:
                sha = hashlib.file_digest(stream, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else hashlib.sha256(stream.read()).hexdigest()
            if source.stat().st_size != item["bytes"] or sha != item["sha256"]:
                raise ValueError("Checkpoint artifact integrity validation failed")
            if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() != sha:
                raise ValueError("Checkpoint artifact conflicts with this attempt")
            verified.append((source, target))
        for source, target in verified:
            target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            if not target.exists():
                shutil.copyfile(source, target)
                os.chmod(target, 0o600)
        return True


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class EvidenceSegment:
    """Spool a task's raw evidence without keeping long streams in memory."""
    def __init__(self, checkpoint, writer, key):
        self.checkpoint, self.writer, self.key = checkpoint, writer, key
        self.first_ordinal = writer.count + 1
        self.file = self.path = None
        self.hash, self.size = hashlib.sha256(), 0
        if checkpoint.enabled:
            directory = checkpoint.directory / "segments"
            reject_symlinks(directory, checkpoint.directory)
            directory.mkdir(mode=0o700, exist_ok=True)
            self.path = directory / (digest(key) + "." + secrets.token_hex(8) + ".tmp")
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            self.file = os.fdopen(fd, "wb")

    def write(self, record):
        ordinal = self.writer.write(record)
        if self.file:
            raw = canonical(record) + b"\n"
            self.size += len(raw)
            if self.size > MAX_SNAPSHOT_BYTES:
                raise ValueError("Checkpoint evidence segment exceeds size budget")
            self.file.write(raw)
            self.hash.update(raw)
        return ordinal

    def commit(self, value):
        if not self.file:
            return
        self.file.flush()
        os.fsync(self.file.fileno())
        self.file.close()
        self.file = None
        destination = self.path.with_name(digest(self.key) + ".jsonl")
        os.replace(self.path, destination)
        _fsync_dir(destination.parent)
        self.checkpoint.put(self.key, {"value": value, "firstOrdinal": self.first_ordinal,
                                     "evidence": {"name": destination.name, "sha256": self.hash.hexdigest(), "bytes": self.size}})

    def close(self):
        if self.file:
            self.file.close()
            self.file = None
        if self.path:
            self.path.unlink(missing_ok=True)

    @staticmethod
    def restore(checkpoint, writer, key):
        saved = checkpoint.get(key)
        if saved is None:
            return None
        name = saved["evidence"]["name"]
        if not re.fullmatch(r"[0-9a-f]{64}\.jsonl", name):
            raise ValueError("Invalid checkpoint evidence name")
        path = checkpoint.directory / "segments" / name
        reject_symlinks(path, checkpoint.directory)
        if path.is_symlink() or not path.is_file() or path.stat().st_size != saved["evidence"]["bytes"]:
            raise ValueError("Invalid checkpoint evidence segment")
        with path.open("rb") as stream:
            sha = hashlib.file_digest(stream, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else hashlib.sha256(stream.read()).hexdigest()
        if sha != saved["evidence"]["sha256"]:
            raise ValueError("Checkpoint evidence integrity validation failed")
        offset = writer.count + 1 - saved["firstOrdinal"]
        with path.open("r", encoding="utf-8") as stream:
            for line in stream:
                writer.write(json.loads(line))
        value = saved["value"]
        def remap(item):
            if isinstance(item, dict):
                for k, v in item.items():
                    if k == "evidenceOrdinal" and type(v) is int:
                        item[k] = v + offset
                    elif k == "evidenceOrdinals" and isinstance(v, list):
                        item[k] = [n + offset for n in v]
                    else:
                        remap(v)
            elif isinstance(item, list):
                for v in item:
                    remap(v)
        remap(value)
        return value


class ResponseGateway:
    """Loopback-only durable HTTP response replay for upstream quality tasks.

The endpoint is a fresh unguessable capability path. Full successful responses
are fsynced before delivery. Error/partial streams never become cache hits. This
is deliberately unsuitable for measuring stream latency or decoder throughput.
"""

    def __init__(self, checkpoint, endpoint, *, api_key=None, timeout=300, total=None, require_stable_identity=False):
        self.checkpoint = checkpoint
        self.endpoint = endpoint.rstrip("/")
        parsed = urlsplit(self.endpoint)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("A credential-free inference endpoint is required")
        self.api_key = api_key
        self.timeout = timeout
        self.total = total
        self.require_stable_identity = require_stable_identity
        self.capability = "/" + secrets.token_hex(24)
        self.ordinals = {}
        self.lock = threading.RLock()
        observations = checkpoint.response_observations()
        self.observed = {row["requestId"] for row in observations}
        self.completed = len(observations)
        self.replayed = 0
        self.tokens = {key: sum(row[key] or 0 for row in observations) for key in ("promptTokens", "completionTokens", "reasoningTokens")}
        self.token_known = {key: all(row[key] is not None for row in observations) for key in self.tokens}
        self.request_seconds = sum(row["elapsedSeconds"] for row in observations)
        self.server = self.thread = None

    def __enter__(self):
        gateway = self
        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            def log_message(self, *args):
                pass
            def do_POST(self):
                gateway.handle(self, "POST")
            def do_GET(self):
                gateway.handle(self, "GET")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = "http://127.0.0.1:" + str(self.server.server_port) + self.capability
        return self

    def __exit__(self, *args):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
        if self.thread:
            self.thread.join(timeout=3)

    def _reply(self, handler, status, raw, content_type="application/json"):
        handler.send_response(status)
        handler.send_header("Content-Type", content_type)
        handler.send_header("Content-Length", str(len(raw)))
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("Connection", "close")
        handler.end_headers()
        try:
            handler.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def handle(self, handler, method):
        suffix = handler.path.removeprefix(self.capability)
        if not handler.path.startswith(self.capability + "/") or suffix not in ("/chat/completions", "/completions", "/models") or (method == "GET") != (suffix == "/models"):
            self._reply(handler, 404, b'{"error":"Unknown local evaluator route"}')
            return
        try:
            size = int(handler.headers.get("Content-Length", "0"))
            if size < 0 or size > MAX_RESPONSE_BYTES:
                raise ValueError("Request exceeds bound")
            handler.connection.settimeout(self.timeout)
            raw_request = handler.rfile.read(size)
            if len(raw_request) != size:
                raise ValueError("Incomplete request")
            payload = json.loads(raw_request) if method == "POST" else None
            stable_identity = payload.pop("__harnessary_request_id", None) if isinstance(payload, dict) else None
            if self.require_stable_identity and method == "POST" and not re.fullmatch(r"[0-9a-f]{64}", str(stable_identity)):
                raise ValueError("Missing stable upstream request identity")
            if stable_identity is not None:
                if not re.fullmatch(r"[0-9a-f]{64}", str(stable_identity)):
                    raise ValueError("Invalid upstream request identity")
                raw_request = canonical(payload)
            request_hash = digest([suffix, payload])
            with self.lock:
                ordinal = self.ordinals.get(request_hash, 0)
                self.ordinals[request_hash] = ordinal + 1
            key = ["upstream-response-v1", suffix, request_hash, stable_identity or ordinal] if method == "POST" else ["upstream-metadata-v1", suffix]
            saved = self.checkpoint.get(key)
            replayed = saved is not None
            if saved is None:
                self.checkpoint.require_inference()
                headers = {"Content-Type": "application/json", "Accept": handler.headers.get("Accept", "application/json")}
                if self.api_key:
                    headers["Authorization"] = "Bearer " + self.api_key
                request = urllib.request.Request(self.endpoint + suffix, raw_request if method == "POST" else None, headers, method=method)
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
                started = time.monotonic()
                with opener.open(request, timeout=self.timeout) as response:
                    content_type = response.headers.get("Content-Type", "application/json")
                    if any(ord(char) < 32 for char in content_type):
                        content_type = "application/json"
                    pieces, received = [], 0
                    while True:
                        remaining = started + self.timeout - time.monotonic()
                        if remaining <= 0:
                            raise TimeoutError("Upstream request deadline exceeded")
                        try:
                            response.fp.raw._sock.settimeout(remaining)
                        except (AttributeError, OSError):
                            pass
                        piece = response.read1(min(65536, MAX_RESPONSE_BYTES + 1 - received))
                        if not piece:
                            break
                        pieces.append(piece)
                        received += len(piece)
                        if received > MAX_RESPONSE_BYTES:
                            raise ValueError("Upstream response exceeds byte bound")
                    raw = b"".join(pieces)
                if len(raw) > MAX_RESPONSE_BYTES or self.api_key and self.api_key != "EMPTY" and self.api_key.encode() in raw:
                    raise ValueError("Response exceeds bounds or echoes credentials")
                usage = {}
                if "text/event-stream" in content_type:
                    if b"data: [DONE]" not in raw:
                        raise ValueError("Incomplete event stream")
                    has_result = False
                    for line in raw.splitlines():
                        if line.startswith(b"data:") and line[5:].strip() != b"[DONE]":
                            event = json.loads(line[5:].strip())
                            if event.get("error"):
                                raise ValueError("Failed event stream")
                            if any(isinstance(choice, dict) and (choice.get("finish_reason") or choice.get("text") or
                                   any((choice.get("delta") or {}).get(field) for field in ("content", "reasoning_content", "tool_calls")))
                                   for choice in event.get("choices", [])):
                                has_result = True
                            if isinstance(event.get("usage"), dict):
                                usage = event["usage"]
                    if not has_result:
                        raise ValueError("Event stream contains no result")
                else:
                    data = json.loads(raw)
                    if not isinstance(data, dict) or data.get("error"):
                        raise ValueError("Invalid completed response")
                    if method == "POST":
                        choices = data.get("choices")
                        if not isinstance(choices, list) or not choices or not all(isinstance(choice, dict) and
                               (isinstance(choice.get("message"), dict) or isinstance(choice.get("text"), str) or isinstance(choice.get("logprobs"), dict)) for choice in choices):
                            raise ValueError("Incomplete inference response")
                    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
                saved = {"body": base64.b64encode(raw).decode(), "contentType": content_type,
                         "elapsedSeconds": round(time.monotonic() - started, 6), "usage": usage}
                self.checkpoint.put(key, saved)
            else:
                raw = base64.b64decode(saved["body"], validate=True)
            if method == "POST":
                with self.lock:
                    self.replayed += int(replayed)
                    observation = self.checkpoint.note_response(key, saved)
                    observation_id = digest(key)
                    if observation_id not in self.observed:
                        self.observed.add(observation_id)
                        self.completed += 1
                        self.request_seconds += saved["elapsedSeconds"]
                        usage = saved.get("usage") if isinstance(saved.get("usage"), dict) else {}
                        details = usage.get("completion_tokens_details") if isinstance(usage.get("completion_tokens_details"), dict) else {}
                        for name, value in (("promptTokens", usage.get("prompt_tokens")), ("completionTokens", usage.get("completion_tokens")), ("reasoningTokens", details.get("reasoning_tokens"))):
                            if type(value) is int and value >= 0:
                                self.tokens[name] += value
                            else:
                                self.token_known[name] = False
                    self.checkpoint.progress("generation", self.completed, self.total, requestCount=self.completed,
                                             cachedRequests=self.replayed, requestSeconds=round(self.request_seconds, 6),
                                             **{key: self.tokens[key] if self.token_known[key] else None for key in self.tokens})
            self._reply(handler, 200, raw, saved["contentType"])
        except urllib.error.HTTPError as exc:
            status = exc.code
            exc.close()
            self._reply(handler, status, b'{"error":"Upstream request failed; response was not checkpointed"}')
        except (OSError, ValueError, KeyError, TypeError):
            self._reply(handler, 502, b'{"error":"Inference unavailable, incomplete, or absent from scoring-only checkpoint"}')
