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
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from html import escape
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from . import db, items
from .auth import require_user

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
        raise HTTPException(404,"找不到这件物品。")

@router.post("/api/items/{item_id}/passes",status_code=201)
def create_pass(item_id:str,payload:PassInput,user=Depends(require_user),
                request_key:str|None=Header(default=None,alias="Idempotency-Key")):
    if any(x not in FIELDS for x in payload.fields):
        raise HTTPException(422,"所选公开字段无效。")
    if request_key is not None and not items._ID.fullmatch(request_key):
        raise HTTPException(422,"交接卡请求标记无效，请重新打开表单。")
    names=list(dict.fromkeys(payload.fields))
    # The receipt identifies an intent, not the published snapshot or secret URL.
    batch="pass:"+item_id+":"+request_key if request_key is not None else None
    digest=hashlib.sha256(json.dumps([sorted(names),payload.expires_days],separators=(",",":")).encode()).hexdigest()
    with closing(db.connection()) as c, c:
        c.execute("BEGIN IMMEDIATE")
        row=c.execute("SELECT * FROM items WHERE id=? AND owner_id=?",(item_id,user["id"])).fetchone()
        if not row: raise HTTPException(404,"找不到这件物品。")
        created=now(); created_at=created.isoformat()
        c.execute("DELETE FROM passports WHERE item_id=? AND expires_at<=?",(item_id,created_at))
        if batch:
            cutoff=(datetime.now(timezone.utc)-timedelta(days=2)).isoformat(timespec="microseconds").replace("+00:00","Z")
            c.execute("DELETE FROM item_import_batches WHERE owner_id=? AND batch_id>='pass:' AND batch_id<'pass;' AND created_at<?",(user["id"],cutoff))
            receipt=c.execute("SELECT digest,result_json FROM item_import_batches WHERE owner_id=? AND batch_id=?",(user["id"],batch)).fetchone()
            if receipt:
                prior=c.execute("SELECT * FROM passports WHERE item_id=? AND id=?",(item_id,json.loads(receipt["result_json"])["id"])).fetchone()
                if prior is None:
                    raise HTTPException(410,"这张交接卡已失效，没有重新生成。")
                if receipt["digest"]!=digest:
                    raise HTTPException(409,"本次交接卡已采用其他分享选项，请回到原档案核对。")
                return {"pass":private_record(prior),"replayed":True}
        if c.execute("SELECT COUNT(*) FROM passports WHERE item_id=?",(item_id,)).fetchone()[0]>=20:
            raise HTTPException(409,"这件物品已有 20 个有效链接，请先撤销旧链接。")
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
            raise HTTPException(404,"链接不存在。")
    return Response(status_code=204)

@router.get("/api/public/{token}")
def public_detail(token:str):
    if TOKEN_RE.fullmatch(token):
        with closing(db.connection()) as c:
            row=c.execute("SELECT snapshot,created_at,expires_at FROM passports WHERE token=? AND expires_at>?",(token,now().isoformat())).fetchone()
        if row: return {"item":json.loads(row["snapshot"]),"created_at":row["created_at"],"expires_at":row["expires_at"]}
    raise HTTPException(404,"此交接卡链接已失效。")

@router.post("/api/public/{token}/save")
def receive_copy(token:str,user=Depends(require_user)):
    missing=HTTPException(404,"此交接卡链接已失效。")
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
            raise HTTPException(409,"物品档案数量已达上限。")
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
        raise HTTPException(422, "请选择有效的日历时区。")
    try:
        return ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError):
        raise HTTPException(422, "请选择有效的日历时区。") from None

def calendar_for_owner(owner_id: str, tz_offset: int, subscribed: bool = False, tz_name: str | None = None):
    instant=now()
    today=instant.astimezone(calendar_zone(tz_name)).date() if tz_name else (instant+timedelta(minutes=tz_offset)).date()
    with closing(db.connection()) as c:
        rows=c.execute("SELECT id,name,return_until,warranty_until,updated_at FROM items WHERE owner_id=? AND archived_at IS NULL ORDER BY id",(owner_id,)).fetchall()
    lines=["BEGIN:VCALENDAR","VERSION:2.0","PRODID:-//Foliorill//Calendar//ZH-CN","CALSCALE:GREGORIAN","METHOD:PUBLISH","X-WR-CALNAME:物续笺 · 到期日历"]
    if subscribed:
        lines+=["REFRESH-INTERVAL;VALUE=DURATION:PT12H","X-PUBLISHED-TTL:PT12H"]
    for row in rows:
        stamp=datetime.fromisoformat(row["updated_at"].replace("Z","+00:00")).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        for field,label in (("return_until","退换截止"),("warranty_until","保修截止")):
            if not row[field]: continue
            try: when=date.fromisoformat(row[field])
            except (TypeError,ValueError): continue
            if when<today: continue
            lines+=["BEGIN:VEVENT",f"UID:{row['id']}-{field}@foliorill.local",f"DTSTAMP:{stamp}",f"LAST-MODIFIED:{stamp}","DTSTART;VALUE=DATE:"+when.strftime("%Y%m%d")]
            if when < date.max: lines+=["DTEND;VALUE=DATE:"+(when+timedelta(days=1)).strftime("%Y%m%d")]
            lines+=["SUMMARY:"+ics_value(f"{row['name']} · {label}"),"TRANSP:TRANSPARENT","BEGIN:VALARM","ACTION:DISPLAY","TRIGGER:-P3D","DESCRIPTION:"+ics_value(f"{row['name']} · {label}"),"END:VALARM","END:VEVENT"]
    lines+=["END:VCALENDAR"]
    return Response("\r\n".join(map(ics_fold,lines))+"\r\n",media_type="text/calendar; charset=utf-8",headers={"Content-Disposition":('inline' if subscribed else 'attachment')+'; filename="foliorill-dates.ics"',"Cache-Control":"private, no-store","X-Robots-Tag":"noindex, nofollow, noarchive"})


@router.get("/api/calendar.ics")
def calendar(tz_offset: int = Query(default=0, ge=-840, le=840), user=Depends(require_user)):
    return calendar_for_owner(user["id"],tz_offset)

def subscription_origin():
    origin=os.getenv("FOLIORILL_PUBLIC_ORIGIN","").rstrip("/")
    enabled=os.getenv("FOLIORILL_CALENDAR_SUBSCRIPTIONS","0").strip()=="1"
    if not enabled or not origin: return ""
    u=urlsplit(origin)
    return origin if u.scheme=="https" and u.hostname and u.path=="" and not u.query and not u.fragment and u.username is None and u.password is None else ""

class CalendarLinkInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    tz_offset:int=Field(default=0,ge=-840,le=840,strict=True)
    tz_name:str | None=Field(default=None,min_length=1,max_length=96,strict=True)

@router.get("/api/calendar/subscription")
def subscription_info(user=Depends(require_user)):
    with closing(db.connection()) as c:
        r=c.execute("SELECT l.created_at,l.tz_offset,z.zone_name FROM calendar_links l LEFT JOIN calendar_timezones z ON z.owner_id=l.owner_id WHERE l.owner_id=?",(user["id"],)).fetchone()
    return {"available":bool(subscription_origin()),"active":bool(r),"created_at":r["created_at"] if r else None,
            **({"tz_offset":r["tz_offset"],"tz_name":r["zone_name"]} if r else {})}

@router.post("/api/calendar/subscription",status_code=201)
def create_subscription(payload:CalendarLinkInput,user=Depends(require_user)):
    origin=subscription_origin()
    if not origin: raise HTTPException(409,"本站尚未开放日历订阅。")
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
    return {"url":origin+"/calendar/"+token+".ics","created_at":stamp}

@router.patch("/api/calendar/subscription", status_code=204)
def update_subscription_zone(payload: CalendarLinkInput, user=Depends(require_user)):
    if not subscription_origin(): raise HTTPException(409, "本站尚未开放日历订阅。")
    if not payload.tz_name: raise HTTPException(422, "请选择有效的日历时区。")
    calendar_zone(payload.tz_name)
    with closing(db.connection()) as c, c:
        updated=c.execute("UPDATE calendar_links SET tz_offset=? WHERE owner_id=?", (payload.tz_offset,user["id"]))
        if not updated.rowcount: raise HTTPException(404, "还没有日历订阅。")
        c.execute("INSERT INTO calendar_timezones(owner_id,zone_name) VALUES(?,?) ON CONFLICT(owner_id) DO UPDATE SET zone_name=excluded.zone_name",(user["id"],payload.tz_name))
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
            r=c.execute("SELECT l.owner_id,l.tz_offset,z.zone_name FROM calendar_links l LEFT JOIN calendar_timezones z ON z.owner_id=l.owner_id WHERE l.digest=?",
                (hashlib.sha256(token.encode("ascii")).hexdigest(),)).fetchone()
        if r: return calendar_for_owner(r["owner_id"],r["tz_offset"],True,r["zone_name"])
    raise HTTPException(404,"订阅地址已失效。")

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
    return "'"+s if s.lstrip().startswith(("=","+","-","@")) or s.startswith(("\r","\n","\t")) else s
def csvstr(rows):
    f=io.StringIO(newline=""); w=csv.writer(f)
    for row in rows: w.writerow([cell(val) for val in row])
    return "\ufeff"+f.getvalue()

def text(x): return escape(str(x if x is not None else ""),quote=True)
def report_html(item,files):
    def dl(pairs):
        return "".join("<div><dt>"+text(key)+"</dt><dd>"+text(value)+"</dd></div>" for key,value in pairs if value is not None and value!="")
    metadata=dl((lab,item.get(key)) for key,lab in META.items())
    events="".join("<li><time>"+text(e.get("date"))+"</time><b>"+text(e.get("title"))+"</b><p>"+text(e.get("notes"))+"</p></li>" for e in item.get("events",[])) or "<li>尚未记录售后事件</li>"
    attachments="".join('<li><a href="'+text(url)+'">'+text(label)+'</a></li>' for url,label in files) or "<li>尚无凭证</li>"
    return ("""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; base-uri 'none'"><title>售后资料 · 物续笺</title><style>
*{box-sizing:border-box}body{max-width:940px;margin:0 auto;padding:clamp(24px,6vw,70px);color:#183b31;background:#faf9f3;font:16px/1.6 system-ui,sans-serif}header{border-bottom:1px solid #bbc8ba;padding-bottom:24px}small,time,dt{color:#50635a}h1{font-size:clamp(30px,5vw,52px);line-height:1.15;overflow-wrap:anywhere}dl{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:16px}dl>div,li{padding:12px;border-bottom:1px solid #d7ded4;break-inside:avoid}dd,p{margin:0;white-space:pre-wrap;overflow-wrap:anywhere}ul{padding:0;list-style:none}b{display:block}a{color:#234e33}section{margin-top:34px}@media print{body{background:white;padding:0;color:#111}}</style><header><small>FOLIORILL / 物续笺</small><h1>"""
    +text(item["name"])+"</h1><p>售后资料 · 整理于 "+text(now().date())+"</p></header><main><section><h2>物品档案</h2><dl>"+metadata+"</dl></section><section><h2>售后记录</h2><ul>"+events+"</ul></section><section><h2>随附凭证</h2><ul>"+attachments+"</ul></section></main></html>")

# Keep temporary files bounded until the response finishes, even on disconnect.
_export_lock=threading.Lock()
_exports_by_owner={}
def _reserve_export(owner):
    with _export_lock:
        if sum(_exports_by_owner.values())>=4 or _exports_by_owner.get(owner,0)>=2:
            raise HTTPException(429,"有资料包正在下载，请稍后再试。",headers={"Retry-After":"5"})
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
    def __init__(self,handle,owner,filename):
        self._owner=owner;self._handle=handle
        size=handle.seek(0,os.SEEK_END);handle.seek(0)
        def chunks():
            while piece:=handle.read(256*1024): yield piece
        super().__init__(chunks(),media_type="application/zip",headers={
            "Content-Disposition":f'attachment; filename="{filename}"',
            "Content-Length":str(size),"Cache-Control":"private, no-store",
        })
    async def __call__(self,scope,receive,send):
        try: await super().__call__(scope,receive,send)
        finally: _finish_export(self._owner,self._handle)

@router.get("/api/items/{item_id}/export.zip")
def export_pack(item_id:str,user=Depends(require_user)):
    from urllib.parse import quote
    owner=user["id"];_reserve_export(owner);handle=None
    try:
        item=items.detail_for_owner(owner,item_id)
        handle=tempfile.TemporaryFile(mode="w+b")
        with zipfile.ZipFile(handle,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=2) as z:
            list_files=[]
            for number,file in enumerate(item.get("attachments",[]),1):
                p,meta=items.attachment_path(user["id"],item_id,file["id"])
                arc=f"files/{number:02d}-"+safe_leaf(meta["name"])
                with items.open_original(p,meta["size"]) as source:
                    # Keep the original's filesystem modification date, read from
                    # the same open file that supplies the verified archive entry.
                    stamp=datetime.fromtimestamp(os.fstat(source.fileno()).st_mtime)
                    stamp=max(datetime(1980,1,1),min(stamp,datetime(2107,12,31,23,59,58)))
                    member=zipfile.ZipInfo(arc,date_time=stamp.timetuple()[:6])
                    member.compress_type=zipfile.ZIP_STORED
                    with z.open(member,"w") as out:
                        items.copy_original(source,out,meta["size"],meta["content_sha256"])
                list_files.append((quote(arc,safe="/"),meta["name"]))
            z.writestr("index.html",report_html(item,list_files))
            z.writestr("inventory.json",json.dumps({"format":"foliorill.inventory.v1","exported_at":now().isoformat(),"item":item},ensure_ascii=False,indent=2))
            z.writestr("item.csv",csvstr([["项目","内容"],["物品",item["name"]],*[[label,item.get(key)] for key,label in META.items()]]))
            z.writestr("timeline.csv",csvstr([["日期","类型","标题","记录"],*[[e.get(k,"") for k in ("date","kind","title","notes")] for e in item.get("events",[])]]))
        return _ExportResponse(handle,owner,filename=f"Foliorill-{item_id[:8]}.zip")
    except BaseException:
        _finish_export(owner,handle);raise
