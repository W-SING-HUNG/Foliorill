"""Private full records and explicitly reviewed service packets are different disclosures."""
from contextlib import ExitStack
import io
import os
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from fastapi.testclient import TestClient
from app.main import app
from app import items
from relationship_export_checks import verify_packet


class RelationshipExports(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack(); self.addCleanup(self.stack.close)
        data=self.stack.enter_context(tempfile.TemporaryDirectory())
        self.stack.enter_context(patch.dict(os.environ,FOLIORILL_DATA=data,FOLIORILL_VERIFY_EMAIL="0",FOLIORILL_SECURE_COOKIES="0",FOLIORILL_PUBLIC_ORIGIN=""))
        self.a=self.stack.enter_context(TestClient(app)); self.b=TestClient(app); self.stack.callback(self.b.close)
        for c,n in ((self.a,"owner"),(self.b,"reader")):
            r=c.post("/api/auth/register",json={"email":n+"@example.test","name":n,"password":"Rose tree wet bark 2027+"})
            self.assertEqual(r.status_code,201,r.text)
        self.item=self.a.post("/api/items",json={"name":"Camera","brand":"Field","notes":"PRIVATE-PASSPORT","serial":"PRIVATE-SERIAL"}).json()["item"]
        self.path="/api/items/"+self.item["id"]; self.docs=[];self.events=[]
        for n,name in enumerate(("Invoice #2% & report.pdf","Invoice #2% & report.pdf","Personal file.pdf","Extra.pdf")):
            data=f"%PDF-1.4\n% Archive {n}\n%%EOF\n".encode()
            r=self.a.post(self.path+"/attachments",files={"file":(name,data,"application/pdf")});self.assertEqual(r.status_code,201,r.text)
            self.item=r.json()["item"];known={f["id"] for f in self.docs}
            self.docs.append(next(f for f in self.item["attachments"] if f["id"] not in known))
        self.d=[f["id"] for f in self.docs]
        for title,indices in [("Service A",[0,1,2]),("Service B",[1]),("Private work",[0])]:
            r=self.a.post(self.path+"/events",json={"date":"2026-12-01","kind":"维修","title":title,"notes":"PRIVATE-NOTES","attachment_ids":[self.d[k] for k in indices]},headers=self.match())
            self.assertEqual(r.status_code,201,r.text);self.item=r.json()["item"]
            self.events.append(next(e for e in self.item["events"] if e["title"]==title))
        self.e=[e["id"] for e in self.events]
        self.f={"item":self.item,"docs":self.docs,"events":self.events}

    def match(self):
        return {"If-Match":'"'+self.item["updated_at"]+'"'}

    def packet(self, es, ds, lang="en", **changes):
        body={"purpose":"repair","description":"","request":"","fields":[],"event_ids":es,"attachment_ids":ds,
              "expected_updated_at":self.item["updated_at"],"lang":lang,**changes}
        return self.a.post(self.path+"/service-kit.zip",json=body)

    def test_bilingual_selection_intersection_full_owner_index_and_public_boundary(self):
        a,b,c,d=self.d;x,y,z=self.e
        for lang in ("en","zh-CN"):
            for es,fs in [([y,x],[b,d,a]),([x],[d]),([y],[c]),([],[b,a]),([],[b]),([x],[])]:
                opted=self.packet(es,fs,lang,include_relationships=True);self.assertEqual(opted.status_code,200)
                verify_packet(opted.content,self.f,es,fs,lang)
                legacy=self.packet(es,fs,lang);self.assertEqual(legacy.status_code,200)
                verify_packet(legacy.content,self.f,es,fs,lang,enabled=False)
                if (es,fs)!=([y,x],[b,d,a]):
                    with zipfile.ZipFile(io.BytesIO(opted.content)) as q, zipfile.ZipFile(io.BytesIO(legacy.content)) as old:
                        self.assertEqual({name:q.read(name) for name in q.namelist()},{name:old.read(name) for name in old.namelist()})
            archive=self.a.get(self.path+"/export.zip?lang="+lang);self.assertEqual(archive.status_code,200)
            verify_packet(archive.content,self.f,[e["id"] for e in self.item["events"]],[f["id"] for f in self.item["attachments"]],lang,private=True)
        self.assertEqual(self.packet([x],[a],include_relationships="true").status_code,422)
        self.assertEqual(self.b.get(self.path+"/export.zip").status_code,404)
        share=self.a.post(self.path+"/passes",json={"fields":["brand"],"expires_days":7}).json()["pass"]["url"].replace("/p/","/api/public/")
        self.assertEqual(self.b.get(share).json()["item"],{"name":"Camera","brand":"Field"})
        copy=self.b.post(share+"/save").json()["item_id"]
        record=self.b.get("/api/items/"+copy+"?include=relationships").json()["item"]
        self.assertEqual((record["events"],record["attachments"]),([],[]))
        for eid in self.e:
            r=self.a.patch(self.path+"/events/"+eid,json={"attachment_ids":[]},headers=self.match())
            self.assertEqual(r.status_code,200,r.text);self.item=r.json()["item"]
        self.f["item"]=self.item
        archive=self.a.get(self.path+"/export.zip?lang=en");self.assertEqual(archive.status_code,200)
        verify_packet(archive.content,self.f,[r["id"] for r in self.item["events"]],[f["id"] for f in self.item["attachments"]],"en",private=True,graph={})

    def test_revision_conflict_and_export_snapshot_pin(self):
        a,b,c,d=self.d;x,y,z=self.e
        original_copy=items.copy_original
        edits=[]
        def change_once(src,out,size,digest):
            if not edits:
                r=self.a.patch(self.path+"/events/"+x,json={"attachment_ids":[]},headers=self.match())
                self.assertEqual(r.status_code,200,r.text);edits.append(r.json()["item"])
            return original_copy(src,out,size,digest)
        with patch.object(items,"copy_original",side_effect=change_once):
            r=self.packet([x],[b,a],include_relationships=True)
        self.assertEqual(r.status_code,200);verify_packet(r.content,self.f,[x],[b,a],"en")
        self.assertEqual(self.packet([x],[b,a],include_relationships=True).status_code,409)
        self.item=edits[0]
        verify_packet(self.packet([x],[b,a],include_relationships=True).content,self.f,[x],[b,a],"en",graph={})
        # Full archive also pins the relation graph before later edits.
        edits.clear()
        self.item=self.a.patch(self.path+"/events/"+x,json={"attachment_ids":[a,b,c]},headers=self.match()).json()["item"]
        self.f["item"]=self.item
        with patch.object(items,"copy_original",side_effect=change_once):
            r=self.a.get(self.path+"/export.zip?lang=en")
        self.assertEqual(r.status_code,200)
        verify_packet(r.content,self.f,[e["id"] for e in self.item["events"]],[f["id"] for f in self.item["attachments"]],"en",private=True)
