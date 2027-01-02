"""Private item records, dated service history and original purchase documents."""
from __future__ import annotations

import os
import base64
import binascii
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
from threading import BoundedSemaphore
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.background import BackgroundTask
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from .auth import require_user
from .i18n import Problem,api_language,translate,export_language
from .db import connection
from .portable_values import canonical_text,historical_text,historical_filename,original_envelope,filename_character_allowed,normalize_filename,spreadsheet_formula_risk


router = APIRouter(prefix="/api/items", tags=["物品"])
MAX_FILE_BYTES = 12 * 1024 * 1024
MAX_ACCOUNT_BYTES = 128 * 1024 * 1024
MAX_DOCUMENTS = 12
MAX_ITEMS = 1000
MAX_EVENTS = 500
MAX_ACCOUNT_EVENTS = 5000
MAX_PIXELS = 32_000_000
# A maximum-size decoded image can occupy over 120 MiB. Bound concurrent
# validation per process without holding a database transaction or altering
# receipt, file-size, pixel or structural validation rules.
_ORIGINAL_VALIDATION_SLOTS = BoundedSemaphore(2)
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


def _error(code: int, key: str, **values):
    raise Problem(code, key, **values)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")


def _new_id() -> str:
    return uuid4().hex


def _require_id(value: str, missing: str):
    if not _ID.fullmatch(value):
        _error(404,missing)


def _date(value: Any) -> str | None:
    if value in ("",None):
        return None
    if not isinstance(value,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",value):
        _error(422,"DATE_FORMAT_INVALID")
    try:
        result=date.fromisoformat(value)
    except ValueError:
        _error(422,"DATE_INVALID")
    if result.year < 1900 or result.year > 9998:
        _error(422,"DATE_OUT_OF_RANGE")
    return result.isoformat()


def _clean_text(value: Any, field: str, limit: int, required: bool=False, multiline: bool=False) -> str:
    if value is None:
        value=""
    if not isinstance(value,str):
        _error(422,"TEXT_TYPE_INVALID",field=field)
    # Normalize line endings and canonical forms, but preserve meaningful punctuation.
    value=unicodedata.normalize("NFC",value.replace("\r\n","\n").replace("\r","\n")).strip()
    if required and not value:
        _error(422,"TEXT_REQUIRED",field=field)
    if len(value)>limit or _CONTROL.search(value):
        _error(422,"TEXT_TOO_LONG_OR_INVALID",field=field)
    if not multiline and any(ch in value for ch in "\t\n"):
        _error(422,"TEXT_ONE_LINE",field=field)
    return value


def _stored_text(value,field,limit,required=False,multiline=False,context=None,source_field=None):
    context=context or {};mode=context.get("mode","new");previous=context.get("previous",{})
    if mode=="legacy":
        return _clean_text(value,field,limit,required,multiline)
    source_field=source_field or field
    if source_field in previous and isinstance(value,str) and value==previous[source_field]:
        return value
    if mode=="exact":
        required=required or field=="kind"
        if not isinstance(value,str):_error(422,"TEXT_TYPE_INVALID",field=field)
        if required and not value:_error(422,"TEXT_REQUIRED",field=field)
        if not historical_text(value,limit,multiline,required):_error(422,"TEXT_TOO_LONG_OR_INVALID",field=field)
        return value
    if value is None:value=""
    if not isinstance(value,str):_error(422,"TEXT_TYPE_INVALID",field=field)
    value=canonical_text(value)
    if required and not value:_error(422,"TEXT_REQUIRED",field=field)
    if len(value)>limit or any(unicodedata.category(ch) in ("Cc","Cs") and ch not in "\t\n" for ch in value):
        _error(422,"TEXT_TOO_LONG_OR_INVALID",field=field)
    if not multiline and any(ch in value for ch in "\t\n\u2028\u2029"):
        _error(422,"TEXT_ONE_LINE",field=field)
    return value


def _restore_exact(value,key=None):
    if value is None:return False
    if value!="exact":_error(422,"RESTORE_ARCHIVE_MODE_INVALID")
    if key is None:_error(422,"RESTORE_IDENTITY_KEY_REQUIRED")
    return True


def _parse_model(model,body,context=None):
    try:return model.model_validate(body,context=context)
    except ValidationError:_error(422,"VALIDATION_FAILED")


def _attempt_parse(parse):
    try:return parse(),None
    except (Problem,ValidationError) as exc:return None,exc


def _intent_digest(payload):
    try:return hashlib.sha256(payload.encode("utf-8")).hexdigest()
    except UnicodeError:return None


def _price(value: Any) -> str | None:
    if value is None or value=="":
        return None
    if isinstance(value,bool) or len(str(value))>22:
        _error(422,"PRICE_INVALID")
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
        _error(422,"PRICE_RANGE_INVALID")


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
        key=info.field_name
        return _stored_text(v,key,_TEXT_LIMITS[key],key=="name",key=="notes",info.context)

    @field_validator(*_DATE_FIELDS,mode="before")
    @classmethod
    def validate_date(cls,v):
        return _date(v)

    @field_validator("currency",mode="before")
    @classmethod
    def validate_currency(cls,v):
        val=(v or "CNY").strip().upper() if isinstance(v,str) or v is None else ""
        if val not in _CURRENCIES:
            _error(422,"CURRENCY_INVALID")
        return val

    @field_validator("archived_at",mode="before")
    @classmethod
    def validate_archive_date(cls,v):
        if v is None or v=="":
            return None
        if not isinstance(v,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z",v):
            _error(422,"ARCHIVE_TIMESTAMP_INVALID")
        try:
            parsed=datetime.fromisoformat(v.replace("Z","+00:00"))
            if not 1900<=parsed.year<=9998:
                raise ValueError
        except ValueError:
            _error(422,"ARCHIVE_TIMESTAMP_INVALID")
        return v

    @field_validator("price",mode="before")
    @classmethod
    def validate_price(cls,v):
        return _price(v)


def _id_set(value,limit,key):
    if not isinstance(value,list) or len(value)>limit or any(not isinstance(v,str) or not _ID.fullmatch(v) for v in value) or len(set(value))!=len(value):
        _error(422,key)
    return sorted(value)


class EventFields(BaseModel):
    model_config=ConfigDict(extra="forbid")
    kind: str = "记录"
    title: str
    date: str
    notes: str = ""
    attachment_ids: list[str] = Field(default_factory=list)

    @field_validator("attachment_ids",mode="before")
    @classmethod
    def validate_attachment_ids(cls,v):
        return _id_set(v,MAX_DOCUMENTS,"EVENT_ATTACHMENTS_INVALID")

    @field_validator("kind","title","notes",mode="before")
    @classmethod
    def validate_text(cls,v,info):
        key=info.field_name
        return _stored_text(v, "event_notes" if key=="notes" else key,
                           {"kind":40,"title":160,"notes":4000}[key], key=="title",key=="notes",info.context,key)

    @field_validator("date",mode="before")
    @classmethod
    def validate_date(cls,v):
        result=_date(v)
        if result is None:
            _error(422,"EVENT_DATE_REQUIRED")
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
            # Additive identity receipts and same-item relationship constraints.
            columns={r["name"] for r in db.execute("PRAGMA table_info(item_receipt_uploads)")}
            for name,definition in (("identity_token","TEXT"),("identity_abandoned","INTEGER NOT NULL DEFAULT 0 CHECK(identity_abandoned IN (0,1))"),("identity_committed_revision","TEXT")):
                if name not in columns:
                    db.execute(f"ALTER TABLE item_receipt_uploads ADD COLUMN {name} {definition}")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS item_events_parent_id ON item_events(item_id,id)")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS item_attachments_parent_id ON item_attachments(item_id,id)")
            db.execute("""CREATE TABLE IF NOT EXISTS item_event_attachments(
                item_id TEXT NOT NULL,event_id TEXT NOT NULL,attachment_id TEXT NOT NULL,
                PRIMARY KEY(item_id,event_id,attachment_id),
                FOREIGN KEY(item_id,event_id) REFERENCES item_events(item_id,id) ON DELETE CASCADE,
                FOREIGN KEY(item_id,attachment_id) REFERENCES item_attachments(item_id,id) ON DELETE CASCADE
            ) WITHOUT ROWID""")
            db.execute("CREATE INDEX IF NOT EXISTS item_event_attachments_reverse ON item_event_attachments(item_id,attachment_id,event_id)")
            db.execute("DROP TRIGGER IF EXISTS item_remember_removed_upload")
            db.execute("""CREATE TRIGGER item_remember_removed_upload AFTER DELETE ON item_attachments
                BEGIN
                    DELETE FROM item_receipt_uploads WHERE expires_at<=unixepoch();
                    UPDATE item_receipt_uploads SET attachment_id=NULL,upload_digest=NULL,expires_at=unixepoch()+86400,
                        identity_abandoned=0,identity_committed_revision=NULL WHERE attachment_id=OLD.id;
                END""")
            db.execute("DELETE FROM item_receipt_uploads WHERE expires_at<=unixepoch()")
            from . import actions as item_actions
            item_actions.init(db)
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
    _require_id(item_id,"ITEM_NOT_FOUND_RECORD")
    row=db.execute("SELECT * FROM items WHERE owner_id=? AND id=?",(owner_id,item_id)).fetchone()
    if row is None:
        _error(404,"ITEM_NOT_FOUND")
    return row


def _item_dict(row):
    return {**{key:row[key] for key in _ITEM_FIELDS},"events":[],"attachments":[]}


def _with_relationships(include):
    return include in ("relationships","relationships,actions","actions,relationships")


def _with_actions(include):
    return include in ("actions","relationships,actions","actions,relationships")


def _detail(db, owner_id, item_id, relationships=False, actions=False):
    item=_item_dict(_select_item(db,owner_id,item_id))
    item["events"]=[dict(r) for r in db.execute(
        "SELECT id,kind,title,date,notes FROM item_events WHERE item_id=? ORDER BY date DESC,created_at DESC,id",
        (item_id,))]
    item["attachments"]=[dict(r) for r in db.execute(
        "SELECT id,name,mime,size FROM item_attachments WHERE item_id=? ORDER BY created_at,id",(item_id,))]
    if relationships:
        by_event={e["id"]:[] for e in item["events"]}
        for row in db.execute("SELECT event_id,attachment_id FROM item_event_attachments WHERE item_id=? ORDER BY event_id,attachment_id",(item_id,)):
            by_event[row["event_id"]].append(row["attachment_id"])
        for event in item["events"]:
            event["attachment_ids"]=by_event[event["id"]]
    if actions:
        from . import actions as item_actions
        item["actions"]=item_actions.details(db,item_id)
    return item


def _creation_result(db, owner_id, item_id, compact=False, replayed=None, relationships=False, actions=False):
    if compact:
        row=db.execute("SELECT id,updated_at FROM items WHERE owner_id=? AND id=?",(owner_id,item_id)).fetchone()
        if row is None:
            _error(404,"ITEM_NOT_FOUND")
        return {"accepted":True,"item_id":row["id"],"updated_at":row["updated_at"],"replayed":replayed is True}
    return {"item":_detail(db,owner_id,item_id,relationships,actions),**({"replayed":replayed} if replayed is not None else {})}


def detail_for_owner(owner_id: str, item_id: str, relationships=False, actions=False) -> dict:
    with closing(connection()) as db, db:
        db.execute("BEGIN")
        return _detail(db,owner_id,item_id,relationships,actions)


def attachment_path(owner_id: str,item_id: str,attachment_id: str):
    _require_id(item_id,"ATTACHMENT_NOT_FOUND_RECORD"); _require_id(attachment_id,"ATTACHMENT_NOT_FOUND_RECORD")
    with closing(connection()) as db:
        row=db.execute("""SELECT a.id,a.name,a.mime,a.size,a.content_sha256 FROM item_attachments a
            JOIN items i ON a.item_id=i.id WHERE i.owner_id=? AND i.id=? AND a.id=?""",
            (owner_id,item_id,attachment_id)).fetchone()
        if row is None:
            _error(404,"ATTACHMENT_NOT_FOUND")
        p=_storage_root(db)/(row["id"]+".bin")
        if not p.is_file():
            _error(410,"ORIGINAL_MISSING")
        return p,dict(row)


_ORIGINAL_UNAVAILABLE = "ORIGINAL_INTEGRITY_FAILED"


def open_original(path, size):
    try:
        fh=path.open("rb")
    except FileNotFoundError:
        _error(410,"ORIGINAL_MISSING")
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
        _error(422,"DATE_ORDER_INVALID")


def _next_stamp(previous):
    old=datetime.fromisoformat(previous.replace("Z","+00:00"))
    stamp=max(datetime.now(timezone.utc),old+timedelta(microseconds=1))
    return stamp.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00","Z")


def _touch(db, item_id):
    old=db.execute("SELECT updated_at FROM items WHERE id=?",(item_id,)).fetchone()[0]
    db.execute("UPDATE items SET updated_at=? WHERE id=?",(_next_stamp(old),item_id))


@router.get("")
def list_items(user=Depends(require_user),include:str|None=None,if_none_match:str|None=Header(None)):
    with closing(connection()) as db, db:
        db.execute("BEGIN")
        # Keep list responses bounded regardless of long private notes or service history.
        # Detail includes the full originals; summaries cover the dashboard and filters.
        action_fields=""
        if _with_actions(include):
            from .actions import SUMMARY_SQL
            action_fields=SUMMARY_SQL
        rows=db.execute("""SELECT i.id,i.name,i.category,i.brand,i.model,i.purchased_on,i.return_until,
            i.warranty_until,i.merchant,i.currency,i.price,i.created_at,i.updated_at,i.archived_at,
            (SELECT count(*) FROM item_events e WHERE e.item_id=i.id) AS event_count,
            (SELECT count(*) FROM item_attachments a WHERE a.item_id=i.id) AS attachment_count"""+action_fields+"""
            FROM items i WHERE i.owner_id=? ORDER BY i.updated_at DESC,i.id""",(user["id"],))
        payload={"items":[dict(r) for r in rows],"capabilities":{"archive_status":True,"restore_empty":True,"attachment_idempotency":True,"creation_idempotency":True,"event_idempotency":True,"pass_idempotency":True,"serial_lookup":True,"material_lookup":True,"compact_restore_receipts":True,"event_attachment_links":True,"restore_identity_receipts":True,"item_actions":True,"restore_action_identities":True,"archive_value_preservation":True}}
    # Validate the exact summary snapshot after authentication; clocks alone do
    # not cover relationship counts, capability changes or removals.
    response=JSONResponse(payload,headers={"Cache-Control":"private, no-store"})
    scope="actions" if _with_actions(include) else "items"
    digest=hashlib.sha256((user["id"]+"\0"+scope+"\0").encode())
    digest.update(response.body)
    tag='"fc1-native-'+digest.hexdigest()+'"'
    response.headers["ETag"]=tag
    condition=if_none_match or ""
    if condition.strip()=="*" or any(token.strip().removeprefix("W/")==tag for token in condition.split(",")):
        return Response(status_code=304,headers={"Cache-Control":"private, no-store","ETag":tag})
    return response



class SerialLookup(BaseModel):
    model_config=ConfigDict(extra="forbid")
    query: str = Field(min_length=1,max_length=180)


def _serial_key(value):
    # Typographic variations on a label should not require retyping it.
    return re.sub(r"[ ‐‑‒–—-]", "", unicodedata.normalize("NFKC", value)).upper()


@router.post("/lookup-serial")
def lookup_serial(body:SerialLookup,user=Depends(require_user)):
    key=_serial_key(_clean_text(body.query,"serial",180,True))
    if not key:
        _error(422,"SERIAL_SEARCH_REQUIRED")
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


# Material lookup is deliberately separate from the lean collection summary.
# POST keeps private search terms out of URLs. Each term is a literal substring,
# and only the owner's ready metadata is returned; originals and full notes
# are never read into the response.
_MATERIAL_PAGE = 30
_MATERIAL_SCOPES = ("all","active","archived")
_MATERIAL_TYPES = ("all","attachment","event")
_MATERIAL_MAX_OFFSET = MAX_ITEMS*MAX_DOCUMENTS+MAX_ACCOUNT_EVENTS


def _material_terms(query):
    if not isinstance(query,str) or len(query)>180 or _CONTROL.search(query) or any(c in query for c in "\t\n\r"):
        _error(422,"MATERIAL_SEARCH_INVALID")
    terms=unicodedata.normalize("NFC",query).strip().split()
    if not 1<=len(terms)<=6:
        _error(422,"MATERIAL_SEARCH_INVALID")
    variants=[]
    for term in dict.fromkeys(terms):
        folded=unicodedata.normalize("NFKC",term)
        # SQLite's lower() is ASCII-only on both deployments. Search canonical
        # and compatibility spellings, and sensible Unicode case variants;
        # stored user text is not modified or written to an extra index.
        wide="".join(chr(ord(ch)+0xFEE0) if 0x21<=ord(ch)<=0x7e else ch for ch in folded)
        # Collapse ASCII-case equivalents before SQLite scans long notes.
        ascii_lower=str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ","abcdefghijklmnopqrstuvwxyz")
        spellings=dict.fromkeys(value.translate(ascii_lower) for base in (term,folded,wide)
                               for value in (base,base.lower(),base.upper()))
        variants.append(list(spellings))
    return json.dumps(variants,ensure_ascii=False,separators=(",",":"))


def _material_request(body):
    if not isinstance(body,dict) or set(body)-{"query","type","scope","offset"}:
        _error(422,"SEARCH_FIELDS_INVALID")
    kind=body.get("type","all");scope=body.get("scope","all");offset=body.get("offset",0)
    if kind not in _MATERIAL_TYPES or scope not in _MATERIAL_SCOPES or isinstance(offset,bool) or not isinstance(offset,(int,float)) or not 0<=offset<=_MATERIAL_MAX_OFFSET or int(offset)!=offset:
        _error(422,"MATERIAL_SEARCH_INVALID")
    return _material_terms(body.get("query")),kind,scope,int(offset)


def _material_lookup(db,owner_id,terms,kind,scope,offset):
    # CROSS JOIN keeps traversal owner-first via items_owner_updated rather
    # than starting from the entire site's files or events. json_each uses
    # literal terms with fixed parameter count even at the bounded maximum.
    # Rank only the bounded result page within each item's exact filename group,
    # using the same ascending creation timestamp and ID order as item detail.
    rows=db.execute("""WITH terms AS (SELECT value AS spellings FROM json_each(?)),
        matches AS (
          SELECT 'attachment' AS type,a.id,a.name AS label,NULL AS date,NULL AS kind,
            a.mime,a.size,a.created_at,NULL AS sort_date,1 AS title_hit,0 AS kind_hit,0 AS notes_hit,
            i.id AS item_id,i.name AS item_name,i.brand,i.model,i.merchant,i.purchased_on,i.archived_at,i.updated_at
          FROM items i CROSS JOIN item_attachments a ON a.item_id=i.id
          WHERE i.owner_id=? AND ? IN ('all','attachment')
            AND (?='all' OR (i.archived_at IS NULL AND ?='active') OR (i.archived_at IS NOT NULL AND ?='archived'))
            AND NOT EXISTS(SELECT 1 FROM terms t WHERE NOT EXISTS(
              SELECT 1 FROM json_each(t.spellings) v WHERE instr(lower(a.name),lower(v.value))>0))
          UNION ALL
          SELECT 'event',e.id,e.title,e.date,e.kind,NULL,NULL,e.created_at,e.date,
            EXISTS(SELECT 1 FROM terms t,json_each(t.spellings) v WHERE instr(lower(e.title),lower(v.value))>0),
            EXISTS(SELECT 1 FROM terms t,json_each(t.spellings) v WHERE instr(lower(e.kind),lower(v.value))>0),
            EXISTS(SELECT 1 FROM terms t,json_each(t.spellings) v WHERE instr(lower(e.notes),lower(v.value))>0),
            i.id,i.name,i.brand,i.model,i.merchant,i.purchased_on,i.archived_at,i.updated_at
          FROM items i CROSS JOIN item_events e ON e.item_id=i.id
          WHERE i.owner_id=? AND ? IN ('all','event')
            AND (?='all' OR (i.archived_at IS NULL AND ?='active') OR (i.archived_at IS NOT NULL AND ?='archived'))
            AND NOT EXISTS(SELECT 1 FROM terms t WHERE NOT EXISTS(
              SELECT 1 FROM json_each(t.spellings) v WHERE instr(lower(e.title),lower(v.value))>0
               OR instr(lower(e.kind),lower(v.value))>0 OR instr(lower(e.notes),lower(v.value))>0))
        ), page AS MATERIALIZED (
          SELECT * FROM matches ORDER BY title_hit DESC,coalesce(sort_date,substr(created_at,1,10)) DESC,
            created_at DESC,id,type LIMIT ? OFFSET ?
        )
        SELECT page.*,
          CASE WHEN page.type='attachment' THEN (
            SELECT CASE WHEN count(*)>1 THEN json_object(
              'number',sum(CASE WHEN d.created_at<page.created_at OR
                (d.created_at=page.created_at AND d.id<=page.id) THEN 1 ELSE 0 END),
              'total',count(*)) END
            FROM item_attachments d INDEXED BY item_attachments_by_item
            WHERE d.item_id=page.item_id AND d.name=page.label COLLATE BINARY
          ) END AS duplicate
        FROM page ORDER BY title_hit DESC,coalesce(sort_date,substr(created_at,1,10)) DESC,
          created_at DESC,id,type""",
        (terms,owner_id,kind,scope,scope,scope,owner_id,kind,scope,scope,scope,_MATERIAL_PAGE+1,offset)).fetchall()
    result=[]
    for row in rows[:_MATERIAL_PAGE]:
        fields=["name"] if row["type"]=="attachment" else [field for field in ("title","kind","notes") if row[field+"_hit"]]
        item={"id":row["item_id"],"name":row["item_name"],"brand":row["brand"],"model":row["model"],
              "merchant":row["merchant"],"purchased_on":row["purchased_on"],"archived_at":row["archived_at"],
              "updated_at":row["updated_at"]}
        result.append({**{k:row[k] for k in ("type","id","label","date","kind","mime","size","created_at")},
                       "item":item,"matched_fields":fields,
                       "duplicate":json.loads(row["duplicate"]) if row["duplicate"] is not None else None})
    return {"matches":result,"next_offset":offset+_MATERIAL_PAGE if len(rows)>_MATERIAL_PAGE else None}


@router.post("/lookup-materials")
def lookup_materials(body:dict,user=Depends(require_user)):
    terms,kind,scope,offset=_material_request(body)
    with closing(connection()) as db,db:
        db.execute("BEGIN")
        return _material_lookup(db,user["id"],terms,kind,scope,offset)


def _item_input(body,mode="new"):
    data=_parse_model(ItemFields,body,{"mode":mode}).model_dump(exclude_unset=True)
    if not data.get("name"):_error(422,"ITEM_NAME_REQUIRED")
    _check_dates(data)
    return data


@router.post("",status_code=201)
def create_item(body:dict,user=Depends(require_user),
                creation_key:str|None=Header(default=None,alias="Idempotency-Key"),include:str|None=None):
    if creation_key is not None:
        if not _ID.fullmatch(creation_key):_error(422,"ITEM_KEY_INVALID")
        data,error=_attempt_parse(lambda:_item_input(body))
        legacy,_=_attempt_parse(lambda:_item_input(body,"legacy"))
        uid=user["id"]
        # Legacy normalization is used solely to recognize an already committed key.
        saved=_save_rows([data] if data is not None else None,uid,"create:"+creation_key,manual=True,
                         prior_rows=[legacy] if legacy is not None else None,validation_error=error)
        with closing(connection()) as db,db:
            db.execute("BEGIN")
            if not db.execute("SELECT 1 FROM items WHERE id=? AND owner_id=?",(saved["ids"][0],uid)).fetchone():
                _error(410,"ITEM_REMOVED")
            return {"item":_detail(db,uid,saved["ids"][0],_with_relationships(include),_with_actions(include)),"replayed":saved["replayed"]}
    data=_item_input(body);now=_now();item_id=_new_id();uid=user["id"]
    data.update(id=item_id,owner_id=uid,created_at=now,updated_at=now)
    with closing(connection()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT count(*) FROM items WHERE owner_id=?",(uid,)).fetchone()[0]>=MAX_ITEMS:
            _error(409,"ITEM_CAPACITY",limit=MAX_ITEMS)
        db.execute(f"INSERT INTO items({','.join(data)}) VALUES ({','.join('?' for _ in data)})",tuple(data.values()))
        return {"item":_detail(db,uid,item_id,_with_relationships(include),_with_actions(include))}


class ImportPayload(BaseModel):
    model_config=ConfigDict(extra="forbid")
    import_id: str
    rows: list[dict[str,Any]]
    require_empty: bool = Field(default=False,strict=True)
    expected_ids:list[str]|None=None
    replay_only:bool=Field(default=False,strict=True)

    @field_validator("expected_ids",mode="before")
    @classmethod
    def validate_expected_ids(cls,v):
        return _id_set(v,MAX_ITEMS,"RESTORE_COLLECTION_INVALID")


def _import_rows(rows,mode):
    normalized=[]
    for idx,raw in enumerate(rows,1):
        try:
            row=ItemFields.model_validate(raw,context={"mode":mode}).model_dump(exclude_unset=True)
            if not row.get("name"):_error(422,"ITEM_NAME_REQUIRED")
            _check_dates(row)
        except Problem as exc:
            raise exc.for_row(idx) from None
        except ValueError:
            _error(422,"IMPORT_ROW_VALIDATION",row=idx)
        normalized.append(row)
    return normalized


@router.post("/import")
def import_items(body:ImportPayload,user=Depends(require_user),
                 restore_mode:str|None=Header(default=None,alias="X-Foliorill-Archive-Values")):
    if not _ID.fullmatch(body.import_id) or not 1<=len(body.rows)<=100:_error(422,"IMPORT_BATCH_SIZE")
    exact=_restore_exact(restore_mode,body.import_id)
    normalized,error=_attempt_parse(lambda:_import_rows(body.rows,"exact" if exact else "new"))
    legacy=None
    if not exact:legacy,_=_attempt_parse(lambda:_import_rows(body.rows,"legacy"))
    return _save_rows(normalized,user["id"],body.import_id,require_empty=body.require_empty,expected_ids=body.expected_ids,
                      replay_only=body.replay_only,prior_rows=legacy,validation_error=error)


def _batch_digest(rows,require_empty,expected_ids):
    if rows is None:return None
    payload=json.dumps(rows,ensure_ascii=False,sort_keys=True,separators=(",",":"))
    if require_empty:payload="require_empty\n"+payload
    if expected_ids is not None:payload="expected_ids\n"+json.dumps(expected_ids,separators=(",",":"))+"\n"+payload
    return _intent_digest(payload)


def _save_rows(normalized,uid,batch_id,*,require_empty=False,manual=False,expected_ids=None,replay_only=False,prior_rows=None,validation_error=None):
    """Atomically persist validated rows or confirm an owner-scoped existing intent."""
    digest=_batch_digest(normalized,require_empty,expected_ids)
    prior_digest=_batch_digest(prior_rows,require_empty,expected_ids)
    with closing(connection()) as conn,conn:
        conn.execute("BEGIN" if replay_only else "BEGIN IMMEDIATE")
        if manual:
            # Only short-lived receipts, containing no original field values.
            cutoff=(datetime.now(timezone.utc)-timedelta(days=2)).isoformat(timespec="microseconds").replace("+00:00","Z")
            conn.execute("DELETE FROM item_import_batches WHERE owner_id=? AND batch_id>='create:' AND batch_id<'create;' AND created_at<?",(uid,cutoff))
        previous=conn.execute("SELECT digest,result_json FROM item_import_batches WHERE owner_id=? AND batch_id=?",(uid,batch_id)).fetchone()
        if previous:
            if manual and not previous["digest"]:_error(410,"ITEM_REMOVED")
            if previous["digest"] not in (digest,prior_digest):
                _error(409,"ITEM_INTENT_CONFLICT" if manual else "IMPORT_INTENT_CONFLICT")
            return {**json.loads(previous["result_json"]),"replayed":True}
        if validation_error:raise validation_error
        if replay_only:_error(409,"RESTORE_BATCH_RECEIPT_MISSING")
        if digest is None:_error(422,"VALIDATION_FAILED")
        total=conn.execute("SELECT count(*) FROM items WHERE owner_id=?",(uid,)).fetchone()[0]
        if require_empty and total:
            _error(409,"RESTORE_NOT_EMPTY")
        if expected_ids is not None and (total!=len(expected_ids) or conn.execute(
            "SELECT 1 FROM items WHERE owner_id=? AND id NOT IN (SELECT value FROM json_each(?)) LIMIT 1",
            (uid,json.dumps(expected_ids))).fetchone()):
            _error(409,"RESTORE_COLLECTION_CONFLICT")
        if total+len(normalized)>MAX_ITEMS:
            _error(409,"ITEM_CAPACITY" if manual else "IMPORT_CAPACITY",limit=MAX_ITEMS)
        ids=[];revisions=[]
        for row in normalized:
            iid=_new_id(); t=_now(); data={**row,"id":iid,"owner_id":uid,"created_at":t,"updated_at":t}
            conn.execute(f"INSERT INTO items({','.join(data)}) VALUES({','.join('?' for _ in data)})",tuple(data.values()))
            ids.append(iid);revisions.append(t)
        result={"imported":len(ids),"ids":ids}
        if expected_ids is not None:result["revisions"]=revisions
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
    if s.startswith("'") or spreadsheet_formula_risk(s):
        return "'"+s
    return s

@router.get("/export.csv")
def inventory_sheet(request:Request,user=Depends(require_user)):
    uid=user["id"];lang=export_language(request)
    # Materialize one SQLite snapshot before streaming. Pending client reads do not retain a
    # database transaction or move a thread-bound connection between request worker threads.
    output=tempfile.SpooledTemporaryFile(max_size=1024*1024,mode="w+b")
    try:
        buf=io.StringIO(newline="")
        writer=csv.writer(buf)
        def line(row):
            buf.seek(0);buf.truncate(0);writer.writerow(row);output.write(buf.getvalue().encode("utf-8"))
        output.write(b"\xef\xbb\xbf")
        line([translate("documents.sheet."+key,lang) for key,_ in SHEET_COLUMNS]+[translate("documents.sheet.format",lang)])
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
       "Content-Length":str(size),"Content-Language":lang,
       "Content-Disposition":'attachment; filename="foliorill-inventory.csv"',
       "Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"})

@router.get("/{item_id}")
def get_item(item_id:str,user=Depends(require_user),include:str|None=None):
    return {"item":detail_for_owner(user["id"],item_id,_with_relationships(include),_with_actions(include))}


@router.patch("/{item_id}")
def update_item(item_id:str,body:dict,user=Depends(require_user),if_match:str | None=Header(None),include:str|None=None):
    if "archived_at" in body:_error(422,"ARCHIVE_OPERATION_REQUIRED")
    with closing(connection()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        row=_select_item(db,user["id"],item_id)
        if if_match is not None and if_match != '"'+row["updated_at"]+'"':
            _error(412,"ITEM_REVISION_CONFLICT")
        data=_parse_model(ItemFields,body,{"previous":dict(row)}).model_dump(exclude_unset=True)
        _check_dates({**dict(row),**data})
        if data:
            data["updated_at"]=_next_stamp(row["updated_at"])
            db.execute(f"UPDATE items SET {','.join(k+'=?' for k in data)} WHERE id=?",(*data.values(),item_id))
        return {"item":_detail(db,user["id"],item_id,_with_relationships(include),_with_actions(include))}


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
def archive_state(item_id:str,body:ArchiveState,user=Depends(require_user),include:str|None=None):
    uid=user["id"]
    with closing(connection()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        row=_select_item(db,uid,item_id)
        if body.expected_updated_at!=row["updated_at"]:
            _error(409,"ARCHIVE_REVISION_CONFLICT")
        if body.archived!=(row["archived_at"] is not None):
            stamp=datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00","Z") if body.archived else None
            db.execute("UPDATE items SET archived_at=?,updated_at=? WHERE id=? AND owner_id=?",
                       (stamp,_next_stamp(row["updated_at"]),item_id,uid))
        return {"item":_detail(db,uid,item_id,_with_relationships(include),_with_actions(include))}


@router.delete("/{item_id}")
def delete_item(item_id:str,user=Depends(require_user),if_match:str | None=Header(None)):
    with closing(connection()) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")
            row=_select_item(db,user["id"],item_id)
            if if_match is not None and if_match != '"'+row["updated_at"]+'"':
                _error(412,"ITEM_DELETE_REVISION_CONFLICT")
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


def _identity_mode(mode,key,version):
    if mode!="identity":
        return False
    if key is None:
        _error(422,"RESTORE_IDENTITY_KEY_REQUIRED")
    if version is None:
        _error(428,"RESTORE_REVISION_REQUIRED")
    return True


def _identity_result(item_id,entry_id,revision,replayed):
    if not isinstance(entry_id,str) or not _ID.fullmatch(entry_id) or not isinstance(revision,str) or not revision:
        _error(409,"RESTORE_IDENTITY_UNAVAILABLE")
    return {"accepted":True,"item_id":item_id,"entry_id":entry_id,"updated_at":revision,"replayed":replayed}


def _link_existing(db,iid,ids):
    found=db.execute("SELECT count(*) FROM item_attachments WHERE item_id=? AND id IN (SELECT value FROM json_each(?))",
                     (iid,json.dumps(ids))).fetchone()[0]
    if found!=len(ids):
        _error(422,"EVENT_ATTACHMENTS_INVALID")


def _replace_links(db,iid,eid,ids):
    db.execute("DELETE FROM item_event_attachments WHERE item_id=? AND event_id=? AND attachment_id NOT IN (SELECT value FROM json_each(?))",
               (iid,eid,json.dumps(ids)))
    db.executemany("INSERT OR IGNORE INTO item_event_attachments(item_id,event_id,attachment_id) VALUES(?,?,?)",
                   ((iid,eid,aid) for aid in ids))


@router.post("/{item_id}/events",status_code=201)
def add_event(item_id:str,body:dict,user=Depends(require_user),
              creation_key:str|None=Header(default=None,alias="Idempotency-Key"),
              response_mode:str|None=Header(default=None,alias="X-Foliorill-Response"),
              if_match:str|None=Header(None),include:str|None=None,
              restore_mode:str|None=Header(default=None,alias="X-Foliorill-Archive-Values")):
    uid=user["id"]
    if creation_key is not None and not _ID.fullmatch(creation_key):
        _error(422,"EVENT_KEY_INVALID")
    exact=_restore_exact(restore_mode,creation_key)
    identity=_identity_mode(response_mode,creation_key,if_match)
    compact=response_mode=="receipt" and creation_key is not None
    current,error=_attempt_parse(lambda:_parse_model(EventFields,body,{"mode":"exact" if exact else "new"}))
    legacy=None
    if creation_key and not exact:legacy,_=_attempt_parse(lambda:_parse_model(EventFields,body,{"mode":"legacy"}))
    if current is None and legacy is None:raise error
    if current is None and not creation_key:raise error
    body=current or legacy
    linked="attachment_ids" in body.model_fields_set
    if linked and if_match is None:
        _error(428,"EVENT_REVISION_REQUIRED")
    ids=body.attachment_ids;kind=body.kind or "记录";receipt="event:"+creation_key if creation_key else None
    with closing(connection()) as db, db:
        db.execute("BEGIN IMMEDIATE"); parent=_select_item(db,uid,item_id)
        if receipt:
            def intent_digest(value):
                if value is None:return None
                intent=[item_id,value.kind or "记录",value.title,value.date,value.notes]
                if linked:intent.extend(["attachment_ids",value.attachment_ids])
                if identity:intent.extend(["identity",if_match])
                return _intent_digest(json.dumps(intent,ensure_ascii=False,separators=(",",":")))
            digest=intent_digest(current);prior_digest=intent_digest(legacy)
            cutoff=(datetime.now(timezone.utc)-timedelta(days=2)).isoformat(timespec="microseconds").replace("+00:00","Z")
            db.execute("""DELETE FROM item_import_batches AS b WHERE owner_id=? AND batch_id>='event:' AND batch_id<'event;' AND created_at<?
                AND (json_extract(result_json,'$.identity') IS NOT 1 OR NOT EXISTS(SELECT 1 FROM item_events e
                  WHERE e.id=json_extract(b.result_json,'$.event') AND e.item_id=json_extract(b.result_json,'$.item')))""",(uid,cutoff))
            prior=db.execute("SELECT digest,result_json FROM item_import_batches WHERE owner_id=? AND batch_id=?",(uid,receipt)).fetchone()
            if prior:
                if not prior["digest"]:_error(410,"EVENT_REMOVED_INTENT")
                if prior["digest"] not in (digest,prior_digest):_error(409,"EVENT_INTENT_CONFLICT")
                if identity:
                    stored=json.loads(prior["result_json"]);eid=stored.get("event")
                    if not db.execute("SELECT 1 FROM item_events WHERE id=? AND item_id=?",(eid,item_id)).fetchone():
                        _error(410,"EVENT_REMOVED_INTENT")
                    return _identity_result(item_id,eid,stored.get("committed_revision"),True)
                return _creation_result(db,uid,item_id,compact,True,_with_relationships(include),_with_actions(include))
        if error:raise error
        if (identity or linked) and if_match!='"'+parent["updated_at"]+'"':
            _error(412,"RESTORE_REVISION_CONFLICT" if identity else "EVENT_REVISION_CONFLICT")
        if linked:_link_existing(db,item_id,ids)
        if db.execute("SELECT count(*) FROM item_events WHERE item_id=?",(item_id,)).fetchone()[0]>=MAX_EVENTS:
            _error(409,"ITEM_EVENT_CAPACITY",limit=MAX_EVENTS)
        if db.execute("SELECT count(*) FROM item_events e JOIN items i ON e.item_id=i.id WHERE i.owner_id=?",(uid,)).fetchone()[0]>=MAX_ACCOUNT_EVENTS:
            _error(409,"ACCOUNT_EVENT_CAPACITY",limit=MAX_ACCOUNT_EVENTS)
        eid=_new_id(); stamp=_now()
        db.execute("INSERT INTO item_events(id,item_id,kind,title,date,notes,created_at) VALUES(?,?,?,?,?,?,?)",
                   (eid,item_id,kind,body.title,body.date,body.notes,stamp))
        if linked:_replace_links(db,item_id,eid,ids)
        _touch(db,item_id)
        if receipt:
            value={"item":item_id,"event":eid}
            if identity:value.update(identity=True,committed_revision=_select_item(db,uid,item_id)["updated_at"])
            db.execute("""INSERT INTO item_import_batches(owner_id,batch_id,digest,result_json,created_at)
                       VALUES(?,?,?,?,?)""",(uid,receipt,digest,json.dumps(value),stamp))
            if identity:return _identity_result(item_id,eid,value["committed_revision"],False)
        return _creation_result(db,uid,item_id,compact,False if receipt else None,_with_relationships(include),_with_actions(include))


@router.patch("/{item_id}/events/{event_id}")
def update_event(item_id:str,event_id:str,body:dict,user=Depends(require_user),
                 if_match:str|None=Header(None),include:str|None=None):
    _require_id(event_id,"EVENT_NOT_FOUND_RECORD")
    uid=user["id"]
    with closing(connection()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        parent=_select_item(db,uid,item_id)
        saved=db.execute("SELECT kind,title,date,notes FROM item_events WHERE id=? AND item_id=?",
                         (event_id,item_id)).fetchone()
        if saved is None:
            _error(404,"EVENT_REMOVED")
        if if_match is None:
            _error(428,"EVENT_REVISION_REQUIRED")
        if if_match!='"'+parent["updated_at"]+'"':
            _error(412,"EVENT_REVISION_CONFLICT")
        changes=_parse_model(EventChanges,body,{"previous":dict(saved)}).model_dump(exclude_unset=True);ids=changes.pop("attachment_ids",None)
        if "kind" in changes:
            changes["kind"]=changes["kind"] or "记录"
        changes={k:v for k,v in changes.items() if v!=saved[k]}
        updated_links=False
        if ids is not None:
            _link_existing(db,item_id,ids)
            previous=[row[0] for row in db.execute("SELECT attachment_id FROM item_event_attachments WHERE item_id=? AND event_id=? ORDER BY attachment_id",(item_id,event_id))]
            updated_links=previous!=ids
            if updated_links:_replace_links(db,item_id,event_id,ids)
        if changes:
            db.execute("UPDATE item_events SET "+",".join(k+"=?" for k in changes)+" WHERE id=? AND item_id=?",
                       (*changes.values(),event_id,item_id))
        if changes or updated_links:_touch(db,item_id)
        return {"item":_detail(db,uid,item_id,_with_relationships(include),_with_actions(include))}


@router.delete("/{item_id}/events/{event_id}")
def remove_event(item_id:str,event_id:str,user=Depends(require_user),
                 if_match:str|None=Header(None),include:str|None=None):
    _require_id(event_id,"EVENT_NOT_FOUND_RECORD")
    with closing(connection()) as db,db:
        db.execute("BEGIN IMMEDIATE"); parent=_select_item(db,user["id"],item_id)
        if not db.execute("SELECT 1 FROM item_events WHERE item_id=? AND id=?",(item_id,event_id)).fetchone():
            _error(404,"EVENT_NOT_FOUND")
        if if_match is not None and if_match!='"'+parent["updated_at"]+'"':
            _error(412,"EVENT_DELETE_REVISION_CONFLICT")
        if db.execute("DELETE FROM item_events WHERE item_id=? AND id=?",(item_id,event_id)).rowcount!=1:
            _error(404,"EVENT_NOT_FOUND")
        db.execute("""UPDATE item_import_batches SET digest='',result_json='{}' WHERE owner_id=?
                   AND batch_id>='event:' AND batch_id<'event;' AND json_extract(result_json,'$.event')=?""",(user["id"],event_id))
        _touch(db,item_id)
        return {"item":_detail(db,user["id"],item_id,_with_relationships(include),_with_actions(include))}


def _document_name_legacy(original: str | None) -> tuple[str,str]:
    # Never use client filenames for storage. Strip client-side path fragments.
    raw=unicodedata.normalize("NFC",(original or "").replace("\\","/").rsplit("/",1)[-1])
    name="".join(ch for ch in raw if unicodedata.category(ch)[0]!="C").strip(" .")
    name=re.sub(r'[<>:"|?*]',"_",name)
    suffix=Path(name).suffix.lower()
    if suffix not in _EXTENSIONS or not name[:-len(suffix)].strip(" ."):
        _error(415,"ATTACHMENT_FORMAT_INVALID")
    base=name[:-len(suffix)].encode("utf-8")[:200-len(suffix.encode("utf-8"))].decode("utf-8","ignore")
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])",base):
        base="_"+base
    return base+suffix,_EXTENSIONS[suffix]



def _document_name(original: str | None) -> tuple[str,str]:
    raw=(original or "").replace("\\","/").rsplit("/",1)[-1]
    name=normalize_filename("".join(ch for ch in raw if filename_character_allowed(ch))).strip(" .")
    name=re.sub(r'[<>:"|?*]',"_",name)
    suffix=Path(name).suffix.lower()
    if suffix not in _EXTENSIONS or not name[:-len(suffix)].strip(" ."):_error(415,"ATTACHMENT_FORMAT_INVALID")
    base=name[:-len(suffix)].encode("utf-8")[:200-len(suffix.encode("utf-8"))].decode("utf-8","ignore")
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])",base):base="_"+base
    return base+suffix,_EXTENSIONS[suffix]


def _exact_document_name(encoded):
    if encoded is None:_error(422,"RESTORE_ARCHIVE_NAME_REQUIRED")
    if not re.fullmatch(r"[A-Za-z0-9_-]{2,267}",encoded) or len(encoded)%4==1:_error(422,"RESTORE_ARCHIVE_NAME_INVALID")
    try:
        data=base64.b64decode(encoded+"="*(-len(encoded)%4),altchars=b"-_",validate=True)
        original=data.decode("utf-8")
        if base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")!=encoded or not historical_filename(original):
            _error(422,"RESTORE_ARCHIVE_NAME_INVALID")
    except (binascii.Error,UnicodeError,ValueError):_error(422,"RESTORE_ARCHIVE_NAME_INVALID")
    return original,_EXTENSIONS[Path(original).suffix]


def _verify_document(path: Path,mime: str,exact=False):
    with _ORIGINAL_VALIDATION_SLOTS:
        return _validate_document(path,mime,exact)


def _validate_document(path: Path,mime: str,exact=False):
    data=path.read_bytes()
    span=original_envelope(data,mime)
    size=len(data);del data
    if span is None or not exact and span!=size:
        _error(415,"PDF_CONTENT_INVALID" if mime=="application/pdf" else "IMAGE_CONTENT_INVALID")
    if exact or mime=="application/pdf":return

    expected={"image/jpeg":"JPEG","image/png":"PNG","image/webp":"WEBP"}[mime]
    try:
        with Image.open(path, formats=[expected]) as im:
            if im.format!=expected or im.width*im.height>MAX_PIXELS:
                _error(415,"IMAGE_CONTENT_INVALID")
            im.verify()
        with Image.open(path,formats=[expected]) as im:
            im.load()
    except (UnidentifiedImageError,ValueError,OSError,SyntaxError,Image.DecompressionBombError):
        _error(415,"IMAGE_READ_FAILED")


@router.post("/{item_id}/attachments",status_code=201)
def add_attachment(item_id:str,file:UploadFile=File(...),user=Depends(require_user),
                   upload_key:str|None=Header(default=None,alias="Idempotency-Key"),
                   response_mode:str|None=Header(default=None,alias="X-Foliorill-Response"),
                   if_match:str|None=Header(None),include:str|None=None,
                   restore_mode:str|None=Header(default=None,alias="X-Foliorill-Archive-Values"),
                   archive_name:str|None=Header(default=None,alias="X-Foliorill-Archive-Name")):
    if upload_key is not None and not _ID.fullmatch(upload_key):
        _error(422,"UPLOAD_KEY_INVALID")
    compact=response_mode=="receipt" and upload_key is not None
    identity=_identity_mode(response_mode,upload_key,if_match)
    exact=_restore_exact(restore_mode,upload_key)
    if archive_name is not None and not exact:_error(422,"RESTORE_ARCHIVE_MODE_INVALID")
    digest=hashlib.sha256()
    # Multipart encoders can normalize Unicode names. The explicit canonical
    # transport field, not that filename, is authoritative for exact recovery.
    current,name_error=_attempt_parse(lambda:_exact_document_name(archive_name) if exact else _document_name(file.filename))
    legacy=None
    if upload_key and not exact:legacy,_=_attempt_parse(lambda:_document_name_legacy(file.filename))
    if current is None and legacy is None:raise name_error
    name,mime=current or legacy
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
                        _error(413,"ATTACHMENT_SIZE_LIMIT")
                    digest.update(chunk)
                    tmp.write(chunk)
                tmp.flush()
                os.fsync(tmp.fileno())
            if not size:
                _error(422,"EMPTY_ATTACHMENT")
            validation_error=name_error
            if validation_error is None:
                try:_verify_document(stage,mime,exact)
                except Problem as exc:validation_error=exc
            def identity_token(candidate):
                return _intent_digest(json.dumps([if_match,*candidate,size,digest.hexdigest()],ensure_ascii=False,separators=(",",":"))) if identity and candidate is not None else None
            token=identity_token((name,mime));legacy_token=identity_token(legacy)
            with db:
                db.execute("BEGIN IMMEDIATE"); parent=_select_item(db,uid,item_id)
                if upload_key is not None:
                    db.execute("DELETE FROM item_receipt_uploads WHERE expires_at<=unixepoch()")
                    saved=db.execute("""SELECT u.attachment_id,a.name,a.mime,a.size,u.upload_digest,u.identity_token,u.identity_committed_revision
                        FROM item_receipt_uploads u LEFT JOIN item_attachments a ON a.id=u.attachment_id
                        WHERE u.item_id=? AND u.upload_key=?""",(item_id,upload_key)).fetchone()
                    if saved:
                        if saved["attachment_id"] is None:
                            _error(410,"ATTACHMENT_REMOVED")
                        same=tuple(saved)[1:5]==(name,mime,size,digest.hexdigest()) and saved["identity_token"]==token
                        same_legacy=legacy is not None and tuple(saved)[1:5]==(*legacy,size,digest.hexdigest()) and saved["identity_token"]==legacy_token
                        if not (same or same_legacy):_error(409,"UPLOAD_INTENT_CONFLICT")
                        if identity:return _identity_result(item_id,saved["attachment_id"],saved["identity_committed_revision"],True)
                        return _creation_result(db,uid,item_id,compact,True,_with_relationships(include),_with_actions(include))
                if validation_error:raise validation_error
                if identity and if_match!='"'+parent["updated_at"]+'"':
                    _error(412,"RESTORE_REVISION_CONFLICT")
                if db.execute("SELECT count(*) FROM item_attachments WHERE item_id=?",(item_id,)).fetchone()[0]>=MAX_DOCUMENTS:
                    _error(409,"ITEM_ATTACHMENT_CAPACITY")
                current=db.execute("""SELECT COALESCE(sum(a.size),0) FROM item_attachments a
                     JOIN items i ON a.item_id=i.id WHERE i.owner_id=?""",(uid,)).fetchone()[0]
                if current+size>MAX_ACCOUNT_BYTES:
                    _error(409,"ATTACHMENT_STORAGE_LIMIT")
                aid=_new_id(); final=root/(aid+".bin")
                os.replace(stage,final); stage=None
                db.execute("""INSERT INTO item_attachments(id,item_id,name,mime,size,created_at,content_sha256)
                           VALUES(?,?,?,?,?,?,?)""",(aid,item_id,name,mime,size,_now(),digest.hexdigest()))
                _touch(db,item_id)
                revision=_select_item(db,uid,item_id)["updated_at"] if identity else None
                if upload_key is not None:
                    db.execute("""INSERT INTO item_receipt_uploads(item_id,upload_key,attachment_id,upload_digest,identity_token,identity_committed_revision)
                               VALUES(?,?,?,?,?,?)""",(item_id,upload_key,aid,digest.hexdigest(),token,revision))
                result=_identity_result(item_id,aid,revision,False) if identity else _creation_result(db,uid,item_id,compact,relationships=_with_relationships(include),actions=_with_actions(include))
            committed=True
        finally:
            if stage:
                stage.unlink(missing_ok=True)
            if final and not committed:
                final.unlink(missing_ok=True)
    return result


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
def remove_attachment(item_id:str,attachment_id:str,user=Depends(require_user),if_match:str|None=Header(None),include:str|None=None):
    _require_id(attachment_id,"ATTACHMENT_NOT_FOUND_RECORD")
    with closing(connection()) as db:
        with db:
            db.execute("BEGIN IMMEDIATE"); parent=_select_item(db,user["id"],item_id)
            if not db.execute("SELECT 1 FROM item_attachments WHERE id=? AND item_id=?",(attachment_id,item_id)).fetchone():
                _error(404,"ATTACHMENT_NOT_FOUND")
            if if_match is not None and if_match!='"'+parent["updated_at"]+'"':
                _error(412,"ATTACHMENT_DELETE_REVISION_CONFLICT")
            if db.execute("DELETE FROM item_attachments WHERE id=? AND item_id=?",(attachment_id,item_id)).rowcount!=1:
                _error(404,"ATTACHMENT_NOT_FOUND")
            _touch(db,item_id)
            item=_detail(db,user["id"],item_id,_with_relationships(include),_with_actions(include))
    try_drain_deleted_attachments([attachment_id])
    return {"item":item}
