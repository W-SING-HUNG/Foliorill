"""Exercise account, spreadsheet, backup and handoff on computer and touch viewports."""
from __future__ import annotations

import os
import tempfile
import zipfile
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server
from browser_deadline_rollover import run_device_checks as check_local_deadlines
from browser_serial_lookup import run_device_checks as check_serial_lookup
from browser_event_edit import run as check_event_edit
from browser_event_search import run as check_event_search
from browser_item_editor import check as check_item_editor
from browser_event_history_layout import check_history_layout
from browser_record_freshness import run as check_record_freshness
from browser_service_refresh import run as check_service_refresh
from browser_review_guards import run as check_review_guards
from browser_locale_workspace import run as check_locale_workspace
from browser_locale_service import run as check_locale_service
from browser_locale_transfer import run as check_locale_transfer, LOCALE_TRANSFER_VIEWPORTS
from browser_workspace_locale_visual import check as check_locale_geometry
from browser_material_lookup import run as check_material_lookup
from browser_long_viewers import run as check_long_viewers


DEVICES = (
    ("computer", 1440, 900, False),
    ("phone", 390, 844, True),
    ("small-tablet", 768, 1024, True),
    ("tablet", 820, 1180, True),
    ("wide-tablet", 834, 1194, True),
    ("large-tablet", 1024, 1366, True),
)
PASSWORD = "Sample private archive phrase 81!"
SHEET = "物品名称,品牌,购买日期,实付金额\n书桌台灯,松间,2026-12-01,75.00\n折叠键盘,栖木,2026-02-31,380.00\n"


def check_width(page):
    size = page.evaluate("""() => [innerWidth,document.documentElement.scrollWidth,visualViewport.width]""")
    assert size[1] <= size[0] + 1, (page.url, size)


def check_target(page, selector, minimum=44):
    control = page.locator(selector).first
    expect(control).to_be_visible()
    extent = control.bounding_box()
    assert extent and extent["height"] >= minimum-.5, (selector, extent, minimum)


def context(browser, w, h, touch):
    return browser.new_context(viewport={"width": w, "height": h}, has_touch=touch, is_mobile=touch,
                               device_scale_factor=1, locale="zh-CN", accept_downloads=True,
                               reduced_motion="reduce")


def login_setup(ctx, origin, name):
    identity = {"name": name, "email": f"device-{uuid4().hex[:12]}@example.test", "password": PASSWORD}
    r = ctx.request.post(origin + "/api/auth/register", data=identity)
    assert r.status == 201, r.text()
    return identity


def operate(locator, touch):
    locator.tap() if touch else locator.click()


def choose(page, selector, path, touch):
    with page.expect_file_chooser() as chooser:
        operate(page.locator(selector), touch)
    chooser.value.set_files(path)


def run(browser, origin, temp, device):
    label, w, h, touch = device
    ctx = context(browser, w, h, touch)
    identity = login_setup(ctx, origin, "林禾")
    assert ctx.request.post(origin + "/api/auth/logout", data={}).ok
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append((page.url, str(error))))

    axes = {}
    def remember_axes(route):
        # The same workspace shell must not shift the page heading or right
        # account entry when a signed-in visitor navigates between tools.
        expect(page.locator(".workspace-account-avatar").first).to_be_visible()
        page.screenshot(animations="allow")
        axes[route] = page.evaluate("""() => {
          const title=document.querySelector('main h1,#content h1'), r=title.getBoundingClientRect();
          const account=document.querySelector('.account-link,.workspace-account-link').getBoundingClientRect();
          const symbol=document.querySelector('.workspace-account-avatar .workspace-icon').getBoundingClientRect();
          return {x:r.left,y:r.top,font:getComputedStyle(title).fontSize,accountRight:account.right,
                  accountCenter:account.top+account.height/2,icon:[symbol.width,symbol.height]};
        }""")
        if route != "/app":
            reference=axes["/app"]
            assert all(abs(axes[route][key]-reference[key])<=1.5 for key in
                       ("x","y","accountRight","accountCenter")), (label,route,axes)
            assert axes[route]["font"]==reference["font"] and axes[route]["icon"]==reference["icon"],(label,route,axes)

    def visit(route, target):
        page.goto(origin + route)
        expect(page.locator(target).first).to_be_visible()
        check_width(page)
        if route in {"/account","/import","/backup"}:
            remember_axes(route)

    visit("/login", "#gate-form")
    if touch:
        assert page.evaluate("matchMedia('(any-pointer:coarse)').matches")
        check_target(page, ".pw-toggle")
        check_target(page, ".password-help a")
        check_target(page, '#gate-form [type="submit"]',48)
    page.locator('#gate-form [name="email"]').fill(identity["email"])
    page.locator('#gate-form [name="password"]').fill(PASSWORD)
    operate(page.locator(".pw-toggle"), touch)
    expect(page.locator('#gate-form [name="password"]')).to_have_attribute("type", "text")
    operate(page.locator(".pw-toggle"), touch)
    if touch:
        # A change in orientation or a short viewport must not destroy the form.
        page.set_viewport_size({"width": h, "height": w})
        expect(page.locator('#gate-form [name="email"]')).to_have_value(identity["email"])
        expect(page.locator('#gate-form [name="password"]')).to_have_value(PASSWORD)
        check_width(page)
    operate(page.locator('#gate-form [type="submit"]'), touch)
    expect(page).to_have_url(origin + "/app")
    expect(page.get_by_role("heading",name="我的物品")).to_be_visible()
    page.set_viewport_size({"width":w, "height":h})
    remember_axes("/app")
    visit("/account", ".settings")
    if touch:
        check_target(page, ".setting-index a")
        check_target(page, ".settings-rows summary")
        check_target(page, '#profile [type="submit"]',48)
    page.locator('#profile-name').fill("林禾 · 设备档案")
    operate(page.locator('#profile button[type="submit"]'), touch)
    expect(page.locator('#owner-name')).to_have_text("林禾 · 设备档案")

    visit("/import", "#input")
    if touch:check_target(page,"#preview",48)
    table = temp / (label + ".csv")
    table.write_text(SHEET, encoding="utf-8")
    choose(page, ".file-label", table, touch)
    expect(page.locator("#rows tr")).to_have_count(2, timeout=30000)
    if touch and (w,h)==(390,844):
        # This fixture contains exactly two ordinary records. Longer or
        # wrapped records naturally scroll; no sticky footer may hide them.
        page.evaluate("window.scrollTo(0,0)")
        page.screenshot(animations="allow")
        fold=page.evaluate("""()=>{const r=s=>document.querySelector(s).getBoundingClientRect(),b=r('#save'),
          hit=document.elementFromPoint(b.left+b.width/2,b.top+b.height/2)?.closest('button');
          return {top:b.top,bottom:b.bottom,height:b.height,hit:hit?.id,
                  clearance:r('.review-actionbar').top-r('.table-wrap').bottom}}""")
        assert fold["top"]>=0 and fold["bottom"]<=h and fold["height"]>=47.9 and fold["hit"]=="save" and fold["clearance"]>=0,(label,fold)
    operate(page.locator("#mapping-details summary"), touch)
    # Mapping occupies the card, not the width left by a vertically centered
    # button. The confirmation bar follows the ledger rather than masking it.
    outline=page.evaluate("""() => {
      const rect=s=>document.querySelector(s).getBoundingClientRect(), title=rect('#mapping-details summary'),
        button=rect('#restart'), map=rect('#map'), content=rect('#mapping-details'),
        table=rect('.table-wrap'), confirm=rect('.review-actionbar');
      return {top:Math.abs(title.top-button.top),left:Math.abs(map.left-content.left),
        right:Math.abs(map.right-content.right),clearance:confirm.top-table.bottom};
    }""")
    assert max(outline["top"],outline["left"],outline["right"])<=1.5 and outline["clearance"]>=0,(label,outline)
    if touch:
        for s in ("#mapping-details summary", "#map select", ".check-hit", "#rows td .btn"):
            check_target(page, s)
    operate(page.locator("#mapping-details summary"), touch)
    operate(page.get_by_role("button", name="编辑第 3 行"), touch)
    day = page.locator('#edit [name="purchased_on"]')
    day.fill("2026-02-28")
    if touch:
        page.set_viewport_size({"width": h, "height": w})
        expect(day).to_have_value("2026-02-28")
        check_width(page)
        page.set_viewport_size({"width": h, "height": max(230, w // 2)})
        expect(day).to_have_value("2026-02-28")
        check_width(page)
    operate(page.locator('#edit [type="submit"]'), touch)
    expect(page.locator("#save")).to_have_text("确认导入 2 件")
    if touch:check_target(page,"#save",48)
    page.set_viewport_size({"width":w, "height":h})
    operate(page.locator("#save"), touch)
    expect(page.locator("#done")).to_be_visible()
    items = ctx.request.get(origin + "/api/items").json()["items"]
    assert len(items) == 2
    item = next(i for i in items if i["name"]=="折叠键盘")
    assert item["purchased_on"] == "2026-02-28"
    blob = b"%PDF-1.4\n% Sample original receipt\n%%EOF\n"
    r=ctx.request.post(origin+"/api/items/"+item["id"]+"/attachments",
                       multipart={"file":{"name":"购买凭证.pdf","mimeType":"application/pdf","buffer":blob}})
    assert r.status==201,r.text()

    visit("/backup", "#backup-page")
    if touch:
        for s in (".backup-select .btn", ".backup-help summary"):
            check_target(page, s)
        check_target(page,"#export-button",48)
        if 768 <= w <= 1024:
            assert page.evaluate("getComputedStyle(document.querySelector('.backup-grid')).gridTemplateColumns.split(' ').length===2")
    operate(page.locator("#export-button"),touch)
    expect(page.locator("#save-backup")).to_be_visible(timeout=30000)
    with page.expect_download() as dl:
        operate(page.locator("#save-backup"),touch)
    archive=temp/(label+".zip")
    dl.value.save_as(archive)
    assert archive.stat().st_size>500
    card=ctx.request.post(origin+"/api/items/"+item["id"]+"/passes",
                         data={"fields":["brand","purchased_on"],"expires_days":7}).json()["pass"]
    path=card["url"].replace(origin,"")
    recipient=context(browser,w,h,touch)
    login_setup(recipient,origin,"周禾")
    receiving=recipient.new_page()
    receiving.goto(origin+"/backup")
    expect(receiving.locator("#backup-page")).to_be_visible()
    expect(receiving.locator("#backup-file")).to_be_enabled()
    choose(receiving,".backup-select",archive,touch)
    expect(receiving.locator("#preview-items")).to_have_text("2",timeout=30000)
    if touch:
        receiving.set_viewport_size({"width":h,"height":w})
        expect(receiving.locator("#preview-items")).to_have_text("2")
        check_target(receiving,".backup-confirm")
        check_target(receiving,"#restore-button",48)
        check_width(receiving)
    operate(receiving.locator(".backup-confirm"),touch)
    expect(receiving.locator("#confirm-restore")).to_be_checked()
    operate(receiving.locator("#restore-button"),touch)
    expect(receiving.locator("#backup-message")).to_contain_text("恢复完成",timeout=40000)
    recovered=next(x for x in recipient.request.get(origin+"/api/items").json()["items"] if x["name"]=="折叠键盘")
    detail=recipient.request.get(origin+"/api/items/"+recovered["id"]).json()["item"]
    assert len(detail["attachments"])==1
    assert recipient.request.get(origin+"/api/items/"+recovered["id"]+"/attachments/"+detail["attachments"][0]["id"]).body()==blob
    receiving.set_viewport_size({"width":w,"height":h})
    receiving.goto(origin+path)
    expect(receiving.locator("#save")).to_be_visible()
    check_width(receiving)
    if touch:check_target(receiving,"#save",48)
    operate(receiving.locator("#save"),touch)
    expect(receiving.locator("#my-item")).to_be_visible()
    assert not errors,errors
    recipient.close()
    ctx.close()
    print(f"PASS · {label} {w}×{h}: 登录、账户设置、触控/鼠标、文件选择、旋转导入、备份恢复、交接。",flush=True)


def touch_feedback(browser,origin):
    """The active input and a slow operation remain reachable on a short touch screen."""
    ctx=context(browser,390,844,True)
    page=ctx.new_page()
    try:
        page.goto(origin+"/login")
        password=page.locator('#gate-form [name="password"]')
        expect(password).to_be_visible()
        password.fill(PASSWORD)
        password.focus()
        page.set_viewport_size({"width":844,"height":230})
        page.wait_for_function("""() => {
          const r=document.activeElement.getBoundingClientRect(), v=visualViewport;
          return r.top>=(v?.offsetTop||0)-1 && r.bottom<=(v?.offsetTop||0)+(v?.height||innerHeight)+2;
        }""")
        expect(password).to_be_focused()
        expect(password).to_have_value(PASSWORD)
        check_width(page)
        page.goto(origin+"/")
        login_setup(ctx, origin, "慢速备份样例")
        assert ctx.request.post(origin+"/api/items",data={"name":"购买资料样例"}).status==201
        page.set_viewport_size({"width":390,"height":844})
        page.goto(origin+"/backup")
        expect(page.locator("#active-count")).to_have_text("1")
        pending=[]
        def hold(route):
            pending.append(route)
        page.route("**/api/items/*",hold)
        page.locator("#export-button").tap()
        expect(page.locator("#operation")).to_be_visible()
        page.wait_for_function("""() => {
          const p=document.querySelector('#operation').getBoundingClientRect(), b=document.querySelector('#cancel-operation').getBoundingClientRect();
          return p.top>=0 && p.bottom<=innerHeight+1 && b.top>=0 && b.bottom<=innerHeight+1;
        }""")
        check_target(page,"#cancel-operation",48)
        label=page.locator("#operation-label").inner_text()
        expect(page.get_by_role("progressbar",name=label)).to_be_visible()
        page.locator("#cancel-operation").tap()
        expect(page.locator("#operation")).to_be_hidden()
        expect(page.locator("#backup-message")).to_contain_text("已暂停")
        for route in pending:
            try:route.abort()
            except Exception:pass
        page.unroute("**/api/items/*",hold)
        expect(page.locator("#export-button")).to_be_enabled()
        page.locator("#export-button").tap()
        expect(page.locator("#save-backup")).to_be_visible(timeout=30000)
        with page.expect_download() as resumed:
            page.locator("#save-backup").tap()
        with zipfile.ZipFile(resumed.value.path()) as archive:
            assert archive.testzip() is None
            assert "manifest.json" in archive.namelist()
        check_width(page)
        print("PASS · 短高登录保留焦点，手机慢备份进度与暂停可见，暂停后重试实际 ZIP 有效。",flush=True)
    finally:ctx.close()


if __name__=="__main__":
    with sync_playwright() as pw,isolated_server() as origin,tempfile.TemporaryDirectory() as directory:
        engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
        exe=os.environ.get({"chromium":"CHROMIUM_EXECUTABLE","webkit":"WEBKIT_EXECUTABLE"}[engine])
        browser=getattr(pw,engine).launch(**({"executable_path":exe} if exe else {}))
        try:
            touch_feedback(browser,origin)
            if not os.environ.get("FOLIORILL_TOUCH_FEEDBACK_ONLY"):
                for device in DEVICES:
                    run(browser,origin,Path(directory),device)
                check_local_deadlines(browser)
                check_serial_lookup(browser)
                for width in (390,820,1440):
                    check_event_edit(browser,origin,width)
                    check_event_search(browser,origin,width)
                # Independent customer journeys start with independent
                # datasets. Running every journey through one localhost IP
                # would exceed the real hourly registration limit (30),
                # rather than test the feature. Each still uses normal auth,
                # the original cross-session cases, and the full production rate limit.
                for check in (check_record_freshness,check_service_refresh,check_review_guards):
                    with isolated_server() as journey_origin:
                        for width in (390,820,1440):
                            check(browser,journey_origin,width)
                with isolated_server() as history_origin:
                    check_history_layout(browser,history_origin)
                with isolated_server() as editor_origin:
                    check_item_editor(browser,editor_origin)
                # Each bilingual customer journey uses separate, normally limited accounts.
                for check in (check_locale_workspace,check_locale_service,check_locale_transfer):
                    with isolated_server() as locale_origin:
                        sizes=((390,844),(820,1180),(1440,900))
                        if check is check_locale_service:sizes=((320,568),(375,812),*sizes)
                        elif check is check_locale_transfer:sizes=LOCALE_TRANSFER_VIEWPORTS
                        for width,height in sizes:check(browser,locale_origin,width,height)
                with isolated_server() as locale_origin:
                    check_locale_geometry(browser,locale_origin)
                # Material lookup uses a separate synthetic library within ordinary registration limits.
                with isolated_server() as material_origin:
                    check_material_lookup(browser,material_origin)
                # Compact-viewer journeys use a fresh synthetic service and real account limits.
                with isolated_server() as viewer_origin:
                    check_long_viewers(browser,viewer_origin)
        finally:
            browser.close()
