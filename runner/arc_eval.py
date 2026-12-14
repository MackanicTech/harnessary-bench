"""Pinned AI2 ARC test data, Harnessary direct-choice protocol (not ARC-AGI)."""
import copy
import datetime
import hashlib
import json
import math
from pathlib import Path
from resource_paths import registry_text
import re
import sys
import time
import urllib.request
from chat_smoke import endpoint_url, NoRedirect, usage_token
from tool_smoke import request

SPEC=json.loads(registry_text("arc-v1.json"))
LETTERS="ABCDEFGH"
STATUSES=("ok","invalid-answer","http-error","timeout","network-error","invalid-response")
def dataset(path,split):
    if split not in SPEC["splits"]:
        raise ValueError("Unknown ARC test configuration")
    info=SPEC["splits"][split]
    data=Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest()!=info["sha256"]:
        raise ValueError("Dataset bytes differ from pinned upstream test artifact")
    try:
        import pyarrow.parquet as pq
        import pyarrow as pa
    except ImportError:
        raise ValueError("Install pyarrow in the runner environment (see docs/arc-evaluation.md)") from None
    raw=pq.read_table(pa.BufferReader(data),columns=["id","question","choices","answerKey"]).to_pylist()
    if len(raw)!=info["count"]:
        raise ValueError("Unexpected dataset row count")
    rows=[];seen=set()
    for row in raw:
        id,q,c,k=row["id"],row["question"],row["choices"],row["answerKey"]
        if not isinstance(id,str) or id in seen or not isinstance(q,str) or not isinstance(c,dict):
            raise ValueError("Invalid or duplicate upstream row")
        labels,text=c["label"],c["text"]
        if not 2<=len(labels)<=len(LETTERS) or len(text)!=len(labels) or len(set(labels))!=len(labels) or k not in labels or not all(isinstance(t,str) for t in text):
            raise ValueError("Unsupported upstream choice format")
        seen.add(id)
        rows.append((id,q,text,LETTERS[labels.index(k)]))
    return rows
def ground_truth(rows):
    # Preserve only the answer index and choice count; do not redistribute question text.
    return {"answers":"".join(row[3] for row in rows),"choiceCounts":"".join(str(len(row[2])) for row in rows)}
def derive(attempts):
    n=len(attempts);ok=[a for a in attempts if a[0]=="ok"];correct=sum(a[2]==a[3] for a in ok)
    elapsed=sum(a[1] for a in attempts);known=all(a[0]=="ok" and a[5] is not None for a in attempts)
    tokens=sum(a[5] for a in attempts) if known else None
    def m(id,value,unit,method,sample=n):
        return {"id":id,"value":value,"unit":unit,"method":method,"sampleSize":sample}
    r=lambda x:math.floor(x*1000+0.5)/1000
    return [m("task_success",r(100*correct/n),"%","strict single-letter exact choice; all scheduled ARC rows"),
            m("response_success",r(100*len(ok)/n),"%","valid choice; all scheduled ARC rows"),
            m("mean_attempt_time",r(elapsed/n/1000),"s","client wall time; all scheduled ARC rows"),
            m("total_attempt_time",r(elapsed/1000),"s","sum of client wall times; sequential requests"),
            m("reported_completion_tokens",tokens,"tokens","endpoint usage; null unless all choices valid with usage",n if known else None)]
def evaluate_rows(rows,stack,model_id,api_model,base,split,offset,count,max_tokens,timeout,progress=False):
    url=endpoint_url(base)
    if not (type(offset) is int and type(count) is int and offset>=0 and count>=1 and offset+count<=len(rows) and 1<=max_tokens<=4096 and 1<=timeout<=300):
        raise ValueError("Invalid ARC selection or request budget")
    if not isinstance(stack,dict) or not isinstance(stack.get("components"),list) or not isinstance(stack.get("edges"),list):
        raise ValueError("Expected reviewed stack")
    stack=copy.deepcopy(stack)
    models=[c for c in stack["components"] if isinstance(c,dict) and c.get("kind")=="model" and c.get("id")==model_id]
    if len(models)!=1 or not isinstance(models[0].get("config"),dict) or not isinstance(api_model,str) or not api_model.strip() or len(api_model)>500:
        raise ValueError("Select one declared model component and endpoint model ID")
    if models[0]["config"].get("apiModel",api_model)!=api_model:
        raise ValueError("Endpoint model disagrees with stack")
    models[0]["config"]["apiModel"]=api_model
    adapter="harnessary-arc-choice-adapter"
    if any(isinstance(c,dict) and c.get("id")==adapter for c in stack["components"]):
        raise ValueError("Reserved ARC adapter already exists")
    stack["components"].append({"id":adapter,"kind":"harness","name":"Harnessary direct ARC choice client","version":SPEC["version"],"hostId":None,"config":{"stream":False,"tools":False}})
    stack["edges"].append({"from":adapter,"to":model_id,"relation":"invokes"})
    timestamp=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00","Z")
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    attempts=[]
    for i,(_,question,choices,target) in enumerate(rows[offset:offset+count]):
        prompt=question+"\n"+"\n".join(LETTERS[j]+". "+choice for j,choice in enumerate(choices))+"\nAnswer with one letter only."
        payload={"model":api_model,"messages":[{"role":"system","content":SPEC["system"]},{"role":"user","content":prompt}],"temperature":0,"max_tokens":max_tokens,"stream":False}
        start=time.monotonic()
        status,msg,usage=request(opener,url,payload,timeout)
        elapsed=min(2147483647,max(0,round((time.monotonic()-start)*1000)))
        choice=None
        if status=="ok":
            v=msg.get("content")
            if isinstance(v,str) and not msg.get("tool_calls") and v.strip(" \t\r\n") in LETTERS[:len(choices)] and len(v.strip(" \t\r\n"))==1:
                choice=v.strip(" \t\r\n")
            else:
                status="invalid-answer"
        # Never include prompts, arbitrary generated text, or explanations in public evidence.
        attempts.append([status,elapsed,choice,target,usage_token(usage.get("prompt_tokens")) if status=="ok" else None,usage_token(usage.get("completion_tokens")) if status=="ok" else None,len(choices)])
        if progress and ((i+1)%25==0 or i+1==count):
            print("ARC rows completed: %d/%d"%(i+1,count),file=sys.stderr)
    constraints={"adapter":SPEC["version"],"datasetRevision":SPEC["revision"],"datasetSha256":SPEC["splits"][split]["sha256"],"split":split,"selection":"contiguous-file-order","offset":offset,"count":count,"temperature":0,"maxTokens":max_tokens,"timeoutSeconds":timeout,"stream":False,"concurrency":1,"retries":0}
    return {"schemaVersion":1,"recordedAt":timestamp,"stack":stack,"benchmark":{"id":SPEC["id"],"version":SPEC["version"],"protocol":"model","taskSet":split+"-test","constraints":constraints},"metrics":derive(attempts),"source":{"kind":"runner","reference":SPEC["source"]},"evidence":{"format":"arc-choice-v1","attempts":attempts}}
def main():
    import argparse
    parser = argparse.ArgumentParser()
    add_parser(parser.add_subparsers(required=True))
    try:
        execute(parser.parse_args())
    except (ValueError, OSError, KeyError) as error:
        parser.error(str(error))


def add_parser(subparsers):
    p=subparsers.add_parser("arc-run",help="Run pinned upstream AI2 ARC data with Harnessary direct-choice protocol")
    for key in ("stack","model-component","api-model","endpoint","dataset","output"):p.add_argument("--"+key,required=True)
    p.add_argument("--split",choices=SPEC["splits"],required=True)
    p.add_argument("--offset",type=int,default=0)
    p.add_argument("--count",type=int,required=True,help="Explicit sample count; full test is 2376 easy / 1172 challenge")
    p.add_argument("--max-tokens",type=int,default=32)
    p.add_argument("--timeout",type=int,default=60)
def execute(args):
    dest=Path(args.output)
    if dest.exists():raise ValueError("Output already exists")
    rows=dataset(args.dataset,args.split)
    result=evaluate_rows(rows,json.loads(Path(args.stack).read_text(encoding="utf-8")),args.model_component,args.api_model,args.endpoint,args.split,args.offset,args.count,args.max_tokens,args.timeout,progress=True)
    payload=json.dumps(result,ensure_ascii=False,separators=(",",":"),allow_nan=False)+"\n"
    if len(payload.encode())>256*1024:raise ValueError("Evidence exceeds upload limit; select a smaller range")
    with dest.open("x",encoding="utf-8") as out:out.write(payload)
    print("Saved ARC result (declared subset or full test); review before submission.")
