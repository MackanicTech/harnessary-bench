import test from "node:test";
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {fileURLToPath} from "node:url";
import {createHash} from "node:crypto";
import {canonicalJSON, validateRun} from "../lib/core.mjs";
import {validateSuiteEvidence} from "../lib/suite-evidence.mjs";
import {validateToolWorkloadResult} from "../lib/suite-workload-evidence.mjs";

const root = fileURLToPath(new URL("../", import.meta.url));
const fixtures = JSON.parse(execFileSync(process.platform==="win32"?"python":"python3", ["-c", `
import importlib.util,json,pathlib,sys,tempfile,threading
root=pathlib.Path.cwd();sys.path.insert(0,str(root/'runner'))
import benchmark_suite as suite
spec=importlib.util.spec_from_file_location('fixture',root/'tests/suite_workloads.py')
f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
server=f.ThreadingHTTPServer(('127.0.0.1',0),f.Handler);server.payloads=[]
thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
stack={'name':'Constructed fixture recipe','execution':'undisclosed','hosts':[],
 'components':[{'id':'model','kind':'model','name':'fixture-model','version':None,'hostId':None,'config':{'apiModel':'fixture-model'}}],'edges':[]}
out={}
try:
 with tempfile.TemporaryDirectory() as dest:
  dest=pathlib.Path(dest)
  for label,bid,mode,extra in [('strict','tool-use','success',{}),('formatted','tool-use','fenced',{}),
   ('agent','agentic','fenced',{}),('ambiguous','agentic','two-answers',{}),('truncated','tool-use','fenced-truncated',{}),
   ('invalid','tool-use','invalid-call',{}),('budget','agentic','success',{'maxToolCalls':2}),('legacy-kind','reasoning','success',{})]:
   server.mode=mode
   settings={'caseLimit':2,'timeoutSeconds':2,**extra}
   recipe={'id':'fixture-only','endpoint':'http://127.0.0.1:%s/v1'%server.server_port,'apiModel':'fixture-model','modelComponent':'model','stack':stack,'settings':{}}
   config={'schemaVersion':1,'selection':{'benchmarkIds':[bid]},'repeats':1,'rates':{'prefillTps':1000,'decodeTps':50,'source':'default'},'recipes':[recipe],'settings':{bid:settings}}
   path=dest/(label+'.json');path.write_text(json.dumps(config));plan=suite.compile_plan(path);cell=plan['cells'][0]
   result=f.w.execute_workload(bid,{**recipe,'recipeId':recipe['id'],'settings':settings},dest/label)
   out[label]={'result':result,'run':suite.normalized_run(plan,cell,result)}
 print(json.dumps(out,allow_nan=False))
finally:
 server.shutdown();server.server_close();thread.join()
`], {cwd: root, encoding: "utf8", maxBuffer: 3 * 1024 * 1024, env: {...process.env, HARNESSARY_MODEL_API_KEY: ""}}));

const clone = label => structuredClone(fixtures[label].result);
const reject = result => assert.ok(validateToolWorkloadResult(result).length > 0, "Expected inconsistent tool diagnostics to fail");

test("real constructed tool workflows pass the versioned public evidence validator", () => {
  for (const [name, {result, run}] of Object.entries(fixtures)) {
    if (name !== "legacy-kind") assert.deepEqual(validateToolWorkloadResult(result), [], name);
    assert.deepEqual(validateRun(run), [], name);
    assert.deepEqual(validateSuiteEvidence(run), [], name);
  }
});

test("strict formatting and semantic workflow scores retain separate denominators", () => {
  const strict = clone("strict"), formatted = clone("formatted"), agent = clone("agent");
  assert.ok(strict.attempts.every(row => row.success));
  for (const result of [formatted, agent]) {
    assert.ok(result.attempts.every(row => !row.success && row.semanticTaskSuccess && row.finalStateCorrect));
    assert.equal(result.metrics.find(metric => metric.id === "task_success").value, 0);
    assert.equal(result.metrics.find(metric => metric.id === "semantic_task_success").value, 100);
    assert.ok(result.attempts.every(row => row.failureReasons.join(",") === "final-answer-format"));
  }
});

test("secondary semantic success cannot overwrite strict primary success", () => {
  for (const key of ["strictFinalJsonValid", "finalAnswerCorrect", "success"]) {
    const result = clone("formatted"); result.attempts[0][key] = true; reject(result);
  }
  const result = clone("ambiguous"); result.attempts[0].semanticAnswerCorrect = true; reject(result);
});

test("failure cause, finish status and extraction receipts are verified", () => {
  for (const [key, value] of [["failureReasons", []], ["finalFinishReason", "length"], ["truncated", true], ["finishReasons", []]]) {
    const result = clone("formatted"); result.attempts[0][key] = value; reject(result);
  }
  for (const [key, value] of [["policy", "choose-the-correct-answer"], ["candidateCount", 2], ["source", "whole-message"]]) {
    const result = clone("formatted"); result.attempts[0].answerExtraction[key] = value; reject(result);
  }
});

test("tool metrics retain every case, repeat, request and tool event", () => {
  for (const id of ["semantic_task_success", "semantic_answer_accuracy", "final_json_validity", "required_tool_use", "final_state_accuracy", "response_success", "tool_error_rate"]) {
    const result = clone("formatted"); result.metrics.find(metric => metric.id === id).sampleSize++; reject(result);
  }
  const duplicate = clone("formatted"); duplicate.attempts[1] = structuredClone(duplicate.attempts[0]); reject(duplicate);
  const toolCalls = clone("formatted"); toolCalls.attempts[0].toolCalls = 99; reject(toolCalls);
});

test("protocol identity changes with the prompt and does not reinterpret old evidence", () => {
  const current = fixtures.formatted.run;
  assert.equal(current.benchmark.version, "2");
  assert.equal(current.benchmark.taskSet, "tool-use-v2");
  const bad = structuredClone(current); bad.benchmark.taskSet = "tool-use-v1";
  assert.ok(validateSuiteEvidence(bad).length);
  // Construct an old public fixture shape. v1 never gains semantic forgiveness.
  const old = structuredClone(current), result = old.evidence.result;
  result.protocolVersion = "1"; old.benchmark.version = "1"; old.benchmark.taskSet = "tool-use-v1";
  for (const key of ["primaryScore", "answerExtractionPolicy", "finalAnswerInstruction"]) delete result.settings[key];
  for (const row of result.attempts) for (const key of ["strictFinalJsonValid", "semanticAnswerCorrect", "semanticTaskSuccess", "answerExtraction", "failureReasons", "finishReasons", "finalFinishReason", "truncated"]) delete row[key];
  result.metrics = result.metrics.filter(metric => !["final_json_validity", "semantic_answer_accuracy", "semantic_task_success", "required_tool_use", "final_state_accuracy"].includes(metric.id));
  old.metrics = result.metrics; old.benchmark.constraints.settings = result.settings;
  old.evidence.resultSha256 = createHash("sha256").update(canonicalJSON(result)).digest("hex");
  assert.deepEqual(validateSuiteEvidence(old), []);
  assert.equal(old.metrics.find(metric => metric.id === "task_success").value, 0);
});
