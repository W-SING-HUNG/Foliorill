"""Actual CSV, report and original-byte assertions shared by both deployments."""
import base64
import csv
import io
import json
import sys
import zipfile
from html import unescape
from urllib.parse import quote

FIELDS="name category brand model purchased_on return_until warranty_until merchant currency price serial notes archived_at".split()
GUARDED={"brand","model","merchant","serial","notes"}
VALUES={"name":"Legacy\u2028case\u2029with\x91control","category":"'literal","brand":"\ufeff=1+1",
        "model":"\x85+1+1","merchant":"\ufeff-1+1","serial":"\x85@serial",
        "notes":"\ufeff-private item note","return_until":"2098-11-03","warranty_until":"2098-12-03"}
EVENT={"date":"2026-12-01","kind":"\x85@type","title":"\ufeff=History","notes":"\x85+private record note"}
NAME="Repair\u2028scan\u2029page.png"
ORIGINAL=base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAABIAAAAVCAIAAADEqSm4AAAAHElEQVR4nGPUTahmIB0wkaFnVNuotlFto9rQAQAIRwEyaXJGCQAAAABJRU5ErkJggg==")+b"\0historical tail\xff\xd9\0"

def rows(raw):
    return list(csv.reader(io.StringIO(raw.decode("utf-8-sig"),newline="")))

def verify(raw,kind,lang,item,graph=None):
    if kind=="inventory":
        parsed=rows(raw);assert len(parsed)==2 and len(parsed[0])==len(parsed[1])==14 and parsed[1][-1]=="Foliorill CSV 1"
        for key,actual in zip(FIELDS,parsed[1]):
            original="" if item[key] is None else str(item[key])
            expected="'"+original if key in GUARDED or key=="category" else original
            assert actual==expected,(key,repr(actual),repr(expected))
        return
    if kind=="calendar":
        unfolded=raw.decode().replace("\r\n ","")
        assert unfolded.count("BEGIN:VEVENT\r\n")==2
        assert unfolded.count("SUMMARY:"+item["name"]+" · ")==2
        assert "PLAN-PRIVATE-" not in unfolded and "private item note" not in unfolded
        assert "private record note" not in unfolded and item["brand"] not in unfolded
        return
    entry="files/01-"+NAME
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        assert z.testzip() is None and z.read(entry)==ORIGINAL
        assert len(z.namelist())==len(set(z.namelist()))
        html=unescape(z.read("index.html").decode())
        assert item["name"] in html and item["brand"] in html and EVENT["title"] in html
        assert quote(entry,safe="/") in html and NAME in html and "PLAN-PRIVATE-" not in html
        if kind=="private":
            assert set(z.namelist())=={"index.html","inventory.json","item.csv","timeline.csv","relationships.json",entry}
            inventory=json.loads(z.read("inventory.json"))
            assert inventory["format"]=="foliorill.inventory.v1" and inventory["item"]==item
            labels={"en":{"category":"Category","brand":"Brand","model":"Model","merchant":"Seller","serial":"Serial number","notes":"Notes"},
                    "zh-CN":{"category":"类别","brand":"品牌","model":"型号","merchant":"购买渠道","serial":"序列号","notes":"备注"}}[lang]
            report=dict(rows(z.read("item.csv"))[1:])
            assert report[labels["category"]]==item["category"]  # old item.csv does not double a literal apostrophe
            assert all(report[labels[k]]=="'"+item[k] for k in GUARDED)
            assert rows(z.read("timeline.csv"))[1:]==[[EVENT["date"],"'"+EVENT["kind"],"'"+EVENT["title"],"'"+EVENT["notes"]]]
            assert json.loads(z.read("relationships.json"))==graph
            assert item["notes"] in html and EVENT["notes"] in html
        else:
            assert set(z.namelist())=={"index.html","request.txt",entry}
            plain=z.read("request.txt").decode()
            for value in (item["name"],item["brand"],EVENT["title"],EVENT["kind"],NAME):
                assert value in plain and value in html
            for marker in ("private item note","private record note","PLAN-PRIVATE-",item["serial"],item["id"]):
                assert marker not in plain and marker not in html

if __name__=="__main__":
    verify(sys.stdin.buffer.read(),**json.loads(sys.argv[1]))
