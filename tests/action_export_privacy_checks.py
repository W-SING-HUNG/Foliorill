"""Inspect actual offline ZIPs without trusting client-side previews."""
import hashlib
import io
import json
import re
import sys
import zipfile

from relationship_export_checks import verify


def absent(text, forbidden):
    for marker in forbidden:
        if marker:
            assert marker not in text, f"Private action marker disclosed: {marker}"


def calendar_projection(raw, forbidden):
    text = raw.decode("utf-8")
    # Unfold standards-compliant lines so a long title cannot hide a disclosure.
    text = text.replace("\r\n ", "").replace("\r\n\t", "")
    absent(text, forbidden)
    blocks = text.split("BEGIN:VEVENT\r\n")[1:]
    return [tuple(line for line in block.split("END:VEVENT",1)[0].split("\r\n")
                  if line and not line.startswith(("DTSTAMP:", "LAST-MODIFIED:")))
            for block in blocks]


def verify_action_bundle(raw, item, graph_item, originals, forbidden, lang, private,
                         event_ids=None, file_ids=None, include_relationships=True):
    by_event={r["id"]:r for r in graph_item["events"]}
    by_file={r["id"]:r for r in item["attachments"]}
    event_ids=[r["id"] for r in item["events"]] if private else event_ids
    file_ids=[r["id"] for r in item["attachments"]] if private else file_ids
    paths={fid:f"files/{n:02d}-"+by_file[fid]["name"] for n,fid in enumerate(file_ids,1)}
    linked={eid:[fid for fid in file_ids if include_relationships and fid in by_event[eid]["attachment_ids"]] for eid in event_ids}
    labels={fid:("File" if lang=="en" else "文件")+f" {n:02d} · "+by_file[fid]["name"] for n,fid in enumerate(file_ids,1)}
    heading="Linked documents" if lang=="en" else "关联凭证"
    spec={"type":"private" if private else "service","item":item,
          "originals":{paths[fid]:originals[fid] for fid in file_ids},
          "event_links":[[paths[fid] for fid in ids] for ids in linked.values()],
          "heading":heading}
    if private:
        included={fid for ids in linked.values() for fid in ids}
        spec["sidecar"]={"format":"foliorill.item-relationships.v1",
            "events":[{"id":eid,"attachment_ids":ids} for eid,ids in linked.items() if ids],
            "attachments":[{"id":fid,"entry":paths[fid]} for fid in file_ids if fid in included]} if included else None
    else:
        spec["hidden"]=[*forbidden,item["id"],*by_file,*by_event,
                         *[e["notes"] for e in by_event.values() if e["notes"]],
                         *[e["title"] for e in by_event.values() if e["id"] not in event_ids]]
        spec["labels"]=list(labels.values())
        text=[]
        for eid,ids in linked.items():
            r=by_event[eid]
            text.append(" · ".join([r["date"],"Repair" if lang=="en" else "维修",r["title"]]))
            if ids:
                text.extend(["  "+heading,*["    "+labels[fid] for fid in ids]])
        spec["ordered_text"]="\n".join(text)
    verify(raw,spec)
    # Scan every member's complete bytes, not merely the visible summary.
    fingerprints={}
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if not private:
            plain=z.read("request.txt").decode("utf-8")
            for eid in event_ids:
                assert by_event[eid]["title"] in plain
        for name in z.namelist():
            absent(name,forbidden)
            content=z.read(name)
            absent(content.decode("utf-8"),forbidden)
            if name=="inventory.json":
                normalized=json.loads(content)
                normalized.pop("exported_at")
                normalized["item"].pop("updated_at")
                content=json.dumps(normalized,ensure_ascii=False,sort_keys=True).encode()
            elif name in ("index.html","request.txt"):
                # Clock-driven preparation day is legal to change at midnight.
                # Ignore only this exact header date, never a record/date body.
                content=re.sub(rb"(Prepared on: |Item record .*? Prepared on <time>|"+re.escape("整理日期：".encode())+rb"|"+re.escape("物品档案 · 整理于 <time>".encode())+rb")\d{4}-\d{2}-\d{2}",
                               rb"\1<prepared-date>",content,count=1)
            fingerprints[name]=hashlib.sha256(content).hexdigest()
    return fingerprints


if __name__ == "__main__":
    print(json.dumps(verify_action_bundle(sys.stdin.buffer.read(), **json.loads(sys.argv[1])),sort_keys=True))
