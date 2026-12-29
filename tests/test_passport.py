"""Business contract for an immutable, limited share and a private portable archive."""
import hashlib
import io
import os
import secrets
import tempfile
import unittest
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient
from app.main import app
class PassportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(); cls.old=os.environ.get("FOLIORILL_DATA");os.environ["FOLIORILL_DATA"]=cls.tmp.name
        cls.boot=TestClient(app);cls.boot.__enter__()
    @classmethod
    def tearDownClass(cls):
        cls.boot.__exit__(None,None,None)
        if cls.old is None:os.environ.pop("FOLIORILL_DATA",None)
        else:os.environ["FOLIORILL_DATA"]=cls.old
        cls.tmp.cleanup()
    def account(self):
        c=TestClient(app);r=c.post("/api/auth/register",json={"name":"旅行者","email":secrets.token_hex(6)+"@example.test","password":"Read the tidal map 39"});self.assertEqual(r.status_code,201,r.text);self.addCleanup(c.close);return c
    def test_snapshot_save_revoke_and_private_source(self):
        a,b=self.account(),self.account()
        create=a.post("/api/items",json={"name":"相机","brand":"蓝川","model":"D2","purchased_on":"2026-01-01","notes":"保留在原账号","serial":"OWN-1","price":"380.10"});self.assertEqual(create.status_code,201,create.text)
        original=create.json()["item"];p="/api/items/"+original["id"]
        full=a.post(p+"/passes",json={"fields":["brand","model"],"expires_days":7}).json()["pass"];key=full["url"].split("/")[-1];url="/api/public/"+key
        self.assertEqual(a.patch(p,json={"brand":"品牌更新"}).status_code,200)
        self.assertEqual(self.boot.get(url).json()["item"],{"name":"相机","brand":"蓝川","model":"D2"})
        self.assertEqual(self.boot.post(url+"/save").status_code,401)
        saved=b.post(url+"/save").json();self.assertTrue(saved["created"]);bid=saved["item_id"]
        self.assertEqual(b.post(url+"/save").json(),{"item_id":bid,"created":False})
        self.assertEqual(a.post(url+"/save").json(),{"item_id":original["id"],"created":False})
        saved_item=b.get("/api/items/"+bid).json()["item"]
        for field in ["serial","notes","price","purchased_on"]:self.assertFalse(saved_item[field])
        self.assertEqual(saved_item["brand"],"蓝川")
        self.assertEqual(a.delete(p+"/passes/"+full["id"]).status_code,204)
        self.assertEqual(b.get(url).status_code,404);self.assertEqual(b.post(url+"/save").status_code,404)
        self.assertEqual(b.get("/api/items/"+bid).status_code,200)
    def test_calendar_and_pack(self):
        a=self.account();item=a.post("/api/items",json={"name":"相机和配件"*18,"brand":"试用","return_until":"2099-04-12","warranty_until":"2099-06-12"}).json()["item"];p="/api/items/"+item["id"]
        ics=a.get("/api/calendar.ics").content
        for line in ics.split(b"\r\n"):self.assertLessEqual(len(line),75)
        self.assertEqual(ics.count(b"BEGIN:VEVENT"),2);self.assertIn(b"DTEND;VALUE=DATE:20990413",ics)
        doc=b"%PDF-1.4\n1 0 obj\n<< >>\nendobj\n%%EOF\n"
        self.assertEqual(a.post(p+"/attachments",files={"file":("资料.pdf",doc,"application/pdf")}).status_code,201)
        z=a.get(p+"/export.zip");self.assertEqual(z.status_code,200)
        with zipfile.ZipFile(io.BytesIO(z.content)) as bundle:
            self.assertIsNone(bundle.testzip());self.assertIsNotNone(bundle.getinfo("index.html"))
            docname=next(n for n in bundle.namelist() if n.startswith("files/"))
            self.assertEqual(bundle.read(docname),doc)
if __name__=="__main__": unittest.main()
