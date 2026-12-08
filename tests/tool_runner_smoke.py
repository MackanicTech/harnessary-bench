"""Deterministic isolated HTTP fixture; no actual model or publishable results."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from threading import Thread

ROOT=Path(__file__).resolve().parent.parent
SUITE=json.loads((ROOT/"registry/tool-smoke-v1.json").read_text())
TASKS={t["prompt"]:t for t in SUITE["tasks"]}
class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        req=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert self.path=="/v1/chat/completions"
        assert req["model"]=="fixture" and req["temperature"]==0 and req["stream"] is False
        messages=req["messages"]
        task=TASKS[messages[1]["content"]]
        if len(messages)==2:
            assert req["tool_choice"]=="required" and req["tools"]==[SUITE["tool"]]
            if task["recordId"]=="bravo":
                self.send_error(503)
                return
            rid="foxtrot" if task["recordId"]=="alpha" else task["recordId"]
            message={"content":None,"tool_calls":[{"id":"call-1","type":"function","function":{"name":"lookup_record","arguments":json.dumps({"record_id":rid})}}]}
        else:
            assert len(messages)==4 and "tools" not in req and messages[3]["role"]=="tool" and messages[3]["tool_call_id"]=="call-1"
            if task["recordId"]=="charlie":
                message={"content":None}
            else:
                message={"content":messages[3]["content"]}
        body=json.dumps({"choices":[{"message":message}],"usage":{"prompt_tokens":8,"completion_tokens":2}}).encode()
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self,*args): pass
def main():
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    Thread(target=server.serve_forever,daemon=True).start()
    try:
        with tempfile.TemporaryDirectory() as d:
            output=Path(d)/"tool-run.json"
            subprocess.run([sys.executable,str(ROOT/"runner/harnessary.py"),"tool-run","--stack",str(ROOT/"examples/stack-template.json"),"--model-component","model","--api-model","fixture","--endpoint",f"http://127.0.0.1:{server.server_port}/v1","--timeout","5","--output",str(output)],check=True)
            data=json.loads(output.read_text())
            assert data["metrics"][0]["value"]==50
            assert data["metrics"][5]["value"]==11
            assert data["metrics"][6]["value"]==5
            assert data["metrics"][7]["value"] is None
            assert data["evidence"]["attempts"][0]["toolRecordId"]=="foxtrot"
            assert data["evidence"]["attempts"][1]["status"]=="http-error"
            assert data["evidence"]["attempts"][2]["status"]=="invalid-response"
            target=os.environ.get("HARNESSARY_TOOL_TEST_RESULT")
            if target: Path(target).write_text(json.dumps(data),encoding="utf-8")
    finally:
        server.shutdown()
        server.server_close()
if __name__=="__main__": main()
