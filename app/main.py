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
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import auth, db, items, passport, service_kit, public_origin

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
            return await JSONResponse({"detail":msg},status_code=code)(scope,receive,wrapped_send)
        if method not in {"GET","HEAD","OPTIONS"}:
            try:
                expected=public_origin.configured() or public_origin.for_host(scope["scheme"],h.get("host",""))
            except ValueError:
                return await fail(400,"网站地址配置不正确，请联系管理员。")
            origin=h.get("origin")
            if h.get("sec-fetch-site")=="cross-site" or (origin is not None and origin.rstrip("/")!=expected):
                return await fail(403,"请从本站重新提交。")
            media=h.get("content-type","").split(";")[0].strip().lower()
            if media not in ("","application/json","multipart/form-data"):
                return await fail(415,"不支持此种提交格式。")
            limit=13*1024*1024 if media=="multipart/form-data" else 128*1024
            try:
                if int(h.get("content-length","0"))>limit:
                    return await fail(413,"文件或内容超出大小限制。")
            except ValueError:
                return await fail(400,"请求长度无效。")
            # Buffer no more than limit before the framework sees multipart bodies. This
            # also enforces the limit for chunked uploads and omitted Content-Length.
            slot=False
            if media=="multipart/form-data":
                try:
                    await asyncio.wait_for(self.upload_slots.acquire(),timeout=.15)
                    slot=True
                except TimeoutError:
                    return await fail(429,"正在处理其他文件，请稍后再传。")
            try:
                body=bytearray()
                try:
                    async with asyncio.timeout(90):
                        while True:
                            message=await receive()
                            if message["type"]=="http.disconnect": return
                            chunk=message.get("body",b"")
                            if len(body)+len(chunk)>limit:
                                return await fail(413,"文件或内容超出大小限制。")
                            body.extend(chunk)
                            if not message.get("more_body"): break
                except TimeoutError:
                    return await fail(408,"上传超时，请重试。")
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
app.include_router(items.router)
app.include_router(passport.router)
app.include_router(service_kit.router)

@app.exception_handler(StarletteHTTPException)
async def http_error(request,exc):
    if exc.status_code==404 and not request.url.path.startswith(("/api/","/assets/")):
        return FileResponse(WEB / "not-found.html",status_code=404,media_type="text/html; charset=utf-8")
    value={"detail":exc.detail}
    if isinstance(exc,auth.AccountChanged): value["code"]=exc.code
    return JSONResponse(value,status_code=exc.status_code,headers=exc.headers)

@app.exception_handler(RequestValidationError)
async def invalid(_,exc):
    return JSONResponse({"detail":"有一项信息格式不正确，请检查后重试。"},status_code=422)

@app.exception_handler(sqlite3.OperationalError)
async def db_error(request,exc):
    LOG.error("Storage operation unavailable: %s",type(exc).__name__)
    return JSONResponse({"detail":"存储暂时不可用，请稍后再试。"},status_code=503,headers={"Retry-After":"3"})

@app.get("/api/health")
def health():
    c=db.connection()
    try:
        row=c.execute("""SELECT COUNT(*) FROM sqlite_schema WHERE type='table'
             AND name IN ('users','auth_sessions','items','item_events','item_attachments',
                          'item_import_batches','passports','pass_receipts','calendar_links',
                          'auth_email_checks','auth_verified_emails','auth_email_recovery','item_receipt_uploads','calendar_timezones','item_discard_queue')""").fetchone()
        fields=c.execute("PRAGMA table_info(items)").fetchall()
        checks=c.execute("SELECT count(*) FROM sqlite_schema WHERE name IN ('item_remember_removed_upload','item_receipt_upload_attachment','item_receipt_upload_expiry','item_queue_deleted_original','item_discard_retry')").fetchone()[0]
        if (row[0]!=15 or not any(r["name"]=="archived_at" for r in fields) or checks!=5
            or not any(r["name"]=="content_sha256" for r in c.execute("PRAGMA table_info(item_attachments)"))
            or not (db.data_root()/"item-files").is_dir()):
            raise HTTPException(503,"服务尚未就绪。",headers={"Retry-After":"10"})
    finally: c.close()
    return {"status":"ok"}

def page(name):
    path=WEB / name
    if not path.is_file(): raise HTTPException(404,"页面不存在。")
    return FileResponse(path,media_type="text/html; charset=utf-8")

@app.get("/")
def home(): return page("index.html")
@app.get("/guide")
def guide(): return page("guide.html")
@app.get("/demo")
def demo(): return page("demo.html")
@app.get("/login")
@app.get("/register")
def signin(): return page("auth.html")
@app.get("/account")
@app.get("/app")
@app.get("/import")
@app.get("/backup")
def protected(request:Request):
    try: auth.require_user(request)
    except HTTPException as err:
        if err.status_code==401: return RedirectResponse("/login?next=%2F"+request.url.path[1:] if request.url.path in ("/import","/backup") else "/login",status_code=303)
        raise
    return page({"/account":"auth.html","/import":"import.html","/backup":"backup.html","/app":"app.html"}[request.url.path])
@app.get("/p/{token}")
def public_passport(token:str):
    return page("pass.html")
@app.get("/favicon.ico",include_in_schema=False)
def icon(): return FileResponse(WEB / "mark.svg",media_type="image/svg+xml")

app.mount("/assets",PublicAssets(directory=WEB),name="assets")
