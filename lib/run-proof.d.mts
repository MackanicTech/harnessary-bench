import type {KeyObject} from "node:crypto";
import type {Run} from "./types.js";
export type RunProof={format:"harnessary-ed25519-run-v1";keyId:string;publicSpki:string;runId:string;signature:string};
export const proofFormat:"harnessary-ed25519-run-v1";
export function runDigest(run:Run):string;
export function publicIdentity(spki:unknown):{keyId:string;publicSpki:string;key:KeyObject};
export function makeProof(run:Run,privateKey:KeyObject):RunProof;
export function verifyProof(proof:unknown,runId:string):boolean;
