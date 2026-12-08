import type {Run,Metric,Attempt} from "./types.js";
export const suiteDigest:string;
export const smokeSuite:{id:string;version:string;taskSet:string;system:string;tasks:{id:string;prompt:string;answer:string}[]};
export function deriveSmokeMetrics(attempts:Attempt[]):Metric[];
export function validateEvidence(run:Run):{path:string;message:string}[];
