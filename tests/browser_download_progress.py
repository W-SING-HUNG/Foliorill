"""Slow, progressing downloads finish; a stalled download cannot hang the workspace."""
from __future__ import annotations

import asyncio
import hashlib
import io
import os
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from PIL import Image
from playwright.sync_api import expect, sync_playwright

from browser_workspace import isolated_server


async def paced_response(scope, receive, send):
    from app.main import app
    gate=Path(os.environ["FOLIORILL_TEST_DOWNLOAD_GATE"])
    path=scope.get("path","")
    match=(scope.get("method")=="GET" and ("/attachments/" in path or path=="/api/calendar.ics")) or path.endswith("/service-kit.zip")
    if scope.get("type")=="http" and match and gate.exists():
        mode=gate.read_text();gate.unlink()
        split=False
        async def paced(message):
            nonlocal split
            if mode=="empty":
                if message["type"]=="http.response.start":
                    headers=[(k,v) for k,v in message.get("headers",()) if k.lower()!=b"content-length"]
                    return await send({**message,"headers":headers+[(b"content-length",b"0")]})
                if message["type"]=="http.response.body":
                    return await send({**message,"body":b""})
            body=message.get("body",b"")
            if message["type"]!="http.response.body" or len(body)<8 or split:
                return await send(message)
            split=True
            # Stream the original bytes including its real response metadata.
            for n in range(4):
                await send({**message,"body":body[len(body)*n//4:len(body)*(n+1)//4],
                            "more_body":n<3 or message.get("more_body",False)})
                if n<3:await asyncio.sleep(4 if mode=="stall" else .65)
        return await app(scope,receive,paced)
    return await app(scope,receive,send)


def run(browser,origin,gate):
    ctx=browser.new_context(viewport={"width":390,"height":844},locale="zh-CN",has_touch=True,accept_downloads=True)
    try:
        with io.BytesIO() as out:
            Image.new("RGB",(100,200),"#baac20").save(out,format="PNG")
            data=out.getvalue()
        assert ctx.request.post(origin+"/api/auth/register",data={
            "name":"档案持有人","email":uuid4().hex[:12]+"@example.test","password":"A camera beside a picture 73!"}).status==201
        item=ctx.request.post(origin+"/api/items",data={"name":"胶片相机","warranty_until":"2028-01-01"}).json()["item"]
        path="/api/items/"+item["id"]
        assert ctx.request.post(origin+path+"/attachments",multipart={
            "file":{"name":"原始购买凭证.png","mimeType":"image/png","buffer":data}}).status==201
        page=ctx.new_page();page.set_default_timeout(10000)
        # Only accelerate this download's production timeout, not other browser timers.
        page.add_init_script("""{
          const original=setTimeout.bind(window);
          window.setTimeout=(fn,ms,...args)=>original(fn,
             window.acceleratedDownload && (ms===25000||ms===120000) ?1500:ms,...args);
          // Capture the actual blob the unmodified receipt reader passes to the browser.
          // A direct blob-URL fetch is blocked by the application's content security policy.
          const make=URL.createObjectURL.bind(URL), revoke=URL.revokeObjectURL.bind(URL);
          window.observedBlobs=new Map();
          URL.createObjectURL=blob=>{const url=make(blob);window.observedBlobs.set(url,blob);return url;};
          URL.revokeObjectURL=url=>{window.observedBlobs.delete(url);return revoke(url);};
        }""")
        page.goto(origin+"/app#item/"+item["id"])
        expect(page.get_by_role("heading",name="胶片相机")).to_be_visible()
        def slow(mode="slow"):
            gate.write_text(mode);page.evaluate("window.acceleratedDownload=true")
        def normal():
            page.evaluate("window.acceleratedDownload=false")
        def verify_image(selector):
            photo=page.locator(selector)
            expect(photo).to_be_visible(timeout=8000)
            photo.evaluate("img=>img.decode()")
            read=photo.evaluate("async img=>Array.from(new Uint8Array(await window.observedBlobs.get(img.src).arrayBuffer()))")
            assert hashlib.sha256(bytes(read)).digest()==hashlib.sha256(data).digest()
        def close_reader():
            page.locator("#dialog .dfoot [data-act=close]").click()
            expect(page.locator("#dialog")).not_to_be_visible()
        slow()
        page.locator(".receipt-peek").first.click()
        verify_image(".receipt-image img")
        normal();close_reader()
        # A genuine idle body ends with a read error and can be opened again.
        slow("stall");page.locator(".receipt-peek").first.click()
        expect(page.locator(".reader-stage")).to_contain_text("连接超时",timeout=4500)
        normal();close_reader()
        slow()
        page.locator(".receipt-peek").first.click()
        verify_image(".receipt-image img")
        normal();close_reader()
        page.get_by_role("link",name="制作售后资料单").click()
        expect(page.get_by_role("heading",name="制作售后资料单")).to_be_visible()
        choice=page.locator("#case-editor label").filter(has_text="原始购买凭证.png")
        choice.locator("input").check()
        slow()
        page.get_by_role("button",name="查看凭证：原始购买凭证.png").click()
        verify_image("#case-lightbox img")
        normal();page.keyboard.press("Escape")
        expect(page.locator("#case-lightbox")).not_to_be_visible()
        page.locator(".case-small-nav [data-view-to=proof]").click()
        slow()
        with page.expect_download(timeout=10000) as package:
            page.locator('[data-case="download"]').click()
        normal()
        with zipfile.ZipFile(package.value.path()) as z:
            originals=[name for name in z.namelist() if name.startswith("files/")]
            assert len(originals)==1 and z.read(originals[0])==data
        empty_downloads=[]
        page.on("download",lambda d:empty_downloads.append(d))
        slow("empty");page.locator('[data-case="download"]').click()
        expect(page.locator("#case-message")).to_contain_text("未收到完整文件")
        normal();assert not empty_downloads
        # Verify both the response media type and native download of the calendar still work.
        page.goto(origin+"/app")
        page.locator('[data-act="calendar"]').first.click()
        expect(page.locator("#cal-status")).to_be_visible()
        slow()
        with page.expect_download(timeout=10000) as calendar:
            page.locator('[data-act="calendar-download"]').click()
        normal()
        ics=Path(calendar.value.path()).read_text(encoding="utf-8")
        assert "BEGIN:VCALENDAR" in ics and "END:VCALENDAR" in ics and "胶片相机" in ics
        # Switch account while the real original is being downloaded. Old content must not reappear.
        page.goto(origin+"/app#item/"+item["id"])
        account=ctx.new_page();account.goto(origin+"/account")
        expect(account.get_by_role("button",name="退出登录")).to_be_visible()
        slow();page.locator(".receipt-peek").first.click()
        for _ in range(30):
            if not gate.exists():break
            page.wait_for_timeout(50)
        assert not gate.exists()
        account.get_by_role("button",name="退出登录").click()
        expect(page.get_by_role("heading",name="请重新打开物品库")).to_be_visible()
        page.wait_for_timeout(2100)
        expect(page.locator(".receipt-image img")).to_have_count(0)
        expect(page.get_by_text("原始购买凭证.png",exact=True)).to_have_count(0)
        print("PASS: progressing original and service ZIP remain byte-exact, calendar opens, idle read stops, logout clears",flush=True)
    finally:
        ctx.close()


def offline_item_archive(browser,origin):
    # Open the real portable document without the app or a network connection.
    context=browser.new_context(locale="zh-CN",accept_downloads=True)
    try:
        api=context.request
        assert api.post(origin+"/api/auth/register",data={"name":"林禾","email":f"portable-{uuid4().hex}@example.test","password":"Private sample phrase 2026!"}).ok
        name="便携相机 {{attachments}}"
        item=api.post(origin+"/api/items",data={"name":name,"model":"P-01","serial":"ID-"+"9876543210"*12}).json()["item"]
        path=origin+"/api/items/"+item["id"]
        title="ServiceOrderRepairNumber"+"0123456789"*7
        filename="ElectronicReceipt20261231"+"1234567890"*7+".pdf"
        blob=b"%PDF-1.4\nPortable sample\n%%EOF"
        assert api.post(path+"/events",data={"title":title,"kind":"维修","date":"2026-12-30"}).ok
        assert api.post(path+"/attachments",multipart={"file":{"name":filename,"mimeType":"application/pdf","buffer":blob}}).ok
        response=api.get(path+"/export.zip");assert response.ok
        with TemporaryDirectory() as temp,zipfile.ZipFile(io.BytesIO(response.body())) as z:
            report=Path(temp)/"index.html";report.write_bytes(z.read("index.html"))
            page=context.new_page();urls=[];page.on("request",lambda req:urls.append(req.url))
            page.route("http://**/*",lambda r:r.abort());page.route("https://**/*",lambda r:r.abort())
            page.goto(report.as_uri())
            expect(page.get_by_role("heading",name=name)).to_be_visible()
            expect(page.locator("li b")).to_have_text(title)
            link=page.get_by_role("link",name=filename);expect(link).to_be_visible()
            from urllib.parse import unquote
            assert z.read(unquote(link.get_attribute("href")))==blob
            for width,height in ((320,650),(390,844),(820,1180),(1440,900)):
                page.set_viewport_size({"width":width,"height":height})
                for media in ("screen","print"):
                    page.emulate_media(media=media)
                    assert page.evaluate("""() => document.documentElement.scrollWidth<=innerWidth+1 &&
                        [...document.querySelectorAll('dd,li b,li a')].every(el=>{
                          const box=el.getBoundingClientRect();
                          return box.left>=-1&&box.right<=innerWidth+1&&el.scrollWidth<=el.clientWidth+1;})"""),(width,media)
            assert not any(u.startswith(("http:","https:")) for u in urls)
    finally:context.close()


if __name__=="__main__":
    with TemporaryDirectory() as t:
        gate=Path(t)/"mode"
        env={"PYTHONPATH":str(Path(__file__).resolve().parent),"FOLIORILL_TEST_DOWNLOAD_GATE":str(gate)}
        with isolated_server(application="browser_download_progress:paced_response",extra_env=env) as origin,sync_playwright() as pw:
            engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
            exe=os.environ.get({"chromium":"CHROMIUM_EXECUTABLE","webkit":"WEBKIT_EXECUTABLE"}[engine])
            with getattr(pw,engine).launch(headless=True,**({"executable_path":exe} if exe else {})) as browser:
                run(browser,origin,gate)
                offline_item_archive(browser,origin)
