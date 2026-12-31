"""Exercise opt-in email checks over a real SMTP dialogue on loopback only."""
import email
import os
import re
import shutil
import socketserver
import ssl
import subprocess
from pathlib import Path
import tempfile
import threading
import unittest
from email.policy import default
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from app import account_mail, auth, db


class Inbox(socketserver.StreamRequestHandler):
    def finish(self):
        try:super().finish()
        finally:
            if isinstance(self.request,ssl.SSLSocket):
                self.request.close()
    def handle(self):
        self.wfile.write(b"220 localhost ready\r\n");data=None
        while True:
            line=self.rfile.readline(10000)
            if not line: return
            if data is not None:
                if line==b".\r\n":
                    self.server.messages.append(email.message_from_bytes(b"".join(data),policy=default));data=None
                    self.wfile.write(b"250 accepted\r\n")
                else:data.append(line[1:] if line.startswith(b"..") else line)
                continue
            cmd=line.split(b" ",1)[0].strip().upper()
            if cmd==b"EHLO":
                self.wfile.write(b"250-localhost\r\n")
                if getattr(self.server,"starttls",None) and not isinstance(self.request,ssl.SSLSocket):
                    self.wfile.write(b"250-STARTTLS\r\n")
                self.wfile.write(b"250 8BITMIME\r\n")
            elif cmd==b"STARTTLS" and getattr(self.server,"starttls",None):
                self.wfile.write(b"220 Ready to start TLS\r\n");self.wfile.flush()
                self.rfile.close();self.wfile.close()
                try:self.request=self.server.starttls.wrap_socket(self.request,server_side=True)
                except ssl.SSLError:return
                self.setup()
            elif cmd==b"DATA":self.wfile.write(b"354 end with dot\r\n");data=[]
            elif cmd==b"QUIT":self.wfile.write(b"221 bye\r\n");return
            else:self.wfile.write(b"250 ok\r\n")


class EmailChecks(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.server=socketserver.ThreadingTCPServer(("127.0.0.1",0),Inbox)
        self.server.daemon_threads=True;self.server.messages=[]
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={"poll_interval":.03},daemon=True);self.thread.start()
        self.env=patch.dict(os.environ,{"FOLIORILL_DATA":self.temp.name,"FOLIORILL_VERIFY_EMAIL":"1",
            "FOLIORILL_PUBLIC_ORIGIN":"","FOLIORILL_SECURE_COOKIES":"0",
            "FOLIORILL_SMTP_MODE":"loopback","FOLIORILL_SMTP_HOST":"127.0.0.1",
            "FOLIORILL_SMTP_PORT":str(self.server.server_address[1]),"FOLIORILL_SMTP_FROM":"accounts@example.test",
            "FOLIORILL_SMTP_USER":"","FOLIORILL_SMTP_PASSWORD":""})
        self.env.start();db.init();auth.init();self.app=FastAPI();self.app.include_router(auth.router);self.c=TestClient(self.app)
        self.d={"name":"林安","email":"lan@example.test","password":"Bamboo and gold 4"}
    def tearDown(self):
        self.c.close();self.env.stop();self.server.shutdown();self.server.server_close();self.thread.join(2);self.temp.cleanup()
    def check(self,addr=None):
        addr=addr or self.d["email"];r=self.c.post("/api/auth/email-code",json={"email":addr});self.assertEqual(r.status_code,200,r.text)
        message=self.server.messages[-1];self.assertEqual(str(message["To"]),addr)
        code=re.search("验证码是：([A-Z2-9]{10})",message.get_content()).group(1)
        self.assertNotIn(code,r.text)
        return {"challenge_id":r.json()["challenge_id"],"email_code":code}
    def test_english_verification_and_recovery_messages(self):
        language={"X-Foliorill-Locale":"en"}
        reply=self.c.post("/api/auth/email-code",json={"email":self.d["email"]},headers=language)
        self.assertEqual(reply.status_code,200,reply.text)
        mail=self.server.messages[-1]
        self.assertIn("Email verification code",str(mail["Subject"]))
        code=re.search(r"verification code is: ([A-Z2-9]{10})",mail.get_content()).group(1)
        self.assertNotIn(code,reply.text)
        self.assertEqual(self.c.post("/api/auth/register",json={**self.d,"challenge_id":reply.json()["challenge_id"],"email_code":code},headers=language).status_code,201)
        self.c.post("/api/auth/logout",json={})
        start=self.c.post("/api/auth/recover-email/start",json={"email":self.d["email"]},headers=language)
        self.assertEqual(start.status_code,200,start.text)
        recovery=self.server.messages[-1]
        self.assertIn("Password reset code",str(recovery["Subject"]))
        reset_code=re.search(r"password reset code is: ([A-Z2-9]{10})",recovery.get_content()).group(1)
        self.assertNotIn(reset_code,start.text)
        result=self.c.post("/api/auth/recover-email/complete",json={"email":self.d["email"],"challenge_id":start.json()["challenge_id"],"email_code":reset_code,"new_password":"A different household phrase 27!"},headers=language)
        self.assertEqual(result.status_code,200,result.text)
        self.assertIn("Password reset completed",str(self.server.messages[-1]["Subject"]))
        self.assertEqual(self.c.post("/api/auth/login",json={"email":self.d["email"],"password":"A different household phrase 27!"}).status_code,200)

    def test_code_before_creation_and_only_once(self):
        self.assertTrue(self.c.get("/api/auth/config").json()["registration_email_verification"])
        self.assertEqual(self.c.post("/api/auth/register",json=self.d).status_code,422)
        c=self.check()
        wrong={**self.d,**c,"email_code":"ZZZZ2222ZZ"}
        self.assertEqual(self.c.post("/api/auth/register",json=wrong).status_code,400)
        r=self.c.post("/api/auth/register",json={**self.d,**c});self.assertEqual(r.status_code,201,r.text)
        self.assertTrue(r.json()["user"]["email_verified"]);self.assertTrue(self.c.get("/api/auth/me").json()["user"]["email_verified"])
        self.assertEqual(self.c.post("/api/auth/register",json={**self.d,**c}).status_code,400)
        self.assertEqual(len(self.server.messages),1)
    def test_bound_to_address_and_expiry(self):
        c=self.check("different@example.test");self.assertEqual(self.c.post("/api/auth/register",json={**self.d,**c}).status_code,400)
        c=self.check()
        with auth._transaction() as conn:conn.execute("UPDATE auth_email_checks SET expires_at=0")
        self.assertEqual(self.c.post("/api/auth/register",json={**self.d,**c}).status_code,400)
    def test_existing_account_proves_inbox_without_transfer(self):
        with patch.dict(os.environ,{"FOLIORILL_VERIFY_EMAIL":"0"}):
            r=self.c.post("/api/auth/register",json=self.d);self.assertEqual(r.status_code,201);self.assertFalse(r.json()["user"]["email_verified"])
            self.assertEqual(self.c.post("/api/auth/email-code",json={"email":self.d["email"]}).status_code,404)
        c=self.check()
        r=self.c.post("/api/auth/verify-email",json=c);self.assertEqual(r.status_code,200,r.text);self.assertTrue(r.json()["user"]["email_verified"])
        self.assertTrue(self.c.get("/api/auth/me").json()["user"]["email_verified"])
        self.assertEqual(self.c.post("/api/auth/verify-email",json=c).status_code,400)
    def start_reset(self,address=None,client=None):
        address=address or self.d["email"];client=client or self.c
        existing=len(self.server.messages)
        result=client.post("/api/auth/recover-email/start",json={"email":address})
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(set(result.json()),{"challenge_id","expires_in"})
        self.assertEqual(result.json()["expires_in"],600)
        code=None
        if len(self.server.messages)>existing:
            message=self.server.messages[-1]
            self.assertEqual(str(message["To"]),address)
            self.assertIn("重设密码",str(message["Subject"]))
            code=re.search("验证码是：([A-Z2-9]{10})",message.get_content()).group(1)
            self.assertNotIn(code,result.text)
        return {**result.json(),"email_code":code}

    def finish_reset(self,challenge,address=None,client=None,new="Changed bamboo and sky 197!"):
        return (client or self.c).post("/api/auth/recover-email/complete",json={
            "email":address or self.d["email"],"challenge_id":challenge["challenge_id"],
            "email_code":challenge["email_code"] or "AAAAAAAAAA","new_password":new})

    def test_verified_email_recovery_and_session_revocation(self):
        self.assertTrue(self.c.get("/api/auth/config").json()["email_password_recovery"])
        credentials=self.check()
        original=self.c.post("/api/auth/register",json={**self.d,**credentials}).json()
        with TestClient(self.app) as device,TestClient(self.app) as recovery:
            self.assertEqual(device.post("/api/auth/login",json={k:self.d[k] for k in ("email","password")}).status_code,200)
            # Verify-address requests cannot authorize a different operation.
            verification=self.check()
            bad=self.finish_reset(verification,client=recovery);self.assertEqual(bad.status_code,400,bad.text)
            challenge=self.start_reset(client=recovery)
            self.assertIsNotNone(challenge["email_code"])
            result=self.finish_reset(challenge,client=recovery)
            self.assertEqual(result.status_code,200,result.text)
            new_key=result.json()["recovery_code"]
            self.assertNotIn("set-cookie",result.headers)
            notice=self.server.messages[-1]
            self.assertIn("密码已重设",str(notice["Subject"]))
            self.assertNotIn(new_key,notice.get_content())
            self.assertNotIn("Changed bamboo and sky 197!",notice.get_content())
            self.assertNotEqual(new_key,original["recovery_code"])
            for c in [self.c,device,recovery]:self.assertEqual(c.get("/api/auth/me").status_code,401)
            self.assertEqual(self.finish_reset(challenge,client=recovery).status_code,400)
            self.assertEqual(recovery.post("/api/auth/recover",json={"email":self.d["email"],"recovery_code":original["recovery_code"],"new_password":"Another passphrase from test 4"}).status_code,400)
            self.assertEqual(recovery.post("/api/auth/login",json={"email":self.d["email"],"password":self.d["password"]}).status_code,401)
            self.assertEqual(recovery.post("/api/auth/login",json={"email":self.d["email"],"password":"Changed bamboo and sky 197!"}).status_code,200)
            self.assertEqual(recovery.get("/api/auth/me").json()["user"]["id"],original["user"]["id"])
            self.assertTrue(recovery.get("/api/auth/me").json()["user"]["email_verified"])
            self.assertEqual(recovery.post("/api/auth/recover",json={"email":self.d["email"],"recovery_code":new_key,"new_password":"Another passphrase from test 4"}).status_code,200)

    def test_recovery_non_enumerating_and_only_verified(self):
        with patch.dict(os.environ,{"FOLIORILL_VERIFY_EMAIL":"0"}):
            r=self.c.post("/api/auth/register",json=self.d);self.assertEqual(r.status_code,201)
            self.assertFalse(r.json()["user"]["email_verified"])
        with TestClient(self.app) as visitor:
            before=len(self.server.messages)
            for address in [self.d["email"],"unknown@example.test"]:
                request=self.start_reset(address,visitor)
                self.assertIsNone(request["email_code"])
                self.assertEqual(len(request["challenge_id"]),43)
                self.assertEqual(self.finish_reset(request,address,visitor).status_code,400)
            self.assertEqual(len(self.server.messages),before)
            with auth._transaction() as conn:self.assertEqual(conn.execute("SELECT count(*) FROM auth_email_recovery").fetchone()[0],0)

    def test_recovery_expiration_attempts_rotation_and_purpose(self):
        r=self.c.post("/api/auth/register",json={**self.d,**self.check()});self.assertEqual(r.status_code,201)
        with TestClient(self.app) as visitor:
            first=self.start_reset(client=visitor)
            # Recovery code cannot pass the registration/verification endpoint.
            self.assertEqual(self.c.post("/api/auth/verify-email",json={k:first[k] for k in ("challenge_id","email_code")}).status_code,400)
            with auth._transaction() as conn:conn.execute("UPDATE auth_email_recovery SET expires_at=0")
            self.assertEqual(self.finish_reset(first,client=visitor).status_code,400)
            second=self.start_reset(client=visitor)
            for _ in range(5):
                self.assertEqual(self.finish_reset({**second,"email_code":"ZZZZ2222ZZ"},client=visitor).status_code,400)
            self.assertEqual(self.finish_reset(second,client=visitor).status_code,400)
            third=self.start_reset(client=visitor)
            self.assertEqual(self.c.post("/api/auth/recovery-code",json={"password":self.d["password"]}).status_code,200)
            self.assertEqual(self.finish_reset(third,client=visitor).status_code,400)
            fourth=self.start_reset(client=visitor)
            self.assertEqual(self.c.post("/api/auth/password",json={"current_password":self.d["password"],"new_password":"Some other strong password 63!"}).status_code,200)
            self.assertEqual(self.finish_reset(fourth,client=visitor).status_code,400)
            # Configuration can be disabled without exposing or altering the credential.
            with patch.dict(os.environ,{"FOLIORILL_VERIFY_EMAIL":"0"}):
                self.assertFalse(visitor.get("/api/auth/config").json()["email_password_recovery"])
                self.assertEqual(visitor.post("/api/auth/recover-email/start",json={"email":self.d["email"]}).status_code,404)
                self.assertEqual(self.finish_reset(fourth,client=visitor).status_code,404)
                self.assertEqual(self.c.get("/api/auth/me").status_code,200)

    def test_recovery_sender_failure_and_other_account_context(self):
        reg=self.c.post("/api/auth/register",json={**self.d,**self.check()});self.assertEqual(reg.status_code,201)
        with TestClient(self.app) as visitor:
            with patch.object(account_mail,"_deliver",side_effect=OSError("unavailable")):
                start=self.start_reset(client=visitor)
                self.assertIsNone(start["email_code"])
                with auth._transaction() as conn:self.assertEqual(conn.execute("SELECT COUNT(*) FROM auth_email_recovery").fetchone()[0],0)
                self.assertEqual(self.finish_reset(start,client=visitor).status_code,400)
            request=self.start_reset(client=visitor)
            second={**self.d,"email":"separate@example.test","name":"Other user"}
            with patch.dict(os.environ,{"FOLIORILL_VERIFY_EMAIL":"0"}):
                second_id=visitor.post("/api/auth/register",json=second).json()["user"]["id"]
            body={"email":self.d["email"],"challenge_id":request["challenge_id"],"email_code":request["email_code"],"new_password":"Another long passphrase for test"}
            rsp=visitor.post("/api/auth/recover-email/complete",json=body,headers={"X-Foliorill-Account-ID":"signed-out"})
            self.assertEqual(rsp.status_code,409)
            self.assertIn("账户已更换",rsp.json()["detail"])
            self.assertEqual(visitor.post("/api/auth/recover-email/complete",json=body).status_code,409)
            self.assertEqual(visitor.get("/api/auth/me").json()["user"]["id"],second_id)
            self.assertEqual(self.c.get("/api/auth/me").status_code,200)

    def test_recovery_concurrent_redemption_only_once(self):
        from concurrent.futures import ThreadPoolExecutor
        r=self.c.post("/api/auth/register",json={**self.d,**self.check()});self.assertEqual(r.status_code,201)
        with TestClient(self.app) as one,TestClient(self.app) as two:
            challenge=self.start_reset(client=one);barrier=threading.Barrier(2)
            def recover(client):
                barrier.wait(timeout=3);return self.finish_reset(challenge,client=client)
            with ThreadPoolExecutor(2) as pool:
                left=pool.submit(recover,one);right=pool.submit(recover,two)
                results=[left.result(),right.result()]
            self.assertEqual(sorted(x.status_code for x in results),[200,400],[x.text for x in results])
            self.assertEqual(self.c.get("/api/auth/me").status_code,401)

    @unittest.skipUnless(shutil.which("openssl"), "TLS fixture needs the OpenSSL command")
    def test_tls_verifies_receiver_and_delivers(self):
        # A temporary certificate and message sink stay inside this test.
        key=Path(self.temp.name)/"test-key.pem";cert=Path(self.temp.name)/"test-cert.pem"
        subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1",
                        "-subj","/CN=localhost","-addext","subjectAltName=IP:127.0.0.1",
                        "-keyout",str(key),"-out",str(cert)],check=True,
                        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15)
        tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(certfile=cert,keyfile=key)
        class TLSInbox(socketserver.ThreadingTCPServer):
            daemon_threads=True
            def get_request(self):
                sock,addr=super().get_request()
                try:return tls.wrap_socket(sock,server_side=True),addr
                except Exception:
                    sock.close();raise
        with TLSInbox(("127.0.0.1",0),Inbox) as srv:
            srv.messages=[]
            t=threading.Thread(target=srv.serve_forever,kwargs={"poll_interval":.02},daemon=True);t.start()
            try:
                with patch.dict(os.environ,{"FOLIORILL_SMTP_MODE":"tls","FOLIORILL_SMTP_PORT":str(srv.server_address[1])}):
                    self.assertEqual(self.c.post("/api/auth/email-code",json={"email":self.d["email"]}).status_code,503)
                    self.assertEqual(len(srv.messages),0)
                    with patch.dict(os.environ,{"SSL_CERT_FILE":str(cert)}):
                        resp=self.c.post("/api/auth/email-code",json={"email":self.d["email"]})
                        self.assertEqual(resp.status_code,200,resp.text)
                    self.assertEqual(len(srv.messages),1)
                    code=re.search("验证码是：([A-Z2-9]{10})",srv.messages[0].get_content()).group(1)
                    reg=self.c.post("/api/auth/register",json={**self.d,"challenge_id":resp.json()["challenge_id"],"email_code":code})
                    self.assertEqual(reg.status_code,201,reg.text)
                    self.assertTrue(reg.json()["user"]["email_verified"])
            finally:srv.shutdown();t.join(2)
        # STARTTLS is a separate transport path and the deployment default.
        # Without the server capability the client must not send over plaintext.
        with patch.dict(os.environ,{"FOLIORILL_SMTP_MODE":"tls","FOLIORILL_SMTP_PORT":""}):
            self.assertEqual(account_mail._settings()[1],465)
        with patch.dict(os.environ,{"FOLIORILL_SMTP_MODE":"starttls","FOLIORILL_SMTP_PORT":""}):
            self.assertEqual(account_mail._settings()[1],587)
        old=self.d["email"]
        with patch.dict(os.environ,{"FOLIORILL_SMTP_MODE":"starttls","SSL_CERT_FILE":str(cert)}):
            resp=self.c.post("/api/auth/email-code",json={"email":old})
            self.assertEqual(resp.status_code,503);self.assertEqual(len(self.server.messages),0)
            self.server.starttls=tls
            c=self.check("another@example.test")
            reg=self.c.post("/api/auth/register",json={**self.d,"email":"another@example.test",**c})
            self.assertEqual(reg.status_code,201,reg.text)
            self.assertTrue(reg.json()["user"]["email_verified"])
    def test_unavailable_transport_is_not_success(self):
        with patch.object(account_mail,"_deliver",side_effect=OSError("transport closed")):
            self.assertEqual(self.c.post("/api/auth/email-code",json={"email":self.d["email"]}).status_code,503)
        with auth._transaction() as conn:self.assertEqual(conn.execute("SELECT count(*) FROM auth_email_checks").fetchone()[0],0)
        with patch.dict(os.environ,{"FOLIORILL_SMTP_HOST":"smtp.example.test"}):
            with self.assertRaises(ValueError):account_mail._settings()

if __name__=="__main__": unittest.main()
