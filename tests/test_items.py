"""Item lifecycle and receipt storage contracts. Run: python -m unittest discover -s tests."""
import csv
import concurrent.futures
import io
import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from app import auth, db, items


def picture(kind="PNG"):
    out=io.BytesIO()
    Image.new("RGB",(5,4),(20,75,35)).save(out,format=kind)
    return out.getvalue()


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.env=patch.dict(os.environ,{"FOLIORILL_DATA":self.temp.name,
                             "FOLIORILL_COOKIE_SECURE":"0","FOLIORILL_PUBLIC_ORIGIN":""})
        self.env.start()
        app=FastAPI(); app.include_router(auth.router); app.include_router(items.router)
        self.app=app
        db.init(); auth.init(); items.init()
        self.client=TestClient(app)
        self.other=TestClient(app)
        self.guests=TestClient(app)
        self.a=self.register(self.client,"a")
        self.b=self.register(self.other,"b")

    def tearDown(self):
        self.client.close(); self.other.close(); self.guests.close()
        self.env.stop(); self.temp.cleanup()

    def register(self,client,letter):
        r=client.post("/api/auth/register",json={"email":f"{letter}@example.org",
            "name":"购买者 "+letter,"password":"Household-Warranty-42!"})
        self.assertEqual(r.status_code,201,r.text)
        return r.json()["user"]["id"]

    def new(self, **changes):
        body={"name":"台灯","currency":"cny","purchased_on":"2026-02-02",
              "return_until":"2026-02-09","warranty_until":"2028-02-02",
              "serial":"PRIVATE-123","price":"129.90","notes":"订单仅自己可见"}
        body.update(changes)
        r=self.client.post("/api/items",json=body)
        self.assertEqual(r.status_code,201,r.text)
        return r.json()["item"]

    def upload(self,iid,filename="原始凭证.png",data=None,client=None):
        return (client or self.client).post(f"/api/items/{iid}/attachments",
            files={"file":(filename,picture() if data is None else data,"application/octet-stream")})

    def test_export_private_sheet(self):
        item=self.new(name="=one",brand="'Field",model='+型号,1',notes='带引号 "一"\n第二行',serial="000512",price="19.50")
        self.other.post("/api/items",json={"name":"仅乙方所有"})
        self.client.post(f"/api/items/{item['id']}/events",json={"title":"养护不导出","date":"2026-03-01"})
        url="/api/items/export.csv"
        self.assertEqual(self.guests.get(url).status_code,401)
        resp=self.client.get(url)
        self.assertEqual(resp.status_code,200)
        self.assertEqual(int(resp.headers["content-length"]),len(resp.content))
        self.assertIn("private, no-store",resp.headers["cache-control"])
        self.assertIn("foliorill-inventory.csv",resp.headers["content-disposition"])
        self.assertTrue(resp.content.startswith(b"\xef\xbb\xbf"))
        text=resp.content.decode("utf-8-sig")
        self.assertNotIn("仅乙方所有",text);self.assertNotIn("养护不导出",text)
        rows=list(csv.DictReader(io.StringIO(text,newline="")))
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["物品名称"],"'=one"); self.assertEqual(rows[0]["品牌"],"''Field")
        self.assertEqual(rows[0]["型号"],"'+型号,1");self.assertEqual(rows[0]["序列号"],"000512")
        self.assertEqual(rows[0]["备注"],item["notes"]);self.assertEqual(rows[0]["实付金额"],"19.50")
        self.assertEqual(rows[0]["清单格式"],"Foliorill CSV 1")

    def test_stale_edits_require_the_observed_version(self):
        item=self.new()
        path="/api/items/"+item["id"];h={"If-Match":'"'+item["updated_at"]+'"'}
        self.assertEqual(self.client.patch(path,json={"model":"新型号"},headers=h).status_code,200)
        stale=self.client.patch(path,json={"model":"旧表单改的型号"},headers=h)
        self.assertEqual(stale.status_code,412)
        current=self.client.get(path).json()["item"]
        self.assertEqual(current["model"],"新型号")
        resp=self.client.patch(path,json={"notes":"新备注"},headers={"If-Match":'"'+current["updated_at"]+'"'})
        self.assertEqual(resp.status_code,200); self.assertEqual(resp.json()["item"]["model"],"新型号")

    def test_long_unicode_document_title_keeps_suffix(self):
        item=self.new()
        resp=self.upload(item["id"],filename="家🌿庭凭证"*260+".PNG")
        self.assertEqual(resp.status_code,201,resp.text)
        info=resp.json()["item"]["attachments"][0]
        self.assertLessEqual(len(info["name"].encode()),200)
        self.assertTrue(info["name"].endswith(".png"))
        self.assertNotIn("\ufffd",info["name"])

    def test_full_lifecycle(self):
        item=self.new(); path="/api/items/"+item["id"]
        self.assertEqual(self.client.get(path).json()["item"],item)
        self.assertEqual(item["currency"],"CNY")
        self.assertEqual(item["price"],"129.90")
        self.assertEqual(self.client.get("/api/items").json()["items"][0]["id"],item["id"])
        for c,expected in ((self.other,404),(self.guests,401)):
            for method,args in (("get",{}),("patch",{"json":{"name":"台灯 B"}}),("delete",{})):
                self.assertEqual(getattr(c,method)(path,**args).status_code,expected)
        changed=self.client.patch(path,json={"notes":"新的订单编号","price":None}).json()["item"]
        self.assertEqual(changed["notes"],"新的订单编号"); self.assertIsNone(changed["price"])
        self.assertGreater(changed["updated_at"],item["updated_at"])
        r=self.client.post(path+"/events",json={"date":"2026-05-02","title":"更换灯泡","kind":"维护","notes":"保留了旧件"})
        self.assertEqual(r.status_code,201,r.text)
        event=r.json()["item"]["events"][0]
        self.assertEqual(self.client.delete(path+"/events/"+event["id"]).json()["item"]["events"],[])
        self.assertEqual(self.client.delete(path).status_code,200)
        self.assertEqual(self.client.get(path).status_code,404)
        self.assertEqual(self.client.get("/api/items").json(),{"items":[],"capabilities":{"archive_status":True,"restore_empty":True,"attachment_idempotency":True}})

    def test_dates_prices_and_partial_validation(self):
        for patch_values in [
           {"purchased_on":"2026-02-30"},{"return_until":"2026-01-01"},{"price":-4},
           {"price":"1e10"},{"name":""},{"currency":"QQQ"},{"id":"unexpected"},{"brand":"x"*121},
           {"name":"hidden\x00char"},{"purchased_on":"2024-02-29","warranty_until":"2024-02-28"}
        ]:
            with self.subTest(patch_values=patch_values):
                body={"name":"床头灯","purchased_on":"2026-02-01",**patch_values}
                self.assertEqual(self.client.post("/api/items",json=body).status_code,422)
        item=self.new()
        self.assertEqual(self.client.patch("/api/items/"+item["id"],json={"purchased_on":"2027-01-01"}).status_code,422)
        self.assertEqual(self.client.post("/api/items/"+item["id"]+"/events",json={"date":"","title":"a"}).status_code,422)

    def test_original_download_ownership_and_cleanup(self):
        item=self.new(); iid=item["id"]; base="/api/items/"+iid+"/attachments"
        payload=picture()
        r=self.upload(iid,"../original.png",payload)
        self.assertEqual(r.status_code,201,r.text)
        a=r.json()["item"]["attachments"][0]; aid=a["id"]
        self.assertEqual(a,{"id":aid,"name":"original.png","mime":"image/png","size":len(payload)})
        path,meta=items.attachment_path(self.a,iid,aid)
        self.assertEqual(path.read_bytes(),payload)
        download=self.client.get(base+"/"+aid)
        self.assertEqual(download.content,payload)
        self.assertIn("attachment",download.headers["content-disposition"])
        for c,status in ((self.other,404),(self.guests,401)):
            self.assertEqual(c.get(base+"/"+aid).status_code,status)
            self.assertEqual(c.delete(base+"/"+aid).status_code,status)
            self.assertEqual(self.upload(iid,client=c).status_code,status)
        self.assertEqual(self.client.delete(base+"/"+aid).json()["item"]["attachments"],[])
        self.assertFalse(path.exists())
        self.assertEqual(self.client.get(base+"/"+aid).status_code,404)

    def test_delete_inventory_and_account_reconcile(self):
        for delete_user in (False, True):
            item=self.new(); iid=item["id"]
            aid=self.upload(iid).json()["item"]["attachments"][0]["id"]
            path,_=items.attachment_path(self.a,iid,aid)
            if delete_user:
                with closing(db.connection()) as conn,conn:
                    conn.execute("DELETE FROM users WHERE id=?",(self.a,))
                items.reconcile_files(); items.reconcile_files()
            else:
                self.assertEqual(self.client.delete("/api/items/"+iid).status_code,200)
            self.assertFalse(path.exists())

    def test_receipt_types_limits_and_atomicity(self):
        iid=self.new()["id"]
        for fn,data in [("page.html",b"<html>"),("receipt.jpg",b"not image"),
                        ("lie.webp",picture()),("empty.pdf",b""),("broken.pdf",b"%PDF-1.7\n")]:
            with self.subTest(fn=fn):
                self.assertIn(self.upload(iid,fn,data).status_code,[415,422])
        with patch.object(items,"MAX_FILE_BYTES",20):
            self.assertEqual(self.upload(iid).status_code,413)
        with patch.object(items,"MAX_ACCOUNT_BYTES",20):
            self.assertEqual(self.upload(iid).status_code,409)
        self.assertFalse(any((Path(self.temp.name)/"item-files").iterdir()))
        self.assertEqual(self.upload(iid,"扫描件.jpeg",picture("JPEG")).status_code,201)
        self.assertEqual(self.upload(iid,"附件.webp",picture("WEBP")).status_code,201)
        with patch.object(items,"MAX_DOCUMENTS",2):
            self.assertEqual(self.upload(iid).status_code,409)
        self.assertEqual(len(self.client.get("/api/items/"+iid).json()["item"]["attachments"]),2)

    def test_batch_import_atomic_and_idempotent(self):
        path="/api/items/import"; k="aa"*16
        a={"name":"咖啡杯","purchased_on":"2026-01-02","price":"79.90"}
        b={"name":"耳机"}
        resp=self.client.post(path,json={"import_id":k,"rows":[a,{"name":"","price":-4}]})
        self.assertEqual(resp.status_code,422)
        self.assertIn("第 2 条",resp.json()["detail"])
        self.assertEqual(self.client.get("/api/items").json()["items"],[])
        good={"import_id":k,"rows":[a,b]}
        first=self.client.post(path,json=good).json();again=self.client.post(path,json=good).json()
        self.assertEqual(first["imported"],2);self.assertFalse(first["replayed"])
        self.assertEqual(first["ids"],again["ids"]);self.assertTrue(again["replayed"])
        self.assertEqual(self.client.post(path,json={"import_id":k,"rows":[b]}).status_code,409)
        self.assertEqual(len(self.client.get("/api/items").json()["items"]),2)
        self.assertEqual(self.other.post(path,json=good).status_code,200)
        with patch.object(items,"MAX_ITEMS",3):
            self.assertEqual(self.client.post(path,json={"import_id":"bb"*16,"rows":[a,b]}).status_code,409)
        self.assertEqual(len(self.client.get("/api/items").json()["items"]),2)

    def test_retryable_receipt_is_scoped_and_only_consumes_one_slot(self):
        first=self.new()["id"]; second=self.new()["id"]
        key="a"*32; data=b"%PDF-1.4\nfirst\n%%EOF\n"; jar=dict(self.client.cookies)
        def send(client,iid,body=data,name="receipt.pdf",ident=key):
            return client.post(f"/api/items/{iid}/attachments",files={"file":(name,body,"application/pdf")},
                               headers={"Idempotency-Key":ident})
        def request(_):
            with TestClient(self.app,cookies=jar) as c:
                return send(c,first)
        with patch.object(items,"MAX_DOCUMENTS",1),concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            responses=list(pool.map(request,range(5)))
            self.assertEqual([r.status_code for r in responses],[201]*5)
            self.assertEqual(sum(bool(r.json().get("replayed")) for r in responses),4)
            stamps={r.json()["item"]["updated_at"] for r in responses};self.assertEqual(len(stamps),1)
            record=responses[0].json()["item"]["attachments"][0]
            self.assertEqual([r.json()["item"]["attachments"] for r in responses],[[record]]*5)
            self.assertEqual(send(self.client,first,body=data.replace(b"first",b"other")).status_code,409)
            self.assertEqual(send(self.client,first,name="other.pdf").status_code,409)
            self.assertEqual(send(self.client,first,ident="bad").status_code,422)
            self.assertEqual(send(self.client,first,ident="b"*32).status_code,409)
            self.assertEqual(send(self.other,first).status_code,404)
            self.assertEqual(send(self.client,second).status_code,201)
        self.assertEqual(self.client.get(f"/api/items/{first}/attachments/"+record["id"]).content,data)
        self.assertEqual(len(list((Path(self.temp.name)/"item-files").glob("*.bin"))),2)
        self.assertEqual(self.client.delete(f"/api/items/{first}/attachments/"+record["id"]).status_code,200)
        self.assertEqual(send(self.client,first).status_code,410)
        with closing(db.connection()) as c:
            marker=c.execute("SELECT attachment_id,upload_digest,expires_at-unixepoch() FROM item_receipt_uploads WHERE item_id=? AND upload_key=?",(first,key)).fetchone()
            self.assertEqual(tuple(marker)[:2],(None,None));self.assertTrue(86390<marker[2]<=86400)
        self.assertEqual(len(self.client.get(f"/api/items/{first}").json()["item"]["attachments"]),0)
        self.assertEqual(send(self.client,first,ident="c"*32).status_code,201)
        self.assertEqual(self.client.delete(f"/api/items/{first}").status_code,200)
        with closing(db.connection()) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM item_receipt_uploads WHERE item_id=?",(first,)).fetchone()[0],0)

    def test_legacy_attachment_survives_upload_migration_and_legacy_insert(self):
        iid=self.new()["id"]; saved=self.upload(iid).json()["item"]["attachments"][0]
        # Recreate the previous attachment schema with a private original, then upgrade twice.
        with closing(db.connection()) as c, c:
            c.execute("DROP TRIGGER item_remember_removed_upload")
            c.execute("DROP TABLE item_receipt_uploads")
        items.init();items.init()
        self.assertEqual(self.client.get(f"/api/items/{iid}/attachments/"+saved["id"]).content,picture())
        with closing(db.connection()) as c, c:
            self.assertIsNone(c.execute("SELECT upload_key FROM item_receipt_uploads WHERE attachment_id=?",(saved["id"],)).fetchone())
        # The previous release supplied this same column list and continues to work.
        second=self.upload(iid).json()["item"]["attachments"];self.assertEqual(len(second),2)
        self.assertEqual(self.client.get(f"/api/items/{iid}/attachments/"+saved["id"]).content,picture())

    def test_concurrent_quota_is_enforced(self):
        iid=self.new()["id"]; jar=dict(self.client.cookies)
        def worker(_):
            with TestClient(self.app,cookies=jar) as c:
                return self.upload(iid,client=c).status_code
        with patch.object(items,"MAX_DOCUMENTS",1):
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
                results=list(ex.map(worker,range(4)))
        self.assertEqual(sorted(results),[201,409,409,409])
        self.assertEqual(len(list((Path(self.temp.name)/"item-files").glob("*.bin"))),1)


if __name__=="__main__": unittest.main()
