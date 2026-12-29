"""An account-wide records ceiling is enforced within inventory write transactions."""
import os,tempfile,unittest,concurrent.futures
from uuid import uuid4
from contextlib import closing
from unittest.mock import patch
from fastapi.testclient import TestClient
from app.main import app
from app import db,items

class EventQuota(unittest.TestCase):
    def test_account_ceiling_is_atomic_and_private(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{"FOLIORILL_DATA":d,"FOLIORILL_PUBLIC_ORIGIN":"","FOLIORILL_VERIFY_EMAIL":"0","FOLIORILL_SECURE_COOKIES":"0"}):
            with TestClient(app) as a,TestClient(app) as b:
                for c,n in ((a,"owner"),(b,"other")):
                    self.assertEqual(c.post("/api/auth/register",json={"email":n+"@example.test","name":n,"password":"Cedar and stone 2027!"}).status_code,201)
                uid=a.get("/api/auth/me").json()["user"]["id"]
                paths=["/api/items/"+a.post("/api/items",json={"name":n}).json()["item"]["id"]+"/events" for n in ("A","B")]
                other="/api/items/"+b.post("/api/items",json={"name":"other"}).json()["item"]["id"]+"/events"
                stamp="2027-01-01T00:00:00Z"; first_id=None; first_event=None
                with closing(db.connection()) as c,c:
                    for i in range(10):
                        k=uuid4().hex
                        c.execute("INSERT INTO items(id,owner_id,name,created_at,updated_at) VALUES(?,?,?,?,?)",(k,uid,"test drawer",stamp,stamp))
                        rows=[(uuid4().hex,k,"维修","Example","2027-01-01","",stamp) for _ in range(500)]
                        c.executemany("INSERT INTO item_events VALUES(?,?,?,?,?,?,?)",rows)
                        if first_id is None:first_id=k;first_event=rows[0][0]
                data={"title":"New service","date":"2027-02-10"}
                denied=a.post(paths[0],json=data)
                self.assertEqual(denied.status_code,409);self.assertIn("5000",denied.json()["detail"])
                self.assertEqual(a.delete("/api/items/"+first_id+"/events/"+first_event).status_code,200)
                with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                    result=list(pool.map(lambda p:a.post(p,json=data).status_code,paths))
                self.assertEqual(sorted(result),[201,409])
                self.assertEqual(b.post(other,json=data).status_code,201)
                with closing(db.connection()) as c:
                    self.assertEqual(c.execute("SELECT count(*) FROM item_events e JOIN items i ON e.item_id=i.id WHERE i.owner_id=?",(uid,)).fetchone()[0],items.MAX_ACCOUNT_EVENTS)
                    self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(),[])
