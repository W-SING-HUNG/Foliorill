"""Read the produced ZIP as an offline reader does, for both server implementations."""
import io
import json
import sys
import zipfile
from html.parser import HTMLParser
from urllib.parse import unquote


class EventLinks(HTMLParser):
    """Collect direct history rows and the local file links nested inside each row."""
    def __init__(self):
        super().__init__()
        self.rows = []
        self.hrefs = []
        self.anchors = []
        self.in_anchor = False
        self.heading = ""
        self.heading_open = False
        self.depth = 0
        self.history = False

    def handle_starttag(self, tag, attrs):
        if tag == "h2":
            self.heading, self.heading_open = "", True
        if self.history and tag == "li":
            if self.depth == 0:
                self.rows.append([])
            self.depth += 1
        if tag == "a":
            href = unquote(dict(attrs)["href"])
            self.hrefs.append(href)
            self.anchors.append("")
            self.in_anchor = True
            if self.history and self.depth:
                self.rows[-1].append(href)

    def handle_data(self, data):
        if self.heading_open:
            self.heading += data
        if self.in_anchor:
            self.anchors[-1] += data

    def handle_endtag(self, tag):
        if tag == "h2":
            self.heading_open = False
            self.history = any(s in self.heading for s in ("Service records", "Related records", "相关记录", "售后记录"))
        if tag == "a":
            self.in_anchor = False
        if tag == "li" and self.history:
            self.depth -= 1
        if tag == "section":
            self.history, self.depth = False, 0


def verify(raw, spec):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        assert z.testzip() is None
        assert len(z.namelist()) == len(set(z.namelist()))
        expected = {p: content.encode("ascii") for p, content in spec["originals"].items()}
        assert {p:z.read(p) for p in z.namelist() if p.startswith("files/")} == expected
        html = z.read("index.html").decode("utf-8")
        parser = EventLinks()
        parser.feed(html)
        assert len(parser.rows) == len(spec["event_links"])
        for n,(actual,expected_links) in enumerate(zip(parser.rows,spec["event_links"])):
            assert actual == expected_links, (n,actual,expected_links)
        if "all_links" in spec:
            assert parser.hrefs == spec["all_links"], "Unexpected, missing or duplicated link"
        if "file_labels" in spec:
            labels = spec["file_labels"]
            record_links = [path for row in spec["event_links"] for path in row]
            assert parser.hrefs == record_links + list(expected), "Each chosen original must retain its exact ZIP path"
            if labels:
                assert parser.anchors[-len(labels):] == labels, (parser.anchors[-len(labels):], labels)
        if spec["type"] == "service":
            assert set(z.namelist()) == {"index.html", "request.txt", *expected}
            plain_bytes=z.read("request.txt")
            txt=plain_bytes.decode("utf-8-sig")
            assert plain_bytes == txt.encode("utf-8-sig") and not txt.startswith("\ufeff")
            if spec.get("file_labels"):
                labels=spec["file_labels"]
                assert txt.splitlines()[-len(labels):] == labels, "Plain and HTML lists must identify the same originals"
            for hidden in spec["hidden"]:
                assert hidden not in html and hidden not in txt, hidden
            if spec["event_links"] and any(spec["event_links"]):
                assert spec["heading"] in txt
                for line in spec["labels"]:
                    assert line in txt
                assert spec["ordered_text"] in txt, "Selected record and original text sequence differs"
                if "all_links" in spec:
                    lines=txt.splitlines()
                    assert lines.count("  "+spec["heading"]) == len(spec["event_links"])
                    assert sum(line.startswith("    File ") for line in lines) == sum(map(len,spec["event_links"]))
            else:
                assert spec["heading"] not in html and spec["heading"] not in txt
        else:
            members={"index.html","inventory.json","item.csv","timeline.csv",*expected}
            if spec["sidecar"] is not None:
                members.add("relationships.json")
            assert set(z.namelist()) == members
            inventory = json.loads(z.read("inventory.json"))
            assert inventory["format"] == "foliorill.inventory.v1" and inventory["item"] == spec["item"]
            assert not any("attachment_ids" in e for e in inventory["item"]["events"])
            if spec["sidecar"] is None:
                assert "relationships.json" not in z.namelist()
            else:
                assert json.loads(z.read("relationships.json")) == spec["sidecar"]


def verify_packet(raw, fixture, event_ids, file_ids, lang, *, enabled=True, private=False, graph=None):
    """A, B and C are distinct originals. Both A and B have identical display names."""
    item, docs, events = fixture["item"], fixture["docs"], fixture["events"]
    d = [x["id"] for x in docs]
    e = [x["id"] for x in events]
    assert len(set(d)) == 4 and len(set(e)) == 3
    assert docs[0]["name"] == docs[1]["name"]
    edges = graph if graph is not None else {e[0]:[d[0], d[1], d[2]], e[1]:[d[1]], e[2]:[d[0]]}
    names = {x["id"]: x["name"] for x in docs}
    files = {fid:f"files/{n:02d}-"+names[fid] for n, fid in enumerate(file_ids,1)}
    body = {x["id"]:f"%PDF-1.4\n% Archive {n}\n%%EOF\n" for n,x in enumerate(docs)}
    selected = {eid:[fid for fid in file_ids if enabled and fid in edges.get(eid,[])] for eid in event_ids}
    heading = "Linked documents" if lang == "en" else "关联凭证"
    labels = {fid:("File" if lang == "en" else "文件")+f" {n:02d} · {names[fid]}" for n,fid in enumerate(file_ids,1)}
    spec={"type":"private" if private else "service", "item":item,"originals":{path:body[fid] for fid,path in files.items()},
          "event_links":[[files[fid] for fid in ids] for ids in selected.values()],"heading":heading}
    numbered = len(file_ids)>1 or any(selected.values())
    spec["file_labels"]=[labels[fid] if numbered else names[fid] for fid in file_ids]
    if private:
        seen={fid for ids in selected.values() for fid in ids}
        spec["sidecar"]={"format":"foliorill.item-relationships.v1",
            "events":[{"id":eid,"attachment_ids":ids} for eid,ids in selected.items() if ids],
            "attachments":[{"id":fid,"entry":files[fid]} for fid in file_ids if fid in seen]} if seen else None
    else:
        # No private field, hidden identifiers, omitted metadata or archive/whole-item ordinal.
        spec["hidden"]=[item["id"], *d, *e, "PRIVATE-SERIAL", "PRIVATE-PASSPORT", "PRIVATE-NOTES", "Same name", "同名",
                        "relationships.json","foliorill.item-relationships",
                        *[rec["title"] for rec in events if rec["id"] not in event_ids],
                        *[n for fid,n in names.items() if fid not in file_ids and n not in {names[f] for f in file_ids}]]
        spec["labels"]=list(labels.values())

        # Read each disclosed list in its exact record context, even in the text version.
        rows=[]
        for eid, ids in selected.items():
            row=next(r for r in events if r["id"]==eid)
            rows.append(f"{row['date']} · "+("Repair" if lang=="en" else "维修")+" · "+row["title"])
            if ids:
                rows+=["  "+heading,*["    "+labels[fid] for fid in ids]]
        spec["ordered_text"]="\n".join(rows)
    verify(raw,spec)


def verify_maximum(raw, item, originals, private):
    """Use the pre-existing capacity fixture's 500 records and 12 real R2 originals."""
    assert len(item["events"]) == 500 and len(item["attachments"]) == 12
    event_ids = [e["id"] for e in item["events"]]
    document_ids = [f["id"] for f in item["attachments"]]
    assert len(set(event_ids)) == 500 and len(set(document_ids)) == 12
    assert len(set(originals.values())) == 12 and set(originals) == set(document_ids)
    # The service request intentionally reverses document order. Report order stays private detail order.
    ordered_ids = document_ids if private else list(reversed(document_ids))
    # The synthetic source name is 185 A's followed by "#&%.pdf"; the ZIP member
    # keeps the first 116 A's and its extension within the existing 120-byte budget.
    label = "A" * 185 + "#&%.pdf"
    assert all(f["name"] == label for f in item["attachments"])
    paths = {fid:f"files/{n:02d}-" + "A" * 116 + ".pdf" for n,fid in enumerate(ordered_ids,1)}
    labels = [f"File {n:02d} · {label}" for n in range(1,13)]
    spec = {"type":"private" if private else "service",
            "item":item, "originals":{paths[fid]:originals[fid] for fid in ordered_ids},
            "event_links":[list(paths.values()) for _ in event_ids],
            "all_links":list(paths.values())*501,
            "heading":"Linked documents"}
    if private:
        spec["sidecar"] = {"format":"foliorill.item-relationships.v1",
                           "events":[{"id":eid,"attachment_ids":ordered_ids} for eid in event_ids],
                           "attachments":[{"id":fid,"entry":paths[fid]} for fid in ordered_ids]}
    else:
        assert all((e["date"],e["kind"],e["title"]) == ("2026-11-13","维修","Same record") for e in item["events"])
        line = ["2026-11-13 · Repair · Same record", "  Linked documents", *("    "+f for f in labels)]
        spec.update(hidden=[item["id"],*event_ids,*document_ids],labels=labels,
                    ordered_text="\n".join(line*500))
    # This checks each individual href at its record, each exact original byte stream,
    # the complete plain-text sequence, and the entire private JSON relationship graph.
    verify(raw,spec)


if __name__ == "__main__":
    args=json.loads(sys.argv[1])
    if args.pop("maximum", False):
        verify_maximum(sys.stdin.buffer.read(), **args)
    else:
        verify_packet(sys.stdin.buffer.read(), **args)
