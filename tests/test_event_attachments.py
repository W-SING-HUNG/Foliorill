"""Private service-record relationships and exact, resumable child identities."""
import concurrent.futures
import os
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

from fastapi.testclient import TestClient
from app.main import app
from app import db, items


class RecordAttachments(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        env=patch.dict(os.environ,FOLIORILL_DATA=temp.name,FOLIORILL_VERIFY_EMAIL="0",FOLIORILL_PUBLIC_ORIGIN="",FOLIORILL_SECURE_COOKIES="0")
        env.start();self.addCleanup(env.stop)
        self.a=TestClient(app);self.a.__enter__();self.addCleanup(self.a.__exit__,None,None,None)
        self.b=TestClient(app);self.addCleanup(self.b.close)
        self.guest=TestClient(app);self.addCleanup(self.guest.close)
        self.secret="Synthetic folio recovery 2027!"
        for c,letter in ((self.a,"a"),(self.b,"b")):
            response=c.post("/api/auth/register",json={"email":letter+"@example.test","name":letter,"password":self.secret})
            self.assertEqual(response.status_code,201,response.text)
        self.event={"date":"2026-11-13","kind":"维修","title":"Identical repair record","notes":"Same reviewed values"}

    def new(self,c=None,name="Camera"):
        response=(c or self.a).post("/api/items?include=relationships",json={"name":name})
        self.assertEqual(response.status_code,201,response.text)
        return response.json()["item"]

    def detail(self,iid,c=None):
        response=(c or self.a).get(f"/api/items/{iid}?include=relationships")
        self.assertEqual(response.status_code,200,response.text)
        return response.json()["item"]

    def headers(self,revision,key):
        return {"If-Match":'"'+revision+'"',"Idempotency-Key":f"{key:032x}","X-Foliorill-Response":"identity","X-Foliorill-Locale":"en"}

    def upload(self,iid,revision,key,n):
        path=f"/api/items/{iid}/attachments?include=relationships"
        content=f"%PDF-1.4\n% original {n:02d}\n%%EOF\n".encode()
        file={"file":("same.pdf",content,"application/pdf")}
        headers=self.headers(revision,key)
        r=self.a.post(path,files=file,headers=headers)
        self.assertEqual(r.status_code,201,r.text)
        ack=r.json();self.assertEqual(set(ack),{"accepted","item_id","entry_id","updated_at","replayed"});self.assertFalse(ack["replayed"])
        self.assertEqual(ack["item_id"],iid)
        self.assertEqual(self.a.post(path,files=file,headers=headers).json(),{**ack,"replayed":True})
        self.assertEqual(self.a.get(f"/api/items/{iid}/attachments/{ack['entry_id']}").content,content)
        return ack,content,file,headers

    def test_exact_relationships_with_duplicates_and_replayed_identity(self):
        caps=self.a.get("/api/items").json()["capabilities"]
        self.assertTrue(caps["event_attachment_links"] and caps["restore_identity_receipts"])
        item=self.new();iid=item["id"];path="/api/items/"+iid;rev=item["updated_at"]
        attachments=[]
        for n in range(12):
            evidence=self.upload(iid,rev,100+n,n);attachments.append(evidence);rev=evidence[0]["updated_at"]
        self.assertEqual(len({a[0]["entry_id"] for a in attachments}),12)
        self.assertEqual(len({len(a[1]) for a in attachments}),1)
        self.assertEqual(len({a[1] for a in attachments}),12)
        mapped={};events=[]
        for n,a in enumerate(reversed(attachments)):
            body={**self.event,"attachment_ids":[a[0]["entry_id"]]};headers=self.headers(rev,200+n)
            reply=self.a.post(path+"/events?include=relationships",json=body,headers=headers)
            self.assertEqual(reply.status_code,201,reply.text);ack=reply.json()
            self.assertEqual(set(ack),{"accepted","item_id","entry_id","updated_at","replayed"});self.assertFalse(ack["replayed"])
            mapped[ack["entry_id"]]=body["attachment_ids"];events.append((ack,body,headers));rev=ack["updated_at"]
        self.assertEqual(len(mapped),12)
        current=self.detail(iid)
        self.assertEqual(current["updated_at"],rev);self.assertEqual({e["id"]:e["attachment_ids"] for e in current["events"]},mapped)
        self.assertEqual(len({(e["date"],e["kind"],e["title"],e["notes"]) for e in current["events"]}),1)
        for e in self.a.get(path).json()["item"]["events"]:self.assertNotIn("attachment_ids",e)
        for e in self.a.get("/api/items").json()["items"]:self.assertNotIn("events",e)
        self.assertEqual(self.b.get(path+"?include=relationships").status_code,404)
        self.assertEqual(self.guest.get(path+"?include=relationships").status_code,401)
        # A long interruption and subsequent edits cannot change the original acknowledgement.
        with closing(db.connection()) as c,c:
            c.execute("UPDATE item_import_batches SET created_at='2000-01-01T00:00:00Z' WHERE batch_id LIKE 'event:%'")
        newer=self.a.patch(path+"?include=relationships",json={"brand":"Change after restore"}).json()["item"]
        self.assertEqual({e["id"]:e["attachment_ids"] for e in newer["events"]},mapped)
        ack,body,heads=events[0]
        self.assertEqual(self.a.post(path+"/events",json=body,headers=heads).json(),{**ack,"replayed":True})
        self.assertEqual(self.a.post(path+"/events",json=body,headers={**heads,"If-Match":'"'+newer["updated_at"]+'"'}).status_code,409)
        self.assertEqual(self.a.post(path+"/events",json=body,headers={k:v for k,v in heads.items() if k!="X-Foliorill-Response"}).status_code,409)
        a,_,file,ah=attachments[0]
        self.assertEqual(self.a.post(path+"/attachments",files=file,headers=ah).json(),{**a,"replayed":True})
        self.assertEqual(self.a.post(path+"/attachments",files=file,headers={**ah,"If-Match":'"'+newer["updated_at"]+'"'}).status_code,409)
        self.assertEqual(self.a.post(path+"/attachments",files=file,headers={"Idempotency-Key":ah["Idempotency-Key"]}).status_code,409)
        # Unrelated edits, archive and ordinary writes return the full opt-in graph.
        archived=self.a.post(path+"/archive?include=relationships",json={"archived":True,"expected_updated_at":newer["updated_at"]}).json()["item"]
        self.assertEqual({e["id"]:e["attachment_ids"] for e in archived["events"]},mapped)
        aid=attachments[0][0]["entry_id"]
        self.assertEqual(self.a.delete(path+"/attachments/"+aid,headers={"If-Match":'"'+rev+'"'}).status_code,412)
        removed=self.a.delete(path+"/attachments/"+aid+"?include=relationships",headers={"If-Match":'"'+archived["updated_at"]+'"'}).json()["item"]
        self.assertEqual(len(removed["events"]),12);self.assertEqual(len(removed["attachments"]),11)
        self.assertEqual({e["id"]:e["attachment_ids"] for e in removed["events"]},{k:[x for x in v if x!=aid] for k,v in mapped.items()})
        self.assertEqual(self.a.post(path+"/attachments",files=file,headers=ah).status_code,410)
        with closing(db.connection()) as c,c:c.execute("UPDATE item_receipt_uploads SET expires_at=unixepoch()-1 WHERE item_id=? AND upload_key=?",(iid,ah["Idempotency-Key"]))
        self.assertEqual(self.a.post(path+"/attachments",files=file,headers=ah).status_code,412)
        removed=self.a.delete(path+"/events/"+ack["entry_id"]+"?include=relationships",headers={"If-Match":'"'+removed["updated_at"]+'"'}).json()["item"]
        self.assertEqual(len(removed["attachments"]),11);self.assertEqual(len(removed["events"]),11)
        # Aged deletion receipt is retired, but the original parent revision is stale.
        self.assertEqual(self.a.post(path+"/events",json=body,headers=heads).status_code,412)
        with closing(db.connection()) as c:
            self.assertIsNone(c.execute("PRAGMA foreign_key_check").fetchone())
            self.assertEqual(c.execute("SELECT count(*) FROM item_event_attachments WHERE item_id=?",(iid,)).fetchone()[0],sum(len(e["attachment_ids"]) for e in removed["events"]))

    def test_atomic_link_edits_stale_cross_item_and_cascade(self):
        one=self.new();other_item=self.new();stranger=self.new(self.b);iid=one["id"];path="/api/items/"+iid
        a,*_=self.upload(iid,one["updated_at"],401,1);b,*_=self.upload(iid,a["updated_at"],402,2)
        aid,bid=a["entry_id"],b["entry_id"];rev=b["updated_at"]
        outside,*_=self.upload(other_item["id"],other_item["updated_at"],403,3)
        file={"file":("same.pdf",b"%PDF-1.4\n% private foreign\n%%EOF\n","application/pdf")}
        foreign=self.b.post(f"/api/items/{stranger['id']}/attachments",files=file).json()["item"]["attachments"][0]["id"]
        for invalid in (None,[aid,aid],["bad"],[outside["entry_id"]],[foreign],[aid,bid]*7):
            r=self.a.post(path+"/events",json={**self.event,"attachment_ids":invalid},headers={"If-Match":'"'+rev+'"',"Idempotency-Key":"a"*32,"X-Foliorill-Locale":"en"})
            self.assertEqual(r.status_code,422,r.text)
        self.assertEqual(self.a.post(path+"/events",json={**self.event,"attachment_ids":[aid]}).status_code,428)
        self.assertEqual(self.detail(iid)["updated_at"],rev);self.assertEqual(self.detail(iid)["events"],[])
        self.assertEqual(self.b.post(path+"/events",json={**self.event,"attachment_ids":[aid]},headers={"If-Match":'"'+rev+'"'}).status_code,404)
        created=self.a.post(path+"/events?include=relationships",json={**self.event,"attachment_ids":[bid,aid]},headers={"If-Match":'"'+rev+'"'})
        self.assertEqual(created.status_code,201,created.text);new=created.json()["item"];e=new["events"][0];endpoint=path+"/events/"+e["id"]
        self.assertEqual(e["attachment_ids"],sorted([aid,bid]));stamp=new["updated_at"]
        invalid=self.a.patch(endpoint,json={"title":"Should not save","attachment_ids":[foreign]},headers={"If-Match":'"'+stamp+'"'})
        self.assertEqual(invalid.status_code,422);self.assertEqual(self.detail(iid),new)
        edited=self.a.patch(endpoint+"?include=relationships",json={"title":"Text edit"},headers={"If-Match":'"'+stamp+'"'}).json()["item"]
        self.assertEqual(edited["events"][0]["attachment_ids"],sorted([aid,bid]))
        self.assertEqual(self.a.patch(endpoint,json={"attachment_ids":[]},headers={"If-Match":'"'+stamp+'"'}).status_code,412)
        cleared=self.a.patch(endpoint+"?include=relationships",json={"attachment_ids":[]},headers={"If-Match":'"'+edited["updated_at"]+'"'}).json()["item"]
        self.assertEqual(cleared["events"][0]["attachment_ids"],[]);self.assertEqual(len(cleared["attachments"]),2)
        fresh=self.a.patch(endpoint+"?include=relationships",json={"attachment_ids":[aid]},headers={"If-Match":'"'+cleared["updated_at"]+'"'}).json()["item"]
        again=self.a.patch(endpoint+"?include=relationships",json={"attachment_ids":[aid]},headers={"If-Match":'"'+fresh["updated_at"]+'"'}).json()["item"]
        self.assertEqual(again["updated_at"],fresh["updated_at"])
        # Deleting an account cannot cascade across a shared-looking filename.
        r=self.a.request("DELETE","/api/auth/account",json={"password":self.secret,"confirm":True})
        self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json(),{"ok":True})
        self.assertEqual(self.b.get(f"/api/items/{stranger['id']}/attachments/{foreign}").content,file["file"][1])
        with closing(db.connection()) as c:self.assertEqual(c.execute("SELECT count(*) FROM item_event_attachments").fetchone()[0],0)

    def test_guarded_parent_import_exact_initial_revisions_and_no_guessing(self):
        root="/api/items/import";p={"import_id":"a"*32,"require_empty":True,"expected_ids":[],"rows":[{"name":"Same"},{"name":"Same"}]}
        replay=self.a.post(root,json={**p,"replay_only":True},headers={"X-Foliorill-Locale":"en"});self.assertEqual(replay.status_code,409);self.assertEqual(replay.json()["code"],"RESTORE_BATCH_RECEIPT_MISSING")
        self.assertEqual(self.a.get("/api/items").json()["items"],[])
        response=self.a.post(root,json=p);self.assertEqual(response.status_code,200,response.text);ack=response.json()
        self.assertEqual(set(ack),{"ids","revisions","imported","replayed"});self.assertEqual(ack["imported"],2);self.assertFalse(ack["replayed"])
        for iid,rev in zip(ack["ids"],ack["revisions"]):self.assertEqual(self.detail(iid)["updated_at"],rev)
        self.a.patch("/api/items/"+ack["ids"][0],json={"brand":"Changed"})
        self.assertEqual(self.a.post(root,json={**p,"replay_only":True}).json(),{**ack,"replayed":True})
        invalid={"import_id":"b"*32,"expected_ids":[ack["ids"][0]],"rows":[{"name":"Same"}]}
        self.assertEqual(self.a.post(root,json=invalid).status_code,409)
        self.assertEqual(len(self.a.get("/api/items").json()["items"]),2)
        self.assertEqual(self.a.post(root,json={**p,"expected_ids":ack["ids"]}).status_code,409)
        self.assertEqual(self.b.post(root,json={**p,"replay_only":True}).status_code,409)
        # Two concurrent new batches cannot both accept the same guarded collection.
        jobs=[{"import_id":k*32,"expected_ids":list(reversed(ack["ids"])),"rows":[{"name":"Same"}]} for k in "cd"]
        def post(candidate):return self.a.post(root,json=candidate)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(post,jobs))
        self.assertEqual(sorted(r.status_code for r in results),[200,409]);self.assertEqual(len(self.a.get("/api/items").json()["items"]),3)
        # The legacy shape and signature are still valid with no expected IDs.
        legacy={"import_id":"e"*32,"rows":[{"name":"Legacy"}]};r=self.b.post(root,json=legacy)
        self.assertEqual(set(r.json()),{"ids","imported","replayed"});self.assertEqual(self.b.post(root,json=legacy).json(),{**r.json(),"replayed":True})
