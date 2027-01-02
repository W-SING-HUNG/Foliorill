"""Exercise the service counter flow through the real workspace and its downloads."""
from __future__ import annotations

import io
import os
import tempfile
import zipfile
from pathlib import Path
from uuid import uuid4

from PIL import Image
from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server


def run(browser, origin: str) -> None:
    ctx = browser.new_context(viewport={"width":1440,"height":980},locale="zh-CN",timezone_id="Asia/Shanghai",
                              permissions=["clipboard-read","clipboard-write"])
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    def post(path, **opts):
        response = ctx.request.post(origin + path, **opts)
        assert response.ok, (path, response.status, response.text()[:180])
        return response
    def register():
        post("/api/auth/register",data={"email":f"owner-{uuid4().hex[:12]}@example.test",
             "password":f"Cabinet-{uuid4().hex}", "name":"林禾"})
    def snap(name):
        dest=os.environ.get("FOLIORILL_TEST_ARTIFACTS")
        if dest:
            Path(dest).mkdir(parents=True,exist_ok=True)
            page.screenshot(path=Path(dest)/name,animations="disabled")
    def open_sheet():
        page.goto(origin + "/app")
        page.get_by_role("link",name="Field 35 便携相机",exact=False).first.click()
        page.get_by_role("link",name="制作售后资料单").click()
        expect(page.get_by_role("heading",name="制作售后资料单")).to_be_visible()

    try:
        register()
        item=post("/api/items",data={"name":"Field 35 便携相机","brand":"拾光","model":"F35-S","category":"数码电子",
              "purchased_on":"2026-09-12","warranty_until":"2028-09-11","merchant":"山间器物店","price":"2680",
              "currency":"CNY","serial":"PERSONAL-SERIAL-390","notes":"账本私人备注。"}).json()["item"]
        path="/api/items/"+item["id"]
        for title,day in [("清洁镜头，更换腕带","2026-10-03"),("检修快门机构","2026-11-08")]:
            post(path+"/events", data={"kind":"保养","date":day,"title":title,"notes":"维修备注不外发。"})
        receipt=Path(__file__).resolve().parents[1]/"web"/"showcase"/"field35-receipt.png"
        data=receipt.read_bytes()
        post(path+"/attachments",multipart={"file":{"name":"Field 35 购买凭证.png","mimeType":"image/png","buffer":data}})
        im=io.BytesIO()
        Image.new("RGB",(62,31),"#D5DDC5").save(im, format="PNG")
        post(path+"/attachments",multipart={"file":{"name":"家庭私照.png","mimeType":"image/png","buffer":im.getvalue()}})
        open_sheet()
        controls=page.locator("#case-editor")
        paper=page.locator("#case-paper")
        expect(paper).not_to_contain_text("PERSONAL-SERIAL-390")
        expect(controls.locator('input[value="serial"]')).not_to_be_checked()
        expect(controls.locator('input[name="attachment_ids"]:checked')).to_have_count(0)
        expect(controls.locator('input[name="event_ids"]:checked')).to_have_count(0)
        controls.locator('input[name=purpose][value=exchange]').check()
        page.locator("#case-description").fill("取景器右侧起雾，常温静置后仍未消散。")
        page.locator("#case-request").fill("请检查密封情况，并提供换货处理方式。")
        controls.locator('input[value=merchant]').check()
        controls.locator('input[value=price]').check()
        file_choice=controls.locator('label').filter(has_text="Field 35 购买凭证.png")
        file_choice.locator("input").check()
        controls.get_by_role("button",name="查看凭证：Field 35 购买凭证.png").click()
        expect(page.locator("#case-lightbox img")).to_be_visible()
        assert page.locator("#case-lightbox img").evaluate("img => img.complete && img.naturalWidth > 0")
        page.keyboard.press("Escape")
        expect(page.locator("#case-lightbox")).not_to_be_visible()
        controls.locator('label').filter(has_text="检修快门机构").locator("input").check()
        controls.locator('label').filter(has_text="清洁镜头，更换腕带").locator("input").check()
        expect(paper).to_contain_text("换货")
        expect(paper).to_contain_text("Field 35 购买凭证.png")
        exclude=["PERSONAL-SERIAL-390","账本私人备注","维修备注不外发","家庭私照.png"]
        for text in exclude: expect(paper).not_to_contain_text(text)
        for w in [1440,1024,800,799,768,390,320]:
            page.set_viewport_size({"width":w,"height":900})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
            if w<800:
                page.locator(".case-small-nav [data-view-to=edit]").click()
                expect(controls).to_be_visible()
                if w==390:snap("service-sheet-phone-edit.png")
                page.locator(".case-small-nav [data-view-to=proof]").click()
                expect(paper).to_be_visible();expect(controls).not_to_be_visible()
                if w==390:snap("service-sheet-phone-proof.png")
            elif w==1440:
                page.evaluate("window.scrollTo(0,0)")
                snap("service-sheet-desktop.png")
        page.set_viewport_size({"width":1440,"height":980})
        page.locator('[data-case="copy"]').click()
        expect(page.locator("#case-message")).to_contain_text("说明已复制")
        copy=page.evaluate("navigator.clipboard.readText()")
        with page.expect_download() as d:
            page.locator('[data-case="download"]').click()
        with zipfile.ZipFile(d.value.path()) as z:
            text=z.read("request.txt").decode()
            assert z.read("request.txt") == copy.encode("utf-8-sig"), (text,copy)
            for phrase in exclude:
                assert phrase not in text
                assert phrase not in z.read("index.html").decode()
                assert all(phrase not in filename for filename in z.namelist())
            originals=[n for n in z.namelist() if n.startswith("files/")]
            assert len(originals)==1 and z.read(originals[0])==data
        print("PASS · 手机与桌面选择、凭证核对、剪贴板及真实 ZIP 内容和原件一致")
        page.evaluate("window.print=()=>{window.didPrint=true}")
        page.locator('[data-case="print"]').click()
        page.wait_for_function("window.didPrint === true")
        page.emulate_media(media="print")
        expect(paper).to_be_visible();expect(controls).not_to_be_visible()
        expect(page.locator(".case-tools")).not_to_be_visible()
        for phrase in exclude: assert phrase not in page.locator("body").inner_text()
        with tempfile.TemporaryDirectory() as tmp:
            pdf=Path(tmp)/"sheet.pdf";page.pdf(path=str(pdf),format="A4")
            assert pdf.read_bytes().startswith(b"%PDF")
        page.emulate_media(media="screen", reduced_motion="reduce")
        controls.locator('input[value=price]').uncheck()
        assert paper.evaluate("el=>el.getAnimations().length") == 0
        print("PASS · 实际打印样式与 PDF 渲染，减少动态效果")
        sync = ctx.request.patch(origin+path,data={"model":"F35-S II"})
        assert sync.ok
        page.locator('[data-case="download"]').click()
        expect(page.locator("#case-message")).to_contain_text("已保留你的填写")
        expect(paper).to_contain_text("F35-S II")
        expect(page.locator("#case-description")).to_have_value("取景器右侧起雾，常温静置后仍未消散。")
        with page.expect_download() as revised:
            page.locator('[data-case="download"]').click()
        with zipfile.ZipFile(revised.value.path()) as z:
            assert "F35-S II" in z.read("request.txt").decode()
        post("/api/auth/logout");register()
        page.locator('[data-case="copy"]').click()
        expect(page.get_by_role("heading",name="请重新打开物品库")).to_be_visible()
        expect(page.locator("#case-paper")).to_have_count(0)
        assert not errors,errors
        print("PASS · 档案更新必须复核，账户切换取消旧资料单")
    finally: ctx.close()

if __name__ == "__main__":
    with isolated_server() as origin, sync_playwright() as p:
        exe=os.environ.get("CHROMIUM_EXECUTABLE")
        with p.chromium.launch(**({"executable_path":exe} if exe else {})) as browser: run(browser,origin)
