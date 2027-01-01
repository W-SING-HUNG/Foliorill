"""Legacy values remain exact while the existing CSV formula guard is portable."""
import base64
import os
import tempfile
import unittest
from contextlib import ExitStack
from unittest.mock import patch
from urllib.parse import unquote

from fastapi.testclient import TestClient
from app.main import app
from app.portable_values import spreadsheet_formula_risk
from portable_csv_output_checks import VALUES,EVENT,NAME,ORIGINAL,verify


class PortableCSVOutput(unittest.TestCase):
    def test_historical_values_protected_in_csv_but_preserved_in_all_other_outputs(self):
        origin="https://portable-csv.example"
        with ExitStack() as stack:
            data=stack.enter_context(tempfile.TemporaryDirectory())
            stack.enter_context(patch.dict(os.environ,FOLIORILL_DATA=data,FOLIORILL_PUBLIC_ORIGIN=origin,
              FOLIORILL_VERIFY_EMAIL="0",FOLIORILL_CALENDAR_SUBSCRIPTIONS="1",FOLIORILL_SECURE_COOKIES="0"))
            a=stack.enter_context(TestClient(app,base_url=origin,headers={"Origin":origin,"X-Foliorill-Locale":"en"}))
            b=TestClient(app,base_url=origin,headers={"Origin":origin});stack.callback(b.close)
            guest=TestClient(app,base_url=origin);stack.callback(guest.close)
            for c,n in [(a,"portable"),(b,"reader")]:
                self.assertEqual(c.post("/api/auth/register",json={"name":n,"email":n+"@example.test","password":"CSV boundary 2027!"}).status_code,201)
            exact={"X-Foliorill-Archive-Values":"exact"}
            r=a.post("/api/items/import",headers=exact,json={"import_id":"1"*32,"rows":[VALUES],"require_empty":True,"expected_ids":[]})
            self.assertEqual(r.status_code,200,r.text);path="/api/items/"+r.json()["ids"][0]
            full=lambda:a.get(path+"?include=relationships,actions").json()["item"]
            def heads(n,restore=True):
                return {"If-Match":'"'+full()["updated_at"]+'"',"Idempotency-Key":f"{n:032x}",
                    **({**exact,"X-Foliorill-Response":"identity"} if restore else {})}
            self.assertEqual({k:full()[k] for k in VALUES},VALUES)
            filename=base64.urlsafe_b64encode(NAME.encode("utf-8")).decode("ascii").rstrip("=")
            file=a.post(path+"/attachments",headers={**heads(2),"X-Foliorill-Archive-Name":filename},files={"file":(NAME,ORIGINAL,"image/png")})
            self.assertEqual(file.status_code,201,file.text);aid=file.json()["entry_id"]
            event=a.post(path+"/events",headers=heads(3),json={**EVENT,"attachment_ids":[aid]})
            self.assertEqual(event.status_code,201,event.text);eid=event.json()["entry_id"]
            action=a.post(path+"/actions",headers=heads(4,False),json={"title":"PLAN-PRIVATE-CHECK","due_on":"2097-01-02","source_event_id":eid})
            self.assertEqual(action.status_code,201,action.text)
            self.assertEqual(full()["actions"][0]["title"],"PLAN-PRIVATE-CHECK")
            ordinary=a.get(path).json()["item"]
            self.assertEqual({k:ordinary[k] for k in VALUES},VALUES)
            self.assertEqual(ordinary["events"],[{"id":eid,**EVENT}])
            original=a.get(path+"/attachments/"+aid);self.assertEqual(original.content,ORIGINAL)
            self.assertEqual(unquote(original.headers["content-disposition"].split("UTF-8''")[-1]),NAME)
            graph={"format":"foliorill.item-relationships.v1","events":[{"id":eid,"attachment_ids":[aid]}],
                   "attachments":[{"id":aid,"entry":"files/01-"+NAME}]}
            for lang in ("en","zh-CN"):
                for kind,route in [("inventory","/api/items/export.csv"),("calendar","/api/calendar.ics"),("private",path+"/export.zip")]:
                    response=a.get(route+"?lang="+lang);self.assertEqual(response.status_code,200)
                    verify(response.content,kind,lang,ordinary,graph)
                selection={"purpose":"repair","description":"","request":"","fields":["brand"],"event_ids":[eid],"attachment_ids":[aid],
                  "expected_updated_at":ordinary["updated_at"],"lang":lang,"include_relationships":True}
                packet=a.post(path+"/service-kit.zip",json=selection);self.assertEqual(packet.status_code,200)
                verify(packet.content,"service",lang,ordinary)
                self.assertEqual(b.post(path+"/service-kit.zip",json=selection).status_code,404)
            sub=a.post("/api/calendar/subscription",json={"tz_name":"Etc/UTC","lang":"en"})
            self.assertEqual(sub.status_code,201,sub.text)
            token="/calendar/"+sub.json()["url"].split("/")[-1]
            verify(guest.get(token).content,"calendar","en",ordinary)
            card=a.post(path+"/passes",json={"fields":["brand","model","category"],"expires_days":7})
            public=card.json()["pass"]["url"].replace("/p/","/api/public/")
            snapshot=guest.get(public).json()["item"]
            self.assertEqual(snapshot,{k:ordinary[k] for k in ("name","brand","model","category")})
            saved=b.post(public+"/save").json()["item_id"]
            copy=b.get("/api/items/"+saved+"?include=relationships,actions").json()["item"]
            self.assertEqual({k:copy[k] for k in snapshot},snapshot);self.assertEqual((copy["events"],copy["attachments"],copy["actions"]),([],[],[]))
            self.assertEqual(b.get(path+"/export.zip").status_code,404);self.assertEqual(b.get(path+"/attachments/"+aid).status_code,404)

    def test_formula_prefix_union(self):
        edges="\t\n\v\f\r\x1c\x1d\x1e\x1f \x85\xa0\u1680"+''.join(chr(n) for n in range(0x2000,0x200b))+"\u2028\u2029\u202f\u205f\u3000\ufeff"
        self.assertEqual(len(set(edges)),30)
        for edge in edges:
            for operator in "=+-@":
                self.assertTrue(spreadsheet_formula_risk(edge+operator+"1+1"))
                self.assertFalse(spreadsheet_formula_risk("plain"+edge+operator+"1+1"))
        for text in ("'literal","ordinary","", "normal\ufeff=1+1"):
            self.assertFalse(spreadsheet_formula_risk(text))
