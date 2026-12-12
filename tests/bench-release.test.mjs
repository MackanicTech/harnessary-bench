import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {execFileSync} from "node:child_process";
import {fileURLToPath} from "node:url";
import test from "node:test";
import release from "../registry/bench-release.json" with {type:"json"};
import pkg from "../package.json" with {type:"json"};
import {verifierVersion} from "../lib/verification.mjs";

const root=new URL("../",import.meta.url);
const read=name=>readFileSync(new URL(name,root),"utf8");
const verifier=flag=>execFileSync(process.execPath,[fileURLToPath(new URL("bin/harnessary-verify.mjs",root)),flag],
  {encoding:"utf8",windowsHide:true}).trim();

test("public release, Python package and SDK agree while the core keeps its own package version",()=>{
  for(const number of Object.values(release))assert.match(number,/^(0|[1-9]\d*)(\.(0|[1-9]\d*)){2}$/);
  assert.equal(read("pyproject.toml").match(/^version\s*=\s*"([^"]+)"$/m)?.[1],release.version);
  assert.equal(read("sdk/harnessary/__init__.py").match(/^__version__\s*=\s*"([^"]+)"$/m)?.[1],release.version);
  assert.equal(pkg.version,release.coreVersion);
  assert.equal(read("docs/release-"+release.version+".md").split(/\r?\n/,1)[0],"# Harnessary Bench "+release.version);
  assert.ok(read("docs/releases.md").includes(
    `| [${release.version}](release-${release.version}.md) | ${release.portableKitVersion} | ${release.coreVersion} |`));
});

test("verifier distinguishes the Bench release from the rules in a verification result",()=>{
  assert.equal(verifier("--version"),"Harnessary Bench "+release.version);
  assert.equal(verifier("--verifier-version"),verifierVersion);
});
