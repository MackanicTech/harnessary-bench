import type {Stack} from "./types.js";
export function inspectStack(stack:unknown,modelId:string,memory?:"ram"|"vram"|"unified"|null):{blockers:string[];advice:string[]};
export function context(stack:Stack):unknown;
export const practical:string[];
