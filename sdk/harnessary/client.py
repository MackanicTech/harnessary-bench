"""Standard-library HTTP SDK. No redirect following, credential logging or automatic publication."""
import hashlib
import json
import os
import re
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from pathlib import Path

DEFAULT_URL="https://harnessary.com"
MAX_RUN=256*1024
MAX_RESPONSE=32*1024*1024
class APIError(RuntimeError):
    def __init__(self,status,code,message,details=None):
        self.status=status;self.code=code;self.details=details
        super().__init__(f"{code} (HTTP {status}): {message}")
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
def config_dir():
    return Path(os.environ.get("HARNESSARY_HOME",str(Path.home()/".harnessary"))).expanduser()
def base_url(value):
    p=urlsplit(value)
    if not p.hostname or p.username or p.password or p.query or p.fragment or p.path not in ("","/"):
        raise ValueError("Use a base origin without path, credentials or query")
    if p.scheme!="https" and not (p.scheme=="http" and p.hostname in ("localhost","127.0.0.1","::1")):
        raise ValueError("HTTPS required except loopback HTTP")
    # Force port parsing and canonical host for credential keying.
    port=p.port
    host=p.hostname.lower()
    if ":" in host:host="["+host+"]"
    if port is not None and (p.scheme,port) not in (("https",443),("http",80)):host+=":"+str(port)
    return p.scheme+"://"+host
def origin(url=None):
    if url:return base_url(url)
    if os.environ.get("HARNESSARY_URL"):return base_url(os.environ["HARNESSARY_URL"])
    p=config_dir()/"settings.json"
    if p.exists():return base_url(json.loads(p.read_text(encoding="utf-8"))["url"])
    return DEFAULT_URL
def json_bytes(x):return json.dumps(x,ensure_ascii=False,separators=(",",":"),sort_keys=True,allow_nan=False).encode("utf-8")
def keyring_token(url):
    try:
        import keyring
        return keyring.get_password("Harnessary "+url,"contribution")
    except Exception:return None
def checked_runs(rows):
    if not isinstance(rows,list) or not 1<=len(rows)<=10:raise ValueError("Send 1–10 normalized runs per API batch")
    for r in rows:
        if not isinstance(r,dict) or r.get("schemaVersion")!=1 or not {"stack","benchmark","metrics","recordedAt","source"}<=set(r):raise ValueError("Expected normalized Harnessary run JSON")
        if len(json_bytes(r))>MAX_RUN:raise ValueError("Normalized run exceeds 256 KiB; use a supported smaller explicit selection")
    return rows
class Client:
    def __init__(self,url=None,token=None):
        self.url=origin(url)
        self.token=token if token is not None else os.environ.get("HARNESSARY_TOKEN") or os.environ.get("HARNESSARY_CONTRIBUTOR_TOKEN") or keyring_token(self.url)
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    def request(self,path,body=None,method=None,auth=True,*,artifact=None):
        if not path.startswith("/") or path.startswith("//") or "#" in path:raise ValueError("Invalid API path")
        headers={"Accept":"application/json","User-Agent":"Harnessary/0.2.0"}
        if auth:
            if not self.token or not re.fullmatch(r"h(?:sub|api)_[a-f0-9]{64}",self.token):raise ValueError("Run harnessary login or set HARNESSARY_TOKEN")
            headers["Authorization"]="Bearer "+self.token
        data=None if body is None else json_bytes(body)
        if data is not None:headers["Content-Type"]="application/json"
        if artifact is not None:
            if body is not None:raise ValueError("Choose JSON or artifact bytes")
            data=artifact;headers.update({"Content-Type":"application/octet-stream","X-Harnessary-Artifact-Consent":"private-review"})
        req=urllib.request.Request(self.url+"/api/v1"+path,data=data,headers=headers,method=method or ("POST" if body is not None else "GET"))
        try:
            with self.opener.open(req,timeout=45) as response:
                data=response.read(MAX_RESPONSE+1)
                if len(data)>MAX_RESPONSE:raise APIError(502,"response-too-large","API response exceeds limit")
                return json.loads(data)
        except urllib.error.HTTPError as e:
            try:
                data=json.loads(e.read(1024*1024))
                err=data.get("error",{})
                message=err.get("message","Request failed") if isinstance(err,dict) else "Request failed"
                code=err.get("code","http-error") if isinstance(err,dict) else "http-error"
            except (ValueError,AttributeError):data=None;message="Request failed";code="http-error"
            finally:e.close()
            raise APIError(e.code,code,message,data) from None
        except (urllib.error.URLError,TimeoutError,OSError) as e:
            raise APIError(0,"network-error","Could not reach configured Harnessary origin") from None
    def account(self):return self.request("/account")
    def validate(self,runs):return self.request("/validate",{"runs":checked_runs(runs)})
    def submit(self,runs,*,publish=False):
        if publish is not True:raise ValueError("Explicit publication-after-review consent required")
        return self.request("/submissions",{"runs":checked_runs(runs),"publishConsent":True})
    def status(self,submission_id=None):
        if submission_id and not re.fullmatch(r"[0-9a-f-]{36}",submission_id):raise ValueError("Invalid submission ID")
        return self.request("/submissions"+("/"+submission_id if submission_id else ""))
    def profile(self,name=None):
        return self.request("/profiles"+("/"+profile_name(name) if name else ""))
    def save_profile(self,name,stack):return self.request("/profiles/"+profile_name(name),{"stack":stack},method="PUT")
    def delete_profile(self,name):return self.request("/profiles/"+profile_name(name),method="DELETE")
    def list_artifacts(self,submission_id):
        return self.request(artifact_path(submission_id))
    def attach_artifact(self,submission_id,path,*,private_review=False):
        if private_review is not True:raise ValueError("Explicit private-review consent required")
        with Path(path).open("rb") as f:data=f.read(16*1024*1024+1)
        if not 1<=len(data)<=16*1024*1024:raise ValueError("Artifact must be 1 byte to 16 MiB")
        sha=hashlib.sha256(data).hexdigest()
        return self.request(artifact_path(submission_id,sha),method="PUT",artifact=data)
    def delete_artifact(self,submission_id,sha256):
        return self.request(artifact_path(submission_id,sha256),method="DELETE")
    def benchmarks(self):return self.request("/benchmarks",auth=False)
    def run(self,run_id):
        if not re.fullmatch(r"[a-f0-9]{64}",run_id):raise ValueError("Expected public run digest")
        return self.request("/runs/"+run_id,auth=False)
def profile_name(name):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}",name):raise ValueError("Invalid profile name")
    return name

def artifact_path(submission_id,sha256=None):
    if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",submission_id):raise ValueError("Expected submission UUID")
    if sha256 is not None and not re.fullmatch(r"[a-f0-9]{64}",sha256):raise ValueError("Expected artifact SHA-256")
    return "/submissions/"+submission_id+"/artifacts"+("/"+sha256 if sha256 is not None else "")
