"""Local synthetic-endpoint qualification; these fixtures are not model results."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runner"))
import suite_workloads as w


EXPRESSIONS = ["min(max(x,0),y)", "(x+y-1)//y", "max(0,x*y-(100 if y>=5 else 0))", "(x+y)%24",
               "abs(x-y)", "1 if x%400==0 or (x%4==0 and x%100!=0) else 0", "min(x,10)*y+max(0,x-10)*2*y", "-1 if x<y else (1 if x>y else 0)"]


def tool_call(name, arguments, index=1):
    return {"id": "fixture-call-" + str(index), "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}


def fixture_answer(payload):
    messages = payload["messages"]
    users = [message["content"] for message in messages if message["role"] == "user"]
    first, last = users[0], users[-1]
    if "tools" in payload:
        color, quantity = re.search(r"cheapest (\w+) item with enough stock for (\d+) units", first).groups()
        quantity = int(quantity)
        tool_messages = [json.loads(message["content"]) for message in messages if message["role"] == "tool"]
        if not tool_messages:
            return {"content": None, "tool_calls": [tool_call("find_items", {"color": color})]}
        if len(tool_messages) == 1:
            return {"content": None, "tool_calls": [tool_call("read_item", {"sku": sku}, i + 1) for i, sku in enumerate(tool_messages[0]["skus"])]}
        items = [item for item in tool_messages if "stock" in item]
        selected = min((item for item in items if item["stock"] >= quantity), key=lambda item: item["priceCents"])
        expected = {"sku": selected["sku"], "quantity": quantity, "totalCents": quantity * selected["priceCents"]}
        if "Reserve exactly" in first:
            if not any(item.get("reserved") for item in tool_messages):
                return {"content": None, "tool_calls": [tool_call("reserve", {"sku": selected["sku"], "quantity": quantity})]}
            if not any("reservations" in item for item in tool_messages):
                return {"content": None, "tool_calls": [tool_call("get_reservations", {})]}
        return {"content": json.dumps(expected)}
    for case in w.conversations():
        if first == case["turns"][0]["prompt"]:
            return {"content": next(turn["answer"] for turn in case["turns"] if turn["prompt"] == last)}
    for case in w.structured_cases():
        if case["source"] in first:
            return {"content": json.dumps(case["expected"])}
    for case, expression in zip(w.coding_cases(), EXPRESSIONS):
        if first.startswith(case["prompt"]):
            return {"content": json.dumps({"expression": expression})}
    for case in w.rag_cases():
        if case["question"] in first and case["documents"][0]["text"] in first and case["documents"][2]["text"] in first:
            return {"content": json.dumps(case["expected"])}
    for case in w.batch_cases():
        if case["rows"][0] in first:
            return {"content": json.dumps(case["expected"])}
    for case in w.reasoning_cases():
        if first.startswith(case["prompt"]):
            return {"content": json.dumps(case["expected"])}
    raise AssertionError("Unknown synthetic fixture request")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.payloads.append(payload)
        if self.server.mode == "http-error":
            self.send_error(503)
            return
        if self.server.mode == "echo-key":
            message = {"content": os.environ.get("HARNESSARY_MODEL_API_KEY")}
        else:
            message = fixture_answer(payload)
            if self.server.mode == "repair" and not any("failed validation" in message.get("content", "") for message in payload["messages"]):
                message = {"content": "{bad-json"}
            if self.server.mode == "wrong":
                message = {"content": "{}"}
            if self.server.mode in ("fenced", "fenced-truncated", "two-answers") and not message.get("tool_calls"):
                message = {"content": "The fixture workflow is complete.\n```json\n" + message["content"] + "\n```\nChecked.", "reasoning_content": "Private fixture reasoning is a separate field."}
                if self.server.mode == "two-answers":
                    message["content"] += '\n```json\n{"sku":"UNRELATED","quantity":1,"totalCents":0}\n```'
            if self.server.mode == "invalid-call":
                message = {"content": None, "tool_calls": [{"type": "function", "function": {"name": "read_item", "arguments": "{}"}}]}
        finish = "tool_calls" if message.get("tool_calls") else "length" if self.server.mode == "fenced-truncated" else "stop"
        data = json.dumps({"choices": [{"message": {"role": "assistant", **message}, "finish_reason": finish}],
                           "usage": {"prompt_tokens": 100, "completion_tokens": 20, "completion_tokens_details": {"reasoning_tokens": 0}}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class SuiteWorkloadsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        self.server.mode = "success"
        self.server.payloads = []
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config = {"endpoint": "http://127.0.0.1:%s/v1" % self.server.server_port, "apiModel": "fixture-model", "modelComponent": "model",
                       "stack": {"components": [{"id": "model", "kind": "model", "config": {"apiModel": "fixture-model"}}]},
                       "recipeId": "fixture-only", "settings": {"timeoutSeconds": 2}}

    def run_workload(self, benchmark, **settings):
        config = {**self.config, "settings": {**self.config["settings"], **settings}}
        return w.execute_workload(benchmark, config, Path(self.temp.name) / benchmark)

    def test_evidence_hash_covers_exact_utf8_bytes_with_lf_on_every_platform(self):
        writer = w.EvidenceWriter(self.temp.name, "records.jsonl")
        try:
            writer.write({"text": "café\nline"})
            writer.write({"ok": True})
        finally:
            writer.close()
        expected = b'{"text":"caf\xc3\xa9\\nline"}\n{"ok":true}\n'
        self.assertEqual(writer.path.read_bytes(), expected)
        artifact = writer.artifact()
        self.assertEqual(artifact["sha256"], hashlib.sha256(expected).hexdigest())
        self.assertEqual(artifact["bytes"], len(expected))
        self.assertEqual(artifact["records"], 2)

    def test_all_pinned_fixtures_score_and_hash(self):
        for identifier in w.SUPPORTED_WORKLOAD_IDS:
            with self.subTest(identifier=identifier):
                result = self.run_workload(identifier)
                self.assertEqual(result["kind"], "workload")
                self.assertTrue(all(row["success"] for row in result["attempts"]), result["attempts"])
                count = w.WORKLOAD_CASE_COUNTS[identifier] * (3 if identifier == "structured-output" else 1)
                self.assertEqual(len(result["attempts"]), count)
                metrics = {m["id"]: m["value"] for m in result["metrics"]}
                self.assertEqual(metrics["task_success"], 100)
                artifact = result["artifacts"][0]
                raw = (Path(self.temp.name) / identifier / artifact["path"]).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), artifact["sha256"])
                self.assertEqual(len(raw), artifact["bytes"])
                self.assertLess(len(w.canonical(result).encode()), 256 * 1024)

    def test_repairs_never_inflate_primary_score(self):
        self.server.mode = "repair"
        result = self.run_workload("structured-output", caseLimit=1)
        self.assertEqual(len(result["attempts"]), 3)
        for row in result["attempts"]:
            self.assertFalse(row["success"])
            self.assertTrue(row["eventualSuccess"])
            self.assertEqual(row["repairCount"], 1)
            self.assertEqual(row["requestCount"], 2)
        scores = {m["id"]: m["value"] for m in result["metrics"]}
        self.assertEqual(scores["task_success"], 0)
        self.assertEqual(scores["success_after_allowed_repairs"], 100)

    def test_protocol_modes_and_recipe_options_are_applied(self):
        result = self.run_workload("structured-output", caseLimit=1, temperature=.4, topP=.9, seed=9, reasoningEffort="low", kvCache="q8")
        payloads = self.server.payloads
        self.assertNotIn("response_format", payloads[0])
        self.assertEqual(payloads[1]["response_format"]["type"], "json_object")
        self.assertEqual(payloads[2]["response_format"]["type"], "json_schema")
        for payload in payloads:
            self.assertEqual(payload["temperature"], .4)
            self.assertEqual(payload["top_p"], .9)
            self.assertEqual(payload["seed"], 9)
            self.assertEqual(payload["reasoning_effort"], "low")
            self.assertNotIn("kvCache", payload)
        self.assertEqual(result["settings"]["declaredOnlySettings"], {"kvCache": "q8"})

    def test_http_failures_retained_and_usage_unknown(self):
        self.server.mode = "http-error"
        result = self.run_workload("reasoning", caseLimit=3)
        self.assertEqual(len(result["attempts"]), 3)
        self.assertTrue(all(row["requestStatuses"] == ["http-error"] for row in result["attempts"]))
        metrics = {m["id"]: m["value"] for m in result["metrics"]}
        self.assertEqual(metrics["task_success"], 0)
        self.assertIsNone(metrics["reported_completion_tokens"])

    def test_conversation_retains_state_and_failed_turns(self):
        result = self.run_workload("conversation", caseLimit=1)
        self.assertEqual([len(p["messages"]) for p in self.server.payloads], [2, 4, 6, 8])
        self.assertEqual(result["attempts"][0]["turnsCorrect"], 4)

    def test_tool_budget_and_state_are_bounded(self):
        result = self.run_workload("agentic", caseLimit=1, maxToolCalls=2)
        self.assertFalse(result["attempts"][0]["success"])
        self.assertEqual(result["attempts"][0]["status"], "tool-budget-exhausted")
        self.assertLessEqual(result["attempts"][0]["toolCalls"], 2)
        self.assertTrue(all(tool["function"]["name"] in ("find_items", "read_item", "reserve", "get_reservations") for tool in self.server.payloads[0]["tools"]))

    def test_tool_format_failure_does_not_hide_correct_semantics_and_state(self):
        self.server.mode = "fenced"
        for benchmark in ("tool-use", "agentic"):
            with self.subTest(benchmark=benchmark):
                result = self.run_workload(benchmark, caseLimit=2)
                self.assertEqual(result["protocolVersion"], "2")
                self.assertIn("nothing else", self.server.payloads[0]["messages"][0]["content"])
                scores = {metric["id"]: metric["value"] for metric in result["metrics"]}
                self.assertEqual(scores["task_success"], 0)
                self.assertEqual(scores["final_json_validity"], 0)
                self.assertEqual(scores["semantic_answer_accuracy"], 100)
                self.assertEqual(scores["semantic_task_success"], 100)
                self.assertEqual(scores["final_state_accuracy"], 100)
                for row in result["attempts"]:
                    self.assertFalse(row["finalAnswerCorrect"])
                    self.assertTrue(row["semanticAnswerCorrect"])
                    self.assertTrue(row["requiredToolsUsed"])
                    self.assertEqual(row["failureReasons"], ["final-answer-format"])
                    self.assertEqual(row["answerExtraction"]["source"], "json-fence")
                    self.assertEqual(row["answerExtraction"]["candidateCount"], 1)
                    self.assertEqual(row["finalFinishReason"], "stop")
                    self.assertFalse(row["truncated"])

    def test_tool_extraction_cannot_choose_an_answer_using_ground_truth(self):
        answer = '{"sku":"SAMPLE","quantity":2,"totalCents":17}'
        strict, value, meta = w.extract_tool_answer(answer)
        self.assertTrue(strict)
        self.assertEqual(value["sku"], "SAMPLE")
        self.assertEqual(meta["source"], "whole-message")
        cases = [
            ('```json\n' + answer + '\n```\n```json\n{}\n```', "ambiguous"),
            ('{}\n```json\n' + answer + '\n```', "ambiguous"),
            ('```json\n{"sku":"FIRST","sku":"SECOND"}\n```', "invalid-json"),
            ('```json\n{"value":NaN}\n```', "invalid-json"),
            ('```json\n[1,2]\n```', "non-object"),
            ('```python\n' + answer + '\n```', "invalid-json"),
            ('prefix ' + answer, "invalid-json"),
            (None, "missing")]
        for content, status in cases:
            with self.subTest(content=content):
                strict, value, meta = w.extract_tool_answer(content)
                self.assertFalse(strict)
                self.assertIsNone(value)
                self.assertEqual(meta["status"], status)
        self.server.mode = "two-answers"
        result = self.run_workload("tool-use", caseLimit=1)
        self.assertFalse(result["attempts"][0]["semanticAnswerCorrect"])
        self.assertIn("ambiguous-final-answer", result["attempts"][0]["failureReasons"])

    def test_tool_finishes_and_invalid_calls_remain_diagnostic(self):
        self.server.mode = "fenced-truncated"
        result = self.run_workload("tool-use", caseLimit=1)
        row = result["attempts"][0]
        self.assertTrue(row["truncated"])
        self.assertEqual(row["finalFinishReason"], "length")
        self.assertIn("output-truncated", row["failureReasons"])
        self.server.mode = "invalid-call"
        result = self.run_workload("agentic", caseLimit=1)
        row = result["attempts"][0]
        self.assertEqual(row["status"], "invalid-tool-call")
        self.assertIn("invalid-tool-call", row["failureReasons"])
        self.assertEqual(row["toolCalls"], 0)

    def test_unchanged_workloads_keep_protocol_one(self):
        result = self.run_workload("reasoning", caseLimit=1)
        self.assertEqual(result["protocolVersion"], "1")

    def test_model_code_has_no_general_execution(self):
        for expression in ["__import__('os').system('touch /tmp/forbidden')", "x.__class__", "[n for n in range(10)]", "10**10000000", "(lambda: 2)()", "x[0]"]:
            with self.subTest(expression=expression):
                with self.assertRaises((ValueError, TypeError, SyntaxError)):
                    w.safe_expression(expression, 1, 2)
        self.assertEqual(w.safe_expression("max(0,x-y)", 3, 8), 0)

    def test_json_and_schema_are_strict(self):
        self.assertFalse(w.parse_json('{"x":1,"x":2}')[0])
        self.assertFalse(w.parse_json('{"x":NaN}')[0])
        self.assertFalse(w.schema_valid(True, {"type": "integer"}))
        self.assertFalse(w.schema_valid({"x": 1, "extra": 2}, w.object_schema({"x": {"type": "integer"}})))

    def test_credential_echo_is_not_written(self):
        original = os.environ.get("HARNESSARY_MODEL_API_KEY")
        os.environ["HARNESSARY_MODEL_API_KEY"] = "fixture-private-do-not-retain-123"
        self.addCleanup(lambda: os.environ.pop("HARNESSARY_MODEL_API_KEY", None) if original is None else os.environ.__setitem__("HARNESSARY_MODEL_API_KEY", original))
        self.server.mode = "echo-key"
        result = self.run_workload("reasoning", caseLimit=1)
        self.assertEqual(result["attempts"][0]["requestStatuses"], ["credential-echo"])
        evidence = (Path(self.temp.name) / "reasoning" / result["artifacts"][0]["path"]).read_text()
        self.assertNotIn(os.environ["HARNESSARY_MODEL_API_KEY"], evidence)

    def test_unsafe_endpoint_and_invalid_config_fail_before_calls(self):
        for endpoint in ("https://example.com/v1", "http://127.0.0.1/v1?token=x", "http://user:pass@127.0.0.1/v1"):
            with self.assertRaises(ValueError):
                w.execute_workload("reasoning", {**self.config, "endpoint": endpoint}, self.temp.name)
        self.assertEqual(self.server.payloads, [])

    def test_no_evidence_overwrite(self):
        self.run_workload("reasoning", caseLimit=1)
        with self.assertRaises(FileExistsError):
            self.run_workload("reasoning", caseLimit=1)

    def test_planner_rejects_invalid_settings_without_requests_or_writes(self):
        invalid = [{"caseLimit": 0}, {"caseLimit": 9}, {"repeats": 6}, {"maxTokens": 0},
                   {"timeoutSeconds": 0}, {"maxToolCalls": 17}, {"repairAttempts": 3},
                   {"structuredModes": ["unsupported"]}, {"structuredModes": [{}]},
                   {"temperature": float("nan")}, {"topP": 0}, {"seed": True}, {"reasoningEffort": "invented"}]
        with mock.patch.object(w, "post_chat", side_effect=AssertionError("Planner must not contact endpoint")), mock.patch.object(w, "EvidenceWriter", side_effect=AssertionError("Planner must not write evidence")):
            for settings in invalid:
                with self.subTest(settings=settings):
                    with self.assertRaises(ValueError):
                        w.plan_workload("conversation", {**self.config, "settings": settings})
        self.assertEqual(self.server.payloads, [])
        self.assertEqual(list(Path(self.temp.name).iterdir()), [])

    def test_planner_counts_follow_selected_cases_modes_and_repeats(self):
        config = {**self.config, "settings": {"caseLimit": 2, "repeats": 2, "structuredModes": ["json", "schema"], "repairAttempts": 1}}
        plan = w.plan_workload("structured-output", config)
        self.assertEqual(plan["counts"], {"selectedCases": 2, "scheduledAttempts": 8, "minimumModelCalls": 8, "maximumModelCalls": 16, "scheduledModelCalls": None})
        self.assertEqual(len(plan["cases"]), 2)
        self.assertEqual(plan["settings"]["selectedTaskIds"], [case["id"] for case in plan["cases"]])
        no_repair = w.plan_workload("structured-output", {**config, "settings": {**config["settings"], "repairAttempts": 0}})
        self.assertEqual(no_repair["counts"]["scheduledModelCalls"], 8)
        conversation = w.plan_workload("conversation", {**self.config, "settings": {"caseLimit": 1, "repeats": 2}})
        self.assertEqual(conversation["counts"]["scheduledModelCalls"], 8)
        self.assertEqual(conversation["counts"]["scheduledAttempts"], 2)
        result = w.execute_workload("conversation", {**self.config, "settings": {"caseLimit": 1, "repeats": 2}}, self.temp.name)
        self.assertEqual(result["settings"], conversation["settings"])
        self.assertEqual(sum(row["requestCount"] for row in result["attempts"]), conversation["counts"]["scheduledModelCalls"])


if __name__ == "__main__":
    unittest.main()
