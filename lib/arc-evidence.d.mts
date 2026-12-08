import type {Run,Metric,ArcAttempt} from "./types.js";
export const arcSpec:{id:string;version:string;revision:string;splits:Record<string,{count:number;sha256:string}>};
export function deriveArcMetrics(attempts:ArcAttempt[]):Metric[];
export function validateArcEvidence(run:Run):{path:string;message:string}[];
