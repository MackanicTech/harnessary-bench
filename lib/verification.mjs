import {createHash} from "node:crypto";
import {canonicalJSON, validateRun} from "./core.mjs";
import {validateEvidence} from "./evidence.mjs";
import {runDigest, verifyProof} from "./run-proof.mjs";

export const verifierVersion = "0.1.3";

/** Run the same schema and registered evidence checks used by the hosted service. */
export function validateResult(run, {allowSynthetic = false} = {}) {
  let schemaErrors;
  try { schemaErrors = validateRun(run, {allowSynthetic}); }
  catch { schemaErrors = [{path: "run", message: "Invalid run object"}]; }
  let evidenceErrors = [];
  if (schemaErrors.length === 0) {
    try { evidenceErrors = validateEvidence(run); }
    catch { evidenceErrors = [{path: "evidence", message: "Invalid registered evidence"}]; }
  }
  return {valid: schemaErrors.length === 0 && evidenceErrors.length === 0, schemaErrors, evidenceErrors};
}

function metricScope(run) {
  const format = run.evidence?.format;
  if (!format) return "declared-only";
  if (format === "repeat-v1" || format === "repeat-v2" || format === "repeat-v3") return "three-pass-metrics-from-retained-outcomes";
  if (["published-report-v1", "lm-eval-summary-v1"].includes(format)) return "aggregate-consistency";
  if (format === "benchmark-suite-v1") {
    if (run.evidence.result.kind === "performance") return "recomputed-performance-metrics";
    if (run.evidence.result.kind === "workload") return "retained-outcome-success-and-summary-consistency";
    return "upstream-summary-consistency";
  }
  return "registered-metrics-recomputed-from-retained-observations";
}

/**
 * Check a normalized record without network access or private service state.
 * A passing record establishes consistency, not truthful execution or admission.
 */
export function verifyRun(run, options = {}) {
  const validation = validateResult(run, options);
  const schemaValid = validation.schemaErrors.length === 0;
  const evidenceValid = schemaValid && validation.evidenceErrors.length === 0;
  const payloadSha256 = schemaValid ? runDigest(run) : null;
  const protocolSha256 = schemaValid ? createHash("sha256").update(canonicalJSON(run.benchmark)).digest("hex") : null;
  const identityErrors = [];
  const expected = options.expectedSha256;
  const receiptStatus = expected === undefined ? "not-supplied" : payloadSha256 === expected && /^[a-f0-9]{64}$/.test(expected) ? "matched" : "mismatch";
  if (receiptStatus === "mismatch") identityErrors.push({path: "expectedSha256", message: "Normalized run digest does not match the supplied SHA-256"});
  const signatureStatus = options.proof === undefined ? "not-supplied" : payloadSha256 && verifyProof(options.proof, payloadSha256) ? "valid-signature" : "invalid-signature";
  if (signatureStatus === "invalid-signature") identityErrors.push({path: "proof", message: "Detached signature does not match this run and its public key"});
  return {
    verifierVersion,
    valid: validation.valid && identityErrors.length === 0,
    schemaValid,
    evidenceStatus: !schemaValid ? "not-checked" : !evidenceValid ? "rejected" : run.evidence ? "consistent" : "not-provided",
    metricCheck: evidenceValid ? metricScope(run) : "not-established",
    payloadSha256,
    protocolSha256,
    receiptStatus,
    signatureStatus,
    executionVerified: false,
    admissionChecked: false,
    errors: [...validation.schemaErrors, ...validation.evidenceErrors, ...identityErrors],
    limitations: [
      "Retained inputs can be fabricated. This check does not observe execution or attest model, hardware, timing, or answers.",
      "Published and upstream summaries are checked only to the scope supported by their registered adapters.",
      "Signature validity binds a key to content; key enrollment, account status, private attachments, moderation, and cross-account evidence reuse are not checked."
    ]
  };
}

/** Accept a normalized run, an array of runs, or the submission envelope {runs}. */
export function verifyDocument(document, options = {}) {
  const runs = Array.isArray(document) ? document : document && typeof document === "object" && Object.keys(document).length === 1 && Array.isArray(document.runs) ? document.runs : [document];
  if (runs.length < 1 || runs.length > 256) throw new Error("Expected 1–256 normalized runs");
  if (runs.length !== 1 && (options.proof !== undefined || options.expectedSha256 !== undefined)) throw new Error("A detached proof or expected SHA-256 requires exactly one run");
  const results = runs.map((run, index) => ({index, ...verifyRun(run, options)}));
  return {schemaVersion: 1, verifierVersion, valid: results.every(result => result.valid), runCount: runs.length, results};
}
