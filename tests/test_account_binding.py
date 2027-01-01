"""A form in an older tab must not act on a newer browser identity."""
import os,tempfile,unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from app.main import app

class AccountBinding(unittest.TestCase):
    def test_old_tab_cannot_act_as_new_account(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{"FOLIORILL_DATA":d,"FOLIORILL_PUBLIC_ORIGIN":"","FOLIORILL_VERIFY_EMAIL":"0","FOLIORILL_SECURE_COOKIES":"0"}):
            with TestClient(app) as old,TestClient(app) as current,TestClient(app) as guest:
                pw="Sample book and leaves"
                def reg(c,n):return c.post("/api/auth/register",json={"email":n+"@example.test","name":n,"password":pw}).json()
                a,b=reg(old,"old"),reg(current,"current")
                head={"X-Foliorill-Account-ID":a["user"]["id"]}
                operations=[
                    ("GET","/api/auth/me",None),("GET","/api/items",None),
                    ("POST","/api/items",{"name":"Old tab unsaved data"}),
                    ("PATCH","/api/auth/profile",{"name":"wrong owner"}),
                    ("POST","/api/items/import",{"import_id":"a"*32,"rows":[{"name":"Old table"}]}),
                    ("POST","/api/auth/logout",{}),
                    ("POST","/api/auth/recover",{"email":"old@example.test","recovery_code":a["recovery_code"],"new_password":"Sample recovery book leaf"}),
                ]
                for method,path,body in operations:
                    with self.subTest(method=method,path=path):
                        r=current.request(method,path,headers=head,json=body) if body is not None else current.request(method,path,headers=head)
                        self.assertEqual(r.status_code,409,r.text)
                        self.assertEqual(r.json()["code"],"ACCOUNT_CHANGED")
                self.assertEqual(current.get("/api/items").json(),{"items":[],"capabilities":{"archive_status":True,"restore_empty":True,"attachment_idempotency":True,"creation_idempotency":True,"event_idempotency":True,"pass_idempotency":True,"serial_lookup":True,"material_lookup":True,"compact_restore_receipts":True,"event_attachment_links":True,"restore_identity_receipts":True,"item_actions":True,"restore_action_identities":True,"archive_value_preservation":True}})
                self.assertEqual(current.get("/api/auth/me").json()["user"]["name"],"current")
                self.assertEqual(guest.get("/api/items",headers=head).status_code,401)
                # Recovery from a tab carrying the other account's cookie must not log it out.
                r=current.post("/api/auth/recover",json={"email":"old@example.test","recovery_code":a["recovery_code"],"new_password":"Sample recovery book leaf"})
                self.assertEqual(r.status_code,409);self.assertEqual(r.json()["code"],"ACCOUNT_CHANGED")
                self.assertEqual(current.get("/api/auth/me").json()["user"]["id"],b["user"]["id"])
                # Correctly bound actions, same-account recovery and no-header clients keep working.
                self.assertEqual(old.post("/api/items",json={"name":"Owned record"},headers=head).status_code,201)
                r=old.post("/api/auth/recover",json={"email":"old@example.test","recovery_code":a["recovery_code"],"new_password":"Sample recovery book leaf"})
                self.assertEqual(r.status_code,200,r.text)
                self.assertEqual(old.get("/api/auth/me").status_code,401)
                self.assertEqual(current.post("/api/items",json={"name":"Current account record"}).status_code,201)
