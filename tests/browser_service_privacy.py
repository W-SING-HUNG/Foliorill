"""Compare the same synthetic service selection across preview, copy, print, and ZIP."""
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import zipfile

from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server


def check(browser, base):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, accept_downloads=True, locale="zh-CN")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    # Test the ordinary manual-copy fallback available when the browser denies clipboard access.
    page.add_init_script("Object.defineProperty(navigator,'clipboard',{configurable:true,value:undefined})")
    http = ctx.request
    def post(path, data, status=201):
        r = http.post(base+path, data=data)
        assert r.status == status, (path, r.status)
        return r.json()
    post("/api/auth/register",{"email":"keeper@example.test","name":"Owner Sample","password":"Cedar sample book 82"})
    item = post("/api/items",{"name":"Field recorder", "model":"R13-MODEL", "serial":"SAMPLE-SERIAL-9487",
                               "merchant":"PRIVATE-MERCHANT", "notes":"PRIVATE-ITEM-NOTE", "currency":"HKD", "price":"768.75"})["item"]
    path = "/api/items/"+item["id"]
    post(path+"/events",{"date":"2026-06-10","kind":"检查","title":"Service ticket 72","notes":"PRIVATE-EVENT-MEMO"})
    post(path+"/events",{"date":"2026-06-11","kind":"检查","title":"UNSELECTED-EVENT","notes":"PRIVATE-SECOND"})
    pdf = b"%PDF-1.4\n% First service receipt\n%%EOF\n"
    for name,data in [("Ticket #72.pdf",pdf),("Private record.pdf",b"%PDF-1.4\n% Private source\n%%EOF\n")]:
        r = http.post(base+path+"/attachments",multipart={"file":{"name":name,"mimeType":"application/pdf","buffer":data}})
        assert r.status == 201
    page.goto(base+"/app")
    page.get_by_text("Field recorder", exact=True).first.click()
    page.get_by_role("link",name="制作售后资料单").click()
    expect(page.locator(".case-paper")).to_be_visible()
    page.locator("#case-description").fill("Left input drops on start.")
    page.locator('input[name=fields][value=serial]').check()
    page.locator('input[name=fields][value=price]').check()
    page.get_by_label(re.compile("Service ticket 72")).check()
    page.get_by_role("checkbox", name=re.compile("Ticket #72.pdf")).check()
    page.locator('[data-case=copy]').click()
    expect(page.locator(".case-copy-manual")).to_have_value(re.compile("SAMPLE-SERIAL-9487"))
    page.locator('input[name=fields][value=serial]').uncheck()
    page.locator('input[name=fields][value=price]').uncheck()
    manual=page.locator(".case-copy-manual")
    assert manual.count()==0 or ("SAMPLE-SERIAL-9487" not in manual.input_value() and "768.75" not in manual.input_value()), "手动复制框未随资料选择更新"
    page.locator('[data-case=copy]').click()
    expect(manual).to_have_value(re.compile("Left input drops"))
    copy = manual.input_value()
    selected = ["Field recorder","R13-MODEL","Service ticket 72","Left input drops","Ticket #72.pdf"]
    excluded = ["SAMPLE-SERIAL-9487","768.75","PRIVATE-MERCHANT","PRIVATE-ITEM-NOTE",
                "PRIVATE-EVENT-MEMO","UNSELECTED-EVENT","Private record.pdf","keeper@example.test"]
    def verify_text(value):
        for text in selected: assert text in value, text
        for text in excluded: assert text not in value, text
    verify_text(copy)
    verify_text(page.locator(".case-paper").inner_text())
    with page.expect_download() as saved: page.locator('[data-case=download]').click()
    with zipfile.ZipFile(saved.value.path()) as z:
        assert z.testzip() is None
        assert z.namelist()==["index.html","request.txt","files/01-Ticket #72.pdf"]
        assert z.read(z.namelist()[-1])==pdf
        html=z.read("index.html").decode()
        verify_text(html)
        plain=z.read("request.txt").decode()
        verify_text(plain)
        assert z.read("request.txt") == copy.encode("utf-8-sig"), "复制说明与包内文字不一致"
        assert 'files/01-Ticket%20%2372.pdf' in html
    page.emulate_media(media="print")
    visible=page.locator("body").inner_text()
    verify_text(visible)
    assert "制作售后资料单" not in visible
    # If Poppler is available, verify the actual PDF text independently of the DOM.
    if shutil.which("pdftotext"):
        with tempfile.TemporaryDirectory() as d:
            fn=Path(d)/"sheet.pdf";page.pdf(path=str(fn), format="A4", display_header_footer=False)
            out=subprocess.check_output(["pdftotext",str(fn),"-"]).decode()
            verify_text(" ".join(out.split()))
    assert not errors,errors
    print("PASS · 预览、手动复制、打印与 ZIP 的披露内容一致，撤销选择后不再残留")
    ctx.close()


if __name__ == "__main__":
    with isolated_server() as base,sync_playwright() as runtime:
        options={"executable_path":os.environ["CHROMIUM_EXECUTABLE"]} if os.environ.get("CHROMIUM_EXECUTABLE") else {}
        with runtime.chromium.launch(**options) as browser:check(browser,base)
