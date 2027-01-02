"""Verify a disposable loopback Compose instance, including a real restart."""
import argparse
import hashlib
import http.cookiejar
import json
import os
from pathlib import Path
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

PDF=b"%PDF-1.4\n1 0 obj\n<< >>\nendobj\n%%EOF\n"


def ensure(ok, message):
    if not ok:
        raise RuntimeError(message)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


class LocalService:
    def __init__(self, origin):
        u=urllib.parse.urlsplit(origin)
        ensure(u.scheme=="http" and u.hostname=="127.0.0.1" and u.port and not u.path and
               not u.username and not u.password and not u.query and not u.fragment,
               "Container smoke accepts only a loopback HTTP address with an explicit port.")
        self.origin=origin
        self.opener=urllib.request.build_opener(NoRedirect(),urllib.request.ProxyHandler({}),
                                                urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self,path,method="GET",payload=None,ctype=None,status=200,raw=False):
        headers={"Origin":self.origin}
        if isinstance(payload,dict):
            payload=json.dumps(payload).encode()
            ctype="application/json"
        if ctype:
            headers["Content-Type"]=ctype
        req=urllib.request.Request(self.origin+path,data=payload,method=method,headers=headers)
        with self.opener.open(req,timeout=12) as response:
            ensure(response.status==status,f"Unexpected HTTP status: {response.status}")
            data=response.read()
        return data if raw else json.loads(data)

    def ready(self):
        deadline=time.monotonic()+75
        while time.monotonic()<deadline:
            try:
                if self.call("/api/health")=={"status":"ok"}:
                    return
            except (OSError,TimeoutError,ValueError):
                pass
            time.sleep(1)
        raise RuntimeError("Container did not pass its health check.")


def motion_asset(client):
    """Confirm a real installed server serves the exact pinned local module."""
    vendor = "/assets/vendor/motion-15.0.3"
    meta = client.call(vendor + ".json")
    content = client.call(vendor + ".js", raw=True)
    ensure(meta["version"] == "15.0.3" and meta["license"] == "MIT",
           "Browser motion dependency identity did not match.")
    ensure(len(content) == meta["bytes"] and hashlib.sha256(content).hexdigest() == meta["sha256"],
           "Installed browser motion module differs from its manifest.")


def installed_languages(client):
    """Exercise the generated homepage and the installed server's language resources."""
    visitor = LocalService(client.origin)
    for language, detail in (("en", "Sign in to your Foliorill account."),
                             ("zh-CN", "请登录物续笺账户。")):
        page = visitor.call("/?lang=" + language, raw=True).decode("utf-8")
        ensure(f'<html lang="{language}">' in page, "Installed homepage language did not match.")
        request = urllib.request.Request(visitor.origin + "/api/items",
                                         headers={"X-Foliorill-Locale": language})
        try:
            with visitor.opener.open(request, timeout=12):
                raise RuntimeError("Anonymous inventory unexpectedly returned a successful response.")
        except urllib.error.HTTPError as error:
            with error:
                ensure(error.code == 401 and error.headers.get("Content-Language") == language,
                       "Installed sign-in message did not use the requested language.")
                ensure(json.load(error) == {"detail": detail, "code": "SIGN_IN_REQUIRED"},
                       "Installed sign-in message did not match.")
    print("English and Chinese homepages and sign-in messages verified.")


def initial(client,state):
    installed_languages(client)
    motion_asset(client)
    ensure(not state.exists(),"Select a new state file.")
    email=f"container-smoke-{secrets.token_hex(8)}@example.test"
    password="Temporary smoke phrase "+secrets.token_hex(16)
    client.call("/api/auth/register","POST",{"email":email,"name":"Smoke account","password":password},status=201)
    original=client.call("/api/items","POST",{"name":"Sample purchase","model":"T1","price":"19.50"},status=201)["item"]
    root="/api/items/"+original["id"]
    boundary="foliorill-"+secrets.token_hex(12)
    file=(f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"sample.pdf\"\r\nContent-Type: application/pdf\r\n\r\n".encode()
          +PDF+f"\r\n--{boundary}--\r\n".encode())
    uploaded=client.call(root+"/attachments","POST",file,f"multipart/form-data; boundary={boundary}",201)["item"]
    doc=uploaded["attachments"][0]["id"]
    ensure(client.call(root+"/attachments/"+doc,raw=True)==PDF,"First download did not match the file.")
    values={"email":email,"password":password,"item":original["id"],"document":doc,"sha256":hashlib.sha256(PDF).hexdigest()}
    state.parent.mkdir(parents=True,exist_ok=True)
    with os.fdopen(os.open(state,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),"w") as stream:
        json.dump(values,stream)
    print("Created a synthetic account, purchase and private receipt.")


def verify(client,state,keep_state=False):
    installed_languages(client)
    motion_asset(client)
    values=json.loads(state.read_text())
    client.call("/api/auth/login","POST",{"email":values["email"],"password":values["password"]})
    path="/api/items/"+values["item"]
    item=client.call(path)["item"]
    ensure(item["name"]=="Sample purchase" and item["price"]=="19.50" and item["model"]=="T1","Persistent purchase did not match.")
    data=client.call(path+"/attachments/"+values["document"],raw=True)
    ensure(hashlib.sha256(data).hexdigest()==values["sha256"],"Persistent receipt bytes did not match.")
    if not keep_state:
        state.unlink()
    print("Account, purchase and receipt bytes match the seeded instance.")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step",choices=("initial","verify"))
    parser.add_argument("--origin",required=True)
    parser.add_argument("--state",type=Path,required=True)
    parser.add_argument("--keep-state",action="store_true",help="Keep the synthetic verification state for a subsequent recovery check.")
    args=parser.parse_args()
    ensure(os.environ.get("FOLIORILL_CONTAINER_SMOKE")=="1","Use this test only with a disposable instance.")
    client=LocalService(args.origin)
    client.ready()
    if args.step=="initial":
        initial(client,args.state)
    else:
        verify(client,args.state,args.keep_state)


if __name__=="__main__":
    main()
