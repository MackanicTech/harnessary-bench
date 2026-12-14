import type {Run,Stack} from "./types.js";
export function combinePasses(stack:Stack,task:string,reports:unknown[]):Run;
export function validateRepeatEvidence(run:Run):{path:string;message:string}[];
export function pairDiagnostics(run:Run):{observations:number;strict:number;content:number;completed:number;passScores:number[];scenarios:{scenario:string;observations:number;strict:number;content:number}[]};
