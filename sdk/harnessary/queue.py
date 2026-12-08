"""Private explicit-consent queue; server idempotency handles ambiguous network outcomes."""
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import uuid
from .client import config_dir,json_bytes,Client
from .artifacts import check_all
def stamp():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def atomic(path,data):
    path=Path(path);tmp=path.with_name(path.name+"."+uuid.uuid4().hex+".tmp")
    with os.fdopen(os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as f:
        f.write(json_bytes(data));f.flush();os.fsync(f.fileno())
    os.replace(tmp,path)
def root():
    p=config_dir()/"queue";p.mkdir(parents=True,mode=0o700,exist_ok=True)
    if p.is_symlink():raise ValueError("Queue directory cannot be a symlink")
    return p
def enqueue(rows,url):
    check_all(rows)
    path=root()/uuid.uuid4().hex;path.mkdir(mode=0o700)
    payload={"url":url,"consent":"publication-after-review","createdAt":stamp(),"runs":rows}
    atomic(path/"payload.json",payload)
    atomic(path/"state.json",{"payloadSha256":hashlib.sha256(json_bytes(payload)).hexdigest(),"receipts":[],"owner":None})
    return path.name
def entry(id):
    if not re.fullmatch(r"[a-f0-9]{32}",id):raise ValueError("Invalid queue ID")
    p=root()/id
    if p.is_symlink() or not p.is_dir():raise ValueError("Queue item not found")
    for n in ["payload.json","state.json"]:
        if (p/n).is_symlink():raise ValueError("Symlink queue file refused")
    payload=json.loads((p/"payload.json").read_text(encoding="utf-8"))
    state=json.loads((p/"state.json").read_text(encoding="utf-8"))
    if hashlib.sha256(json_bytes(payload)).hexdigest()!=state["payloadSha256"]:raise ValueError("Queued payload changed; create a new reviewed submission")
    check_all(payload["runs"])
    return p,payload,state
def list_entries():
    out=[]
    for p in sorted(root().iterdir()):
        if not re.fullmatch(r"[a-f0-9]{32}",p.name):continue
        _,x,s=entry(p.name)
        out.append({"id":p.name,"url":x["url"],"createdAt":x["createdAt"],"submitted":len(s["receipts"]),"total":len(x["runs"]),"owner":s["owner"]})
    return out
def sync_one(id,client):
    p,x,state=entry(id)
    if client.url!=x["url"]:raise ValueError("Queue item belongs to another origin")
    lock=p/".sync"
    try:fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    except FileExistsError:raise ValueError("Queue item is locked; check no process is active before removing a stale lock") from None
    try:
        os.close(fd)
        # Reload after acquiring exclusive lock.
        p,x,state=entry(id)
        who=client.account()["handle"]
        if state["owner"] is not None and state["owner"]!=who:raise ValueError("Queue item bound to a different contributor")
        state["owner"]=who;atomic(p/"state.json",state)
        runs=x["runs"];start=len(state["receipts"])
        if start>len(runs):raise ValueError("Invalid queue receipt state")
        # Preflight every remaining batch before any new write.
        for i in range(start,len(runs),10):
            results=client.validate(runs[i:i+10])["results"]
            if any(not v["valid"] for v in results):raise ValueError("Preflight failed: "+json.dumps([{"index":i+v["index"],"error":v.get("error")} for v in results if not v["valid"]]))
        for i in range(start,len(runs),10):
            batch=runs[i:i+10];received=client.submit(batch,publish=True)["submissions"]
            if len(received)!=len(batch):raise ValueError("Submission receipt count mismatch")
            state["receipts"].extend(received);atomic(p/"state.json",state)
        # Refresh all receipts, including review states, on explicit synchronization.
        state["receipts"]=[client.status(r["id"]) for r in state["receipts"]];atomic(p/"state.json",state)
        return {"queueId":id,"submissions":state["receipts"]}
    finally:lock.unlink()
