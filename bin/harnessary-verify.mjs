#!/usr/bin/env node
import {readFileSync, readSync, statSync} from "node:fs";
import {verifyDocument, verifierVersion} from "../lib/verification.mjs";
import release from "../registry/bench-release.json" with {type: "json"};

const version = "Harnessary Bench " + release.version;
const usage = `${version}
Offline verifier · core ${release.coreVersion} · verification rules ${verifierVersion}
Usage: harnessary-verify FILE [--proof FILE] [--expected-sha256 HEX] [--allow-synthetic] [--pretty]
       harnessary-verify --version | --verifier-version

FILE contains one normalized run, an array of runs, or {"runs":[...]}.
Use - to read JSON from stdin. No network requests are made.
Exit codes: 0 consistent, 1 rejected, 2 invalid input or usage.
Passing checks do not establish truthful execution or hosted publication eligibility.
`;
const MAX_BYTES = 64 * 1024 * 1024;
function readJSON(path, maxBytes = MAX_BYTES) {
  if (path !== "-" && (!statSync(path).isFile() || statSync(path).size > maxBytes)) throw new Error("Input must be a regular JSON file within the byte limit");
  let bytes;
  if (path === "-") {
    const chunks = [], buffer = Buffer.alloc(64 * 1024);
    let total = 0;
    while (true) {
      const count = readSync(0, buffer, 0, Math.min(buffer.length, maxBytes - total + 1), null);
      if (count === 0) break;
      total += count;
      if (total > maxBytes) throw new Error("Input exceeds the byte limit");
      chunks.push(Buffer.from(buffer.subarray(0, count)));
    }
    bytes = Buffer.concat(chunks, total);
  } else bytes = readFileSync(path);
  if (bytes.length > maxBytes) throw new Error("Input exceeds the byte limit");
  return JSON.parse(bytes.toString("utf8"));
}

try {
  const args = process.argv.slice(2), options = {};
  let input, proofPath, pretty = false;
  if (args.length === 1 && ["--help", "-h"].includes(args[0])) { process.stdout.write(usage); process.exit(0); }
  if (args.length === 1 && args[0] === "--version") { process.stdout.write(version + "\n"); process.exit(0); }
  if (args.length === 1 && args[0] === "--verifier-version") { process.stdout.write(verifierVersion + "\n"); process.exit(0); }
  const seen = new Set();
  for (let i = 0; i < args.length; i++) {
    const arg = args[i];
    if (arg.startsWith("--")) {
      if (seen.has(arg)) throw new Error("Duplicate option: " + arg);
      seen.add(arg);
      if (arg === "--allow-synthetic") options.allowSynthetic = true;
      else if (arg === "--pretty") pretty = true;
      else if (arg === "--proof" || arg === "--expected-sha256") {
        const value = args[++i];
        if (!value || value.startsWith("--")) throw new Error("Missing value for " + arg);
        if (arg === "--proof") proofPath = value;
        else {
          if (!/^[a-f0-9]{64}$/.test(value)) throw new Error("Expected a lowercase SHA-256 digest");
          options.expectedSha256 = value;
        }
      } else throw new Error("Unknown option: " + arg);
    } else if (input === undefined) input = arg;
    else throw new Error("Expected exactly one input path");
  }
  if (input === undefined) throw new Error("An input file is required. Use --help for usage.");
  if (proofPath !== undefined) {
    if (proofPath === "-") throw new Error("The proof must be a separate file");
    options.proof = readJSON(proofPath, 64 * 1024);
  }
  const report = verifyDocument(readJSON(input), options);
  process.stdout.write(JSON.stringify(report, null, pretty ? 2 : undefined) + "\n");
  process.exitCode = report.valid ? 0 : 1;
} catch (error) {
  process.stderr.write(JSON.stringify({error: error instanceof Error ? error.message : "Could not verify input"}) + "\n");
  process.exitCode = 2;
}
