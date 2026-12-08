import type {Run,Metric} from "./types.js";
export type Identity=[id:string,unit:string,method:string,sampleSize:number|null];
export type ReproductionComparison={metric:Identity;tolerance:number;baseline:number;candidate:number;delta:number;agreement:"within-tolerance"|"outside-tolerance";baselineEvidenceSha256:string;candidateEvidenceSha256:string;stackSha256:string;protocolSha256:string;scope:string};
export function metricIdentity(m:Metric):Identity;
export function compareReproduction(a:Run,b:Run,metric:unknown,tolerance:unknown):ReproductionComparison;
