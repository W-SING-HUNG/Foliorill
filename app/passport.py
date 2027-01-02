"""Private, revocable item snapshots and portable owner exports."""
import csv
import hashlib
import io
import json
import os
import re
import secrets
import tempfile
import threading
import uuid
import zipfile
from contextlib import ExitStack, closing
from datetime import date, datetime, timedelta, timezone
from html import escape
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import db, items, public_origin
from .auth import require_user
from .portable_values import spreadsheet_formula_risk
from .document_refs import document_link, document_refs, linked_block, relationship_index, selected_links

from .i18n import Problem,api_language,translate,export_language,record_kind_label

router=APIRouter()
FIELDS={"category":"类别","brand":"品牌","model":"型号","purchased_on":"购入日期","warranty_until":"保修截止日"}
META={**FIELDS,"return_until":"退换截止日","merchant":"购买渠道","serial":"序列号","price":"购入金额","currency":"币种","notes":"备注","archived_at":"归档时间"}
TOKEN_RE=re.compile(r"^[A-Za-z0-9_-]{32}$")

def now(): return datetime.now(timezone.utc).replace(microsecond=0)
def init():
    with closing(db.connection()) as c, c:
        c.executescript("""
          CREATE TABLE IF NOT EXISTS passports(
            id TEXT PRIMARY KEY, item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
            token TEXT UNIQUE NOT NULL, fields TEXT NOT NULL, snapshot TEXT NOT NULL,
            created_at TEXT NOT NULL, expires_at TEXT NOT NULL);
          CREATE INDEX IF NOT EXISTS pass_item_idx ON passports(item_id,created_at);
          CREATE TABLE IF NOT EXISTS calendar_links(
            owner_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            digest TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, tz_offset INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS calendar_timezones(
    owner_id TEXT PRIMARY KEY REFERENCES calendar_links(owner_id) ON DELETE CASCADE,
    zone_name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS calendar_locales(
    owner_id TEXT PRIMARY KEY REFERENCES calendar_links(owner_id) ON DELETE CASCADE,
    locale TEXT NOT NULL CHECK(locale IN ('zh-CN','en')),
    changed_at TEXT NOT NULL
);
          CREATE TABLE IF NOT EXISTS pass_receipts(
            pass_id TEXT NOT NULL REFERENCES passports(id) ON DELETE CASCADE,
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            copy_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
            PRIMARY KEY(pass_id,user_id));
        """)

class PassInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    fields:list[str]=Field(default_factory=list,max_length=len(FIELDS))
    expires_days:int=Field(default=7,ge=1,le=90,strict=True)

def private_record(row):
    return {"id":row["id"],"url":"/p/"+row["token"],"fields":json.loads(row["fields"]),
            "created_at":row["created_at"],"expires_at":row["expires_at"]}

def owner_or_404(c,user_id,item_id):
    if not c.execute("SELECT 1 FROM items WHERE id=? AND owner_id=?",(item_id,user_id)).fetchone():
        raise Problem(404,"ITEM_NOT_FOUND_ALT")

@router.post("/api/items/{item_id}/passes",status_code=201)
def create_pass(item_id:str,payload:PassInput,user=Depends(require_user),
                request_key:str|None=Header(default=None,alias="Idempotency-Key"),
                if_match:str|None=Header(default=None,alias="If-Match")):
    if any(x not in FIELDS for x in payload.fields):
        raise Problem(422,"PASS_FIELDS_INVALID")
    if request_key is not None and not items._ID.fullmatch(request_key):
        raise Problem(422,"PASS_KEY_INVALID")
    names=list(dict.fromkeys(payload.fields))
    # The receipt identifies an intent, not the published snapshot or secret URL.
    batch="pass:"+item_id+":"+request_key if request_key is not None else None
    digest=hashlib.sha256(json.dumps([sorted(names),payload.expires_days],separators=(",",":")).encode()).hexdigest()
    with closing(db.connection()) as c, c:
        c.execute("BEGIN IMMEDIATE")
        row=c.execute("SELECT * FROM items WHERE id=? AND owner_id=?",(item_id,user["id"])).fetchone()
        if not row: raise Problem(404,"ITEM_NOT_FOUND_ALT")
        created=now(); created_at=created.isoformat()
        c.execute("DELETE FROM passports WHERE item_id=? AND expires_at<=?",(item_id,created_at))
        if batch:
            cutoff=(datetime.now(timezone.utc)-timedelta(days=2)).isoformat(timespec="microseconds").replace("+00:00","Z")
            c.execute("DELETE FROM item_import_batches WHERE owner_id=? AND batch_id>='pass:' AND batch_id<'pass;' AND created_at<?",(user["id"],cutoff))
            receipt=c.execute("SELECT digest,result_json FROM item_import_batches WHERE owner_id=? AND batch_id=?",(user["id"],batch)).fetchone()
            if receipt:
                prior=c.execute("SELECT * FROM passports WHERE item_id=? AND id=?",(item_id,json.loads(receipt["result_json"])["id"])).fetchone()
                if prior is None:
                    raise Problem(410,"PASS_REMOVED")
                if receipt["digest"]!=digest:
                    raise Problem(409,"PASS_INTENT_CONFLICT")
                return {"pass":private_record(prior),"replayed":True}
        # The item displayed for confirmation must still be current. A replay
        # above confirms the original immutable snapshot, not a new disclosure.
        if if_match is not None and if_match!='"'+row["updated_at"]+'"':
            raise Problem(412,"PASS_REVISION_CONFLICT")
        if c.execute("SELECT COUNT(*) FROM passports WHERE item_id=?",(item_id,)).fetchone()[0]>=20:
            raise Problem(409,"PASS_CAPACITY")
        snap={"name":row["name"],**{key:row[key] for key in names if row[key] not in (None,"")}}
        ident=uuid.uuid4().hex; token=secrets.token_urlsafe(24)
        c.execute("INSERT INTO passports VALUES(?,?,?,?,?,?,?)",(ident,item_id,token,json.dumps(names),json.dumps(snap,ensure_ascii=False),created_at,(created+timedelta(days=payload.expires_days)).isoformat()))
        result={"pass":private_record(c.execute("SELECT * FROM passports WHERE id=?",(ident,)).fetchone())}
        if batch:
            c.execute("INSERT INTO item_import_batches VALUES(?,?,?,?,?)",
                      (user["id"],batch,digest,json.dumps({"id":ident}),items._now()))
            result["replayed"]=False
        return result

@router.get("/api/items/{item_id}/passes")
def list_passes(item_id:str,user=Depends(require_user)):
    with closing(db.connection()) as c:
        owner_or_404(c,user["id"],item_id)
        rows=c.execute("SELECT * FROM passports WHERE item_id=? AND expires_at>? ORDER BY created_at DESC,rowid DESC",(item_id,now().isoformat())).fetchall()
    return {"passes":[private_record(row) for row in rows]}

@router.delete("/api/items/{item_id}/passes/{pass_id}",status_code=204)
def revoke(item_id:str,pass_id:str,user=Depends(require_user)):
    with closing(db.connection()) as c, c:
        owner_or_404(c,user["id"],item_id)
        if not c.execute("DELETE FROM passports WHERE id=? AND item_id=?",(pass_id,item_id)).rowcount:
            raise Problem(404,"PASS_NOT_FOUND")
    return Response(status_code=204)

@router.get("/api/public/{token}")
def public_detail(token:str):
    if TOKEN_RE.fullmatch(token):
        with closing(db.connection()) as c:
            row=c.execute("SELECT snapshot,created_at,expires_at FROM passports WHERE token=? AND expires_at>?",(token,now().isoformat())).fetchone()
        if row: return {"item":json.loads(row["snapshot"]),"created_at":row["created_at"],"expires_at":row["expires_at"]}
    raise Problem(404,"PASS_UNAVAILABLE")

@router.post("/api/public/{token}/save")
def receive_copy(token:str,user=Depends(require_user)):
    missing=Problem(404,"PASS_UNAVAILABLE")
    if not TOKEN_RE.fullmatch(token): raise missing
    with closing(db.connection()) as c, c:
        c.execute("BEGIN IMMEDIATE")
        row=c.execute("""SELECT p.*,i.owner_id FROM passports p JOIN items i ON p.item_id=i.id
                         WHERE p.token=? AND p.expires_at>?""",(token,now().isoformat())).fetchone()
        if not row: raise missing
        if row["owner_id"]==user["id"]:
            return {"item_id":row["item_id"],"created":False}
        prior=c.execute("SELECT copy_id FROM pass_receipts WHERE pass_id=? AND user_id=?",(row["id"],user["id"])).fetchone()
        if prior: return {"item_id":prior["copy_id"],"created":False}
        if c.execute("SELECT COUNT(*) FROM items WHERE owner_id=?",(user["id"],)).fetchone()[0]>=items.MAX_ITEMS:
            raise Problem(409,"ITEM_CAPACITY_RECEPTION")
        val=json.loads(row["snapshot"]);copy_id=uuid.uuid4().hex;stamp=now().isoformat()
        c.execute("INSERT INTO items(id,owner_id,name,category,brand,model,purchased_on,warranty_until,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (copy_id,user["id"],val["name"],val.get("category",""),val.get("brand",""),val.get("model",""),val.get("purchased_on"),val.get("warranty_until"),stamp,stamp))
        c.execute("INSERT INTO pass_receipts(pass_id,user_id,copy_id) VALUES(?,?,?)",(row["id"],user["id"],copy_id))
        return {"item_id":copy_id,"created":True}

def utc_stamp(): return now().strftime("%Y%m%dT%H%M%SZ")
def ics_value(s):
    return str(s or "").replace("\\","\\\\").replace("\r\n","\n").replace("\r","\n").replace("\n","\\n").replace(";","\\;").replace(",","\\,")
def ics_fold(s):
    out=[]; line=""; count=0
    for ch in s:
        size=len(ch.encode("utf-8"))
        if count+size>75: out.append(line); line=" "; count=1
        line+=ch; count+=size
    return "\r\n".join([*out,line])

def calendar_zone(name: str):
    if (not re.fullmatch(r"[A-Za-z][A-Za-z0-9_+\-]*(/[A-Za-z0-9_+\-]+)*", name)
            or name.startswith(("posix/", "right/")) or name in ("localtime", "posixrules")):
        raise Problem(422, "TIMEZONE_INVALID")
    try:
        return ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError):
        raise Problem(422, "TIMEZONE_INVALID") from None

def calendar_for_owner(owner_id: str, tz_offset: int, subscribed: bool = False, tz_name: str | None = None, lang: str = "zh-CN", language_changed: str | None = None):
    instant=now()
    today=instant.astimezone(calendar_zone(tz_name)).date() if tz_name else (instant+timedelta(minutes=tz_offset)).date()
    with closing(db.connection()) as c:
        rows=c.execute("SELECT id,name,return_until,warranty_until,updated_at FROM items WHERE owner_id=? AND archived_at IS NULL ORDER BY id",(owner_id,)).fetchall()
    lines=["BEGIN:VCALENDAR","VERSION:2.0","PRODID:-//Foliorill//Calendar//ZH-CN","CALSCALE:GREGORIAN","METHOD:PUBLISH","X-WR-CALNAME:"+ics_value(translate("documents.calendar.name",lang))]
    if subscribed:
        lines+=["REFRESH-INTERVAL;VALUE=DURATION:PT12H","X-PUBLISHED-TTL:PT12H"]
    for row in rows:
        stamp=datetime.fromisoformat(row["updated_at"].replace("Z","+00:00")).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        if language_changed:
            stamp=max(stamp,datetime.fromisoformat(language_changed.replace("Z","+00:00")).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
        for field,label in (("return_until",translate("documents.calendar.return",lang)),("warranty_until",translate("documents.calendar.warranty",lang))):
            if not row[field]: continue
            try: when=date.fromisoformat(row[field])
            except (TypeError,ValueError): continue
            if when<today: continue
            lines+=["BEGIN:VEVENT",f"UID:{row['id']}-{field}@foliorill.local",f"DTSTAMP:{stamp}",f"LAST-MODIFIED:{stamp}","DTSTART;VALUE=DATE:"+when.strftime("%Y%m%d")]
            if when < date.max: lines+=["DTEND;VALUE=DATE:"+(when+timedelta(days=1)).strftime("%Y%m%d")]
            lines+=["SUMMARY:"+ics_value(f"{row['name']} · {label}"),"TRANSP:TRANSPARENT","BEGIN:VALARM","ACTION:DISPLAY","TRIGGER:-P3D","DESCRIPTION:"+ics_value(f"{row['name']} · {label}"),"END:VALARM","END:VEVENT"]
    lines+=["END:VCALENDAR"]
    return Response("\r\n".join(map(ics_fold,lines))+"\r\n",media_type="text/calendar; charset=utf-8",headers={"Content-Disposition":('inline' if subscribed else 'attachment')+'; filename="foliorill-dates.ics"',"Cache-Control":"private, no-store","X-Robots-Tag":"noindex, nofollow, noarchive","Content-Language":lang})


@router.get("/api/calendar.ics")
def calendar(request:Request,tz_offset: int = Query(default=0, ge=-840, le=840), user=Depends(require_user)):
    return calendar_for_owner(user["id"],tz_offset,lang=export_language(request))

def subscription_origin():
    origin=public_origin.configured()
    enabled=os.getenv("FOLIORILL_CALENDAR_SUBSCRIPTIONS","0").strip()=="1"
    return origin if enabled and origin.startswith("https://") else ""

class CalendarLinkInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    tz_offset:int=Field(default=0,ge=-840,le=840,strict=True)
    tz_name:str | None=Field(default=None,min_length=1,max_length=96,strict=True)
    lang:Literal["zh-CN","en"] | None=None

    @field_validator("lang",mode="before")
    @classmethod
    def language(cls,v):
        if v is None:raise ValueError("Invalid language")
        return v

@router.get("/api/calendar/subscription")
def subscription_info(request:Request,user=Depends(require_user)):
    with closing(db.connection()) as c:
        r=c.execute("SELECT l.created_at,l.tz_offset,z.zone_name,g.locale FROM calendar_links l LEFT JOIN calendar_timezones z ON z.owner_id=l.owner_id LEFT JOIN calendar_locales g ON g.owner_id=l.owner_id WHERE l.owner_id=?",(user["id"],)).fetchone()
    return {"available":bool(subscription_origin()),"active":bool(r),"created_at":r["created_at"] if r else None,
            **({"tz_offset":r["tz_offset"],"tz_name":r["zone_name"],**({"lang":r["locale"] or "zh-CN"} if api_language(request.headers)[1] else {})} if r else {})}

def _set_calendar_language(c,owner,lang,stamp):
    if lang is not None:
        c.execute("""INSERT INTO calendar_locales(owner_id,locale,changed_at) VALUES(?,?,?)
            ON CONFLICT(owner_id) DO UPDATE SET locale=excluded.locale,changed_at=excluded.changed_at
            WHERE calendar_locales.locale<>excluded.locale""",(owner,lang,stamp))

@router.post("/api/calendar/subscription",status_code=201)
def create_subscription(payload:CalendarLinkInput,request:Request,user=Depends(require_user)):
    origin=subscription_origin()
    if not origin: raise Problem(409,"CALENDAR_DISABLED")
    if payload.tz_name is not None: calendar_zone(payload.tz_name)
    token=secrets.token_urlsafe(32); digest=hashlib.sha256(token.encode("ascii")).hexdigest(); stamp=now().isoformat()
    with closing(db.connection()) as c, c:
        c.execute("""INSERT INTO calendar_links(owner_id,digest,created_at,tz_offset) VALUES(?,?,?,?)
          ON CONFLICT(owner_id) DO UPDATE SET digest=excluded.digest, created_at=excluded.created_at,tz_offset=excluded.tz_offset""",
          (user["id"],digest,stamp,payload.tz_offset))
        if payload.tz_name:
            c.execute("INSERT INTO calendar_timezones(owner_id,zone_name) VALUES(?,?) ON CONFLICT(owner_id) DO UPDATE SET zone_name=excluded.zone_name", (user["id"],payload.tz_name))
        else:
            c.execute("DELETE FROM calendar_timezones WHERE owner_id=?", (user["id"],))
        _set_calendar_language(c,user["id"],payload.lang,stamp)
        lang=c.execute("SELECT locale FROM calendar_locales WHERE owner_id=?",(user["id"],)).fetchone()
    return {"url":origin+"/calendar/"+token+".ics","created_at":stamp,**({"lang":lang[0] if lang else "zh-CN"} if api_language(request.headers)[1] else {})}

@router.patch("/api/calendar/subscription", status_code=204)
def update_subscription_zone(payload: CalendarLinkInput, user=Depends(require_user)):
    if not subscription_origin(): raise Problem(409, "CALENDAR_DISABLED")
    if not payload.tz_name and payload.lang is None: raise Problem(422, "TIMEZONE_INVALID")
    if payload.tz_name:calendar_zone(payload.tz_name)
    with closing(db.connection()) as c, c:
        c.execute("BEGIN IMMEDIATE")
        if not c.execute("SELECT 1 FROM calendar_links WHERE owner_id=?",(user["id"],)).fetchone():
            raise Problem(404, "CALENDAR_NOT_SUBSCRIBED")
        if payload.tz_name:
            c.execute("UPDATE calendar_links SET tz_offset=? WHERE owner_id=?", (payload.tz_offset,user["id"]))
            c.execute("INSERT INTO calendar_timezones(owner_id,zone_name) VALUES(?,?) ON CONFLICT(owner_id) DO UPDATE SET zone_name=excluded.zone_name",(user["id"],payload.tz_name))
        _set_calendar_language(c,user["id"],payload.lang,now().isoformat())
    return Response(status_code=204)

@router.delete("/api/calendar/subscription",status_code=204)
def revoke_subscription(user=Depends(require_user)):
    with closing(db.connection()) as c, c:
        c.execute("DELETE FROM calendar_links WHERE owner_id=?",(user["id"],))
    return Response(status_code=204)

@router.api_route("/calendar/{token}.ics",methods=["GET","HEAD"])
def subscription(token:str):
    if subscription_origin() and re.fullmatch(r"[a-zA-Z0-9_-]{43}",token):
        with closing(db.connection()) as c:
            r=c.execute("SELECT l.owner_id,l.tz_offset,z.zone_name,g.locale,g.changed_at FROM calendar_links l LEFT JOIN calendar_timezones z ON z.owner_id=l.owner_id LEFT JOIN calendar_locales g ON g.owner_id=l.owner_id WHERE l.digest=?",
                (hashlib.sha256(token.encode("ascii")).hexdigest(),)).fetchone()
        if r: return calendar_for_owner(r["owner_id"],r["tz_offset"],True,r["zone_name"],r["locale"] or "zh-CN",r["changed_at"])
    raise Problem(404,"CALENDAR_LINK_UNAVAILABLE")

def safe_leaf(name):
    # Windows and POSIX archive names must always be relative and flat.
    name=re.sub(r'[\x00-\x1f\x7f/\\:*?"<>|\u202a-\u202e\u2066-\u2069]','_',str(name or "")).strip(". ")
    stem, ext = os.path.splitext(name)
    if not ext or len(ext.encode("utf-8"))>12:
        stem,ext=name,""
    budget=120-len(ext.encode("utf-8"))
    base=(stem.encode("utf-8")[:budget].decode("utf-8","ignore")).strip(". ")
    return (base or "attachment")+ext

def cell(x):
    s=str(x if x is not None else "")
    return "'"+s if spreadsheet_formula_risk(s) else s
def csvstr(rows):
    f=io.StringIO(newline=""); w=csv.writer(f)
    for row in rows: w.writerow([cell(val) for val in row])
    return "\ufeff"+f.getvalue()

def text(x): return escape(str(x if x is not None else ""),quote=True)
_REPORT = json.loads(Path(__file__).with_name("item_report_layout.json").read_text("utf-8"))
_REPORT_HTML = "\n".join(_REPORT["document"])
_REPORT_FIELDS = re.compile(r"\{\{(name|date|style|metadata|events|attachments|lang|titleSuffix|brandline|prepared|facts|history|documents)\}\}")

def report_html(item,files,links,lang="zh-CN"):
    t=lambda key:translate("documents.report."+key,lang)
    def dl(pairs):
        return "".join("<div><dt>"+text(key)+"</dt><dd>"+text(value)+"</dd></div>" for key,value in pairs if value is not None and value!="")
    metadata=dl((t(key),item.get(key)) for key in META)
    events="".join("<li><time>"+text(e.get("date"))+"</time> · "+text(record_kind_label(e.get("kind"),lang))+"<b>"+text(e.get("title"))+"</b><p>"+text(e.get("notes"))+"</p>"+linked_block(links.get(e["id"]),lang)+"</li>" for e in item.get("events",[])) or "<li>"+text(t("no_events"))+"</li>"
    numbered=bool(links) or len(files)>1
    attachments="".join("<li>"+document_link(f,numbered)+"</li>" for f in files) or "<li>"+text(t("no_documents"))+"</li>"
    parts = {"name":text(item["name"]),"date":text(now().date()),"style":"\n".join(_REPORT["css"]),
             "metadata":metadata,"events":events,"attachments":attachments,"lang":text(lang),"titleSuffix":text(t("title_suffix")),"brandline":text(t("brandline")),"prepared":text(t("prepared")),"facts":text(t("facts")),"history":text(t("events")),"documents":text(t("documents"))}
    return _REPORT_FIELDS.sub(lambda m: parts[m.group(1)], _REPORT_HTML)


# Keep temporary files bounded until the response finishes, even on disconnect.
_export_lock=threading.Lock()
_exports_by_owner={}
def _reserve_export(owner):
    with _export_lock:
        if sum(_exports_by_owner.values())>=4 or _exports_by_owner.get(owner,0)>=2:
            raise Problem(429,"EXPORT_BUSY",headers={"Retry-After":"5"})
        _exports_by_owner[owner]=_exports_by_owner.get(owner,0)+1

def _finish_export(owner,handle):
    try:
        if handle is not None: handle.close()
    finally:
        with _export_lock:
            n=_exports_by_owner.get(owner,0)
            if n<=1: _exports_by_owner.pop(owner,None)
            else: _exports_by_owner[owner]=n-1

class _ExportResponse(StreamingResponse):
    def __init__(self,handle,owner,filename,language="zh-CN"):
        self._owner=owner;self._handle=handle
        size=handle.seek(0,os.SEEK_END);handle.seek(0)
        def chunks():
            while piece:=handle.read(256*1024): yield piece
        super().__init__(chunks(),media_type="application/zip",headers={
            "Content-Disposition":f'attachment; filename="{filename}"',
            "Content-Length":str(size),"Cache-Control":"private, no-store","Content-Language":language,
        })
    async def __call__(self,scope,receive,send):
        try: await super().__call__(scope,receive,send)
        finally: _finish_export(self._owner,self._handle)

@router.get("/api/items/{item_id}/export.zip")
def export_pack(item_id:str,request:Request,user=Depends(require_user)):
    lang=export_language(request);t=lambda key:translate("documents.report."+key,lang)
    owner=user["id"];_reserve_export(owner);handle=None
    try:
        # Get the complete private graph, digests and open handles from one owner revision.
        # Immutable bytes are copied outside the read transaction; later edits cannot mix revisions.
        with ExitStack() as opened:
            with closing(db.connection()) as c, c:
                c.execute("BEGIN")
                item=items._detail(c,owner,item_id,relationships=True)
                digests={r["id"]:r["content_sha256"] for r in c.execute(
                    "SELECT id,content_sha256 FROM item_attachments WHERE item_id=?",(item_id,))}
                root=items._storage_root(c)
                docs=[]
                for i,f in enumerate(item["attachments"],1):
                    source=opened.enter_context(items.open_original(root/(f["id"]+".bin"),f["size"]))
                    docs.append((f"files/{i:02d}-"+safe_leaf(f["name"]),f,source))
            files=document_refs([(f["id"],f["name"],arc) for arc,f,_ in docs],lang)
            # Keep the original inventory.v1 schema. Relationship-aware readers use the optional sidecar.
            links=selected_links(({"event_id":e["id"],"attachment_id":fid}
                                for e in item["events"] for fid in e["attachment_ids"]),files)
            inventory={**item,"events":[{k:v for k,v in e.items() if k!="attachment_ids"} for e in item["events"]]}
            handle=tempfile.TemporaryFile(mode="w+b")
            with zipfile.ZipFile(handle,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=2) as z:
                for arc,f,source in docs:
                    stamp=datetime.fromtimestamp(os.fstat(source.fileno()).st_mtime)
                    stamp=max(datetime(1980,1,1),min(stamp,datetime(2107,12,31,23,59,58)))
                    member=zipfile.ZipInfo(arc,date_time=stamp.timetuple()[:6])
                    member.compress_type=zipfile.ZIP_STORED
                    with z.open(member,"w") as out:
                        items.copy_original(source,out,f["size"],digests[f["id"]])
                z.writestr("index.html",report_html(item,files,links,lang))
                z.writestr("inventory.json",json.dumps({"format":"foliorill.inventory.v1","exported_at":now().isoformat(),"item":inventory},ensure_ascii=False,indent=2))
                z.writestr("item.csv",csvstr([[t("csv_item"),t("csv_content")],[t("name"),item["name"]],*[[t(key),item.get(key)] for key in META]]))
                z.writestr("timeline.csv",csvstr([[t("csv_date"),t("csv_kind"),t("csv_title"),t("csv_notes")],*[[e.get(k,"") for k in ("date","kind","title","notes")] for e in item.get("events",[])]]))
                if links:
                    z.writestr("relationships.json",json.dumps(relationship_index(links,files),ensure_ascii=False,indent=2))
        return _ExportResponse(handle,owner,filename=f"Foliorill-{item_id[:8]}.zip",language=lang)
    except BaseException:
        _finish_export(owner,handle);raise
