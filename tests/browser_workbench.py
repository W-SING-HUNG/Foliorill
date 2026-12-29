"""Shared workbench navigation, motion and stale destructive-action check."""
from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4
from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server


def check(browser,origin):
    context=browser.new_context(viewport={"width":1440,"height":940},locale="zh-CN")
    page=context.new_page()
    errors=[]
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.add_init_script("""(() => {
      window.recordTransitions=0;
      const start=Document.prototype.startViewTransition;
      if(start)Document.prototype.startViewTransition=function(cb){
        window.recordTransitions++;
        return start.call(this,cb);
      };
    })()""")
    def post(path,**kw):
        r=context.request.post(origin+path,**kw)
        assert r.ok, (path,r.status,r.text()[:200])
        return r.json()
    def snap(name):
        base=os.environ.get("FOLIORILL_TEST_ARTIFACTS")
        if base:
            Path(base).mkdir(parents=True,exist_ok=True)
            page.screenshot(path=Path(base)/name,animations="disabled")
    try:
        post("/api/auth/register",data={"name":"林禾","email":"owner-"+uuid4().hex+"@example.test","password":"Paper & Stone 3219"})
        item=post("/api/items",data={"name":"Field 35 便携相机","brand":"拾光","model":"F35-S","category":"数码电子","warranty_until":"2029-09-04"})["item"]
        path="/api/items/"+item["id"]
        page.goto(origin+"/app");expect(page.locator(".item-card")).to_have_count(1)
        assert page.locator(".item-card").bounding_box()["y"]<510
        page.keyboard.press("Tab")
        expect(page.locator(".skip-link")).to_be_focused()
        for width in [320,390,768,1024,1440]:
            page.set_viewport_size({"width":width,"height":940 if width>1000 else 844})
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            if width==390:
                assert page.locator(".top-inner").bounding_box()["height"]<62
                assert page.locator(".item-card").bounding_box()["y"]<620
                expect(page.locator(".workspace-menu summary")).to_be_visible()
                page.locator(".workspace-menu summary").click()
                expect(page.locator(".workspace-menu-links a[href='/backup']")).to_be_visible()
                page.keyboard.press("Escape");expect(page.locator(".workspace-menu")).not_to_have_attribute("open")
            if width>=1024:
                expect(page.locator(".workspace-rail")).to_be_visible()
        page.locator(".item-card").click()
        expect(page.get_by_role("heading",name="Field 35 便携相机")).to_be_visible()
        page.wait_for_function("() => !document.documentElement.classList.contains('record-transitioning')")
        if page.evaluate("typeof document.startViewTransition==='function'"):
            assert page.evaluate("window.recordTransitions")>0
        page.locator('a.back').click();expect(page.locator(".item-card")).to_be_visible()
        page.emulate_media(reduced_motion="reduce")
        count=page.evaluate("window.recordTransitions")
        page.locator(".item-card").click();expect(page.get_by_role("heading",name="Field 35 便携相机")).to_be_visible()
        assert page.evaluate("window.recordTransitions")==count
        page.locator("[data-act=jump-record][data-id=files]").click()
        expect(page.locator("#files")).to_be_focused()
        page.locator("[data-act=delete-item]").click();expect(page.locator("#modal-form")).to_contain_text("0 份原件")
        assert context.request.patch(origin+path,data={"notes":"不应被旧页删除"}).ok
        page.locator("#modal-form [type=submit]").click()
        expect(page.locator("#toast")).to_contain_text("确认最新内容")
        assert context.request.get(origin+path).ok
        print("PASS · 工作台首屏、真实共享物品过渡、减少动效、直达焦点、永久删除冲突保护")
        page.emulate_media(reduced_motion="no-preference")
        for route,heading in [("import","导入"),("backup","备份"),("account","账户设置")]:
            page.locator(".workspace-rail a[href='/"+route+"']").click()
            page.wait_for_url("**/"+route)
            expect(page.locator(".workspace-rail a[aria-current=page]")).to_have_attribute("href","/"+route)
            expect(page.locator("h1")).to_contain_text(heading)
            for width in [320,390,768,1024,1440]:
                page.set_viewport_size({"width":width,"height":940 if width>1000 else 844})
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1"), (route,width)
                if width==390:
                    expect(page.locator(".workspace-menu summary")).to_be_visible()
                    snap(route+"-phone.png")
            snap(route+".png")
        print("PASS · 批量导入、备份与迁移、账户页共用同一导航；五种屏宽无横向溢出")
        assert not errors,errors
    finally:context.close()

if __name__=='__main__':
    with isolated_server() as origin, sync_playwright() as p:
        exe=os.environ.get("CHROMIUM_EXECUTABLE")
        with p.chromium.launch(**({"executable_path":exe} if exe else {})) as browser:check(browser,origin)
