"""Private, one-time follow-up actions attached to an item and its service history."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
import re
import unicodedata

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from . import items
from .auth import require_user
from .db import connection
from .i18n import Problem
from .portable_values import canonical_text

router=APIRouter(prefix="/api/items")
MAX_ACTIONS=500
MAX_ACCOUNT_ACTIONS=5000
FIELDS=("id","title","due_on","status","source_event_id","completion_event_id","completed_on","cancelled_on")
PROJECT=",".join(FIELDS)
SUMMARY_SQL=""", (SELECT count(*) FROM item_actions a WHERE a.item_id=i.id) AS action_count,
    (SELECT count(*) FROM item_actions a WHERE a.item_id=i.id AND a.status='open') AS open_action_count,
    (SELECT min(a.due_on) FROM item_actions a WHERE a.item_id=i.id AND a.status='open') AS next_action_due"""
QUERY_FROM=""" FROM items i CROSS JOIN item_actions a INDEXED BY item_actions_by_item ON a.item_id=i.id
    WHERE i.owner_id=? AND i.archived_at IS NULL AND a.status='open'"""

# The private SQLite and edge deployments use equivalent additive constraints.
SCHEMA=r'''
CREATE TABLE IF NOT EXISTS item_actions(
    id TEXT PRIMARY KEY,
    item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    title TEXT NOT NULL,due_on TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN('open','completed','cancelled')),
    source_event_id TEXT REFERENCES item_events(id) ON DELETE SET NULL,
    completion_event_id TEXT REFERENCES item_events(id) ON DELETE SET NULL,
    completed_on TEXT,cancelled_on TEXT,created_at TEXT NOT NULL,
    CHECK((status='open' AND completed_on IS NULL AND cancelled_on IS NULL AND completion_event_id IS NULL)
       OR (status='completed' AND completed_on IS NOT NULL AND cancelled_on IS NULL)
       OR (status='cancelled' AND completed_on IS NULL AND cancelled_on IS NOT NULL AND completion_event_id IS NULL))
);
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS item_actions_by_item ON item_actions(item_id,status,due_on,id);
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS item_actions_source ON item_actions(source_event_id) WHERE source_event_id IS NOT NULL;
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS item_actions_completion ON item_actions(completion_event_id) WHERE completion_event_id IS NOT NULL;
--> statement-breakpoint
CREATE TRIGGER IF NOT EXISTS item_actions_event_parent_insert BEFORE INSERT ON item_actions
WHEN (NEW.source_event_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM item_events WHERE id=NEW.source_event_id AND item_id=NEW.item_id))
 OR (NEW.completion_event_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM item_events WHERE id=NEW.completion_event_id AND item_id=NEW.item_id))
BEGIN SELECT RAISE(ABORT,'Action history must belong to item'); END;
--> statement-breakpoint
CREATE TRIGGER IF NOT EXISTS item_actions_event_parent_update BEFORE UPDATE OF item_id,source_event_id,completion_event_id ON item_actions
WHEN NEW.item_id<>OLD.item_id
 OR (NEW.source_event_id IS NOT OLD.source_event_id AND NEW.source_event_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM item_events WHERE id=NEW.source_event_id AND item_id=NEW.item_id))
 OR (NEW.completion_event_id IS NOT OLD.completion_event_id AND NEW.completion_event_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM item_events WHERE id=NEW.completion_event_id AND item_id=NEW.item_id))
BEGIN SELECT RAISE(ABORT,'Action history must belong to item'); END;
--> statement-breakpoint
CREATE TRIGGER IF NOT EXISTS item_actions_event_parent_fixed BEFORE UPDATE OF item_id ON item_events
WHEN NEW.item_id<>OLD.item_id AND EXISTS(SELECT 1 FROM item_actions WHERE source_event_id=OLD.id OR completion_event_id=OLD.id)
BEGIN SELECT RAISE(ABORT,'Action history must belong to item'); END;
--> statement-breakpoint
CREATE TABLE IF NOT EXISTS item_action_receipts(
    item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    request_key TEXT NOT NULL,
    operation TEXT NOT NULL CHECK(operation IN('create','complete','cancel','reopen')),
    action_id TEXT,digest TEXT NOT NULL,attempt TEXT NOT NULL,
    identity INTEGER NOT NULL DEFAULT 0 CHECK(identity IN(0,1)),
    committed_revision TEXT,expires_at INTEGER,result_event_id TEXT,
    PRIMARY KEY(item_id,request_key),
    CHECK((action_id IS NOT NULL AND digest<>'') OR (action_id IS NULL AND digest='' AND committed_revision IS NULL AND result_event_id IS NULL AND expires_at IS NOT NULL)),
    CHECK((identity=1 AND operation='create' AND expires_at IS NULL) OR (identity=0 AND expires_at IS NOT NULL))
) WITHOUT ROWID;
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS item_action_receipts_expiry ON item_action_receipts(item_id,expires_at) WHERE expires_at IS NOT NULL;
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS item_action_receipts_action ON item_action_receipts(item_id,action_id);
--> statement-breakpoint
CREATE UNIQUE INDEX IF NOT EXISTS item_action_receipts_identity ON item_action_receipts(item_id,action_id) WHERE identity=1;
--> statement-breakpoint
CREATE TRIGGER IF NOT EXISTS item_action_receipts_removed AFTER DELETE ON item_actions
BEGIN
    UPDATE item_action_receipts SET action_id=NULL,digest='',identity=0,committed_revision=NULL,result_event_id=NULL,expires_at=unixepoch()+172800
        WHERE item_id=OLD.item_id AND action_id=OLD.id;
END;
'''


def init(db):
    # The caller holds the schema-upgrade transaction. Do not use executescript,
    # which would commit an already-open SQLite transaction.
    for statement in SCHEMA.split("--> statement-breakpoint"):
        if statement.strip():db.execute(statement)


def details(db,item_id):
    return [dict(r) for r in db.execute(f"SELECT {PROJECT} FROM item_actions WHERE item_id=? ORDER BY due_on,id",(item_id,))]


def _fail(status,key,**values):return items._error(status,key,**values)


def _action_text(value,field,limit,required=False,multiline=False):
    if value is None:value=""
    if not isinstance(value,str):_fail(422,"TEXT_TYPE_INVALID",field=field)
    value=canonical_text(value)
    if required and not value:_fail(422,"TEXT_REQUIRED",field=field)
    if len(value)>limit or any(unicodedata.category(ch) in ("Cc","Cs") and ch not in "\t\n" for ch in value):
        _fail(422,"TEXT_TOO_LONG_OR_INVALID",field=field)
    if not multiline and any(ch in value for ch in "\t\n\u2028\u2029"):
        _fail(422,"TEXT_ONE_LINE",field=field)
    return value


def _civil(value,optional=False):
    if value is None and optional:return None
    if not isinstance(value,str) or not value:_fail(422,"ACTION_DATE_INVALID")
    # Preserve the established Gregorian civil-date range without timezone shifts.
    try:result=items._date(value)
    except Problem:_fail(422,"ACTION_DATE_INVALID")
    if result is None:_fail(422,"ACTION_DATE_INVALID")
    return result


def _event_id(value):
    if value is not None and (not isinstance(value,str) or not items._ID.fullmatch(value)):_fail(422,"ACTION_LINK_INVALID")
    return value


def _resolved(value):
    if value>(datetime.now(timezone.utc)+timedelta(hours=14)).date().isoformat():
        _fail(422,"ACTION_RESOLVED_DATE_FUTURE")


class ActionInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    title:str
    due_on:str
    source_event_id:str|None=None
    status:str="open"
    completion_event_id:str|None=None
    completed_on:str|None=None
    cancelled_on:str|None=None

    @field_validator("title",mode="before")
    @classmethod
    def title_value(cls,v):return _action_text(v,"title",160,True)

    @field_validator("due_on",mode="before")
    @classmethod
    def due_value(cls,v):return _civil(v)

    @field_validator("completed_on","cancelled_on",mode="before")
    @classmethod
    def closed_date(cls,v):return _civil(v,True)

    @field_validator("source_event_id","completion_event_id",mode="before")
    @classmethod
    def event_ref(cls,v):return _event_id(v)

    @field_validator("status",mode="before")
    @classmethod
    def state(cls,v):
        if v not in ("open","completed","cancelled"):_fail(422,"ACTION_STATE_INVALID")
        return v


class ActionChanges(BaseModel):
    model_config=ConfigDict(extra="forbid")
    title:str|None=None
    due_on:str|None=None
    source_event_id:str|None=None

    @field_validator("title",mode="before")
    @classmethod
    def title_value(cls,v):return _action_text(v,"title",160,True)

    @field_validator("due_on",mode="before")
    @classmethod
    def due_value(cls,v):return _civil(v)

    @field_validator("source_event_id",mode="before")
    @classmethod
    def event_ref(cls,v):return _event_id(v)


class CompleteInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    completed_on:str
    completion_event_id:str|None=None
    result_event:items.EventFields|None=None

    @field_validator("completed_on",mode="before")
    @classmethod
    def date_value(cls,v):return _civil(v)

    @field_validator("completion_event_id",mode="before")
    @classmethod
    def event_ref(cls,v):return _event_id(v)

    @field_validator("result_event",mode="before")
    @classmethod
    def event_value(cls,v):
        if v is None:return None
        if not isinstance(v,dict):_fail(422,"EVENT_FIELDS_INVALID")
        value=dict(v)
        if "kind" in value:value["kind"]=_action_text(value["kind"],"kind",40) or "记录"
        if "title" in value:value["title"]=_action_text(value["title"],"title",160,True)
        if "notes" in value:value["notes"]=_action_text(value["notes"],"event_notes",4000,False,True)
        try:return items.EventFields.model_validate(value)
        except ValidationError:_fail(422,"EVENT_FIELDS_INVALID")


class CancelInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    cancelled_on:str
    @field_validator("cancelled_on",mode="before")
    @classmethod
    def date_value(cls,v):return _civil(v)


class ReopenInput(BaseModel):
    model_config=ConfigDict(extra="forbid")


def _validated(model,body):
    try:return model.model_validate(body)
    except ValidationError:_fail(422,"ACTION_FIELDS_INVALID")


def _valid_state(body):
    status=body["status"];completed=body["completed_on"];cancelled=body["cancelled_on"];result=body["completion_event_id"]
    if not ((status=="open" and completed is None and cancelled is None and result is None) or
            (status=="completed" and completed is not None and cancelled is None) or
            (status=="cancelled" and completed is None and cancelled is not None and result is None)):
        _fail(422,"ACTION_STATE_INVALID")


def _version(expected,identity=False):
    if expected is None:_fail(428,"RESTORE_REVISION_REQUIRED" if identity else "ACTION_REVISION_REQUIRED")


def _matches(parent,expected,identity=False):
    if expected!='"'+parent["updated_at"]+'"':_fail(412,"RESTORE_REVISION_CONFLICT" if identity else "ACTION_REVISION_CONFLICT")


def _key(key):
    if key is None:_fail(422,"ACTION_KEY_REQUIRED")
    if not items._ID.fullmatch(key):_fail(422,"ACTION_KEY_INVALID")


def _action(db,iid,aid):
    items._require_id(aid,"ACTION_NOT_FOUND")
    row=db.execute(f"SELECT {PROJECT} FROM item_actions WHERE item_id=? AND id=?",(iid,aid)).fetchone()
    if row is None:_fail(404,"ACTION_NOT_FOUND")
    return row


def _link(db,iid,*ids):
    for eid in ids:
        if eid is not None and not db.execute("SELECT 1 FROM item_events WHERE id=? AND item_id=?",(eid,iid)).fetchone():
            _fail(422,"ACTION_LINK_INVALID")


def _digest(op,iid,aid,expected,body,identity):
    return hashlib.sha256(json.dumps([op,iid,aid,expected,body,identity],ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def _response(db,uid,iid,include,replayed=None):
    item=items._detail(db,uid,iid,items._with_relationships(include),True)
    return {"item":item,**({"replayed":replayed} if replayed is not None else {})}


def _prior(db,uid,iid,key,digest,identity,include):
    db.execute("DELETE FROM item_action_receipts WHERE item_id=? AND expires_at<=unixepoch()",(iid,))
    saved=db.execute("SELECT action_id,digest,committed_revision,result_event_id FROM item_action_receipts WHERE item_id=? AND request_key=?",(iid,key)).fetchone()
    if saved is None:return None
    if not saved["digest"] or not db.execute("SELECT 1 FROM item_actions WHERE item_id=? AND id=?",(iid,saved["action_id"])).fetchone():
        _fail(410,"ACTION_REMOVED_INTENT")
    if saved["digest"]!=digest:_fail(409,"ACTION_INTENT_CONFLICT")
    if identity:return items._identity_result(iid,saved["action_id"],saved["committed_revision"],True)
    if not saved["committed_revision"]:_fail(409,"RESTORE_IDENTITY_UNAVAILABLE")
    return {**_response(db,uid,iid,include,True),"action_id":saved["action_id"],"committed_revision":saved["committed_revision"],"result_event_id":saved["result_event_id"]}


def _ack(db,uid,iid,aid,op,key,digest,identity,include,result_event_id=None):
    items._touch(db,iid)
    revision=items._select_item(db,uid,iid)["updated_at"]
    db.execute("""INSERT INTO item_action_receipts(item_id,request_key,operation,action_id,digest,attempt,identity,committed_revision,expires_at,result_event_id)
        VALUES(?,?,?,?,?,?,?,?,CASE WHEN ?=1 THEN NULL ELSE unixepoch()+172800 END,?)""",
        (iid,key,op,aid,digest,items._new_id(),int(identity),revision,int(identity),result_event_id))
    if identity:return items._identity_result(iid,aid,revision,False)
    return {**_response(db,uid,iid,include,False),"action_id":aid,"committed_revision":revision,"result_event_id":result_event_id}


@router.get("/next-actions")
def next_actions(today:str|None=None,window:str="all",offset:str="0",limit:str="50",user=Depends(require_user)):
    # Require the user's civil day, never the server timezone.
    today=_civil(today)
    if window not in ("all","overdue","today","upcoming") or not re.fullmatch(r"[0-9]{1,5}",offset) or not re.fullmatch(r"[0-9]{1,2}",limit):
        _fail(422,"ACTION_QUERY_INVALID")
    offset,limit=int(offset),int(limit)
    if not 0<=offset<=MAX_ACCOUNT_ACTIONS or not 1<=limit<=50:_fail(422,"ACTION_QUERY_INVALID")
    with closing(connection()) as db,db:
        db.execute("BEGIN");uid=user["id"]
        counts=dict(db.execute("""SELECT count(*) AS total,coalesce(sum(a.due_on<?),0) AS overdue,
            coalesce(sum(a.due_on=?),0) AS today,coalesce(sum(a.due_on>?),0) AS upcoming"""+QUERY_FROM,(today,today,today,uid)).fetchone())
        total=counts.pop("total");total=total if window=="all" else counts[window]
        condition={"all":"","overdue":" AND a.due_on<?","today":" AND a.due_on=?","upcoming":" AND a.due_on>?"}[window]
        rows=db.execute("SELECT a.id,a.title,a.due_on,i.id AS item_id,i.name AS item_name,i.updated_at"+QUERY_FROM+condition+" ORDER BY a.due_on,a.id LIMIT ? OFFSET ?",
            (uid,*([] if window=="all" else [today]),limit,offset)).fetchall()
        return {"actions":[{"id":r["id"],"title":r["title"],"due_on":r["due_on"],"item":{"id":r["item_id"],"name":r["item_name"],"updated_at":r["updated_at"]}} for r in rows],"total":total,"counts":counts,"next_offset":offset+len(rows) if rows and offset+len(rows)<total else None}


@router.post("/{iid}/actions",status_code=201)
def create(iid:str,body:dict,user=Depends(require_user),if_match:str|None=Header(None),
           key:str|None=Header(None,alias="Idempotency-Key"),mode:str|None=Header(None,alias="X-Foliorill-Response"),include:str|None=None):
    uid=user["id"];identity=mode=="identity";_key(key);_version(if_match,identity);body=_validated(ActionInput,body)
    ordinary={"title","due_on","source_event_id"};fields=set(FIELDS)-{"id"}
    if (identity and body.model_fields_set!=fields) or (not identity and not body.model_fields_set<=ordinary):_fail(422,"ACTION_FIELDS_INVALID")
    value=body.model_dump();_valid_state(value);digest=_digest("create",iid,None,if_match,value,identity)
    with closing(connection()) as db,db:
        db.execute("BEGIN IMMEDIATE");parent=items._select_item(db,uid,iid)
        previous=_prior(db,uid,iid,key,digest,identity,include)
        if previous is not None:return previous
        _matches(parent,if_match,identity);_link(db,iid,value["source_event_id"],value["completion_event_id"])
        if db.execute("SELECT count(*) FROM item_actions WHERE item_id=?",(iid,)).fetchone()[0]>=MAX_ACTIONS:_fail(409,"ACTION_CAPACITY",limit=MAX_ACTIONS)
        if db.execute("SELECT count(*) FROM items i CROSS JOIN item_actions a INDEXED BY item_actions_by_item ON a.item_id=i.id WHERE i.owner_id=?",(uid,)).fetchone()[0]>=MAX_ACCOUNT_ACTIONS:
            _fail(409,"ACCOUNT_ACTION_CAPACITY",limit=MAX_ACCOUNT_ACTIONS)
        aid=items._new_id();db.execute("INSERT INTO item_actions(id,item_id,title,due_on,status,source_event_id,completion_event_id,completed_on,cancelled_on,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (aid,iid,*(value[k] for k in FIELDS[1:]),items._now()))
        return _ack(db,uid,iid,aid,"create",key,digest,identity,include)


@router.patch("/{iid}/actions/{aid}")
def edit(iid:str,aid:str,body:dict,user=Depends(require_user),if_match:str|None=Header(None),include:str|None=None):
    uid=user["id"];_version(if_match);changes=_validated(ActionChanges,body).model_dump(exclude_unset=True)
    with closing(connection()) as db,db:
        db.execute("BEGIN IMMEDIATE");parent=items._select_item(db,uid,iid);row=_action(db,iid,aid)
        _matches(parent,if_match)
        if row["status"]!="open":_fail(409,"ACTION_TRANSITION_INVALID")
        if "source_event_id" in changes:_link(db,iid,changes["source_event_id"])
        changes={k:v for k,v in changes.items() if row[k]!=v}
        if changes:
            db.execute("UPDATE item_actions SET "+",".join(k+"=?" for k in changes)+" WHERE id=? AND item_id=?",(*changes.values(),aid,iid));items._touch(db,iid)
        return _response(db,uid,iid,include)


def _transition(op,iid,aid,body,uid,expected,key,include):
    _key(key);_version(expected);items._require_id(aid,"ACTION_NOT_FOUND")
    value=body.model_dump();digest=_digest(op,iid,aid,expected,value,False)
    with closing(connection()) as db,db:
        db.execute("BEGIN IMMEDIATE");parent=items._select_item(db,uid,iid)
        previous=_prior(db,uid,iid,key,digest,False,include)
        if previous is not None:return previous
        row=_action(db,iid,aid);_matches(parent,expected)
        if (op=="reopen" and row["status"]=="open") or (op!="reopen" and row["status"]!="open"):_fail(409,"ACTION_TRANSITION_INVALID")
        if op=="complete":
            _resolved(body.completed_on);result=body.completion_event_id;event=body.result_event
            if result is not None and event is not None:_fail(422,"ACTION_RESULT_INVALID")
            _link(db,iid,result)
            if event is not None:
                items._link_existing(db,iid,event.attachment_ids)
                if db.execute("SELECT count(*) FROM item_events WHERE item_id=?",(iid,)).fetchone()[0]>=items.MAX_EVENTS:_fail(409,"ITEM_EVENT_CAPACITY",limit=items.MAX_EVENTS)
                if db.execute("SELECT count(*) FROM item_events e JOIN items i ON e.item_id=i.id WHERE i.owner_id=?",(uid,)).fetchone()[0]>=items.MAX_ACCOUNT_EVENTS:_fail(409,"ACCOUNT_EVENT_CAPACITY",limit=items.MAX_ACCOUNT_EVENTS)
                result=items._new_id();db.execute("INSERT INTO item_events(id,item_id,kind,title,date,notes,created_at) VALUES(?,?,?,?,?,?,?)",
                    (result,iid,event.kind or "记录",event.title,event.date,event.notes,items._now()));items._replace_links(db,iid,result,event.attachment_ids)
            status="completed";completed=body.completed_on;cancelled=None
        elif op=="cancel":
            _resolved(body.cancelled_on);status="cancelled";completed=None;cancelled=body.cancelled_on;result=None
        else:status="open";completed=cancelled=result=None
        db.execute("UPDATE item_actions SET status=?,completed_on=?,cancelled_on=?,completion_event_id=? WHERE id=? AND item_id=?",(status,completed,cancelled,result,aid,iid))
        return _ack(db,uid,iid,aid,op,key,digest,False,include,result)


@router.post("/{iid}/actions/{aid}/complete")
def complete(iid:str,aid:str,body:dict,user=Depends(require_user),if_match:str|None=Header(None),key:str|None=Header(None,alias="Idempotency-Key"),include:str|None=None):
    return _transition("complete",iid,aid,_validated(CompleteInput,body),user["id"],if_match,key,include)


@router.post("/{iid}/actions/{aid}/cancel")
def cancel(iid:str,aid:str,body:dict,user=Depends(require_user),if_match:str|None=Header(None),key:str|None=Header(None,alias="Idempotency-Key"),include:str|None=None):
    return _transition("cancel",iid,aid,_validated(CancelInput,body),user["id"],if_match,key,include)


@router.post("/{iid}/actions/{aid}/reopen")
def reopen(iid:str,aid:str,body:dict,user=Depends(require_user),if_match:str|None=Header(None),key:str|None=Header(None,alias="Idempotency-Key"),include:str|None=None):
    return _transition("reopen",iid,aid,_validated(ReopenInput,body),user["id"],if_match,key,include)


@router.delete("/{iid}/actions/{aid}")
def remove(iid:str,aid:str,user=Depends(require_user),if_match:str|None=Header(None),include:str|None=None):
    uid=user["id"];_version(if_match)
    with closing(connection()) as db,db:
        db.execute("BEGIN IMMEDIATE");parent=items._select_item(db,uid,iid);_action(db,iid,aid);_matches(parent,if_match)
        db.execute("DELETE FROM item_actions WHERE item_id=? AND id=?",(iid,aid));items._touch(db,iid)
        return _response(db,uid,iid,include)
