"""Exact historical recovery preserves values and bytes without broadening ordinary writes."""
import io
import concurrent.futures
import threading
from pathlib import Path
import base64
import json
import os
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image
from app.main import app
from app import db,items

EXACT={"X-Foliorill-Archive-Values":"exact","X-Foliorill-Locale":"en"}
INCLUDE="?include=relationships,actions"
def key(n):return f"{n:032x}"
def archive_name(name):return base64.urlsafe_b64encode(name.encode("utf-8")).decode("ascii").rstrip("=")
def file_heads(heads,name):
    return {**heads,"X-Foliorill-Archive-Name":archive_name(name)} if heads.get("X-Foliorill-Archive-Values")=="exact" else heads
def image(fmt):
    buf=io.BytesIO();Image.new("RGB",(18,21),(45,96,123)).save(buf,format=fmt);return buf.getvalue()


class ArchiveValuePreservation(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        env=patch.dict(os.environ,FOLIORILL_DATA=temp.name,FOLIORILL_VERIFY_EMAIL="0",
                       FOLIORILL_PUBLIC_ORIGIN="",FOLIORILL_SECURE_COOKIES="0")
        env.start();self.addCleanup(env.stop)
        self.a=TestClient(app);self.a.__enter__();self.addCleanup(self.a.__exit__,None,None,None)
        self.b=TestClient(app);self.addCleanup(self.b.close)
        for c,n in [(self.a,"portable-owner"),(self.b,"portable-other")]:
            r=c.post("/api/auth/register",json={"name":"Archive test","email":n+"@example.test","password":"Synthetic portable archive 2027!"});self.assertEqual(r.status_code,201,r.text)
        self.assertTrue(self.a.get("/api/items").json()["capabilities"]["archive_value_preservation"])
        self.count=100

    def heads(self,item,identity=False,exact=False,n=None):
        self.count+=1
        return {**(EXACT if exact else {"X-Foliorill-Locale":"en"}),"If-Match":'"'+item["updated_at"]+'"',
                "Idempotency-Key":key(n if n is not None else self.count),**({"X-Foliorill-Response":"identity"} if identity else {})}

    def item(self):
        r=self.a.post("/api/items"+INCLUDE,json={"name":"Portable originals"});self.assertEqual(r.status_code,201,r.text);return r.json()["item"]

    def detail(self,iid):
        r=self.a.get("/api/items/"+iid+INCLUDE);self.assertEqual(r.status_code,200,r.text);return r.json()["item"]

    def test_exact_text_batches_history_and_unchanged_edits(self):
        fields={"name":"\ufeff","category":"Legacy\u2028category","brand":"\x85",
                "notes":"First\x85second\tthird\u2029last"}
        body={"import_id":key(1),"rows":[fields],"require_empty":True,"expected_ids":[]}
        r=self.a.post("/api/items/import",headers={"X-Foliorill-Locale":"en"},json=body)
        self.assertEqual(r.status_code,422,r.text);self.assertEqual(self.a.get("/api/items").json()["items"],[])
        r=self.a.post("/api/items/import",headers=EXACT,json=body);self.assertEqual(r.status_code,200,r.text);ack=r.json();iid=ack["ids"][0];path="/api/items/"+iid
        self.assertEqual(set(ack),{"ids","imported","revisions","replayed"});self.assertFalse(ack["replayed"])
        original=self.detail(iid)
        self.assertEqual({k:original[k] for k in fields},fields)
        self.assertEqual(original["updated_at"],ack["revisions"][0])
        self.assertEqual(self.a.post("/api/items/import",headers=EXACT,json={**body,"replay_only":True}).json(),{**ack,"replayed":True})
        altered={**body,"rows":[{**fields,"brand":"Not the same"}]}
        self.assertEqual(self.a.post("/api/items/import",headers=EXACT,json=altered).status_code,409)
        r=self.a.patch(path+INCLUDE,headers=self.heads(original),json={**fields,"model":"\ufeff\x85Cafe\u0301\x85"});self.assertEqual(r.status_code,200,r.text)
        current=r.json()["item"];self.assertEqual({k:current[k] for k in fields},fields);self.assertEqual(current["model"],"Café")
        self.assertEqual(self.a.patch(path,headers=self.heads(current),json={"model":"Internal\x85control"}).status_code,422)
        self.assertEqual(self.detail(iid),current)
        event={"date":"2026-12-01","kind":"Repair\u2028result","title":"\x85","notes":"First\u0085next\nnew\u2029line"}
        revision=current["updated_at"];h=self.heads(current,identity=True,exact=True,n=2)
        r=self.a.post(path+"/events"+INCLUDE,headers={k:v for k,v in h.items() if k!="X-Foliorill-Archive-Values"},json=event)
        self.assertEqual(r.status_code,422,r.text);self.assertEqual(self.detail(iid),current)
        r=self.a.post(path+"/events"+INCLUDE,headers=h,json=event);self.assertEqual(r.status_code,201,r.text);receipt=r.json();eid=receipt["entry_id"]
        self.assertEqual(set(receipt),{"accepted","item_id","entry_id","updated_at","replayed"})
        current=self.detail(iid);self.assertEqual(current["updated_at"],receipt["updated_at"])
        self.assertEqual({k:current["events"][0][k] for k in event},event)
        self.assertEqual(self.a.post(path+"/events",headers=h,json=event).json(),{**receipt,"replayed":True})
        r=self.a.patch(path+"/events/"+eid+INCLUDE,headers=self.heads(current),json={**event,"date":"2026-12-02"});self.assertEqual(r.status_code,200,r.text)
        current=r.json()["item"];self.assertEqual({k:current["events"][0][k] for k in event},{**event,"date":"2026-12-02"})
        self.assertEqual(self.a.post(path+"/events",headers=EXACT,json=event).status_code,422)
        malformed={**event,"title":"not\ud800valid"}
        headers={**self.heads(current,exact=True),"Content-Type":"application/json"}
        self.assertEqual(self.a.post(path+"/events",headers=headers,content=json.dumps(malformed,ensure_ascii=True)).status_code,422)
        self.assertEqual(self.detail(iid),current)
        self.assertEqual(self.b.get(path+INCLUDE).status_code,404)
        # Required historical whitespace-only values can never create fresh ordinary records.
        for raw in ("\ufeff","\x85"):
            r=self.a.post("/api/items",headers=self.heads(current),json={"name":raw});self.assertEqual(r.status_code,422,r.text)
        self.assertEqual(len(self.a.get("/api/items").json()["items"]),1)

    def test_original_admission_exact_restore_replay_and_invalid_no_writes(self):
        current=self.item();iid=current["id"];path="/api/items/"+iid
        for i,(fmt,ext,mime) in enumerate((("JPEG","jpg","image/jpeg"),("PNG","png","image/png"),("WEBP","webp","image/webp"))):
            plain=image(fmt);raw=plain+b"\0historical tail\xff\xd9\0"
            name="Repair\u2028scan\u2029page."+ext
            def upload(data,heads,filename=name,client=None):return (client or self.a).post(path+"/attachments"+INCLUDE,headers=file_heads(heads,filename),files={"file":(filename,data,mime)})
            heads=self.heads(current,identity=True,exact=True,n=10+i)
            noexact={k:v for k,v in heads.items() if k!="X-Foliorill-Archive-Values"}
            rejected=upload(raw,noexact);self.assertEqual(rejected.status_code,415,rejected.text);self.assertEqual(self.detail(iid),current)
            with closing(db.connection()) as c:self.assertEqual(c.execute("SELECT count(*) FROM item_receipt_uploads WHERE item_id=? AND upload_key=?",(iid,key(10+i))).fetchone()[0],0)
            r=upload(raw,heads);self.assertEqual(r.status_code,201,r.text);ack=r.json();aid=ack["entry_id"]
            old=current;current=self.detail(iid)
            self.assertEqual(current["updated_at"],ack["updated_at"]);self.assertEqual(self.a.get(path+"/attachments/"+aid).content,raw)
            self.assertEqual(next(x for x in current["attachments"] if x["id"]==aid)["name"],name)
            self.assertEqual(upload(raw,heads).json(),{**ack,"replayed":True})
            self.assertEqual(upload(raw,noexact).json(),{**ack,"replayed":True}) # confirmed, never a new invalid write
            self.assertEqual(upload(raw+b"other",heads).status_code,409)
            self.assertEqual(upload(raw,heads,client=self.b).status_code,404)
            self.assertEqual(upload(raw,EXACT).status_code,422)
            bad=plain[:-2];h=self.heads(current,identity=True,exact=True,n=20+i)
            self.assertEqual(upload(bad,h).status_code,415);self.assertEqual(self.detail(iid),current)
            with closing(db.connection()) as c:self.assertEqual(c.execute("SELECT count(*) FROM item_receipt_uploads WHERE item_id=? AND upload_key=?",(iid,key(20+i))).fetchone()[0],0)
            standard=upload(plain,self.heads(current),filename="Standard."+ext);self.assertEqual(standard.status_code,201,standard.text);current=standard.json()["item"]
            r=self.a.delete(path+"/attachments/"+aid+INCLUDE,headers=self.heads(current));self.assertEqual(r.status_code,200,r.text);current=r.json()["item"]
            self.assertEqual(upload(raw,heads).status_code,410)
        self.assertEqual(len(current["attachments"]),3)


    def test_exact_safe_historical_filename_and_fixed_unicode(self):
        current=self.item();iid=current["id"];path="/api/items/"+iid;raw=image("PNG")
        def upload(name,heads):
            # The HTTPX convenience encoder percent-escapes C0 bytes in filenames.
            # Send the actual multipart filename to exercise the admission boundary.
            boundary="portable-name-boundary"
            body=(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: image/png\r\n\r\n'.encode("utf-8")
                  +raw+f"\r\n--{boundary}--\r\n".encode("ascii"))
            return self.a.post(path+"/attachments"+INCLUDE,headers={**file_heads(heads,name),"Content-Type":"multipart/form-data; boundary="+boundary},content=body)
        for name in ("Repair-🫩.png","Repair\u2028scan\u2029page.png","a\u0301.png","\xa0.png"):
            r=upload(name,self.heads(current,exact=True));self.assertEqual(r.status_code,201,r.text);current=r.json()["item"]
            attachment=next(f for f in current["attachments"] if f["name"]==name)
            self.assertEqual(self.a.get(path+"/attachments/"+attachment["id"]).content,raw)
        for name in ("X\u202e.png","X\ue000.png","X\x01.png","X\u0378.png","../escape.png","CON.png","X\ufeff.png"):
            r=upload(name,self.heads(current,exact=True));self.assertEqual(r.status_code,422,r.text);self.assertEqual(r.json()["code"],"RESTORE_ARCHIVE_NAME_INVALID");self.assertEqual(self.detail(iid),current)
        for value,expected in (("Repair-🫩.png","Repair-🫩.png"),("a\u200d\u0301.png","á.png"),
                               ("a\u202e\ue000\x01\u0378b.png","ab.png")):
            r=upload(value,self.heads(current));self.assertEqual(r.status_code,201,r.text);current=r.json()["item"]
            self.assertIn(expected,[f["name"] for f in current["attachments"]])


    def test_archive_filename_transport_is_authoritative_and_canonical(self):
        current=self.item();iid=current["id"];path="/api/items/"+iid;raw=image("PNG")
        def upload(headers):return self.a.post(path+"/attachments"+INCLUDE,headers=headers,files={"file":("transport.webp",raw,"image/webp")})
        heads=self.heads(current,identity=True,exact=True)
        r=upload(heads);self.assertEqual(r.status_code,422);self.assertEqual(r.json()["code"],"RESTORE_ARCHIVE_NAME_REQUIRED")
        plain=self.heads(current)
        self.assertEqual(upload({**plain,"X-Foliorill-Archive-Name":archive_name("safe.png")}).status_code,422)
        self.assertEqual(upload({**EXACT,"X-Foliorill-Archive-Name":archive_name("safe.png")}).status_code,422)
        invalid=["a","YS5wbmc=","YS5wbmd","!"*20,"A"*268,
                 base64.urlsafe_b64encode(b"\xff.png").decode().rstrip("="),
                 archive_name("../unsafe.png"),archive_name("unsafe\u202e.png"),archive_name("unknown\u0378.png")]
        for value in invalid:
            r=upload({**heads,"X-Foliorill-Archive-Name":value})
            self.assertEqual(r.status_code,422,r.text);self.assertEqual(r.json()["code"],"RESTORE_ARCHIVE_NAME_INVALID")
            self.assertEqual(self.detail(iid),current)
        self.assertEqual(upload({**heads,"X-Foliorill-Archive-Name":archive_name("safe.pdf")}).status_code,415)
        self.assertEqual(self.detail(iid),current)
        original="a\u0301.png"
        encoded={**heads,"X-Foliorill-Archive-Name":archive_name(original)}
        r=upload(encoded);self.assertEqual(r.status_code,201,r.text);ack=r.json();current=self.detail(iid)
        self.assertEqual(current["attachments"][0]["name"],original)
        self.assertEqual(current["attachments"][0]["mime"],"image/png")
        self.assertEqual(self.a.get(path+"/attachments/"+ack["entry_id"]).content,raw)
        self.assertEqual(upload(encoded).json(),{**ack,"replayed":True})
        # A different safe transport filename does not change the reviewed archived intent.
        r=self.a.post(path+"/attachments",headers=encoded,files={"file":("á.png",raw,"image/png")})
        self.assertEqual(r.json(),{**ack,"replayed":True})
        self.assertEqual(upload({**heads,"X-Foliorill-Archive-Name":archive_name("different.png")}).status_code,409)

    def test_portable_normalization_retains_unknown_scalar_boundaries(self):
        from app.portable_values import exact_text_required
        raw="A\u0897\u0323";native="Ạ\u0897"
        r=self.a.post("/api/items"+INCLUDE,json={"name":raw,"notes":native});self.assertEqual(r.status_code,201,r.text);current=r.json()["item"]
        self.assertEqual((current["name"],current["notes"]),(raw,native))
        self.assertTrue(exact_text_required(raw));self.assertTrue(exact_text_required(native,True))
        path="/api/items/"+current["id"]
        e={"kind":"Repair","title":raw,"notes":native,"date":"2026-12-01"}
        r=self.a.post(path+"/events"+INCLUDE,json=e);self.assertEqual(r.status_code,201,r.text);current=r.json()["item"]
        self.assertEqual((current["events"][0]["title"],current["events"][0]["notes"]),(raw,native))
        r=self.a.post(path+"/actions"+INCLUDE,json={"title":raw,"due_on":"2027-01-01"},headers=self.heads(current));self.assertEqual(r.status_code,201,r.text);reply=r.json();current=reply["item"]
        self.assertEqual(current["actions"][0]["title"],raw)
        r=self.a.post(path+"/actions/"+reply["action_id"]+"/complete"+INCLUDE,json={"completed_on":"2026-12-02","result_event":e},headers=self.heads(current));self.assertEqual(r.status_code,200,r.text)
        result=r.json();event=next(x for x in result["item"]["events"] if x["id"]==result["result_event_id"])
        self.assertEqual((event["title"],event["notes"]),(raw,native))


    def test_original_validation_concurrency_is_bounded(self):
        started=threading.Event();release=threading.Event();lock=threading.Lock()
        active=0;max_active=0;calls=[]
        def probe(path,mime,exact):
            nonlocal active,max_active
            with lock:
                active+=1;max_active=max(max_active,active);calls.append((path,mime,exact))
                if active==2:started.set()
            try:self.assertTrue(release.wait(10))
            finally:
                with lock:active-=1
        with patch("app.items._validate_document",side_effect=probe):
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                futures=[pool.submit(items._verify_document,Path(str(n)),"image/png",bool(n%2)) for n in range(4)]
                try:
                    self.assertTrue(started.wait(10))
                    with lock:self.assertEqual((len(calls),active,max_active),(2,2,2))
                finally:release.set()
                for future in futures:future.result(timeout=10)
        self.assertEqual(len(calls),4);self.assertEqual(max_active,2)


if __name__=="__main__":unittest.main()
