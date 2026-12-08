import test from "node:test";import assert from "node:assert/strict";
import {resolveIdentity,identityCatalog,buildRegistry,matchesIdentity} from "../lib/identity-registry.mjs";
test("exact label aliases resolve without merging variants, revisions, or evaluator/harness roles",()=>{
 assert.equal(resolveIdentity("gpu","NVIDIA GeForce RTX 5090").id,"gpu-rtx-5090");assert.equal(resolveIdentity("gpu","NVIDIA RTX 5090").id,"gpu-rtx-5090");
 assert.equal(resolveIdentity("gpu","NVIDIA GeForce RTX 5090 Laptop GPU").id,null);
 assert.notEqual(resolveIdentity("model","Qwen/Qwen2.5-0.5B-Instruct").id,resolveIdentity("model","Qwen/Qwen2.5-0.5B-Instruct-GGUF").id);
 assert.equal(resolveIdentity("harness","Inspect AI").id,null);assert.equal(resolveIdentity("environment","Inspect AI").id,"inspect-ai");
 const e=resolveIdentity("engine","llama.cpp");assert.ok(matchesIdentity({components:[{kind:"engine",name:"llama-cpp",version:"different"}],hosts:[]},e));
 assert.throws(()=>buildRegistry({schemaVersion:1,entries:[...identityCatalog,{...identityCatalog[0],id:"duplicate"}]}));
});
