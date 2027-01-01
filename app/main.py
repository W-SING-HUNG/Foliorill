"""Application entry point. Run with uvicorn app.main:app."""
import asyncio
import logging
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from starlette.datastructures import Headers
from .static_assets import PublicAssets
from .i18n import Problem,api_language,message as problem_response,page_language,explicit_page_language
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import auth, db, items, actions, passport, service_kit, public_origin

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
LOG = logging.getLogger("foliorill")
CSP=("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
     "img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; "
     "media-src 'self' blob:; worker-src 'self'; object-src 'none'; frame-src 'none'; "
     "frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
class BrowserBoundary:
    def __init__(self, app):
        self.app=app
        self.upload_slots=asyncio.Semaphore(4)
    async def __call__(self,scope,receive,send):
        if scope["type"]!="http":
            return await self.app(scope,receive,send)
        h=Headers(scope=scope)
        method=scope["method"].upper()
        path=scope["path"]
        async def wrapped_send(message):
            if message["type"]=="http.response.start":
                hdr=list(message.get("headers",[])); existing={k.lower() for k,v in hdr}
                extra=[(b"referrer-policy",b"no-referrer"),(b"x-frame-options",b"DENY"),(b"x-content-type-options",b"nosniff"),(b"permissions-policy",b"geolocation=(), microphone=(), camera=()"),(b"content-security-policy",CSP.encode())]
                if path.startswith(("/p/","/api/public/","/app","/account","/import","/backup")):
                    extra.append((b"x-robots-tag",b"noindex, nofollow, noarchive"))
                if not path.startswith("/assets/"):
                    extra.append((b"cache-control",b"no-store"))
                hdr.extend((k,v) for k,v in extra if k not in existing)
                message=dict(message,headers=hdr)
            await send(message)
        async def fail(code,msg):
            return await problem_response(code,msg,h)(scope,receive,wrapped_send)
        if method not in {"GET","HEAD","OPTIONS"}:
            try:
                expected=public_origin.configured() or public_origin.for_host(scope["scheme"],h.get("host",""))
            except ValueError:
                return await fail(400,"ORIGIN_CONFIGURATION_INVALID")
            origin=h.get("origin")
            if h.get("sec-fetch-site")=="cross-site" or (origin is not None and origin.rstrip("/")!=expected):
                return await fail(403,"CROSS_SITE_REQUEST")
            media=h.get("content-type","").split(";")[0].strip().lower()
            if media not in ("","application/json","multipart/form-data"):
                return await fail(415,"UNSUPPORTED_REQUEST_FORMAT")
            limit=13*1024*1024 if media=="multipart/form-data" else 128*1024
            try:
                if int(h.get("content-length","0"))>limit:
                    return await fail(413,"REQUEST_SIZE_LIMIT")
            except ValueError:
                return await fail(400,"REQUEST_LENGTH_INVALID")
            # Buffer no more than limit before the framework sees multipart bodies. This
            # also enforces the limit for chunked uploads and omitted Content-Length.
            slot=False
            if media=="multipart/form-data":
                try:
                    await asyncio.wait_for(self.upload_slots.acquire(),timeout=.15)
                    slot=True
                except TimeoutError:
                    return await fail(429,"UPLOAD_BUSY")
            try:
                body=bytearray()
                try:
                    async with asyncio.timeout(90):
                        while True:
                            message=await receive()
                            if message["type"]=="http.disconnect": return
                            chunk=message.get("body",b"")
                            if len(body)+len(chunk)>limit:
                                return await fail(413,"REQUEST_SIZE_LIMIT")
                            body.extend(chunk)
                            if not message.get("more_body"): break
                except TimeoutError:
                    return await fail(408,"UPLOAD_TIMEOUT")
                consumed=False
                async def replay():
                    nonlocal consumed
                    if consumed: return await receive()
                    consumed=True
                    return {"type":"http.request","body":bytes(body),"more_body":False}
                return await self.app(scope,replay,wrapped_send)
            finally:
                if slot: self.upload_slots.release()
        return await self.app(scope,receive,wrapped_send)

async def maintain_original_cleanup(stop,interval=30):
    while not stop.is_set():
        try:await asyncio.wait_for(stop.wait(),timeout=interval)
        except TimeoutError:await asyncio.to_thread(items.try_drain_deleted_attachments)


@asynccontextmanager
async def lifespan(app):
    public_origin.configured()
    db.init(); auth.init(); items.init(); passport.init()
    stop=asyncio.Event()
    maintenance=asyncio.create_task(maintain_original_cleanup(stop))
    try:yield
    finally:
        stop.set()
        await maintenance

app=FastAPI(title="Foliorill",docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
app.add_middleware(BrowserBoundary)
app.include_router(auth.router)
app.include_router(actions.router)
app.include_router(items.router)
app.include_router(passport.router)
app.include_router(service_kit.router)

@app.exception_handler(StarletteHTTPException)
async def http_error(request,exc):
    if exc.status_code==404 and not request.url.path.startswith(("/api/","/assets/")):
        return page("not-found.html",request,status_code=404)
    if isinstance(exc,Problem):
        lang,explicit=api_language(request.headers)
        headers=dict(exc.headers or {})
        if explicit:headers["Content-Language"]=lang
        return JSONResponse(exc.body(lang,explicit),status_code=exc.status_code,headers=headers)
    # Framework-generated 404/405 responses retain legacy details for old clients.
    _,explicit=api_language(request.headers)
    if explicit:
        return problem_response(exc.status_code,{404:"API_NOT_FOUND",405:"METHOD_NOT_ALLOWED"}.get(exc.status_code,"OPERATION_UNAVAILABLE"),request.headers,headers=exc.headers)
    return JSONResponse({"detail":exc.detail},status_code=exc.status_code,headers=exc.headers)

@app.exception_handler(RequestValidationError)
async def invalid(request,exc):
    return problem_response(422,"VALIDATION_FAILED",request.headers)

@app.exception_handler(sqlite3.OperationalError)
async def db_error(request,exc):
    LOG.error("Storage operation unavailable: %s",type(exc).__name__)
    return problem_response(503,"STORAGE_UNAVAILABLE",request.headers,headers={"Retry-After":"3"})

@app.get("/api/health")
def health():
    c=db.connection()
    try:
        row=c.execute("""SELECT COUNT(*) FROM sqlite_schema WHERE type='table'
             AND name IN ('users','auth_sessions','items','item_events','item_attachments',
                          'item_import_batches','passports','pass_receipts','calendar_links',
                          'auth_email_checks','auth_verified_emails','auth_email_recovery','item_receipt_uploads','calendar_timezones','calendar_locales','item_discard_queue')""").fetchone()
        fields=c.execute("PRAGMA table_info(items)").fetchall()
        checks=c.execute("SELECT count(*) FROM sqlite_schema WHERE name IN ('item_remember_removed_upload','item_receipt_upload_attachment','item_receipt_upload_expiry','item_queue_deleted_original','item_discard_retry')").fetchone()[0]
        if (row[0]!=16 or not any(r["name"]=="archived_at" for r in fields) or checks!=5
            or not any(r["name"]=="content_sha256" for r in c.execute("PRAGMA table_info(item_attachments)"))
            or not {"owner_id","locale","changed_at"}.issubset({r["name"] for r in c.execute("PRAGMA table_info(calendar_locales)")})
            or not (db.data_root()/"item-files").is_dir()):
            raise Problem(503,"SERVICE_NOT_READY",headers={"Retry-After":"10"})
    finally: c.close()
    return {"status":"ok"}

def page(name,request,status_code=200):
    lang=page_language(request)
    path=WEB / "localized" / lang / name if lang!="zh-CN" else WEB/name
    if not path.is_file():
        path=WEB/name;lang="zh-CN"
    if not path.is_file(): raise Problem(404,"PAGE_NOT_FOUND")
    response=FileResponse(path,status_code=status_code,media_type="text/html; charset=utf-8",headers={"Content-Language":lang,"Cache-Control":"no-store"})
    selected=explicit_page_language(request)
    if selected and selected==lang and request.method=="GET":
        response.set_cookie("foliorill_locale",selected,max_age=31536000,samesite="lax",secure=request.url.scheme=="https",path="/")
    return response

@app.get("/")
def home(request:Request): return page("index.html",request)
@app.get("/guide")
def guide(request:Request): return page("guide.html",request)
@app.get("/demo")
def demo(request:Request): return page("demo.html",request)
@app.get("/login")
@app.get("/register")
def signin(request:Request): return page("auth.html",request)
@app.get("/account")
@app.get("/app")
@app.get("/import")
@app.get("/backup")
def protected(request:Request):
    try: auth.require_user(request)
    except HTTPException as err:
        if err.status_code==401: return RedirectResponse("/login?next=%2F"+request.url.path[1:] if request.url.path in ("/import","/backup") else "/login",status_code=303)
        raise
    return page({"/account":"auth.html","/import":"import.html","/backup":"backup.html","/app":"app.html"}[request.url.path],request)
@app.get("/p/{token}")
def public_passport(token:str,request:Request):
    return page("pass.html",request)
@app.get("/favicon.ico",include_in_schema=False)
def icon(): return FileResponse(WEB / "mark.svg",media_type="image/svg+xml")

app.mount("/assets",PublicAssets(directory=WEB),name="assets")
