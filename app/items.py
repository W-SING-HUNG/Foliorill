"""Private item records, dated service history and original purchase documents."""
from __future__ import annotations

import os
import logging
import hashlib
import csv
import io
import json
import re
import sqlite3
import tempfile
import unicodedata
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Header, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field, field_validator
from .auth import require_user
from .db import connection


router = APIRouter(prefix="/api/items", tags=["物品"])
MAX_FILE_BYTES = 12 * 1024 * 1024
MAX_ACCOUNT_BYTES = 128 * 1024 * 1024
MAX_DOCUMENTS = 12
MAX_ITEMS = 1000
MAX_EVENTS = 500
MAX_ACCOUNT_EVENTS = 5000
MAX_PIXELS = 32_000_000
_DISCARD_BATCH = 128
_DISCARD_RETRY_SECONDS = 30
LOG = logging.getLogger(__name__)
_EXTENSIONS = {".jpg":"image/jpeg",".jpeg":"image/jpeg",".png":"image/png",
               ".webp":"image/webp",".pdf":"application/pdf"}
_ITEM_FIELDS = ("id","name","category","brand","model","purchased_on","return_until",
                "warranty_until","merchant","notes","currency","price","serial",
                "created_at","updated_at","archived_at")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_ID = re.compile(r"^[a-f0-9]{32}$")
_DATE_FIELDS = ("purchased_on","return_until","warranty_until")
_TEXT_LIMITS = {"name":160,"category":48,"brand":120,"model":160,"merchant":200,
                "notes":8000,"serial":180}
_CURRENCIES = frozenset(json.loads((Path(__file__).resolve().parents[1] / "web" / "currencies.json").read_text("utf-8")))


def _error(code: int, message: str):
    raise HTTPException(status_code=code, detail=message)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")


def _new_id() -> str:
    return uuid4().hex


def _require_id(value: str):
    if not _ID.fullmatch(value):
        _error(404,"没有找到这条记录。")


def _date(value: Any) -> str | None:
    if value in ("",None):
        return None
    if not isinstance(value,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",value):
        _error(422,"日期请按年-月-日填写。")
    try:
        result=date.fromisoformat(value)
    except ValueError:
        _error(422,"日期不存在，请检查月份和天数。")
    if result.year < 1900 or result.year > 9998:
        _error(422,"日期超出可用范围。")
    return result.isoformat()


def _clean_text(value: Any, label: str, limit: int, required: bool=False) -> str:
    if value is None:
        value=""
    if not isinstance(value,str):
        _error(422,f"{label}请填写文字。")
    # Normalize line endings and canonical forms, but preserve meaningful punctuation.
    value=unicodedata.normalize("NFC",value.replace("\r\n","\n").replace("\r","\n")).strip()
    if required and not value:
        _error(422,f"请填写{label}。")
    if len(value)>limit or _CONTROL.search(value):
        _error(422,f"{label}过长或包含不可用字符。")
    if label not in ("备注","记录说明") and any(ch in value for ch in "\t\n"):
        _error(422,f"{label}请填写为一行。")
    return value


def _price(value: Any) -> str | None:
    if value is None or value=="":
        return None
    if isinstance(value,bool) or len(str(value))>22:
        _error(422,"金额格式不正确。")
    try:
        raw=str(value).strip()
        # No exponent format in prices: avoids accidental magnitude changes.
        if not re.fullmatch(r"\d{1,12}(?:\.\d{1,4})?",raw):
            raise ValueError
        d=Decimal(raw)
        if not d.is_finite():
            raise ValueError
        return format(d, "f")
    except (InvalidOperation,ValueError):
        _error(422,"金额须为非负数，最多十二位整数、四位小数。")


class ItemFields(BaseModel):
    model_config=ConfigDict(extra="forbid")
    name: str | None = None
    category: str | None = None
    brand: str | None = None
    model: str | None = None
    purchased_on: str | None = None
    return_until: str | None = None
    warranty_until: str | None = None
    merchant: str | None = None
    notes: str | None = None
    currency: str | None = None
    price: str | int | float | None = None
    serial: str | None = None
    archived_at: str | None = None

    @field_validator(*_TEXT_LIMITS,mode="before")
    @classmethod
    def validate_text(cls,v,info):
        labels={"name":"物品名称","category":"分类","brand":"品牌","model":"型号",
                "merchant":"商家","notes":"备注","serial":"序列号"}
        key=info.field_name
        return _clean_text(v,labels[key],_TEXT_LIMITS[key],key=="name")

    @field_validator(*_DATE_FIELDS,mode="before")
    @classmethod
    def validate_date(cls,v):
        return _date(v)

    @field_validator("currency",mode="before")
    @classmethod
    def validate_currency(cls,v):
        val=(v or "CNY").strip().upper() if isinstance(v,str) or v is None else ""
        if val not in _CURRENCIES:
            _error(422,"请选择有效的货币代码。")
        return val

    @field_validator("archived_at",mode="before")
    @classmethod
    def validate_archive_date(cls,v):
        if v is None or v=="":
            return None
        if not isinstance(v,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z",v):
            _error(422,"归档时间格式无效。")
        try:
            parsed=datetime.fromisoformat(v.replace("Z","+00:00"))
            if not 1900<=parsed.year<=9998:
                raise ValueError
        except ValueError:
            _error(422,"归档时间格式无效。")
        return v

    @field_validator("price",mode="before")
    @classmethod
    def validate_price(cls,v):
        return _price(v)


class EventFields(BaseModel):
    model_config=ConfigDict(extra="forbid")
    kind: str = "记录"
    title: str
    date: str
    notes: str = ""

    @field_validator("kind","title","notes",mode="before")
    @classmethod
    def validate_text(cls,v,info):
        key=info.field_name
        return _clean_text(v, {"kind":"记录类型","title":"记录标题","notes":"记录说明"}[key],
                           {"kind":40,"title":160,"notes":4000}[key], key=="title")

    @field_validator("date",mode="before")
    @classmethod
    def validate_date(cls,v):
        result=_date(v)
        if result is None:
            _error(422,"请填写记录日期。")
        return result

class EventChanges(EventFields):
    # Omitted fields remain unchanged; the existing validators still apply
    # to explicitly provided values.
    kind: str | None = None
    title: str | None = None
    date: str | None = None
    notes: str | None = None


def _storage_root(db: sqlite3.Connection) -> Path:
    file=next((r["file"] for r in db.execute("PRAGMA database_list") if r["name"]=="main"),"")
    if file:
        return Path(file).resolve().parent/"item-files"
    return Path(os.environ.get("FOLIORILL_DATA","./data")).resolve()/"item-files"


def init():
    with closing(connection()) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS items(
            id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name TEXT NOT NULL, category TEXT NOT NULL DEFAULT '', brand TEXT NOT NULL DEFAULT '',
            model TEXT NOT NULL DEFAULT '', purchased_on TEXT, return_until TEXT, warranty_until TEXT,
            merchant TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
            currency TEXT NOT NULL DEFAULT 'CNY', price TEXT, serial TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL, archived_at TEXT
        );
        CREATE TABLE IF NOT EXISTS item_import_batches(
            owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            batch_id TEXT NOT NULL, digest TEXT NOT NULL, result_json TEXT NOT NULL, created_at TEXT NOT NULL,
            PRIMARY KEY(owner_id,batch_id)
        );
        CREATE INDEX IF NOT EXISTS items_owner_updated ON items(owner_id,updated_at DESC,id);
        CREATE TABLE IF NOT EXISTS item_events(
            id TEXT PRIMARY KEY, item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
            kind TEXT NOT NULL, title TEXT NOT NULL, date TEXT NOT NULL, notes TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS item_events_by_item ON item_events(item_id,date DESC,created_at DESC);
        CREATE TABLE IF NOT EXISTS item_attachments(
            id TEXT PRIMARY KEY, item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
            name TEXT NOT NULL, mime TEXT NOT NULL, size INTEGER NOT NULL CHECK(size>0),
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS item_attachments_by_item ON item_attachments(item_id,created_at);
        """)
        # The old table may predate archived_at. Serialize schema upgrades at startup.
        with db:
            db.execute("BEGIN IMMEDIATE")
            if not any(r["name"]=="archived_at" for r in db.execute("PRAGMA table_info(items)")):
                db.execute("ALTER TABLE items ADD COLUMN archived_at TEXT")
            db.execute("""
                CREATE TABLE IF NOT EXISTS item_receipt_uploads (
                    item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
                    upload_key TEXT NOT NULL,
                    attachment_id TEXT,
                    upload_digest TEXT,
                    expires_at INTEGER,
                    PRIMARY KEY(item_id,upload_key),
                    CHECK((attachment_id IS NOT NULL AND upload_digest IS NOT NULL AND expires_at IS NULL)
                       OR (attachment_id IS NULL AND upload_digest IS NULL AND expires_at IS NOT NULL))
                ) WITHOUT ROWID
            """)
            # Preserve original upload evidence on upgrade; a current disk copy is not an upload baseline.
            if not any(r["name"]=="content_sha256" for r in db.execute("PRAGMA table_info(item_attachments)")):
                db.execute("ALTER TABLE item_attachments ADD COLUMN content_sha256 TEXT")
                db.execute("""UPDATE item_attachments AS a SET content_sha256=u.upload_digest
                    FROM item_receipt_uploads AS u WHERE u.attachment_id=a.id AND u.item_id=a.item_id""")
            db.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS item_receipt_upload_attachment ON item_receipt_uploads(attachment_id) WHERE attachment_id IS NOT NULL
            """)
            db.execute("""
                CREATE INDEX IF NOT EXISTS item_receipt_upload_expiry ON item_receipt_uploads(expires_at) WHERE expires_at IS NOT NULL
            """)
            db.execute("""
                CREATE TRIGGER IF NOT EXISTS item_remember_removed_upload
                AFTER DELETE ON item_attachments
                BEGIN
                    DELETE FROM item_receipt_uploads WHERE expires_at<=unixepoch();
                    UPDATE item_receipt_uploads SET attachment_id=NULL,upload_digest=NULL,expires_at=unixepoch()+86400
                        WHERE attachment_id=OLD.id;
                END
            """)
            # Queue the original with its database deletion, including cascades
            # from item and account removal. No filename or account metadata remains.
            db.execute("""
                CREATE TABLE IF NOT EXISTS item_discard_queue (
                    id TEXT PRIMARY KEY,
                    queued_at INTEGER NOT NULL DEFAULT (unixepoch()),
                    retry_after INTEGER NOT NULL DEFAULT 0
                )
            """)
            db.execute("CREATE INDEX IF NOT EXISTS item_discard_retry ON item_discard_queue(retry_after,queued_at)")
            db.execute("""
                CREATE TRIGGER IF NOT EXISTS item_queue_deleted_original
                AFTER DELETE ON item_attachments
                BEGIN
                    INSERT OR IGNORE INTO item_discard_queue(id) VALUES (OLD.id);
                END
            """)
            db.execute("DELETE FROM item_receipt_uploads WHERE expires_at<=unixepoch()")
        _storage_root(db).mkdir(parents=True,exist_ok=True,mode=0o700)
    reconcile_files()


def drain_deleted_attachments(preferred=None):
    """Reclaim queued originals in bounded write transactions; retry transient disk errors."""
    ids=None if preferred is None else list(dict.fromkeys(preferred))
    groups=[None] if ids is None else [ids[i:i+_DISCARD_BATCH] for i in range(0,len(ids),_DISCARD_BATCH)]
    failed=0
    for group in groups:
        with closing(connection()) as db,db:
            if group is None and not db.execute("SELECT 1 FROM item_discard_queue WHERE retry_after<=unixepoch() LIMIT 1").fetchone():
                continue
            db.execute("BEGIN IMMEDIATE")
            if group is None:
                rows=db.execute("""SELECT id FROM item_discard_queue WHERE retry_after<=unixepoch()
                    ORDER BY retry_after,queued_at,id LIMIT ?""",(_DISCARD_BATCH,)).fetchall()
            else:
                rows=db.execute("SELECT id FROM item_discard_queue WHERE id IN (SELECT value FROM json_each(?))",
                                (json.dumps(group),)).fetchall()
            root=_storage_root(db)
            for row in rows:
                aid=row["id"]
                # Never unlink an original belonging to a current attachment.
                if not isinstance(aid,str) or not _ID.fullmatch(aid) or db.execute("SELECT 1 FROM item_attachments WHERE id=?",(aid,)).fetchone():
                    db.execute("DELETE FROM item_discard_queue WHERE id=?",(aid,))
                    continue
                try:
                    (root/(aid+".bin")).unlink(missing_ok=True)
                except OSError:
                    failed+=1
                    db.execute("UPDATE item_discard_queue SET retry_after=unixepoch()+? WHERE id=?",
                               (_DISCARD_RETRY_SECONDS,aid))
                else:
                    db.execute("DELETE FROM item_discard_queue WHERE id=?",(aid,))
    if failed:LOG.warning("Attachment storage cleanup deferred for %d original(s); will retry.",failed)


def try_drain_deleted_attachments(preferred=None):
    # The logical deletion has committed. A later storage or SQLite interruption
    # must not turn that successful deletion into a reported failure.
    try:drain_deleted_attachments(preferred)
    except (OSError,sqlite3.Error):
        LOG.warning("Attachment storage cleanup unavailable; will retry.")


def reconcile_files():
    """Queue orphaned originals after a crash or upgrade; never follow symlinks."""
    orphaned=[]
    with closing(connection()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        root=_storage_root(db)
        if not root.exists():
            return
        # The write lock ensures a committed attachment is never mistaken for a remnant.
        alive={r[0] for r in db.execute("SELECT id FROM item_attachments")}
        for p in root.glob("*.bin"):
            if _ID.fullmatch(p.stem) and p.stem not in alive:
                orphaned.append(p.stem)
        db.executemany("INSERT OR IGNORE INTO item_discard_queue(id) VALUES (?)",((aid,) for aid in orphaned))
        # New uploads can stage before acquiring the write lock. Only clean aged temp files.
        import time
        threshold=time.time()-24*3600
        for p in root.glob(".upload-*"):
            try:
                if p.lstat().st_mtime < threshold:
                    p.unlink(missing_ok=True)
            except FileNotFoundError:
                pass
            except OSError:
                LOG.warning("An interrupted upload could not yet be reclaimed.")
    try_drain_deleted_attachments(orphaned)
    try_drain_deleted_attachments()


def _select_item(db, owner_id, item_id):
    _require_id(item_id)
    row=db.execute("SELECT * FROM items WHERE owner_id=? AND id=?",(owner_id,item_id)).fetchone()
    if row is None:
        _error(404,"没有找到这件物品。")
    return row


def _item_dict(row):
    return {**{key:row[key] for key in _ITEM_FIELDS},"events":[],"attachments":[]}


def _detail(db, owner_id, item_id):
    item=_item_dict(_select_item(db,owner_id,item_id))
    item["events"]=[dict(r) for r in db.execute(
        "SELECT id,kind,title,date,notes FROM item_events WHERE item_id=? ORDER BY date DESC,created_at DESC,id",
        (item_id,))]
    item["attachments"]=[dict(r) for r in db.execute(
        "SELECT id,name,mime,size FROM item_attachments WHERE item_id=? ORDER BY created_at,id",(item_id,))]
    return item


def detail_for_owner(owner_id: str, item_id: str) -> dict:
    with closing(connection()) as db, db:
        db.execute("BEGIN")
        return _detail(db,owner_id,item_id)


def attachment_path(owner_id: str,item_id: str,attachment_id: str):
    _require_id(item_id); _require_id(attachment_id)
    with closing(connection()) as db:
        row=db.execute("""SELECT a.id,a.name,a.mime,a.size,a.content_sha256 FROM item_attachments a
            JOIN items i ON a.item_id=i.id WHERE i.owner_id=? AND i.id=? AND a.id=?""",
            (owner_id,item_id,attachment_id)).fetchone()
        if row is None:
            _error(404,"没有找到这份凭证。")
        p=_storage_root(db)/(row["id"]+".bin")
        if not p.is_file():
            _error(410,"凭证文件不可用，请重新上传原件。")
        return p,dict(row)


_ORIGINAL_UNAVAILABLE = "凭证原件不完整，请从备份恢复或重新上传。"


def open_original(path, size):
    try:
        fh=path.open("rb")
    except FileNotFoundError:
        _error(410,"凭证文件不可用，请重新上传原件。")
    try:
        if os.fstat(fh.fileno()).st_size!=size: _error(410,_ORIGINAL_UNAVAILABLE)
        return fh
    except BaseException:
        fh.close()
        raise


def copy_original(source, target, size, digest):
    """Copy an immutable original in bounded chunks and check its upload receipt."""
    received=0
    checksum=hashlib.sha256() if digest is not None else None
    while chunk:=source.read(128*1024):
        received+=len(chunk)
        if received>size: _error(410,_ORIGINAL_UNAVAILABLE)
        if checksum is not None: checksum.update(chunk)
        target.write(chunk)
    if received!=size or (checksum is not None and checksum.hexdigest()!=digest):
        _error(410,_ORIGINAL_UNAVAILABLE)


def _check_dates(data: dict):
    purchased=data.get("purchased_on")
    if purchased and any(data.get(k) and data[k]<purchased for k in ("return_until","warranty_until")):
        _error(422,"退货或保修截止日不能早于购买日。")


def _next_stamp(previous):
    old=datetime.fromisoformat(previous.replace("Z","+00:00"))
    stamp=max(datetime.now(timezone.utc),old+timedelta(microseconds=1))
    return stamp.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")


def _touch(db, item_id):
    old=db.execute("SELECT updated_at FROM items WHERE id=?",(item_id,)).fetchone()[0]
    db.execute("UPDATE items SET updated_at=? WHERE id=?",(_next_stamp(old),item_id))


@router.get("")
def list_items(user=Depends(require_user)):
    with closing(connection()) as db, db:
        db.execute("BEGIN")
        # Keep list responses bounded regardless of long private notes or service history.
        # Detail includes the full originals; summaries cover the dashboard and filters.
        rows=db.execute("""SELECT i.id,i.name,i.category,i.brand,i.model,i.purchased_on,i.return_until,
            i.warranty_until,i.merchant,i.currency,i.price,i.created_at,i.updated_at,i.archived_at,
            (SELECT count(*) FROM item_events e WHERE e.item_id=i.id) AS event_count,
            (SELECT count(*) FROM item_attachments a WHERE a.item_id=i.id) AS attachment_count
            FROM items i WHERE i.owner_id=? ORDER BY i.updated_at DESC,i.id""",(user["id"],))
        return {"items":[dict(r) for r in rows],"capabilities":{"archive_status":True,"restore_empty":True,"attachment_idempotency":True,"creation_idempotency":True,"event_idempotency":True,"pass_idempotency":True,"serial_lookup":True}}


class SerialLookup(BaseModel):
    model_config=ConfigDict(extra="forbid")
    query: str = Field(min_length=1,max_length=180)


def _serial_key(value):
    # Typographic variations on a label should not require retyping it.
    return re.sub(r"[ ‐‑‒–—-]", "", unicodedata.normalize("NFKC", value)).upper()


@router.post("/lookup-serial")
def lookup_serial(body:SerialLookup,user=Depends(require_user)):
    key=_serial_key(_clean_text(body.query,"序列号",180,True))
    if not key:
        _error(422,"请输入序列号或末四位。")
    with closing(connection()) as db:
        # A personal library is capped at MAX_ITEMS; no index of private serials
        # is delivered to the browser, and the lookup never enters the URL.
        rows=db.execute("""SELECT id,name,brand,model,merchant,purchased_on,archived_at,serial
            FROM items WHERE owner_id=? AND serial<>'' ORDER BY updated_at DESC,id""",(user["id"],))
        matches=[]
        for row in rows:
            value=_serial_key(row["serial"])
            if value==key or (len(key)==4 and value.endswith(key)):
                matches.append({name:row[name] for name in row.keys() if name!="serial"})
        return {"items":matches}


@router.post("",status_code=201)
def create_item(body:ItemFields,user=Depends(require_user),
                creation_key:str|None=Header(default=None,alias="Idempotency-Key")):
    data=body.model_dump(exclude_unset=True)
    if not data.get("name"):
        _error(422,"请填写物品名称。")
    _check_dates(data)
    if creation_key is not None:
        if not _ID.fullmatch(creation_key):
            _error(422,"建档请求标记无效，请重新打开表单。")
        uid=user["id"]
        # Separate manual creation from imported sheets even when their keys coincide.
        saved=_save_rows([data],uid,"create:"+creation_key,manual=True)
        with closing(connection()) as db,db:
            db.execute("BEGIN")
            if not db.execute("SELECT 1 FROM items WHERE id=? AND owner_id=?",(saved["ids"][0],uid)).fetchone():
                _error(410,"这份档案已被删除，没有重新创建。")
            return {"item":_detail(db,uid,saved["ids"][0]),"replayed":saved["replayed"]}
    now=_now(); item_id=_new_id(); uid=user["id"]
    data.update(id=item_id,owner_id=uid,created_at=now,updated_at=now)
    with closing(connection()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT count(*) FROM items WHERE owner_id=?",(uid,)).fetchone()[0]>=MAX_ITEMS:
            _error(409,f"每个账户最多可保存 {MAX_ITEMS} 件物品。")
        db.execute(f"INSERT INTO items({','.join(data)}) VALUES ({','.join('?' for _ in data)})",tuple(data.values()))
        return {"item":_detail(db,uid,item_id)}


class ImportPayload(BaseModel):
    model_config=ConfigDict(extra="forbid")
    import_id: str
    rows: list[dict[str,Any]]
    require_empty: bool = Field(default=False,strict=True)


@router.post("/import")
def import_items(body:ImportPayload,user=Depends(require_user)):
    if not _ID.fullmatch(body.import_id) or not 1<=len(body.rows)<=100:
        _error(422,"每批可导入 1 至 100 件物品，请重新预览。")
    uid=user["id"]; normalized=[]
    for idx,raw in enumerate(body.rows,1):
        try:
            row=ItemFields.model_validate(raw).model_dump(exclude_unset=True)
            if not row.get("name"):
                _error(422,"请填写物品名称。")
            _check_dates(row)
        except HTTPException as exc:
            _error(422,f"第 {idx} 条：{exc.detail}")
        except ValueError:
            _error(422,f"第 {idx} 条：有一项信息格式不正确。")
        normalized.append(row)
    return _save_rows(normalized,uid,body.import_id,require_empty=body.require_empty)


def _save_rows(normalized,uid,batch_id,*,require_empty=False,manual=False):
    """Atomically persist rows and the owner-scoped receipt for retries."""
    payload=json.dumps(normalized,ensure_ascii=False,sort_keys=True,separators=(",",":"))
    if require_empty:
        payload="require_empty\n"+payload
    digest=hashlib.sha256(payload.encode("utf-8")).hexdigest()
    with closing(connection()) as conn,conn:
        conn.execute("BEGIN IMMEDIATE")
        if manual:
            # Only short-lived receipts, containing no original field values.
            cutoff=(datetime.now(timezone.utc)-timedelta(days=2)).isoformat(timespec="microseconds").replace("+00:00","Z")
            conn.execute("DELETE FROM item_import_batches WHERE owner_id=? AND batch_id>='create:' AND batch_id<'create;' AND created_at<?",(uid,cutoff))
        previous=conn.execute("SELECT digest,result_json FROM item_import_batches WHERE owner_id=? AND batch_id=?",(uid,batch_id)).fetchone()
        if previous:
            if manual and not previous["digest"]:_error(410,"这份档案已被删除，没有重新创建。")
            if previous["digest"]!=digest:
                _error(409,"此建档请求已保存其他内容，请回到物品库核对。" if manual else "本次导入内容已更改，请重新预览。")
            return {**json.loads(previous["result_json"]),"replayed":True}
        total=conn.execute("SELECT count(*) FROM items WHERE owner_id=?",(uid,)).fetchone()[0]
        if require_empty and total:
            _error(409,"目标账户已有资料，未执行首次恢复。")
        if total+len(normalized)>MAX_ITEMS:
            _error(409,f"每个账户最多可保存 {MAX_ITEMS} 件物品。" if manual else f"本批导入后会超出 {MAX_ITEMS} 件上限，未写入任何物品。")
        ids=[]
        for row in normalized:
            iid=_new_id(); t=_now(); data={**row,"id":iid,"owner_id":uid,"created_at":t,"updated_at":t}
            conn.execute(f"INSERT INTO items({','.join(data)}) VALUES({','.join('?' for _ in data)})",tuple(data.values()))
            ids.append(iid)
        result={"imported":len(ids),"ids":ids}
        conn.execute("INSERT INTO item_import_batches VALUES(?,?,?,?,?)",(uid,batch_id,digest,json.dumps(result),_now()))
        return {**result,"replayed":False}


SHEET_COLUMNS=(
    ("name","物品名称"),("category","分类"),("brand","品牌"),("model","型号"),
    ("purchased_on","购买日期"),("return_until","退货截止日"),("warranty_until","保修截止日"),
    ("merchant","商家"),("currency","币种"),("price","实付金额"),("serial","序列号"),("notes","备注"),("archived_at","归档时间"),
)
SHEET_VERSION="Foliorill CSV 1"

def _sheet_cell(value):
    s=str(value) if value is not None else ""
    # Escape the escape marker as well, so the recipient can recover literal apostrophes.
    if s.startswith("'") or s.lstrip().startswith(("=","+","-","@")) or s.startswith(("\t","\r","\n")):
        return "'"+s
    return s

@router.get("/export.csv")
def inventory_sheet(user=Depends(require_user)):
    uid=user["id"]
    # Materialize one SQLite snapshot before streaming. Pending client reads do not retain a
    # database transaction or move a thread-bound connection between request worker threads.
    output=tempfile.SpooledTemporaryFile(max_size=1024*1024,mode="w+b")
    try:
        buf=io.StringIO(newline="")
        writer=csv.writer(buf)
        def line(row):
            buf.seek(0);buf.truncate(0);writer.writerow(row);output.write(buf.getvalue().encode("utf-8"))
        output.write(b"\xef\xbb\xbf")
        line([label for _,label in SHEET_COLUMNS]+["清单格式"])
        with closing(connection()) as conn,conn:
            conn.execute("BEGIN")
            columns=",".join(key for key,_ in SHEET_COLUMNS)
            for row in conn.execute(f"SELECT {columns} FROM items WHERE owner_id=? ORDER BY created_at,id",(uid,)):
                line([_sheet_cell(row[k]) for k,_ in SHEET_COLUMNS]+[SHEET_VERSION])
        size=output.tell(); output.seek(0)
    except BaseException:
        output.close()
        raise
    def stream():
        try:
            while chunk:=output.read(65536):
                yield chunk
        finally:
            output.close()
    return StreamingResponse(stream(),media_type="text/csv; charset=utf-8",background=BackgroundTask(output.close),headers={
       "Content-Length":str(size),
       "Content-Disposition":'attachment; filename="foliorill-inventory.csv"',
       "Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"})

@router.get("/{item_id}")
def get_item(item_id:str,user=Depends(require_user)):
    return {"item":detail_for_owner(user["id"],item_id)}


@router.patch("/{item_id}")
def update_item(item_id:str,body:ItemFields,user=Depends(require_user),if_match:str | None=Header(None)):
    data=body.model_dump(exclude_unset=True)
    if "archived_at" in data:
        _error(422,"请使用归档或恢复操作改变物品状态。")
    with closing(connection()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        row=_select_item(db,user["id"],item_id)
        if if_match is not None and if_match != '"'+row["updated_at"]+'"':
            _error(412,"此物品已在其他页面更新，请核对最新内容后再保存。")
        _check_dates({**dict(row),**data})
        if data:
            data["updated_at"]=_next_stamp(row["updated_at"])
            db.execute(f"UPDATE items SET {','.join(k+'=?' for k in data)} WHERE id=?",(*data.values(),item_id))
        return {"item":_detail(db,user["id"],item_id)}


class ArchiveState(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    archived: bool
    expected_updated_at: str

    @field_validator("expected_updated_at")
    @classmethod
    def version(cls,v):
        if not 1<=len(v)<=64:
            raise ValueError("档案版本无效")
        return v


@router.post("/{item_id}/archive")
def archive_state(item_id:str,body:ArchiveState,user=Depends(require_user)):
    uid=user["id"]
    with closing(connection()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        row=_select_item(db,uid,item_id)
        if body.expected_updated_at!=row["updated_at"]:
            _error(409,"档案已更新，请核对最新内容后重试。")
        if body.archived!=(row["archived_at"] is not None):
            stamp=datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00","Z") if body.archived else None
            db.execute("UPDATE items SET archived_at=?,updated_at=? WHERE id=? AND owner_id=?",
                       (stamp,_next_stamp(row["updated_at"]),item_id,uid))
        return {"item":_detail(db,uid,item_id)}


@router.delete("/{item_id}")
def delete_item(item_id:str,user=Depends(require_user),if_match:str | None=Header(None)):
    with closing(connection()) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")
            row=_select_item(db,user["id"],item_id)
            if if_match is not None and if_match != '"'+row["updated_at"]+'"':
                _error(412,"此物品资料已更新，请核对最新内容再决定是否删除。")
            original_ids=[r[0] for r in db.execute("SELECT id FROM item_attachments WHERE item_id=?",(item_id,))]
            db.execute("DELETE FROM items WHERE id=?",(item_id,))
            db.execute("""UPDATE item_import_batches SET digest='',result_json='{}'
                       WHERE owner_id=? AND batch_id>='create:' AND batch_id<'create;'
                       AND json_extract(result_json,'$.ids[0]')=?""",(user["id"],item_id))
            db.execute("""UPDATE item_import_batches SET digest='',result_json='{}' WHERE owner_id=?
                       AND batch_id>='event:' AND batch_id<'event;' AND json_extract(result_json,'$.item')=?""",(user["id"],item_id))
            db.execute("""DELETE FROM item_import_batches WHERE owner_id=? AND batch_id>=? AND batch_id<?""",
                       (user["id"],f"pass:{item_id}:",f"pass:{item_id};"))
    try_drain_deleted_attachments(original_ids)
    return {"ok":True}


@router.post("/{item_id}/events",status_code=201)
def add_event(item_id:str,body:EventFields,user=Depends(require_user),
              creation_key:str|None=Header(default=None,alias="Idempotency-Key")):
    uid=user["id"]
    if creation_key is not None and not _ID.fullmatch(creation_key):
        _error(422,"保存标记无效，请重新打开表单。")
    kind=body.kind or "记录"; receipt="event:"+creation_key if creation_key else None
    with closing(connection()) as db, db:
        db.execute("BEGIN IMMEDIATE"); _select_item(db,uid,item_id)
        if receipt:
            payload=json.dumps([item_id,kind,body.title,body.date,body.notes],ensure_ascii=False,separators=(",",":"))
            digest=hashlib.sha256(payload.encode("utf-8")).hexdigest()
            cutoff=(datetime.now(timezone.utc)-timedelta(days=2)).isoformat(timespec="microseconds").replace("+00:00","Z")
            db.execute("DELETE FROM item_import_batches WHERE owner_id=? AND batch_id>='event:' AND batch_id<'event;' AND created_at<?",(uid,cutoff))
            prior=db.execute("SELECT digest FROM item_import_batches WHERE owner_id=? AND batch_id=?",(uid,receipt)).fetchone()
            if prior:
                if not prior["digest"]:_error(410,"这条售后记录已被删除，没有重新添加。")
                if prior["digest"]!=digest:_error(409,"这次保存对应其他内容，请核对物品档案。")
                return {"item":_detail(db,uid,item_id),"replayed":True}
        if db.execute("SELECT count(*) FROM item_events WHERE item_id=?",(item_id,)).fetchone()[0]>=MAX_EVENTS:
            _error(409,f"每件物品最多可保存 {MAX_EVENTS} 条记录。")
        if db.execute("SELECT count(*) FROM item_events e JOIN items i ON e.item_id=i.id WHERE i.owner_id=?",(uid,)).fetchone()[0]>=MAX_ACCOUNT_EVENTS:
            _error(409,f"每个账户最多可保存 {MAX_ACCOUNT_EVENTS} 条售后记录。")
        eid=_new_id(); stamp=_now()
        db.execute("INSERT INTO item_events(id,item_id,kind,title,date,notes,created_at) VALUES(?,?,?,?,?,?,?)",
               (eid,item_id,kind,body.title,body.date,body.notes,stamp))
        if receipt:
            db.execute("""INSERT INTO item_import_batches(owner_id,batch_id,digest,result_json,created_at)
                       VALUES(?,?,?,?,?)""",(uid,receipt,digest,json.dumps({"item":item_id,"event":eid}),stamp))
        _touch(db,item_id)
        return {"item":_detail(db,uid,item_id),**({"replayed":False} if receipt else {})}


@router.patch("/{item_id}/events/{event_id}")
def update_event(item_id:str,event_id:str,body:EventChanges,user=Depends(require_user),
                 if_match:str|None=Header(None)):
    _require_id(event_id)
    uid=user["id"]
    with closing(connection()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        parent=_select_item(db,uid,item_id)
        saved=db.execute("SELECT kind,title,date,notes FROM item_events WHERE id=? AND item_id=?",
                         (event_id,item_id)).fetchone()
        if saved is None:
            _error(404,"这条使用记录已移除。")
        if if_match is None:
            _error(428,"请先读取最新物品档案。")
        if if_match!='"'+parent["updated_at"]+'"':
            _error(412,"这份档案已更新，请核对最新内容后再保存。")
        changes=body.model_dump(exclude_unset=True)
        if "kind" in changes:
            changes["kind"]=changes["kind"] or "记录"
        changes={k:v for k,v in changes.items() if v!=saved[k]}
        if changes:
            db.execute("UPDATE item_events SET "+",".join(k+"=?" for k in changes)+" WHERE id=? AND item_id=?",
                       (*changes.values(),event_id,item_id))
            _touch(db,item_id)
        return {"item":_detail(db,uid,item_id)}


@router.delete("/{item_id}/events/{event_id}")
def remove_event(item_id:str,event_id:str,user=Depends(require_user),
                 if_match:str|None=Header(None)):
    _require_id(event_id)
    with closing(connection()) as db,db:
        db.execute("BEGIN IMMEDIATE"); parent=_select_item(db,user["id"],item_id)
        if not db.execute("SELECT 1 FROM item_events WHERE item_id=? AND id=?",(item_id,event_id)).fetchone():
            _error(404,"没有找到这条售后记录。")
        if if_match is not None and if_match!='"'+parent["updated_at"]+'"':
            _error(412,"这份档案已更新，请核对最新内容后再删除记录。")
        if db.execute("DELETE FROM item_events WHERE item_id=? AND id=?",(item_id,event_id)).rowcount!=1:
            _error(404,"没有找到这条售后记录。")
        db.execute("""UPDATE item_import_batches SET digest='',result_json='{}' WHERE owner_id=?
                   AND batch_id>='event:' AND batch_id<'event;' AND json_extract(result_json,'$.event')=?""",(user["id"],event_id))
        _touch(db,item_id)
        return {"item":_detail(db,user["id"],item_id)}


def _document_name(original: str | None) -> tuple[str,str]:
    # Never use client filenames for storage. Strip client-side path fragments.
    raw=unicodedata.normalize("NFC",(original or "").replace("\\","/").rsplit("/",1)[-1])
    name="".join(ch for ch in raw if unicodedata.category(ch)[0]!="C").strip(" .")
    name=re.sub(r'[<>:"|?*]',"_",name)
    suffix=Path(name).suffix.lower()
    if suffix not in _EXTENSIONS or not name[:-len(suffix)].strip(" ."):
        _error(415,"请选择 PDF、JPG、PNG 或 WebP 格式的凭证。")
    base=name[:-len(suffix)].encode("utf-8")[:200-len(suffix.encode("utf-8"))].decode("utf-8","ignore")
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])",base):
        base="_"+base
    return base+suffix,_EXTENSIONS[suffix]


def _verify_document(path: Path,mime: str):
    if mime=="application/pdf":
        # The PDF remains private opaque data, delivered as an attachment, not rendered here.
        with path.open("rb") as f:
            head=f.read(24)
            f.seek(max(0,path.stat().st_size-2048)); tail=f.read()
        if not re.match(rb"^%PDF-[12]\.\d\b",head) or b"%%EOF" not in tail:
            _error(415,"文件内容与 PDF 格式不符。")
        return
    expected={"image/jpeg":"JPEG","image/png":"PNG","image/webp":"WEBP"}[mime]
    try:
        with Image.open(path, formats=[expected]) as im:
            if im.format!=expected or im.width*im.height>MAX_PIXELS:
                _error(415,"图片格式不符，或尺寸超过 3200 万像素。")
            im.verify()
    except (UnidentifiedImageError,ValueError,OSError,SyntaxError,Image.DecompressionBombError):
        _error(415,"无法读取图片，请上传完好的 JPG、PNG 或 WebP 原件。")


@router.post("/{item_id}/attachments",status_code=201)
def add_attachment(item_id:str,file:UploadFile=File(...),user=Depends(require_user),
                   upload_key:str|None=Header(default=None,alias="Idempotency-Key")):
    if upload_key is not None and not _ID.fullmatch(upload_key):
        _error(422,"本次上传标识无效，请重新选择文件。")
    digest=hashlib.sha256()
    name,mime=_document_name(file.filename)
    uid=user["id"]
    with closing(connection()) as db:
        _select_item(db,uid,item_id)
        root=_storage_root(db)
        root.mkdir(parents=True,exist_ok=True,mode=0o700)
        stage: Path|None=None; final: Path|None=None; committed=False
        try:
            size=0
            with tempfile.NamedTemporaryFile(dir=root,prefix=".upload-",delete=False) as tmp:
                stage=Path(tmp.name)
                while True:
                    chunk=file.file.read(256*1024)
                    if not chunk:
                        break
                    size+=len(chunk)
                    if size>MAX_FILE_BYTES:
                        _error(413,"单份凭证不能超过 12 MiB。")
                    digest.update(chunk)
                    tmp.write(chunk)
                tmp.flush()
                os.fsync(tmp.fileno())
            if not size:
                _error(422,"文件为空，请选择凭证原件。")
            _verify_document(stage,mime)
            with db:
                db.execute("BEGIN IMMEDIATE"); _select_item(db,uid,item_id)
                if upload_key is not None:
                    db.execute("DELETE FROM item_receipt_uploads WHERE expires_at<=unixepoch()")
                    saved=db.execute("""SELECT u.attachment_id,a.name,a.mime,a.size,u.upload_digest
                        FROM item_receipt_uploads u LEFT JOIN item_attachments a ON a.id=u.attachment_id
                        WHERE u.item_id=? AND u.upload_key=?""",(item_id,upload_key)).fetchone()
                    if saved:
                        if saved["attachment_id"] is None:
                            _error(410,"这份凭证已被移除。如需重新添加，请重新选择文件。")
                        if tuple(saved)[1:]!=(name,mime,size,digest.hexdigest()):
                            _error(409,"这次上传的文件与原件不同，请重新选择文件。")
                        return {"item":_detail(db,uid,item_id),"replayed":True}
                if db.execute("SELECT count(*) FROM item_attachments WHERE item_id=?",(item_id,)).fetchone()[0]>=MAX_DOCUMENTS:
                    _error(409,"每件物品最多保存 12 份凭证。")
                current=db.execute("""SELECT COALESCE(sum(a.size),0) FROM item_attachments a
                     JOIN items i ON a.item_id=i.id WHERE i.owner_id=?""",(uid,)).fetchone()[0]
                if current+size>MAX_ACCOUNT_BYTES:
                    _error(409,"凭证空间已满（128 MiB），请先移除不再需要的文件。")
                aid=_new_id(); final=root/(aid+".bin")
                os.replace(stage,final); stage=None
                db.execute("""INSERT INTO item_attachments(id,item_id,name,mime,size,created_at,content_sha256)
                           VALUES(?,?,?,?,?,?,?)""",(aid,item_id,name,mime,size,_now(),digest.hexdigest()))
                if upload_key is not None:
                    db.execute("""INSERT INTO item_receipt_uploads(item_id,upload_key,attachment_id,upload_digest)
                               VALUES(?,?,?,?)""",(item_id,upload_key,aid,digest.hexdigest()))
                _touch(db,item_id)
                item=_detail(db,uid,item_id)
            committed=True
        finally:
            if stage:
                stage.unlink(missing_ok=True)
            if final and not committed:
                final.unlink(missing_ok=True)
    return {"item":item}


class _OriginalResponse(StreamingResponse):
    """Release the staged bytes even if a client disconnects before the first chunk."""
    def __init__(self,handle,**kwargs):
        self._handle=handle
        super().__init__(iter(lambda:handle.read(128*1024),b""),**kwargs)

    async def __call__(self,scope,receive,send):
        try: await super().__call__(scope,receive,send)
        finally: self._handle.close()


@router.get("/{item_id}/attachments/{attachment_id}")
def download_attachment(item_id:str,attachment_id:str,user=Depends(require_user)):
    path,meta=attachment_path(user["id"],item_id,attachment_id)
    # Verify the bytes before the response starts. Small receipts stay in memory;
    # larger ones spill to a temporary file without reading the original twice.
    fh=tempfile.SpooledTemporaryFile(max_size=512*1024,mode="w+b")
    try:
        with open_original(path,meta["size"]) as source:
            copy_original(source,fh,meta["size"],meta["content_sha256"])
        fh.seek(0)
    except BaseException:
        fh.close()
        raise
    headers={"Content-Disposition":"attachment; filename*=UTF-8''"+quote(meta["name"],safe=""),
             "Content-Length":str(meta["size"]),"Cache-Control":"private, no-store",
             "X-Content-Type-Options":"nosniff","Content-Security-Policy":"default-src 'none'; sandbox"}
    return _OriginalResponse(fh,media_type=meta["mime"],headers=headers)


@router.delete("/{item_id}/attachments/{attachment_id}")
def remove_attachment(item_id:str,attachment_id:str,user=Depends(require_user)):
    _require_id(attachment_id)
    with closing(connection()) as db:
        with db:
            db.execute("BEGIN IMMEDIATE"); _select_item(db,user["id"],item_id)
            if db.execute("DELETE FROM item_attachments WHERE id=? AND item_id=?",(attachment_id,item_id)).rowcount!=1:
                _error(404,"没有找到这份凭证。")
            _touch(db,item_id)
            item=_detail(db,user["id"],item_id)
    try_drain_deleted_attachments([attachment_id])
    return {"item":item}
