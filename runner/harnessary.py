#!/usr/bin/env python3
"""Local inventory, smoke evaluation and administrator-reviewed upload CLI."""
import argparse
import json
from pathlib import Path
import os
import platform
import subprocess
import sys
import urllib.request
from collections import Counter
from urllib.parse import urlsplit
import chat_smoke
import tool_smoke
import native_bench
import stream_perf
import arc_eval
import matrix
import external_eval
import benchmark_suite

def cpu_name():
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition(":")
            if sep and key.strip() in ("model name", "Hardware") and value.strip():
                return value.strip()
    except OSError:
        pass
    return platform.processor() or platform.machine() or None

def detect():
    try:
        ram = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // (1024 * 1024)
    except (ValueError, OSError, AttributeError):
        ram = None
    groups = Counter()
    try:
        output = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            text=True, timeout=5, stderr=subprocess.DEVNULL)
        for row in output.strip().splitlines():
            name, memory = row.rsplit(",", 1)
            groups[(name.strip(), int(memory.strip()))] += 1
    except (OSError, subprocess.SubprocessError, ValueError):
        print("NVIDIA GPU inventory unavailable; empty GPU list is not proof of CPU-only hardware.", file=sys.stderr)
    return {"id":"local", "os":platform.system()+" "+platform.release(), "cpu":cpu_name(),
            "ramMiB":ram, "gpus":[{"name":n,"vramMiB":m,"count":c} for (n,m),c in sorted(groups.items())]}

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def submit(path, url, contributor=False):
    parsed = urlsplit(url)
    if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ("","/"):
        raise ValueError("Provide a base URL without credentials, path, query or fragment")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname in ("localhost","127.0.0.1","::1")):
        raise ValueError("HTTPS required except for localhost")
    token_env = "HARNESSARY_CONTRIBUTOR_TOKEN" if contributor else "HARNESSARY_INGEST_TOKEN"
    token = os.environ.get(token_env)
    if not token:
        raise ValueError("Set "+token_env)
    with open(path, "rb") as f:
        payload = f.read(256*1024+1)
    if len(payload)>256*1024:
        raise ValueError("Run exceeds 256 KiB")
    run=json.loads(payload)
    if contributor:
        payload=json.dumps({"publishConsent":True,"run":run},ensure_ascii=False,separators=(",",":"),allow_nan=False).encode("utf-8")
    req = urllib.request.Request(url.rstrip("/")+("/api/submissions" if contributor else "/api/runs"), data=payload,
        headers={"Content-Type":"application/json","Authorization":"Bearer "+token},method="POST")
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=30) as response:
        print(response.read().decode())

def init_stack(args):
    dest=Path(args.output)
    if dest.exists():
        raise ValueError("Output file already exists")
    def name(value):
        if not value.strip() or len(value)>500:
            raise ValueError("Names and revisions must be 1–500 characters")
        return value.strip()
    def revision(value):
        return None if value=="unknown" else name(value)
    components=[{"id":"model","kind":"model","name":name(args.model),"version":revision(args.model_revision),"hostId":"local","config":{}},
                {"id":"engine","kind":"engine","name":name(args.engine),"version":revision(args.engine_revision),"hostId":"local","config":{}}]
    edges=[{"from":"model","to":"engine","relation":"served-by"}]
    if args.quantization:
        components.append({"id":"quantization","kind":"quantization","name":name(args.quantization),"version":None,"hostId":"local","config":{}})
        edges.append({"from":"model","to":"quantization","relation":"uses"})
    if args.api_model:
        components[0]["config"]["apiModel"]=name(args.api_model)
    stack={"name":name(args.label or args.model+" on "+args.engine),"execution":"local-inference","hosts":[detect()],"components":components,"edges":edges}
    with dest.open("x",encoding="utf-8") as out:
        json.dump(stack,out,ensure_ascii=False,indent=2)
        out.write("\n")
    print("Saved "+str(dest)+". Review hardware, revisions, actual execution location and settings; no upload occurred.")

def main():
    local_commands={"--version","memory","ranked","paired","init","doctor","prepare","plan","monitor","status","pause","resume","stop","score","diagnose","dashboard","calibrate","history","reprocess","export-diagnostics","export-submission","_worker"}
    if len(sys.argv)>1 and (sys.argv[1] in local_commands or sys.argv[1]=="run" and ("--preset" in sys.argv or "--plan" in sys.argv)):
        from bench_cli import main as bench_main
        return bench_main(sys.argv[1:])
    p = argparse.ArgumentParser(description=__doc__, epilog="For local paired tests use paired --help.")
    s = p.add_subparsers(dest="command", required=True)
    s.add_parser("detect",help="Print local inventory; no upload")
    init=s.add_parser("init-stack",help="Create a reviewed local inference stack manifest using detected host inventory")
    init.add_argument("--model",required=True)
    init.add_argument("--model-revision",required=True,help="Exact revision or literal unknown")
    init.add_argument("--engine",required=True)
    init.add_argument("--engine-revision",required=True,help="Exact revision or literal unknown")
    init.add_argument("--quantization")
    init.add_argument("--api-model")
    init.add_argument("--label")
    init.add_argument("--confirm-inference-host",action="store_true",required=True,help="Confirm the detected host actually runs model inference, not a remote proxy")
    init.add_argument("--output",required=True)
    u=s.add_parser("submit",help="Upload an explicitly reviewed run")
    u.add_argument("path")
    u.add_argument("--url",required=True)
    u.add_argument("--confirm-public",action="store_true",required=True,help="Confirm the manifest contains only publishable data")
    c=s.add_parser("contribute",help="Submit a run for review using HARNESSARY_CONTRIBUTOR_TOKEN")
    c.add_argument("path")
    c.add_argument("--url",required=True)
    c.add_argument("--confirm-public",action="store_true",required=True,help="Consent to publication after operator review")
    chat_smoke.add_parser(s)
    tool_smoke.add_parser(s)
    native_bench.add_parser(s)
    stream_perf.add_parser(s)
    arc_eval.add_parser(s)
    matrix.add_parser(s)
    external_eval.add_parser(s)
    benchmark_suite.add_parser(s)
    args=p.parse_args()
    try:
        if args.command=="detect":
            print(json.dumps(detect(),indent=2))
        elif args.command=="init-stack":
            init_stack(args)
        elif args.command=="run":
            chat_smoke.execute(args)
        elif args.command=="tool-run":
            tool_smoke.execute(args)
        elif args.command=="llama-bench-import":
            native_bench.execute(args)
        elif args.command=="perf-run":
            stream_perf.execute(args)
        elif args.command=="arc-run":
            arc_eval.execute(args)
        elif args.command in ("inspect-import","harbor-import"):
            external_eval.execute(args)
        elif args.command in ("matrix-plan","matrix-run","matrix-status"):
            return matrix.execute(args)
        elif args.command.startswith("suite-"):
            return benchmark_suite.execute(args)
        else:
            submit(args.path,args.url,contributor=args.command=="contribute")
    except (OSError,ValueError) as e:
        print(str(e),file=sys.stderr)
        return 1
    return 0

if __name__=="__main__":
    raise SystemExit(main())
