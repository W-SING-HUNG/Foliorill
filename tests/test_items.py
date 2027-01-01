"""Item lifecycle and receipt storage contracts. Run: python -m unittest discover -s tests."""
import csv
import concurrent.futures
import io
import os
import tempfile
import unittest
import time
import threading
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

    def test_opt_in_recovery_receipts_remain_private_and_idempotent(self):
        item=self.new();path="/api/items/"+item["id"]
        self.assertTrue(self.client.get("/api/items").json()["capabilities"]["compact_restore_receipts"])
        event={"title":"检查镜头","kind":"检查","date":"2026-05-02","notes":"只在完整详情内的说明"}
        mode={"X-Foliorill-Response":"receipt"}
        event_key={"Idempotency-Key":"7"*32}
        headers={**mode,**event_key}
        self.assertEqual(self.guests.post(path+"/events",headers=headers,json=event).status_code,401)
        self.assertEqual(self.other.post(path+"/events",headers=headers,json=event).status_code,404)
        self.assertEqual(self.client.post(path+"/events",headers={**mode,"Idempotency-Key":"invalid"},json=event).status_code,422)
        # The same header without a valid replay key retains the default response.
        ordinary=self.client.post(path+"/events",headers=mode,json=event)
        self.assertEqual(ordinary.status_code,201);self.assertEqual(set(ordinary.json()),{"item"})
        receipt=self.client.post(path+"/events",headers=headers,json=event)
        self.assertEqual(receipt.status_code,201);self.assertLess(len(receipt.content),160)
        current=self.client.get(path).json()["item"]
        expected={"accepted":True,"item_id":item["id"],"updated_at":current["updated_at"],"replayed":False}
        self.assertEqual(receipt.json(),expected);self.assertEqual(len(current["events"]),2)
        self.assertEqual(self.client.post(path+"/events",headers=event_key,json=event).json(),{"item":current,"replayed":True})
        newer=self.client.patch(path,json={"model":"另一窗口校对"}).json()["item"]
        self.assertEqual(self.client.post(path+"/events",headers=headers,json=event).json(),{**expected,"updated_at":newer["updated_at"],"replayed":True})
        self.assertEqual(self.client.post(path+"/events",headers=headers,json={**event,"title":"其他记录"}).status_code,409)
        saved=next(e for e in newer["events"] if e["id"] not in {x["id"] for x in ordinary.json()["item"]["events"]})
        self.assertEqual(self.client.delete(path+"/events/"+saved["id"]).status_code,200)
        self.assertEqual(self.client.post(path+"/events",headers=headers,json=event).status_code,410)
        # Attachment receipts must also preserve exact bytes, conflict and tombstone behavior.
        photo=picture();files={"file":("原始凭证.png",photo,"image/png")}
        upload_key={"Idempotency-Key":"8"*32};heads={**mode,**upload_key}
        self.assertEqual(self.guests.post(path+"/attachments",headers=heads,files=files).status_code,401)
        self.assertEqual(self.other.post(path+"/attachments",headers=heads,files=files).status_code,404)
        self.assertEqual(self.client.post(path+"/attachments",headers={**mode,"Idempotency-Key":"invalid"},files=files).status_code,422)
        plain=self.client.post(path+"/attachments",headers=mode,files=files)
        self.assertEqual(plain.status_code,201);self.assertEqual(set(plain.json()),{"item"})
        compact=self.client.post(path+"/attachments",headers=heads,files=files)
        self.assertEqual(compact.status_code,201);self.assertLess(len(compact.content),160)
        detail=self.client.get(path).json()["item"]
        expected={"accepted":True,"item_id":item["id"],"updated_at":detail["updated_at"],"replayed":False}
        self.assertEqual(compact.json(),expected);self.assertEqual(len(detail["attachments"]),2)
        self.assertEqual(self.client.post(path+"/attachments",headers=upload_key,files=files).json(),{"item":detail,"replayed":True})
        self.assertEqual(self.client.post(path+"/attachments",headers=heads,files=files).json(),{**expected,"replayed":True})
        self.assertEqual(self.client.post(path+"/attachments",headers=heads,files={"file":("其他.png",photo,"image/png")}).status_code,409)
        for f in detail["attachments"]:
            self.assertEqual(self.client.get(path+"/attachments/"+f["id"]).content,photo)
        saved=next(f for f in detail["attachments"] if f["id"] not in {x["id"] for x in plain.json()["item"]["attachments"]})
        self.assertEqual(self.client.delete(path+"/attachments/"+saved["id"]).status_code,200)
        self.assertEqual(self.client.post(path+"/attachments",headers=heads,files=files).status_code,410)
        self.assertEqual(len(self.client.get(path).json()["item"]["attachments"]),1)

    def test_event_deletion_does_not_erase_a_newer_reviewed_record(self):
        source=self.new();path="/api/items/"+source["id"]
        draft={"title":"原检查","kind":"检查","date":"2026-01-02","notes":"原说明"}
        key={"Idempotency-Key":"e"*32}
        before=self.client.post(path+"/events",json=draft,headers=key).json()["item"]
        eid=before["events"][0]["id"];endpoint=path+"/events/"+eid
        old={"If-Match":'"'+before["updated_at"]+'"'}
        editor=TestClient(self.app);self.addCleanup(editor.close)
        email=self.client.get("/api/auth/me").json()["user"]["email"]
        self.assertEqual(editor.post("/api/auth/login",json={"email":email,"password":"Household-Warranty-42!"}).status_code,200)
        updated=editor.patch(endpoint,json={"title":"已复核的新记录","notes":"保存另一窗口的修改"},headers=old).json()["item"]
        current={"If-Match":'"'+updated["updated_at"]+'"'}
        self.assertEqual(self.other.delete(endpoint,headers=current).status_code,404)
        self.assertEqual(self.client.delete(endpoint,headers=old).status_code,412)
        self.assertEqual(self.client.get(path).json()["item"],updated)
        replay=self.client.post(path+"/events",json=draft,headers=key)
        self.assertEqual(replay.json(),{"item":updated,"replayed":True})
        removed=self.client.delete(endpoint,headers=current)
        self.assertEqual(removed.status_code,200)
        self.assertEqual(removed.json()["item"]["events"],[])
        self.assertEqual(self.client.post(path+"/events",json=draft,headers=key).status_code,410)
        self.assertEqual(self.client.delete(endpoint,headers=current).status_code,404)
        legacy=self.client.post(path+"/events",json=draft).json()["item"]["events"][0]["id"]
        self.assertEqual(self.client.delete(path+"/events/"+legacy).status_code,200)
        racing=self.client.post(path+"/events",json=draft).json()["item"]
        target=path+"/events/"+racing["events"][0]["id"]
        stamp={"If-Match":'"'+racing["updated_at"]+'"'}
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            edit=pool.submit(editor.patch,target,json={"title":"并发复核结果"},headers=stamp)
            delete=pool.submit(self.client.delete,target,headers=stamp)
            statuses=(edit.result().status_code,delete.result().status_code)
        self.assertIn(statuses,((200,412),(404,200)))
        end=self.client.get(path).json()["item"]["events"]
        self.assertEqual([x["title"] for x in end],["并发复核结果"] if statuses[0]==200 else [])

    def test_edit_event_keeps_identity_and_gates_all_writes(self):
        item=self.new()
        base=f"/api/items/{item['id']}"
        draft={"kind":"检查","title":"服务单","date":"2026-12-03","notes":"原记录说明"}
        request_key={"Idempotency-Key":"d"*32}
        created=self.client.post(base+"/events",json=draft,headers=request_key).json()["item"]
        original=created["events"][0]
        event=base+"/events/"+original["id"]
        token={"If-Match":'"'+created["updated_at"]+'"'}
        self.assertEqual(self.client.patch(event,json={"title":"未授权更新"}).status_code,428)
        self.assertEqual(self.other.patch(event,json={"title":"他人更新"},headers=token).status_code,404)
        other_item=self.new(name="另一台设备")
        wrong=f"/api/items/{other_item['id']}/events/{original['id']}"
        self.assertEqual(self.client.patch(wrong,json={"title":"错误设备"},headers={"If-Match":'"'+other_item["updated_at"]+'"'}).status_code,404)
        for body in ({"title":""},{"date":None},{"date":"2026-02-30"},{"id":"x"},{"notes":"\x00"}):
            with self.subTest(body=body):
                self.assertEqual(self.client.patch(event,json=body,headers=token).status_code,422)
        with closing(db.connection()) as connection:
            created_at=connection.execute("SELECT created_at FROM item_events WHERE id=?",(original["id"],)).fetchone()[0]
        changed=self.client.patch(event,json={"date":"2026-12-05","notes":"已核对维修编号"},headers=token)
        self.assertEqual(changed.status_code,200,changed.text)
        updated=changed.json()["item"]
        self.assertNotEqual(updated["updated_at"],created["updated_at"])
        self.assertEqual(updated["events"],[{**original,"date":"2026-12-05","notes":"已核对维修编号"}])
        self.assertEqual(self.client.patch(event,json={"title":"旧页面覆盖"},headers=token).status_code,412)
        current_token={"If-Match":'"'+updated["updated_at"]+'"'}
        unchanged=self.client.patch(event,json={"date":"2026-12-05"},headers=current_token).json()["item"]
        self.assertEqual(unchanged,updated)
        replay=self.client.post(base+"/events",json=draft,headers=request_key)
        self.assertEqual(replay.status_code,201)
        self.assertEqual(replay.json(),{"item":updated,"replayed":True})
        with closing(db.connection()) as connection:
            self.assertEqual(created_at,connection.execute("SELECT created_at FROM item_events WHERE id=?",(original["id"],)).fetchone()[0])
        removed=self.client.delete(event)
        self.assertEqual(removed.status_code,200)
        self.assertEqual(self.client.post(base+"/events",json=draft,headers=request_key).status_code,410)
        self.assertEqual(self.client.patch(event,json={"title":"不能复活"},headers=current_token).status_code,404)
        self.assertEqual(self.client.get(base).json()["item"]["events"],[])

    def test_private_serial_lookup(self):
        endpoint="/api/items/lookup-serial"
        a=self.new(serial="ABC-００１７")
        self.new(serial="ABC9917")
        c=self.new(serial="zz—0017")
        self.client.post(f"/api/items/{c['id']}/archive",json={"archived":True,"expected_updated_at":c["updated_at"]}).raise_for_status()
        self.other.post("/api/items",json={"name":"相同编号，另一个账户","serial":"abc0017"}).raise_for_status()
        def find(query):
            r=self.client.post(endpoint,json={"query":query})
            self.assertEqual(r.status_code,200,r.text)
            return r.json()["items"]
        exact=find("ａＢＣ 00-17")
        self.assertEqual([a["id"]],[r["id"] for r in exact])
        self.assertEqual(set(exact[0]),{"id","name","brand","model","merchant","purchased_on","archived_at"})
        suffix=find("００１７")
        self.assertEqual({a["id"],c["id"]},{r["id"] for r in suffix})
        self.assertEqual(len([r for r in suffix if r["archived_at"]]),1)
        self.assertEqual(find("017"),[])
        self.assertEqual(find("%0017"),[])
        self.assertEqual(self.guests.post(endpoint,json={"query":"0017"}).status_code,401)
        self.assertNotIn("serial",self.client.get("/api/items").json()["items"][0])
        for bad in ("","---","A"*181,123,None):
            self.assertEqual(self.client.post(endpoint,json={"query":bad}).status_code,422)

    def test_repeated_manual_creation_is_one_intent(self):
        key="3"*32; header={"Idempotency-Key":key}; body={"name":"同款无线耳机","serial":"000389"}
        def create(_):
            res=self.client.post("/api/items",json=body,headers=header)
            self.assertEqual(res.status_code,201,res.text)
            return res.json()
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            got=list(pool.map(create,range(3)))
        self.assertEqual(len({r["item"]["id"] for r in got}),1)
        self.assertEqual(sum(r["replayed"] for r in got),2)
        iid=got[0]["item"]["id"]
        self.assertEqual(self.client.post("/api/items",json={"name":"不同资料"},headers=header).status_code,409)
        self.assertEqual(self.client.post("/api/items",json=body,headers={"Idempotency-Key":"bad"}).status_code,422)
        self.client.patch("/api/items/"+iid,json={"model":"其他设备修改"})
        self.assertEqual(create(0)["item"]["model"],"其他设备修改")
        other=self.other.post("/api/items",json=body,headers=header).json()["item"]["id"]
        fresh=self.client.post("/api/items",json=body,headers={"Idempotency-Key":"4"*32}).json()["item"]["id"]
        imported=self.client.post("/api/items/import",json={"import_id":key,"rows":[body]}).json()["ids"][0]
        self.assertEqual(len({iid,other,fresh,imported}),4)
        self.assertEqual(self.client.delete("/api/items/"+iid).status_code,200)
        self.assertEqual(self.client.post("/api/items",json=body,headers=header).status_code,410)
        self.assertEqual(len(self.client.get("/api/items").json()["items"]),2)
        with closing(db.connection()) as conn:
            receipt=conn.execute("SELECT digest,result_json FROM item_import_batches WHERE owner_id=? AND batch_id=?",(self.a,"create:"+key)).fetchone()
            self.assertEqual(tuple(receipt),("","{}"))

    def test_service_entry_retry_across_concurrency_and_deletion(self):
        iid=self.new()["id"]; second=self.new()["id"]
        path="/api/items/"+iid+"/events"; key="7"*32; headers={"Idempotency-Key":key}
        body={"kind":"保养","title":"镜头清洁","date":"2026-12-30"}
        def send(_):
            r=self.client.post(path,json=body,headers=headers)
            self.assertEqual(r.status_code,201,r.text);return r.json()
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            got=list(pool.map(send,range(3)))
        self.assertEqual(sum(r["replayed"] for r in got),2)
        self.assertEqual({len(r["item"]["events"]) for r in got},{1})
        self.assertEqual(len({r["item"]["updated_at"] for r in got}),1)
        eid=got[0]["item"]["events"][0]["id"]
        self.assertEqual(self.client.post(path,json={**body,"notes":"另一次"},headers=headers).status_code,409)
        self.assertEqual(self.client.post(path,json=body,headers={"Idempotency-Key":"bad"}).status_code,422)
        self.assertEqual(self.other.post(path,json=body,headers=headers).status_code,404)
        self.assertEqual(self.client.post("/api/items/"+second+"/events",json=body,headers=headers).status_code,409)
        self.assertEqual(self.client.delete("/api/items/"+second+"/events/"+eid).status_code,404)
        self.assertTrue(send(0)["replayed"])
        other=self.other.post("/api/items",json={"name":"第二位的相机"}).json()["item"]["id"]
        self.assertEqual(self.other.post("/api/items/"+other+"/events",json=body,headers=headers).status_code,201)
        self.assertEqual(self.client.delete(path+"/"+eid).status_code,200)
        self.assertEqual(self.client.post(path,json=body,headers=headers).status_code,410)
        with closing(db.connection()) as conn:
            self.assertEqual(tuple(conn.execute("SELECT digest,result_json FROM item_import_batches WHERE owner_id=? AND batch_id=?",(self.a,"event:"+key)).fetchone()),("","{}"))
        fresh={"Idempotency-Key":"8"*32}
        self.assertEqual(self.client.post(path,json=body,headers=fresh).status_code,201)
        self.assertEqual(self.client.delete("/api/items/"+iid).status_code,200)
        self.assertEqual(self.client.post(path,json=body,headers=fresh).status_code,404)
        with closing(db.connection()) as conn:
            self.assertEqual(tuple(conn.execute("SELECT digest,result_json FROM item_import_batches WHERE owner_id=? AND batch_id=?",(self.a,"event:"+"8"*32)).fetchone()),("","{}"))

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
        self.assertEqual(self.client.get("/api/items").json(),{"items":[],"capabilities":{"archive_status":True,"restore_empty":True,"attachment_idempotency":True,"creation_idempotency":True,"event_idempotency":True,"pass_idempotency":True,"serial_lookup":True,"material_lookup":True,"compact_restore_receipts":True,"event_attachment_links":True,"restore_identity_receipts":True,"item_actions":True,"restore_action_identities":True,"archive_value_preservation":True}})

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

    def test_attachment_deletion_commits_even_if_disk_file_is_temporarily_busy(self):
        from app import main
        item=self.new();iid=item["id"]
        saved=self.upload(iid).json()["item"]["attachments"][0]
        aid=saved["id"];path,_=items.attachment_path(self.a,iid,aid)
        endpoint=f"/api/items/{iid}/attachments/{aid}"
        native_unlink=Path.unlink;busy=threading.Event();busy.set()
        def temporary_lock(p,*args,**kwargs):
            if p==path and busy.is_set():raise PermissionError("temporary file use")
            return native_unlink(p,*args,**kwargs)
        native_maintenance=main.maintain_original_cleanup
        async def faster_maintenance(stop):await native_maintenance(stop,.05)
        def queued():
            with closing(db.connection()) as c:
                return c.execute("SELECT count(*) FROM item_discard_queue WHERE id=?",(aid,)).fetchone()[0]
        with patch.object(main,"maintain_original_cleanup",faster_maintenance),patch.object(items,"_DISCARD_RETRY_SECONDS",1):
            with TestClient(main.app,raise_server_exceptions=False,cookies=self.client.cookies) as client:
                with patch.object(Path,"unlink",temporary_lock):
                    result=client.delete(endpoint)
                    self.assertEqual(client.get(endpoint).status_code,404)
                    self.assertEqual(client.get("/api/items/"+iid).json()["item"]["attachments"],[])
                    self.assertTrue(path.exists());self.assertEqual(queued(),1)
                    self.assertEqual(result.status_code,200,"Deletion was committed but HTTP reported failure.")
                    busy.clear()
                    deadline=time.monotonic()+4
                    while (path.exists() or queued()) and time.monotonic()<deadline:time.sleep(.05)
                    self.assertFalse(path.exists())
                    self.assertEqual(queued(),0)
                    self.assertEqual(client.get("/api/health").status_code,200)

    def test_item_and_account_cleanup_is_independent_of_a_busy_original(self):
        native_unlink=Path.unlink
        another=self.other.post("/api/items",json={"name":"另一账户的原件"}).json()["item"]
        other=self.upload(another["id"],client=self.other).json()["item"]["attachments"][0]["id"]
        other_path,_=items.attachment_path(self.b,another["id"],other)
        for account in (False,True):
            iid=self.new()["id"]
            self.upload(iid,filename="暂时占用.png").raise_for_status()
            response=self.upload(iid,filename="其他凭证.png")
            files={r["name"]:r["id"] for r in response.json()["item"]["attachments"]}
            blocked=files["暂时占用.png"];allowed=files["其他凭证.png"]
            blocked_path,_=items.attachment_path(self.a,iid,blocked)
            allowed_path,_=items.attachment_path(self.a,iid,allowed)
            # A rollback must not publish a deletion or reclamation request.
            with closing(db.connection()) as c:
                c.execute("BEGIN IMMEDIATE")
                c.execute("DELETE FROM item_attachments WHERE id=?",(blocked,))
                self.assertEqual(c.execute("SELECT count(*) FROM item_discard_queue WHERE id=?",(blocked,)).fetchone()[0],1)
                c.rollback()
                self.assertEqual(c.execute("SELECT count(*) FROM item_discard_queue").fetchone()[0],0)
            def temporary_lock(p,*args,**kwargs):
                if p==blocked_path:raise PermissionError("temporary file use")
                return native_unlink(p,*args,**kwargs)
            with TestClient(self.app,raise_server_exceptions=False,cookies=self.client.cookies) as client:
                with patch.object(Path,"unlink",temporary_lock):
                    if account:
                        r=client.request("DELETE","/api/auth/account",json={"password":"Household-Warranty-42!","confirm":True})
                        self.assertEqual(client.get("/api/auth/me").status_code,401)
                    else:
                        r=client.delete("/api/items/"+iid)
                        self.assertEqual(client.get("/api/items/"+iid).status_code,404)
                    self.assertEqual(r.status_code,200,r.text)
                    self.assertFalse(allowed_path.exists())
                    self.assertTrue(blocked_path.exists())
                    self.assertEqual(other_path.read_bytes(),picture())
                    with closing(db.connection()) as c:
                        queue=c.execute("SELECT id FROM item_discard_queue").fetchall()
                    self.assertEqual([x[0] for x in queue],[blocked])
                    # Restart/migration must tolerate an unresolved file lock.
                    items.init()
                    self.assertTrue(blocked_path.exists())
            # Concurrent cleanup passes are safe and do not depend on the deleted account.
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as workers:
                list(workers.map(lambda _:items.drain_deleted_attachments([blocked]),range(3)))
            self.assertFalse(blocked_path.exists())
            with closing(db.connection()) as c:self.assertEqual(c.execute("SELECT count(*) FROM item_discard_queue").fetchone()[0],0)
            self.assertEqual(other_path.read_bytes(),picture())

    def test_failed_cleanup_does_not_block_later_batches(self):
        iid=self.new()["id"]
        for n in range(3):self.upload(iid,filename=f"凭证{n}.png").raise_for_status()
        files=self.client.get("/api/items/"+iid).json()["item"]["attachments"]
        paths={r["id"]:items.attachment_path(self.a,iid,r["id"])[0] for r in files}
        blocked=min(paths);native_unlink=Path.unlink
        with closing(db.connection()) as c,c:
            c.execute("DELETE FROM items WHERE id=?",(iid,))
        def unavailable(p,*args,**kwargs):
            if p==paths[blocked]:raise PermissionError("temporary file use")
            return native_unlink(p,*args,**kwargs)
        with patch.object(items,"_DISCARD_BATCH",2),patch.object(Path,"unlink",unavailable):
            items.drain_deleted_attachments();items.drain_deleted_attachments()
            with closing(db.connection()) as c:
                remaining=c.execute("SELECT id FROM item_discard_queue").fetchall()
            self.assertEqual([r[0] for r in remaining],[blocked])
            self.assertTrue(paths[blocked].exists())
            self.assertTrue(all(not p.exists() for aid,p in paths.items() if aid!=blocked))
        items.drain_deleted_attachments([blocked])
        self.assertTrue(all(not p.exists() for p in paths.values()))

    def test_upgrade_reconciles_pre_queue_orphans_without_changing_live_original(self):
        iid=self.new()["id"]
        aid=self.upload(iid).json()["item"]["attachments"][0]["id"]
        path,_=items.attachment_path(self.a,iid,aid)
        orphan=path.with_name("a"*32+".bin");orphan.write_bytes(picture())
        with closing(db.connection()) as conn,conn:
            conn.execute("DROP TRIGGER item_queue_deleted_original")
            conn.execute("DROP TABLE item_discard_queue")
        native_unlink=Path.unlink
        def unavailable(p,*args,**kwargs):
            if p==orphan:raise PermissionError("temporary file use")
            return native_unlink(p,*args,**kwargs)
        with patch.object(Path,"unlink",unavailable):
            items.init();items.init()
            self.assertTrue(orphan.exists())
            with closing(db.connection()) as c:
                self.assertEqual([x["id"] for x in c.execute("SELECT id FROM item_discard_queue")],[orphan.stem])
        items.reconcile_files()
        self.assertFalse(orphan.exists());self.assertEqual(path.read_bytes(),picture())
        self.assertEqual(self.client.get(f"/api/items/{iid}/attachments/{aid}").content,picture())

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
