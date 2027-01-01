"""Offline document references. Numbers are local to one ZIP, never object identities."""
from html import escape
from urllib.parse import quote

from .i18n import translate


def document_refs(files, lang):
    """Input is the exact ordered set of (id, original name, safe ZIP member)."""
    return [{
        "id": fid, "name": name, "path": path, "href": quote(path, safe="/"),
        "label": translate("documents.report.file_ref", lang, number=f"{i:02d}", name=name),
    } for i, (fid, name, path) in enumerate(files, 1)]


def selected_links(rows, files):
    """Group the SQL intersection in packet-file order, not database ID order."""
    by_event = {}
    for row in rows:
        by_event.setdefault(row["event_id"], set()).add(row["attachment_id"])
    return {eid: [f for f in files if f["id"] in ids] for eid, ids in by_event.items()}


def document_link(file, numbered):
    return '<a href="' + escape(file["href"]) + '">' + escape(file["label"] if numbered else file["name"]) + '</a>'


def linked_block(files, lang):
    if not files:
        return ""
    title = escape(translate("documents.report.linked", lang))
    return '<div class="linked-files"><span>' + title + '</span><ul>' + "".join(
        "<li>" + document_link(f, True) + "</li>" for f in files
    ) + "</ul></div>"


def relationship_index(links, files):
    """Private sidecar; keys resolve to inventory.json IDs and exact ZIP members."""
    referenced = {f["id"] for selected in links.values() for f in selected}
    return {
        "format": "foliorill.item-relationships.v1",
        "events": [{"id": eid, "attachment_ids": [f["id"] for f in selected]}
                   for eid, selected in links.items() if selected],
        "attachments": [{"id": f["id"], "entry": f["path"]} for f in files if f["id"] in referenced],
    }
