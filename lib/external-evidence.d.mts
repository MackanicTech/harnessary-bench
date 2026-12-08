import type {Run,Metric,ExternalRow} from "./types.js";
export function deriveExternalMetrics(rows:ExternalRow[]):Metric[];
export function validateExternalEvidence(run:Run):{path:string;message:string}[];
