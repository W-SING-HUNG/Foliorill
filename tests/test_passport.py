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
    def test_retry_preserves_one_share_and_cannot_revive_revocation(self):
        from concurrent.futures import ThreadPoolExecutor
        from contextlib import closing
        from app import db
        a,b=self.account(),self.account()
        root=a.post("/api/items",json={"name":"试用相机","brand":"分享时品牌","model":"不公开型号","notes":"私人备注","serial":"隐私编号"}).json()["item"]
        path="/api/items/"+root["id"];url=path+"/passes"
        body={"fields":["brand"],"expires_days":1};headers={"Idempotency-Key":"7"*32}
        def make(_):
            res=a.post(url,json=body,headers=headers)
            self.assertEqual(res.status_code,201,res.text)
            return res.json()
        with ThreadPoolExecutor(max_workers=3) as pool: replies=list(pool.map(make,range(3)))
        original=replies[0]["pass"]
        self.assertTrue(all(x["pass"]==original for x in replies))
        self.assertEqual(sum(x["replayed"] for x in replies),2)
        self.assertEqual(a.get(url).json()["passes"],[original])
        self.assertEqual(b.post(url,json=body,headers=headers).status_code,404)
        self.assertEqual(a.post(url,json=body,headers={"Idempotency-Key":"bad"}).status_code,422)
        self.assertEqual(a.post(url,json={"fields":["model"],"expires_days":1},headers=headers).status_code,409)
        self.assertEqual(a.patch(path,json={"brand":"另外设备更新品牌"}).status_code,200)
        self.assertEqual(make(0)["pass"],original)
        public=original["url"].replace("/p/","/api/public/")
        self.assertEqual(self.boot.get(public).json()["item"],{"name":"试用相机","brand":"分享时品牌"})
        # A fresh intent with the same visible values is allowed.
        second=a.post(url,json=body,headers={"Idempotency-Key":"8"*32}).json()["pass"]
        self.assertNotEqual(second["url"],original["url"])
        self.assertEqual(a.delete(url+"/"+original["id"]).status_code,204)
        self.assertEqual(a.post(url,json=body,headers=headers).status_code,410)
        self.assertEqual(a.get(url).json()["passes"],[second])
        self.assertEqual(self.boot.get(public).status_code,404)
        with closing(db.connection()) as conn:
            conn.execute("UPDATE passports SET expires_at='2000-01-01T00:00:00+00:00' WHERE id=?",(second["id"],));conn.commit()
        self.assertEqual(a.post(url,json=body,headers={"Idempotency-Key":"8"*32}).status_code,410)
        self.assertEqual(a.get(url).json()["passes"],[])

    def test_reviewed_revision_guards_new_share_but_not_confirmed_retry(self):
        from contextlib import closing
        from app import db
        owner,other=self.account(),self.account()
        editor=TestClient(app);self.addCleanup(editor.close)
        email=owner.get("/api/auth/me").json()["user"]["email"]
        self.assertEqual(editor.post("/api/auth/login",json={"email":email,"password":"Read the tidal map 39"}).status_code,200)
        original=owner.post("/api/items",json={"name":"原名称","brand":"原品牌","serial":"私有编号","notes":"私人备注"}).json()["item"]
        path="/api/items/"+original["id"];url=path+"/passes";body={"fields":["brand"],"expires_days":7}
        key="a"*32;old={"If-Match":'"'+original["updated_at"]+'"',"Idempotency-Key":key}
        latest=editor.patch(path,json={"name":"更新名称","brand":"更新品牌"}).json()["item"]
        self.assertEqual(other.post(url,json=body,headers=old).status_code,404)
        self.assertEqual(owner.post(url,json=body,headers=old).status_code,412)
        self.assertEqual(owner.post(url,json=body,headers={"If-Match":old["If-Match"]}).status_code,412)
        self.assertEqual(owner.get(url).json()["passes"],[])
        with closing(db.connection()) as conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM item_import_batches WHERE batch_id=?",("pass:"+original["id"]+":"+key,)).fetchone())
        reviewed={**old,"If-Match":'"'+latest["updated_at"]+'"'}
        answer=owner.post(url,json=body,headers=reviewed)
        self.assertEqual(answer.status_code,201,answer.text)
        self.assertFalse(answer.json()["replayed"]);card=answer.json()["pass"]
        public=card["url"].replace("/p/","/api/public/")
        self.assertEqual(self.boot.get(public).json()["item"],{"name":"更新名称","brand":"更新品牌"})
        self.assertEqual(editor.patch(path,json={"name":"其后修改","brand":"其后品牌"}).status_code,200)
        retry=owner.post(url,json=body,headers=reviewed)
        self.assertEqual(retry.json(),{"pass":card,"replayed":True})
        self.assertEqual(self.boot.get(public).json()["item"],{"name":"更新名称","brand":"更新品牌"})
        self.assertEqual(owner.post(url,json={"fields":[],"expires_days":7},headers=reviewed).status_code,409)
        self.assertEqual(owner.delete(url+"/"+card["id"]).status_code,204)
        self.assertEqual(owner.post(url,json=body,headers=reviewed).status_code,410)
        self.assertEqual(self.boot.get(public).status_code,404)
        self.assertEqual(owner.get(url).json()["passes"],[])
        self.assertEqual(owner.post(url,json=body).status_code,201) # Older clients remain compatible.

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
    def test_original_and_dossier_reject_incomplete_storage_and_recover(self):
        from app.items import attachment_path
        owner=self.account()
        uid=owner.get("/api/auth/me").json()["user"]["id"]
        item=owner.post("/api/items",json={"name":"复印机"}).json()["item"]
        iid=item["id"]; path="/api/items/"+iid
        original=b"%PDF-1.4\n1 0 obj\n<< >>\nendobj\n%%EOF\n"
        detail=owner.post(path+"/attachments",files={"file":("票据.pdf",original,"application/pdf")}).json()["item"]
        file=detail["attachments"][0]
        selection={"purpose":"repair","description":"","request":"","fields":[],"event_ids":[],
                   "attachment_ids":[file["id"]],"expected_updated_at":detail["updated_at"]}
        target,_=attachment_path(uid,iid,file["id"]); url=path+"/attachments/"+file["id"]
        for bad in (original[:-5],original+b"extra",original.replace(b"obj",b"abj",1),None):
            if bad is None: target.unlink()
            else: target.write_bytes(bad)
            for route in (url,path+"/export.zip",path+"/service-kit.zip"):
                with self.subTest(route=route,bad=bad):
                    result=owner.post(route,json=selection) if route.endswith("/service-kit.zip") else owner.get(route)
                    self.assertEqual(result.status_code,410)
                    self.assertNotIn("content-disposition",result.headers)
        target.write_bytes(original)
        self.assertEqual(owner.get(url).content,original)
        archive=owner.get(path+"/export.zip")
        self.assertEqual(archive.headers["cache-control"],"private, no-store")
        with zipfile.ZipFile(io.BytesIO(archive.content)) as bundle:
            self.assertIsNone(bundle.testzip())
            self.assertEqual(bundle.read("files/01-票据.pdf"),original)
if __name__=="__main__": unittest.main()
