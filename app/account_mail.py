"""Optional email ownership checks for self-hosted installations."""
from __future__ import annotations
import hashlib
import hmac
import ipaddress
import os
import re
import secrets
import smtplib
import ssl
import threading
import time
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from .i18n import Problem,translate


from fastapi import HTTPException

_SENDERS = threading.BoundedSemaphore(3)
AGE = 600
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def enabled():
    flag = os.getenv("FOLIORILL_VERIFY_EMAIL","").strip().lower()
    if flag not in ("","0","false","no","off","1","true","yes","on"):
        raise ValueError("FOLIORILL_VERIFY_EMAIL must be 0 or 1")
    return flag in ("1","true","yes","on")


def _settings():
    host = os.getenv("FOLIORILL_SMTP_HOST","").strip()
    mode = os.getenv("FOLIORILL_SMTP_MODE","starttls").strip().lower()
    port = int(os.getenv("FOLIORILL_SMTP_PORT","").strip() or ("465" if mode=="tls" else "587"))
    sender = os.getenv("FOLIORILL_SMTP_FROM","").strip()
    username = os.getenv("FOLIORILL_SMTP_USER",""); secret = os.getenv("FOLIORILL_SMTP_PASSWORD","")
    if not host or not 1<=port<=65535 or not sender or any(c in host+sender for c in "\r\n") or bool(username)!=bool(secret):
        raise ValueError("Incomplete SMTP configuration")
    Address(addr_spec=sender)
    if mode not in ("tls","starttls","loopback"):
        raise ValueError("Unsupported FOLIORILL_SMTP_MODE")
    if mode=="loopback":
        try: local = ipaddress.ip_address(host).is_loopback
        except ValueError: local=False
        if not local or username or secret:
            raise ValueError("Plain SMTP requires a loopback IP and no credentials")
    return host,port,mode,sender,username,secret


def init(conn):
    if enabled(): _settings()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS auth_email_checks(
            challenge_hash TEXT PRIMARY KEY, address_hash TEXT NOT NULL, code_mac TEXT NOT NULL,
            issued_at INTEGER NOT NULL, expires_at INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS auth_email_checks_expiry ON auth_email_checks(expires_at);
        CREATE TABLE IF NOT EXISTS auth_verified_emails(
            user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, verified_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS auth_email_recovery(
            challenge_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            address_hash TEXT NOT NULL, code_mac TEXT NOT NULL, credential_tag TEXT NOT NULL,
            expires_at INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS auth_email_recovery_expiry ON auth_email_recovery(expires_at);
        CREATE INDEX IF NOT EXISTS auth_email_recovery_owner ON auth_email_recovery(user_id);
    """)


def _hash(s): return hashlib.sha256(s.encode()).hexdigest()
def _mac(challenge,code): return hmac.new(challenge.encode(),code.encode(),hashlib.sha256).hexdigest()


def _deliver(address,code,*,recovery=False,lang="zh-CN"):
    kind="recovery" if recovery else "code"
    subject=translate("documents.mail."+kind+"_subject",lang)
    body=translate("documents.mail."+kind+"_body",lang,code=code)
    _send_message(address,subject,body,lang=lang)


def _send_message(address,subject,body,*,lang="zh-CN"):
    host,port,mode,sender,username,secret = _settings()
    msg=EmailMessage()
    msg["Subject"]=subject;msg["From"]=Address(translate("documents.mail.brand",lang),addr_spec=sender)
    msg["To"]=Address(addr_spec=address);msg["Date"]=formatdate(localtime=False);msg["Message-ID"]=make_msgid(domain=sender.split("@")[-1])
    msg.set_content(body)
    if not _SENDERS.acquire(timeout=1):
        raise Problem(503,"EMAIL_SERVICE_BUSY",headers={"Retry-After":"10"})
    try:
        ctx=ssl.create_default_context()
        if mode=="tls": client=smtplib.SMTP_SSL(host,port,timeout=8,context=ctx)
        else: client=smtplib.SMTP(host,port,timeout=8)
        with client:
            client.ehlo()
            if mode=="starttls":
                client.starttls(context=ctx);client.ehlo()
            if username: client.login(username,secret)
            refused=client.send_message(msg)
            if refused: raise smtplib.SMTPRecipientsRefused(refused)
    finally:
        _SENDERS.release()


def issue(address,transaction,lang="zh-CN"):
    # The code travels by mail. The high-entropy challenge stays in this browser.
    challenge=secrets.token_urlsafe(32);code="".join(secrets.choice(ALPHABET) for _ in range(10));now=int(time.time())
    with transaction() as conn:
        conn.execute("DELETE FROM auth_email_checks WHERE expires_at<=?",(now,))
        conn.execute("INSERT INTO auth_email_checks VALUES(?,?,?,?,?,0)",(_hash(challenge),_hash(address),_mac(challenge,code),now,now+AGE))
    try: _deliver(address, code,lang=lang)
    except (OSError,smtplib.SMTPException,HTTPException):
        with transaction() as conn: conn.execute("DELETE FROM auth_email_checks WHERE challenge_hash=?",(_hash(challenge),))
        raise Problem(503,"EMAIL_DELIVERY_FAILED",headers={"Retry-After":"30"}) from None
    return {"challenge_id":challenge,"expires_in":AGE}


def consume(address,challenge,code,transaction):
    normalized=re.sub(r"[\s-]","",code or "").upper()
    if not isinstance(challenge,str) or not 32<=len(challenge)<=80 or not isinstance(code,str) or len(normalized)!=10:
        raise Problem(422,"EMAIL_CODE_REQUIRED")
    now=int(time.time());key=_hash(challenge)
    valid=False
    with transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row=conn.execute("SELECT * FROM auth_email_checks WHERE challenge_hash=? AND address_hash=? AND expires_at>? AND attempts<5",(key,_hash(address),now)).fetchone()
        if row:
            valid=hmac.compare_digest(row["code_mac"],_mac(challenge,normalized))
            if valid or row["attempts"]>=4:
                conn.execute("DELETE FROM auth_email_checks WHERE challenge_hash=?",(key,))
            else: conn.execute("UPDATE auth_email_checks SET attempts=attempts+1 WHERE challenge_hash=?",(key,))
    if not valid: raise Problem(400,"EMAIL_CODE_INVALID")

_RECOVERY_INVALID = "RECOVERY_EMAIL_CODE_INVALID"

def _credential_tag(row):
    return _hash("email-recovery:"+row["password_hash"]+":"+row["recovery_hash"])


def _deliver_recovery(address,code,challenge_hash,transaction,lang="zh-CN"):
    # The HTTP response is sent before SMTP delivery. Never disclose the existence
    # of a verified account or mail acceptance to someone requesting a reset.
    try:
        _deliver(address,code,recovery=True,lang=lang)
    except (OSError,smtplib.SMTPException,HTTPException,ValueError):
        with transaction() as conn:
            conn.execute("DELETE FROM auth_email_recovery WHERE challenge_hash=?",(challenge_hash,))
        import logging
        logging.getLogger(__name__).warning("Password recovery message not delivered")


def issue_recovery(address,transaction,background,lang="zh-CN"):
    """The same opaque response for verified, unknown and unverified addresses."""
    challenge=secrets.token_urlsafe(32);code="".join(secrets.choice(ALPHABET) for _ in range(10))
    now=int(time.time());key=_hash(challenge)
    with transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM auth_email_recovery WHERE expires_at<=?",(now,))
        row=conn.execute("""SELECT u.id,u.password_hash,u.recovery_hash FROM users u
            JOIN auth_verified_emails v ON v.user_id=u.id WHERE u.email=?""",(address,)).fetchone()
        if row:
            conn.execute("INSERT INTO auth_email_recovery VALUES(?,?,?,?,?,?,0)",
                (key,row["id"],_hash(address),_mac(challenge,code),_credential_tag(row),now+AGE))
    if row:
        background.add_task(_deliver_recovery,address,code,key,transaction,lang)
    return {"challenge_id":challenge,"expires_in":AGE}


def prove_recovery(address,challenge,code,transaction):
    """Check a code without consuming a valid proof until the new password is ready."""
    normalized=re.sub(r"[\s-]","",code).upper()
    if not 32<=len(challenge)<=80 or len(normalized)!=10:
        raise Problem(422,"EMAIL_CODE_REQUIRED")
    now=int(time.time());key=_hash(challenge);proof=None
    with transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row=conn.execute("""SELECT r.*,u.password_hash,u.recovery_hash FROM auth_email_recovery r
            JOIN users u ON u.id=r.user_id JOIN auth_verified_emails v ON v.user_id=u.id
            WHERE r.challenge_hash=? AND r.address_hash=? AND u.email=? AND r.expires_at>? AND r.attempts<5""",
            (key,_hash(address),address,now)).fetchone()
        if row:
            valid=hmac.compare_digest(row["code_mac"],_mac(challenge,normalized))
            current=hmac.compare_digest(row["credential_tag"],_credential_tag(row))
            if valid and current:
                proof=(key,row["user_id"],row["credential_tag"])
            elif row["attempts"]>=4 or not current:
                conn.execute("DELETE FROM auth_email_recovery WHERE challenge_hash=?",(key,))
            else:
                conn.execute("UPDATE auth_email_recovery SET attempts=attempts+1 WHERE challenge_hash=?",(key,))
    if not proof:
        raise Problem(400,_RECOVERY_INVALID)
    return proof


def finish_recovery(conn,proof,address,new_password_hash,new_recovery_hash):
    """In the caller's write transaction, recheck the still-live proof and revoke all sessions."""
    key,uid,tag=proof
    row=conn.execute("""SELECT r.credential_tag,u.password_hash,u.recovery_hash FROM auth_email_recovery r
        JOIN users u ON u.id=r.user_id JOIN auth_verified_emails v ON v.user_id=u.id
        WHERE r.challenge_hash=? AND r.user_id=? AND u.email=? AND r.expires_at>? AND r.attempts<5""",
        (key,uid,address,int(time.time()))).fetchone()
    if not row or not hmac.compare_digest(tag,row["credential_tag"]) or not hmac.compare_digest(tag,_credential_tag(row)):
        raise Problem(400,_RECOVERY_INVALID)
    conn.execute("UPDATE users SET password_hash=?,recovery_hash=? WHERE id=?",(new_password_hash,new_recovery_hash,uid))
    conn.execute("DELETE FROM auth_sessions WHERE user_id=?",(uid,))
    conn.execute("DELETE FROM auth_email_recovery WHERE user_id=?",(uid,))

def notify_password_reset(address,lang="zh-CN"):
    # A successful reset stays successful if its informational message cannot be sent.
    try:
        _send_message(address,translate("documents.mail.reset_subject",lang),
            translate("documents.mail.reset_body",lang),lang=lang)
    except (OSError,smtplib.SMTPException,HTTPException,ValueError):
        import logging
        logging.getLogger(__name__).warning("Password reset notice not delivered")
