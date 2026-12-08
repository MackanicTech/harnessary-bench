import test from "node:test";
import assert from "node:assert/strict";
import {machineFromInventory} from "../lib/core.mjs";
test("imports actual MiB without rounding to nominal capacity",()=>{
 const input={ramMiB:64221,gpus:[{name:"NVIDIA RTX 5090",vramMiB:32607,count:1}]};
 assert.deepEqual(machineFromInventory(input),{gpu:"NVIDIA RTX 5090",count:1,ramMiB:64221,vramMiB:32607});
});
test("does not guess missing, invalid or mixed inventory",()=>{
 assert.equal(machineFromInventory({ramMiB:65536,gpus:[]}),null);
 assert.equal(machineFromInventory({ramMiB:65536,gpus:[{name:"a",vramMiB:null,count:1}]}),null);
 assert.equal(machineFromInventory({ramMiB:65536,gpus:[{name:"a",vramMiB:100,count:1},{name:"b",vramMiB:100,count:1}]}),null);
});
