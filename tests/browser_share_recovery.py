"""A lost share confirmation never publishes a second snapshot or revives a revoked link."""
import asyncio
import os
from pathlib import Path
import re
import tempfile
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server


async def held_response(scope, receive, send):
    from app.main import app
    gate=Path(os.environ["FOLIORILL_TEST_SHARE_GATE"])
    if (scope.get("type"),scope.get("method"))==("http","POST") and re.fullmatch(r"/api/items/[a-f0-9]{32}/passes",scope.get("path","")):
        try:gate.unlink()
        except FileNotFoundError:pass
        else:
            async def slow(message):
                body=message.get("body",b"")
                if message["type"]=="http.response.body" and body and not message.get("more_body"):
                    await send({**message,"body":body[:1],"more_body":True})
                    await asyncio.sleep(3)
                    await send({**message,"body":body[1:]})
                else:await send(message)
            return await app(scope,receive,slow)
    return await app(scope,receive,send)


def run(browser,origin,gate):
    ctx=browser.new_context(viewport={"width":390,"height":844},locale="zh-CN",has_touch=True)
    visitor=browser.new_context(locale="zh-CN")
    try:
        page=ctx.new_page()
        page.add_init_script("""{
          const original=window.setTimeout.bind(window);
          window.setTimeout=(fn,ms,...args)=>original(fn,ms===25000?600:ms,...args);
        }""")
        account={"name":"档案持有人","email":uuid4().hex[:12]+"@example.test","password":"A clear day with a camera 38!"}
        assert ctx.request.post(origin+"/api/auth/register",data=account).status==201
        item=ctx.request.post(origin+"/api/items",data={"name":"待交接相机","brand":"分享时品牌","notes":"仅本人可读备注","serial":"private-123"}).json()["item"]
        base=origin+"/api/items/"+item["id"];cards=base+"/passes";item_url=origin+"/app#item/"+item["id"]
        def current():return ctx.request.get(cards).json()["passes"]
        def open_card(select_brand=True):
            page.goto(item_url);expect(page.locator("h1")).to_have_text(item["name"])
            page.locator("[data-act=share]").click()
            expect(page.locator("#dialog-title")).to_have_text("制作交接卡")
            if select_brand:page.locator("input[name=fields][value=brand]").check()
        def lose():
            gate.touch()
            page.locator("#modal-form [type=submit]").focus();page.keyboard.press("Enter")
            expect(page.get_by_role("button",name="确认保存结果")).to_be_enabled(timeout=5000)
            expect(page.get_by_role("button",name="确认保存结果")).to_be_focused()
            expect(page.locator("#modal-form .dbody")).to_have_attribute("tabindex","0")
            expect(page.locator("input[name=fields][value=brand]")).to_be_disabled()
            expect(page.locator("#form-error")).to_contain_text("暂未收到保存结果")
            assert not gate.exists()
        open_card();lose()
        first=current();assert len(first)==1
        assert ctx.request.patch(base,data={"brand":"另一处修改"}).ok
        page.get_by_role("button",name="确认保存结果").click()
        expect(page.locator("#dialog-title")).to_have_text("链接已生成")
        assert page.locator("#share-value").input_value()==origin+first[0]["url"]
        assert current()==first
        public=origin+first[0]["url"].replace("/p/","/api/public/")
        assert visitor.request.get(public).json()["item"]=={"name":"待交接相机","brand":"分享时品牌"}
        page.locator("#dialog [data-act=close]").click()
        expect(page.locator("#dialog")).not_to_be_visible()
        open_card();lose()
        active=current();assert len(active)==2
        second=next(p for p in active if p["id"]!=first[0]["id"])
        assert ctx.request.delete(cards+"/"+second["id"]).status==204
        page.get_by_role("button",name="确认保存结果").click()
        expect(page.locator("#form-error")).to_contain_text("已失效")
        assert current()==first
        assert visitor.request.get(origin+second["url"].replace("/p/","/api/public/")).status==404
        # Creating a name-only card changes no control value. A lost response
        # must still be treated as an unfinished operation by the close guard.
        page.reload();open_card(select_brand=False);lose()
        name_only=[p for p in current() if p["id"]!=first[0]["id"]]
        assert len(name_only)==1 and name_only[0]["fields"]==[]
        page.get_by_role("button",name="取消",exact=True).click()
        expect(page.locator("#discard-panel")).to_contain_text("保存结果尚未确认")
        page.get_by_role("button",name="返回核对").click()
        page.get_by_role("button",name="确认保存结果").click()
        expect(page.locator("#dialog-title")).to_have_text("链接已生成")
        assert page.locator("#share-value").input_value()==origin+name_only[0]["url"]
        assert len(current())==2
    finally:
        visitor.close();ctx.close()
    print("PASS · missed share confirmation returns exactly the original snapshot; revocation remains final during retries")


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as temp:
        gate=Path(temp)/"share.once"
        engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
        exe=os.environ.get("CHROMIUM_EXECUTABLE" if engine=="chromium" else "WEBKIT_EXECUTABLE")
        env={"PYTHONPATH":str(Path(__file__).parent),"FOLIORILL_TEST_SHARE_GATE":str(gate)}
        with isolated_server(application="browser_share_recovery:held_response",extra_env=env) as origin,sync_playwright() as pw:
            browser=getattr(pw,engine).launch(headless=True,**({"executable_path":exe} if exe else {}))
            try:run(browser,origin,gate)
            finally:browser.close()
