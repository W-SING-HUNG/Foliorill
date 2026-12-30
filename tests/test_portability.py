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

    def test_calendar_subscription_uses_the_creation_zone_through_the_seasons(self):
        from datetime import datetime
        from app import db
        from contextlib import closing

        account=self.account()
        path="/api/calendar/subscription"
        with patch.dict(os.environ,FOLIORILL_CALENDAR_SUBSCRIPTIONS="1"):
            for name,day in (("冬季截止","2027-12-05"),("夏季截止","2027-06-05")):
                self.assertEqual(account.post("/api/items",json={"name":name,"return_until":day}).status_code,201)
            for stamp,stale,current,title,expect_present in (
                ("2027-12-06T04:30:00+00:00",-240,-300,"冬季截止",True),
                ("2027-06-06T04:30:00+00:00",-300,-240,"夏季截止",False),
            ):
                def subscribe(data):
                    result=account.post(path,json=data)
                    self.assertEqual(result.status_code,201,result.text)
                    return urlsplit(result.json()["url"]).path
                legacy=subscribe({"tz_offset":stale})
                with patch("app.passport.now",return_value=datetime.fromisoformat(stamp)):
                    self.assertEqual(title in self.visitor.get(legacy).text,not expect_present)
                other=self.account()
                self.assertEqual(self.visitor.patch(path,json={"tz_name":"America/New_York"}).status_code,401)
                self.assertEqual(other.patch(path,json={"tz_name":"America/New_York"}).status_code,404)
                self.assertIsNone(account.get(path).json()["tz_name"])
                self.assertEqual(account.patch(path,json={"tz_name":"Moon/Foliorill"}).status_code,422)
                self.assertEqual(account.patch(path,json={"tz_offset":current,"tz_name":"America/New_York"}).status_code,204)
                self.assertEqual(account.get(path).json()["tz_name"],"America/New_York")
                with patch("app.passport.now",return_value=datetime.fromisoformat(stamp)):
                    self.assertEqual(title in self.visitor.get(legacy).text,expect_present)
                feed=subscribe({"tz_offset":stale,"tz_name":"America/New_York"})
                self.assertEqual(self.visitor.get(legacy).status_code,404)
                with patch("app.passport.now",return_value=datetime.fromisoformat(stamp)):
                    for url in (feed,"/api/calendar.ics?tz_offset="+str(current)):
                        response=(self.visitor if url==feed else account).get(url)
                        self.assertEqual(response.status_code,200)
                        self.assertIn("BEGIN:VCALENDAR",response.text)
                        self.assertEqual(title in response.text,expect_present)
                for invalid in ("../etc", "Moon/Foliorill", "localtime", 35, ""):
                    self.assertEqual(account.post(path,json={"tz_name":invalid}).status_code,422)
                    self.assertEqual(self.visitor.get(feed).status_code,200)
            self.assertEqual(account.delete(path).status_code,204)
            with closing(db.connection()) as c:
                self.assertEqual(c.execute("select count(*) from calendar_timezones").fetchone()[0],0)

if __name__=="__main__":unittest.main()
