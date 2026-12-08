"""Bounded controlled model-harness-tool smoke evaluation; only an allowlisted pure lookup."""
import copy
import datetime
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
from resource_paths import registry_text
import socket
import time
import urllib.error
import urllib.request
from chat_smoke import NoRedirect, endpoint_url, usage_token

SUITE=json.loads(registry_text("tool-smoke-v1.json"))
DIGEST=hashlib.sha256(json.dumps(SUITE,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()

def request(opener,url,payload,timeout):
    headers={"Content-Type":"application/json"}
    if os.environ.get("HARNESSARY_MODEL_API_KEY"):
        headers["Authorization"]="Bearer "+os.environ["HARNESSARY_MODEL_API_KEY"]
    req=urllib.request.Request(url,json.dumps(payload).encode(),headers,method="POST")
    try:
        with opener.open(req,timeout=timeout) as response:
            raw=response.read(256*1024+1)
        if len(raw)>256*1024:
            return "invalid-response",None,{}
        data=json.loads(raw)
        message=data["choices"][0]["message"]
        if not isinstance(message,dict):
            return "invalid-response",None,{}
        usage=data.get("usage") or {}
        return "ok",message,usage if isinstance(usage,dict) else {}
    except urllib.error.HTTPError as e:
        e.close()
        return "http-error",None,{}
    except (TimeoutError,socket.timeout):
        return "timeout",None,{}
    except urllib.error.URLError as e:
        return ("timeout" if isinstance(e.reason,(TimeoutError,socket.timeout)) else "network-error"),None,{}
    except (OSError,http.client.HTTPException):
        return "network-error",None,{}
    except (ValueError,KeyError,IndexError,TypeError,UnicodeError,RecursionError):
        return "invalid-response",None,{}

def attempt(opener,url,model,task,repeat,max_tokens,timeout):
    start=time.monotonic()
    common={"model":model,"temperature":0,"max_tokens":max_tokens,"stream":False}
    messages=[{"role":"system","content":SUITE["system"]},{"role":"user","content":task["prompt"]}]
    status,msg,usage1=request(opener,url,{**common,"messages":messages,"tools":[SUITE["tool"]],"tool_choice":"required"},timeout)
    requests=1
    record_id=result=answer=prompt_tokens=completion_tokens=None
    if status=="ok":
        status="unexpected-tool-call"
        try:
            calls=msg["tool_calls"]
            if not isinstance(calls,list) or len(calls)!=1:
                raise ValueError("Exactly one call required")
            call=calls[0]
            if not isinstance(call,dict) or call.get("type")!="function" or call["function"]["name"]!="lookup_record":
                raise ValueError("Unknown tool")
            call_id=call["id"]
            if not isinstance(call_id,str) or not call_id or len(call_id)>128:
                raise ValueError("Invalid call ID")
            call_id.encode("utf-8",errors="strict")
            args=json.loads(call["function"]["arguments"])
            if not isinstance(args,dict) or set(args)!={"record_id"} or not isinstance(args["record_id"],str) or args["record_id"] not in SUITE["records"]:
                raise ValueError("Invalid lookup arguments")
            record_id=args["record_id"]
            result=SUITE["records"][record_id]
            # Normalize the exact allowed call; no arbitrary tool names, shell, network or filesystem access.
            normalized={"id":call_id,"type":"function","function":{"name":"lookup_record","arguments":json.dumps({"record_id":record_id},separators=(",",":"))}}
            messages += [{"role":"assistant","content":None,"tool_calls":[normalized]},{"role":"tool","tool_call_id":call_id,"content":result}]
        except (ValueError,KeyError,IndexError,TypeError,UnicodeError,RecursionError):
            record_id=result=None
        if record_id is not None:
            requests=2
            status,msg,usage2=request(opener,url,{**common,"messages":messages},timeout)
            if status=="ok":
                text=msg.get("content")
                if not isinstance(text,str) or "\x00" in text or msg.get("tool_calls"):
                    status="invalid-response"
                elif len(text)>512:
                    status="answer-too-long"
                else:
                    try:
                        text.encode("utf-8",errors="strict")
                        answer=text
                        def total(key):
                            a,b=usage_token(usage1.get(key)),usage_token(usage2.get(key))
                            return usage_token(a+b) if a is not None and b is not None else None
                        prompt_tokens,completion_tokens=total("prompt_tokens"),total("completion_tokens")
                    except UnicodeError:
                        status="invalid-response"
    return {"taskId":task["id"],"repeat":repeat,"status":status,"elapsedMs":min(2147483647,max(0,round((time.monotonic()-start)*1000))),"answer":answer if status=="ok" else None,"promptTokens":prompt_tokens if status=="ok" else None,"completionTokens":completion_tokens if status=="ok" else None,"requestCount":requests,"toolRecordId":record_id,"toolResult":result}

def metrics(attempts):
    n=len(attempts)
    expected={t["id"]:t["recordId"] for t in SUITE["tasks"]}
    ok=[a for a in attempts if a["status"]=="ok"]
    called=[a for a in attempts if a["toolRecordId"] is not None]
    correct=sum(a["toolRecordId"]==expected[a["taskId"]] and a["answer"].strip(" \t\r\n")==SUITE["records"][expected[a["taskId"]]] for a in ok)
    elapsed=sum(a["elapsedMs"] for a in attempts)
    tokens=sum(a["completionTokens"] for a in attempts) if len(ok)==n and all(a["completionTokens"] is not None for a in attempts) else None
    def r(x): return math.floor(x*1000+0.5)/1000
    def m(id,value,unit,method,sample=n): return {"id":id,"value":value,"unit":unit,"method":method,"sampleSize":sample}
    return [m("task_success",r(100*correct/n),"%","required record lookup and exact ASCII-trimmed answer; all attempts"),m("response_success",r(100*len(ok)/n),"%","valid final response; all attempts"),m("tool_execution_rate",r(100*len(called)/n),"%","one allowed lookup executed; all attempts"),m("mean_attempt_time",r(elapsed/n/1000),"s","client wall time including tool loop; all attempts"),m("total_attempt_time",r(elapsed/1000),"s","sum of client wall times; sequential attempts"),m("model_requests",sum(a["requestCount"] for a in attempts),"requests","sum of initiated model requests"),m("tool_calls",len(called),"calls","sum of executed allowlisted tool calls"),m("reported_completion_tokens",tokens,"tokens","endpoint usage; null unless every attempt completed with usage",n if tokens is not None else None)]

def run(stack,model_component,api_model,base,repeats,max_tokens,timeout):
    url=endpoint_url(base)
    if not 1<=repeats<=5 or not 1<=max_tokens<=4096 or not 1<=timeout<=300:
        raise ValueError("repeats 1–5, max tokens 1–4096, timeout 1–300 seconds")
    if not isinstance(stack,dict) or not isinstance(stack.get("components"),list) or not isinstance(stack.get("edges"),list):
        raise ValueError("Expected declared stack object")
    stack=copy.deepcopy(stack)
    matches=[c for c in stack["components"] if isinstance(c,dict) and c.get("kind")=="model" and c.get("id")==model_component]
    if len(matches)!=1 or not isinstance(matches[0].get("config"),dict) or not api_model.strip() or len(api_model)>500:
        raise ValueError("Select a declared model component and exact endpoint model ID")
    if "apiModel" in matches[0]["config"] and matches[0]["config"]["apiModel"]!=api_model:
        raise ValueError("Endpoint model ID disagrees with manifest")
    matches[0]["config"]["apiModel"]=api_model
    adapter_id="harnessary-tool-smoke-adapter"
    tool_id="harnessary-fixture-lookup"
    if any(c.get("id") in (adapter_id,tool_id) for c in stack["components"] if isinstance(c,dict)):
        raise ValueError("Reserved adapter or tool component ID already exists")
    stack["components"] += [{"id":adapter_id,"kind":"harness","name":"Harnessary bounded tool loop","version":"tool-smoke-v1","hostId":None,"config":{"maxRequestsPerTask":2}},{"id":tool_id,"kind":"tool","name":"Harnessary fixture lookup","version":"tool-smoke-v1","hostId":None,"config":{"suiteSha256":DIGEST}}]
    stack["edges"] += [{"from":adapter_id,"to":model_component,"relation":"invokes"},{"from":adapter_id,"to":tool_id,"relation":"uses"}]
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    timestamp=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00","Z")
    attempts=[attempt(opener,url,api_model,t,r,max_tokens,timeout) for r in range(1,repeats+1) for t in SUITE["tasks"]]
    return {"schemaVersion":1,"recordedAt":timestamp,"stack":stack,"benchmark":{"id":SUITE["id"],"version":SUITE["version"],"protocol":"controlled-stack","taskSet":SUITE["taskSet"],"constraints":{"repeats":repeats,"temperature":0,"maxTokens":max_tokens,"timeoutSeconds":timeout,"stream":False,"concurrency":1,"retries":0,"maxRequestsPerTask":2,"suiteSha256":DIGEST,"adapter":"openai-tool-loop-v1"}},"metrics":metrics(attempts),"source":{"kind":"runner","reference":"harnessary-tool-smoke-v1"},"evidence":{"format":"tool-smoke-v1","suiteSha256":DIGEST,"attempts":attempts}}

def add_parser(subparsers):
    p=subparsers.add_parser("tool-run",help="Run bounded six-task local model-harness-tool smoke; never uploads")
    p.add_argument("--stack",required=True)
    p.add_argument("--model-component",required=True)
    p.add_argument("--api-model",required=True)
    p.add_argument("--endpoint",required=True)
    p.add_argument("--repeats",type=int,default=1)
    p.add_argument("--max-tokens",type=int,default=128)
    p.add_argument("--timeout",type=int,default=60)
    p.add_argument("--output",required=True)

def execute(args):
    dest=Path(args.output)
    if dest.exists():
        raise ValueError("Output file already exists")
    stack=json.loads(Path(args.stack).read_text(encoding="utf-8"))
    result=run(stack,args.model_component,args.api_model,args.endpoint,args.repeats,args.max_tokens,args.timeout)
    content=json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+"\n"
    if len(content.encode())>256*1024:
        raise ValueError("Result exceeds current upload limit")
    with dest.open("x",encoding="utf-8") as out:
        out.write(content)
    print("Saved "+str(dest)+". Review every answer and manifest field before submitting; no upload occurred.")
