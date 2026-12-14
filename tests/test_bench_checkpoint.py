"""Recovery qualification using local fixture servers, never a real model."""
import copy
import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import types
import unittest
import urllib.error
import urllib.request
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runner"))
import bench_checkpoint as cp
import suite_workloads as workload
import suite_performance as performance
import suite_upstream as upstream


def fixture_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


workload_fixture = fixture_module("checkpoint_workload_fixture", ROOT / "tests" / "suite_workloads.py")
performance_fixture = fixture_module("checkpoint_performance_fixture", ROOT / "tests" / "suite_performance.py")


class GatewayHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append(request)
        raw = json.dumps({"choices": [{"message": {"role": "assistant", "content": request["messages"][0]["content"]},
                                     "finish_reason": "stop"}],
                          "usage": {"prompt_tokens": 4, "completion_tokens": 2}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="harnessary-checkpoint-")
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)

    def environment(self, **extra):
        return mock.patch.dict(os.environ, {"HARNESSARY_CHECKPOINT_DIR": str(self.root / "checkpoint"),
                                           "HARNESSARY_CHECKPOINT_ID": "a" * 64,
                                           "HARNESSARY_PREVIOUS_ACTIVE_SECONDS": "0", **extra})

    def server(self, handler):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        server.calls, server.payloads, server.mode = [], [], "success"
        server.guard = threading.Lock()
        server.active = server.peak = 0
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def config(self, server, **settings):
        return {"endpoint": "http://127.0.0.1:%s/v1" % server.server_port, "apiModel": "fixture-model", "modelComponent": "model",
                "stack": {"components": [{"id": "model", "kind": "model", "config": {"apiModel": "fixture-model"}}]},
                "recipeId": "fixture-only", "settings": {"timeoutSeconds": 2, **settings}}

    def post(self, gateway, prompt):
        raw = json.dumps({"model": "fixture-model", "messages": [{"role": "user", "content": prompt}]}).encode()
        with urllib.request.urlopen(urllib.request.Request(gateway.url + "/chat/completions", raw,
                                  {"Content-Type": "application/json"}), timeout=3) as response:
            return json.loads(response.read())

    def test_configuration_drift_and_tampering_refused(self):
        with self.environment():
            journal = cp.Checkpoint("ifeval", {"recipe": "one"})
            journal.put(["response", 1], {"answer": "yes"})
            self.assertEqual(journal.get(["response", 1]), {"answer": "yes"})
            with self.assertRaisesRegex(ValueError, "identity changed"):
                cp.Checkpoint("ifeval", {"recipe": "two"})
            path = next((journal.directory / "records").glob("*.json"))
            row = json.loads(path.read_text())
            row["value"]["answer"] = "modified"
            path.write_text(json.dumps(row))
            with self.assertRaisesRegex(ValueError, "integrity"):
                journal.get(["response", 1])

    def test_response_recovery_and_scoring_only_make_no_repeat_requests(self):
        server = self.server(GatewayHandler)
        config = self.config(server)
        with self.environment():
            with cp.ResponseGateway(cp.Checkpoint("ifeval", config), config["endpoint"], total=3) as gateway:
                first = self.post(gateway, "one")
                self.post(gateway, "two")
            self.assertEqual(len(server.calls), 2)
            # A fresh process/gateway starts the same evaluation schedule.
            with cp.ResponseGateway(cp.Checkpoint("ifeval", config), config["endpoint"], total=3) as gateway:
                self.assertEqual(self.post(gateway, "one"), first)
                self.post(gateway, "two")
                self.post(gateway, "three")
            self.assertEqual(len(server.calls), 3)
            progress = cp.read_progress(self.root / "checkpoint")
            self.assertEqual(progress["completed"], 3)
            self.assertEqual(progress["promptTokens"], 12)
            self.assertIsNone(progress["reasoningTokens"])
            with mock.patch.dict(os.environ, {"HARNESSARY_SCORE_ONLY": "1"}):
                with cp.ResponseGateway(cp.Checkpoint("ifeval", config), config["endpoint"], total=3) as gateway:
                    for prompt in ("one", "two", "three"):
                        self.post(gateway, prompt)
                    with self.assertRaises(urllib.error.HTTPError):
                        self.post(gateway, "uncached")
            self.assertEqual(len(server.calls), 3)

    def test_credential_echo_is_never_saved(self):
        server = self.server(GatewayHandler)
        config = self.config(server)
        secret = "fixture-secret-never-store"
        with self.environment():
            with cp.ResponseGateway(cp.Checkpoint("ifeval", config), config["endpoint"], api_key=secret) as gateway:
                with self.assertRaises(urllib.error.HTTPError):
                    self.post(gateway, secret)
            for file in (self.root / "checkpoint").rglob("*"):
                if file.is_file():
                    self.assertNotIn(secret.encode(), file.read_bytes())

    def test_task_clock_excludes_save_and_restore_but_preserves_inference(self):
        self.check_task_clock(interrupt_first=False)

    def test_task_clock_combines_saved_and_fresh_turns(self):
        self.check_task_clock(interrupt_first=True)

    def check_task_clock(self, interrupt_first):
        server = self.server(workload_fixture.Handler)
        config = self.config(server, caseLimit=1)
        clock = mock.Mock()
        now = [0.0]
        clock.monotonic.side_effect = lambda: now[0]
        read = workload.read_bounded
        put, get = cp.Checkpoint.put, cp.Checkpoint.get
        def timed_read(*args, **kwargs):
            result = read(*args, **kwargs)
            now[0] += 0.025
            return result
        def slow_put(journal, key, value):
            if key[0] == "native-request-v1":
                now[0] += 0.100
            return put(journal, key, value)
        def slow_get(journal, key):
            if key[0] == "native-request-v1":
                now[0] += 0.010
            return get(journal, key)
        with self.environment(), mock.patch.object(workload, "time", clock), \
                mock.patch.object(workload, "read_bounded", timed_read), \
                mock.patch.object(cp.Checkpoint, "put", slow_put), \
                mock.patch.object(cp.Checkpoint, "get", slow_get):
            if interrupt_first:
                # Interrupt once after the first saved response. The next attempt
                # must combine one replayed turn with fresh turns without retrying.
                post = workload.post_chat
                def save_one_then_stop(*args, **kwargs):
                    post(*args, **kwargs)
                    raise KeyboardInterrupt()
                with mock.patch.object(workload, "post_chat", side_effect=save_one_then_stop):
                    with self.assertRaises(KeyboardInterrupt):
                        workload.execute_workload("conversation", config, self.root / "partial")
                self.assertEqual(len(server.payloads), 1)
            original = workload.execute_conversation
            first = []
            def interrupt(*args, **kwargs):
                first.append(original(*args, **kwargs))
                raise KeyboardInterrupt()
            with mock.patch.object(workload, "execute_conversation", side_effect=interrupt):
                with self.assertRaises(KeyboardInterrupt):
                    workload.execute_workload("conversation", config, self.root / "first")
            resumed = workload.execute_workload("conversation", config, self.root / "resumed")
            self.assertEqual(resumed["settings"]["taskClock"], "request-and-processing-v2")
            calls = first[0]["requestCount"]
            self.assertGreater(calls, 1)
            self.assertEqual(len(server.payloads), calls)
            self.assertEqual((first[0]["elapsedMs"], resumed["attempts"][0]["elapsedMs"]),
                             (25 * calls, 25 * calls))

    def test_task_clock_preserves_tool_execution_and_excludes_file_io(self):
        server = self.server(workload_fixture.Handler)
        config = self.config(server, caseLimit=1)
        now = [0.0]
        read, dispatch = workload.read_bounded, workload.dispatch_fixture
        write = cp.EvidenceSegment.write
        def measured_read(*args):
            result = read(*args)
            now[0] += 0.025
            return result
        def measured_tool(*args):
            now[0] += 0.005
            return dispatch(*args)
        def slow_write(segment, record):
            now[0] += 0.100
            return write(segment, record)
        with mock.patch.object(workload, "time") as clock, \
                mock.patch.object(workload, "read_bounded", measured_read), \
                mock.patch.object(workload, "dispatch_fixture", measured_tool), \
                mock.patch.object(cp.EvidenceSegment, "write", slow_write):
            clock.monotonic.side_effect = lambda: now[0]
            for mode in ("direct", "journal"):
                with self.subTest(mode=mode), self.environment():
                    if mode == "direct":
                        os.environ.pop("HARNESSARY_CHECKPOINT_DIR")
                    result = workload.execute_workload("tool-use", config, self.root / mode)
                    row = result["attempts"][0]
                    self.assertTrue(row["success"])
                    self.assertGreater(row["toolCalls"], 0)
                    self.assertEqual(row["elapsedMs"], 25 * row["requestCount"] + 5 * row["toolCalls"])

    def test_native_inflight_task_reuses_completed_responses(self):
        server = self.server(workload_fixture.Handler)
        config = self.config(server, caseLimit=2)
        original = workload.execute_conversation
        interrupted = []
        def stop_after_inference(*args, **kwargs):
            row = original(*args, **kwargs)
            interrupted.append(copy.deepcopy(row))
            raise KeyboardInterrupt()
        with self.environment():
            with mock.patch.object(workload, "execute_conversation", side_effect=stop_after_inference):
                with self.assertRaises(KeyboardInterrupt):
                    workload.execute_workload("conversation", config, self.root / "first")
            calls = len(server.payloads)
            self.assertGreater(calls, 1)
            result = workload.execute_workload("conversation", config, self.root / "resumed")
            self.assertTrue(all(row["success"] for row in result["attempts"]))
            self.assertEqual(len(server.payloads), sum(row["requestCount"] for row in result["attempts"]))
            self.assertGreaterEqual(result["attempts"][0]["elapsedMs"], interrupted[0]["elapsedMs"] * .8)
            before = len(server.payloads)
            with mock.patch.dict(os.environ, {"HARNESSARY_SCORE_ONLY": "1"}):
                rescored = workload.execute_workload("conversation", config, self.root / "scored")
            self.assertEqual(len(server.payloads), before)
            self.assertEqual(rescored["attempts"], result["attempts"])

    def test_performance_resume_retains_measurements_and_only_restarts_pending_cell(self):
        server = self.server(performance_fixture.Handler)
        config = self.config(server, contexts=[64], requests=2, warmups=0, concurrency=[1, 2])
        original = performance.run_cell
        completed = []
        def stop_second(*args):
            if completed:
                raise KeyboardInterrupt()
            value = original(*args)
            completed.append(copy.deepcopy(value))
            return value
        with self.environment():
            with mock.patch.object(performance, "run_cell", side_effect=stop_second):
                with self.assertRaises(KeyboardInterrupt):
                    performance.execute_performance("perf-concurrency", config, self.root / "first")
            self.assertEqual(len(server.payloads), 2)
            result = performance.execute_performance("perf-concurrency", config, self.root / "resumed")
            self.assertEqual(len(server.payloads), 4)
            self.assertEqual(result["cellResults"][0], completed[0][2])
            self.assertEqual(result["attempts"][:2], completed[0][0])
            with mock.patch.dict(os.environ, {"HARNESSARY_SCORE_ONLY": "1"}):
                restored = performance.execute_performance("perf-concurrency", config, self.root / "scored")
            self.assertEqual(restored["metrics"], result["metrics"])
            self.assertEqual(len(server.payloads), 4)

    def test_generation_snapshot_and_receipt_are_one_durable_commit(self):
        source = self.root / "source"
        source.mkdir()
        (source / "generation.jsonl").write_text('{"answer":"retained"}\n')
        with self.environment():
            journal = cp.Checkpoint("evalplus", {"recipe": "one"})
            journal.save_files("generation", source, {"elapsedSeconds": 42})
            target = self.root / "restored"
            target.mkdir()
            self.assertTrue(journal.restore_files("generation", target))
            self.assertEqual((source / "generation.jsonl").read_bytes(), (target / "generation.jsonl").read_bytes())
            self.assertEqual(journal.get(["files", "generation"])["metadata"]["elapsedSeconds"], 42)
            snapshot = next((journal.directory / "snapshots").rglob("generation.jsonl"))
            snapshot.write_text("tampered")
            with self.assertRaisesRegex(ValueError, "integrity"):
                journal.restore_files("generation", self.root / "another")

    def test_lm_eval_response_cache_uses_persistent_identity_directory(self):
        with self.environment():
            config = {"endpoint": "http://127.0.0.1:1/v1", "apiModel": "fixture", "settings": {}}
            first = upstream._lm_command(upstream.BENCHMARKS["upstream-ifeval"], config, self.root / "attempt-1")
            second = upstream._lm_command(upstream.BENCHMARKS["upstream-ifeval"], config, self.root / "attempt-2")
            self.assertEqual(first[first.index("--use_cache") + 1], second[second.index("--use_cache") + 1])
            self.assertNotEqual(first[first.index("--output_path") + 1], second[second.index("--output_path") + 1])

    def test_secret_split_across_log_chunks_is_redacted(self):
        secret = "test-key-that-must-not-appear"
        script = "import sys;sys.stdout.write('x'*16372 + " + repr(secret) + ");sys.stdout.flush()"
        log = self.root / "stage.log"
        receipt = upstream._run_command([sys.executable, "-c", script], self.root,
                                        dict(os.environ, OPENAI_API_KEY=secret), log, 5, 65536)
        self.assertEqual(receipt["status"], "completed")
        self.assertNotIn(secret.encode(), log.read_bytes())
        self.assertIn(b"[REDACTED]", log.read_bytes())

    def test_response_progress_recovers_crash_after_response_before_index(self):
        server = self.server(GatewayHandler)
        config = self.config(server)
        with self.environment():
            journal = cp.Checkpoint("ifeval", config)
            with cp.ResponseGateway(journal, config["endpoint"]) as gateway:
                self.post(gateway, "retained")
            # Simulate a kill after the immutable response was committed but
            # before the separate optional progress/index update reached disk.
            for path in (journal.directory / "records").glob("*.json"):
                if json.loads(path.read_text())["key"][0] == "response-observation-v1":
                    path.unlink()
            (journal.directory / "progress.json").unlink()
            with cp.ResponseGateway(cp.Checkpoint("ifeval", config), config["endpoint"]) as gateway:
                self.assertEqual(gateway.completed, 1)
                self.assertEqual(gateway.tokens["promptTokens"], 4)
                self.post(gateway, "retained")
            self.assertEqual(len(server.calls), 1)

    def test_lm_identity_hook_preserves_concurrency_and_native_cache_keys(self):
        # Model the pinned API contract, including its kwargs grouping. A marker
        # inserted too early would create single-request groups and fail peak.
        class API:
            def __init__(self):
                self.payloads, self.groups = [], []
                self.active = self.peak = 0
            def generate_until(self, requests):
                groups = {}
                for request in requests:
                    groups.setdefault(json.dumps(request.args[1], sort_keys=True), []).append(request)
                self.groups.append(len(groups))
                async def run_group(group):
                    return await asyncio.gather(*(self.amodel_call(messages=[r.args[0]], cache_keys=[r.args],
                                                    gen_kwargs=copy.deepcopy(r.args[1]), generate=True) for r in group))
                return [answer for group in groups.values() for answer in asyncio.run(run_group(group))]
            def model_call(self, messages, **kwargs):
                body = self._create_payload(messages[0], gen_kwargs=kwargs["gen_kwargs"])
                self.payloads.append(body)
                return body
            async def amodel_call(self, *, messages, cache_keys, gen_kwargs, **kwargs):
                self.active += 1
                self.peak = max(self.peak, self.active)
                await asyncio.sleep(.01)
                body = self._create_payload(messages[0], gen_kwargs=gen_kwargs)
                self.payloads.append(body)
                self.active -= 1
                return body
        class Completions(API):
            def _create_payload(self, message, *, gen_kwargs):
                return {"prompt": message, "stop": gen_kwargs.get("until", [])[:4]}
        class Chat(Completions):
            def _create_payload(self, message, *, gen_kwargs):
                return {"messages": [{"role": "user", "content": message}], "stop": gen_kwargs.get("until", [])[:4]}
        class Request:
            def __init__(self, doc, kwargs):
                self.arguments = ("same prompt", kwargs)
                self.task_name, self.doc_id, self.idx = "ifeval", doc, 0
            @property
            def args(self):
                return self.arguments
        modules = {name: types.ModuleType(name) for name in ("lm_eval", "lm_eval.models", "lm_eval.api",
                   "lm_eval.models.api_models", "lm_eval.models.openai_completions", "lm_eval.api.model")}
        modules["lm_eval.models.api_models"].TemplateAPI = API
        modules["lm_eval.models.openai_completions"].LocalCompletionsAPI = Completions
        modules["lm_eval.models.openai_completions"].LocalChatCompletion = Chat
        modules["lm_eval.api.model"].hash_args = lambda method, args: cp.digest([method, args])
        with mock.patch.dict(sys.modules, modules), mock.patch.dict(os.environ, {"HARNESSARY_LM_CHECKPOINT_GATEWAY": "1"}):
            exec(upstream._LM_CHECKPOINT_HOOK, {"package": "lm-eval"})
            api = Chat()
            requests = [Request(i, {"until": ["a", "b", "c", "d", "x"]}) for i in range(4)]
            originals = copy.deepcopy([r.args for r in requests])
            first = api.generate_until(requests)
            self.assertGreater(api.peak, 1)
            self.assertEqual(api.groups, [1])
            self.assertEqual([r.args for r in requests], originals)
            ids = [row["__harnessary_request_id"] for row in first]
            self.assertEqual(len(set(ids)), 4)
            # A native SQLite cache can remove any already completed request.
            remaining = api.generate_until([requests[2]])
            self.assertEqual(remaining[0]["__harnessary_request_id"], ids[2])
            # Native generation kwargs which normalize to identical HTTP bodies
            # still have different stable identities.
            other = Request(2, {"until": ["a", "b", "c", "d", "y"]})
            second = api.generate_until([other])[0]
            self.assertNotEqual(second["__harnessary_request_id"], ids[2])
            self.assertEqual({k: v for k, v in second.items() if not k.startswith("__")},
                             {k: v for k, v in first[2].items() if not k.startswith("__")})

    def test_gateway_stable_id_survives_skipped_requests_and_is_not_forwarded(self):
        server = self.server(GatewayHandler)
        config = self.config(server)
        def tagged(gateway, identity):
            raw = json.dumps({"model": "fixture", "messages": [{"role": "user", "content": "same"}],
                              "__harnessary_request_id": identity}).encode()
            with urllib.request.urlopen(urllib.request.Request(gateway.url + "/chat/completions", raw), timeout=3) as response:
                return json.loads(response.read())
        with self.environment():
            with cp.ResponseGateway(cp.Checkpoint("ifeval", config), config["endpoint"], require_stable_identity=True) as gateway:
                tagged(gateway, "1" * 64)
            with cp.ResponseGateway(cp.Checkpoint("ifeval", config), config["endpoint"], require_stable_identity=True) as gateway:
                tagged(gateway, "2" * 64)
                tagged(gateway, "1" * 64)
            self.assertEqual(len(server.calls), 2)
            self.assertTrue(all("__harnessary_request_id" not in request for request in server.calls))

    def test_harbor_native_resume_preserves_completed_trial_and_original_interruption(self):
        config = {"endpoint": "http://127.0.0.1:1/v1", "apiModel": "fixture-model", "recipeId": "test",
                  "settings": {"agent": "fixture", "taskPath": str(self.root), "expectedTaskIds": ["a", "b"]}}
        readiness = {"ready": True, "issues": [], "resolved": {"expectedCount": 2}}
        calls = []
        def run(argv, cwd, env, log, timeout, limit):
            calls.append(argv)
            log.write_text("fixture native task run")
            if "--jobs-dir" in argv:
                job = Path(argv[argv.index("--jobs-dir") + 1]) / "harnessary"
                job.mkdir(parents=True)
                (job / "config.json").write_text('{"fixture":"immutable-config"}')
                trial = job / "a-trial"
                trial.mkdir()
                (trial / "result.json").write_text(json.dumps({"task_name": "a", "verifier_result": {"rewards": {"reward": 1}},
                                                             "started_at": "2026-01-01T00:00:00Z", "finished_at": "2026-01-01T00:00:01Z"}))
                raise KeyboardInterrupt()
            job = Path(argv[argv.index("--job-path") + 1])
            self.assertTrue((job / "a-trial" / "result.json").is_file())
            trial = job / "b-trial"
            trial.mkdir()
            (trial / "result.json").write_text(json.dumps({"task_name": "b", "verifier_result": {"rewards": {"reward": 1}},
                                                         "started_at": "2026-01-01T00:00:02Z", "finished_at": "2026-01-01T00:00:03Z"}))
            return {"status": "completed", "exitCode": 0, "elapsedSeconds": 1, "logTruncated": False}
        with self.environment(), mock.patch.object(upstream, "preflight", return_value=readiness), mock.patch.object(upstream, "_run_command", side_effect=run):
            with self.assertRaises(KeyboardInterrupt):
                upstream.execute_upstream("upstream-swe-bench", config, self.root / "first")
            result = upstream.execute_upstream("upstream-swe-bench", config, self.root / "resumed")
        self.assertEqual(result["status"], "completed", result.get("error"))
        self.assertEqual(len(result["attempts"]), 2)
        self.assertIn("resume", calls[1])
        self.assertTrue((self.root / "resumed" / "prior-native-interruption" / "a-trial" / "result.json").is_file())

    def test_bfcl_resume_uses_native_task_ids_and_scoring_reuses_generation(self):
        config = {"endpoint": "http://127.0.0.1:1/v1", "apiModel": "fixture-model", "recipeId": "test",
                  "settings": {"bfclModel": "fixture", "concurrency": 4}}
        readiness = {"ready": True, "issues": [], "resolved": {"expectedCount": 2}}
        calls = []
        def run(argv, cwd, env, log, timeout, limit):
            calls.append(argv)
            log.write_text("fixture native BFCL operation")
            directory = Path(argv[argv.index("--result-dir") + 1])
            directory.mkdir(parents=True, exist_ok=True)
            result = directory / "fixture_result.json"
            if "generate" in argv:
                self.assertNotIn("--allow-overwrite", argv)
                self.assertEqual(env["REMOTE_OPENAI_BASE_URL"], config["endpoint"])
                if not result.exists():
                    result.write_text('{"id":"first","result":"retained"}\n')
                    raise KeyboardInterrupt()
                self.assertIn('"first"', result.read_text())
                with result.open("a") as stream:
                    stream.write('{"id":"second","result":"new"}\n')
            else:
                score = Path(argv[argv.index("--score-dir") + 1])
                score.mkdir()
                (score / "data_overall.csv").write_text("Model,Overall Acc\nfixture,75.0\n")
            return {"status": "completed", "exitCode": 0, "elapsedSeconds": 1, "logTruncated": False}
        with self.environment(), mock.patch.object(upstream, "preflight", return_value=readiness), mock.patch.object(upstream, "_run_command", side_effect=run):
            with self.assertRaises(KeyboardInterrupt):
                upstream.execute_upstream("upstream-bfcl", config, self.root / "first")
            result = upstream.execute_upstream("upstream-bfcl", config, self.root / "resumed")
            self.assertEqual(result["status"], "completed", result.get("error"))
            before = len(calls)
            with mock.patch.dict(os.environ, {"HARNESSARY_SCORE_ONLY": "1"}):
                scored = upstream.execute_upstream("upstream-bfcl", config, self.root / "score-only")
            self.assertEqual(scored["status"], "completed", scored.get("error"))
            self.assertEqual(len(calls), before + 1)
            self.assertIn("evaluate", calls[-1])
            self.assertFalse(result["provenance"]["checkpoint"]["responseReplay"])

    def test_snapshot_parent_symlinks_are_refused(self):
        if not hasattr(os, "symlink"):
            self.skipTest("Symlinks unavailable")
        source = self.root / "source"
        source.mkdir()
        (source / "nested").mkdir()
        (source / "nested" / "answer.json").write_text("{}")
        outside = self.root / "outside"
        outside.mkdir()
        with self.environment():
            journal = cp.Checkpoint("evalplus", {})
            journal.save_files("generation", source)
            destination = self.root / "restored"
            destination.mkdir()
            (destination / "nested").symlink_to(outside, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "Symlink"):
                journal.restore_files("generation", destination)
            self.assertEqual(list(outside.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
