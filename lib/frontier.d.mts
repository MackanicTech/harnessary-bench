import type {RecordEntry,Metric} from "./types.js";
export function metricIdentity(m:Metric):string;
export function observedFrontier(records:RecordEntry[],protocol:string,qualityKey:string,resourceKey:string):{id:string;name:string;quality:number;resource:number;verification:string;frontier:boolean}[];
