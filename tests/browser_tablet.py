"""Touch device layout and live split-window task on a desktop-style tablet UA."""
from __future__ import annotations

import io
import os
import zipfile
from pathlib import Path
from uuid import uuid4
from playwright.sync_api import expect, sync_playwright
from PIL import Image
from browser_workspace import isolated_server

# Desktop-style UA deliberately does not reveal a mobile device to the app.
DESKTOP_SAFARI = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15"
)


def run(browser, origin, engine):
    ctx=browser.new_context(viewport={"width":1194,"height":834},has_touch=True,
                            is_mobile=False,user_agent=DESKTOP_SAFARI,locale="zh-CN",
                            timezone_id="Asia/Shanghai",reduced_motion="reduce")
    if engine=="chromium":ctx.grant_permissions(["clipboard-read","clipboard-write"])
    page=ctx.new_page()
    errors=[]
    page.on("pageerror",lambda error:errors.append(str(error)))
    def post(path,**opts):
        response=ctx.request.post(origin+path,**opts)
        assert response.ok,(path,response.status,response.text()[:150])
        return response.json()
    def snap(name):
        target=os.environ.get("FOLIORILL_TEST_ARTIFACTS")
        if target:
            out=Path(target);out.mkdir(parents=True,exist_ok=True)
            page.screenshot(path=out/(engine+"-"+name+".png"),animations="disabled")
    def fits():
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
    def primary_target(locator):
        expect(locator).to_be_visible()
        # Allow the short entrance transition to finish before measuring the actual target.
        page.wait_for_function("el=>{const r=el.getBoundingClientRect(); return r.width>=47.9 && r.height>=47.9}",arg=locator.element_handle(),timeout=1800)
        bounds=locator.bounding_box()
        assert bounds["width"]>=47.9 and bounds["height"]>=47.9, bounds
    try:
        post("/api/auth/register",data={"name":"林禾","email":f"owner-{uuid4().hex[:12]}@example.test",
             "password":f"Cabinet-{uuid4().hex}"})
        item=post("/api/items",data={"name":"Field 35 便携相机","brand":"拾光","model":"F35-S","category":"数码电子",
                "purchased_on":"2026-09-12","warranty_until":"2028-09-11"} )["item"]
        page.goto(origin+"/app")
        expect(page.locator(".item-card")).to_be_visible()
        assert page.evaluate("matchMedia('(any-pointer: coarse)').matches")
        assert page.locator(".workspace-rail").bounding_box()["width"]<=100
        for w,h in [(768,1024),(820,1180),(834,1194),(1024,1366),(1024,768),(1180,820),(1194,834)]:
            page.set_viewport_size({"width":w,"height":h})
            fits()
            assert page.locator(".view-btn").first.bounding_box()["height"]>=43.9
            primary_target(page.get_by_role("button",name="添加物品"))
        page.set_viewport_size({"width":1194,"height":834})
        page.locator(".item-card").tap()
        expect(page.get_by_role("heading",name="Field 35 便携相机")).to_be_visible()
        primary_target(page.get_by_role("button",name="保存购买凭证"))
        primary_target(page.get_by_role("button",name="归档物品"))
        primary_target(page.get_by_role("button",name="永久删除这件物品"))
        page.get_by_role("button",name="保存购买凭证").tap()
        dialog=page.locator("dialog[open]")
        # Reduced motion must expose the final geometry without waiting for a paint.
        assert dialog.evaluate("el=>getComputedStyle(el).animationName")=="none"
        assert dialog.evaluate("el=>getComputedStyle(el).transform")=="none"
        image=io.BytesIO()
        Image.new("RGB",(480,300),"#e4e9de").save(image,format="JPEG",quality=90)
        photo=image.getvalue()
        page.locator("#modal-form input[type=file]").set_input_files({"name":"Field 35 凭证.jpg","mimeType":"image/jpeg","buffer":photo})
        primary_target(page.locator("#modal-form [type=submit]"))
        page.locator("#modal-form [type=submit]").tap()
        expect(page.locator("#files")).to_contain_text("Field 35 凭证.jpg")
        primary_target(page.get_by_role("button",name="查看凭证：Field 35 凭证.jpg"))
        page.get_by_role("button",name="查看凭证：Field 35 凭证.jpg").tap()
        expect(page.locator(".receipt-image img")).to_be_visible()
        page.wait_for_function("()=>document.querySelector('.receipt-image img')?.naturalWidth===480")
        page.locator("#dialog [data-act=close]").first.tap()
        primary_target(page.get_by_role("link",name="制作售后资料单"))
        page.get_by_role("link",name="制作售后资料单").tap()
        expect(page.get_by_role("heading",name="制作售后资料单")).to_be_visible()
        paper=page.locator("#case-paper")
        expect(paper).to_be_visible()
        describe="取景器右侧起雾，常温静置后仍未消散。"
        request="请检查密封情况，并提供维修处理方式。"
        page.locator("#case-description").tap()
        page.locator("#case-description").fill(describe)
        page.locator("#case-description").focus()
        # Simulate a virtual keyboard consuming vertical viewport space. It does not simulate the real keyboard.
        page.set_viewport_size({"width":1194,"height":420})
        page.wait_for_function("()=>document.querySelector('#case-description').getBoundingClientRect().bottom <= innerHeight+2")
        expect(page.locator("#case-description")).to_be_focused()
        fits()
        snap("keyboard-short")
        page.set_viewport_size({"width":1194,"height":834})
        page.locator("#case-request").fill(request)
        file=page.locator('label').filter(has_text="Field 35 凭证.jpg").locator("input")
        file.tap();expect(file).to_be_checked()
        expect(paper).to_contain_text("Field 35 凭证.jpg")
        snap("wide-selected")
        # Rotate and resize into the portrait tablet and then split-screen width without reload.
        for w,h in [(834,1194),(768,1024),(507,834),(390,844)]:
            page.set_viewport_size({"width":w,"height":h})
            fits()
            expect(page.locator("#case-description")).to_have_value(describe)
            expect(page.locator("#case-request")).to_have_value(request)
            expect(file).to_be_checked()
            if w>=760:expect(paper).to_be_visible()
            else:expect(page.locator(".case-small-nav")).to_be_visible()
        page.set_viewport_size({"width":507,"height":834})
        page.locator(".case-small-nav [data-view-to=proof]").tap()
        expect(paper).to_be_visible()
        expect(paper).to_contain_text(describe);expect(paper).to_contain_text(request)
        expect(paper).to_contain_text("Field 35 凭证.jpg")
        for action in ("copy","download","print"):
            primary_target(page.locator(f'[data-case="{action}"]'))
        snap("split-proof")
        page.locator('[data-case="copy"]').tap()
        # Safari permissions and clipboard policies may prefer the manual copy path.
        message=page.locator("#case-message")
        expect(message).to_contain_text("复制")
        if "说明已复制" in message.inner_text() and engine=="chromium":
            copied=page.evaluate("navigator.clipboard.readText()")
            assert request in copied and "Field 35 凭证.jpg" in copied
        if page.locator(".case-copy-manual").count():
            copied=page.locator(".case-copy-manual").input_value()
            assert request in copied and "Field 35 凭证.jpg" in copied
        with page.expect_download() as result:
            page.locator('[data-case="download"]').tap()
        with zipfile.ZipFile(result.value.path()) as z:
            text=z.read("request.txt").decode()
            assert describe in text and request in text
            original=[n for n in z.namelist() if n.startswith("files/")]
            assert len(original)==1 and original[0].endswith(".jpg") and z.read(original[0])==photo
        fits()
        # Expand, then shrink again; the chosen originals are still in the same draft.
        page.set_viewport_size({"width":1194,"height":834})
        expect(file).to_be_checked();expect(paper).to_be_visible();fits()
        assert not errors,errors
        print(f"PASS · {engine} Desktop-UA touch tablet: seven orientations and widths, short keyboard viewport, 48px primary touch targets, same draft/selected JPG across portrait/split/phone, copy path, byte-exact ZIP")
    finally:ctx.close()

if __name__=="__main__":
    engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
    with isolated_server() as origin,sync_playwright() as p:
        executable=os.environ.get("CHROMIUM_EXECUTABLE") if engine=="chromium" else None
        with getattr(p,engine).launch(**({"executable_path":executable} if executable else {})) as browser:run(browser,origin,engine)
