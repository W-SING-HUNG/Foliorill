"""Measure a foreground collection check on a fixed 1,000-item household.

Run: python tests/benchmark_collection_refresh.py
Uses Chromium, a temporary local server and synthetic records. Output includes
first-read bytes and five samples at a fixed network rate. The measured interval
ends when the page has processed its collection and requests the action summary;
it is not an estimate of hardware performance or total page-load time.
"""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server


def readings():
    with TemporaryDirectory() as folder, isolated_server(extra_env={"FOLIORILL_DATA":folder}) as origin, sync_playwright() as playwright:
        exe=os.environ.get("CHROMIUM_EXECUTABLE")
        browser=playwright.chromium.launch(headless=True,**({"executable_path":exe} if exe else {}))
        try:
            ctx=browser.new_context(viewport={"width":390,"height":844},has_touch=True,locale="en-US")
            result=ctx.request.post(origin+"/api/auth/register",data={"name":"Household","email":"owner@example.test","password":"Private local materials 2027!"})
            assert result.ok,result.text()
            owner=result.json()["user"]["id"]
            with sqlite3.connect(Path(folder)/"foliorill.sqlite3") as db:
                db.executemany("""INSERT INTO items(id,owner_id,name,brand,category,model,purchased_on,merchant,currency,price,serial,notes,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",(
                        (f"{i:032x}",owner,f"家用物品 {i:04d}","Camera","电子设备",f"A-{i}","2026-05-04","器材商店","CNY","123.45","private","private notes","2026-08-01T08:00:00.000000Z","2026-12-19T08:00:00.000000Z") for i in range(1000)))
            page=ctx.new_page()
            def listing(response):return response.url==origin+"/api/items" and response.request.method=="GET"
            with page.expect_response(listing) as initial:
                page.goto(origin+"/app")
            expect(page.locator(".item-card").first).to_be_visible()
            first=initial.value
            assert first.status==200 and len(first.json()["items"])==1000
            raw=first.body()
            cdp=ctx.new_cdp_session(page);cdp.send("Network.enable")
            cdp.send("Network.emulateNetworkConditions",{"offline":False,"latency":150,"downloadThroughput":128000,"uploadThroughput":256000,"connectionType":"cellular3g"})
            samples=[]
            for _ in range(5):
                start=perf_counter()
                with page.expect_request(lambda req:req.url.startswith(origin+"/api/items/next-actions?"),timeout=15000):
                    with page.expect_response(listing,timeout=15000) as found:
                        page.evaluate("window.dispatchEvent(new Event('focus'))")
                elapsed=round((perf_counter()-start)*1000,1)
                response=found.value
                assert response.status in (200,304),response.status
                if response.status==200:assert response.body()==raw
                samples.append({"status":response.status,"body_bytes":0 if response.status==304 else len(raw),"processed_ms":elapsed})
                page.wait_for_timeout(700)
            return {"items":1000,"first_bytes":len(raw),"first_sha256":hashlib.sha256(raw).hexdigest(),
                    "download_bytes_per_second":128000,"latency_ms":150,"runs":samples,"median_ms":median(row["processed_ms"] for row in samples)}
        finally:browser.close()


if __name__=="__main__":
    print(json.dumps(readings(),indent=2))
