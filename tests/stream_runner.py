"""Actual streaming HTTP parser against deterministic, isolated SSE fixtures."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from threading import Thread,Lock
ROOT=Path(__file__).resolve().parent.parent
class Handler(BaseHTTPRequestHandler):
    requests=0;lock=Lock()
    def do_POST(self):
        req=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert self.path=="/v1/chat/completions" and req["stream"] is True and req["stream_options"]=={"include_usage":True}
        with self.lock:
            Handler.requests+=1;i=Handler.requests
        self.send_response(200);self.send_header("Content-Type","text/event-stream");self.end_headers()
        def event(x):
            self.wfile.write(("data: "+json.dumps(x)+"\n\n").encode());self.wfile.flush()
        event({"choices":[{"index":0,"delta":{"role":"assistant"},"finish_reason":None}]})
        event({"choices":[{"index":0,"delta":{"reasoning_content":"private test text"},"finish_reason":None}]})
        event({"choices":[{"index":0,"delta":{"content":"visible test text"},"finish_reason":None}]})
        event({"choices":[{"index":0,"delta":{},"finish_reason":"length"}]})
        event({"choices":[],"usage":{"prompt_tokens":80,"completion_tokens":10,"completion_tokens_details":{"reasoning_tokens":4}}})
        if i!=3:
            self.wfile.write(b"data: [DONE]\n\n");self.wfile.flush()
    def log_message(self,*args):pass
def main():
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler);Thread(target=server.serve_forever,daemon=True).start()
    try:
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/"run.json"
            subprocess.run([sys.executable,str(ROOT/"runner/harnessary.py"),"perf-run","--stack",str(ROOT/"examples/stack-template.json"),"--model-component","model","--api-model","fixture","--endpoint",f"http://127.0.0.1:{server.server_port}/v1","--requests","4","--warmups","1","--concurrency","2","--timeout","5","--output",str(out)],check=True)
            data=json.loads(out.read_text());m={x["id"]:x["value"] for x in data["metrics"]}
            assert m["response_success"]==75 and m["warmup_success"]==100 and m["reported_reasoning_tokens_median"]==4
            assert sum(a["status"]=="incomplete-stream" for a in data["evidence"]["attempts"])==1
            assert "private test text" not in out.read_text() and "visible test text" not in out.read_text()
            target=os.environ.get("HARNESSARY_PERF_TEST_RESULT")
            if target:Path(target).write_text(json.dumps(data),encoding="utf-8")
    finally:
        server.shutdown();server.server_close()
if __name__=="__main__":main()
