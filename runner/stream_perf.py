"""Bounded OpenAI-compatible SSE workload, client timing, optional whole-host samples."""
import concurrent.futures
import copy
import datetime
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
from resource_paths import REGISTRY_DIR
import socket
import statistics
import subprocess
import threading
import time
import urllib.error
import urllib.request
from chat_smoke import NoRedirect, endpoint_url, usage_token

SPEC=json.loads((REGISTRY_DIR / "stream-performance-v1.json").read_text(encoding="utf-8"))
DIGEST=hashlib.sha256(json.dumps(SPEC,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
MAX_BYTES=4*1024*1024
MAX_LINE=256*1024
def ms(origin):return max(0,min(2147483647,round((time.monotonic()-origin)*1000)))
def request(url,model,prompt,index,origin,max_tokens,timeout,include_usage):
    # Each worker owns its opener. Proxy and redirect handling are disabled.
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    payload={"model":model,"messages":[{"role":"system","content":SPEC["system"]},{"role":"user","content":prompt}],"temperature":0,"max_tokens":max_tokens,"stream":True}
    if include_usage:payload["stream_options"]={"include_usage":True}
    headers={"Content-Type":"application/json","Accept":"text/event-stream"}
    if os.environ.get("HARNESSARY_MODEL_API_KEY"):headers["Authorization"]="Bearer "+os.environ["HARNESSARY_MODEL_API_KEY"]
    req=urllib.request.Request(url,json.dumps(payload).encode(),headers,method="POST")
    started=time.monotonic()
    a={"request":index,"startMs":ms(origin),"elapsedMs":0,"status":"incomplete-stream","firstOutputMs":None,"firstVisibleMs":None,"lastOutputMs":None,"outputEvents":0,"visibleBytes":0,"reasoningBytes":0,"finishReason":None,"promptTokens":None,"completionTokens":None,"reasoningTokens":None}
    seen=0;done=False;fields=[]
    def consume(data):
        nonlocal done
        if data=="[DONE]":done=True;return
        obj=json.loads(data)
        if not isinstance(obj,dict) or obj.get("error"):raise ValueError("Invalid event")
        usage=obj.get("usage")
        if isinstance(usage,dict):
            p,c=usage_token(usage.get("prompt_tokens")),usage_token(usage.get("completion_tokens"))
            d=usage.get("completion_tokens_details")
            r=usage_token(d.get("reasoning_tokens")) if isinstance(d,dict) else None
            a.update(promptTokens=p,completionTokens=c,reasoningTokens=r if r is not None and c is not None and r<=c else None)
        choices=obj.get("choices")
        if not isinstance(choices,list) or len(choices)>1:raise ValueError("Expected single streamed choice")
        if not choices:return
        choice=choices[0]
        if not isinstance(choice,dict) or choice.get("index",0)!=0:raise ValueError("Unexpected choice")
        delta=choice.get("delta") or {}
        if not isinstance(delta,dict) or delta.get("tool_calls") or delta.get("function_call"):raise ValueError("Tool output not part of performance workload")
        visible=delta.get("content") or ""
        reasoning=delta.get("reasoning_content") or delta.get("reasoning") or ""
        if not isinstance(visible,str) or not isinstance(reasoning,str):raise ValueError("Expected text delta")
        if visible or reasoning:
            t=ms(started)
            if a["firstOutputMs"] is None:a["firstOutputMs"]=t
            if visible and a["firstVisibleMs"] is None:a["firstVisibleMs"]=t
            a["lastOutputMs"]=t;a["outputEvents"]+=1
            a["visibleBytes"]+=len(visible.encode("utf-8"));a["reasoningBytes"]+=len(reasoning.encode("utf-8"))
        reason=choice.get("finish_reason")
        if reason is not None:
            if not isinstance(reason,str):raise ValueError("Invalid finish reason")
            a["finishReason"]=reason if reason in ("stop","length","content_filter") else "other"
    try:
        with opener.open(req,timeout=timeout) as response:
            if "text/event-stream" not in (response.headers.get("Content-Type") or "").lower():raise ValueError("Expected SSE")
            while not done:
                if time.monotonic()-started>timeout:raise TimeoutError()
                raw=response.readline(MAX_LINE+1)
                if not raw:
                    # An unfinished event is not a completed SSE frame.
                    break
                seen+=len(raw)
                if len(raw)>MAX_LINE or seen>MAX_BYTES:
                    a["status"]="oversize";break
                line=raw.decode("utf-8").rstrip("\r\n")
                if not line:
                    if fields:
                        consume("\n".join(fields));fields=[]
                elif line.startswith("data:"):
                    fields.append(line[5:].lstrip(" "))
            if done and a["firstOutputMs"] is not None and a["finishReason"] is not None:a["status"]="ok"
    except urllib.error.HTTPError as e:
        e.close();a["status"]="http-error"
    except (TimeoutError,socket.timeout):
        a["status"]="timeout"
    except urllib.error.URLError as e:
        a["status"]="timeout" if isinstance(e.reason,(TimeoutError,socket.timeout)) else "network-error"
    except (OSError,http.client.HTTPException):
        a["status"]="network-error"
    except (ValueError,KeyError,IndexError,TypeError,UnicodeError):
        a["status"]="invalid-response"
    a["elapsedMs"]=ms(started)
    if a["status"]!="ok":a.update(promptTokens=None,completionTokens=None,reasoningTokens=None)
    return a

def host_sample(origin):
    ram=None;gpus=None
    try:
        vals={}
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            key,sep,value=line.partition(":")
            if sep and key in ("MemTotal","MemAvailable"):vals[key]=int(value.split()[0])
        if vals["MemTotal"]>=vals["MemAvailable"]>=0:ram=(vals["MemTotal"]-vals["MemAvailable"])//1024
    except (OSError,KeyError,ValueError):pass
    try:
        out=subprocess.check_output(["nvidia-smi","--query-gpu=memory.used","--format=csv,noheader,nounits"],text=True,timeout=2,stderr=subprocess.DEVNULL)
        values=[int(v.strip()) for v in out.splitlines() if v.strip()]
        if 1<=len(values)<=64 and all(0<=v<=2147483647 for v in values):gpus=values
    except (OSError,subprocess.SubprocessError,ValueError):pass
    return {"elapsedMs":ms(origin),"ramUsedMiB":ram,"gpuUsedMiB":gpus}

def sampler(origin,stop,samples,cap):
    while not stop.is_set():
        if len(samples)>=256:
            cap.append(True);return
        s=host_sample(origin)
        if not stop.is_set():samples.append(s)
        stop.wait(1.0)

def metrics(e):
    a=e["attempts"];n=len(a);ok=[x for x in a if x["status"]=="ok"];w=e["warmups"];wall=e["batchWallMs"]/1000
    first=[x["firstOutputMs"] for x in ok if x["firstOutputMs"] is not None];visible=[x["firstVisibleMs"] for x in ok if x["firstVisibleMs"] is not None];lat=[x["elapsedMs"] for x in ok]
    prompt=[x["promptTokens"] for x in ok if x["promptTokens"] is not None];completion=[x["completionTokens"] for x in ok if x["completionTokens"] is not None];reasoning=[x["reasoningTokens"] for x in ok if x["reasoningTokens"] is not None]
    ram=[x["ramUsedMiB"] for x in e["telemetry"]["samples"] if x["ramUsedMiB"] is not None];gpu=[x["gpuUsedMiB"] for x in e["telemetry"]["samples"] if x["gpuUsedMiB"] is not None]
    rank=lambda xs,p:sorted(xs)[math.ceil(p*len(xs))-1] if xs else None
    med=lambda xs:statistics.median(xs) if xs else None
    values=[(100*len(ok)/n,n),(100*sum(x["status"]=="ok" for x in w)/len(w) if w else None,len(w) or None),(sum(x["elapsedMs"] for x in a)/n/1000,n),
        (rank(first,.5),len(first) or None),(rank(first,.95),len(first) or None),(rank(visible,.5),len(visible) or None),(rank(lat,.95),len(lat) or None),
        (med(prompt),len(prompt) or None),(med(completion),len(completion) or None),(med(reasoning),len(reasoning) or None),
        (len(ok)/wall if wall>0 else None,n if wall>0 else None),
        (sum(completion)/wall if wall>0 and ok and len(completion)==len(ok) else None,len(ok) if wall>0 and ok and len(completion)==len(ok) else None),
        (max(ram) if ram else None,len(ram) or None),(max(map(sum,gpu)) if gpu else None,len(gpu) or None),(max(max(v) for v in gpu) if gpu else None,len(gpu) or None),(len(e["telemetry"]["samples"]),len(e["telemetry"]["samples"]) or None)]
    return [{"id":id,"unit":unit,"method":method,"value":math.floor(v*1000+.5)/1000 if v is not None else None,"sampleSize":n} for (id,unit,method),(v,n) in zip(SPEC["metrics"],values)]

def run(stack,model_id,api_model,base,prompt_repeat,max_tokens,requests,warmups,concurrency,timeout,include_usage,sample_host):
    url=endpoint_url(base)
    if not (1<=prompt_repeat<=1024 and 1<=max_tokens<=8192 and 1<=requests<=32 and 0<=warmups<=4 and 1<=concurrency<=min(8,requests) and 1<=timeout<=300):raise ValueError("Invalid bounded workload; see help")
    if not isinstance(stack,dict) or not isinstance(stack.get("components"),list) or not isinstance(stack.get("edges"),list):raise ValueError("Expected reviewed stack")
    stack=copy.deepcopy(stack)
    if sample_host and (stack.get("execution") not in ("fully-local","local-inference") or len(stack.get("hosts",[]))!=1):raise ValueError("Host sampling requires a single declared local inference host")
    models=[c for c in stack["components"] if isinstance(c,dict) and c.get("kind")=="model" and c.get("id")==model_id]
    if len(models)!=1 or not isinstance(models[0].get("config"),dict) or not api_model.strip() or len(api_model)>500:raise ValueError("Select one model component and endpoint model ID")
    if models[0]["config"].get("apiModel",api_model)!=api_model:raise ValueError("Endpoint model disagrees with stack")
    models[0]["config"]["apiModel"]=api_model
    adapter="harnessary-stream-adapter"
    if any(isinstance(c,dict) and c.get("id")==adapter for c in stack["components"]):raise ValueError("Reserved streaming adapter already exists")
    stack["components"].append({"id":adapter,"kind":"harness","name":"Harnessary streaming measurement client","version":SPEC["adapter"],"hostId":None,"config":{"stream":True}})
    stack["edges"].append({"from":adapter,"to":model_id,"relation":"invokes"})
    prompt=SPEC["passage"]*prompt_repeat+SPEC["instruction"]
    recorded=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00","Z")
    warm_origin=time.monotonic()
    warm=[request(url,api_model,prompt,i+1,warm_origin,max_tokens,timeout,include_usage) for i in range(warmups)]
    origin=time.monotonic();stop=threading.Event();samples=[];cap=[]
    monitor=None
    if sample_host:
        monitor=threading.Thread(target=sampler,args=(origin,stop,samples,cap),daemon=True);monitor.start()
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
            attempts=list(pool.map(lambda i:request(url,api_model,prompt,i+1,origin,max_tokens,timeout,include_usage),range(requests)))
        wall=ms(origin)
    finally:
        stop.set()
        if monitor:monitor.join(timeout=3)
    method="host-sampled-v1" if sample_host else "off"
    evidence={"format":SPEC["adapter"],"suiteSha256":DIGEST,"batchWallMs":wall,"warmups":warm,"attempts":attempts,"telemetry":{"method":method,"samples":[s for s in samples if s["elapsedMs"]<=wall],"truncated":bool(cap)}}
    constraints={"adapter":SPEC["adapter"],"suiteSha256":DIGEST,"promptRepeat":prompt_repeat,"maxTokens":max_tokens,"temperature":0,"requests":requests,"warmups":warmups,"concurrency":concurrency,"timeoutSeconds":timeout,"includeUsage":include_usage,"telemetry":method,"cacheState":"uncontrolled-repeated-prompt","retries":0}
    return {"schemaVersion":1,"recordedAt":recorded,"stack":stack,"benchmark":{"id":SPEC["id"],"version":SPEC["version"],"protocol":"model","taskSet":SPEC["taskSet"],"constraints":constraints},"metrics":metrics(evidence),"source":{"kind":"runner","reference":SPEC["adapter"]},"evidence":evidence}

def add_parser(subparsers):
    p=subparsers.add_parser("perf-run",help="Measure bounded streaming latency, request/token goodput and optional host memory")
    for field in ("stack","model-component","api-model","endpoint","output"):p.add_argument("--"+field,required=True)
    p.add_argument("--prompt-repeat",type=int,default=16,help="Public passage repeat count, 1–1024; actual token count is endpoint-reported")
    p.add_argument("--max-tokens",type=int,default=256)
    p.add_argument("--requests",type=int,default=8)
    p.add_argument("--warmups",type=int,default=1)
    p.add_argument("--concurrency",type=int,default=1)
    p.add_argument("--timeout",type=int,default=60)
    p.add_argument("--no-usage-request",action="store_true")
    p.add_argument("--sample-host",action="store_true",help="Confirm this runner is on actual single inference host; sample whole-system RAM and NVIDIA device VRAM")
def execute(args):
    dest=Path(args.output)
    if dest.exists():raise ValueError("Output file already exists")
    data=run(json.loads(Path(args.stack).read_text(encoding="utf-8")),args.model_component,args.api_model,args.endpoint,args.prompt_repeat,args.max_tokens,args.requests,args.warmups,args.concurrency,args.timeout,not args.no_usage_request,args.sample_host)
    content=json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False)+"\n"
    if len(content.encode())>256*1024:raise ValueError("Result exceeds upload limit")
    with dest.open("x",encoding="utf-8") as out:out.write(content)
    print("Saved "+str(dest)+". Generated content is not retained; review all manifest and timing evidence before publishing.")
