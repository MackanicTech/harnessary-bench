// Generate identical, inspectable inputs for the Python kit and JS verifier.
import {createHash} from "node:crypto";
import {readFileSync, writeFileSync} from "node:fs";
import {canonicalJSON} from "../lib/core.mjs";
import {selectField, promptRows} from "../lib/challenges-v3/index.mjs";
import {planning, routePairs} from "../lib/challenges-v3/planning.mjs";
import {rng} from "../lib/challenges-v3/random.mjs";

const hash = text => createHash("sha256").update(text).digest("hex");
function dispatch(level) {
  const id = "dispatch-"+level;
  const random = rng("ranked/v2/"+id+"/labels");
  const cases = routePairs(level).flatMap(pair => {
    const pairId = random.token(10);
    return pair.map(c => ({...c,id:id+"-"+random.token(10),pairId}));
  });
  return {id,title:planning.title+" ("+level+")",instructions:planning.instructions,
    cases:random.shuffle(cases)};
}
const tasks = [
  ...["easy","medium","hard"].map(dispatch),
  ...["coding","evidence","inventory","reschedule"].map(id=>selectField(id,"standard"))
].map(({id,title,instructions,tools,cases})=>{
  const suffix = id==="inventory" ? "" :
    "\nUse bare JSON for the final answer. Do not wrap it in Markdown or add commentary.";
  const test = {id,title,instructions:instructions+suffix,...(tools?{tools}:{}),cases};
  return {test,datasetSha256:hash(canonicalJSON(test)),promptSha256:hash(promptRows(test))};
});
const scorerSha256 = hash(["runner/paired_engine.py","runner/ranked.py"].map(path=>
  readFileSync(new URL("../"+path,import.meta.url),"utf8").replaceAll("\r\n","\n")).join("\n"));
const path = new URL("../registry/ranked-v2.json",import.meta.url);
const output = JSON.stringify({scorerSha256,tasks})+"\n";
if (process.argv.includes("--check")) {
  if (readFileSync(path,"utf8")!==output) throw Error("Regenerate ranked inputs with node scripts/build-ranked.mjs");
} else writeFileSync(path,output);
