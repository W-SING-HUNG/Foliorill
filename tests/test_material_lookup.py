"""Private library material lookup: literal terms, scoped results and live data."""
import os
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

from fastapi.testclient import TestClient
from app.main import app
from app.db import connection

ORIGIN = "https://materials.example.test"
EN = {"X-Foliorill-Locale": "en"}
PDF = b"%PDF-1.4\n% synthetic material lookup\n%%EOF\n"
ENDPOINT = "/api/items/lookup-materials"


class Materials(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {
            "FOLIORILL_DATA": self.directory.name,
            "FOLIORILL_PUBLIC_ORIGIN": ORIGIN,
            "FOLIORILL_VERIFY_EMAIL": "0",
        })
        self.env.start()
        self.owner = TestClient(app, base_url=ORIGIN)
        self.owner.__enter__()
        self.other = TestClient(app, base_url=ORIGIN)
        self.guest = TestClient(app, base_url=ORIGIN)
        self.owner_id = self.register(self.owner,"owner")
        self.other_id = self.register(self.other,"other")

    def tearDown(self):
        self.other.close()
        self.guest.close()
        self.owner.__exit__(None,None,None)
        self.env.stop()
        self.directory.cleanup()

    def register(self, client, name):
        response=client.post("/api/auth/register",json={"name":name,"email":name+"@example.test","password":"Synthetic materials check 2027!"})
        self.assertEqual(response.status_code,201,response.text)
        return response.json()["user"]["id"]

    def record(self, client, **values):
        response=client.post("/api/items",json={"name":"Camera","brand":"Field","merchant":"North Camera",
            "serial":"PRIVATE-CAMERA-ID","notes":"PRIVATE-ITEM-NOTE","purchased_on":"2026-03-04",**values})
        self.assertEqual(response.status_code,201,response.text)
        return response.json()["item"]

    def event(self,client,iid,title,notes="",kind="维修",date="2026-04-02"):
        response=client.post("/api/items/"+iid+"/events",json={"title":title,"notes":notes,"kind":kind,"date":date})
        self.assertEqual(response.status_code,201,response.text)
        return response.json()["item"]

    def attach(self,client,iid,filename,payload=PDF):
        response=client.post("/api/items/"+iid+"/attachments",files={"file":(filename,payload,"application/pdf")})
        self.assertEqual(response.status_code,201,response.text)
        return response.json()["item"]

    def lookup(self,q,**values):
        response=self.owner.post(ENDPOINT,json={"query":q,**values},headers=EN)
        self.assertEqual(response.status_code,200,response.text)
        self.assertIn("no-store",response.headers.get("Cache-Control",""))
        return response.json()

    def test_private_material_scope_and_fresh_deletion(self):
        a=self.record(self.owner)
        b=self.record(self.owner,name="Old camera")
        c=self.record(self.other,name="Other household")
        active=self.attach(self.owner,a["id"],"ECL-4972_%_invoice.pdf")
        aid=active["attachments"][0]["id"]
        b=self.attach(self.owner,b["id"],"RV-2061.pdf")
        archived=self.owner.post("/api/items/"+b["id"]+"/archive",json={"archived":True,"expected_updated_at":b["updated_at"]})
        self.assertEqual(archived.status_code,200,archived.text)
        self.attach(self.other,c["id"],"ECL-4972_%_invoice.pdf")
        updated=self.event(self.owner,a["id"],"Repair order R-108","复位对焦导轨\nPRIVATE-HISTORY-ONLY")
        event=updated["events"][0]
        self.event(self.other,c["id"],"Other work","复位对焦导轨")

        result=self.lookup("ecl-4972 %_")
        self.assertIsNone(result["next_offset"])
        self.assertEqual(len(result["matches"]),1)
        match=result["matches"][0]
        self.assertEqual((match["type"],match["id"],match["label"],match["matched_fields"]),("attachment",aid,"ECL-4972_%_invoice.pdf",["name"]))
        self.assertEqual(match["item"]["id"],a["id"])
        self.assertEqual(match["item"]["updated_at"],updated["updated_at"])
        self.assertIsNone(match["date"])
        self.assertIsNone(match["duplicate"])
        self.assertTrue(match["created_at"])
        self.assertEqual(self.owner.get(f"/api/items/{a['id']}/attachments/{aid}").content,PDF)
        self.assertEqual(self.lookup("ＥＣＬ－４９７２")["matches"][0]["id"],aid)
        self.assertEqual(self.lookup("RV-2061",scope="active")["matches"],[])
        self.assertEqual(self.lookup("RV-2061",scope="archived")["matches"][0]["item"]["id"],b["id"])

        result=self.lookup("R-108 复位对焦导轨",type="event")
        self.assertEqual(len(result["matches"]),1)
        match=result["matches"][0]
        self.assertEqual((match["type"],match["id"],match["date"],match["matched_fields"]),("event",event["id"],"2026-04-02",["title","notes"]))
        self.assertEqual(match["label"],"Repair order R-108")
        self.assertIsNone(match["mime"])
        self.assertIsNone(match["duplicate"])
        self.assertNotIn("PRIVATE-HISTORY-ONLY",str(result))
        self.assertNotIn("PRIVATE-ITEM-NOTE",str(result))
        self.assertNotIn("PRIVATE-CAMERA-ID",str(result))
        self.assertEqual(self.lookup("PRIVATE-CAMERA-ID")["matches"],[])
        self.assertEqual(self.lookup("PRIVATE-ITEM-NOTE")["matches"],[])
        self.assertEqual(self.lookup("synthetic material lookup")["matches"],[])
        self.assertEqual(self.lookup("R-108",type="attachment")["matches"],[])
        self.assertEqual(self.guest.post(ENDPOINT,json={"query":"R-108"}).status_code,401)
        other=self.other.post(ENDPOINT,json={"query":"R-108"},headers=EN)
        self.assertEqual(other.json()["matches"],[])
        self.assertEqual(self.owner.post(ENDPOINT,json={"query":"R-108"},headers={**EN,"X-Foliorill-Account-ID":self.other_id}).status_code,409)
        # A notes-only edit must change the revision of a search result even
        # when its displayed title, child ID and date stay exactly the same.
        edit=self.owner.patch(f"/api/items/{a['id']}/events/{event['id']}",json={"notes":"changed work details"},headers={"If-Match":'"'+updated["updated_at"]+'"'})
        self.assertEqual(edit.status_code,200,edit.text)
        revision=edit.json()["item"]["updated_at"]
        self.assertNotEqual(revision,updated["updated_at"])
        self.assertEqual(self.lookup("R-108 复位对焦导轨")["matches"],[])
        fresh_match=self.lookup("R-108 changed")["matches"][0]
        self.assertEqual(fresh_match["id"],event["id"])
        self.assertEqual(fresh_match["item"]["updated_at"],revision)
        self.assertEqual(self.owner.delete(f"/api/items/{a['id']}/attachments/{aid}").status_code,200)
        self.assertEqual(self.lookup("ECL-4972")["matches"],[])
        live=self.owner.get("/api/items/"+a["id"]).json()["item"]
        self.assertEqual(self.owner.delete(f"/api/items/{a['id']}/events/{event['id']}",headers={"If-Match":'"'+live["updated_at"]+'"'}).status_code,200)
        self.assertEqual(self.lookup("R-108")["matches"],[])
        listing=self.owner.get("/api/items").json()
        self.assertTrue(listing["capabilities"]["material_lookup"])
        self.assertTrue(all("events" not in x and "attachments" not in x and "serial" not in x and "notes" not in x for x in listing["items"]))

    def test_same_name_original_numbers_follow_detail_across_material_pages(self):
        a=self.record(self.owner,name="Primary camera")
        other_item=self.record(self.owner,name="Second camera")
        outsider=self.record(self.other,name="Outside household")
        name="DUPE-Q-042.pdf"
        before=self.attach(self.owner,a["id"],name,PDF)
        first_id=before["attachments"][0]["id"]
        second_pdf=PDF.replace(b"synthetic",b"different")
        self.assertEqual(len(second_pdf),len(PDF));self.assertNotEqual(second_pdf,PDF)
        after=self.attach(self.owner,a["id"],name,second_pdf)
        second_id=next(f["id"] for f in after["attachments"] if f["id"]!=first_id)
        case_id=next(f["id"] for f in self.attach(self.owner,a["id"],"dupe-Q-042.pdf")["attachments"] if f["name"]=="dupe-Q-042.pdf")
        other_id=self.attach(self.owner,other_item["id"],name)["attachments"][0]["id"]
        outside_id=self.attach(self.other,outsider["id"],name)["attachments"][0]["id"]
        # Equal-day, equal-time siblings use the same ID tie-break as item detail.
        # Later same-day titles fill 29 positions to split the two siblings across pages.
        for n in range(29):
            self.event(self.owner,a["id"],f"Record DUPE-Q-042 {n}",date="2026-05-04")
        with closing(connection()) as db,db:
            for iid in (first_id,second_id):
                db.execute("UPDATE item_attachments SET created_at=? WHERE id=?",("2026-05-04T08:00:00.000000Z",iid))
            for iid in (case_id,other_id):
                db.execute("UPDATE item_attachments SET created_at=? WHERE id=?",("2026-05-04T07:00:00.000000Z",iid))
            db.execute("UPDATE item_events SET created_at=? WHERE item_id=?",("2026-05-04T12:00:00.000000Z",a["id"]))
        detail=self.owner.get("/api/items/"+a["id"]).json()["item"]
        siblings=[f for f in detail["attachments"] if f["name"]==name]
        self.assertEqual([f["id"] for f in siblings],sorted((first_id,second_id)))
        self.assertTrue(all(set(f)=={"id","name","mime","size"} for f in detail["attachments"]))
        self.assertEqual({f["size"] for f in siblings},{len(PDF)})
        one=self.lookup("dupe-q-042");two=self.lookup("dupe-q-042",offset=30)
        self.assertEqual((len(one["matches"]),one["next_offset"],len(two["matches"]),two["next_offset"]),(30,30,3,None))
        self.assertEqual(one["matches"][-1]["id"],siblings[0]["id"])
        self.assertEqual(two["matches"][0]["id"],siblings[1]["id"])
        matches={r["id"]:r for r in one["matches"]+two["matches"]}
        self.assertNotIn(outside_id,matches);self.assertEqual(len(matches),33)
        self.assertEqual(matches[siblings[0]["id"]]["duplicate"],{"number":1,"total":2})
        self.assertEqual(matches[siblings[1]["id"]]["duplicate"],{"number":2,"total":2})
        self.assertTrue(all(matches[i]["duplicate"] is None for i in (case_id,other_id)))
        self.assertTrue(all(r["duplicate"] is None for r in matches.values() if r["type"]=="event"))
        self.assertNotIn("PRIVATE-ITEM-NOTE",str(matches));self.assertNotIn("PRIVATE-CAMERA-ID",str(matches))
        self.assertNotIn("synthetic material lookup",str(matches))
        originals={first_id:PDF,second_id:second_pdf}
        for f in siblings:
            self.assertEqual(self.owner.get(f"/api/items/{a['id']}/attachments/{f['id']}").content,originals[f["id"]])
            self.assertEqual(matches[f["id"]]["item"]["updated_at"],detail["updated_at"])
        self.assertEqual(self.other.get(f"/api/items/{a['id']}/attachments/{first_id}").status_code,404)
        self.assertEqual(self.owner.delete(f"/api/items/{a['id']}/attachments/{siblings[0]['id']}").status_code,200)
        changed=self.owner.get("/api/items/"+a["id"]).json()["item"]
        self.assertNotEqual(changed["updated_at"],detail["updated_at"])
        current=self.lookup("dupe-q-042",type="attachment")["matches"]
        self.assertNotIn(siblings[0]["id"],{r["id"] for r in current})
        remaining=next(r for r in current if r["id"]==siblings[1]["id"])
        self.assertIsNone(remaining["duplicate"]);self.assertEqual(remaining["item"]["updated_at"],changed["updated_at"])
        self.assertEqual(self.owner.get(f"/api/items/{a['id']}/attachments/{remaining['id']}").content,originals[remaining["id"]])
        outsider_matches=self.other.post(ENDPOINT,json={"query":"dupe-q-042"},headers=EN).json()["matches"]
        self.assertEqual([(r["id"],r["duplicate"]) for r in outsider_matches],[(outside_id,None)])

    def test_literal_query_pagination_and_validation(self):
        item=self.record(self.owner)
        ids=set()
        for n in range(32):
            saved=self.event(self.owner,item["id"],f"Work {n:02d} Q_%",date=f"2026-05-{n%28+1:02d}")
            ids.add(next(e["id"] for e in saved["events"] if e["title"]==f"Work {n:02d} Q_%"))
        self.event(self.owner,item["id"],"Different QXY")
        first=self.lookup("q_%",type="event")
        self.assertEqual(len(first["matches"]),30)
        self.assertEqual(first["next_offset"],30)
        last=self.lookup("q_%",type="event",offset=30)
        self.assertEqual(len(last["matches"]),2)
        self.assertIsNone(last["next_offset"])
        self.assertEqual({r["id"] for r in first["matches"]+last["matches"]},ids)
        self.assertEqual(self.lookup("q_%",type="event"),first)
        for invalid in ({"query":""},{"query":" "},{"query":"a b c d e f g"},{"query":"x"*181},
                        {"query":"R\n8"},{"query":"R","type":"items"},{"query":"R","scope":"recent"},
                        {"query":"R","offset":-1},{"query":"R","offset":True},{"query":"R","offset":99999},
                        {"query":"R","extra":1}):
            reply=self.owner.post(ENDPOINT,json=invalid,headers=EN)
            self.assertEqual(reply.status_code,422,(invalid,reply.text))
            self.assertIn(reply.json().get("code"),("MATERIAL_SEARCH_INVALID","SEARCH_FIELDS_INVALID"))
        self.assertEqual(self.lookup("' OR 1=1 --")["matches"],[])
