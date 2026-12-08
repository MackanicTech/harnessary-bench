"""Local deterministic fixture exercising choice parsing; no benchmark claims."""
import json
from pathlib import Path
import sys
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from threading import Thread
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/"runner"))
import arc_eval
class Handler(BaseHTTPRequestHandler):
    count=0
    def do_POST(self):
        req=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert req["temperature"]==0 and req["stream"] is False
        Handler.count+=1
        if Handler.count==3:self.send_error(503);return
        text=" A\n" if Handler.count==1 else "Answer: B"
        data=json.dumps({"choices":[{"message":{"content":text}}],"usage":{"prompt_tokens":20,"completion_tokens":1}}).encode()
        self.send_response(200);self.send_header("Content-Length",str(len(data)));self.end_headers();self.wfile.write(data)
    def log_message(self,*args):pass
def main():
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler);Thread(target=server.serve_forever,daemon=True).start()
    try:
        rows=[(str(i),"Private fixture question",["one","two","three","four"],"A") for i in range(3)]
        stack=json.loads((ROOT/"examples/stack-template.json").read_text())
        r=arc_eval.evaluate_rows(rows,stack,"model","fixture",f"http://127.0.0.1:{server.server_port}/v1","ARC-Easy",0,3,32,5)
        assert r["metrics"][0]["value"]==33.333 and r["metrics"][4]["value"] is None
        assert [a[0] for a in r["evidence"]["attempts"]]==["ok","invalid-answer","http-error"]
        assert "Private fixture question" not in json.dumps(r)
    finally:server.shutdown();server.server_close()
if __name__=="__main__":main()
