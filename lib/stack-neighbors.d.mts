import type {Run,Stack,Metric,Component,Benchmark} from "./types.js";
export function projectedStack(stack:Stack,componentId:string):(Omit<Stack,"name"|"components">&{components:(Component|Pick<Component,"id"|"kind"|"hostId">)[]});
export function neighborContext(run:Run,componentId:string,metricId:string):{projection:(Omit<Stack,"name"|"components">&{components:(Component|Pick<Component,"id"|"kind"|"hostId">)[]});component:Component;metric:Metric;benchmark:Benchmark;origin:string;evidenceFormat:string|null};
export function isNeighbor(a:Run,b:Run,componentId:string,metricId:string):boolean;
