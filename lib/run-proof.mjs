import {createHash,createPublicKey,sign,verify} from "node:crypto";
import {canonicalJSON} from "./core.mjs";
export const proofFormat="harnessary-ed25519-run-v1";
const hex=x=>typeof x==="string"&&/^[a-f0-9]{64}$/.test(x);
export function runDigest(run){return createHash("sha256").update(canonicalJSON({...run,recordedAt:new Date(run.recordedAt).toISOString()})).digest("hex")}
function decode(s,len){
 if(typeof s!=="string"||!/^[A-Za-z0-9_-]+$/.test(s)||s.length>256)throw Error("Invalid base64url");
 const b=Buffer.from(s,"base64url");if(b.length!==len||b.toString("base64url")!==s)throw Error("Noncanonical encoding");return b
}
export function publicIdentity(spki){
 // Ed25519 SPKI DER has a canonical 44-byte encoding.
 const der=decode(spki,44),key=createPublicKey({key:der,format:"der",type:"spki"});
 if(key.asymmetricKeyType!=="ed25519"||!key.export({format:"der",type:"spki"}).equals(der))throw Error("Expected canonical Ed25519 public key");
 return {keyId:createHash("sha256").update(der).digest("hex"),publicSpki:spki,key};
}
function message(keyId,runId){
 if(!hex(keyId)||!hex(runId))throw Error("Invalid run/key digest");
 return Buffer.from(proofFormat+"\n"+keyId+"\n"+runId+"\n","ascii");
}
export function makeProof(run,privateKey){
 if(privateKey.asymmetricKeyType!=="ed25519")throw Error("Expected Ed25519 private key");
 const {keyId,publicSpki}=publicIdentity(createPublicKey(privateKey).export({format:"der",type:"spki"}).toString("base64url"));
 const runId=runDigest(run),signature=sign(null,message(keyId,runId),privateKey).toString("base64url");
 return {format:proofFormat,keyId,publicSpki,runId,signature};
}
export function verifyProof(proof,runId){
 try{
  if(!proof||typeof proof!=="object"||Array.isArray(proof)||Object.keys(proof).sort().join(",")!=="format,keyId,publicSpki,runId,signature"||proof.format!==proofFormat||proof.runId!==runId||!hex(runId))return false;
  const {key,keyId}=publicIdentity(proof.publicSpki);
  return keyId===proof.keyId&&verify(null,message(keyId,runId),key,decode(proof.signature,64));
 }catch{return false}
}
