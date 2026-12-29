"""Service packets preserve affirmative disclosure choices on a real account."""
import io
import os
from pathlib import Path
from datetime import datetime,timedelta,timezone
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from fastapi.testclient import TestClient
from app.main import app


class ServiceKit(unittest.TestCase):
    def setUp(self):
        root=tempfile.TemporaryDirectory();self.addCleanup(root.cleanup);self.root=Path(root.name)
        env=patch.dict(os.environ,FOLIORILL_DATA=str(self.root),FOLIORILL_PUBLIC_ORIGIN="",FOLIORILL_VERIFY_EMAIL="0",FOLIORILL_SECURE_COOKIES="0")
        env.start();self.addCleanup(env.stop)
        self.a=TestClient(app);self.a.__enter__();self.addCleanup(self.a.__exit__,None,None,None)
        self.b=TestClient(app);self.addCleanup(self.b.close)
        self.guest=TestClient(app);self.addCleanup(self.guest.close)
        for c,tag in [(self.a,"a"),(self.b,"b")]:
            r=c.post("/api/auth/register",json={"email":tag+"@example.test","name":tag,"password":"Long-amber-leaf-2027+"})
            self.assertEqual(r.status_code,201,r.text)
        self.owner=self.a.get("/api/auth/me").json()["user"]["id"]
        self.item=self.a.post("/api/items",json={"name":"相机 «{{sections}}»","category":"器材","brand":"山径","serial":"HIDDEN-SERIAL","price":"123.40","currency":"HKD","merchant":"HIDDEN-SHOP","notes":"HIDDEN-NOTE"}).json()["item"]
        self.path="/api/items/"+self.item["id"];self.route=self.path+"/service-kit.zip"
        for t in ["光圈检查","HIDDEN-EVENT"]:
            self.item=self.a.post(self.path+"/events",json={"date":"2026-03-13","kind":"检查","title":t,"notes":"HIDDEN-EVENT-NOTE"}).json()["item"]
        self.pdf=b"%PDF-1.4\n% selected-original\n%%EOF\n"
        for n,data in [("检修 #1.pdf",self.pdf),("HIDDEN-FILE.pdf",b"%PDF-1.4\n% HIDDEN-CONTENT\n%%EOF\n")]:
            self.item=self.a.post(self.path+"/attachments",files={"file":(n,data,"application/pdf")}).json()["item"]
        self.event=next(e for e in self.item["events"] if e["title"]=="光圈检查")["id"]
        self.file=next(f for f in self.item["attachments"] if f["name"]=="检修 #1.pdf")["id"]
        self.payload=dict(purpose="repair",description="屏幕异常\n<细节>",request="检查镜头",fields=["brand","price"],event_ids=[self.event],attachment_ids=[self.file],expected_updated_at=self.item["updated_at"])

    def test_packet_contains_only_confirmed_information(self):
        response=self.a.post(self.route,json=self.payload,headers={"X-Foliorill-Account-ID":self.owner})
        self.assertEqual(response.status_code,200);self.assertEqual(response.headers["content-type"],"application/zip")
        self.assertNotIn(self.item["id"][:8],response.headers["content-disposition"])
        with zipfile.ZipFile(io.BytesIO(response.content)) as z:
            self.assertIsNone(z.testzip());self.assertEqual(z.namelist(),["index.html","request.txt","files/01-检修 #1.pdf"])
            self.assertEqual(z.read(z.namelist()[-1]),self.pdf)
            html=z.read("index.html").decode();txt=z.read("request.txt").decode()
            for doc in [html,txt]:
                for v in ["山径","123.40 HKD","光圈检查","检查镜头","检修 #1.pdf","{{sections}}"]:self.assertIn(v,doc)
                for v in ["HIDDEN","器材",self.owner,self.item["id"],self.event,self.file,"inventory.json"]:self.assertNotIn(v,doc)
            self.assertIn("&lt;细节&gt;",html);self.assertIn("<细节>",txt);self.assertIn("@media print",html)
        minimal={**self.payload,"fields":[],"event_ids":[],"attachment_ids":[],"description":"","request":""}
        with zipfile.ZipFile(io.BytesIO(self.a.post(self.route,json=minimal).content)) as z:
            self.assertEqual(z.namelist(),["index.html","request.txt"])
            self.assertNotIn("HKD",z.read("index.html").decode());self.assertNotIn("光圈检查",z.read("request.txt").decode())

    def test_shape_scope_and_revision_are_checked(self):
        self.assertEqual(self.guest.post(self.route,json=self.payload).status_code,401)
        self.assertEqual(self.b.post(self.route,json=self.payload).status_code,404)
        self.assertEqual(self.b.post(self.route,json=self.payload,headers={"X-Foliorill-Account-ID":self.owner}).json()["code"],"ACCOUNT_CHANGED")
        for change in [{"fields":["notes"]},{"fields":["brand","brand"]},{"description":"a"*2001},{"description":"line\x00value"},{"purpose":"invalid"},{"tz_offset":True},{"tz_offset":3.25},{"tz_offset":841},{"tz_offset":"480"},{"attachment_ids":["xxx"]},{"notes":"unexpected"}]:
            r=self.a.post(self.route,json={**self.payload,**change});self.assertEqual(r.status_code,422,r.text)
        for change in [{"event_ids":["f"*32]},{"attachment_ids":["f"*32]},{"expected_updated_at":"old"}]:
            r=self.a.post(self.route,json={**self.payload,**change});self.assertEqual(r.status_code,409,r.text);self.assertNotIn("HIDDEN",r.text)
        orig=self.item["updated_at"]
        updated=self.a.post(self.path+"/events",json={"date":"2026-05-01","title":"新检查"}).json()["item"]["updated_at"]
        self.assertNotEqual(orig,updated);self.assertEqual(self.a.post(self.route,json=self.payload).status_code,409)

    def test_sheet_date_uses_the_local_calendar_day(self):
        dates=[]
        for offset in [-840,840]:
            response=self.a.post(self.route,json={**self.payload,"tz_offset":offset})
            self.assertEqual(response.status_code,200)
            with zipfile.ZipFile(io.BytesIO(response.content)) as z:
                expected=(datetime.now(timezone.utc)+timedelta(minutes=offset)).date().isoformat()
                dates.append(expected)
                for n in ["request.txt","index.html"]:self.assertIn(expected,z.read(n).decode())
        self.assertNotEqual(*dates)

    def test_missing_original_is_not_a_partial_packet(self):
        (self.root/"item-files"/(self.file+".bin")).unlink()
        r=self.a.post(self.route,json=self.payload)
        self.assertEqual(r.status_code,410);self.assertNotEqual(r.headers["content-type"],"application/zip")
