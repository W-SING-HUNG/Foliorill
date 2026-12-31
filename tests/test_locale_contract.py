"""Locale changes presentation, not authorization, stored records or archive formats."""
import csv
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit
from unittest.mock import patch
from pathlib import Path

from fastapi.testclient import TestClient
from app.main import app

EN={"X-Foliorill-Locale":"en"}
ZH={"X-Foliorill-Locale":"zh-CN"}
PDF=b"%PDF-1.4\n% synthetic original\n%%EOF\n"
LANG="Content-Language"
ORIGIN="https://locale.example.test"

class GeneratedLocaleResources(unittest.TestCase):
    """The checked-in translations and prerendered pages are reproducible assets."""
    root=Path(__file__).resolve().parents[1]

    def check_resources(self,root):
        return subprocess.run(
            [sys.executable,str(root/'scripts'/'build-locales.py'),'--check'],
            cwd=root,capture_output=True,text=True,encoding='utf-8',
            env={**os.environ,'PYTHONUTF8':'1'},timeout=30,
        )

    def test_generated_language_resources_match_source(self):
        result=self.check_resources(self.root)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('Language resources checked.',result.stdout)

    def test_stale_english_page_is_rejected_then_restored(self):
        # Run the same real checker against an isolated source copy. Never edit
        # an installed site or the checked-in generated files during a test.
        with tempfile.TemporaryDirectory(prefix='foliorill language resources ') as folder:
            isolated=Path(folder)
            shutil.copytree(self.root/'locales',isolated/'locales')
            shutil.copytree(self.root/'web',isolated/'web')
            (isolated/'scripts').mkdir()
            shutil.copy2(self.root/'scripts'/'build-locales.py',isolated/'scripts'/'build-locales.py')
            page=isolated/'web'/'localized'/'en'/'index.html'
            original=page.read_bytes()
            page.write_bytes(original+b'\n<!-- stale generated translation -->\n')
            rejected=self.check_resources(isolated)
            self.assertNotEqual(rejected.returncode,0,rejected.stdout+rejected.stderr)
            self.assertIn('web/localized/en/index.html',(rejected.stdout+rejected.stderr).replace('\\','/'))
            page.write_bytes(original)
            restored=self.check_resources(isolated)
            self.assertEqual(restored.returncode,0,restored.stdout+restored.stderr)

class LocaleContract(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory()
        self.env=patch.dict(os.environ,{"FOLIORILL_DATA":self.directory.name,"FOLIORILL_PUBLIC_ORIGIN":ORIGIN,
             "FOLIORILL_VERIFY_EMAIL":"0","FOLIORILL_CALENDAR_SUBSCRIPTIONS":"1"})
        self.env.start()
        self.owner=TestClient(app,base_url=ORIGIN);self.owner.__enter__()
        self.visitor=TestClient(app,base_url=ORIGIN)
        self.other=TestClient(app,base_url=ORIGIN)
        self.uid=self.signup(self.owner,"owner")
        self.other_uid=self.signup(self.other,"other")
    def tearDown(self):
        self.other.close();self.visitor.close();self.owner.__exit__(None,None,None)
        self.env.stop();self.directory.cleanup()
    def signup(self,c,name):
        r=c.post("/api/auth/register",json={"email":name+"@example.test","name":"合成账户 "+name,"password":"Private locale contract 2027!"})
        self.assertEqual(r.status_code,201,r.text);return r.json()["user"]["id"]
    def item(self):
        # User-authored values are not interpreted as locale-dependent labels.
        body={"name":"混合原文 Camera","brand":"Lumen","model":"L-03","category":"维修",
              "serial":"001234","price":"0.0250","currency":"USD","notes":"第一行\n第二行","purchased_on":"2026-12-03","warranty_until":"2099-12-31"}
        r=self.owner.post("/api/items",json=body,headers={**EN,"Idempotency-Key":"a"*32})
        self.assertEqual(r.status_code,201,r.text);i=r.json()["item"]
        self.assertEqual(self.owner.post("/api/items",json=body,headers={**ZH,"Idempotency-Key":"a"*32}).json(),{"item":i,"replayed":True})
        return i
    def test_legacy_error_shape_and_request_locale_are_isolated(self):
        path="/api/items";legacy=self.visitor.get(path)
        self.assertEqual(legacy.status_code,401);self.assertEqual(legacy.json(),{"detail":"请登录物续笺账户。"})
        for header,language,detail in [(EN,"en","Sign in to your Foliorill account."),(ZH,"zh-CN","请登录物续笺账户。"),({"X-Foliorill-Locale":"en-GB"},"en","Sign in to your Foliorill account."),({"X-Foliorill-Locale":"invalid"},"zh-CN","请登录物续笺账户。")]:
            reply=self.visitor.get(path,headers=header)
            self.assertEqual(reply.status_code,401);self.assertEqual(reply.headers[LANG],language)
            self.assertEqual(reply.json(),{"detail":detail,"code":"SIGN_IN_REQUIRED"})
        with ThreadPoolExecutor(8) as pool:
            replies=list(pool.map(lambda h:self.visitor.get(path,headers=h),[EN,ZH]*8))
        self.assertEqual([r.headers[LANG] for r in replies],["en","zh-CN"]*8)
        r=self.owner.get(path,headers={**EN,"X-Foliorill-Account-ID":self.other_uid})
        self.assertEqual(r.status_code,409);self.assertEqual(r.json()["code"],"ACCOUNT_CHANGED")
        old=self.owner.get(path,headers={"X-Foliorill-Account-ID":self.other_uid})
        self.assertEqual(old.json(),{"detail":"当前登录账户已更换，请重新打开此页面。","code":"ACCOUNT_CHANGED"})
        r=self.owner.post(path,json={"name":"X"},headers={**EN,"Origin":"https://other.example.test"})
        self.assertEqual(r.status_code,403);self.assertEqual(r.json()["code"],"CROSS_SITE_REQUEST")
        # A failure never moves data or changes a user's original language.
        self.assertEqual(self.owner.get(path).json()["items"],[])
    def test_page_negotiation_and_protected_paths(self):
        v=self.visitor
        chosen=v.get("/?lang=en",headers={"Accept-Language":"zh-CN"})
        self.assertIn("foliorill_locale=en",chosen.headers["Set-Cookie"]);self.assertIn("Secure",chosen.headers["Set-Cookie"])
        self.assertEqual(v.get("/guide",headers={"Accept-Language":"zh-CN"}).headers[LANG],"en")
        self.assertNotIn("Set-Cookie",v.get("/?lang=invalid").headers)
        for path,headers,lang in [("/?lang=en",{"Accept-Language":"zh-CN"},"en"),("/guide",{"Cookie":"foliorill_locale=en","Accept-Language":"zh-CN"},"en"),("/demo",{"Accept-Language":"en-US;q=0.8,zh-CN;q=0.9"},"zh-CN"),("/?lang=evil",{"Accept-Language":"fr-CA"},"zh-CN"),("/not-real?lang=en",{},"en")]:
            v.cookies.clear()
            r=v.get(path,headers=headers);self.assertEqual(r.headers[LANG],lang);self.assertIn('<html lang="'+lang+'">',r.text)
            self.assertIn("no-store",r.headers["Cache-Control"]);self.assertIn("script-src 'self'",r.headers["Content-Security-Policy"])
        self.assertEqual(v.get("/app?lang=en",follow_redirects=False).status_code,303)
        self.owner.cookies.set("foliorill_locale","zh-CN")
        r=self.owner.get("/app?lang=en")
        self.assertEqual(r.headers[LANG],"zh-CN");self.assertNotIn("Set-Cookie",r.headers)
    def test_data_and_localized_files(self):
        item=self.item();path="/api/items/"+item["id"]
        e=self.owner.post(path+"/events",json={"kind":"维修","title":"原始售后记录","date":"2026-12-14","notes":"原始说明\n多行"},headers=EN)
        self.assertEqual(e.status_code,201,e.text);event=e.json()["item"]["events"][0]
        r=self.owner.post(path+"/attachments",files={"file":("receipt.pdf",PDF,"application/pdf")},headers=ZH)
        self.assertEqual(r.status_code,201,r.text);latest=r.json()["item"];doc=latest["attachments"][0]
        self.assertEqual(latest["notes"],"第一行\n第二行");self.assertEqual(event["kind"],"维修")
        r=self.owner.post("/api/items",json={"name":"多\n行"},headers=EN)
        self.assertEqual(r.status_code,422);self.assertEqual(r.json()["field"],"name");self.assertEqual(r.json()["code"],"TEXT_ONE_LINE")
        draft={"import_id":"d"*32,"rows":[{"name":"Valid"},{"name":"Invalid","purchased_on":"2027-02-30"}]}
        for headers in [EN,ZH,{}]:
            r=self.owner.post("/api/items/import",json=draft,headers=headers)
            self.assertEqual(r.status_code,422,r.text)
            if headers:
                self.assertEqual(r.json()["row"],2);self.assertEqual(r.json()["code"],"DATE_INVALID")
                self.assertIn("reason",r.json())
            else:self.assertTrue(r.json()["detail"].startswith("第 2 条："));self.assertNotIn("row",r.json())
        self.assertEqual(len(self.owner.get("/api/items").json()["items"]),1)
        legacy=self.owner.get("/api/items/export.csv")
        translated=self.owner.get("/api/items/export.csv?lang=en",headers=ZH)
        self.assertEqual(translated.headers[LANG],"en")
        zr=list(csv.reader(io.StringIO(legacy.content.decode("utf-8-sig"))));er=list(csv.reader(io.StringIO(translated.content.decode("utf-8-sig"))))
        self.assertEqual(er[0],["Item name","Category","Brand","Model","Purchase date","Return deadline","Warranty deadline","Seller","Currency","Amount paid","Serial number","Notes","Archived at","Foliorill format"])
        self.assertEqual(zr[1:],er[1:]);self.assertIn("001234",er[1]);self.assertIn("0.0250",er[1]);self.assertEqual(er[1][-1],"Foliorill CSV 1")
        self.assertEqual(self.owner.get("/api/items/export.csv?lang=en&lang=zh-CN").status_code,422)
        self.assertEqual(self.owner.get("/api/items/export.csv?lang=invalid",headers=EN).json()["code"],"EXPORT_LANGUAGE_INVALID")
        for lang in ["zh-CN","en"]:
            pack=self.owner.get(path+"/export.zip?lang="+lang)
            self.assertEqual(pack.status_code,200,pack.text[:100] if pack.status_code!=200 else "")
            self.assertEqual(pack.headers[LANG],lang)
            with zipfile.ZipFile(io.BytesIO(pack.content)) as z:
                self.assertIn('<html lang="'+lang+'">',z.read("index.html").decode())
                self.assertIn(item["name"],z.read("index.html").decode())
                self.assertEqual(z.read("files/01-receipt.pdf"),PDF)
            kit=self.owner.post(path+"/service-kit.zip",json={"purpose":"repair","description":"原始描述","request":"原始要求","fields":["brand"],"event_ids":[event["id"]],"attachment_ids":[doc["id"]],"expected_updated_at":latest["updated_at"],"lang":lang},headers=EN)
            self.assertEqual(kit.status_code,200,kit.text[:100] if kit.status_code!=200 else "")
            with zipfile.ZipFile(io.BytesIO(kit.content)) as z:
                self.assertEqual(z.read("files/01-receipt.pdf"),PDF)
                h=z.read("index.html").decode();plain=z.read("request.txt").decode()
                self.assertIn('<html lang="'+lang+'">',h);self.assertIn("原始描述",plain);self.assertIn("原始售后记录",h);self.assertNotIn("原始说明",h);self.assertNotIn("001234",plain)
                self.assertIn("Service packet" if lang=="en" else "售后资料单",plain)
        self.assertEqual(self.other.get(path+"/export.zip?lang=en").status_code,404)
        self.assertEqual(self.owner.get(path).json()["item"],latest)
    def test_pass_instants_are_locale_independent_and_replay_is_exact(self):
        item=self.item();path="/api/items/"+item["id"]
        for days in (1,7,90):
            payload={"fields":["purchased_on","warranty_until"],"expires_days":days}
            identity={"Idempotency-Key":format(days,"032x")}
            previous=self.owner.get(path).json()["item"]
            revision={"If-Match":'"'+previous["updated_at"]+'"'}
            created=self.owner.post(path+"/passes",json=payload,headers={**identity,**revision,**EN})
            self.assertEqual(created.status_code,201,created.text);card=created.json()["pass"]
            instant=datetime.fromisoformat(card["expires_at"])
            self.assertEqual(instant-datetime.fromisoformat(card["created_at"]),timedelta(days=days))
            for zone in ["Pacific/Kiritimati","Etc/GMT+12","America/New_York"]:
                self.assertEqual(instant.astimezone(ZoneInfo(zone)).astimezone(ZoneInfo("UTC")),instant)
            public=card["url"].replace("/p/","/api/public/")
            for headers in [EN,ZH,{}]:
                reply=self.visitor.get(public,headers=headers).json()
                self.assertEqual(reply["expires_at"],card["expires_at"]);self.assertEqual(reply["created_at"],card["created_at"])
                self.assertEqual(reply["item"]["purchased_on"],"2026-12-03")
                self.assertEqual(reply["item"]["warranty_until"],"2099-12-31")
            self.owner.patch(path,json={"name":"同步更正 "+str(days)})
            again=self.owner.post(path+"/passes",json=payload,headers={**identity,**revision,**ZH})
            self.assertEqual(again.status_code,201);self.assertEqual(again.json(),{"pass":card,"replayed":True})

    def test_resource_codes_preserve_authorization_and_legacy_details(self):
        item=self.item();path="/api/items/"+item["id"]
        ev=self.owner.post(path+"/events",json={"kind":"维修","title":"原始事件","date":"2026-12-14"}).json()["item"]["events"][0]
        attached=self.owner.post(path+"/attachments",files={"file":("receipt.pdf",PDF,"application/pdf")}).json()["item"]
        aid=attached["attachments"][0]["id"];current=attached["updated_at"]
        foreign=self.other.post("/api/items",json={"name":"独立他人"}).json()["item"]
        foreign_path="/api/items/"+foreign["id"]
        stranger="/api/items/"+"a"*32
        missing="b"*32
        def request(method,url,payload,code,old_detail):
            for headers in [EN,ZH,{}]:
                r=self.owner.request(method,url,headers={**headers,"If-Match":'"'+current+'"'},json=payload) if payload is not None else self.owner.request(method,url,headers={**headers,"If-Match":'"'+current+'"'})
                self.assertEqual(r.status_code,404,(method,url,r.text))
                body=r.json()
                if headers:self.assertEqual(body["code"],code)
                else:self.assertEqual(body,{"detail":old_detail})
                if headers==ZH:self.assertEqual(body["detail"],old_detail)
        for base in [stranger,foreign_path]:
            for method,payload in [("GET",None),("PATCH",{"name":"修改"}),("DELETE",None),("POST",{"kind":"维修","title":"不能添加","date":"2026-12-15"})]:
                url=base+"/events" if method=="POST" else base
                request(method,url,payload,"ITEM_NOT_FOUND","没有找到这件物品。")
            request("POST",base+"/archive",{"archived":True,"expected_updated_at":current},"ITEM_NOT_FOUND","没有找到这件物品。")
            request("PATCH",base+"/events/"+ev["id"],{"title":"不能修改"},"ITEM_NOT_FOUND","没有找到这件物品。")
            request("DELETE",base+"/events/"+ev["id"],None,"ITEM_NOT_FOUND","没有找到这件物品。")
            request("GET",base+"/attachments/"+aid,None,"ATTACHMENT_NOT_FOUND","没有找到这份凭证。")
            request("DELETE",base+"/attachments/"+aid,None,"ITEM_NOT_FOUND","没有找到这件物品。")
        request("GET","/api/items/not-an-id",None,"ITEM_NOT_FOUND","没有找到这条记录。")
        request("PATCH",path+"/events/"+missing,{"title":"不能修改"},"EVENT_NOT_FOUND","这条使用记录已移除。")
        request("DELETE",path+"/events/"+missing,None,"EVENT_NOT_FOUND","没有找到这条售后记录。")
        request("DELETE",path+"/events/not-an-id",None,"EVENT_NOT_FOUND","没有找到这条记录。")
        request("GET",path+"/attachments/"+missing,None,"ATTACHMENT_NOT_FOUND","没有找到这份凭证。")
        request("DELETE",path+"/attachments/"+missing,None,"ATTACHMENT_NOT_FOUND","没有找到这份凭证。")
        request("GET",path+"/attachments/not-an-id",None,"ATTACHMENT_NOT_FOUND","没有找到这条记录。")
        self.assertEqual(self.owner.get(path).json()["item"],attached)
        self.assertEqual(self.other.get(foreign_path).json()["item"],foreign)

    def test_canonical_kind_labels_only_change_presentation(self):
        item=self.item();path="/api/items/"+item["id"]
        known={"Purchase":"购入","Maintenance":"保养","Repair":"维修","Service":"售后","Handoff":"转手","Other":"其他","Record":"记录"}
        custom=["维护","Transfer","repair","Repair follow-up"]
        raw_kinds=[*known,*known.values(),*custom]
        for n,kind in enumerate(raw_kinds):
            self.assertEqual(self.owner.post(path+"/events",json={"kind":kind,"title":"记录 "+str(n),"date":"2026-12-14"}).status_code,201)
        latest=self.owner.get(path).json()["item"]
        self.assertCountEqual([e["kind"] for e in latest["events"]],raw_kinds)
        for lang,labels in [("en",list(known)),("zh-CN",list(known.values()))]:
            selection={"purpose":"repair","description":"自定义说明","request":"","fields":[],"event_ids":[e["id"] for e in latest["events"]],"attachment_ids":[],"expected_updated_at":latest["updated_at"],"lang":lang}
            packet=self.owner.post(path+"/service-kit.zip",json=selection,headers=EN);self.assertEqual(packet.status_code,200)
            with zipfile.ZipFile(io.BytesIO(packet.content)) as z:
                plain=z.read("request.txt").decode();html=z.read("index.html").decode()
                for label in labels:
                    self.assertEqual(plain.count(" · "+label+" · "),2);self.assertEqual(html.count(" · "+label+" · "),2)
                for label in custom:self.assertEqual(plain.count(" · "+label+" · "),1)
            report=self.owner.get(path+"/export.zip?lang="+lang);self.assertEqual(report.status_code,200)
            with zipfile.ZipFile(io.BytesIO(report.content)) as z:
                h=z.read("index.html").decode()
                for label in labels:self.assertEqual(h.count("</time> · "+label+"<b>"),2)
                for label in custom:self.assertEqual(h.count("</time> · "+label+"<b>"),1)
                import json
                record=json.loads(z.read("inventory.json"))["item"]
                self.assertCountEqual([e["kind"] for e in record["events"]],raw_kinds)
                rows=list(csv.reader(io.StringIO(z.read("timeline.csv").decode("utf-8-sig"))))
                self.assertCountEqual([row[1] for row in rows[1:]],raw_kinds)
        self.assertEqual(self.owner.get(path).json()["item"],latest)

    def test_subscription_language_preserves_url_zone_and_event_id(self):
        item=self.item();manage="/api/calendar/subscription"
        first=self.owner.post(manage,json={"tz_offset":-300,"tz_name":"America/New_York"})
        link=urlsplit(first.json()["url"]).path
        old=self.visitor.get(link,headers=EN);self.assertEqual(old.headers[LANG],"zh-CN");self.assertIn("保修截止",old.text)
        self.assertEqual(self.owner.get(manage,headers=EN).json()["lang"],"zh-CN")
        self.assertEqual(self.other.patch(manage,json={"lang":"en"},headers=EN).status_code,404)
        self.assertEqual(self.owner.patch(manage,json={"lang":"en"},headers=EN).status_code,204)
        latest=self.visitor.get(link+"?lang=zh-CN",headers=ZH)
        self.assertEqual(latest.headers[LANG],"en");self.assertIn("Warranty deadline",latest.text)
        identity=lambda r:re.findall(r"^(?:UID|DTSTART|DTEND|TRIGGER).*",r.text,re.M)
        self.assertEqual(identity(old),identity(latest))
        state=self.owner.get(manage,headers=EN).json();self.assertEqual(state["tz_name"],"America/New_York");self.assertEqual(state["tz_offset"],-300);self.assertEqual(state["lang"],"en");self.assertEqual(state["created_at"],first.json()["created_at"])
        self.assertEqual(self.owner.get(manage).json().get("lang"),None)
        self.assertEqual(self.owner.patch(manage,json={"tz_name":"America/Chicago","tz_offset":-360}).status_code,204)
        self.assertEqual(self.owner.get(manage,headers=EN).json()["lang"],"en")
        self.assertEqual(self.owner.get("/api/calendar.ics?lang=zh-CN",headers=EN).headers[LANG],"zh-CN")
        for invalid in [None,"es","../en"]:
            self.assertEqual(self.owner.patch(manage,json={"lang":invalid},headers=EN).status_code,422)
        self.assertEqual(self.owner.delete(manage).status_code,204)
        self.assertEqual(self.visitor.get(link).status_code,404)
