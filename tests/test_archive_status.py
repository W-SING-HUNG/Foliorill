"""Reversible lifecycle archive and migration, independent of the visible filters."""
import csv
import io
import os
from pathlib import Path
from contextlib import closing
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from app import db, items
from app.main import app


class ArchiveStatus(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env=patch.dict(os.environ,FOLIORILL_DATA=self.temp.name,FOLIORILL_PUBLIC_ORIGIN="https://archive.example.test",FOLIORILL_VERIFY_EMAIL="0",FOLIORILL_SECURE_COOKIES="0",FOLIORILL_CALENDAR_SUBSCRIPTIONS="1")
        self.env.start();self.addCleanup(self.env.stop)
        self.a=TestClient(app,base_url="https://archive.example.test");self.a.__enter__();self.addCleanup(self.a.__exit__,None,None,None)
        self.b=TestClient(app,base_url="https://archive.example.test");self.addCleanup(self.b.close)
        self.guest=TestClient(app,base_url="https://archive.example.test");self.addCleanup(self.guest.close)
        for client,name in [(self.a,"first"),(self.b,"other")]:
            r=client.post("/api/auth/register",json={"email":name+"@example.test","name":name,"password":"Long-mountain-rain-2035!"})
            self.assertEqual(r.status_code,201,r.text)
        self.owner=self.a.get("/api/auth/me").json()["user"]["id"]
        self.item=self.a.post("/api/items",json={"name":"旧相机","warranty_until":"2099-01-01","serial":"keep-private","notes":"完整资料"}).json()["item"]
        self.route="/api/items/"+self.item["id"]
        self.pdf=b"%PDF-1.4\n% original\n%%EOF\n"
        self.item=self.a.post(self.route+"/attachments",files={"file":("原始凭证.pdf",self.pdf,"application/pdf")}).json()["item"]
        self.item=self.a.post(self.route+"/events",json={"title":"清洁检查","date":"2026-01-01"}).json()["item"]
        self.share=self.a.post(self.route+"/passes",json={"fields":["warranty_until"]}).json()["pass"]
        self.feed=urlsplit(self.a.post("/api/calendar/subscription",json={"tz_offset":480}).json()["url"]).path

    def state(self,client,archive,version=None):
        return client.post(self.route+"/archive",json={"archived":archive,"expected_updated_at":version or self.item["updated_at"]})

    def test_lifecycle_does_not_destroy_records_or_share(self):
        old=self.item.copy()
        self.assertIsNone(old["archived_at"])
        self.assertIn("旧相机",self.guest.get(self.feed).text)
        response=self.state(self.a,True);self.assertEqual(response.status_code,200,response.text)
        self.item=response.json()["item"];stamp=self.item["archived_at"]
        self.assertRegex(stamp,r"^\d{4}-\d{2}-\d{2}T\d\d:\d\d:\d\d\.\d{3}Z$")
        self.assertNotEqual(self.item["updated_at"],old["updated_at"])
        self.assertNotIn("旧相机",self.a.get("/api/calendar.ics").text)
        self.assertNotIn("旧相机",self.guest.get(self.feed).text)
        self.assertEqual(self.item["events"],old["events"])
        self.assertEqual(self.item["attachments"],old["attachments"])
        self.assertEqual(self.a.get(self.route+"/attachments/"+old["attachments"][0]["id"]).content,self.pdf)
        self.assertEqual(self.a.get("/api/items").json()["items"][0]["archived_at"],stamp)
        self.assertTrue(self.a.get("/api/items").json()["capabilities"]["archive_status"])
        self.assertEqual(self.state(self.a,True).json()["item"]["updated_at"],self.item["updated_at"])
        public="/api/public/"+self.share["url"].split("/")[-1]
        self.assertNotIn("archived_at",self.guest.get(public).json()["item"])
        saved=self.b.post(public+"/save",json={}).json()["item_id"]
        self.assertIsNone(self.b.get("/api/items/"+saved).json()["item"]["archived_at"])
        csvrow=list(csv.DictReader(io.StringIO(self.a.get("/api/items/export.csv").content.decode("utf-8-sig"))))[0]
        self.assertEqual(csvrow["归档时间"],stamp)
        with zipfile.ZipFile(io.BytesIO(self.a.get(self.route+"/export.zip").content)) as z:
            import json
            self.assertEqual(json.loads(z.read("inventory.json"))["item"]["archived_at"],stamp)
            self.assertEqual(z.read("files/01-原始凭证.pdf"),self.pdf)
        self.assertEqual(self.state(self.a,False,old["updated_at"]).status_code,409)
        restored=self.state(self.a,False).json()["item"];self.assertIsNone(restored["archived_at"])
        self.assertIn("旧相机",self.guest.get(self.feed).text)
        self.assertNotEqual(restored["updated_at"],self.item["updated_at"])

    def test_scope_and_import_validation(self):
        self.assertEqual(self.state(self.guest,True).status_code,401)
        self.assertEqual(self.state(self.b,True).status_code,404)
        bound=self.b.post(self.route+"/archive",headers={"X-Foliorill-Account-ID":self.owner},json={"archived":True,"expected_updated_at":self.item["updated_at"]})
        self.assertEqual(bound.status_code,409);self.assertEqual(bound.json()["code"],"ACCOUNT_CHANGED")
        self.assertEqual(self.state(self.a,1).status_code,422)
        self.assertEqual(self.a.patch(self.route,json={"archived_at":None}).status_code,422)
        for stamp in ["2026-02-30T00:00:00.000Z","2026-12-28","2026-12-28T00:00:00.000+08:00","2026-12-28T24:00:00.000Z",123]:
            self.assertEqual(self.a.post("/api/items",json={"name":"无效","archived_at":stamp}).status_code,422)
        stamp="2026-08-02T17:33:44.019Z"
        historical=self.a.post("/api/items",json={"name":"归档品","archived_at":stamp}).json()["item"]
        self.assertEqual(historical["archived_at"],stamp)
        imported=self.a.post("/api/items/import",json={"import_id":"abcde"*6+"aa","rows":[{"name":"导入历史","archived_at":stamp},{"name":"旧版活动"}]})
        self.assertEqual(imported.status_code,200,imported.text)
        self.assertEqual({r["name"]:r["archived_at"] for r in self.a.get("/api/items").json()["items"]},{"旧相机":None,"归档品":stamp,"导入历史":stamp,"旧版活动":None})

    def test_old_schema_adds_nullable_column_preserving_existing_assets(self):
        # The original SQLite schema had no archive column; recreate that shape
        # without discarding any rows and run the production initializer twice.
        with closing(db.connection()) as c,c:
            c.execute("ALTER TABLE items DROP COLUMN archived_at")
        self.assertEqual(self.a.get("/api/health").status_code,503)
        items.init();items.init()
        self.assertEqual(self.a.get("/api/health").status_code,200)
        after=self.a.get(self.route).json()["item"]
        self.assertIsNone(after["archived_at"])
        self.assertEqual(after["serial"],self.item["serial"])
        self.assertEqual(after["attachments"],self.item["attachments"])
        self.assertEqual(after["events"],self.item["events"])
        self.assertEqual(self.a.get(self.route+"/attachments/"+after["attachments"][0]["id"]).content,self.pdf)
        self.assertEqual(self.guest.get("/api/public/"+self.share["url"].split("/")[-1]).status_code,200)

    def test_delete_checks_observed_version_and_preserves_new_original(self):
        before=self.item
        new=self.a.post(self.route+"/attachments",files={"file":("新凭证.pdf",self.pdf,"application/pdf")}).json()["item"]
        self.assertNotEqual(before["updated_at"],new["updated_at"])
        stale=self.a.delete(self.route,headers={"If-Match":'"'+before["updated_at"]+'"'})
        self.assertEqual(stale.status_code,412)
        self.assertEqual(self.a.get(self.route).json()["item"],new)
        for f in new["attachments"]:
            self.assertEqual(self.a.get(self.route+"/attachments/"+f["id"]).content,self.pdf)
        self.assertEqual(self.a.delete(self.route,headers={"If-Match":'"'+new["updated_at"]+'"'}).status_code,200)
        self.assertEqual(self.a.get(self.route).status_code,404)

    def test_empty_target_guard_is_atomic_and_allows_exact_retry(self):
        import concurrent.futures
        login=self.guest.post("/api/auth/login",json={"email":"other@example.test","password":"Long-mountain-rain-2035!"})
        self.assertEqual(login.status_code,200)
        a={"import_id":"a"*32,"rows":[{"name":"恢复甲"}],"require_empty":True}
        b={"import_id":"b"*32,"rows":[{"name":"恢复乙"}],"require_empty":True}
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            responses=list(pool.map(lambda pair:pair[0].post("/api/items/import",json=pair[1]),[(self.b,a),(self.guest,b)]))
        self.assertEqual(sorted(r.status_code for r in responses),[200,409])
        winner=0 if responses[0].status_code==200 else 1
        client,payload=[(self.b,a),(self.guest,b)][winner]
        replay=client.post("/api/items/import",json=payload);self.assertEqual(replay.status_code,200)
        self.assertTrue(replay.json()["replayed"]);self.assertEqual(replay.json()["ids"],responses[winner].json()["ids"])
        self.assertEqual(len(self.b.get("/api/items").json()["items"]),1)
        changed=client.post("/api/items/import",json={**payload,"require_empty":False});self.assertEqual(changed.status_code,409)
