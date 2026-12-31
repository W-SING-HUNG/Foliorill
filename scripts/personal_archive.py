#!/usr/bin/env python3
"""Export, inspect and restore the contents of a single Foliorill account."""
from __future__ import annotations

import argparse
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
import sys
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile

LEGACY_FORMAT = "foliorill.personal/1"
FORMAT = "foliorill.personal/2"
LEGACY_STATE_FORMAT = "foliorill.personal-restore/1"
STATE_FORMAT = "foliorill.personal-restore/2"
MiB = 1024 * 1024
MAX_ITEMS, MAX_EVENTS, MAX_FILES, MAX_ACCOUNT_EVENTS = 1000, 500, 12, 5000
MAX_FILE_BYTES, MAX_ACCOUNT_BYTES, MAX_RECORD_BYTES = 12 * MiB, 128 * MiB, 12 * MiB
MAX_MANIFEST_BYTES = 2 * MiB
# Per-record bounds also apply to the full archive, including large account histories.
MAX_ARCHIVE_BYTES = MAX_MANIFEST_BYTES + MAX_ITEMS * 64 * 1024 + MAX_ACCOUNT_EVENTS * 20 * 1024 + MAX_ACCOUNT_BYTES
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
DOC_MIME = {".jpg":"image/jpeg",".jpeg":"image/jpeg",".png":"image/png",".webp":"image/webp",".pdf":"application/pdf"}
IDENT = re.compile(r"^[a-f0-9]{32}$")
SHA = re.compile(r"^[a-f0-9]{64}$")

class ArchiveError(ValueError):
    pass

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

def bounded_text(value,limit,multiline=False,required=False):
    return (isinstance(value,str) and len(value)<=limit and (not required or bool(value.strip()))
            and value==unicodedata.normalize("NFC",value).strip()
            and not re.search(r"[\x00-\x08\x0b-\x1f\x7f]",value)
            and (multiline or "\n" not in value and "\t" not in value))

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

def validate_event(event):
    require(keys(event,EVENT) and valid_date(event["date"],False),"售后记录日期或字段无效。")
    for k,limit in (("kind",40),("title",160),("notes",4000)):
        require(bounded_text(event[k],limit,k=="notes",k in ("kind","title")),"售后记录内容无效。")

def doc_info(info,index,iid):
    require(keys(info,("name","mime","size","sha256","entry")),"凭证记录无效。")
    name=info["name"]
    require(isinstance(name,str) and 0<len(name.encode())<=200 and
            name==unicodedata.normalize("NFC",name).strip(" .") and
            not any(unicodedata.category(ch)[0]=="C" or ch in '<>:"/\\|?*' for ch in name),"凭证名称无效。")
    require(Path(name).suffix==Path(name).suffix.lower() and
            not re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])",Path(name).stem),"凭证名称不符合归档格式。")
    require(DOC_MIME.get(Path(name).suffix.lower())==info["mime"],"凭证扩展名或格式无效。")
    require(type(info["size"]) is int and 0<info["size"]<=MAX_FILE_BYTES and digest_value(info["sha256"]),"凭证大小或校验值无效。")
    require(info["entry"]==f"documents/{iid}/{index:02d}.bin","凭证路径无效。")

def validate_record(record,iid,format=None):
    require(keys(record,("id","item","events","attachments")) and record["id"]==iid,"归档物品记录无效。")
    validate_meta(record["item"],format)
    events=record["events"]; docs=record["attachments"]
    require(isinstance(events,list) and len(events)<=MAX_EVENTS and isinstance(docs,list) and len(docs)<=MAX_FILES,"物品记录数超出范围。")
    for event in events:validate_event(event)
    for index,doc in enumerate(docs,1):doc_info(doc,index,iid)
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
    def request(self,method,path,value=None,*,expected=(200,),binary=False,limit=MAX_RECORD_BYTES,multipart=None,retry_key=None,receipt=False):
        require(path.startswith("/api/") and not path.startswith("//") and "#" not in path,"请求路径无效。")
        heads={"Origin":self.origin,"User-Agent":"Foliorill personal archive/2","Accept":"*/*"}
        if retry_key is not None:
            require(ident(retry_key),"保存标记无效。")
            heads["Idempotency-Key"]=retry_key
        if receipt:heads["X-Foliorill-Response"]="receipt"
        payload=None
        if multipart is not None:
            name,mime,data=multipart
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
            raise ArchiveError(f"服务返回 HTTP {exc.code}；本步未得到成功确认，请核对后继续。") from None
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
    def list_items(self):
        response=self.request("GET","/api/items")
        capabilities=response.get("capabilities")
        self.archive_supported=isinstance(capabilities,dict) and capabilities.get("archive_status") is True
        self.restore_empty_supported=isinstance(capabilities,dict) and capabilities.get("restore_empty") is True
        self.compact_restore_receipts=isinstance(capabilities,dict) and capabilities.get("compact_restore_receipts") is True
        rows=response.get("items")
        require(isinstance(rows,list) and len(rows)<=MAX_ITEMS and all(isinstance(x,dict) and ident(x.get("id")) for x in rows),"站点物品清单无效。")
        require(len({x["id"] for x in rows})==len(rows),"站点物品清单包含重复记录。")
        if self.archive_supported:
            require(all("archived_at" in x and valid_archive_time(x["archived_at"]) for x in rows),"站点返回的归档状态不完整。")
        return rows
    def detail(self,iid):
        require(ident(iid),"无效物品标识。")
        out=self.request("GET","/api/items/"+iid).get("item")
        require(isinstance(out,dict) and out.get("id")==iid,"站点物品资料不完整。")
        if self.archive_supported:
            require("archived_at" in out and valid_archive_time(out["archived_at"]),"物品归档状态不完整。")
        return out
    def download(self,iid,aid):
        require(ident(iid) and ident(aid),"无效凭证标识。")
        return self.request("GET",f"/api/items/{iid}/attachments/{aid}",binary=True,limit=MAX_FILE_BYTES)
    def import_items(self,import_id,rows,require_empty=False):
        payload={"import_id":import_id,"rows":rows}
        if require_empty:payload["require_empty"]=True
        return self.request("POST","/api/items/import",payload)
    def _confirm_receipt(self,ack,iid):
        valid=keys(ack,("accepted","item_id","updated_at","replayed")) and ack["accepted"] is True and ack["item_id"]==iid and type(ack["replayed"]) is bool
        stamp=ack.get("updated_at") if valid else None
        if isinstance(stamp,str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)",stamp):
            try:
                dt.datetime.fromisoformat(stamp.replace("Z","+00:00"));return
            except ValueError:pass
        raise ArchiveError("未收到完整保存回执，请使用原恢复进度继续。")
    def event(self,iid,value,retry_key=None):
        compact=self.compact_restore_receipts and retry_key is not None
        ack=self.request("POST",f"/api/items/{iid}/events",value,expected=(201,),retry_key=retry_key,**({"receipt":True,"limit":1024} if compact else {}))
        if compact:self._confirm_receipt(ack,iid)
    def attachment(self,iid,meta,data,retry_key=None):
        compact=self.compact_restore_receipts and retry_key is not None
        ack=self.request("POST",f"/api/items/{iid}/attachments",expected=(201,),multipart=(meta["name"],meta["mime"],data),retry_key=retry_key,**({"receipt":True,"limit":1024} if compact else {}))
        if compact:self._confirm_receipt(ack,iid)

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

def list_stamp(rows):
    return {x["id"]:(x.get("updated_at"),x.get("attachment_count"),x.get("event_count"),x.get("archived_at")) for x in rows}

def export_archive(client,archive):
    require(bool(client.user_id),"请先登录个人账户。")
    def writer(target):
        first=client.list_items();index=[];total_files=0;total_events=0;total_bytes=0
        with zipfile.ZipFile(target,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=3,allowZip64=True) as z:
            for x in first:
                iid=x["id"];item=client.detail(iid)
                require(item.get("updated_at")==x.get("updated_at") and item.get("archived_at")==x.get("archived_at"),
                        "导出期间物品发生变化。请暂停编辑后重新导出。")
                record={"id":iid,"item":{**{k:item[k] for k in META},"archived_at":item.get("archived_at")},"events":[{k:e[k] for k in EVENT} for e in item["events"]],"attachments":[]}
                for n,doc in enumerate(item["attachments"],1):
                    data=client.download(iid,doc["id"])
                    require(len(data)==doc["size"],"凭证内容大小不匹配。")
                    info={"name":doc["name"],"mime":doc["mime"],"size":len(data),"sha256":sha(data),"entry":f"documents/{iid}/{n:02d}.bin"}
                    doc_info(info,n,iid)
                    total_bytes+=len(data);total_files+=1
                    require(total_bytes<=MAX_ACCOUNT_BYTES,"凭证总大小超出账户容量。")
                    record["attachments"].append(info);z.writestr(info["entry"],data,compress_type=zipfile.ZIP_STORED)
                validate_record(record,iid,FORMAT);total_events+=len(record["events"])
                require(total_events<=MAX_ACCOUNT_EVENTS,"售后记录总数超出账户容量。")
                body=encode(record)
                require(len(body)<=MAX_RECORD_BYTES,"单件物品的归档资料过大。")
                name=f"records/{iid}.json";z.writestr(name,body)
                index.append({"id":iid,"entry":name,"size":len(body),"sha256":sha(body)})
            require(list_stamp(client.list_items())==list_stamp(first),"导出期间档案发生变化。请暂停编辑后重新导出。")
            manifest={"format":FORMAT,"created_at":dt.datetime.now(dt.timezone.utc).isoformat(),
                      "items":index,"events":total_events,"attachments":total_files,"attachment_bytes":total_bytes}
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

def _verify(z):
    allinfo=z.infolist()
    require(1<=len(allinfo)<=1+MAX_ITEMS*(1+MAX_FILES),"归档文件数量超出范围。")
    require(len(set(z.namelist()))==len(allinfo),"归档有重复文件路径。")
    require(sum(x.file_size for x in allinfo)<=MAX_ARCHIVE_BYTES,"归档解压大小超出范围。")
    source=_read(z,"manifest.json",MAX_MANIFEST_BYTES);m=_parse(source)
    require(keys(m,("format","created_at","items","events","attachments","attachment_bytes")) and m["format"] in (LEGACY_FORMAT,FORMAT),
            "不是受支持的物续笺个人归档。")
    require(isinstance(m["created_at"],str) and len(m["created_at"])<=80,"归档日期无效。")
    entries=m["items"];require(isinstance(entries,list) and len(entries)<=MAX_ITEMS,"归档的物品数无效。")
    names={"manifest.json"};ids=set();files=events=total=archived=0
    for entry in entries:
        require(keys(entry,("id","entry","size","sha256")) and ident(entry["id"]) and entry["id"] not in ids and
                entry["entry"]==f'records/{entry["id"]}.json' and type(entry["size"]) is int and 0<entry["size"]<=MAX_RECORD_BYTES and
                digest_value(entry["sha256"]),"清单中的物品路径或校验信息无效。")
        ids.add(entry["id"]);names.add(entry["entry"]);r=_record(z,entry,m["format"]);events+=len(r["events"]);archived+=r["item"].get("archived_at") is not None
        require(events<=MAX_ACCOUNT_EVENTS,"归档售后记录总数超出账户容量。")
        for doc in r["attachments"]:
            require(doc["entry"] not in names,"归档有重复凭证路径。")
            names.add(doc["entry"]);files+=1;total+=doc["size"]
            require(total<=MAX_ACCOUNT_BYTES,"归档凭证总大小超出账户容量。")
            data=_read(z,doc["entry"],MAX_FILE_BYTES)
            require(len(data)==doc["size"] and sha(data)==doc["sha256"],"凭证内容校验失败。")
    require(names==set(z.namelist()),"归档含有未列出的文件。")
    require(all(type(m[k]) is int and m[k]==v for k,v in (("events",events),("attachments",files),("attachment_bytes",total))),"归档统计信息不一致。")
    return m,{"fingerprint":sha(source),"created_at":m["created_at"],"items":len(entries),"archived":archived,"events":events,"attachments":files,"attachment_bytes":total}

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
        if current and (len(current)>=100 or size+n>125*1024):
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

def target_contents(client,iid):
    detail=client.detail(iid)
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
        manifest,summary=_verify(z);groups=batches_for(z,manifest)
        if summary["archived"]:
            client.list_items()
            require(client.archive_supported,"目标站点尚不支持已归档物品。请先升级目标站点；本次没有写入任何资料。")
        with state_lock(state_path):
            expected={"origin":client.origin,"target_id":client.user_id,"fingerprint":summary["fingerprint"]}
            current=_target_items(client)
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
            rows=_target_items(client);actual={r["id"] for r in rows}
            require(known<=actual,"目标中已缺少恢复进度对应的物品。请核对目标账户。")
            unknown=actual-known
            if unknown:
                require(pending and len(unknown)==len(groups[len(state["batches"])-1]),"目标含本次恢复之外的物品，停止恢复。")
                # A fully committed pending import is the only permissible unrecorded data.
                group=groups[len(state["batches"])-1]
                details=[client.detail(i) for i in unknown]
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
                value=client.import_items(*args,True) if i==0 and first_guard else client.import_items(*args)
                ids=value.get("ids")
                require(isinstance(ids,list) and len(ids)==len(group) and all(ident(x) for x in ids) and
                        value.get("imported")==len(group) and len(set(ids))==len(ids),"未收到完整导入确认；保留进度后重试。")
                state["batches"][i]={"ids":ids};write_state(state_path,state)
                observed={r["id"] for r in _target_items(client)};recorded,_=_state_batches(state,groups)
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
                        else:client.event(iid,event,recovery_entry_key(state["restore_id"],iid,"event",n))
                    for n,doc in enumerate(source["attachments"]):
                        k=file_key(doc)
                        if docs[k]:docs[k]-=1
                        else:client.attachment(iid,doc,_read(z,doc["entry"],MAX_FILE_BYTES),recovery_entry_key(state["restore_id"],iid,"attachment",n))
                    detail,actual_events,actual_docs=target_contents(client,iid)
                    require(_meta(detail)==meta and actual_events==wanted_events and actual_docs==wanted_docs,
                            "恢复未得到逐项一致的确认，请保留进度并重试。")
                    verified[iid]=(detail["updated_at"],len(detail["attachments"]),len(detail["events"]),detail.get("archived_at"))
            # The last collection snapshot covers earlier items as well as the last item.
            # A concurrent edit may change only a private field, leaving every ID and count intact.
            final_rows=_target_items(client)
            recorded,_=_state_batches(state,groups)
            require({r["id"] for r in final_rows}==recorded,"目标清单已变化，请检查已恢复的资料。")
            require(list_stamp(final_rows)==verified,"核对期间有档案被修改。请核对最新内容，再继续恢复。")
            return summary

def print_preview(s):
    print(f'物品 {s["items"]} 件（已归档 {s["archived"]} 件） · 售后记录 {s["events"]} 条 · 凭证 {s["attachments"]} 份 ({s["attachment_bytes"]/MiB:.2f} MiB)')
    print("个人归档不含密码、会话、分享链接或日历订阅；恢复后的私有记录标识为新值。")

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
