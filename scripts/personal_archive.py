#!/usr/bin/env python3
"""Export, inspect and restore the contents of a single Foliorill account."""
from __future__ import annotations

import argparse
import base64
from collections import Counter
from contextlib import contextmanager, closing
import datetime as dt
import getpass
import hashlib
import http.cookiejar
import ipaddress
import io
import json
import os
from pathlib import Path
import re
import secrets
import stat
import struct
import sys
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile

# Standalone command-line invocation uses the same portable-value rules as
# the server, without importing the application runtime or accessing data.
if __package__ in (None,""):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.portable_values import historical_text,exact_text_required,canonical_text_valid,historical_filename,exact_filename_required,original_envelope

LEGACY_FORMAT = "foliorill.personal/1"
PREVIOUS_FORMAT = "foliorill.personal/2"
LINKED_FORMAT = "foliorill.personal/3"
FORMAT = "foliorill.personal/4"
LEGACY_STATE_FORMAT = "foliorill.personal-restore/1"
STATE_FORMAT = "foliorill.personal-restore/2"
IDENTITY_STATE_FORMAT = "foliorill.personal-restore/3"
ACTION_STATE_FORMAT = "foliorill.personal-restore/4"
MiB = 1024 * 1024
MAX_ITEMS, MAX_EVENTS, MAX_FILES, MAX_ACCOUNT_EVENTS = 1000, 500, 12, 5000
MAX_ACTIONS, MAX_ACCOUNT_ACTIONS = 500, 5000
MAX_FILE_BYTES, MAX_ACCOUNT_BYTES, MAX_RECORD_BYTES = 12 * MiB, 128 * MiB, 12 * MiB
MAX_MANIFEST_BYTES = 2 * MiB
# Per-record bounds also apply to the full archive, including large account histories.
MAX_ARCHIVE_BYTES = MAX_MANIFEST_BYTES + MAX_ITEMS * 64 * 1024 + MAX_ACCOUNT_EVENTS * 20 * 1024 + MAX_ACCOUNT_BYTES
MAX_ACTION_ARCHIVE_BYTES = MAX_ARCHIVE_BYTES + MAX_ACCOUNT_ACTIONS * 1024
TEXT = {"name":160,"category":48,"brand":120,"model":160,"merchant":200,"notes":8000,"serial":180}
CURRENCIES = frozenset("""AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND
BOB BOV BRL BSD BTN BWP BYN BZD CAD CDF CHE CHF CHW CLF CLP CNY COP COU CRC CUP CVE CZK DJF
DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS
INR IQD IRR ISK JMD JOD JPY KES KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD
MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MXV MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK
PHP PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL
THB TJS TMT TND TOP TRY TTD TWD TZS UAH UGX USD USN UYI UYU UYW UZS VED VES VND VUV WST XAF
XCD XCG XDR XOF XPF YER ZAR ZMW ZWG""".split())
DATES = ("purchased_on","return_until","warranty_until")
META = (*TEXT,*DATES,"currency","price")
EVENT = ("date","kind","title","notes")
ACTION = ("title","due_on","status","completed_on","cancelled_on")
DOC_MIME = {".jpg":"image/jpeg",".jpeg":"image/jpeg",".png":"image/png",".webp":"image/webp",".pdf":"application/pdf"}
IDENT = re.compile(r"^[a-f0-9]{32}$")
SHA = re.compile(r"^[a-f0-9]{64}$")

class ArchiveError(ValueError):
    def __init__(self,message,*,status=None,code=None):
        super().__init__(message);self.status=status;self.code=code

def require(condition, message):
    if not condition: raise ArchiveError(message)

def encode(value):
    return json.dumps(value,ensure_ascii=False,separators=(",",":"),sort_keys=True,allow_nan=False).encode("utf-8")

def sha(data):
    return hashlib.sha256(data).hexdigest()

def keys(value, expected):
    return isinstance(value,dict) and set(value)==set(expected)

def ident(value):
    return isinstance(value,str) and bool(IDENT.fullmatch(value))

def digest_value(value):
    return isinstance(value,str) and bool(SHA.fullmatch(value))

# Archives retain the exact historically accepted value, never silently trim it.
bounded_text=historical_text

def meta_requires_exact(meta):
    return any(exact_text_required(meta[k],k=="notes") for k in TEXT if k in meta and isinstance(meta[k],str))

def event_requires_exact(event):
    return any(exact_text_required(event[k],k=="notes") for k in ("kind","title","notes") if k in event and isinstance(event[k],str))

def archive_name_token(name):
    # The archive name has already passed the shared historical safety rules.
    return base64.urlsafe_b64encode(name.encode("utf-8")).rstrip(b"=").decode("ascii")

def exact_options(enabled):
    return {"exact_values":True} if enabled else {}

def require_exact_destination(client,summary):
    require(not summary.get("requires_exact_legacy") or client.archive_value_preservation,
            "当前目标站点无法原样恢复此归档中的部分文字或原件，请先升级目标站点再继续。")


def valid_date(value,optional=True):
    if value is None: return optional
    if not isinstance(value,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",value): return False
    try: return 1900<=dt.date.fromisoformat(value).year<=9998
    except ValueError: return False

def valid_archive_time(value):
    if value is None: return True
    if not isinstance(value,str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z",value): return False
    try:
        return 1900<=dt.datetime.strptime(value,"%Y-%m-%dT%H:%M:%S.%fZ").year<=9998
    except ValueError:
        return False

def validate_meta(meta,format=None):
    require(keys(meta,META if format==LEGACY_FORMAT else (*META,"archived_at")) or
            (format is None and keys(meta,META)),"物品字段与归档格式不符。")
    require(valid_archive_time(meta.get("archived_at")),"物品归档时间格式无效。")
    for k,limit in TEXT.items():
        require(bounded_text(meta[k],limit,k=="notes",k=="name"),"物品文字格式或长度无效。")
    require(all(valid_date(meta[k]) for k in DATES),"物品日期无效。")
    require(not meta["purchased_on"] or all(x is None or x>=meta["purchased_on"] for x in (meta["return_until"],meta["warranty_until"])),"截止日早于购买日。")
    require(isinstance(meta["currency"],str) and meta["currency"] in CURRENCIES,"币种格式无效。")
    require(meta["price"] is None or isinstance(meta["price"],str) and bool(re.fullmatch(r"(?:0|[1-9][0-9]{0,11})(\.[0-9]{1,4})?",meta["price"])),"金额格式无效。")

def event_ref(index):return f"e{index:04d}"
def doc_ref(index):return f"d{index:02d}"
def action_ref(index):return f"a{index:04d}"
def has_links(format):return format in (LINKED_FORMAT,FORMAT)
def has_actions(format):return format==FORMAT
def action_state(state):return state["format"]==ACTION_STATE_FORMAT

# Follow-ups use the same stable normalization contract in both deployments.
def valid_action_title(value):
    return canonical_text_valid(value,160,False,True)

def valid_action_fields(action):
    return valid_action_title(action["title"]) and valid_date(action["due_on"],False) and (
        action["status"]=="open" and action["completed_on"] is None and action["cancelled_on"] is None or
        action["status"]=="completed" and valid_date(action["completed_on"],False) and action["cancelled_on"] is None or
        action["status"]=="cancelled" and action["completed_on"] is None and valid_date(action["cancelled_on"],False))

def valid_action_links(action,events,source,completion):
    return (action[source] is None or isinstance(action[source],str) and action[source] in events) and (
        action[completion] is None or action["status"]=="completed" and isinstance(action[completion],str) and action[completion] in events)

def validate_action(action,index,events):
    require(keys(action,(*ACTION,"ref","source_event_ref","completion_event_ref")) and action["ref"]==action_ref(index)
            and valid_action_fields(action) and valid_action_links(action,events,"source_event_ref","completion_event_ref"),
            "归档中的后续事项或历史记录关联无效。")


def valid_revision(value):
    if not isinstance(value,str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)",value):
        return False
    try:dt.datetime.fromisoformat(value.replace("Z","+00:00"));return True
    except ValueError:return False

def unique_ids(values):
    return isinstance(values,list) and all(ident(value) for value in values) and len(set(values))==len(values)

def validate_event(event,format=None,index=0,docs=()):
    fields=(*EVENT,"ref","attachment_refs") if has_links(format) else EVENT
    require(keys(event,fields) and valid_date(event["date"],False),"售后记录日期或字段无效。")
    if has_links(format):
        refs=event["attachment_refs"]
        require(event["ref"]==event_ref(index) and isinstance(refs,list) and len(refs)<=MAX_FILES and
                all(isinstance(ref,str) and ref in docs for ref in refs) and len(set(refs))==len(refs),"归档中的记录与凭证关联无效。")
    for k,limit in (("kind",40),("title",160),("notes",4000)):
        require(bounded_text(event[k],limit,k=="notes",k in ("kind","title")),"售后记录内容无效。")

def doc_info(info,index,iid,format=None):
    fields=("name","mime","size","sha256","entry")
    require(keys(info,(*fields,"ref") if has_links(format) else fields),"凭证记录无效。")
    if has_links(format):require(info["ref"]==doc_ref(index),"归档中的凭证标识无效。")
    name=info["name"]
    require(historical_filename(name),"凭证名称无效。")
    require(Path(name).suffix==Path(name).suffix.lower() and
            not re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])",Path(name).stem),"凭证名称不符合归档格式。")
    require(DOC_MIME.get(Path(name).suffix.lower())==info["mime"],"凭证扩展名或格式无效。")
    require(type(info["size"]) is int and 0<info["size"]<=MAX_FILE_BYTES and digest_value(info["sha256"]),"凭证大小或校验值无效。")
    require(info["entry"]==f"documents/{iid}/{index:02d}.bin","凭证路径无效。")

def context_name(value):
    if not isinstance(value,str) or not value:return "未命名资料"
    return "".join("�" if unicodedata.category(c) in ("Cc","Cs","Cf") else c for c in value[:200])

def contextual_doc(info,index,iid,format,item_name):
    try:doc_info(info,index,iid,format)
    except ArchiveError as error:
        filename=info.get("name") if isinstance(info,dict) else None
        raise ArchiveError(f"「{context_name(item_name)}」的原件「{context_name(filename)}」：{error}") from None

def validate_original(data,mime,item_name,file_name):
    """Validate the shared complete-image envelope; retain every original byte."""
    end=original_envelope(data,mime)
    require(type(end) is int and 0<end<=len(data),
            f"「{context_name(item_name)}」的原件「{context_name(file_name)}」无法通过文件格式完整性核对。可单独下载原件，或通过整站备份保留原始字节。")
    return end<len(data) or exact_filename_required(file_name)

def validate_record(record,iid,format=None):
    require(keys(record,("id","item","events","attachments",*(("actions",) if has_actions(format) else ()))) and record["id"]==iid,"归档物品记录无效。")
    try:validate_meta(record["item"],format)
    except ArchiveError as error:
        meta=record["item"]
        name=meta.get("name") if isinstance(meta,dict) else None
        raise ArchiveError(f"物品「{context_name(name)}」：{error}") from None
    events=record["events"]; docs=record["attachments"]
    require(isinstance(events,list) and len(events)<=MAX_EVENTS and isinstance(docs,list) and len(docs)<=MAX_FILES,"物品记录数超出范围。")
    for index,doc in enumerate(docs,1):contextual_doc(doc,index,iid,format,record["item"]["name"])
    refs={d["ref"] for d in docs} if has_links(format) else ()
    for index,event in enumerate(events,1):
        try:validate_event(event,format,index,refs)
        except ArchiveError as error:
            name=event.get("title") if isinstance(event,dict) else None
            raise ArchiveError(f"「{context_name(record['item']['name'])}」的历史记录「{context_name(name)}」：{error}") from None
    if has_actions(format):
        actions=record["actions"]
        require(isinstance(actions,list) and len(actions)<=MAX_ACTIONS,"归档中的后续事项数量无效。")
        event_refs={e["ref"] for e in events}
        for index,action in enumerate(actions,1):validate_action(action,index,event_refs)
    return record

def site_origin(base):
    u=urllib.parse.urlsplit(base)
    require(u.scheme in ("http","https") and u.hostname and u.username is None and u.password is None and
            not u.query and not u.fragment and u.path in ("","/") and not any(x.isspace() for x in base),
            "请输入完整 HTTPS 站点地址，或本机 HTTP 地址，不含路径或凭据。")
    try: port=u.port
    except ValueError as exc: raise ArchiveError("站点端口无效。") from exc
    if u.scheme=="http":
        try: local=ipaddress.ip_address(u.hostname).is_loopback
        except ValueError: local=u.hostname=="localhost"
        require(local,"远程站点必须使用 HTTPS。")
    require("\\" not in u.netloc and "%" not in u.hostname,"站点主机无效。")
    host=u.hostname.encode("idna").decode().lower()
    host="["+host+"]" if ":" in host else host
    return u.scheme+"://"+host+(f":{port}" if port and port!=(443 if u.scheme=="https" else 80) else "")

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

class Client:
    """Small private API client; cookies remain only in process memory."""
    def __init__(self,base):
        self.origin=site_origin(base)
        jar=http.cookiejar.CookieJar()
        self.opener=urllib.request.build_opener(_NoRedirect(),urllib.request.HTTPCookieProcessor(jar))
        self.user_id=None
        self.archive_supported=False
        self.restore_empty_supported=False
        self.compact_restore_receipts=False
        self.event_attachment_links=False
        self.restore_identity_receipts=False
        self.relationship_capabilities_present=False
        self.item_actions=False
        self.restore_action_identities=False
        self.action_capabilities_present=False
        self.archive_value_preservation=False
    def request(self,method,path,value=None,*,expected=(200,),binary=False,limit=MAX_RECORD_BYTES,multipart=None,retry_key=None,receipt=False,identity=False,if_match=None,exact_values=False):
        require(path.startswith("/api/") and not path.startswith("//") and "#" not in path,"请求路径无效。")
        heads={"Origin":self.origin,"User-Agent":"Foliorill personal archive/4","Accept":"*/*","X-Foliorill-Locale":"zh-CN"}
        if self.user_id is not None:heads["X-Foliorill-Account-ID"]=self.user_id
        if retry_key is not None:
            require(ident(retry_key),"保存标记无效。")
            heads["Idempotency-Key"]=retry_key
        if identity:heads["X-Foliorill-Response"]="identity"
        elif receipt:heads["X-Foliorill-Response"]="receipt"
        if if_match is not None:heads["If-Match"]=if_match
        if exact_values:heads["X-Foliorill-Archive-Values"]="exact"
        payload=None
        if multipart is not None:
            name,mime,data=multipart
            if exact_values:heads["X-Foliorill-Archive-Name"]=archive_name_token(name)
            boundary="foliorill-"+secrets.token_hex(18)
            payload=(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: {mime}\r\n\r\n'.encode()+data+f"\r\n--{boundary}--\r\n".encode())
            heads["Content-Type"]="multipart/form-data; boundary="+boundary
        elif value is not None:
            payload=encode(value);heads["Content-Type"]="application/json"
        req=urllib.request.Request(self.origin+path,data=payload,method=method,headers=heads)
        try:
            with self.opener.open(req,timeout=90) as resp:
                require(resp.status in expected,f"服务返回 HTTP {resp.status}。")
                data=resp.read(limit+1)
                require(len(data)<=limit,"站点返回的数据超出归档支持范围。")
        except urllib.error.HTTPError as exc:
            code=None
            try:
                raw=exc.read(8193)
                value=json.loads(raw) if len(raw)<=8192 else None
                if isinstance(value,dict) and isinstance(value.get("code"),str) and len(value["code"])<=96:code=value["code"]
            except (OSError,UnicodeError,ValueError):pass
            raise ArchiveError(f"服务返回 HTTP {exc.code}；本步未得到成功确认，请核对后继续。",status=exc.code,code=code) from None
        except (OSError,urllib.error.URLError,TimeoutError) as exc:
            raise ArchiveError("未收到站点完整响应。请检查连接；恢复时使用同一份进度文件重试。") from exc
        if binary:return data
        try:return json.loads(data)
        except (UnicodeError,ValueError):raise ArchiveError("站点响应格式无效。") from None
    def login(self,email,password):
        out=self.request("POST","/api/auth/login",{"email":email,"password":password})
        self.user_id=out.get("user",{}).get("id")
        require(isinstance(self.user_id,str) and 1<=len(self.user_id)<=128,"站点未返回有效账户。")
        return self.user_id
    def logout(self):
        if self.user_id is not None:
            try:self.request("POST","/api/auth/logout",{})
            except ArchiveError:pass
            self.user_id=None
    def list_items(self,actions=False):
        response=self.request("GET","/api/items"+("?include=actions" if actions else ""))
        capabilities=response.get("capabilities")
        self.archive_supported=isinstance(capabilities,dict) and capabilities.get("archive_status") is True
        self.restore_empty_supported=isinstance(capabilities,dict) and capabilities.get("restore_empty") is True
        self.compact_restore_receipts=isinstance(capabilities,dict) and capabilities.get("compact_restore_receipts") is True
        self.event_attachment_links=isinstance(capabilities,dict) and capabilities.get("event_attachment_links") is True
        self.restore_identity_receipts=isinstance(capabilities,dict) and capabilities.get("restore_identity_receipts") is True
        self.relationship_capabilities_present=isinstance(capabilities,dict) and any(k in capabilities for k in ("event_attachment_links","restore_identity_receipts"))
        self.item_actions=isinstance(capabilities,dict) and capabilities.get("item_actions") is True
        self.restore_action_identities=isinstance(capabilities,dict) and capabilities.get("restore_action_identities") is True
        self.archive_value_preservation=isinstance(capabilities,dict) and capabilities.get("archive_value_preservation") is True
        self.action_capabilities_present=isinstance(capabilities,dict) and any(k in capabilities for k in ("item_actions","restore_action_identities"))
        rows=response.get("items")
        require(isinstance(rows,list) and len(rows)<=MAX_ITEMS and all(isinstance(x,dict) and ident(x.get("id")) for x in rows),"站点物品清单无效。")
        require(len({x["id"] for x in rows})==len(rows),"站点物品清单包含重复记录。")
        if self.archive_supported:
            require(all("archived_at" in x and valid_archive_time(x["archived_at"]) for x in rows),"站点返回的归档状态不完整。")
        if actions and self.item_actions:
            require(all(type(x.get("action_count")) is int and 0<=x["action_count"]<=MAX_ACTIONS for x in rows) and
                    sum(x["action_count"] for x in rows)<=MAX_ACCOUNT_ACTIONS,"后续事项数量无效。")
        return rows
    def detail(self,iid,relationships=False,actions=False):
        require(ident(iid),"无效物品标识。")
        out=self.request("GET","/api/items/"+iid+("?include=relationships,actions" if actions else "?include=relationships" if relationships else "")).get("item")
        require(isinstance(out,dict) and out.get("id")==iid,"站点物品资料不完整。")
        if self.archive_supported:
            require("archived_at" in out and valid_archive_time(out["archived_at"]),"物品归档状态不完整。")
        return out
    def download(self,iid,aid):
        require(ident(iid) and ident(aid),"无效凭证标识。")
        return self.request("GET",f"/api/items/{iid}/attachments/{aid}",binary=True,limit=MAX_FILE_BYTES)
    def import_items(self,import_id,rows,require_empty=False,*,expected_ids=None,replay_only=False,exact_values=False):
        payload={"import_id":import_id,"rows":rows}
        if require_empty:payload["require_empty"]=True
        if expected_ids is not None:
            payload["expected_ids"]=expected_ids
            if replay_only:payload["replay_only"]=True
            require(len(encode(payload))<=128*1024,"恢复批次大小超出范围。")
        return self.request("POST","/api/items/import",payload,**({"exact_values":True} if exact_values else {}))
    def _confirm_receipt(self,ack,iid):
        valid=keys(ack,("accepted","item_id","updated_at","replayed")) and ack["accepted"] is True and ack["item_id"]==iid and type(ack["replayed"]) is bool
        stamp=ack.get("updated_at") if valid else None
        if isinstance(stamp,str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)",stamp):
            try:
                dt.datetime.fromisoformat(stamp.replace("Z","+00:00"));return
            except ValueError:pass
        raise ArchiveError("未收到完整保存回执，请使用原恢复进度继续。")
    def event(self,iid,value,retry_key=None,*,identity=False,if_match=None,exact_values=False):
        exact={"exact_values":True} if exact_values else {}
        if identity:
            return self.request("POST",f"/api/items/{iid}/events",value,expected=(201,),retry_key=retry_key,identity=True,if_match=if_match,limit=1024,**exact)
        compact=self.compact_restore_receipts and retry_key is not None
        ack=self.request("POST",f"/api/items/{iid}/events",value,expected=(201,),retry_key=retry_key,**({"receipt":True,"limit":1024} if compact else {}),**exact)
        if compact:self._confirm_receipt(ack,iid)
    def attachment(self,iid,meta,data,retry_key=None,*,identity=False,if_match=None,exact_values=False):
        exact={"exact_values":True} if exact_values else {}
        if identity:
            return self.request("POST",f"/api/items/{iid}/attachments",expected=(201,),multipart=(meta["name"],meta["mime"],data),retry_key=retry_key,identity=True,if_match=if_match,limit=1024,**exact)
        compact=self.compact_restore_receipts and retry_key is not None
        ack=self.request("POST",f"/api/items/{iid}/attachments",expected=(201,),multipart=(meta["name"],meta["mime"],data),retry_key=retry_key,**({"receipt":True,"limit":1024} if compact else {}),**exact)
        if compact:self._confirm_receipt(ack,iid)

    def action(self,iid,value,retry_key,*,identity=True,if_match):
        require(identity and ident(iid),"后续事项恢复标识无效。")
        return self.request("POST",f"/api/items/{iid}/actions",value,expected=(201,),retry_key=retry_key,identity=True,if_match=if_match,limit=1024)

def write_private_new(archive,writer):
    path=Path(archive).expanduser().absolute()
    require(not path.exists() and not path.is_symlink(),"请使用新的归档文件名，不覆盖已有文件。")
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix=".foliorill-",dir=path.parent)
    os.close(fd)
    try:
        writer(Path(tmp))
        # The complete local file is installed without replacing an existing path.
        os.link(tmp,path)
    finally: Path(tmp).unlink(missing_ok=True)

def list_stamp(rows,actions=False):
    return {x["id"]:(x.get("updated_at"),x.get("attachment_count"),x.get("event_count"),x.get("archived_at"),
                      *((x["action_count"],) if actions else ())) for x in rows}

def archive_format(client):
    if client.action_capabilities_present:
        require(client.item_actions and client.restore_action_identities and client.event_attachment_links and
                client.restore_identity_receipts and client.restore_empty_supported,"当前站点的后续事项归档支持不完整，请升级后再备份。")
        return FORMAT
    if not client.relationship_capabilities_present and not client.event_attachment_links and not client.restore_identity_receipts:return PREVIOUS_FORMAT
    require(client.event_attachment_links and client.restore_identity_receipts and client.restore_empty_supported,
            "当前站点的关联归档支持不完整，请升级后再备份。")
    return LINKED_FORMAT

def relationship_detail(item):
    docs=item.get("attachments");events=item.get("events")
    require(isinstance(docs,list) and len(docs)<=MAX_FILES and isinstance(events,list) and len(events)<=MAX_EVENTS and
            all(isinstance(x,dict) for x in [*docs,*events]),"站点返回的记录与凭证关联无效。")
    dids=[d.get("id") for d in docs];eids=[e.get("id") for e in events]
    require(unique_ids(dids) and unique_ids(eids),"站点返回的凭证或记录标识无效。")
    allowed=set(dids)
    for event in events:
        refs=event.get("attachment_ids")
        require(unique_ids(refs) and len(refs)<=MAX_FILES and set(refs)<=allowed,"站点返回的记录与凭证关联无效。")
    return item

def action_detail(item):
    relationship_detail(item)
    events={e["id"] for e in item["events"]};actions=item.get("actions")
    require(isinstance(actions,list) and len(actions)<=MAX_ACTIONS and all(isinstance(a,dict) for a in actions)
            and unique_ids([a.get("id") for a in actions]) and
            all(keys(a,(*ACTION,"id","source_event_id","completion_event_id")) and valid_action_fields(a) and
                valid_action_links(a,events,"source_event_id","completion_event_id") for a in actions),
            "站点返回的后续事项或历史记录关联无效。")
    return item

def export_archive(client,archive):
    require(bool(client.user_id),"请先登录个人账户。")
    def writer(target):
        first=client.list_items();format=archive_format(client);actions=has_actions(format)
        if actions:
            first=client.list_items(actions=True)
            require(archive_format(client)==format,"当前站点的后续事项归档支持不完整，请升级后再备份。")
        index=[];total_files=0;total_events=0;total_bytes=0;total_links=0;total_actions=0
        with zipfile.ZipFile(target,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=3,allowZip64=True) as z:
            for x in first:
                iid=x["id"];item=client.detail(iid,relationships=True,actions=True) if actions else client.detail(iid,relationships=True) if has_links(format) else client.detail(iid)
                if actions:action_detail(item)
                elif has_links(format):relationship_detail(item)
                require(item.get("updated_at")==x.get("updated_at") and item.get("archived_at")==x.get("archived_at") and
                        (not actions or len(item["actions"])==x["action_count"]),
                        "导出期间物品发生变化。请暂停编辑后重新导出。")
                refs={d["id"]:doc_ref(n) for n,d in enumerate(item["attachments"],1)}
                events=[]
                for n,e in enumerate(item["events"],1):
                    event={k:e[k] for k in EVENT}
                    if has_links(format):
                        event.update(ref=event_ref(n),attachment_refs=sorted(refs[aid] for aid in e["attachment_ids"]))
                        total_links+=len(event["attachment_refs"])
                    events.append(event)
                record={"id":iid,"item":{**{k:item[k] for k in META},"archived_at":item.get("archived_at")},"events":events,"attachments":[]}
                if actions:
                    event_refs={e["id"]:event_ref(n) for n,e in enumerate(item["events"],1)}
                    record["actions"]=[{**{k:a[k] for k in ACTION},"ref":action_ref(n),
                        "source_event_ref":None if a["source_event_id"] is None else event_refs[a["source_event_id"]],
                        "completion_event_ref":None if a["completion_event_id"] is None else event_refs[a["completion_event_id"]]}
                        for n,a in enumerate(item["actions"],1)]
                    total_actions+=len(record["actions"])
                    require(total_actions<=MAX_ACCOUNT_ACTIONS,"后续事项总数超出账户容量。")
                for n,doc in enumerate(item["attachments"],1):
                    try:data=client.download(iid,doc["id"])
                    except ArchiveError as error:
                        raise ArchiveError(f"「{context_name(item['name'])}」的原件「{context_name(doc['name'])}」：{error}",status=error.status,code=error.code) from None
                    require(len(data)==doc["size"],f"「{context_name(item['name'])}」的原件「{context_name(doc['name'])}」大小不匹配。")
                    info={"name":doc["name"],"mime":doc["mime"],"size":len(data),"sha256":sha(data),"entry":f"documents/{iid}/{n:02d}.bin"}
                    if has_links(format):info["ref"]=doc_ref(n)
                    contextual_doc(info,n,iid,format,item["name"])
                    validate_original(data,doc["mime"],item["name"],doc["name"])
                    total_bytes+=len(data);total_files+=1
                    require(total_bytes<=MAX_ACCOUNT_BYTES,"凭证总大小超出账户容量。")
                    record["attachments"].append(info);z.writestr(info["entry"],data,compress_type=zipfile.ZIP_STORED)
                validate_record(record,iid,format);total_events+=len(record["events"])
                require(total_events<=MAX_ACCOUNT_EVENTS,"售后记录总数超出账户容量。")
                body=encode(record)
                require(len(body)<=MAX_RECORD_BYTES,"单件物品的归档资料过大。")
                name=f"records/{iid}.json";z.writestr(name,body)
                index.append({"id":iid,"entry":name,"size":len(body),"sha256":sha(body)})
            require(list_stamp(client.list_items(actions=True) if actions else client.list_items(),actions)==list_stamp(first,actions),"导出期间档案发生变化。请暂停编辑后重新导出。")
            manifest={"format":format,"created_at":dt.datetime.now(dt.timezone.utc).isoformat(),
                      "items":index,"events":total_events,"attachments":total_files,"attachment_bytes":total_bytes}
            if has_links(format):manifest["links"]=total_links
            if actions:manifest["actions"]=total_actions
            z.writestr("manifest.json",encode(manifest))
        verify_archive(target)
    write_private_new(archive,writer)
    return verify_archive(archive)

def _read(z,name,max_bytes):
    info=z.getinfo(name)
    require(not info.is_dir() and not stat.S_ISLNK(info.external_attr>>16) and 0<=info.file_size<=max_bytes,"归档文件大小或类型无效。")
    with z.open(info) as f:data=f.read(max_bytes+1)
    require(len(data)==info.file_size and len(data)<=max_bytes,"归档文件长度不符。")
    return data

def archived_original(z,doc,item_name):
    try:data=_read(z,doc["entry"],MAX_FILE_BYTES)
    except (ArchiveError,zipfile.BadZipFile,KeyError,RuntimeError,UnicodeError) as error:
        raise ArchiveError(f"「{context_name(item_name)}」的原件「{context_name(doc['name'])}」无法读取完整归档文件。") from None
    require(len(data)==doc["size"] and sha(data)==doc["sha256"],
            f"「{context_name(item_name)}」的原件「{context_name(doc['name'])}」大小或校验值不符。")
    return data,validate_original(data,doc["mime"],item_name,doc["name"])

def _parse(data):
    try:
        def pairs(items):
            out={}
            for k,v in items:
                require(k not in out,"归档 JSON 含重复字段。");out[k]=v
            return out
        return json.loads(data,object_pairs_hook=pairs)
    except (UnicodeError,ValueError,RecursionError) as e:raise ArchiveError("归档资料格式不正确。") from e

def _record(z,entry,format=None):
    body=_read(z,entry["entry"],MAX_RECORD_BYTES)
    require(len(body)==entry["size"] and sha(body)==entry["sha256"],"物品记录校验失败。")
    return validate_record(_parse(body),entry["id"],format)

def validate_v3_zip(z,infos,actions=False):
    """Require the same portable, contiguous ZIP32 layout as the browser."""
    invalid="归档 ZIP 结构或压缩格式无效。"
    fp=z.fp;fp.seek(0,os.SEEK_END);size=fp.tell()
    require(22<=size<=(MAX_ACTION_ARCHIVE_BYTES if actions else MAX_ARCHIVE_BYTES)+4*MiB,invalid)
    fp.seek(size-22);tail=fp.read(22)
    magic,disk,central_disk,count_disk,count,central_size,offset,comment=struct.unpack("<4s4H2LH",tail)
    require(magic==b"PK\x05\x06" and disk==central_disk==comment==0 and count_disk==count==len(infos) and
            central_size<=3*MiB and offset+central_size==size-22 and z.start_dir==offset and not z.comment,invalid)
    next_offset=0
    for info in sorted(infos,key=lambda x:x.header_offset):
        path=info.filename.encode("utf-8")
        limit=MAX_MANIFEST_BYTES if info.filename=="manifest.json" else MAX_RECORD_BYTES
        mode=stat.S_IFMT(info.external_attr>>16)
        require(1<=len(path)<=80 and not info.extra and not info.comment and not info.flag_bits&~0x800 and
                info.compress_type in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED) and mode in (0,stat.S_IFREG) and
                info.file_size<=limit and info.compress_size<=limit+65536 and
                (info.compress_type!=zipfile.ZIP_STORED or info.compress_size==info.file_size) and
                info.header_offset==next_offset and next_offset+30<=offset,invalid)
        fp.seek(next_offset);header=fp.read(30)
        require(len(header)==30,invalid)
        magic,version,flag,method,mtime,mdate,crc,compressed,length,name_size,extra=struct.unpack("<4s5H3L2H",header)
        start=next_offset+30+name_size
        require(magic==b"PK\x03\x04" and flag==info.flag_bits and method==info.compress_type and crc==info.CRC and
                compressed==info.compress_size and length==info.file_size and extra==0 and name_size==len(path) and
                start+compressed<=offset and fp.read(name_size)==path,invalid)
        next_offset=start+compressed
    require(next_offset==offset,invalid)

def _verify(z):
    allinfo=z.infolist()
    require(1<=len(allinfo)<=1+MAX_ITEMS*(1+MAX_FILES),"归档文件数量超出范围。")
    require(len(set(z.namelist()))==len(allinfo),"归档有重复文件路径。")
    require(sum(x.file_size for x in allinfo)<=MAX_ACTION_ARCHIVE_BYTES,"归档解压大小超出范围。")
    source=_read(z,"manifest.json",MAX_MANIFEST_BYTES);m=_parse(source)
    fields=("format","created_at","items","events","attachments","attachment_bytes")
    require(isinstance(m,dict) and m.get("format") in (LEGACY_FORMAT,PREVIOUS_FORMAT,LINKED_FORMAT,FORMAT) and keys(m,(*fields,*(("links",) if has_links(m["format"]) else ()),*(("actions",) if has_actions(m["format"]) else ()))),
            "不是受支持的物续笺个人归档。")
    require(isinstance(m["created_at"],str) and len(m["created_at"])<=80,"归档日期无效。")
    actions_format=has_actions(m["format"])
    require(actions_format or sum(x.file_size for x in allinfo)<=MAX_ARCHIVE_BYTES,"归档解压大小超出范围。")
    if has_links(m["format"]):validate_v3_zip(z,allinfo,actions_format)
    entries=m["items"];require(isinstance(entries,list) and len(entries)<=MAX_ITEMS,"归档的物品数无效。")
    names={"manifest.json"};ids=set();files=events=total=archived=links=actions=0;requires_exact=False;action_counts={"open_actions":0,"completed_actions":0,"cancelled_actions":0}
    for entry in entries:
        require(keys(entry,("id","entry","size","sha256")) and ident(entry["id"]) and entry["id"] not in ids and
                entry["entry"]==f'records/{entry["id"]}.json' and type(entry["size"]) is int and 0<entry["size"]<=MAX_RECORD_BYTES and
                digest_value(entry["sha256"]),"清单中的物品路径或校验信息无效。")
        ids.add(entry["id"]);names.add(entry["entry"]);r=_record(z,entry,m["format"]);events+=len(r["events"]);archived+=r["item"].get("archived_at") is not None
        require(events<=MAX_ACCOUNT_EVENTS,"归档售后记录总数超出账户容量。")
        if meta_requires_exact(r["item"]) or any(event_requires_exact(e) for e in r["events"]):requires_exact=True
        if has_links(m["format"]):links+=sum(len(e["attachment_refs"]) for e in r["events"])
        if actions_format:
            if any(exact_text_required(a["title"]) for a in r["actions"]):requires_exact=True
            actions+=len(r["actions"])
            require(actions<=MAX_ACCOUNT_ACTIONS,"归档后续事项总数超出账户容量。")
            for a in r["actions"]:action_counts[a["status"]+"_actions"]+=1
        for doc in r["attachments"]:
            require(doc["entry"] not in names,"归档有重复凭证路径。")
            names.add(doc["entry"]);files+=1;total+=doc["size"]
            require(total<=MAX_ACCOUNT_BYTES,"归档凭证总大小超出账户容量。")
            _,needs_exact=archived_original(z,doc,r["item"]["name"])
            if needs_exact:requires_exact=True
    require(names==set(z.namelist()),"归档含有未列出的文件。")
    require(all(type(m[k]) is int and m[k]==v for k,v in (("events",events),("attachments",files),("attachment_bytes",total))),"归档统计信息不一致。")
    if has_links(m["format"]):require(type(m["links"]) is int and m["links"]==links,"归档凭证关联数量不一致。")
    if actions_format:require(type(m["actions"]) is int and m["actions"]==actions,"归档后续事项数量不一致。")
    return m,{"format":m["format"],"requires_exact_legacy":requires_exact,"links":links,"fingerprint":sha(source),"created_at":m["created_at"],"items":len(entries),"archived":archived,"events":events,"attachments":files,"attachment_bytes":total,**({"actions":actions,**action_counts} if actions_format else {})}

@contextmanager
def open_archive(path):
    try:
        with zipfile.ZipFile(path,"r") as z:
            yield z
    except (zipfile.BadZipFile,KeyError,RuntimeError,UnicodeError) as exc:
        raise ArchiveError("无法读取完整、无密码保护的物续笺 ZIP 归档。") from exc

def verify_archive(path):
    with open_archive(path) as z:return _verify(z)[1]

def batches_for(z,manifest):
    out=[];current=[];size=128
    for entry in manifest["items"]:
        meta=dict(_record(z,entry,manifest["format"])["item"])
        # Omit the default active value to retain legacy import receipts and permit
        # migration of entirely active records to older compatible deployments.
        if meta.get("archived_at") is None:meta.pop("archived_at",None)
        n=len(encode(meta))+1
        if current and (len(current)>=100 or size+n>(90 if has_links(manifest["format"]) else 125)*1024):
            out.append(current);current=[];size=128
        current.append((entry,meta));size+=n
    if current:out.append(current)
    return out

def batch_id(summary,index,restore_id):
    return sha(f'foliorill.personal-restore/1\n{summary["fingerprint"]}\n{restore_id}\n{index}'.encode())[:32]

def recovery_entry_key(restore_id,iid,kind,position):
    # A repeated source entry is still a separate record, even with identical bytes.
    return sha(f"foliorill.recovery-entry/1\n{restore_id}\n{iid}\n{kind}\n{position}".encode())[:32]

def write_state(path,value):
    path=Path(path);fd,p=tempfile.mkstemp(prefix=".foliorill-restore-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as out:out.write(encode(value));out.flush();os.fsync(out.fileno())
        os.replace(p,path)
    finally:Path(p).unlink(missing_ok=True)

@contextmanager
def state_lock(path):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    lock=path.with_name(path.name+".lock")
    try:fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    except FileExistsError:raise ArchiveError("该归档已有恢复锁。确认恢复程序确已停止后，才可移除该 .lock 文件。") from None
    os.close(fd)
    try:yield
    finally:lock.unlink(missing_ok=True)

def _meta(detail):
    out={k:detail[k] for k in META}
    if detail.get("archived_at") is not None:out["archived_at"]=detail["archived_at"]
    validate_meta(out);return out

def _target_items(client):
    return client.list_items()

def _state_batches(state,groups):
    seq=state.get("batches")
    require(isinstance(seq,list) and len(seq)<=len(groups),"恢复进度格式无效。")
    ids=[];pending=False
    for i,row in enumerate(seq):
        require(isinstance(row,dict),"恢复进度行无效。")
        if keys(row,("pending",)) and row["pending"] is True:
            require(i==len(seq)-1,"恢复进度批次顺序不符。")
            pending=True
        else:
            require(keys(row,("ids",)) and isinstance(row["ids"],list) and len(row["ids"])==len(groups[i])
                    and all(ident(v) for v in row["ids"]),"恢复物品标识无效。")
            ids.extend(row["ids"])
    require(len(ids)==len(set(ids)),"恢复进度含重复物品标识。")
    return set(ids),pending

def count_key(event):
    return tuple(event[k] for k in EVENT)

def file_key(doc):
    return (doc["name"],doc["mime"],doc["size"],doc["sha256"])

def legacy_target_items(client):
    rows=_target_items(client)
    if client.item_actions:
        rows=client.list_items(actions=True)
        require(client.item_actions and all(row["action_count"]==0 for row in rows),IDENTITY_CHANGED)
    return rows

def target_contents(client,iid):
    detail=client.detail(iid,relationships=True,actions=True) if client.item_actions else client.detail(iid)
    if client.item_actions:require(not action_detail(detail)["actions"],IDENTITY_CHANGED)
    seen_events=Counter(count_key(e) for e in detail["events"])
    seen_files=Counter()
    for f in detail["attachments"]:
        data=client.download(iid,f["id"])
        require(len(data)==f["size"],"目标凭证内容不完整，停止恢复。")
        seen_files[(f["name"],f["mime"],f["size"],sha(data))]+=1
    return detail,seen_events,seen_files

def restore_archive(client,archive,state_path=None,confirm=None):
    require(bool(client.user_id),"请先登录目标账户。")
    path=Path(archive).expanduser().absolute()
    state_path=Path(state_path or str(path)+".restore.json").expanduser().absolute()
    require(state_path!=path and state_path.resolve()!=path.resolve(),"恢复进度文件与归档不能相同。")
    with open_archive(path) as z:
        manifest,summary=_verify(z)
        if has_links(manifest["format"]):return restore_identity_archive(client,z,manifest,summary,state_path,confirm)
        groups=batches_for(z,manifest)
        if summary["archived"]:
            client.list_items()
            require(client.archive_supported,"目标站点尚不支持已归档物品。请先升级目标站点；本次没有写入任何资料。")
        with state_lock(state_path):
            expected={"origin":client.origin,"target_id":client.user_id,"fingerprint":summary["fingerprint"]}
            current=legacy_target_items(client)
            require_exact_destination(client,summary)
            if state_path.exists():
                require(state_path.is_file() and not state_path.is_symlink() and state_path.stat().st_size<=MAX_MANIFEST_BYTES,"恢复进度文件无效。")
                state=_parse(state_path.read_bytes())
                legacy=keys(state,(*expected,"format","restore_id","batches")) and state["format"]==LEGACY_STATE_FORMAT
                revised=keys(state,(*expected,"format","restore_id","batches","require_empty")) and state["format"]==STATE_FORMAT and type(state["require_empty"]) is bool
                require((legacy or revised) and ident(state["restore_id"]) and all(state.get(k)==v for k,v in expected.items()),"恢复进度不属于当前归档、站点或账户。")
            else:
                require(not current,"首次恢复只能选择空账户；不会覆盖已有物品。")
                state={**expected,"format":STATE_FORMAT,"require_empty":client.restore_empty_supported,"restore_id":secrets.token_hex(16),"batches":[]}
            # Preserve the exact first-batch receipt signature written by the previous tool.
            # A guarded pending batch may only resume on a deployment that understands it.
            first_guard=state.get("require_empty",False)
            if first_guard:
                require(client.restore_empty_supported,"目标站点需更新到支持原恢复进度的版本；本次未写入资料。")
            known,pending=_state_batches(state,groups)
            rows=legacy_target_items(client);actual={r["id"] for r in rows}
            require(known<=actual,"目标中已缺少恢复进度对应的物品。请核对目标账户。")
            unknown=actual-known
            if unknown:
                require(pending and len(unknown)==len(groups[len(state["batches"])-1]),"目标含本次恢复之外的物品，停止恢复。")
                # A fully committed pending import is the only permissible unrecorded data.
                group=groups[len(state["batches"])-1]
                details=[client.detail(i,relationships=True,actions=True) if client.item_actions else client.detail(i) for i in unknown]
                if client.item_actions:require(all(not action_detail(d)["actions"] for d in details),IDENTITY_CHANGED)
                require(all(not d["events"] and not d["attachments"] for d in details),"未确认批次已有附加资料，停止恢复。")
                require(Counter(encode(_meta(d)) for d in details)==Counter(encode(meta) for _,meta in group),
                        "未确认批次与归档不符，停止恢复。")
            # Compare all acknowledged targets before issuing any new mutation.
            for i,row in enumerate(state["batches"]):
                if "ids" not in row:break
                for (entry,meta),iid in zip(groups[i],row["ids"]):
                    source=_record(z,entry)
                    detail,actual_events,actual_docs=target_contents(client,iid)
                    require(_meta(detail)==meta and not actual_events-Counter(count_key(x) for x in source["events"])
                            and not actual_docs-Counter(file_key(x) for x in source["attachments"]),
                            "已恢复的物品被修改或含额外资料。停止恢复，不会覆盖。")
            preview={**summary,"resuming":state_path.exists(),"current_items":len(actual)}
            if confirm is None:
                print_preview(preview); approved=input("输入 RESTORE 确认恢复到刚登录的目标账户：").strip()=="RESTORE"
            else:approved=bool(confirm(preview))
            require(approved,"恢复已取消，没有写入物品。")
            if not state_path.exists():write_state(state_path,state)
            for i,group in enumerate(groups):
                if i<len(state["batches"]) and "ids" in state["batches"][i]:continue
                if i==len(state["batches"]):
                    state["batches"].append({"pending":True});write_state(state_path,state)
                args=(batch_id(summary,i,state["restore_id"]),[x[1] for x in group])
                require_exact_destination(client,summary)
                options=exact_options(any(meta_requires_exact(meta) for _,meta in group))
                value=client.import_items(*args,True,**options) if i==0 and first_guard else client.import_items(*args,**options)
                ids=value.get("ids")
                require(isinstance(ids,list) and len(ids)==len(group) and all(ident(x) for x in ids) and
                        value.get("imported")==len(group) and len(set(ids))==len(ids),"未收到完整导入确认；保留进度后重试。")
                state["batches"][i]={"ids":ids};write_state(state_path,state)
                observed={r["id"] for r in legacy_target_items(client)};require_exact_destination(client,summary);recorded,_=_state_batches(state,groups)
                require(observed==recorded,"目标出现未记录的物品，停止恢复；不会删除任何已有记录。")
            verified={}
            for i,group in enumerate(groups):
                for (entry,meta),iid in zip(group,state["batches"][i]["ids"]):
                    source=_record(z,entry)
                    detail,events,docs=target_contents(client,iid)
                    wanted_events=Counter(count_key(e) for e in source["events"])
                    wanted_docs=Counter(file_key(d) for d in source["attachments"])
                    require(_meta(detail)==meta and not events-wanted_events and not docs-wanted_docs,"目标已有不一致资料，停止恢复。")
                    # Multi-sets preserve intentionally duplicated records and same-name originals.
                    for n,event in enumerate(reversed(source["events"])):
                        k=count_key(event)
                        if events[k]:events[k]-=1
                        else:
                            require_exact_destination(client,summary)
                            client.event(iid,event,recovery_entry_key(state["restore_id"],iid,"event",n),**exact_options(event_requires_exact(event)))
                    for n,doc in enumerate(source["attachments"]):
                        k=file_key(doc)
                        if docs[k]:docs[k]-=1
                        else:
                            data,_=archived_original(z,doc,source["item"]["name"])
                            require_exact_destination(client,summary)
                            client.attachment(iid,doc,data,recovery_entry_key(state["restore_id"],iid,"attachment",n),**exact_options(client.archive_value_preservation))
                    detail,actual_events,actual_docs=target_contents(client,iid)
                    require(_meta(detail)==meta and actual_events==wanted_events and actual_docs==wanted_docs,
                            "恢复未得到逐项一致的确认，请保留进度并重试。")
                    verified[iid]=(detail["updated_at"],len(detail["attachments"]),len(detail["events"]),detail.get("archived_at"))
            # The last collection snapshot covers earlier items as well as the last item.
            # A concurrent edit may change only a private field, leaving every ID and count intact.
            final_rows=legacy_target_items(client)
            require_exact_destination(client,summary)
            recorded,_=_state_batches(state,groups)
            require({r["id"] for r in final_rows}==recorded,"目标清单已变化，请检查已恢复的资料。")
            require(list_stamp(final_rows)==verified,"核对期间有档案被修改。请核对最新内容，再继续恢复。")
            return summary

# A V3 checkpoint contains only stable identity mappings and revision markers.
# Keep each item's progress in a separate atomic file so another confirmed
# child does not repeatedly rewrite a large account's complete progress.
IDENTITY_PROGRESS_ERROR="恢复进度与归档不一致，请保留原进度并核对。"
IDENTITY_CHANGED="目标档案已更改或缺少确认资料，已暂停恢复，不会覆盖已有资料。"

def identity_batch_key(state,index):
    return sha(f'{state["format"]}\n{state["fingerprint"]}\n{state["restore_id"]}\n{index}'.encode())[:32]

def identity_entry_key(state,iid,kind,ref):
    return sha(f'foliorill.recovery-entry/{3 if action_state(state) else 2}\n{state["restore_id"]}\n{iid}\n{kind}\n{ref}'.encode())[:32]

def identity_header(state,groups,expected,actions=False):
    require(keys(state,(*expected,"format","restore_id","batches","pending")) and state["format"]==(ACTION_STATE_FORMAT if actions else IDENTITY_STATE_FORMAT)
            and all(state[k]==v for k,v in expected.items()) and ident(state["restore_id"]) and
            isinstance(state["batches"],list) and len(state["batches"])<=len(groups),IDENTITY_PROGRESS_ERROR)
    known=set()
    for index,batch in enumerate(state["batches"]):
        require(keys(batch,("ids","revisions")) and unique_ids(batch["ids"]) and len(batch["ids"])==len(groups[index]) and
                isinstance(batch["revisions"],list) and len(batch["revisions"])==len(batch["ids"]) and
                all(valid_revision(rev) for rev in batch["revisions"]) and not known.intersection(batch["ids"]),IDENTITY_PROGRESS_ERROR)
        known.update(batch["ids"])
    p=state["pending"]
    if p is not None:
        index=len(state["batches"])
        require(index<len(groups) and keys(p,("index","key","expected_ids","require_empty")) and
                type(p["index"]) is int and p["index"]==index and p["require_empty"] is (index==0) and
                p["expected_ids"]==sorted(known) and p["key"]==identity_batch_key(state,index),IDENTITY_PROGRESS_ERROR)
    return known

def identity_parts_path(path,state):
    directory=path.with_name(path.name+(".parts-v4-" if action_state(state) else ".parts-")+state["restore_id"])
    require(not directory.is_symlink() and (not directory.exists() or directory.is_dir()),IDENTITY_PROGRESS_ERROR)
    return directory

def sync_directory(directory):
    # File replacement metadata is flushed where the OS supports directories.
    if hasattr(os,"O_DIRECTORY"):
        fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)

def private_identity_write(path,value):
    write_state(path,value)
    sync_directory(path.parent)

def identity_write_part(path,state,iid,part):
    directory=identity_parts_path(path,state);existed=directory.exists()
    directory.mkdir(mode=0o700,exist_ok=True)
    require(not directory.is_symlink() and directory.is_dir(),IDENTITY_PROGRESS_ERROR)
    if not existed:sync_directory(directory.parent)
    private_identity_write(directory/(iid+".json"),part)

def identity_slots(record):
    return {"attachment":record["attachments"],"event":list(reversed(record["events"])),**({"action":record["actions"]} if "actions" in record else {})}

def next_identity(part,slots):
    if len(part["docs"])<len(slots["attachment"]):return {"kind":"attachment","ref":slots["attachment"][len(part["docs"])]["ref"]}
    if len(part["events"])<len(slots["event"]):return {"kind":"event","ref":slots["event"][len(part["events"])]["ref"]}
    if "action" in slots and len(part["actions"])<len(slots["action"]):return {"kind":"action","ref":slots["action"][len(part["actions"])]["ref"]}
    return None

def identity_part(path,state,iid,initial,record):
    actions=action_state(state);filename=identity_parts_path(path,state)/(iid+".json")
    require(not filename.is_symlink(),IDENTITY_PROGRESS_ERROR)
    if filename.exists():
        require(filename.is_file() and filename.stat().st_size<=64*1024,IDENTITY_PROGRESS_ERROR)
        part=_parse(filename.read_bytes())
    else:part={"id":iid,"revision":initial,"docs":[],"events":[],"pending":None,**({"actions":[]} if actions else {})}
    require(keys(part,("id","revision","docs","events","pending",*(("actions",) if actions else ()))) and part["id"]==iid and valid_revision(part["revision"]) and
            isinstance(part["docs"],list) and isinstance(part["events"],list) and (not actions or isinstance(part["actions"],list)),IDENTITY_PROGRESS_ERROR)
    slots=identity_slots(record)
    for slot,kind in (("docs","attachment"),("events","event"),*((("actions","action"),) if actions else ())):
        rows=part[slot]
        require(len(rows)<=len(slots[kind]) and
                all(isinstance(pair,list) and len(pair)==2 and pair[0]==slots[kind][index]["ref"] and ident(pair[1])
                    for index,pair in enumerate(rows)) and len({pair[1] for pair in rows})==len(rows),IDENTITY_PROGRESS_ERROR)
    require(not part["events"] or len(part["docs"])==len(slots["attachment"]),IDENTITY_PROGRESS_ERROR)
    if actions and part["actions"]:require(len(part["docs"])==len(slots["attachment"]) and len(part["events"])==len(slots["event"]),IDENTITY_PROGRESS_ERROR)
    if not part["docs"] and not part["events"] and not part.get("actions"):require(part["revision"]==initial,IDENTITY_PROGRESS_ERROR)
    p=part["pending"]
    if p is not None:
        upcoming=next_identity(part,slots)
        require(upcoming is not None and keys(p,("kind","ref","key","revision")) and p["kind"]==upcoming["kind"] and
                p["ref"]==upcoming["ref"] and p["revision"]==part["revision"] and
                p["key"]==identity_entry_key(state,iid,p["kind"],p["ref"]),IDENTITY_PROGRESS_ERROR)
    return part

def verify_identity_part(client,iid,record,meta,part,complete=False):
    actions="actions" in record
    item=action_detail(client.detail(iid,relationships=True,actions=True)) if actions else relationship_detail(client.detail(iid,relationships=True))
    require(_meta(item)==meta,IDENTITY_CHANGED)
    actual_docs={d["id"]:d for d in item["attachments"]};actual_events={e["id"]:e for e in item["events"]}
    source_docs={d["ref"]:d for d in record["attachments"]};source_events={e["ref"]:e for e in record["events"]}
    doc_ids=dict(part["docs"]);event_ids=dict(part["events"])
    for ref,aid in doc_ids.items():
        true_doc=actual_docs.pop(aid,None);source=source_docs.get(ref)
        require(true_doc is not None and source is not None and all(true_doc.get(k)==source[k] for k in ("name","mime","size")),IDENTITY_CHANGED)
        data=client.download(iid,aid)
        require(len(data)==source["size"] and sha(data)==source["sha256"],IDENTITY_CHANGED)
    for ref,eid in event_ids.items():
        true_event=actual_events.pop(eid,None);source=source_events.get(ref)
        require(true_event is not None and source is not None,IDENTITY_CHANGED)
        links=[doc_ids.get(ref) for ref in source["attachment_refs"]]
        require(all(ident(aid) for aid in links) and count_key(true_event)==count_key(source) and
                sorted(true_event["attachment_ids"])==sorted(links),IDENTITY_CHANGED)
    actual_actions={a["id"]:a for a in item["actions"]} if actions else {}
    if actions:
        source_actions={a["ref"]:a for a in record["actions"]}
        def mapped(ref):return None if ref is None else event_ids[ref]
        for ref,entry_id in part["actions"]:
            actual=actual_actions.pop(entry_id,None);source=source_actions.get(ref)
            require(actual is not None and source is not None and all(actual[k]==source[k] for k in ACTION) and
                    actual["source_event_id"]==mapped(source["source_event_ref"]) and
                    actual["completion_event_id"]==mapped(source["completion_event_ref"]),IDENTITY_CHANGED)
    p=part["pending"]
    if p:
        require(not complete and len(actual_docs)<=(1 if p["kind"]=="attachment" else 0) and
                len(actual_events)<=(1 if p["kind"]=="event" else 0) and len(actual_actions)<=(1 if p["kind"]=="action" else 0),IDENTITY_CHANGED)
    else:require(not actual_docs and not actual_events and not actual_actions and item.get("updated_at")==part["revision"],IDENTITY_CHANGED)
    if complete:
        require(len(part["docs"])==len(record["attachments"]) and len(part["events"])==len(record["events"]) and (not actions or len(part["actions"])==len(record["actions"])),
                "恢复资料尚未全部核对，请保留原进度继续。")
    return (item["updated_at"],len(item["attachments"]),len(item["events"]),item.get("archived_at"),*((len(item["actions"]),) if actions else ()))

def restore_identity_archive(client,z,manifest,summary,state_path,confirm):
    format=manifest["format"];actions=has_actions(format);groups=batches_for(z,manifest)
    require(bool(groups),"归档内没有可恢复的物品。")
    _target_items(client)
    def require_target():
        require_exact_destination(client,summary)
        require(client.event_attachment_links and client.restore_identity_receipts and client.restore_empty_supported,
                "目标站点不支持凭证关联恢复，请先升级；本次未写入任何资料。")
        require(not actions or client.item_actions and client.restore_action_identities,
                "目标站点不支持后续事项恢复，请先升级；本次未写入任何资料。")
    require_target()
    def read_list():
        rows=client.list_items(actions=True) if actions else _target_items(client)
        require_target()
        return rows
    require(not summary["archived"] or client.archive_supported,"目标站点尚不支持已归档物品；本次未写入任何资料。")
    with state_lock(state_path):
        expected={"origin":client.origin,"target_id":client.user_id,"fingerprint":summary["fingerprint"]}
        # Recheck inside the private progress lock, not just before acquiring it.
        current=read_list()
        if state_path.exists() or state_path.is_symlink():
            require(state_path.is_file() and not state_path.is_symlink() and state_path.stat().st_size<=256*1024,IDENTITY_PROGRESS_ERROR)
            state=_parse(state_path.read_bytes())
        else:
            require(not current,"首次恢复只能选择空账户；不会覆盖已有物品。")
            state={**expected,"format":ACTION_STATE_FORMAT if actions else IDENTITY_STATE_FORMAT,"restore_id":secrets.token_hex(16),"batches":[],"pending":None}
        known=identity_header(state,groups,expected,actions);actual={row["id"] for row in current}
        require(known<=actual and (state["pending"] is not None or actual==known),IDENTITY_CHANGED)
        incomplete=False
        for i,batch in enumerate(state["batches"]):
            for j,(entry,meta) in enumerate(groups[i]):
                iid=batch["ids"][j];record=_record(z,entry,format)
                part=identity_part(state_path,state,iid,batch["revisions"][j],record)
                progress=bool(part["docs"] or part["events"] or part.get("actions") or part["pending"])
                require((not incomplete or not progress) and
                        (not(state["pending"] or len(state["batches"])!=len(groups)) or not progress),IDENTITY_PROGRESS_ERROR)
                if next_identity(part,identity_slots(record)):incomplete=True
                verify_identity_part(client,iid,record,meta,part)
        preview={**summary,"resuming":state_path.exists(),"current_items":len(actual)}
        if confirm is None:
            print_preview(preview);approved=input("输入 RESTORE 确认恢复到刚登录的目标账户：").strip()=="RESTORE"
        else:approved=bool(confirm(preview))
        require(approved,"恢复已取消，没有写入物品。")
        if not state_path.exists():private_identity_write(state_path,state)
        for i,group in enumerate(groups):
            if i<len(state["batches"]):continue
            resume=state["pending"] is not None
            if not resume:
                state["pending"]={"index":i,"key":identity_batch_key(state,i),"expected_ids":sorted(known),"require_empty":i==0}
                private_identity_write(state_path,state)
            p=state["pending"];rows=[meta for _,meta in group]
            require_exact_destination(client,summary)
            parent_options=exact_options(any(meta_requires_exact(meta) for meta in rows))
            create=not resume
            if resume:
                try:ack=client.import_items(p["key"],rows,p["require_empty"],expected_ids=p["expected_ids"],replay_only=True,**parent_options)
                except ArchiveError as error:
                    if error.status!=409 or error.code!="RESTORE_BATCH_RECEIPT_MISSING":raise
                    require({row["id"] for row in read_list()}==known,IDENTITY_CHANGED)
                    create=True
            if create:ack=client.import_items(p["key"],rows,p["require_empty"],expected_ids=p["expected_ids"],**parent_options)
            require(keys(ack,("ids","revisions","imported","replayed")) and type(ack["imported"]) is int and ack["imported"]==len(group) and
                    type(ack["replayed"]) is bool and unique_ids(ack["ids"]) and len(ack["ids"])==len(group) and
                    not known.intersection(ack["ids"]) and isinstance(ack["revisions"],list) and len(ack["revisions"])==len(group) and
                    all(valid_revision(rev) for rev in ack["revisions"]),"未收到完整导入确认，请保留进度继续。")
            state["batches"].append({"ids":ack["ids"],"revisions":ack["revisions"]});state["pending"]=None
            private_identity_write(state_path,state)
            known=identity_header(state,groups,expected,actions)
            require({row["id"] for row in read_list()}==known,IDENTITY_CHANGED)
            for j,(entry,meta) in enumerate(group):
                iid=ack["ids"][j];record=_record(z,entry,format)
                part=identity_part(state_path,state,iid,ack["revisions"][j],record)
                require(not part["docs"] and not part["events"] and not part.get("actions") and not part["pending"],IDENTITY_PROGRESS_ERROR)
                verify_identity_part(client,iid,record,meta,part)
        for i,group in enumerate(groups):
            for j,(entry,meta) in enumerate(group):
                iid=state["batches"][i]["ids"][j];record=_record(z,entry,format)
                part=identity_part(state_path,state,iid,state["batches"][i]["revisions"][j],record)
                slots=identity_slots(record);verify_identity_part(client,iid,record,meta,part)
                while upcoming:=next_identity(part,slots):
                    retry=part["pending"] is not None
                    if not retry and (upcoming["kind"]=="event" and not part["events"] or upcoming["kind"]=="action" and not part["actions"]):
                        # Never use a syntactically valid but unverified
                        # original identifier to create a relationship.
                        verify_identity_part(client,iid,record,meta,part)
                    if not retry:
                        part["pending"]={**upcoming,"key":identity_entry_key(state,iid,upcoming["kind"],upcoming["ref"]),"revision":part["revision"]}
                        identity_write_part(state_path,state,iid,part)
                    p=part["pending"];opts={"retry_key":p["key"],"identity":True,"if_match":'"'+p["revision"]+'"'}
                    if p["kind"]=="attachment":
                        doc=slots["attachment"][len(part["docs"])];data,_=archived_original(z,doc,record["item"]["name"])
                        require_exact_destination(client,summary)
                        ack=client.attachment(iid,doc,data,**opts,**exact_options(client.archive_value_preservation));target=part["docs"]
                    elif p["kind"]=="event":
                        event=slots["event"][len(part["events"])];docs=dict(part["docs"])
                        attachment_ids=[docs.get(ref) for ref in event["attachment_refs"]]
                        require(all(ident(aid) for aid in attachment_ids),IDENTITY_PROGRESS_ERROR)
                        require_exact_destination(client,summary)
                        ack=client.event(iid,{**{k:event[k] for k in EVENT},"attachment_ids":attachment_ids},**opts,**exact_options(event_requires_exact(event)));target=part["events"]
                    else:
                        action=slots["action"][len(part["actions"])];events=dict(part["events"])
                        def mapped(ref):return None if ref is None else events.get(ref)
                        source=mapped(action["source_event_ref"]);completion=mapped(action["completion_event_ref"])
                        require((source is None if action["source_event_ref"] is None else ident(source)) and
                                (completion is None if action["completion_event_ref"] is None else ident(completion)),IDENTITY_PROGRESS_ERROR)
                        ack=client.action(iid,{**{k:action[k] for k in ACTION},"source_event_id":source,"completion_event_id":completion},**opts);target=part["actions"]
                    require(keys(ack,("accepted","item_id","entry_id","updated_at","replayed")) and ack["accepted"] is True and ack["item_id"]==iid and
                            ident(ack["entry_id"]) and all(pair[1]!=ack["entry_id"] for pair in target) and type(ack["replayed"]) is bool and
                            valid_revision(ack["updated_at"]) and ack["updated_at"]!=p["revision"],"未收到完整保存回执，请使用原恢复进度继续。")
                    target.append([p["ref"],ack["entry_id"]]);part["revision"]=ack["updated_at"];part["pending"]=None
                    identity_write_part(state_path,state,iid,part)
                    if retry:verify_identity_part(client,iid,record,meta,part)
                verify_identity_part(client,iid,record,meta,part,complete=True)
        verified={}
        for i,group in enumerate(groups):
            for j,(entry,meta) in enumerate(group):
                iid=state["batches"][i]["ids"][j];record=_record(z,entry,format)
                part=identity_part(state_path,state,iid,state["batches"][i]["revisions"][j],record)
                verified[iid]=verify_identity_part(client,iid,record,meta,part,complete=True)
        final_rows=read_list()
        require({row["id"] for row in final_rows}==known and list_stamp(final_rows,actions)==verified,IDENTITY_CHANGED)
        return summary


def print_preview(s):
    print(f'物品 {s["items"]} 件（已归档 {s["archived"]} 件） · 售后记录 {s["events"]} 条 · 凭证 {s["attachments"]} 份 ({s["attachment_bytes"]/MiB:.2f} MiB)')
    if has_links(s.get("format")):print(f'凭证关联 {s["links"]} 项。')
    else:print("旧版归档格式，不含记录与凭证的关联。")
    if has_actions(s.get("format")):print(f'后续事项 {s["actions"]} 项（待处理 {s["open_actions"]}、已完成 {s["completed_actions"]}、已取消 {s["cancelled_actions"]}）。')
    else:print("此归档版本不包含后续事项；请使用当前工具备份含后续事项的账户。")
    if s.get("requires_exact_legacy"):print("包含需新版目标站点原样恢复的资料。")
    print("ZIP 未加密，含私人原始资料；不含密码、会话、分享链接或日历订阅。恢复后的私有记录标识为新值。")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    for action in ("export","restore"):
        p=sub.add_parser(action);p.add_argument("base");p.add_argument("archive",type=Path)
        if action=="restore":p.add_argument("--state",type=Path)
    inspect=sub.add_parser("inspect");inspect.add_argument("archive",type=Path)
    args=parser.parse_args()
    client=None
    try:
        if args.action=="inspect":print_preview(verify_archive(args.archive));return
        if args.action=="restore":print_preview(verify_archive(args.archive))
        client=Client(args.base)
        email=input("账户邮箱：").strip();password=getpass.getpass("账户密码：")
        client.login(email,password);del password
        if args.action=="export":
            print_preview(export_archive(client,args.archive));print("个人归档已创建。请将它保存在安全的位置。")
        else:
            restore_archive(client,args.archive,args.state);print("个人资料恢复完成，已逐项核对。")
    except (ArchiveError,OSError,zipfile.BadZipFile,KeyError,TypeError,ValueError,OverflowError) as e:
        # Never print response bodies or field values.
        message=str(e) if isinstance(e,ArchiveError) else "无法完成归档操作，请检查文件与连接。"
        parser.exit(1,"物续笺："+message+"\n")
    finally:
        if client:client.logout()

if __name__=="__main__":main()
