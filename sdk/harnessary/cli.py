"""Installable Harnessary command line: connect once, normalize, preflight and submit."""
import argparse
import getpass
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import webbrowser
from . import __version__
from .client import Client,APIError,origin,config_dir,base_url,json_bytes,profile_name
from .artifacts import normalize,check_all,legacy,load,RUNNER
from .queue import enqueue,sync_one,list_entries,atomic

def emit(x):print(json.dumps(x,indent=2,ensure_ascii=False))
def add_origin(p):p.add_argument("--url",help="API origin (default saved origin, HARNESSARY_URL or https://harnessary.com)")
def login(args):
    url=origin(args.url);c=Client(url,token="")
    keyring=None
    if not args.show_token:
        try:
            import keyring
            if keyring.get_keyring().priority<=0:raise RuntimeError("No secure keyring")
        except Exception:raise ValueError("Install harnessary[login] with a working OS keyring; for a headless shell use --show-token explicitly") from None
    elif not sys.stdout.isatty():
        raise ValueError("--show-token requires an interactive terminal, never a CI log")
    d=c.request("/auth/device",{"label":args.label},auth=False)
    print("Open "+url+"/connect and enter code "+d["userCode"],file=sys.stderr,flush=True)
    if not args.no_browser:webbrowser.open(url+"/connect")
    deadline=time.monotonic()+d["expiresIn"]
    while time.monotonic()<deadline:
        time.sleep(d["interval"])
        result=c.request("/auth/device/token",{"deviceCode":d["deviceCode"]},auth=False)
        if result["status"]!="authorized":continue
        token=result["token"]
        if args.show_token:print(token)
        else:
            try:keyring.set_password("Harnessary "+url,"contribution",token)
            except Exception:
                # No plaintext fallback. Revoke a credential that could not be saved.
                try:Client(url,token=token).request("/clients/"+result["tokenId"],method="DELETE")
                except Exception:pass
                raise ValueError("OS keyring refused to save token; pair again using a working keyring") from None
        p=config_dir();p.mkdir(parents=True,mode=0o700,exist_ok=True);atomic(p/"settings.json",{"url":url})
        print("Connected to "+url+". Credential expires "+result["expiresAt"],file=sys.stderr)
        return
    raise ValueError("Pairing expired; run login again")
def print_receipts(c,x):
    for r in x.get("submissions",[]):
        print(r["status"]+": "+r["id"]+(" · "+c.url+r["url"] if r.get("url") else " · awaiting review" if r["status"]=="pending" else ""))
def get_stack(args,c):
    if getattr(args,"profile",None) and getattr(args,"stack",None):raise ValueError("Choose --profile or --stack, not both")
    return c.profile(args.profile)["stack"] if getattr(args,"profile",None) else None
def normalized_input(args,c):
    rows,notes=normalize(args.path,stack=args.stack,plan=args.plan,model_file=args.model_file,confirm_report_host=args.confirm_report_host,include_outline=args.event_outline,profile=get_stack(args,c))
    for note in notes:print(note,file=sys.stderr)
    return check_all(rows)
def submit_rows(rows,args,c):
    if getattr(args,"output",None):
        with Path(args.output).open("xb") as f:f.write(json_bytes(rows))
    if not args.publish:
        emit({"mode":"local-preview","count":len(rows),"runs":[{"stack":r["stack"],"benchmark":r["benchmark"],"metrics":r["metrics"],"source":r["source"],"evidenceFormat":r.get("evidence",{}).get("format")} for r in rows],"note":"No upload. Inspect full normalized output using --output, then explicitly use --publish to stage."})
        return
    q=enqueue(rows,c.url);print("Private queue item "+q,file=sys.stderr,flush=True)
    if args.queue:return
    result=sync_one(q,c);print_receipts(c,result)
def run_eval(args,c):
    stack=get_stack(args,c)
    if stack is None:
        if not args.stack:raise ValueError("Provide a reviewed --stack or reusable --profile")
        stack=load(args.stack,256*1024)
    output=Path(args.output)
    if output.exists():raise ValueError("Output exists")
    sub={"chat":"run","tool":"tool-run","perf":"perf-run","arc":"arc-run"}.get(args.benchmark)
    if not sub:raise ValueError("Supported run adapters: chat, tool, perf, arc")
    with tempfile.TemporaryDirectory(prefix="harnessary-run-") as t:
        sp=Path(t)/"stack.json";sp.write_bytes(json_bytes(stack))
        cmd=[sub,"--stack",sp,"--model-component",args.model_component,"--api-model",args.api_model,"--endpoint",args.endpoint,"--output",output,"--timeout",args.timeout]
        if args.max_tokens:cmd+=["--max-tokens",args.max_tokens]
        if sub in ("run","tool-run"):cmd+=["--repeats",args.repeats]
        elif sub=="perf-run":
            cmd+=["--prompt-repeat",args.prompt_repeat,"--requests",args.requests,"--warmups",args.warmups,"--concurrency",args.concurrency]
            if args.sample_host:cmd.append("--sample-host")
            if args.no_usage_request:cmd.append("--no-usage-request")
        else:
            if not args.dataset or not args.split or not args.count:raise ValueError("ARC requires explicit dataset, split and count")
            cmd+=["--dataset",args.dataset,"--split",args.split,"--offset",args.offset,"--count",args.count]
        legacy(cmd)
    if args.publish:
        q=enqueue([load(output,256*1024)],c.url);print("Private queue item "+q,file=sys.stderr,flush=True)
        if not args.queue:print_receipts(c,sync_one(q,c))
def build_parser():
    p=argparse.ArgumentParser(prog="harnessary",description=__doc__,epilog="Local Bench commands: memory, ranked, paired, init, doctor, prepare, plan, run --preset standard, monitor, status --json, pause, stop, resume, score, diagnose, calibrate, dashboard, history, reprocess, export-diagnostics, export-submission. Each accepts --help. Use status --remote for hosted submission status.")
    p.add_argument("--version", action="version", version="Harnessary Bench " + __version__)
    s=p.add_subparsers(dest="command",required=True)
    x=s.add_parser("login");add_origin(x);x.add_argument("--label",default="Harnessary CLI");x.add_argument("--no-browser",action="store_true");x.add_argument("--show-token",action="store_true",help="Display token in interactive terminal instead of storing in OS keyring")
    for cmd in ("whoami","logout","status","benchmarks","sync","queue"):
        x=s.add_parser(cmd);add_origin(x)
        if cmd=="status":x.add_argument("id",nargs="?")
        if cmd=="sync":x.add_argument("id");x.add_argument("--publish",required=True,action="store_true")
    for cmd in ("submit","validate"):
        x=s.add_parser(cmd);add_origin(x);x.add_argument("path");x.add_argument("--stack");x.add_argument("--profile");x.add_argument("--plan");x.add_argument("--model-file");x.add_argument("--confirm-report-host",action="store_true");x.add_argument("--event-outline",action="store_true");x.add_argument("--output",help="New file containing normalized runs")
        if cmd=="submit":x.add_argument("--publish",action="store_true");x.add_argument("--queue",action="store_true")
    x=s.add_parser("artifact");add_origin(x);x.add_argument("action",choices=["list","add","delete"]);x.add_argument("id");x.add_argument("path",nargs="?");x.add_argument("--sha256");x.add_argument("--private-review",action="store_true")
    x=s.add_parser("profile");add_origin(x);x.add_argument("action",choices=["list","get","save","delete"]);x.add_argument("name",nargs="?");x.add_argument("--stack");x.add_argument("--output")
    x=s.add_parser("run");add_origin(x);x.add_argument("--benchmark",required=True,choices=["chat","tool","perf","arc"]);x.add_argument("--stack");x.add_argument("--profile");x.add_argument("--model-component",default="model");x.add_argument("--api-model",required=True);x.add_argument("--endpoint",required=True);x.add_argument("--output",required=True);x.add_argument("--publish",action="store_true");x.add_argument("--queue",action="store_true");x.add_argument("--timeout",type=int,default=60);x.add_argument("--max-tokens",type=int);x.add_argument("--repeats",type=int,default=1);x.add_argument("--prompt-repeat",type=int,default=16);x.add_argument("--requests",type=int,default=8);x.add_argument("--warmups",type=int,default=1);x.add_argument("--concurrency",type=int,default=1);x.add_argument("--sample-host",action="store_true");x.add_argument("--no-usage-request",action="store_true");x.add_argument("--dataset");x.add_argument("--split");x.add_argument("--offset",type=int,default=0);x.add_argument("--count",type=int)
    x=s.add_parser("matrix");add_origin(x);x.add_argument("plan");x.add_argument("--output-dir",required=True);x.add_argument("--execute",required=True,action="store_true");x.add_argument("--resume",action="store_true");x.add_argument("--publish",action="store_true");x.add_argument("--queue",action="store_true")
    return p
def main(argv=None):
    argv=list(sys.argv[1:] if argv is None else argv)
    local_commands={"memory","ranked","paired","init","doctor","prepare","plan","monitor","pause","stop","resume","score","diagnose","dashboard","calibrate","history","reprocess","export-diagnostics","export-submission","_worker"}
    is_local=bool(argv) and (argv[0] in local_commands or argv[0]=="run" and "--benchmark" not in argv or argv[0]=="status" and "--remote" not in argv)
    if is_local:
        # Load only the installed runner (or this checkout), never cwd modules.
        sys.path.insert(0,str(RUNNER.parent))
        try:
            from bench_cli import main as bench_main
            return bench_main(argv)
        finally:
            sys.path.remove(str(RUNNER.parent))
    if argv and argv[0]=="status" and "--remote" in argv:
        argv.remove("--remote")
    # All legacy evaluation/detection commands remain available in installed distribution.
    if argv and (argv[0].startswith("suite-") or argv[0] in ("detect","init-stack","tool-run","perf-run","arc-run","matrix-plan","matrix-run","matrix-status","inspect-import","harbor-import","llama-bench-import") or argv[0]=="legacy"):
        try:legacy(argv[1:] if argv[0]=="legacy" else argv);return 0
        except (ValueError,OSError) as e:print(str(e),file=sys.stderr);return 1
    args=build_parser().parse_args(argv)
    try:
        if args.command=="login":login(args);return 0
        c=Client(getattr(args,"url",None))
        if getattr(args,"queue",False) and not getattr(args,"publish",False):raise ValueError("--queue requires --publish consent")
        if args.command=="whoami":emit(c.account())
        elif args.command=="logout":
            a=c.account()
            if not a["clientId"]:raise ValueError("Invitation token cannot be logged out; unset HARNESSARY_TOKEN")
            c.request("/clients/"+a["clientId"],method="DELETE")
            try:
                import keyring
                keyring.delete_password("Harnessary "+c.url,"contribution")
            except Exception:pass
            print("Client credential revoked.")
        elif args.command=="benchmarks":emit(c.benchmarks())
        elif args.command=="status":emit(c.status(args.id))
        elif args.command=="queue":emit(list_entries())
        elif args.command=="sync":print_receipts(c,sync_one(args.id,c))
        elif args.command=="submit":submit_rows(normalized_input(args,c),args,c)
        elif args.command=="validate":
            rows=normalized_input(args,c);out=[]
            for i in range(0,len(rows),10):out.extend(c.validate(rows[i:i+10])["results"])
            emit(out);return 0 if all(r["valid"] for r in out) else 2
        elif args.command=="artifact":
            if args.action=="list":emit(c.list_artifacts(args.id))
            elif args.action=="add":
                if not args.path:raise ValueError("Artifact path required")
                emit(c.attach_artifact(args.id,args.path,private_review=args.private_review))
            else:
                if not args.sha256:raise ValueError("--sha256 required")
                emit(c.delete_artifact(args.id,args.sha256))
        elif args.command=="profile":
            if args.action!="list" and not args.name:raise ValueError("Profile name required")
            if args.action=="list":emit(c.profile())
            elif args.action=="save":
                if not args.stack:raise ValueError("Explicit reviewed --stack required")
                emit(c.save_profile(args.name,load(args.stack,256*1024)))
            elif args.action=="delete":emit(c.delete_profile(args.name))
            else:
                result=c.profile(args.name)
                if args.output:
                    with Path(args.output).open("xb") as f:f.write(json_bytes(result["stack"]))
                else:emit(result)
        elif args.command=="run":run_eval(args,c)
        elif args.command=="matrix":
            cmd=["matrix-run","--plan",args.plan,"--output-dir",args.output_dir,"--execute"]
            if args.resume:cmd.append("--resume")
            legacy(cmd)
            if args.publish:
                rows,notes=normalize(args.output_dir)
                for note in notes:print(note,file=sys.stderr)
                q=enqueue(rows,c.url);print("Private queue item "+q,file=sys.stderr,flush=True)
                if not args.queue:print_receipts(c,sync_one(q,c))
        return 0
    except (ValueError,APIError,OSError,KeyError,TypeError) as e:
        print(str(e),file=sys.stderr);return 1
    except KeyboardInterrupt:
        print("Interrupted; retained local results and queue receipts remain available.",file=sys.stderr);return 130
