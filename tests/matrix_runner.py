"""End-to-end matrix process orchestration with isolated local HTTP fixture."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from threading import Thread
ROOT=Path(__file__).resolve().parent.parent
class Handler(BaseHTTPRequestHandler):
    count=0
    def do_POST(self):
        req=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Handler.count+=1
        payload=json.dumps({"choices":[{"message":{"content":"43"}}],"usage":{"prompt_tokens":10,"completion_tokens":1}}).encode()
        self.send_response(200);self.send_header("Content-Length",str(len(payload)));self.end_headers();self.wfile.write(payload)
    def log_message(self,*args):pass
def main():
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler);Thread(target=server.serve_forever,daemon=True).start()
    try:
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);stack=json.loads((ROOT/"examples/stack-template.json").read_text())
            (root/"stack.json").write_text(json.dumps(stack))
            variant={"id":"a","stack":"stack.json","modelComponent":"model","apiModel":"fixture","endpoint":f"http://127.0.0.1:{server.server_port}/v1"}
            p={"schemaVersion":1,"cycles":1,"cellTimeoutSeconds":20,"variants":[variant,{**variant,"id":"b"}],"workloads":[{"id":"chat","kind":"chat","settings":{"timeout":5}}]}
            plan=root/"plan.json";plan.write_text(json.dumps(p));out=root/"out"
            cli=[sys.executable,str(ROOT/"runner/harnessary.py")]
            cmd=cli+["matrix-run","--plan",str(plan),"--output-dir",str(out),"--execute"]
            subprocess.run(cli+["matrix-plan","--plan",str(plan)],check=True,stdout=subprocess.DEVNULL)
            assert Handler.count==0
            subprocess.run(cmd,check=True,stdout=subprocess.DEVNULL)
            assert Handler.count==24
            subprocess.run(cmd+["--resume"],check=True,stdout=subprocess.DEVNULL)
            assert Handler.count==24
            info=json.loads(subprocess.check_output(cli+["matrix-status","--output-dir",str(out)]))
            assert len(info["cells"])==2 and all(c["state"]=="complete" for c in info["cells"])
            p["cycles"]=2;plan.write_text(json.dumps(p))
            assert subprocess.run(cmd+["--resume"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==1
            p["cycles"]=1;plan.write_text(json.dumps(p))
            result=next(out.glob("*/run.json"));result.write_text("{}")
            assert subprocess.run(cmd+["--resume"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==1
    finally:server.shutdown();server.server_close()
if __name__=="__main__":main()
