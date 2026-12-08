import type {Run,Metric,ToolAttempt} from "./types.js";
export const toolSuiteDigest:string;
export const toolSuite:{id:string;version:string;taskSet:string;records:Record<string,string>;tasks:{id:string;recordId:string;prompt:string}[]};
export function deriveToolMetrics(attempts:ToolAttempt[]):Metric[];
export function validateToolEvidence(run:Run):{path:string;message:string}[];
