import type {Run,Metric,PerfEvidence} from "./types.js";
export const perfSpec:{id:string;version:string;taskSet:string;adapter:string};
export const perfDigest:string;
export function derivePerfMetrics(e:PerfEvidence):Metric[];
export function validatePerfEvidence(run:Run):{path:string;message:string}[];
