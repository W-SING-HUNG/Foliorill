"""Account authentication, recovery keys, and revocable browser sessions."""
from __future__ import annotations

import base64
from contextlib import contextmanager
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import threading
import time
import unicodedata

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from . import account_mail, db, public_origin
from .i18n import Problem,api_language

router = APIRouter(prefix="/api/auth", tags=["Accounts"])
ABSOLUTE_AGE = 30 * 86400
IDLE_AGE = 14 * 86400
_WORKERS = threading.BoundedSemaphore(3)
_SCRYPT = {"n": 2**15, "r": 8, "p": 3, "dklen": 32, "maxmem": 64 * 1024**2}
_EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}")
_DOMAIN_LABEL = re.compile(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?")
_DUMMY_SALT = bytes.fromhex("3d203e384d895339175dc53c952189c7")
_BLOCKED = {"passwordpassword", "password123456", "123456789012", "123456789012345",
            "qwertyuiop123", "12345678901234567890", "iloveyouiloveyou"}


@contextmanager
def _transaction():
    conn = db.connection()
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init():
    with _transaction() as conn:
        conn.executescript("""
          CREATE TABLE IF NOT EXISTS users(
            id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
            password_hash TEXT NOT NULL, recovery_hash TEXT UNIQUE NOT NULL,
            created_at INTEGER NOT NULL
          );
          CREATE TABLE IF NOT EXISTS auth_sessions(
            id TEXT PRIMARY KEY, token_hash TEXT UNIQUE NOT NULL, user_id TEXT NOT NULL
              REFERENCES users(id) ON DELETE CASCADE,
            created_at INTEGER NOT NULL, last_seen INTEGER NOT NULL, expires_at INTEGER NOT NULL,
            device TEXT NOT NULL
          );
          CREATE INDEX IF NOT EXISTS auth_sessions_owner ON auth_sessions(user_id,last_seen);
          CREATE TABLE IF NOT EXISTS auth_limits(
            bucket TEXT PRIMARY KEY, hits INTEGER NOT NULL, expires_at INTEGER NOT NULL
          );
          CREATE INDEX IF NOT EXISTS auth_limits_expiry ON auth_limits(expires_at);
        """)
        account_mail.init(conn)


def _now(): return int(time.time())

def _token(n=24): return secrets.token_urlsafe(n)

def _digest(value): return hashlib.sha256(value.encode("utf-8")).hexdigest()

def _secure():
    configured = os.getenv("FOLIORILL_SECURE_COOKIES", "").strip().lower()
    return configured in {"1","true","yes","on"} or public_origin.configured().startswith("https://")

def _cookie_name(): return "__Host-foliorill_session" if _secure() else "foliorill_session"

def _cookie_settings(): return dict(httponly=True, secure=_secure(), samesite="lax", path="/")

def _public(row):
    return {**{k: row[k] for k in ("id","name","email")}, "email_verified":bool(row["email_verified"]) if "email_verified" in row.keys() else False}

def _fail(code, msg):
    raise Problem(code, msg)


class AccountChanged(Problem):
    """The browser session no longer belongs to the account displayed on a page."""
    code = "ACCOUNT_CHANGED"
    def __init__(self):
        super().__init__(409, "ACCOUNT_CHANGED")


def _check_expected_account(request, owner):
    expected = request.headers.get("x-foliorill-account-id")
    if expected is not None and expected != owner:
        raise AccountChanged()


def _bound_request(request):
    # A login or registration form opened before sign-in must not replace a
    # different session established in another tab. An expired cookie is signed out.
    expected = request.headers.get("x-foliorill-account-id")
    if expected is not None:
        try:
            _active_session(request)
        except HTTPException as err:
            if expected == "signed-out" and err.status_code == 401:
                return
            raise


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False, strict=True)

class Login(Payload):
    email: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=128)

class Register(Login):
    name: str = Field(min_length=1, max_length=64)
    challenge_id: str | None = Field(default=None, max_length=80)
    email_code: str | None = Field(default=None, max_length=40)

class StartEmailCheck(Payload):
    email: str = Field(max_length=254)

class FinishEmailCheck(Payload):
    challenge_id: str = Field(min_length=1, max_length=80)
    email_code: str = Field(min_length=1,max_length=40)

class Recover(Payload):
    email: str = Field(max_length=254)
    recovery_code: str = Field(min_length=1, max_length=100)
    new_password: str = Field(min_length=1, max_length=128)

class RecoverEmail(FinishEmailCheck):
    email: str = Field(max_length=254)
    new_password: str = Field(min_length=1, max_length=128)

class ChangePassword(Payload):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=1, max_length=128)

class PasswordOnly(Payload):
    password: str = Field(min_length=1, max_length=128)

class Profile(Payload):
    name: str = Field(min_length=1, max_length=64)


def _email_input(value):
    email = value.strip()
    if email.count("@") == 1:
        local, domain = email.split("@")
        try:
            domain = domain.encode("idna").decode().lower()
        except UnicodeError:
            domain = ""
        labels = domain.split(".")
        if (_EMAIL.fullmatch(local) and not local.startswith(".") and not local.endswith(".")
            and ".." not in local and len(labels) >= 2 and all(_DOMAIN_LABEL.fullmatch(x) for x in labels)
            and len(local) + len(domain) < 254):
            return local.lower() + "@" + domain
    _fail(422, "EMAIL_INVALID")


def _clean_name(name):
    name = unicodedata.normalize("NFC", name).strip()
    if not 1 <= len(name) <= 64 or any(unicodedata.category(c) in {"Cc","Cf"} for c in name):
        _fail(422, "DISPLAY_NAME_INVALID")
    return name


def _password_policy(value):
    value = unicodedata.normalize("NFC", value)
    if not 15 <= len(value) <= 128 or not value.strip():
        _fail(422, "PASSWORD_LENGTH_INVALID")
    if value.casefold() in _BLOCKED or len(set(value)) == 1:
        _fail(422, "PASSWORD_WEAK")
    return value


def _derive(password, salt):
    if not _WORKERS.acquire(timeout=2):
        raise Problem(503, "SERVER_BUSY", headers={"Retry-After":"3"})
    try:
        return hashlib.scrypt(unicodedata.normalize("NFC",password).encode(), salt=salt, **_SCRYPT)
    finally:
        _WORKERS.release()


def _hash_password(value):
    salt = secrets.token_bytes(16)
    return "scrypt-v1:" + salt.hex() + ":" + _derive(value, salt).hex()


def _matches(value, stored):
    valid = False
    salt, key = _DUMMY_SALT, bytes(32)
    if isinstance(stored, str):
        try:
            version,s,k = stored.split(":")
            if version == "scrypt-v1" and len(s) == 32 and len(k) == 64:
                salt,key = bytes.fromhex(s),bytes.fromhex(k)
                valid = True
        except ValueError:
            pass
    return hmac.compare_digest(_derive(value, salt), key) and valid


def _new_recovery():
    ungrouped = base64.b32encode(secrets.token_bytes(20)).decode("ascii")
    return "FR-" + "-".join(ungrouped[i:i+4] for i in range(0,len(ungrouped),4))

def _recovery_digest(key):
    return _digest("recovery:" + re.sub(r"[-\s]","",key).upper())


def _rate_limits(request, action, account, account_max, host_max, window=900):
    """Atomic, shared counters. Use the ASGI peer, never parse arbitrary proxy headers."""
    now = _now()
    host = request.client.host if request.client else "local"
    keys = [(host_max, _digest(action + "|address|" + host))]
    if account:
        keys.append((account_max, _digest(action + "|identifier|" + account)))
    denied = 0
    with _transaction() as conn:
        conn.execute("DELETE FROM auth_limits WHERE expires_at <= ?", (now,))
        for limit, key in keys:
            row = conn.execute("""INSERT INTO auth_limits VALUES (?,1,?)
                ON CONFLICT(bucket) DO UPDATE SET hits=hits+1 RETURNING hits,expires_at""",
                (key, now + window)).fetchone()
            if row["hits"] > limit: denied = max(denied,row["expires_at"]-now)
            if denied: break
    if denied:
        raise Problem(429, "RATE_LIMITED", headers={"Retry-After":str(denied)})


def _device(request):
    ua = request.headers.get("user-agent","")[:512].lower()
    platform = next((s for key,s in [("iphone","iPhone"),("ipad","iPad"),("android","Android"),("windows","Windows"),("macintosh","Mac"),("linux","Linux")] if key in ua), "")
    browser = next((s for key,s in [("edg","Edge"),("firefox","Firefox"),("fxios","Firefox"),("crios","Chrome"),("chrome","Chrome"),("safari","Safari")] if key in ua),"浏览器")
    return (platform + " · " if platform else "") + browser


def _active_session(request):
    raw = request.cookies.get(_cookie_name(),"")
    if not 30 <= len(raw) <= 100: _fail(401, "SIGN_IN_REQUIRED")
    key = _digest(raw); now = _now()
    with _transaction() as conn:
        row = conn.execute("""SELECT u.id,u.email,u.name,EXISTS(SELECT 1 FROM auth_verified_emails v WHERE v.user_id=u.id) AS email_verified,s.id AS session_id,s.last_seen
          FROM auth_sessions s JOIN users u ON u.id=s.user_id
          WHERE s.token_hash=? AND s.expires_at>? AND s.last_seen>?""",(key,now,now-IDLE_AGE)).fetchone()
        if row:
            _check_expected_account(request,row["id"])
            if row["last_seen"] < now-300:
                conn.execute("UPDATE auth_sessions SET last_seen=? WHERE id=?", (now,row["session_id"]))
    if not row: _fail(401, "SESSION_EXPIRED")
    return dict(row)


def require_user(request: Request):
    return _public(_active_session(request))


def _new_session(conn, request, response, uid):
    now = _now()
    previous = request.cookies.get(_cookie_name(),"")
    if previous and len(previous) <= 100:
        conn.execute("DELETE FROM auth_sessions WHERE token_hash=?",(_digest(previous),))
    conn.execute("DELETE FROM auth_sessions WHERE expires_at<=? OR last_seen<=?",(now,now-IDLE_AGE))
    raw = _token(32); sid = _token(20)
    conn.execute("INSERT INTO auth_sessions VALUES (?,?,?,?,?,?,?)",
                 (sid,_digest(raw),uid,now,now,now+ABSOLUTE_AGE,_device(request)))
    conn.execute("""DELETE FROM auth_sessions WHERE user_id=? AND id NOT IN
        (SELECT id FROM auth_sessions WHERE user_id=? ORDER BY created_at DESC,rowid DESC LIMIT 12)""",
        (uid,uid))
    response.set_cookie(_cookie_name(),raw,max_age=ABSOLUTE_AGE,**_cookie_settings())
    response.headers["Cache-Control"] = "no-store"


@router.post("/register", status_code=201)
def register(body: Register, request: Request, response: Response):
    _bound_request(request)
    name, email = _clean_name(body.name), _email_input(body.email)
    password = _password_policy(body.password)
    _rate_limits(request,"register",email,5,30,3600)
    verified = account_mail.enabled()
    if verified:
        account_mail.consume(email,body.challenge_id,body.email_code,_transaction)
    key, uid, digest = _new_recovery(), _token(18), _hash_password(password)
    try:
        with _transaction() as conn:
            conn.execute("INSERT INTO users(id,email,name,password_hash,recovery_hash,created_at) VALUES (?,?,?,?,?,?)",
                         (uid,email,name,digest,_recovery_digest(key),_now()))
            if verified:
                conn.execute("INSERT INTO auth_verified_emails VALUES(?,?)",(uid,_now()))
            _new_session(conn,request,response,uid)
    except sqlite3.IntegrityError:
        _fail(409,"EMAIL_REGISTER_FAILED")
    return {"user":{"id":uid,"email":email,"name":name,"email_verified":verified},"recovery_code":key}


@router.post("/login")
def login(body: Login, request: Request, response: Response):
    _bound_request(request)
    email = _email_input(body.email)
    _rate_limits(request,"login",email,12,90)
    with _transaction() as conn:
        row = conn.execute("SELECT * FROM users WHERE email=?",(email,)).fetchone()
    if not _matches(body.password, row["password_hash"] if row else None) or not row:
        _fail(401,"LOGIN_INVALID")
    with _transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute("SELECT u.*,EXISTS(SELECT 1 FROM auth_verified_emails v WHERE v.user_id=u.id) AS email_verified FROM users u WHERE u.id=? AND u.password_hash=?",
                               (row["id"],row["password_hash"])).fetchone()
        if not current: _fail(401,"ACCOUNT_REVISION_EXPIRED")
        _new_session(conn,request,response,row["id"])
    return {"user":_public(current)}


@router.get("/me")
def me(request: Request):
    return {"user":require_user(request)}


@router.post("/logout")
def logout(request: Request, response: Response):
    _bound_request(request)
    raw = request.cookies.get(_cookie_name(),"")
    if raw and len(raw)<=100:
        with _transaction() as conn:
            conn.execute("DELETE FROM auth_sessions WHERE token_hash=?",(_digest(raw),))
    response.delete_cookie(_cookie_name(),**_cookie_settings())
    return {"ok":True}


@router.get("/sessions")
def list_sessions(request: Request):
    user = _active_session(request); now = _now()
    with _transaction() as conn:
        rows = conn.execute("""SELECT id,device,created_at,last_seen,expires_at FROM auth_sessions
             WHERE user_id=? AND expires_at>? AND last_seen>? ORDER BY last_seen DESC, rowid DESC""",
             (user["id"],now,now-IDLE_AGE)).fetchall()
    return {"sessions":[{**dict(r),"current":r["id"]==user["session_id"]} for r in rows]}


@router.delete("/sessions/{sid}")
def delete_session(sid: str, request: Request, response: Response):
    user = _active_session(request)
    with _transaction() as conn:
        removed = conn.execute("DELETE FROM auth_sessions WHERE user_id=? AND id=?",(user["id"],sid)).rowcount
    if not removed: _fail(404, "SESSION_NOT_FOUND")
    if sid == user["session_id"]:
        response.delete_cookie(_cookie_name(),**_cookie_settings())
    return {"ok":True}


@router.patch("/profile")
def update_profile(body: Profile, request: Request):
    user = require_user(request); name = _clean_name(body.name)
    with _transaction() as conn: conn.execute("UPDATE users SET name=? WHERE id=?",(name,user["id"]))
    return {"user":{**user,"name":name}}


def _reauth(request, password):
    user = require_user(request)
    _rate_limits(request,"reauth",user["id"],12,90)
    with _transaction() as conn:
        row = conn.execute("SELECT password_hash FROM users WHERE id=?",(user["id"],)).fetchone()
    if not row or not _matches(password,row["password_hash"]): _fail(401,"CURRENT_PASSWORD_INVALID")
    return user, row["password_hash"]


@router.post("/password")
def change_password(body: ChangePassword, request: Request, response: Response):
    value = _password_policy(body.new_password)
    user, old = _reauth(request,body.current_password)
    if unicodedata.normalize("NFC",body.current_password) == value: _fail(422, "PASSWORD_UNCHANGED")
    digest = _hash_password(value)
    with _transaction() as conn:
        changed = conn.execute("UPDATE users SET password_hash=? WHERE id=? AND password_hash=?",(digest,user["id"],old)).rowcount
        if changed != 1: _fail(409,"ACCOUNT_REVISION_CONFLICT")
        conn.execute("DELETE FROM auth_sessions WHERE user_id=?",(user["id"],))
        conn.execute("DELETE FROM auth_email_recovery WHERE user_id=?",(user["id"],))
        _new_session(conn,request,response,user["id"])
    return {"ok":True}


@router.post("/recovery-code")
def replace_recovery(body: PasswordOnly, request: Request):
    user, old = _reauth(request,body.password); key = _new_recovery()
    with _transaction() as conn:
        changed = conn.execute("UPDATE users SET recovery_hash=? WHERE id=? AND password_hash=?",
                               (_recovery_digest(key),user["id"],old)).rowcount
        if changed != 1: _fail(409,"ACCOUNT_REVISION_CONFLICT")
        conn.execute("DELETE FROM auth_email_recovery WHERE user_id=?",(user["id"],))
    return {"recovery_code":key}


@router.post("/recover")
def recover(body: Recover, request: Request):
    _bound_request(request)
    email, value = _email_input(body.email),_password_policy(body.new_password)
    # Recovery should never clear a different account's current browser session.
    if request.cookies.get(_cookie_name()):
        try: current = _active_session(request)
        except HTTPException as err:
            if err.status_code != 401: raise
            current = None
        if current and current["email"] != email: raise AccountChanged()
    _rate_limits(request,"recover",email,8,40,3600)
    old_key = _recovery_digest(body.recovery_code)
    with _transaction() as conn:
        row = conn.execute("SELECT id FROM users WHERE email=? AND recovery_hash=?",(email,old_key)).fetchone()
    if not row: _fail(400, "RECOVERY_KEY_INVALID")
    digest, key = _hash_password(value), _new_recovery()
    with _transaction() as conn:
        changed = conn.execute("UPDATE users SET password_hash=?,recovery_hash=? WHERE id=? AND recovery_hash=?",
             (digest,_recovery_digest(key),row["id"],old_key)).rowcount
        if changed != 1: _fail(400, "RECOVERY_KEY_USED")
        conn.execute("DELETE FROM auth_sessions WHERE user_id=?",(row["id"],))
        conn.execute("DELETE FROM auth_email_recovery WHERE user_id=?",(row["id"],))
    # Every prior session is revoked in storage. Do not set an empty cookie in
    # this response: another tab may have signed into a different account while
    # the password recovery was being committed or its response was in transit.
    return {"ok":True,"recovery_code":key}


class CloseAccount(PasswordOnly):
    confirm: bool


@router.delete("/account")
def close_account(body: CloseAccount, request: Request, response: Response):
    if body.confirm is not True:
        _fail(422, "ACCOUNT_DELETE_CONFIRM_REQUIRED")
    user, old = _reauth(request, body.password)
    with _transaction() as conn:
        original_ids=[r[0] for r in conn.execute("""SELECT a.id FROM item_attachments a
            JOIN items i ON i.id=a.item_id WHERE i.owner_id=?""",(user["id"],))]
        changed = conn.execute("DELETE FROM users WHERE id=? AND password_hash=?", (user["id"], old)).rowcount
        if changed != 1:
            _fail(409, "ACCOUNT_REVISION_CONFLICT")
    # Revocation and original cleanup entries committed together.
    from .items import try_drain_deleted_attachments
    try_drain_deleted_attachments(original_ids)
    response.delete_cookie(_cookie_name(), **_cookie_settings())
    return {"ok": True}

@router.get("/config")
def public_config():
    return {"registration_email_verification":account_mail.enabled(),"recovery":"key",
            "email_password_recovery":account_mail.enabled()}


@router.post("/email-code")
def email_code(body: StartEmailCheck, request: Request):
    _bound_request(request)
    if not account_mail.enabled():
        _fail(404, "RECOVERY_KEY_ONLY")
    address=_email_input(body.email)
    _rate_limits(request,"send-email",address,4,20,3600)
    # Installation-wide cap bounds outbound mail even when source addresses vary.
    _rate_limits(request,"send-email-daily","installation",500,120,86400)
    return account_mail.issue(address,_transaction,api_language(request.headers)[0])


@router.post("/verify-email")
def verify_existing_email(body: FinishEmailCheck, request: Request):
    if not account_mail.enabled(): _fail(404, "RECOVERY_KEY_ONLY")
    user=require_user(request)
    _rate_limits(request,"verify-email",user["id"],10,40,3600)
    account_mail.consume(user["email"],body.challenge_id,body.email_code,_transaction)
    with _transaction() as conn:
        conn.execute("INSERT INTO auth_verified_emails VALUES(?,?) ON CONFLICT(user_id) DO NOTHING",(user["id"],_now()))
    return {"user":{**user,"email_verified":True}}

@router.post("/recover-email/start")
def email_recovery_start(body: StartEmailCheck, request: Request, background_tasks: BackgroundTasks):
    if not account_mail.enabled(): _fail(404,"RECOVERY_KEY_ONLY")
    _bound_request(request)
    address=_email_input(body.email)
    _rate_limits(request,"recover-email-send",address,4,20,3600)
    _rate_limits(request,"send-email-daily","installation",500,120,86400)
    return account_mail.issue_recovery(address,_transaction,background_tasks,api_language(request.headers)[0])


@router.post("/recover-email/complete")
def email_recovery_complete(body: RecoverEmail, request: Request, background_tasks: BackgroundTasks):
    if not account_mail.enabled(): _fail(404,"RECOVERY_KEY_ONLY")
    _bound_request(request)
    address,value=_email_input(body.email),_password_policy(body.new_password)
    if request.cookies.get(_cookie_name()):
        try: current=_active_session(request)
        except HTTPException as err:
            if err.status_code!=401: raise
            current=None
        if current and current["email"]!=address: raise AccountChanged()
    _rate_limits(request,"recover-email-finish",address,12,60,3600)
    proof=account_mail.prove_recovery(address,body.challenge_id,body.email_code,_transaction)
    digest,key=_hash_password(value),_new_recovery()
    with _transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        account_mail.finish_recovery(conn,proof,address,digest,_recovery_digest(key))
    background_tasks.add_task(account_mail.notify_password_reset,address,api_language(request.headers)[0])
    # Server-side revocation is complete; avoid clearing a later sign-in cookie.
    return {"ok":True,"recovery_code":key}
