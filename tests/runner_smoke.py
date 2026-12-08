"""Loopback HTTP fixture exercises the real adapter; no actual model, no public results."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

ROOT=Path(__file__).resolve().parent.parent
SUITE=json.loads((ROOT/"registry/chat-smoke-v1.json").read_text())
ANSWERS={t["prompt"]:t["answer"] for t in SUITE["tasks"]}
class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        assert self.path=="/v1/chat/completions"
        req=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert req["temperature"]==0 and req["stream"] is False and req["model"]=="fixture"
        prompt=req["messages"][1]["content"]
        if prompt==SUITE["tasks"][0]["prompt"]:
            self.send_error(503)
            return
        data=json.dumps({"choices":[{"message":{"content":ANSWERS[prompt]}}],"usage":{"prompt_tokens":8,"completion_tokens":2}}).encode()
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def log_message(self,*args): pass

def main():
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    thread=Thread(target=server.serve_forever,daemon=True)
    thread.start()
    try:
        with tempfile.TemporaryDirectory() as d:
            output=Path(d)/"test-run.json"
            subprocess.run([sys.executable,str(ROOT/"runner/harnessary.py"),"run","--stack",str(ROOT/"examples/stack-template.json"),"--model-component","model","--api-model","fixture","--endpoint",f"http://127.0.0.1:{server.server_port}/v1","--timeout","5","--output",str(output)],check=True)
            data=json.loads(output.read_text())
            assert len(data["evidence"]["attempts"])==12
            assert data["evidence"]["attempts"][0]["status"]=="http-error"
            assert data["metrics"][0]["value"]==91.667
            assert data["metrics"][4]["value"] is None
            target=os.environ.get("HARNESSARY_TEST_RESULT")
            if target:
                Path(target).write_text(json.dumps(data),encoding="utf-8")
    finally:
        server.shutdown()
        server.server_close()
if __name__=="__main__": main()
