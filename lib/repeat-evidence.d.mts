import type {Run,Stack} from "./types.js";
export function combinePasses(stack:Stack,task:string,reports:unknown[]):Run;
export function validateRepeatEvidence(run:Run):{path:string;message:string}[];
