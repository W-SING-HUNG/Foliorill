"""Account lifecycle checks using cookie jars and isolated temporary storage."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import auth, db, items


class AccountTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"FOLIORILL_DATA":self.temp.name,"FOLIORILL_VERIFY_EMAIL":"0", "FOLIORILL_PUBLIC_ORIGIN":"", "FOLIORILL_SECURE_COOKIES":"0"})
        self.env.start()
        db.init(); auth.init(); items.init()
        app = FastAPI()
        app.include_router(auth.router)
        self.a, self.b = TestClient(app), TestClient(app)
        self.password = "Museum archive 4012"
        self.email = "owner@example.test"
        self.payload = {"email":self.email, "password":self.password,"name":"物主"}
    def tearDown(self):
        self.a.close(); self.b.close()
        self.env.stop(); self.temp.cleanup()
    def enroll(self):
        r=self.a.post("/api/auth/register",json=self.payload)
        self.assertEqual(r.status_code,201,r.text); return r.json()["recovery_code"]
    def signin(self,client=None,pw=None):
        return (client or self.a).post("/api/auth/login",json={"email":self.email.upper(),"password":pw or self.password})
    def test_login_device_revocation_and_profile(self):
        self.assertEqual(self.a.get("/api/auth/me").status_code,401)
        self.assertEqual(self.a.post("/api/auth/register",json={**self.payload,"password":"A word and tea"}).status_code,422)
        self.enroll()
        self.assertEqual(self.a.get("/api/auth/me").json()["user"]["name"],"物主")
        self.assertEqual(self.b.get("/api/auth/me").status_code,401)
        self.assertEqual(self.signin(self.b).status_code,200)
        rows=self.a.get("/api/auth/sessions").json()["sessions"]
        self.assertEqual(len(rows),2)
        other=next(x["id"] for x in rows if not x["current"])
        self.assertEqual(self.a.delete("/api/auth/sessions/"+other).status_code,200)
        self.assertEqual(self.b.get("/api/auth/me").status_code,401)
        result=self.a.patch("/api/auth/profile",json={"name":" 新称呼 "})
        self.assertEqual(result.json()["user"]["name"],"新称呼")
        self.assertEqual(self.a.post("/api/auth/logout").status_code,200)
        self.assertEqual(self.a.get("/api/auth/me").status_code,401)
    def test_recovery_one_time_and_revokes_sessions(self):
        old=self.enroll();self.assertEqual(self.signin(self.b).status_code,200)
        data={"email":self.email, "recovery_code":old, "new_password":"Another verified phrase"}
        r=self.b.post("/api/auth/recover",json=data)
        self.assertEqual(r.status_code,200);self.assertNotEqual(r.json()["recovery_code"],old)
        self.assertEqual(self.a.get("/api/auth/me").status_code,401)
        self.assertEqual(self.b.get("/api/auth/me").status_code,401)
        self.assertEqual(self.a.post("/api/auth/recover",json=data).status_code,400)
        self.assertEqual(self.signin(pw=data["new_password"]).status_code,200)
        self.assertEqual(self.signin(self.b).status_code,401)
    def test_update_recovery_and_change_password(self):
        old=self.enroll();self.assertEqual(self.signin(self.b).status_code,200)
        key=self.a.post("/api/auth/recovery-code",json={"password":self.password}).json()["recovery_code"]
        self.assertNotEqual(key,old)
        data={"current_password":self.password,"new_password":"Bookcase and linen 2027"}
        self.assertEqual(self.a.post("/api/auth/password",json=data).status_code,200)
        self.assertEqual(self.a.get("/api/auth/me").status_code,200)
        self.assertEqual(self.b.get("/api/auth/me").status_code,401)
        self.assertEqual(self.a.post("/api/auth/recover",json={"email":self.email,"new_password":"Book and paper 261", "recovery_code":old}).status_code,400)
    def test_registration_validation_and_credential_storage(self):
        self.assertEqual(self.a.post("/api/auth/register",json={**self.payload,"email":"broken"}).status_code,422)
        self.assertEqual(self.a.post("/api/auth/register",json={**self.payload,"password":"short"}).status_code,422)
        key=self.enroll()
        self.assertEqual(self.a.post("/api/auth/register",json={**self.payload,"email":self.email.upper()}).status_code,409)
        with auth._transaction() as conn:
            row=conn.execute("SELECT * FROM users").fetchone()
            session=conn.execute("SELECT * FROM auth_sessions").fetchone()
        self.assertNotIn(self.password,row["password_hash"]);self.assertNotEqual(key,row["recovery_hash"])
        self.assertNotEqual(self.a.cookies.get("foliorill_session"),session["token_hash"])
        self.assertEqual(len(row["recovery_hash"]),64)
    def test_limits_survive_client_change(self):
        with auth._transaction() as conn:
            # Seed persistent counters one below the threshold to avoid unnecessary work.
            k=auth._digest("login|identifier|"+self.email)
            conn.execute("INSERT INTO auth_limits VALUES(?,?,?)",(k,12,auth._now()+900))
        r=self.signin(self.b);self.assertEqual(r.status_code,429);self.assertIn("retry-after",r.headers)
    def test_account_deletion_and_cookie_settings(self):
        self.enroll()
        self.assertEqual(self.a.request("DELETE","/api/auth/account",json={"password":self.password,"confirm":False}).status_code,422)
        self.assertEqual(self.a.request("DELETE","/api/auth/account",json={"password":self.password,"confirm":True}).status_code,200)
        self.assertEqual(self.a.get("/api/auth/me").status_code,401)
        self.assertEqual(self.signin().status_code,401)
        with patch.dict(os.environ,{"FOLIORILL_PUBLIC_ORIGIN":"https://testserver"}):
            with TestClient(self.a.app,base_url="https://testserver") as c:
                r=c.post("/api/auth/register",json=self.payload);self.assertEqual(r.status_code,201)
                hdr=r.headers.get("set-cookie","")
                for word in ["__Host-foliorill_session","HttpOnly","Secure","SameSite=lax","Path=/"]: self.assertIn(word,hdr)
                self.assertEqual(c.get("/api/auth/me").status_code,200)

if __name__=="__main__": unittest.main()
