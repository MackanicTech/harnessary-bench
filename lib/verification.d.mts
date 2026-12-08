export const verifierVersion: string;
export type ValidationError = {path: string; message: string};
export type VerificationOptions = {allowSynthetic?: boolean; expectedSha256?: string; proof?: unknown};
export type VerificationResult = {
  verifierVersion: string; valid: boolean; schemaValid: boolean;
  evidenceStatus: "not-checked" | "rejected" | "consistent" | "not-provided";
  metricCheck: string; payloadSha256: string | null; protocolSha256: string | null;
  receiptStatus: "not-supplied" | "matched" | "mismatch";
  signatureStatus: "not-supplied" | "valid-signature" | "invalid-signature";
  executionVerified: false; admissionChecked: false; errors: ValidationError[]; limitations: string[];
};
export function validateResult(run: unknown, options?: Pick<VerificationOptions, "allowSynthetic">): {valid: boolean; schemaErrors: ValidationError[]; evidenceErrors: ValidationError[]};
export function verifyRun(run: unknown, options?: VerificationOptions): VerificationResult;
export function verifyDocument(document: unknown, options?: VerificationOptions): {schemaVersion: 1; verifierVersion: string; valid: boolean; runCount: number; results: (VerificationResult & {index: number})[]};
