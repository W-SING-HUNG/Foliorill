"""Owner-scoped one-time item actions, exact revisions and atomic real outcomes."""
import concurrent.futures
from contextlib import closing
from datetime import datetime,timedelta,timezone
import os
import json
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from app.main import app
from app import db


class ItemActions(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        env=patch.dict(os.environ,FOLIORILL_DATA=temp.name,FOLIORILL_VERIFY_EMAIL="0",FOLIORILL_PUBLIC_ORIGIN="",FOLIORILL_SECURE_COOKIES="0")
        env.start();self.addCleanup(env.stop)
        self.a=TestClient(app);self.a.__enter__();self.addCleanup(self.a.__exit__,None,None,None)
        self.b=TestClient(app);self.addCleanup(self.b.close)
        self.guest=TestClient(app);self.addCleanup(self.guest.close)
        self.password="Synthetic follow-up test 2027!"
        for client,letter in ((self.a,"a"),(self.b,"b")):
            r=client.post("/api/auth/register",json={"email":letter+"@example.test","name":letter,"password":self.password});self.assertEqual(r.status_code,201,r.text)
        self.today=(datetime.now(timezone.utc)-timedelta(days=1)).date().isoformat()
        self.event={"title":"Actual repair visit","kind":"维修","date":self.today,"notes":"Actual reviewed result"}
        self.pdf=b"%PDF-1.4\n% private synthetic original\n%%EOF\n"
        self.include="?include=relationships,actions";self.count=0

    def head(self,revision,identity=False,key=None):
        self.count+=1
        return {"If-Match":'"'+revision+'"',"Idempotency-Key":key or f"{self.count:032x}","X-Foliorill-Locale":"en",**({"X-Foliorill-Response":"identity"} if identity else {})}

    def item(self,c=None,name="Camera"):
        r=(c or self.a).post("/api/items"+self.include,json={"name":name});self.assertEqual(r.status_code,201,r.text);return r.json()["item"]

    def path(self,iid):return "/api/items/"+iid
    def get(self,iid,c=None):
        r=(c or self.a).get(self.path(iid)+self.include);self.assertEqual(r.status_code,200,r.text);return r.json()["item"]
    def record(self,item,c=None):
        r=(c or self.a).post(self.path(item["id"])+"/events"+self.include,json=self.event);self.assertEqual(r.status_code,201,r.text);return r.json()["item"]
    def doc(self,item,c=None):
        r=(c or self.a).post(self.path(item["id"])+"/attachments"+self.include,files={"file":("original.pdf",self.pdf,"application/pdf")});self.assertEqual(r.status_code,201,r.text);return r.json()["item"]
    def create(self,item,value=None,heads=None,c=None):
        value=value or {"title":"Check the repair","due_on":"2027-02-01"};heads=heads or self.head(item["updated_at"])
        r=(c or self.a).post(self.path(item["id"])+"/actions"+self.include,json=value,headers=heads);self.assertEqual(r.status_code,201,r.text);return r.json()
    def change(self,item,aid,op,body,heads=None):
        r=self.a.post(self.path(item["id"])+"/actions/"+aid+"/"+op+self.include,json=body,headers=heads or self.head(item["updated_at"]));self.assertEqual(r.status_code,200,r.text);return r.json()
    def action(self,item,aid):return next(a for a in item["actions"] if a["id"]==aid)

    def test_collection_revalidation_tracks_private_summary_and_account(self):
        path="/api/items"+self.include
        def read(tag=None,client=None,target=path):
            return (client or self.a).get(target,headers={"If-None-Match":tag} if tag else {})
        empty=read();tag=empty.headers["etag"]
        self.assertEqual(read(tag,client=self.b).status_code,200)
        self.assertEqual(read(tag,client=self.guest).status_code,401)
        wrong=self.b.get("/api/auth/me").json()["user"]["id"]
        self.assertEqual(self.a.get(path,headers={"If-None-Match":tag,"X-Foliorill-Account-ID":wrong}).status_code,409)
        self.assertEqual(read(tag,target="/api/items").status_code,200)
        def changed(i,**expected):
            nonlocal tag
            reply=read(tag);self.assertEqual(reply.status_code,200);self.assertNotEqual(reply.headers["etag"],tag)
            listing=reply.json()["items"];row=next(x for x in listing if x["id"]==i["id"])
            for k,v in expected.items():self.assertEqual(row[k],v,k)
            tag=reply.headers["etag"]
            check=read('"old", W/'+tag);self.assertEqual((check.status_code,check.content),(304,b""))
            self.assertEqual(check.headers["etag"],tag);self.assertIn("no-store",check.headers["cache-control"])
        i=self.item();changed(i,event_count=0,attachment_count=0,open_action_count=0)
        i=self.record(i);changed(i,event_count=1)
        i=self.doc(i);changed(i,attachment_count=1)
        result=self.create(i);i=result["item"];changed(i,open_action_count=1,next_action_due="2027-02-01")
        i=self.change(i,result["action_id"],"cancel",{"cancelled_on":self.today})["item"]
        changed(i,open_action_count=0,next_action_due=None)
        # Imported/legacy updates can reuse a timestamp: the complete projection
        # still changes, and a different account's activity does not invalidate it.
        with closing(db.connection()) as conn,conn:
            conn.execute("UPDATE items SET category=? WHERE id=?",("Lighting",i["id"]))
        changed(i,category="Lighting")
        self.item(self.b);self.assertEqual(read(tag).status_code,304)
        self.assertEqual(self.a.delete(self.path(i["id"]),headers=self.head(i["updated_at"])).status_code,200)
        last=read(tag);self.assertEqual(last.status_code,200);self.assertEqual(last.json()["items"],[])

    def test_action_and_completion_text_canonical_across_runtimes(self):
        item=self.item();iid=item["id"];path=self.path(iid);actions=path+"/actions"
        # All code points in the union of Python strip and ECMAScript trim.
        edge="\t\n\v\f\r\x1c\x1d\x1e\x1f \x85\xa0\u1680"+''.join(chr(n) for n in range(0x2000,0x200b))+"\u2028\u2029\u202f\u205f\u3000\ufeff"
        raw=edge+"Cafe\u0301 👩\u200d🔧"+edge[::-1];canonical="Café 👩\u200d🔧"
        value={"title":raw,"due_on":"2027-02-01"};heads=self.head(item["updated_at"])
        saved=self.create(item,value,heads);current=saved["item"];aid=saved["action_id"];endpoint=actions+"/"+aid
        self.assertEqual(self.action(current,aid)["title"],canonical)
        self.assertEqual(self.create(item,{**value,"title":canonical},heads),{**saved,"replayed":True})
        # JSON escapes ensure a deliberately malformed Unicode scalar genuinely reaches the API.
        def send(method,url,body,current,identity=False):
            return self.a.request(method,url,content=json.dumps(body,ensure_ascii=True),headers={**self.head(current["updated_at"],identity),"Content-Type":"application/json"})
        def rejection(method,url,body,code,field,current,identity=False):
            r=send(method,url,body,current,identity)
            self.assertEqual(r.status_code,422,r.text);self.assertEqual((r.json()["code"],r.json()["field"]),(code,field))
            self.assertEqual(self.get(iid),current)
        invalids=[(edge,"TEXT_REQUIRED"),("a"*161,"TEXT_TOO_LONG_OR_INVALID")]
        invalids += [("before"+ch+"after","TEXT_TOO_LONG_OR_INVALID") for ch in ("\0","\x1c","\x7f","\x85","\u009f","\ud800","\udc00")]
        invalids += [("before"+ch+"after","TEXT_ONE_LINE") for ch in ("\t","\r","\n","\u2028","\u2029")]
        for title,code in invalids:
            rejection("POST",actions,{**value,"title":title},code,"title",current)
            rejection("PATCH",endpoint,{"title":title},code,"title",current)
        # Code-point, not UTF-16 or grapheme length, with meaningful ZWJ intact.
        exact="👩\u200d🔧"*53+"é"
        self.assertEqual(len(exact),160)
        edited=send("PATCH",endpoint+self.include,{"title":"\ufeff"+exact+"\x85"},current)
        self.assertEqual(edited.status_code,200,edited.text);current=edited.json()["item"];self.assertEqual(self.action(current,aid)["title"],exact)
        rejection("PATCH",endpoint,{"title":exact+"é"},"TEXT_TOO_LONG_OR_INVALID","title",current)
        identity={"title":raw,"due_on":"2026-01-01","status":"cancelled","source_event_id":None,"completion_event_id":None,"completed_on":None,"cancelled_on":"2026-02-01"}
        rejection("POST",actions,{**identity,"title":"x\ud800y"},"TEXT_TOO_LONG_OR_INVALID","title",current,True)
        h=self.head(current["updated_at"],True);prior=current
        r=self.a.post(actions,json=identity,headers=h);self.assertEqual(r.status_code,201,r.text);ack=r.json();current=self.get(iid)
        self.assertEqual(self.action(current,ack["entry_id"])["title"],canonical)
        self.assertEqual(self.a.post(actions,json={**identity,"title":canonical},headers=h).json(),{**ack,"replayed":True})
        self.assertEqual(ack["updated_at"],current["updated_at"])
        # The completion-only result gets exactly the same text contract, including multiline
        # detail. The ordinary history API retains its existing independent input semantics.
        notes=edge+"Cafe\u0301\r\nsecond\rthird\tlabel\u2028fourth\u2029fifth 👨\u200d🔧"+edge
        expected_notes="Café\nsecond\nthird\tlabel\u2028fourth\u2029fifth 👨\u200d🔧"
        result={**self.event,"kind":edge+"Syste\u0300me"+edge,"title":raw,"notes":notes}
        for field,bad,code in (("kind","x\u2029y","TEXT_ONE_LINE"),("title","x\u0085y","TEXT_TOO_LONG_OR_INVALID"),
                               ("notes","x\u0085y","TEXT_TOO_LONG_OR_INVALID"),("notes","x\ud800y","TEXT_TOO_LONG_OR_INVALID"),("notes","x\0y","TEXT_TOO_LONG_OR_INVALID")):
            rejection("POST",endpoint+"/complete",{"completed_on":self.today,"result_event":{**result,field:bad}},code,field,current)
        complete={"completed_on":self.today,"result_event":result};h=self.head(current["updated_at"])
        saved=self.change(current,aid,"complete",complete,h);current=saved["item"];eid=saved["result_event_id"]
        event=next(x for x in current["events"] if x["id"]==eid)
        expected_result={**result,"kind":"Système","title":canonical,"notes":expected_notes}
        self.assertEqual({k:event[k] for k in expected_result},expected_result)
        self.assertEqual(self.change(prior,aid,"complete",{"completed_on":self.today,"result_event":expected_result},h),{**saved,"replayed":True})
        self.assertEqual(self.action(current,aid)["completion_event_id"],eid)
        # An explicitly blank kind still uses the established record default.
        fresh=self.create(current)["item"];other=next(a for a in fresh["actions"] if a["status"]=="open")
        closed=self.change(fresh,other["id"],"complete",{"completed_on":self.today,"result_event":{**self.event,"kind":edge,"notes":edge}})
        event=next(x for x in closed["item"]["events"] if x["id"]==closed["result_event_id"]);self.assertEqual((event["kind"],event["notes"]),("记录",""))
        # Ordinary new generic history now uses the same portable contract; an explicitly
        # restored historical record retains its exact old value on a later unrelated edit.
        legacy={**self.event,"title":"\ufeffLegacy title\ufeff"}
        r=self.a.post(path+"/events"+self.include,json=legacy);self.assertEqual(r.status_code,201,r.text)
        self.assertIn("Legacy title",[ev["title"] for ev in r.json()["item"]["events"]])
        current=r.json()["item"];heads={**self.head(current["updated_at"]),"X-Foliorill-Archive-Values":"exact"}
        r=self.a.post(path+"/events"+self.include,json=legacy,headers=heads);self.assertEqual(r.status_code,201,r.text)
        current=r.json()["item"];event=next(ev for ev in current["events"] if ev["title"]==legacy["title"])
        r=self.a.patch(path+"/events/"+event["id"]+self.include,json={"title":event["title"],"notes":"Edited notes"},headers=self.head(current["updated_at"]));self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(next(ev for ev in r.json()["item"]["events"] if ev["id"]==event["id"])["title"],legacy["title"])
        print("Passed action and ordinary Unicode canonical titles, identity replays, atomic completion, controls, scalar limits and exact restored history.")

    def test_atomic_completion_reopen_cascade_and_owner_guards(self):
        item=self.doc(self.record(self.item()));iid=item["id"];source=item["events"][0]["id"];doc=item["attachments"][0]["id"]
        other=self.record(self.item(self.b),self.b);same_owner=self.record(self.item());other_id=other["events"][0]["id"]
        for bad in (other_id,same_owner["events"][0]["id"],"a"*32):
            r=self.a.post(self.path(iid)+"/actions",json={"title":"Not saved","due_on":"2027-03-01","source_event_id":bad},headers=self.head(item["updated_at"]));self.assertEqual(r.status_code,422,r.text);self.assertEqual(r.json()["code"],"ACTION_LINK_INVALID")
        self.assertEqual(self.get(iid),item)
        self.assertEqual(self.b.post(self.path(iid)+"/actions",json={"title":"Other","due_on":"2027-02-01"},headers=self.head(item["updated_at"])).status_code,404)
        value={"title":"Check the repair","due_on":"2027-02-01","source_event_id":source};heads=self.head(item["updated_at"])
        created=self.create(item,value,heads);current=created["item"];aid=current["actions"][0]["id"];endpoint=self.path(iid)+"/actions/"+aid
        self.assertEqual(self.create(item,value,heads),{**created,"replayed":True})
        self.assertNotIn("actions",self.a.get(self.path(iid)).json()["item"])
        self.assertNotIn("actions",self.a.get(self.path(iid)+"?include=relationships").json()["item"])
        self.assertEqual(self.a.patch(endpoint,json={"due_on":"2027-04-01"}).status_code,428)
        r=self.a.patch(endpoint+self.include,json={"due_on":"2027-04-01"},headers=self.head(current["updated_at"]));self.assertEqual(r.status_code,200,r.text);current=r.json()["item"]
        self.assertEqual(self.action(current,aid)["source_event_id"],source)
        # Invalid result material or a stale version creates neither history nor action completion.
        invalid={"completed_on":self.today,"result_event":{**self.event,"attachment_ids":["a"*32]}}
        r=self.a.post(endpoint+"/complete",json=invalid,headers=self.head(current["updated_at"]));self.assertEqual(r.status_code,422);self.assertEqual(r.json()["code"],"EVENT_ATTACHMENTS_INVALID")
        self.assertEqual(self.get(iid),current)
        future_date=(datetime.now(timezone.utc)+timedelta(days=3)).date().isoformat()
        r=self.a.post(endpoint+"/cancel",json={"cancelled_on":future_date},headers=self.head(current["updated_at"]));self.assertEqual(r.status_code,422);self.assertEqual(r.json()["code"],"ACTION_RESOLVED_DATE_FUTURE")
        completed={"completed_on":self.today,"result_event":{**self.event,"attachment_ids":[doc]}};close_head=self.head(current["updated_at"])
        result=self.change(current,aid,"complete",completed,close_head);closed=result["item"];action=self.action(closed,aid)
        self.assertEqual(action["status"],"completed");self.assertEqual(action["completed_on"],self.today);self.assertIsNone(action["cancelled_on"])
        new_event=next(e for e in closed["events"] if e["id"]==action["completion_event_id"]);self.assertNotEqual(new_event["id"],source);self.assertEqual(new_event["attachment_ids"],[doc])
        self.assertEqual(len(closed["events"]),2);self.assertEqual(result["action_id"],aid);self.assertEqual(result["committed_revision"],closed["updated_at"]);self.assertEqual(result["result_event_id"],new_event["id"]);self.assertEqual(self.change(current,aid,"complete",completed,close_head),{**result,"replayed":True})
        self.assertEqual(self.a.patch(endpoint,json={"title":"No hidden past edit"},headers=self.head(closed["updated_at"])).status_code,409)
        opened=self.change(closed,aid,"reopen",{})["item"];self.assertEqual(self.action(opened,aid)["status"],"open");self.assertEqual(len(opened["events"]),2)
        self.assertIsNone(self.action(opened,aid)["completion_event_id"]);self.assertIsNone(self.action(opened,aid)["completed_on"])
        # A late old completion acknowledgement after a reopen is a replay, not a second outcome.
        replay=self.change(current,aid,"complete",completed,close_head);self.assertTrue(replay["replayed"]);self.assertEqual(replay["item"],opened);self.assertEqual(replay["committed_revision"],result["committed_revision"]);self.assertNotEqual(replay["item"]["updated_at"],replay["committed_revision"]);self.assertEqual(replay["result_event_id"],new_event["id"])
        again=self.change(opened,aid,"complete",{"completed_on":self.today,"completion_event_id":source})["item"]
        self.assertEqual(self.action(again,aid)["source_event_id"],source);self.assertEqual(self.action(again,aid)["completion_event_id"],source)
        # The old event delete endpoint has no action opt-in. Both nulling FK actions run,
        # retaining the action and its resolved date, even if both links refer to this event.
        self.assertEqual(self.a.delete(self.path(iid)+"/events/"+source,headers=self.head(again["updated_at"])).status_code,200)
        cleared=self.get(iid);a=self.action(cleared,aid);self.assertIsNone(a["source_event_id"]);self.assertIsNone(a["completion_event_id"]);self.assertEqual(a["completed_on"],self.today);self.assertEqual(a["status"],"completed")
        self.assertEqual(len(cleared["events"]),1);self.assertEqual(self.a.get(self.path(iid)+"/attachments/"+doc).content,self.pdf)
        self.assertEqual(self.a.delete(self.path(iid)+"/events/"+new_event["id"],headers=self.head(cleared["updated_at"])).status_code,200)
        cleared=self.get(iid);late=self.change(current,aid,"complete",completed,close_head)
        self.assertEqual(late["result_event_id"],new_event["id"]);self.assertEqual(late["committed_revision"],result["committed_revision"]);self.assertEqual(late["item"],cleared);self.assertEqual(cleared["events"],[])
        self.assertEqual(self.a.delete(endpoint,headers=self.head(again["updated_at"])).status_code,412)
        removed=self.a.delete(endpoint+self.include,headers=self.head(cleared["updated_at"])).json()["item"]
        self.assertEqual(removed["actions"],[]);self.assertEqual(removed["events"],cleared["events"]);self.assertEqual(removed["attachments"],cleared["attachments"])
        self.assertEqual(self.a.post(self.path(iid)+"/actions",json=value,headers=heads).status_code,410)
        with closing(db.connection()) as c:self.assertIsNone(c.execute("PRAGMA foreign_key_check").fetchone())

    def test_identity_durable_receipts_and_concurrent_transition(self):
        item=self.record(self.item());iid=item["id"];eid=item["events"][0]["id"];path=self.path(iid)+"/actions"
        value={"title":"Historical action","due_on":"2026-10-01","status":"completed","source_event_id":eid,"completion_event_id":eid,"completed_on":"2077-01-01","cancelled_on":None}
        identity=self.head(item["updated_at"],True);r=self.a.post(path,json=value,headers=identity);self.assertEqual(r.status_code,201,r.text);ack=r.json()
        self.assertEqual(set(ack),{"accepted","item_id","entry_id","updated_at","replayed"});self.assertFalse(ack["replayed"])
        current=self.get(iid);self.assertEqual(current["updated_at"],ack["updated_at"]);self.assertEqual(self.action(current,ack["entry_id"])["completed_on"],"2077-01-01")
        self.assertEqual(self.a.post(path,json={**value,"completion_event_id":None},headers=identity).status_code,409)
        changed=self.a.patch(self.path(iid)+self.include,json={"model":"Updated elsewhere"}).json()["item"]
        self.assertEqual(self.a.post(path,json=value,headers=identity).json(),{**ack,"replayed":True})
        self.assertEqual(self.a.post(path,json=value,headers={**identity,"If-Match":'"'+changed["updated_at"]+'"'}).status_code,409)
        self.assertEqual(len(changed["events"]),1)
        open_action=self.create(changed)["item"];aid=next(a["id"] for a in open_action["actions"] if a["status"]=="open")
        endpoint=path+"/"+aid
        requests=[("complete",{"completed_on":self.today,"result_event":self.event},self.head(open_action["updated_at"])),("cancel",{"cancelled_on":self.today},self.head(open_action["updated_at"]))]
        def call(job):op,b,h=job;return self.a.post(endpoint+"/"+op+self.include,json=b,headers=h)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(call,requests))
        self.assertEqual(sorted(r.status_code for r in results),[200,412]);once=self.get(iid);a=self.action(once,aid)
        self.assertEqual(len(once["events"]),2 if a["status"]=="completed" else 1)
        self.assertEqual(self.a.delete(path+"/"+ack["entry_id"],headers=self.head(once["updated_at"])).status_code,200)
        self.assertEqual(self.a.post(path,json=value,headers=identity).status_code,410)
        with closing(db.connection()) as c,c:c.execute("UPDATE item_action_receipts SET expires_at=unixepoch()-1 WHERE item_id=? AND request_key=?",(iid,identity["Idempotency-Key"]))
        self.assertEqual(self.a.post(path,json=value,headers=identity).status_code,412)
        self.assertEqual(len(self.get(iid)["actions"]),1)
        # Parent deletion removes both persistent and ordinary receipts.
        self.assertEqual(self.a.delete(self.path(iid)).status_code,200)
        with closing(db.connection()) as c:self.assertEqual(c.execute("SELECT count(*) FROM item_action_receipts WHERE item_id=?",(iid,)).fetchone()[0],0)

    def test_private_civil_pages_archived_pause_and_capacity(self):
        i1=self.item(name="Mine");i2=self.item(name="Archived");foreign=self.item(self.b,name="Other owner")
        current=i1
        for n in range(53):
            current=self.create(current,{"title":"Private task "+str(n),"due_on":["2026-12-30","2027-01-01","2027-01-02"][n%3]})["item"]
        i2=self.create(i2,{"title":"Paused title","due_on":"2026-12-30"})["item"]
        foreign=self.create(foreign,{"title":"Other private title","due_on":"2026-12-30"},c=self.b)["item"]
        i2=self.a.post(self.path(i2["id"])+"/archive"+self.include,json={"archived":True,"expected_updated_at":i2["updated_at"]}).json()["item"]
        self.assertEqual(i2["actions"][0]["status"],"open")
        path="/api/items/next-actions?today=2027-01-01";page=self.a.get(path).json();self.assertEqual((page["total"],page["next_offset"]),(53,50));self.assertEqual(set(page),{"actions","total","counts","next_offset"});self.assertEqual(page["counts"],{"overdue":18,"today":18,"upcoming":17})
        p2=self.a.get(path+"&offset=50").json();self.assertEqual(len(p2["actions"]),3);self.assertIsNone(p2["next_offset"])
        self.assertEqual(len({a["id"] for a in [*page["actions"],*p2["actions"]]}),53)
        self.assertTrue(all(a["item"]["id"]==i1["id"] for a in page["actions"]))
        for w,n in page["counts"].items():self.assertEqual(self.a.get(path+"&window="+w).json()["total"],n)
        self.assertEqual(self.a.get(path+"&limit=51").status_code,422);self.assertEqual(self.guest.get(path).status_code,401)
        summary=self.a.get("/api/items?include=actions").json()["items"]
        self.assertEqual(next(r for r in summary if r["id"]==i2["id"])["open_action_count"],1);self.assertNotIn("Paused title",str(summary))
        self.assertNotIn("action_count",self.a.get("/api/items").json()["items"][0]);self.assertNotIn("Private task",str(summary))
        i2=self.a.post(self.path(i2["id"])+"/archive"+self.include,json={"archived":False,"expected_updated_at":i2["updated_at"]}).json()["item"]
        self.assertEqual(self.a.get(path).json()["total"],54);self.assertEqual(i2["actions"][0]["due_on"],"2026-12-30")
        # Enforce the real limit without a slow API loop: the extra rows are synthetic metadata.
        with closing(db.connection()) as c,c:
            c.executemany("INSERT INTO item_actions(id,item_id,title,due_on,status,created_at) VALUES(?,?,?,'2027-01-01','open',?)",[(f"{90000+n:032x}",i1["id"],"Bounded",current["updated_at"]) for n in range(447)])
        r=self.a.post(self.path(i1["id"])+"/actions",json={"title":"No overflow","due_on":"2027-01-01"},headers=self.head(current["updated_at"]));self.assertEqual(r.status_code,409);self.assertEqual(r.json()["code"],"ACTION_CAPACITY")
        self.assertEqual(len(self.get(i1["id"])["actions"]),500)

    def test_two_maximum_accounts_real_scope_and_account_limit(self):
        stamp="2026-11-13T00:00:00.000000Z";owners=[self.a.get("/api/auth/me").json()["user"]["id"],self.b.get("/api/auth/me").json()["user"]["id"]]
        samples=[]
        for n,owner in enumerate(owners):
            prefix=8_000_000_000+n*1_000_000
            ids=[f"{prefix+j:032x}" for j in range(1000)]
            with closing(db.connection()) as c,c:
                c.executemany("INSERT INTO items(id,owner_id,name,created_at,updated_at) VALUES(?,?,?,?,?)",[(iid,owner,"Synthetic maximum",stamp,stamp) for iid in ids])
                c.executemany("INSERT INTO item_actions(id,item_id,title,due_on,status,created_at) VALUES(?,?,?,?,'open',?)",[(f"{prefix+10000+j*500+k:032x}",ids[j],"🔧"*160,"2026-12-31" if k%2 else "2027-01-01",stamp) for j in range(10) for k in range(500)])
            result=self.a.get("/api/items/next-actions?today=2027-01-01");self.assertEqual(result.status_code,200,result.text);data=result.json()
            self.assertEqual(data["total"],5000);self.assertEqual(data["counts"],{"overdue":2500,"today":2500,"upcoming":0});self.assertEqual(len(data["actions"]),50)
            samples.append(data)
        self.assertEqual(samples[0],samples[1])
        far=self.a.get("/api/items/next-actions?today=2027-01-01&offset=4950").json();self.assertEqual(len(far["actions"]),50);self.assertIsNone(far["next_offset"])
        empty=self.get(f"{8_000_000_010:032x}");self.assertEqual(empty["actions"],[])
        response=self.a.post(self.path(empty["id"])+"/actions",json={"title":"Cannot exceed account limit","due_on":"2027-01-02"},headers=self.head(empty["updated_at"]))
        self.assertEqual(response.status_code,409);self.assertEqual(response.json()["code"],"ACCOUNT_ACTION_CAPACITY")
        self.assertEqual(self.get(empty["id"]),empty)
        summary=self.a.get("/api/items?include=actions").json()["items"];self.assertEqual(len(summary),1000);self.assertEqual(sum(x["action_count"] for x in summary),5000);self.assertNotIn("🔧",str(summary))

if __name__=="__main__":unittest.main()
