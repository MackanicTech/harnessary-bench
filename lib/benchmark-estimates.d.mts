import type {RecordEntry} from "./types.js";
export type EstimateRequest={hardware:{gpu?:string;count?:number;vramMiB?:number;ramMiB?:number};recipe:{model?:string;modelRevision?:string;quantization?:string;engine?:string;contextTokens?:number;outputClass?:string;concurrency?:number;cachePolicy?:string};benchmarkIds:string[]};
export type EstimateRates={prefillTps:number;decodeTps:number;source:string;prefillIncludesOverhead:boolean;label:string;runCount:number;machineCount:null;hardwareProfileCount:number;uncertainty:string;coverage:string;matches:{runId:string;recordedAt:string}[];ranges?:{prefillTps:number[];decodeTps:number[]}};
export function validateEstimateRequest(input:unknown):EstimateRequest;
export function defaultEstimateRates(reason?:string):EstimateRates;
export function suggestEstimateRates(records:RecordEntry[],input:unknown,options?:{now?:number}):EstimateRates;
