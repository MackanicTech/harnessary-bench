"""Import upstream llama-bench JSON into separate workload observations."""
import copy
import datetime
import hashlib
import json
import math
from pathlib import Path
from resource_paths import REGISTRY_DIR
import re
import statistics

SPEC=json.loads((REGISTRY_DIR / "llama-bench-v1.json").read_text(encoding="utf-8"))
CONFIG=set(SPEC["configKeys"])
MEASURE={"build_commit","model_filename","n_prompt","n_gen","n_depth","test_time","avg_ns","stddev_ns","avg_ts","stddev_ts","samples_ns","samples_ts"}
def whole(x,lo,hi):
    return type(x) is int and lo<=x<=hi

def hash_file(path):
    digest=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):
            digest.update(block)
    return digest.hexdigest()

def utc(value):
    if not isinstance(value,str) or not value.endswith("Z"):
        raise ValueError("Expected native UTC test_time")
    return datetime.datetime.fromisoformat(value.replace("Z","+00:00")).isoformat(timespec="milliseconds").replace("+00:00","Z")

def derive(e,c):
    n=len(e["samplesNs"])
    seconds=[v/1e9 for v in e["samplesNs"]]
    rates=[(c["promptTokens"]+c["generationTokens"])/s for s in seconds]
    r=lambda x:math.floor(x*1000+0.5)/1000
    name="native_combined_tokens_per_s" if c["promptTokens"] and c["generationTokens"] else "native_prefill_tokens_per_s" if c["promptTokens"] else "native_generation_tokens_per_s"
    def m(id,value,unit,method,sample=n):return {"id":id,"value":value,"unit":unit,"method":method,"sampleSize":sample}
    return [m(name,r(sum(rates)/n),"tokens/s","mean of per-repetition tokens / native elapsed time; excludes tokenization and sampling"),
            m("native_throughput_sample_sd",r(statistics.stdev(rates)) if n>1 else None,"tokens/s","sample standard deviation of per-repetition throughput",n if n>1 else None),
            m("native_median_elapsed",r(statistics.median(seconds)),"s","median native repetition elapsed time"),
            m("native_total_elapsed",r(sum(seconds)),"s","sum of native repetition elapsed times")]

def convert(report,stack,model_id,engine_id,model_sha,model_size):
    if not isinstance(stack,dict) or not isinstance(stack.get("components"),list) or not isinstance(stack.get("edges"),list):
        raise ValueError("Expected a reviewed stack object")
    if stack.get("execution") not in ("fully-local","local-inference","self-hosted-remote"):
        raise ValueError("Native benchmark needs a declared inference host, not an opaque API or hybrid stack")
    raw=report.read_bytes()
    if len(raw)>8*1024*1024:
        raise ValueError("Report exceeds 8 MiB")
    rows=json.loads(raw)
    if not isinstance(rows,list) or not 1<=len(rows)<=100:
        raise ValueError("Expected a nonempty llama-bench JSON array of at most 100 rows")
    report_sha=hashlib.sha256(raw).hexdigest()
    output=[]
    for i,row in enumerate(rows):
        if not isinstance(row,dict):
            raise ValueError("Invalid native row")
        unknown=set(row)-CONFIG-MEASURE
        if unknown:
            raise ValueError("Unsupported native fields (do not silently discard configuration): "+", ".join(sorted(unknown)))
        build=row.get("build_commit")
        if not isinstance(build,str) or not re.fullmatch(r"[a-f0-9]{7,40}",build):
            raise ValueError("Missing exact native build revision")
        settings={k:row[k] for k in sorted(CONFIG&set(row))}
        if any(not (v is None or type(v) is bool or (type(v) in (float,int) and math.isfinite(v)) or isinstance(v,str) and len(v)<=500) for v in settings.values()):
            raise ValueError("Unsupported native setting value")
        if not whole(row.get("model_size"),1,2**53-1) or not whole(model_size,1,2**53-1) or not whole(row.get("model_n_params"),1,2**53-1) or not whole(row.get("n_threads"),1,65536):
            raise ValueError("Native tensor size, selected file size, parameter and thread counts required")
        if row.get("embeddings",False):
            raise ValueError("Embedding workloads are not supported by this adapter")
        # RPC is outside this single native report / weight-file contract.
        if row.get("rpc_servers") not in (None,"","none"):
            raise ValueError("Distributed RPC native reports require a later adapter")
        pp,tg,depth=row.get("n_prompt"),row.get("n_gen"),row.get("n_depth",0)
        samples=row.get("samples_ns")
        if not all(whole(v,0,1048576) for v in (pp,tg,depth)) or pp+tg==0 or not isinstance(samples,list) or not 1<=len(samples)<=100 or any(not whole(v,1,86400000000000) for v in samples):
            raise ValueError("Invalid native workload or repetition samples")
        if "samples_ts" in row:
            ts=row["samples_ts"]
            if not isinstance(ts,list) or len(ts)!=len(samples) or any(type(a) not in (float,int) or not math.isfinite(a) or abs(a-(pp+tg)/(ns/1e9))>max(.02,abs(a)*.0001) for a,ns in zip(ts,samples)):
                raise ValueError("Native sample rates inconsistent with retained durations")
        test_time=utc(row.get("test_time"))
        s=copy.deepcopy(stack)
        model=[x for x in s["components"] if isinstance(x,dict) and x.get("id")==model_id and x.get("kind")=="model"]
        engine=[x for x in s["components"] if isinstance(x,dict) and x.get("id")==engine_id and x.get("kind")=="engine" and x.get("name")=="llama.cpp"]
        if len(model)!=1 or len(engine)!=1 or not isinstance(model[0].get("config"),dict) or not isinstance(engine[0].get("config"),dict):
            raise ValueError("Select exactly one declared model and llama.cpp engine")
        if not isinstance(engine[0].get("version"),str) or not engine[0]["version"].startswith(build):
            raise ValueError("Declared engine revision must agree with native build")
        if model[0]["config"].get("artifactSha256",model_sha)!=model_sha:
            raise ValueError("Model artifact disagrees with manifest")
        if not any(x.get("from")==model_id and x.get("to")==engine_id and x.get("relation")=="served-by" for x in s["edges"] if isinstance(x,dict)):
            raise ValueError("Declare model served-by engine edge")
        model[0]["config"]["artifactSha256"]=model_sha
        if model[0]["config"].get("artifactSizeBytes",model_size)!=model_size:
            raise ValueError("Model file size disagrees with manifest")
        model[0]["config"]["artifactSizeBytes"]=model_size
        engine[0]["config"]["llamaBench"]=settings
        c={"adapter":SPEC["adapter"],"promptTokens":pp,"generationTokens":tg,"contextDepth":depth,"repetitions":len(samples)}
        e={"format":SPEC["adapter"],"reportSha256":report_sha,"rowIndex":i,"modelSha256":model_sha,"modelFileBytes":model_size,"buildCommit":build,"testTime":test_time,"settings":settings,"samplesNs":samples}
        output.append({"schemaVersion":1,"recordedAt":test_time,"stack":s,"benchmark":{"id":"llama-bench","version":build,"protocol":"model","taskSet":"native-token-workload-v1","constraints":c},"metrics":derive(e,c),"source":{"kind":"runner","reference":SPEC["upstream"]},"evidence":e})
    return output

def add_parser(subparsers):
    p=subparsers.add_parser("llama-bench-import",help="Import locally executed upstream llama-bench -o json; never uploads")
    p.add_argument("--report",required=True)
    p.add_argument("--stack",required=True)
    p.add_argument("--model-file",required=True,help="Exact single GGUF file used for this report; its bytes are hashed locally")
    p.add_argument("--model-component",default="model")
    p.add_argument("--engine-component",default="engine")
    p.add_argument("--output-dir",required=True,help="New directory; one run JSON per native workload row")
    p.add_argument("--confirm-report-host",action="store_true",required=True,help="Confirm declared host, actual model file and report correspond")
def execute(args):
    dest=Path(args.output_dir)
    if dest.exists():
        raise ValueError("Output directory already exists")
    model=Path(args.model_file)
    size=model.stat().st_size
    digest=hash_file(model)
    runs=convert(Path(args.report),json.loads(Path(args.stack).read_text(encoding="utf-8")),args.model_component,args.engine_component,digest,size)
    payloads=[json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False)+"\n" for r in runs]
    if any(len(p.encode())>256*1024 for p in payloads):
        raise ValueError("A result exceeds the current upload limit")
    dest.mkdir()
    for i,payload in enumerate(payloads):
        (dest/("run-%03d.json"%i)).write_text(payload,encoding="utf-8")
    print("Saved %d separate native benchmark observations. Model paths omitted. Review before publishing; no upload occurred."%len(runs))
