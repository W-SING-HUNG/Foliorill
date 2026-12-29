"""Verify spreadsheet review and independent handoff through the actual responsive web interface."""
from __future__ import annotations

import io
import os
from uuid import uuid4
from pathlib import Path
from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server

WIDTHS = (320,390,768,1024,1440)
def account(ctx,origin,name):
    identity={"email":f"{uuid4().hex[:10]}@example.test","password":"Private fictional handoff phrase 86!","name":name}
    r=ctx.request.post(origin+"/api/auth/register",data=identity)
    assert r.status==201
    return identity
def width_check(page):
    for w in WIDTHS:
        page.set_viewport_size({"width":w,"height":844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"),(page.url,w)

def run(browser,origin):
    cfg={"viewport":{"width":390,"height":844},"locale":"zh-CN","reduced_motion":"reduce","accept_downloads":True}
    owner=browser.new_context(**cfg)
    account(owner,origin,"林禾")
    page=owner.new_page()
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.goto(origin+"/import")
    expect(page.locator("#file")).to_be_visible()
    assert page.locator(".file-label").bounding_box()["y"]<650
    width_check(page)
    page.set_viewport_size({"width":390,"height":844})
    page.locator("#paste").fill("物品名称,品牌,购买日期\n折叠台灯,松间,2026-12-01\n头戴耳机,听岬,2026-02-31")
    page.locator("#preview").click()
    expect(page.locator("#rows tr")).to_have_count(2)
    assert page.locator("#mapping-details").get_attribute("open") is None
    expect(page.locator("#mapping-count")).to_have_text("3 列已对应")
    page.evaluate("window.scrollTo(0,0)")
    row=page.locator("#rows tr").first.bounding_box()
    assert row["y"]<740
    action=page.locator("#save").bounding_box()
    assert action["y"]>=0 and action["y"]+action["height"]<=844,action
    assert page.locator("#save").evaluate("""el=>{const r=el.getBoundingClientRect(),hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);return hit===el||el.contains(hit)}""")
    width_check(page)
    page.set_viewport_size({"width":390,"height":844})
    page.locator("#mapping-details summary").click()
    expect(page.locator("#map select").first).to_be_visible()
    page.locator("#mapping-details summary").click()
    page.get_by_role("button",name="编辑第 3 行").click()
    page.locator('#edit [name="purchased_on"]').fill("2026-02-28")
    page.locator('#edit [type="submit"]').click()
    expect(page.locator("#save")).to_have_text("确认导入 2 件")
    expect(page.get_by_role("button",name="编辑第 3 行")).to_be_focused()
    page.locator("#save").click()
    expect(page.locator("#done")).to_be_visible()
    items=owner.request.get(origin+"/api/items").json()["items"]
    assert len(items)==2
    item=owner.request.post(origin+"/api/items",data={"name":"Field 35 相机","brand":"拾光","model":"F35-S","category":"数码电子","warranty_until":"2028-09-11"}).json()["item"]
    path="/api/items/"+item["id"]
    result=owner.request.post(origin+path+"/passes",data={"fields":["brand","model","category","warranty_until"],"expires_days":7}).json()["pass"]
    token=result["url"].split("/")[-1]
    route="/p/"+token
    visitor=browser.new_context(**cfg)
    identity=account(visitor,origin,"周禾")
    visitor.request.post(origin+"/api/auth/logout",data={})
    public=visitor.new_page()
    public.on("pageerror",lambda e:errors.append(str(e)))
    public.goto(origin+route)
    expect(public.get_by_role("heading",name="Field 35 相机")).to_be_visible()
    expect(public.locator("#save")).to_have_text("登录后存入我的档案")
    assert public.locator("#save").bounding_box()["y"]+public.locator("#save").bounding_box()["height"]<844
    assert public.locator("#nav-login").get_attribute("href").startswith("/login?next=")
    assert public.locator("#nav-account").get_attribute("href").startswith("/register?next=")
    width_check(public)
    public.set_viewport_size({"width":390,"height":844})
    public.locator("#save").click()
    expect(public.locator("#gate-form")).to_be_visible()
    public.locator('[name="email"]').fill(identity["email"])
    public.locator('[name="password"]').fill(identity["password"])
    public.locator('#gate-form [type="submit"]').click()
    expect(public).to_have_url(origin+route)
    public.locator("#save").click()
    expect(public.locator("#my-item")).to_be_visible()
    copied=public.locator("#my-item").get_attribute("href").split("#item/")[-1]
    assert copied!=item["id"]
    r=visitor.request.get(origin+"/api/items/"+copied);assert r.ok and r.json()["item"]["model"]=="F35-S"
    assert visitor.request.get(origin+path).status==404
    # Verify the visible receipt of a previous identity cannot remain actionable after
    # a same-browser account logout, even though the shared card itself remains public.
    settings=visitor.new_page();settings.goto(origin+"/account")
    settings.get_by_role("button",name="退出登录").click()
    expect(public.locator("#my-item")).not_to_be_visible()
    expect(public.locator("#save")).to_have_text("重新打开交接卡")
    public.locator("#save").click()
    expect(public.locator("#save")).to_have_text("登录后存入我的档案")
    public.set_viewport_size({"width":1440,"height":900})
    public.emulate_media(media="print")
    assert public.locator("#receive").is_hidden()
    pdf=public.pdf(format="A4",print_background=True)
    assert pdf.startswith(b"%PDF") and len(pdf)>5000
    public.emulate_media(media="screen")
    assert owner.request.delete(origin+path+"/passes/"+result["id"]).ok
    public.reload()
    expect(public.get_by_role("heading",name="交接卡链接已失效")).to_be_visible()
    expect(public.locator("#receive")).not_to_be_visible()
    assert "Field 35 相机" not in public.title()
    assert not errors,errors
    visitor.close();owner.close()
    print("PASS · 导入首屏、可展开字段、逐行键盘焦点、五种宽度；交接登录回跳、真实接收、换号复核、打印 PDF 与失效提示")

if __name__=="__main__":
    with sync_playwright() as pl:
        exe=os.environ.get("CHROMIUM_EXECUTABLE")
        b=pl.chromium.launch(executable_path=exe,headless=True,args=["--no-sandbox"])
        try:
            with isolated_server() as origin:run(b,origin)
        finally:b.close()
