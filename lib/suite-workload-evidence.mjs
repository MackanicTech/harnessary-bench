// Public consistency checks for tool workflow protocol v2. Raw answers and
// fixture events remain separately hashed artifacts, not public attestation.
const POLICY = "whole-or-single-json-fence-v1";
const INSTRUCTION = "Return exactly one JSON object with sku, quantity and totalCents, and nothing else. Do not include Markdown fences or explanations.";
const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
const integer = (value, min, max) => Number.isInteger(value) && value >= min && value <= max;
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const near = (a, b) => typeof a === "number" && Number.isFinite(a) && Math.abs(a - b) <= .00000101;
const FINISH = [null, "stop", "length", "tool_calls", "content_filter", "other"];
const REQUEST = ["ok", "http-error", "timeout", "network-error", "invalid-response", "credential-echo"];
const EXTRACTION = ["extracted", "missing", "non-object", "invalid-json", "ambiguous"];
const METRICS = [
  ["strictFinalJsonValid", "final_json_validity", "whole final content is one JSON object; no Markdown or prose; all scheduled tasks"],
  ["semanticAnswerCorrect", "semantic_answer_accuracy", "answer matches the fixture after declared unambiguous extraction; strict format scored separately"],
  ["semanticTaskSuccess", "semantic_task_success", "extracted semantic answer, required tools and final fixture state; diagnostic, not strict primary success"],
  ["requiredToolsUsed", "required_tool_use", "every required fixture tool used; all scheduled tasks"],
  ["finalStateCorrect", "final_state_accuracy", "correct final fixture state; all scheduled tasks"]
];

function failureReasons(row) {
  if (row.success) return [];
  const reasons = [];
  if (row.requestStatuses.some(status => status !== "ok")) reasons.push("model-request-failed");
  if (["invalid-tool-call", "tool-budget-exhausted"].includes(row.status)) reasons.push(row.status);
  if (row.truncated) reasons.push("output-truncated");
  if (!row.strictFinalJsonValid) reasons.push("final-answer-format");
  if (!row.semanticAnswerCorrect) reasons.push(row.answerExtraction.status === "ambiguous" ? "ambiguous-final-answer" : row.answerExtraction.status === "extracted" ? "wrong-final-answer" : "unparseable-final-answer");
  if (!row.requiredToolsUsed) reasons.push("required-tools-missing");
  if (!row.finalStateCorrect) reasons.push("wrong-final-state");
  return reasons;
}

export function validateToolWorkloadResult(result) {
  const fail = (path, message) => ({path, message}), errors = [];
  if (!object(result) || result.protocolVersion !== "2" || result.kind !== "workload" || !["tool-use", "agentic"].includes(result.benchmarkId)) return [fail("result", "Unsupported tool workflow protocol")];
  const settings = result.settings;
  if (!object(settings) || settings.primaryScore !== "strict-json-and-fixture-state" || settings.answerExtractionPolicy !== POLICY || settings.finalAnswerInstruction !== INSTRUCTION
    || !integer(settings.caseLimit, 1, 8) || !integer(settings.repeats, 1, 5) || !integer(settings.maxToolCalls, 2, 16)
    || !Array.isArray(settings.selectedTaskIds) || settings.selectedTaskIds.length !== settings.caseLimit
    || new Set(settings.selectedTaskIds).size !== settings.caseLimit
    || settings.selectedTaskIds.some((id, i) => id !== "tools-" + String(i + 1).padStart(2, "0"))) return [fail("settings", "Invalid versioned tool workflow or answer contract")];
  if (!Array.isArray(result.attempts) || result.attempts.length !== settings.caseLimit * settings.repeats || !Array.isArray(result.metrics)) return [fail("result", "Every selected tool task and repeat must be retained")];
  const seen = new Set();
  for (const [index, row] of result.attempts.entries()) {
    const path = "attempts." + index;
    if (!object(row) || !settings.selectedTaskIds.includes(row.taskId) || !integer(row.repeat, 1, settings.repeats)
      || !["passed", "failed", "invalid-tool-call", "tool-budget-exhausted"].includes(row.status)
      || row.mode !== (result.benchmarkId === "agentic" ? "stateful-fixture" : "read-only-fixture")
      || ["success", "strictFinalJsonValid", "semanticAnswerCorrect", "semanticTaskSuccess", "finalAnswerCorrect", "finalStateCorrect", "requiredToolsUsed", "truncated", "recoveredToolErrors"].some(key => typeof row[key] !== "boolean")
      || row.toolBudget !== settings.maxToolCalls || !integer(row.toolCalls, 0, row.toolBudget) || !integer(row.toolErrors, 0, row.toolCalls)
      || !integer(row.requestCount, 1, row.toolBudget + 1)
      || !Array.isArray(row.requestStatuses) || row.requestStatuses.length !== row.requestCount || row.requestStatuses.some(value => !REQUEST.includes(value))
      || !Array.isArray(row.finishReasons) || row.finishReasons.length !== row.requestCount || row.finishReasons.some(value => !FINISH.includes(value))) { errors.push(fail(path, "Invalid tool workflow outcome or finish observations")); continue; }
    const identity = row.taskId + ":" + row.repeat;
    if (seen.has(identity)) errors.push(fail(path, "Duplicate tool task/repeat"));
    seen.add(identity);
    const extraction = row.answerExtraction;
    if (!object(extraction) || Object.keys(extraction).sort().join(",") !== "candidateCount,policy,source,status" || extraction.policy !== POLICY
      || !EXTRACTION.includes(extraction.status) || ![null, "whole-message", "json-fence"].includes(extraction.source)
      || !integer(extraction.candidateCount, 0, 2048)
      || (extraction.status === "extracted" && (extraction.candidateCount !== 1 || extraction.source === null))
      || (extraction.status === "ambiguous" && (extraction.source !== null || extraction.candidateCount < 2))
      || (extraction.status === "missing" && (extraction.source !== null || extraction.candidateCount !== 0))
      || (extraction.status === "non-object" && !(extraction.source === "whole-message" && extraction.candidateCount === 0 || extraction.source === "json-fence" && extraction.candidateCount === 1))
      || (extraction.status === "invalid-json" && !(extraction.source === null && extraction.candidateCount === 0 || extraction.source === "json-fence" && extraction.candidateCount === 1))) { errors.push(fail(path + ".answerExtraction", "Invalid deterministic answer extraction receipt")); continue; }
    if (row.strictFinalJsonValid !== (extraction.status === "extracted" && extraction.source === "whole-message")
      || (row.semanticAnswerCorrect && extraction.status !== "extracted")
      || row.finalAnswerCorrect !== (row.strictFinalJsonValid && row.semanticAnswerCorrect)
      || row.semanticTaskSuccess !== (row.semanticAnswerCorrect && row.requiredToolsUsed && row.finalStateCorrect)
      || row.success !== (row.strictFinalJsonValid && row.semanticTaskSuccess)
      || (row.status === "passed") !== row.success) errors.push(fail(path, "Semantic workflow and strict output-contract outcomes disagree"));
    if (row.truncated !== row.finishReasons.includes("length") || row.finalFinishReason !== row.finishReasons.at(-1)
      || row.responseSuccessCount !== row.requestStatuses.filter(value => value === "ok").length) errors.push(fail(path, "Request success or truncation summary disagrees with observations"));
    if (row.recoveredToolErrors !== Boolean(row.toolErrors && row.semanticAnswerCorrect && row.finalStateCorrect)) errors.push(fail(path, "Recovered tool error summary disagrees with outcomes"));
    if (!same(row.failureReasons, failureReasons(row))) errors.push(fail(path + ".failureReasons", "Failure reasons must distinguish formatting, semantic, state and transport errors"));
  }
  if (errors.length) return errors.slice(0, 30);
  const count = result.attempts.length;
  for (const [key, id, method] of METRICS) {
    const found = result.metrics.filter(value => value?.id === id), value = 100 * result.attempts.filter(row => row[key]).length / count;
    if (found.length !== 1 || found[0].unit !== "%" || found[0].method !== method || found[0].sampleSize !== count || !near(found[0].value, value)) errors.push(fail("metrics." + id, "Tool diagnostic metric disagrees with all retained tasks"));
  }
  const calls = result.attempts.reduce((sum, row) => sum + row.requestCount, 0), ok = result.attempts.reduce((sum, row) => sum + row.responseSuccessCount, 0);
  const primary = result.metrics.filter(value => value?.id === "task_success"), passed = result.attempts.filter(row => row.success).length;
  if (primary.length !== 1 || primary[0].unit !== "%" || primary[0].method !== "deterministic first-pass task success; all scheduled attempts"
    || primary[0].sampleSize !== count || !near(primary[0].value, 100 * passed / count)) errors.push(fail("metrics.task_success", "Primary success must retain the strict contract and every task"));
  const response = result.metrics.filter(value => value?.id === "response_success");
  if (response.length !== 1 || response[0].unit !== "%" || response[0].method !== "successful model HTTP responses / all model requests, including repairs"
    || response[0].sampleSize !== calls || !near(response[0].value, 100 * ok / calls)) errors.push(fail("metrics.response_success", "Response success must retain every request"));
  const toolCalls = result.attempts.reduce((sum, row) => sum + row.toolCalls, 0), toolErrors = result.attempts.reduce((sum, row) => sum + row.toolErrors, 0);
  const tools = result.metrics.filter(value => value?.id === "tool_error_rate");
  if (tools.length !== 1 || tools[0].unit !== "%" || tools[0].method !== "fixture tool errors / attempted fixture calls; recovered errors retained"
    || tools[0].sampleSize !== (toolCalls || null) || (toolCalls ? !near(tools[0].value, 100 * toolErrors / toolCalls) : tools[0].value !== null)) errors.push(fail("metrics.tool_error_rate", "Tool errors must retain every executed fixture call"));
  return errors;
}
