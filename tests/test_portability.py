"""Portability, calendar consent, owner isolation and public calendar lifecycle."""
import os
import secrets
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit
from fastapi.testclient import TestClient
from app.main import app
from app.passport import safe_leaf

class PortabilityTests(unittest.TestCase):
    def setUp(self):
        self.store=tempfile.TemporaryDirectory();self.addCleanup(self.store.cleanup)
        self.env=patch.dict(os.environ,{"FOLIORILL_DATA":self.store.name,"FOLIORILL_VERIFY_EMAIL":"0",
                  "FOLIORILL_PUBLIC_ORIGIN":"https://calendar.example.test","FOLIORILL_CALENDAR_SUBSCRIPTIONS":"0"})
        self.env.start();self.addCleanup(self.env.stop)
        self.visitor=TestClient(app,base_url="https://calendar.example.test")
        self.visitor.__enter__();self.addCleanup(self.visitor.__exit__,None,None,None)
    def account(self):
        c=TestClient(app,base_url="https://calendar.example.test");self.addCleanup(c.close)
        r=c.post("/api/auth/register",json={"name":"测试用户","email":secrets.token_hex(8)+"@example.test","password":"A long trail of raindrops 947!"});self.assertEqual(r.status_code,201,r.text)
        return c
    def test_names_and_protected_navigation(self):
        n=safe_leaf("旅行凭证"*50+".pdf")
        self.assertLessEqual(len(n.encode()),120);self.assertTrue(n.endswith(".pdf"))
        self.assertEqual(self.visitor.get("/import",follow_redirects=False).headers["location"],"/login?next=%2Fimport")
        self.assertIn("物续笺",self.visitor.get("/guide").text)
    def test_opt_in_rotate_disable_revoke(self):
        a,b=self.account(),self.account();manage="/api/calendar/subscription"
        self.assertEqual(self.visitor.get(manage).status_code,401)
        self.assertEqual(a.get(manage).json(),{"available":False,"active":False,"created_at":None})
        self.assertEqual(a.post(manage,json={}).status_code,409)
        self.assertEqual(a.get("/api/calendar.ics").status_code,200)
        with patch.dict(os.environ,FOLIORILL_CALENDAR_SUBSCRIPTIONS="1"):
            item=a.post("/api/items",json={"name":"蓝色水壶","warranty_until":"2099-02-03","serial":"KEEP-SECRET-SERIAL","notes":"KEEP-SECRET-NOTES"}).json()["item"]
            b.post("/api/items",json={"name":"另一位的照相机","warranty_until":"2099-05-08"})
            self.assertTrue(a.get(manage).json()["available"])
            res=a.post(manage,json={"tz_offset":480});self.assertEqual(res.status_code,201,res.text)
            url=urlsplit(res.json()["url"]);self.assertEqual(url.netloc,"calendar.example.test")
            self.assertNotIn("url",a.get(manage).json());self.assertFalse(b.get(manage).json()["active"])
            feed=self.visitor.get(url.path);self.assertEqual(feed.status_code,200);self.assertEqual(self.visitor.head(url.path).status_code,200)
            self.assertIn("TRIGGER:-P3D",feed.text);self.assertIn("20990203",feed.text);self.assertIn("蓝色水壶",feed.text)
            for private in ["KEEP-SECRET","另一位"]:self.assertNotIn(private,feed.text)
            self.assertEqual(self.visitor.get(url.path).text,feed.text)
            a.patch("/api/items/"+item["id"],json={"name":"已改名的水壶","warranty_until":"2099-03-04"})
            self.assertIn("20990304",self.visitor.get(url.path).text);self.assertNotIn("蓝色水壶",self.visitor.get(url.path).text)
            new=urlsplit(a.post(manage,json={"tz_offset":-480}).json()["url"]).path
            self.assertNotEqual(url.path,new);self.assertEqual(self.visitor.get(url.path).status_code,404)
            self.assertEqual(self.visitor.get(new).status_code,200)
        self.assertFalse(a.get(manage).json()["available"]);self.assertTrue(a.get(manage).json()["active"])
        self.assertEqual(self.visitor.get(new).status_code,404)
        self.assertEqual(a.delete(manage).status_code,204)
        with patch.dict(os.environ,FOLIORILL_CALENDAR_SUBSCRIPTIONS="1"):
            self.assertEqual(self.visitor.get(new).status_code,404);self.assertFalse(a.get(manage).json()["active"])
if __name__=="__main__":unittest.main()
