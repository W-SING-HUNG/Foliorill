"""Real English/Chinese account and item journeys, with regional formatting and guarded input."""
from __future__ import annotations
import os, re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from uuid import uuid4
from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server

def select_preference(page, attribute, value):
    controls=page.locator("["+attribute+"]")
    visible=next((x for x in controls.all() if x.is_visible()),None)
    if visible is None:
        page.locator(".workspace-menu > summary").click()
        visible=next(x for x in controls.all() if x.is_visible())
    visible.select_option(value)
    menu=page.locator(".workspace-menu")
    if menu.count() and menu.is_visible() and menu.get_attribute("open") is not None:
        menu.locator("summary").click()

def visible_cjk(page):
    # Chinese user data, language autonyms and the Chinese brand are legitimate.
    text=page.locator("body").inner_text()
    for allowed in ("简体中文","物续笺","用户自定义名称","用户备注"):
        text=text.replace(allowed,"")
    return re.findall(r"[\u3400-\u9fff]+",text)

def run(browser, origin, width, height):
    # At least one of these two real time zones differs from the current UTC civil day.
    zone="Pacific/Kiritimati" if datetime.now(timezone.utc).hour>=10 else "Etc/GMT+12"
    context=browser.new_context(viewport={"width":width,"height":height},locale="en-US",
                                has_touch=width<1000,is_mobile=width<1000,reduced_motion="reduce",
                                accept_downloads=True,timezone_id=zone)
    try:
        page=context.new_page();errors=[]
        page.on("pageerror",lambda error:errors.append(str(error)))
        page.goto(origin+"/register?lang=en")
        expect(page.locator("html")).to_have_attribute("lang","en")
        expect(page.locator(".mast .brand")).to_have_text("Foliorill",use_inner_text=True)
        headline=page.locator(".editorial-title").inner_text()
        assert "item.A record" not in headline,headline
        page.locator("[name=name]").fill("International owner")
        page.locator("[name=email]").fill(uuid4().hex+"@example.test")
        password="Password-"+uuid4().hex
        page.locator("[name=password]").fill(password)
        select_preference(page,"data-locale-select","zh-CN")
        expect(page.locator("html")).to_have_attribute("lang","en")
        expect(page.locator("#locale-feedback")).to_be_visible()
        expect(page.locator("[name=password]")).to_have_value(password)
        page.locator("#gate-form [type=submit]").click()
        expect(page.locator("#recovery-key")).to_be_visible()
        select_preference(page,"data-locale-select","zh-CN")
        expect(page.locator("html")).to_have_attribute("lang","en")
        page.locator("#finish-key input").check();page.locator("#finish-key [type=submit]").click()
        expect(page.locator(".welcome")).to_be_visible()
        assert not visible_cjk(page),visible_cjk(page)
        page.locator("[data-act=add]").first.click();form=page.locator("#modal-form")
        form.locator("[name=name]").fill("用户自定义名称")
        form.locator("[name=brand]").fill("Field camera")
        form.locator("[name=purchased_on]").fill("2026-03-04")
        form.locator(".editor-more > summary").click()
        form.locator("[name=currency]").select_option("CHF")
        form.locator("[name=price]").fill("123.4567")
        form.locator("[name=notes]").fill("用户备注")
        assert not visible_cjk(page),visible_cjk(page)
        form.locator("[type=submit]").click()
        expect(page.get_by_role("heading",level=1,name="用户自定义名称")).to_be_visible()
        expect(page.locator("#record-facts")).to_contain_text("Mar 4, 2026")
        expect(page.locator("#record-facts")).to_contain_text("123.4567")
        path=page.url
        select_preference(page,"data-region-select","en-GB")
        expect(page.locator("#record-facts")).to_contain_text("4 Mar 2026")
        expect(page.locator("html")).to_have_attribute("lang","en")
        select_preference(page,"data-locale-select","zh-CN")
        expect(page.locator("html")).to_have_attribute("lang","zh-CN")
        expect(page.locator("#record-facts")).to_contain_text("品牌")
        expect(page.locator("#record-facts")).to_contain_text("4 Mar 2026")
        select_preference(page,"data-locale-select","en")
        expect(page.locator("#record-facts")).to_contain_text("Brand")
        expect(page.locator("#record-facts")).to_contain_text("用户备注")
        assert page.url==path
        assert not visible_cjk(page),visible_cjk(page)
        item_id=path.rsplit("/",1)[-1]
        result=context.request.post(origin+"/api/items/"+item_id+"/passes",data={"fields":["brand","purchased_on"],"expires_days":7})
        assert result.ok,result.text()
        instant=datetime.fromisoformat(result.json()["pass"]["expires_at"])
        local=instant.astimezone(ZoneInfo(zone))
        expect_date=f"{local.day} {local:%b %Y}"
        page.reload()
        expect(page.locator(".pass-meta")).to_contain_text(expect_date)
        expect(page.locator(".pass-meta time")).to_contain_text("UTC+") if zone=="Pacific/Kiritimati" else expect(page.locator(".pass-meta time")).to_contain_text("UTC-")
        assert datetime.fromisoformat(page.locator(".pass-meta time").get_attribute("datetime"))==instant
        expect(page.locator("#record-facts")).to_contain_text("4 Mar 2026")
        with page.expect_download() as received:
            page.locator('a[href*="/export.zip"]').click()
        assert received.value.suggested_filename.endswith(".zip")
        page.goto(origin+"/account")
        expect(page.locator("#locale-settings")).to_be_visible()
        expect(page.locator("#account-language")).to_have_value("en")
        expect(page.locator("#account-region")).to_have_value("en-GB")
        assert not visible_cjk(page),visible_cjk(page)
        assert not errors,errors
        print(f"PASS {width}×{height}: language switch, credentials, actual saved record, precise regional dates and prices, account preferences",flush=True)
    finally:context.close()

if __name__=="__main__":
    engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
    executable=os.environ.get("CHROMIUM_EXECUTABLE" if engine=="chromium" else "WEBKIT_EXECUTABLE")
    with isolated_server() as origin,sync_playwright() as pw:
        with getattr(pw,engine).launch(**({"executable_path":executable} if executable else {})) as browser:
            for width,height in ((390,844),(820,1180),(1440,900)):run(browser,origin,width,height)
