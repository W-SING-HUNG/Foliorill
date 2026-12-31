"""A lost response must not duplicate an item or after-purchase service record."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from browser_workspace import isolated_server


async def held_response(scope, receive, send):
    """Deliver real response headers and one byte of a committed response, then pause."""
    from app.main import app
    path=scope.get("path","")
    if scope.get("type")=="http" and scope.get("method")=="POST" and (path=="/api/items" or path.endswith("/events")):
        gate = Path(os.environ["FOLIORILL_TEST_CREATION_GATE"])
        before_create=gate.with_name("before-create")
        if path=="/api/items" and before_create.exists():
            before_create.unlink()
            # A slow arrival must not be mistaken for the existing same-name card.
            await asyncio.sleep(1)
        if gate.exists():
            gate.unlink()
            async def slow(message):
                body = message.get("body",b"")
                if message["type"]=="http.response.body" and body and not message.get("more_body"):
                    await send({**message,"body":body[:1],"more_body":True})
                    await asyncio.sleep(6)
                    await send({**message,"body":body[1:]})
                else:
                    await send(message)
            return await app(scope,receive,slow)
    return await app(scope,receive,send)


def run(browser, origin, gate):
    ctx=browser.new_context(viewport={"width":390,"height":844},locale="zh-CN",has_touch=True)
    try:
        page=ctx.new_page()
        # Only shorten the 25-second request timer; use the real browser AbortController and HTTP stream.
        page.add_init_script("""{
          const original=window.setTimeout.bind(window);
          window.setTimeout=(fn,ms,...args)=>{
            if(ms===25000 && window.shortNextWriteTimeout){
              window.shortNextWriteTimeout=false;return original(fn,1200,...args);
            }
            return original(fn,ms,...args);
          };
        }""")
        registered=ctx.request.post(origin+"/api/auth/register",data={
            "name":"物品持有人","email":uuid4().hex[:12]+"@example.test","password":"A blue camera on a shelf 42!"})
        assert registered.status==201
        page.goto(origin+"/app")
        def open_form(name):
            page.locator("[data-act=add]").first.click()
            inp=page.locator("#modal-form [name=name]");inp.fill(name)
            return inp
        def write():
            page.locator("#modal-form [type=submit]").click()
        def items():
            return ctx.request.get(origin+"/api/items").json()["items"]
        def detail_id(tab,name):
            expect(tab.locator(".detail-hero").get_by_role("heading",name=name,exact=True,level=1)).to_be_visible()
            fragment=urlsplit(tab.url).fragment
            assert fragment.startswith("item/")
            return unquote(fragment.removeprefix("item/"))
        def hold_next_write():
            gate.touch()
            page.evaluate("window.shortNextWriteTimeout=true")
        def lost(name):
            inp=open_form(name);hold_next_write()
            page.locator("#modal-form [type=submit]").focus();page.keyboard.press("Enter")
            expect(page.get_by_role("button",name="确认保存结果")).to_be_enabled(timeout=4500)
            expect(page.get_by_role("button",name="确认保存结果")).to_be_focused()
            expect(page.locator("#modal-form .dbody")).to_have_attribute("tabindex","0")
            expect(inp).to_be_disabled()
            expect(page.locator("#form-error")).to_contain_text("暂未收到保存结果")
        title="新版收音机"
        lost(title)
        first=items();assert [i["name"] for i in first]==[title]
        assert ctx.request.patch(origin+"/api/items/"+first[0]["id"],data={"model":"别处已校对"}).ok
        write()
        assert detail_id(page,title)==first[0]["id"]
        assert len(items())==1 and items()[0]["model"]=="别处已校对"
        page.locator("a.back").click()
        lost("窗前音箱")
        page.get_by_role("button",name="取消",exact=True).click()
        expect(page.locator("#discard-panel")).to_contain_text("保存结果尚未确认")
        page.locator("[data-act=keep]").click()
        expect(page.get_by_role("button",name="确认保存结果")).to_be_focused()
        page.get_by_role("button",name="取消",exact=True).click()
        page.locator("[data-act=discard]").click()
        expect(page.locator("#results .group-heading")).to_contain_text("2 件")
        previous=items();assert len(previous)==2
        previous_ids={i["id"] for i in previous}
        # A new form has a new intent, even when an identically named item already exists.
        open_form(title)
        page.locator("#modal-form [name=purchased_on]").fill("2026-12-12")
        page.locator("#modal-form [name=warranty_until]").fill("2026-01-01")
        write()
        expect(page.locator("#form-error")).to_be_visible()
        expect(page.locator("#modal-form [name=warranty_until]")).to_be_enabled()
        page.locator("#modal-form [name=warranty_until]").fill("2028-01-01")
        before_create=gate.with_name("before-create")
        before_create.touch();write()
        created_id=detail_id(page,title)
        assert not before_create.exists()
        current=items();assert len(current)==3 and sum(i["name"]==title for i in current)==2
        current_ids={i["id"] for i in current}
        assert created_id not in previous_ids and current_ids==previous_ids|{created_id}
        created=next(i for i in current if i["id"]==created_id)
        assert created["purchased_on"]=="2026-12-12" and created["warranty_until"]=="2028-01-01"
        # Failure before the request reaches the server is safe to retry too.
        page.locator("a.back").click()
        open_form("未送达的相机")
        page.route("**/api/items",lambda route:route.abort(),times=1)
        write();expect(page.get_by_role("button",name="确认保存结果")).to_be_enabled();assert len(items())==3
        write();service_item=detail_id(page,"未送达的相机")
        current=items();assert len(current)==4
        assert service_item==next(i["id"] for i in current if i["name"]=="未送达的相机")
        # Record two intentional identical services; only transport retries are deduplicated.
        service_url=origin+"/api/items/"+service_item
        def events():
            return ctx.request.get(service_url).json()["item"]["events"]
        def log_service():
            page.locator("[data-act=event]").first.click()
            page.locator("#modal-form [name=title]").fill("更换滤芯")
        log_service();hold_next_write()
        page.locator("#modal-form [type=submit]").focus();page.keyboard.press("Enter")
        expect(page.get_by_role("button",name="确认保存结果")).to_be_enabled(timeout=4500)
        expect(page.get_by_role("button",name="确认保存结果")).to_be_focused()
        expect(page.locator("#modal-form .dbody")).to_have_attribute("tabindex","0")
        assert len(events())==1
        write()
        expect(page.locator("#events")).to_contain_text("更换滤芯")
        assert len(events())==1
        log_service();hold_next_write();write()
        expect(page.get_by_role("button",name="确认保存结果")).to_be_enabled(timeout=4500)
        assert len(events())==2
        page.get_by_role("button",name="取消",exact=True).click()
        expect(page.locator("#discard-panel")).to_contain_text("这份物品档案")
        page.locator("[data-act=discard]").click()
        expect(page.locator("#events").get_by_text("更换滤芯",exact=True)).to_have_count(2)
        old_ids={e["id"] for e in events()}
        log_service();hold_next_write();write()
        expect(page.get_by_role("button",name="确认保存结果")).to_be_enabled(timeout=4500)
        target=next(e for e in events() if e["id"] not in old_ids)
        assert ctx.request.delete(service_url+"/events/"+target["id"]).ok
        write();expect(page.locator("#form-error")).to_contain_text("已被删除")
        assert len(events())==2
        page.get_by_role("button",name="取消",exact=True).click();page.locator("[data-act=discard]").click()
        expect(page.locator("#events").get_by_text("更换滤芯",exact=True)).to_have_count(2)
        # Two separate tabs may each deliberately add an identical item.
        page.locator("a.back").click()
        another=ctx.new_page();another.goto(origin+"/app")
        other_title="双人工作室相机"
        previous_ids={i["id"] for i in items()}
        open_form(other_title)
        another.locator("[data-act=add]").first.click()
        another.locator("#modal-form [name=name]").fill(other_title)
        write();another.locator("#modal-form [type=submit]").click()
        created_ids={detail_id(tab,other_title) for tab in (page,another)}
        current=items()
        assert len(current)==6 and sum(i["name"]==other_title for i in current)==2
        assert len(created_ids)==2 and not created_ids&previous_ids
        assert {i["id"] for i in current}==previous_ids|created_ids
        another.close()
        # Expired receipt in a still-open form must not be treated as a new intent.
        page.locator("a.back").click();lost("久置的表单")
        page.evaluate("Date.now=(()=>{const real=Date.now;return ()=>real()+25*3600*1000})()")
        write()
        expect(page.locator("#form-error")).to_contain_text("物品库")
        assert len(items())==7
        page.get_by_role("button",name="取消",exact=True).click()
        page.locator("[data-act=discard]").click()
        # Cookie replacement without a browser notification must not retarget an unconfirmed save.
        lost("前一账户的收音机")
        assert ctx.request.post(origin+"/api/auth/logout",data={}).ok
        assert ctx.request.post(origin+"/api/auth/register",data={
            "name":"新物品持有人","email":uuid4().hex[:12]+"@example.test","password":"Another green camera on a shelf 73!"}).status==201
        write()
        expect(page.get_by_role("heading",name="请重新打开物品库")).to_be_visible()
        expect(page.locator("#modal-form")).to_have_count(0)
        assert not items()
        print("PASS: interrupted creation, replay, cross-device edit, close, intentional duplicates, two tabs, expiry, fresh account; service retries, explicit close, deleted entry", flush=True)
    finally:
        ctx.close()


if __name__=="__main__":
    with TemporaryDirectory() as temp:
        gate=Path(temp)/"hold"
        settings={"PYTHONPATH":str(Path(__file__).resolve().parent),"FOLIORILL_TEST_CREATION_GATE":str(gate)}
        with isolated_server(application="browser_creation_recovery:held_response",extra_env=settings) as origin, sync_playwright() as pw:
            engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
            if engine not in ("chromium","webkit"):raise ValueError("Unsupported browser")
            exe=os.environ.get({"chromium":"CHROMIUM_EXECUTABLE","webkit":"WEBKIT_EXECUTABLE"}[engine])
            with getattr(pw,engine).launch(headless=True,**({"executable_path":exe} if exe else {})) as browser:
                assert browser.browser_type.name==engine
                run(browser,origin,gate)
