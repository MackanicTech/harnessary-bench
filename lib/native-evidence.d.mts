import type {Run,Metric,NativeEvidence} from "./types.js";
export const nativeSpec:{id:string;adapter:string;upstream:string;license:string;configKeys:string[]};
export function deriveNativeMetrics(e:NativeEvidence,c:Record<string,unknown>):Metric[];
export function validateNativeEvidence(run:Run):{path:string;message:string}[];
