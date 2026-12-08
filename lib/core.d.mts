import type {Stack,Run,RecordEntry,Machine} from "./types.js";
export const executionKinds:string[];
export const componentKinds:string[];
export const protocols:string[];
export function validateRun(x:unknown,options?:{allowSynthetic?:boolean}):{path:string;message:string}[];
export function canonicalJSON(x:unknown):string;
export function protocolKey(run:Run):string;
export function hardwareMatch(stack:Stack,machine:Machine):string;
export function filterRuns(records:RecordEntry[],filters:{query?:string;benchmark?:string;protocol?:string;execution?:string;machine?:Machine}):RecordEntry[];
export function demoRuns():RecordEntry[];

export function machineFromInventory(value:unknown):Machine|null;
