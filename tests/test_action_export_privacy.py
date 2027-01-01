"""Private next actions never expand pre-existing disclosure contracts."""
import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from datetime import datetime,timedelta,timezone
from unittest.mock import patch

from fastapi.testclient import TestClient
from app.main import app
from action_export_privacy_checks import absent, calendar_projection, verify_action_bundle

ORIGIN="https://plan-disclosure.example"
HEADERS={"Origin":ORIGIN,"X-Foliorill-Locale":"en"}
DETAIL_SUFFIX="?include=relationships,actions"
SUMMARY_FIELDS=set("id name category brand model purchased_on return_until warranty_until merchant currency price created_at updated_at archived_at event_count attachment_count".split())
DETAIL_FIELDS=(SUMMARY_FIELDS-{"event_count","attachment_count"})|{"notes","serial","events","attachments"}


class ActionExportPrivacy(unittest.TestCase):
    def no_storage(self,response,index=False,private=False):
        directives={v.strip().lower() for v in response.headers.get("cache-control","").split(",")}
        self.assertIn("no-store",directives);self.assertNotIn("public",directives)
        if private:self.assertEqual(directives,{"private","no-store"})
        if index:self.assertTrue({"noindex","nofollow","noarchive"}<={v.strip().lower() for v in response.headers.get("x-robots-tag","").split(",")})

    def request(self, client, method, path, status=200, **kw):
        response=client.request(method,path,**kw)
        self.assertEqual(response.status_code,status,(method,path,response.text[:200] if response.status_code!=status else ""))
        if "/actions" in path or "/next-actions" in path or ("include=" in path and "actions" in path):
            self.no_storage(response)
        if path.startswith(("/api/calendar.ics","/calendar/")) and status==200:
            self.no_storage(response,index=True,private=True)
        if path.startswith("/api/public/") and status==200:
            self.no_storage(response,index=True)
        return response

    def setUp(self):
        self.stack=ExitStack();self.addCleanup(self.stack.close)
        data=self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.dict(os.environ,FOLIORILL_DATA=data,FOLIORILL_PUBLIC_ORIGIN=ORIGIN,
            FOLIORILL_CALENDAR_SUBSCRIPTIONS="1",FOLIORILL_VERIFY_EMAIL="0",FOLIORILL_SECURE_COOKIES="0"))
        self.a=self.stack.enter_context(TestClient(app,base_url=ORIGIN,headers=HEADERS))
        self.b=TestClient(app,base_url=ORIGIN,headers=HEADERS);self.stack.callback(self.b.close)
        self.guest=TestClient(app,base_url=ORIGIN,headers=HEADERS);self.stack.callback(self.guest.close)
        for c,n in ((self.a,"owner"),(self.b,"reader")):
            self.request(c,"POST","/api/auth/register",201,json={"name":n,"email":n+"@example.test","password":"Private action boundary 2027+"})
        self.key=0;self.fingerprints={};self.today=datetime.now(timezone.utc).date().isoformat()
        self.finished=(datetime.now(timezone.utc).date()-timedelta(days=2)).isoformat()
        self.forbidden=["PRIVATE-ACTION-","2098-08-20","2098-08-22","2098-08-23","2001-02-03","2098-08-24","2098-08-25"]
        self.forbidden += [v.replace("-","") for v in self.forbidden if v[0].isdigit()]
        self.main=self.create(self.a,name="Privacy camera",brand="Field",notes="Original owner note",serial="LOCAL-SERIAL",
                              return_until="2098-09-21",warranty_until="2098-10-21")
        self.path="/api/items/"+self.main["id"];self.originals={}
        for n in range(2):
            pdf=f"%PDF-1.4\n% original sample {n}\n%%EOF\n"
            before=set(self.originals)
            self.request(self.a,"POST",self.path+"/attachments",201,files={"file":("same.pdf",pdf.encode(),"application/pdf")})
            f=next(f for f in self.detail(self.path)["attachments"] if f["id"] not in before);self.originals[f["id"]]=pdf
        self.fids=list(self.originals);self.src_input={"date":"2026-12-01","kind":"维修","title":"Existing repaired part","notes":"Original record note","attachment_ids":[self.fids[0]]}
        self.request(self.a,"POST",self.path+"/events",201,json=self.src_input,headers=self.version(self.path))
        self.source=self.detail(self.path)["events"][0]["id"]
        self.archive=self.create(self.a,name="Archived private object",return_until="2098-09-21")
        self.archive_path="/api/items/"+self.archive["id"]
        self.archived_action=self.action(self.archive_path,"PRIVATE-ACTION-ARCHIVE","2098-08-25")
        self.request(self.a,"POST",self.archive_path+"/archive",json={"archived":True,"expected_updated_at":self.detail(self.archive_path)["updated_at"]})
        self.create(self.a,name="Expired private object",return_until="2000-01-01")
        foreign=self.create(self.b,name="OTHER-OWNER",return_until="2098-09-21")
        self.foreign_path="/api/items/"+foreign["id"]
        foreign_ack=self.request(self.b,"POST",self.foreign_path+"/actions",201,
            json={"title":"PRIVATE-ACTION-FOREIGN","due_on":"2098-08-25"},
            headers={"If-Match":'"'+foreign["updated_at"]+'"',"Idempotency-Key":"f"*32}).json()
        self.receipt(foreign_ack)
        self.foreign_action=foreign_ack["action_id"];self.forbidden.append(self.foreign_action)
        self.private_keys=DETAIL_FIELDS
        self.assertEqual(set(self.detail(self.path,False)),self.private_keys)
        self.event_keys={"id","kind","title","date","notes"}
        self.assertEqual(set(self.detail(self.path,False)["events"][0]),self.event_keys)
        self.relationship_event_keys=set(self.detail(self.path)["events"][0])-{"attachment_ids"}
        self.assertEqual(self.event_keys,self.relationship_event_keys)

    def create(self,client,**data):
        return self.request(client,"POST","/api/items",201,json=data).json()["item"]

    def detail(self,path,actions=True):
        return self.request(self.a,"GET",path+(DETAIL_SUFFIX if actions else "")).json()["item"]

    def version(self,path,keyed=False):
        headers={"If-Match":'"'+self.detail(path)["updated_at"]+'"'}
        if keyed:
            self.key+=1;headers["Idempotency-Key"]=f"{self.key:032x}"
        return headers

    def receipt(self,ack):
        self.assertEqual(set(ack),{"item","replayed","action_id","committed_revision","result_event_id"})
        self.assertFalse(ack["replayed"]);self.assertEqual(ack["committed_revision"],ack["item"]["updated_at"])
        self.assertIn(ack["action_id"],[x["id"] for x in ack["item"]["actions"]])

    def action(self,path,title,due_on,source=None):
        data={"title":title,"due_on":due_on}
        if source is not None:data["source_event_id"]=source
        ack=self.request(self.a,"POST",path+"/actions"+DETAIL_SUFFIX,201,json=data,headers=self.version(path,True)).json()
        self.receipt(ack);self.assertIsNone(ack["result_event_id"])
        act=next(v for v in self.detail(path)["actions"] if v["id"]==ack["action_id"])
        self.assertEqual((act["title"],act["due_on"],act["status"],act["source_event_id"]),(title,due_on,"open",source))
        self.forbidden.append(act["id"])
        return act

    def transition(self,act,operation,data):
        ack=self.request(self.a,"POST",self.path+"/actions/"+act["id"]+"/"+operation+DETAIL_SUFFIX,
                     json=data,headers=self.version(self.path,True)).json()
        self.receipt(ack);self.assertEqual(ack["action_id"],act["id"])
        outcome=next(v for v in self.detail(self.path)["actions"] if v["id"]==act["id"])
        self.assertEqual(ack["result_event_id"],outcome["completion_event_id"] if operation=="complete" else None)
        return outcome

    def selection(self,eids,fids,lang="en",linked=True):
        return {"purpose":"repair","description":"","request":"","fields":[],"event_ids":eids,"attachment_ids":fids,
                "expected_updated_at":self.detail(self.path)["updated_at"],"lang":lang,"include_relationships":linked}

    def stable(self,key,value):
        previous=self.fingerprints.setdefault(key,value)
        self.assertEqual(previous,value,"Private actions changed old output content")

    def capture(self,token_path,legacy_public,eids,fids,*,expect_events):
        ordinary=self.detail(self.path,False)
        relationship=self.request(self.a,"GET",self.path+"?include=relationships").json()["item"]
        private=self.detail(self.path)
        self.assertEqual(set(ordinary),self.private_keys)
        self.assertEqual(set(relationship),self.private_keys)
        self.assertEqual(set(private)-{"actions"},self.private_keys)
        self.assertTrue(all(set(r)==self.event_keys for r in ordinary["events"]))
        self.assertTrue(all(set(r)==self.event_keys|{"attachment_ids"} for r in relationship["events"]))
        self.assertEqual({e["id"] for e in ordinary["events"]},set(expect_events))
        for data in [ordinary,relationship]:
            absent(json.dumps(data,ensure_ascii=False),self.forbidden)
        summary=self.request(self.a,"GET","/api/items").json()["items"]
        self.assertTrue(all(set(row)==SUMMARY_FIELDS for row in summary))
        absent(json.dumps(summary,ensure_ascii=False),self.forbidden)
        opt_in=self.request(self.a,"GET","/api/items?include=actions").json()["items"]
        # Its lean private summary may contain counts and due dates, but never full action titles or IDs.
        absent(json.dumps(opt_in,ensure_ascii=False),[f for f in self.forbidden if not f[0].isdigit() or len(f)==32])
        for lang in ("en","zh-CN"):
            response=self.request(self.a,"GET","/api/calendar.ics?tz_offset=0&lang="+lang)
            self.assertEqual(calendar_projection(response.content,self.forbidden),self.calendars[lang])
            csv=self.request(self.a,"GET","/api/items/export.csv?lang="+lang)
            self.assertEqual(csv.content,self.inventory[lang]);absent(csv.content.decode("utf-8-sig"),self.forbidden)
            report=self.request(self.a,"GET",self.path+"/export.zip?lang="+lang)
            self.stable((lang,"private",tuple(e["id"] for e in ordinary["events"])),
                        verify_action_bundle(report.content,ordinary,relationship,self.originals,self.forbidden,lang,True))
            for linked in (False,True):
                selection=self.selection(eids,fids,lang,linked)
                if not linked:selection.pop("include_relationships")  # the actual old client shape
                pack=self.request(self.a,"POST",self.path+"/service-kit.zip",json=selection)
                self.stable((lang,"service",tuple(eids),tuple(fids),linked),
                            verify_action_bundle(pack.content,ordinary,relationship,self.originals,self.forbidden,lang,False,eids,fids,linked))
        feed=self.request(self.guest,"GET",token_path+"?include=actions")
        self.assertEqual(calendar_projection(feed.content,self.forbidden),self.calendars["en"])
        self.assertEqual(feed.headers["cache-control"],"private, no-store")
        self.assertEqual(self.request(self.guest,"GET",legacy_public).json(),self.old_snapshot)

    def test_only_explicit_history_can_enter_legacy_outputs(self):
        self.calendars={lang:calendar_projection(self.request(self.a,"GET","/api/calendar.ics?tz_offset=0&lang="+lang).content,self.forbidden)
                        for lang in ("en","zh-CN")}
        self.inventory={lang:self.request(self.a,"GET","/api/items/export.csv?lang="+lang).content for lang in ("en","zh-CN")}
        self.assertEqual(len(self.calendars["en"]),2)
        token="/calendar/"+self.request(self.a,"POST","/api/calendar/subscription",201,
            json={"lang":"en","tz_name":"Etc/UTC","tz_offset":0}).json()["url"].split("/")[-1]
        share_body={"fields":["brand","warranty_until"],"expires_days":7}
        old_card=self.request(self.a,"POST",self.path+"/passes",201,json=share_body).json()["pass"]
        old_public=old_card["url"].replace("/p/","/api/public/")
        self.old_snapshot=self.request(self.guest,"GET",old_public).json()
        self.assertEqual(set(self.old_snapshot),{"item","created_at","expires_at"})
        absent(json.dumps(self.old_snapshot,ensure_ascii=False),self.forbidden)
        self.assertEqual(self.old_snapshot["item"],{"name":"Privacy camera","brand":"Field","warranty_until":"2098-10-21"})
        self.capture(token,old_public,[self.source],[self.fids[0]],expect_events=[self.source])
        long="PRIVATE-ACTION-LONG "+"维修复查"*((160-len("PRIVATE-ACTION-LONG ")+3)//4)
        overdue=self.action(self.path,long[:160],"2001-02-03",self.source)
        no_history=self.action(self.path,"PRIVATE-ACTION-NO-RESULT","2098-08-20")
        explicit=self.action(self.path,"PRIVATE-ACTION-RESULT","2098-08-22",self.source)
        cancelled=self.action(self.path,"PRIVATE-ACTION-CANCEL","2098-08-23")
        today=self.action(self.path,"PRIVATE-ACTION-TODAY",self.today)
        self.assertEqual(len({x["id"] for x in [overdue,no_history,explicit,cancelled,today]}),5)
        self.capture(token,old_public,[self.source],[self.fids[0]],expect_events=[self.source])
        self.request(self.a,"PATCH",self.path+"/actions/"+overdue["id"]+DETAIL_SUFFIX,
                     json={"due_on":"2098-08-24"},headers=self.version(self.path))
        self.assertEqual(next(x for x in self.detail(self.path)["actions"] if x["id"]==overdue["id"])["due_on"],"2098-08-24")
        closed=self.transition(no_history,"complete",{"completed_on":self.finished})
        self.assertEqual(closed["status"],"completed");self.assertIsNone(closed["completion_event_id"])
        canceled=self.transition(cancelled,"cancel",{"cancelled_on":self.finished})
        self.assertEqual(canceled["status"],"cancelled")
        self.capture(token,old_public,[self.source],[self.fids[0]],expect_events=[self.source])
        # A real explicitly reviewed result creates one historical record. Its
        # title, date, notes and selected original are independent of the plan.
        result_input={"date":self.finished,"kind":"维修","title":"Recorded repair result","notes":"Owner reviewed the actual repair","attachment_ids":[self.fids[1]]}
        done=self.transition(explicit,"complete",{"completed_on":self.finished,"result_event":result_input})
        self.assertEqual(done["status"],"completed");result_id=done["completion_event_id"];self.assertTrue(result_id)
        result=next(e for e in self.detail(self.path)["events"] if e["id"]==result_id)
        self.assertEqual({k:result[k] for k in result_input},result_input)
        self.capture(token,old_public,[result_id],[self.fids[1]],expect_events=[self.source,result_id])
        # The result still is not implicitly selected by a service packet.
        self.capture(token,old_public,[self.source],[self.fids[0]],expect_events=[self.source,result_id])
        self.assertEqual(len(self.detail(self.path)["actions"]),5)
        active_actions=self.request(self.a,"GET","/api/items/next-actions?today="+self.today+"&window=all&offset=0&limit=50").text
        self.assertIn(overdue["id"],active_actions);self.assertIn(today["id"],active_actions)
        absent(active_actions,[closed["id"],canceled["id"],done["id"],self.archived_action["id"],self.foreign_action])
        self.assertEqual(self.detail(self.archive_path)["actions"][0]["id"],self.archived_action["id"])
        absent(self.request(self.b,"GET",self.path+DETAIL_SUFFIX,404).text,self.forbidden)
        absent(self.request(self.guest,"GET",self.path+DETAIL_SUFFIX,401).text,self.forbidden)
        self.request(self.b,"GET",self.path+"/export.zip",404)
        self.request(self.guest,"GET","/api/calendar.ics",401)
        self.request(self.a,"PATCH","/api/calendar/subscription",422,json={"lang":"en","include_actions":True})
        self.request(self.a,"POST","/api/calendar/subscription",422,json={"lang":"en","include_actions":True})
        self.assertEqual(calendar_projection(self.request(self.guest,"GET",token).content,self.forbidden),self.calendars["en"])
        self.request(self.a,"POST",self.path+"/service-kit.zip",422,json={**self.selection([result_id],[self.fids[1]]),"action_ids":[explicit["id"]]})
        self.request(self.a,"POST",self.path+"/passes",422,json={"fields":["actions"],"expires_days":7})
        card=self.request(self.a,"POST",self.path+"/passes",201,json=share_body).json()["pass"]
        public=card["url"].replace("/p/","/api/public/")
        snapshot=self.request(self.guest,"GET",public).json()
        self.assertEqual(set(snapshot),set(self.old_snapshot));self.assertEqual(snapshot["item"],self.old_snapshot["item"])
        absent(json.dumps(snapshot,ensure_ascii=False),self.forbidden)
        copy_id=self.request(self.b,"POST",public+"/save").json()["item_id"]
        copy=self.request(self.b,"GET","/api/items/"+copy_id+DETAIL_SUFFIX).json()["item"]
        self.assertEqual((copy["events"],copy["attachments"],copy["actions"]),([],[],[]))
        self.assertFalse(copy["notes"]);self.assertFalse(copy["serial"])
        self.request(self.a,"DELETE","/api/calendar/subscription",204)
        self.request(self.guest,"GET",token,404)
