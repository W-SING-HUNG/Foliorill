"""A private, selectively assembled document for a service counter."""
import json
import os
import re
import tempfile
import unicodedata
import zipfile
from contextlib import ExitStack, closing
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import db, items
from .auth import require_user
from .document_refs import document_link, document_refs, linked_block, selected_links
from .passport import _ExportResponse, _finish_export, _reserve_export, safe_leaf

from .i18n import Problem,translate,record_kind_label

router = APIRouter()
LAYOUT = json.loads(Path(__file__).with_name("service_kit_layout.json").read_text("utf-8"))
FIELDS = LAYOUT["fields"]
ID = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
PURPOSE = Literal["repair", "return", "exchange", "other"]
_CHANGED = "SERVICE_REVISION_CONFLICT"
_MISSING = "SERVICE_ORIGINAL_MISSING"


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    purpose: PURPOSE
    description: str = Field(max_length=2000)
    request: str = Field(max_length=1000)
    fields: list[str] = Field(max_length=len(FIELDS))
    event_ids: list[ID] = Field(max_length=items.MAX_EVENTS)
    attachment_ids: list[ID] = Field(max_length=items.MAX_DOCUMENTS)
    expected_updated_at: str = Field(min_length=1, max_length=64)
    tz_offset: int = Field(default=0, ge=-840, le=840)
    lang: Literal["zh-CN","en"] = "zh-CN"
    include_relationships: bool = False

    @field_validator("description", "request")
    @classmethod
    def prose(cls, value):
        value = unicodedata.normalize("NFC", value.replace("\r\n", "\n").replace("\r", "\n")).strip()
        if re.search(r"[\x00-\x08\x0b-\x1f\x7f]", value):
            raise ValueError("不支持的控制字符")
        return value

    @field_validator("fields", "event_ids", "attachment_ids")
    @classmethod
    def unique(cls, value, info):
        if len(set(value)) != len(value) or (info.field_name == "fields" and any(k not in FIELDS for k in value)):
            raise ValueError("所选资料无效")
        return value


def _rows(c, table, cols, selected, iid, uid):
    if not selected:
        return []
    # Identifiers and projections are constants; user choices are bound values.
    rows = c.execute(f"""SELECT {cols} FROM {table} WHERE item_id IN (
        SELECT id FROM items WHERE id=? AND owner_id=?
        ) AND id IN (SELECT value FROM json_each(?))""", (iid, uid, json.dumps(selected)))
    found = {r["id"]: r for r in rows}
    if len(found) != len(selected):
        raise Problem(409, _CHANGED)
    return [found[k] for k in selected]


def _selected_edges(c, iid, uid, selection):
    if not selection.include_relationships or not selection.event_ids or not selection.attachment_ids:
        return []
    return c.execute("""SELECT event_id,attachment_id FROM item_event_attachments
        WHERE item_id IN (SELECT id FROM items WHERE id=? AND owner_id=?)
          AND event_id IN (SELECT value FROM json_each(?)) AND attachment_id IN (SELECT value FROM json_each(?))""",
        (iid, uid, json.dumps(selection.event_ids), json.dumps(selection.attachment_ids))).fetchall()


def _documents(name, selection, pairs, events, entries, links):
    e = lambda value: escape(str(value), quote=True)
    stamp = (datetime.now(timezone.utc) + timedelta(minutes=selection.tz_offset)).date().isoformat()
    purpose = translate("service.purpose."+selection.purpose,selection.lang)
    t=lambda key,**values:translate("service.document."+key,selection.lang,**values)
    lines = [t("titlePurpose",purpose=purpose), name, t("date",date=stamp)]
    sections = []
    def section(title, body, text):
        sections.append("<section><h2>" + e(title) + "</h2>" + body + "</section>")
        lines.extend(["", title, *text])
    for title, value in [(t("description"), selection.description), (t("request"), selection.request)]:
        if value:
            section(title, "<p>" + e(value) + "</p>", [value])
    if pairs:
        section(t("facts"), "<dl>" + "".join("<div><dt>"+e(k)+"</dt><dd>"+e(v)+"</dd></div>" for k,v in pairs) + "</dl>",
                [t("fact",label=k,value=v) for k,v in pairs])
    if events:
        event_text, event_html = [], []
        for r in events:
            line = " · ".join([r["date"], record_kind_label(r["kind"],selection.lang), r["title"]])
            related = links.get(r["id"], [])
            event_text.append(line)
            if related:
                event_text.append("  " + translate("documents.report.linked",selection.lang))
                event_text.extend("    " + f["label"] for f in related)
            event_html.append("<li>"+e(line)+linked_block(related,selection.lang)+"</li>")
        section(t("records"), "<ol>" + "".join(event_html) + "</ol>", event_text)
    if entries:
        numbered = bool(links) or len(entries) > 1
        section(t("files"), '<ul class="packet-files">' + "".join("<li>"+document_link(f,numbered)+"</li>" for f in entries) + "</ul>",
                [f["label"] if numbered else f["name"] for f in entries])
    replacements={"date":e(stamp),"name":e(name),"purpose":e(purpose),"sections":"".join(sections),"lang":e(selection.lang),"pageTitle":e(t("pageTitle")),"brand":"" if selection.lang=="en" else e(t("brand")),"packetTitle":e(t("title"))}
    html = re.sub(r"\{\{(date|name|purpose|sections|lang|pageTitle|brand|packetTitle)\}\}", lambda m: replacements[m[1]], LAYOUT["html"])
    if entries:
        html=html.replace("</style>",LAYOUT["files_css"]+"</style>",1)
    return html, "\n".join(lines)+"\n"


@router.post("/api/items/{item_id}/service-kit.zip")
def service_kit(item_id: str, selection: Selection, user=Depends(require_user)):
    uid = user["id"]
    _reserve_export(uid)
    handle = None
    try:
        with ExitStack() as opened:
            with closing(db.connection()) as c, c:
                c.execute("BEGIN")
                cols = ["name","updated_at",*selection.fields]
                if "price" in selection.fields:
                    cols.append("currency")
                row = c.execute(f"SELECT {','.join(cols)} FROM items WHERE id=? AND owner_id=?", (item_id,uid)).fetchone()
                if row is None:
                    raise Problem(404, "ITEM_NOT_FOUND")
                if row["updated_at"] != selection.expected_updated_at:
                    raise Problem(409, _CHANGED)
                pairs = [(translate("service.field."+k,selection.lang), str(row[k]) + (" " + row["currency"] if k=="price" else "")) for k in selection.fields if row[k] not in ("", None)]
                events = _rows(c,"item_events","id,date,kind,title",selection.event_ids,item_id,uid)
                files = _rows(c,"item_attachments","id,name,size,content_sha256",selection.attachment_ids,item_id,uid)
                edges = _selected_edges(c,item_id,uid,selection)
                root = items._storage_root(c)
                # Pin immutable originals before producing the archive. A concurrent removal
                # either fails the request here or leaves an already-opened file intact.
                docs = []
                for i, f in enumerate(files, 1):
                    try:
                        source = opened.enter_context((root/(f["id"]+".bin")).open("rb"))
                    except FileNotFoundError:
                        raise Problem(410,_MISSING) from None
                    if os.fstat(source.fileno()).st_size != f["size"]:
                        raise Problem(410,_MISSING)
                    docs.append((f"files/{i:02d}-"+safe_leaf(f["name"]), f["name"], source, f))
            entries = document_refs([(f["id"],n,p) for p,n,_,f in docs],selection.lang)
            html, plain = _documents(row["name"],selection,pairs,events,entries,selected_links(edges,entries))
            handle = tempfile.TemporaryFile(mode="w+b")
            with zipfile.ZipFile(handle,"w",compression=zipfile.ZIP_STORED) as archive:
                archive.writestr("index.html",html)
                archive.writestr("request.txt",plain.encode("utf-8-sig"))
                for path,_,source,f in docs:
                    with archive.open(path,"w") as member:
                        items.copy_original(source,member,f["size"],f["content_sha256"])
        return _ExportResponse(handle,uid,filename="Foliorill-service-kit.zip",language=selection.lang)
    except BaseException:
        _finish_export(uid,handle)
        raise
