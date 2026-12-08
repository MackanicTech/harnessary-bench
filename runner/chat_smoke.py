"""Pinned public smoke tasks for a local OpenAI-compatible chat endpoint."""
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
from urllib.parse import urlsplit

SUITE = json.loads(registry_text("chat-smoke-v1.json"))
SUITE_DIGEST = hashlib.sha256(json.dumps(SUITE, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def endpoint_url(base):
    p = urlsplit(base)
    if any(ord(c) < 33 or ord(c) == 127 for c in base) or p.scheme not in ("http", "https") or p.hostname not in ("localhost", "127.0.0.1", "::1") or p.username or p.password or p.query or p.fragment or p.path.rstrip("/") != "/v1" or (p.port is not None and not 1 <= p.port <= 65535):
        raise ValueError("Use an explicit loopback base URL ending in /v1")
    return base.rstrip("/") + "/chat/completions"

def usage_token(value):
    return value if type(value) is int and 0 <= value <= 2147483647 else None

def attempt(opener, url, api_model, task, repeat, max_tokens, timeout):
    start = time.monotonic()
    status, answer, prompt_tokens, completion_tokens = "invalid-response", None, None, None
    payload = {"model": api_model, "messages": [{"role": "system", "content": SUITE["system"]}, {"role": "user", "content": task["prompt"]}], "temperature": 0, "max_tokens": max_tokens, "stream": False}
    headers = {"Content-Type": "application/json"}
    if os.environ.get("HARNESSARY_MODEL_API_KEY"):
        headers["Authorization"] = "Bearer " + os.environ["HARNESSARY_MODEL_API_KEY"]
    req = urllib.request.Request(url, json.dumps(payload).encode(), headers, method="POST")
    try:
        with opener.open(req, timeout=timeout) as response:
            raw = response.read(256 * 1024 + 1)
        if len(raw) > 256 * 1024:
            raise ValueError("Oversize response")
        data = json.loads(raw)
        content = data["choices"][0]["message"]["content"]
        if not isinstance(content, str) or "\x00" in content:
            raise ValueError("No text response")
        if len(content) > 512:
            status = "answer-too-long"
        else:
            content.encode("utf-8", errors="strict")
            usage = data.get("usage") or {}
            if not isinstance(usage, dict):
                usage = {}
            answer, status = content, "ok"
            prompt_tokens, completion_tokens = usage_token(usage.get("prompt_tokens")), usage_token(usage.get("completion_tokens"))
    except urllib.error.HTTPError as e:
        status = "http-error"
        e.close()
    except (TimeoutError, socket.timeout):
        status = "timeout"
    except urllib.error.URLError as e:
        status = "timeout" if isinstance(e.reason, (TimeoutError, socket.timeout)) else "network-error"
    except (OSError,http.client.HTTPException):
        status = "network-error"
    except (ValueError, KeyError, IndexError, TypeError, UnicodeError, RecursionError):
        status = "invalid-response"
    return {"taskId": task["id"], "repeat": repeat, "status": status, "elapsedMs": min(2147483647, max(0, round((time.monotonic()-start)*1000))), "answer": answer if status == "ok" else None, "promptTokens": prompt_tokens if status == "ok" else None, "completionTokens": completion_tokens if status == "ok" else None}

def derive_metrics(attempts):
    n = len(attempts)
    answers = {t["id"]: t["answer"] for t in SUITE["tasks"]}
    ok = [a for a in attempts if a["status"] == "ok"]
    correct = sum(a["answer"].strip(" \t\r\n") == answers[a["taskId"]] for a in ok)
    elapsed = sum(a["elapsedMs"] for a in attempts)
    complete = sum(a["completionTokens"] for a in attempts) if len(ok) == n and all(a["completionTokens"] is not None for a in attempts) else None
    def r(x): return math.floor(x*1000+0.5)/1000
    def m(id, value, unit, method, sample=n): return {"id":id,"value":value,"unit":unit,"method":method,"sampleSize":sample}
    return [m("task_success",r(100*correct/n),"%","exact ASCII-trimmed answer; all attempts including failures"),
            m("response_success",r(100*len(ok)/n),"%","valid response; all attempts"),
            m("mean_attempt_time",r(elapsed/n/1000),"s","client wall time; all attempts"),
            m("total_attempt_time",r(elapsed/1000),"s","sum of client wall times; sequential requests"),
            m("reported_completion_tokens",complete,"tokens","endpoint usage; null unless all attempts report usage",n if complete is not None else None),
            m("reported_end_to_end_token_rate",r(complete/(elapsed/1000)) if complete is not None and elapsed > 0 else None,"tokens/s","endpoint completion tokens / client wall time; not decode throughput",n if complete is not None and elapsed > 0 else None)]

def run(stack, model_component, api_model, base, repeats, max_tokens, timeout):
    url = endpoint_url(base)
    if not 1 <= repeats <= 5 or not 1 <= max_tokens <= 4096 or not 1 <= timeout <= 300:
        raise ValueError("repeats 1–5, max tokens 1–4096, timeout 1–300 seconds")
    if not isinstance(stack, dict) or not isinstance(stack.get("components"), list) or not isinstance(stack.get("edges"), list):
        raise ValueError("Expected a declared stack object with components and edges")
    stack = copy.deepcopy(stack)
    matches = [c for c in stack["components"] if isinstance(c,dict) and c.get("kind") == "model" and c.get("id") == model_component]
    if len(matches) != 1 or not isinstance(matches[0].get("config"),dict) or not api_model.strip() or len(api_model)>500:
        raise ValueError("Select one declared model component and the exact endpoint model ID")
    model = matches[0]
    if "apiModel" in model["config"] and model["config"]["apiModel"] != api_model:
        raise ValueError("Endpoint model ID disagrees with manifest")
    model["config"]["apiModel"] = api_model
    if any(c.get("id") == "harnessary-smoke-adapter" for c in stack["components"] if isinstance(c,dict)):
        raise ValueError("Reserved component ID harnessary-smoke-adapter already exists")
    stack["components"].append({"id":"harnessary-smoke-adapter","kind":"harness","name":"Harnessary direct chat adapter","version":"chat-smoke-v1","hostId":None,"config":{"stream":False}})
    stack["edges"].append({"from":"harnessary-smoke-adapter","to":model_component,"relation":"invokes"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    timestamp = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00","Z")
    attempts = [attempt(opener,url,api_model,t,r,max_tokens,timeout) for r in range(1,repeats+1) for t in SUITE["tasks"]]
    return {"schemaVersion":1,"recordedAt":timestamp,"stack":stack,
            "benchmark":{"id":SUITE["id"],"version":SUITE["version"],"protocol":"model","taskSet":SUITE["taskSet"],"constraints":{"repeats":repeats,"temperature":0,"maxTokens":max_tokens,"timeoutSeconds":timeout,"stream":False,"concurrency":1,"retries":0,"suiteSha256":SUITE_DIGEST,"adapter":"openai-chat-v1"}},
            "metrics":derive_metrics(attempts),"source":{"kind":"runner","reference":"harnessary-chat-smoke-v1"},
            "evidence":{"format":"chat-smoke-v1","suiteSha256":SUITE_DIGEST,"attempts":attempts}}

def add_parser(subparsers):
    p=subparsers.add_parser("run",help="Run the 12-task local chat pipeline smoke suite; never uploads")
    p.add_argument("--stack",required=True,help="Reviewed stack JSON object, not a run")
    p.add_argument("--model-component",required=True)
    p.add_argument("--api-model",required=True)
    p.add_argument("--endpoint",required=True,help="Loopback OpenAI-compatible /v1 base URL")
    p.add_argument("--repeats",type=int,default=1)
    p.add_argument("--max-tokens",type=int,default=128)
    p.add_argument("--timeout",type=int,default=60)
    p.add_argument("--output",required=True,help="New output file; existing files not overwritten")

def execute(args):
    stack=json.loads(Path(args.stack).read_text(encoding="utf-8"))
    dest=Path(args.output)
    if dest.exists():
        raise ValueError("Output file already exists")
    result=run(stack,args.model_component,args.api_model,args.endpoint,args.repeats,args.max_tokens,args.timeout)
    content=json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+"\n"
    if len(content.encode()) > 256*1024:
        raise ValueError("Result exceeds current upload limit")
    with dest.open("x",encoding="utf-8") as out:
        out.write(content)
    print("Saved "+str(dest)+". Review every answer and manifest field before submitting; no upload occurred.")
