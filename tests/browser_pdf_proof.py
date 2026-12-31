"""Check original PDF identity before choosing which purchase document to share."""
import io
import os
import zipfile
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server


def receipt(merchant):
    # A one-page, renderable receipt. Equal-length vendor names produce equal-sized files.
    text = f"BT /F1 16 Tf 40 90 Td ({merchant} / Receipt 1629) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 320 160] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(text) + text + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    buf=io.BytesIO(b"")
    buf.write(b"%PDF-1.4\n")
    offsets=[0]
    for i, obj in enumerate(objects,1):
        offsets.append(buf.tell())
        buf.write(f"{i} 0 obj\n".encode()+obj+b"\nendobj\n")
    start=buf.tell()
    buf.write(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for pos in offsets[1:]: buf.write(f"{pos:010} 00000 n \n".encode())
    buf.write(f"trailer\n<< /Root 1 0 R /Size {len(offsets)} >>\nstartxref\n{start}\n%%EOF\n".encode())
    return buf.getvalue()


def run(browser, origin, width):
    ctx = browser.new_context(viewport={"width":width,"height":900}, locale="zh-CN", accept_downloads=True)
    page=ctx.new_page(); events=[]; errors=[]
    page.on("download",lambda d: events.append(d))
    page.on("pageerror",lambda e: errors.append(str(e)))
    http=ctx.request
    def register():
        r=http.post(origin+"/api/auth/register",data={"email":uuid4().hex[:12]+"@example.test","name":"Owner","password":"Cedar sample book 82"})
        assert r.status==201, r.status
    try:
        register()
        r=http.post(origin+"/api/items",data={"name":"Travel camera"})
        assert r.status==201
        iid=r.json()["item"]["id"]
        base="/api/items/"+iid
        constants=[receipt("Cedar"),receipt("Maple")]
        assert len(constants[0])==len(constants[1]) and constants[0]!=constants[1]
        uploaded={}
        for data in constants:
            r=http.post(origin+base+"/attachments",multipart={"file":{"name":"发票.pdf","mimeType":"application/pdf","buffer":data}})
            assert r.status==201
            added=set(x["id"] for x in r.json()["item"]["attachments"]) - uploaded.keys()
            assert len(added)==1
            uploaded[added.pop()]=data
        page.goto(origin+"/app")
        page.get_by_role("link",name="Travel camera").first.click()
        page.get_by_role("link",name="制作售后资料单").click()
        rows=page.locator(".case-file-choice")
        expect(rows).to_have_count(2)
        assert rows.locator("button").count()==2, f"{width}px: two PDF rows have {rows.locator('button').count()} ways to check the originals"
        page.locator("#case-description").fill("Confirm the store before sending the invoice.")
        target=None
        names=[]
        for i in range(2):
            row=rows.nth(i); box=row.get_by_role("checkbox"); control=row.get_by_role("button")
            expect(row).to_contain_text(f"同名 {i+1}/2")
            expect(box).not_to_be_checked()
            assert control.bounding_box()["width"]>=44 and control.bounding_box()["height"]>=44
            with page.expect_download() as save: control.click()
            saved=save.value
            names.append(saved.suggested_filename)
            data=Path(saved.path()).read_bytes()
            assert data==uploaded[box.get_attribute("value")]
            if data==constants[1]: target=box
            expect(box).not_to_be_checked()
        assert len(set(names))==2 and all(name.endswith("发票.pdf") for name in names)
        expect(page.locator("#case-description")).to_have_value("Confirm the store before sending the invoice.")
        assert target is not None
        target.check()
        if width<800: page.locator('.case-small-nav [data-view-to="proof"]').click()
        expect(page.locator("#case-count")).to_contain_text("1 份文件")
        with page.expect_download() as result: page.locator('[data-case="download"]').click()
        with zipfile.ZipFile(result.value.path()) as kit:
            originals=[n for n in kit.namelist() if n.startswith("files/")]
            assert len(originals)==1 and kit.read(originals[0])==constants[1]
            assert "同名" not in kit.read("request.txt").decode()
        if width<800: page.locator('.case-small-nav [data-view-to="edit"]').click()
        # A pending download is discarded if the owner leaves this sheet.
        page.evaluate("""() => {
          const request=window.fetch.bind(window);
          window.fetch=async (url,options) => {
            const reply=await request(url,options);
            if (String(url).includes('/attachments/')) {
              await new Promise(resolve => {window.releasePdf=resolve;document.body.dataset.pdfReady='yes';});
            }
            return reply;
          };
          window.restoreFetch=()=>{window.fetch=request;};
        }""")
        rows.first.get_by_role("button").click()
        expect(page.locator("body")).to_have_attribute("data-pdf-ready","yes")
        page.get_by_role("link",name="返回物品档案").click()
        expect(rows).to_have_count(0)
        page.evaluate("() => {window.restoreFetch();window.releasePdf()}")
        page.get_by_role("link",name="制作售后资料单").click()
        expect(rows).to_have_count(2)
        assert len(events)==3
        # A stale tab must not download a previous account's receipts.
        assert http.post(origin+"/api/auth/logout").ok
        register();rows.first.get_by_role("button").click()
        expect(page.get_by_role("heading",name="请重新打开物品库")).to_be_visible()
        assert len(events)==3 and rows.count()==0 and not errors,errors
        print(f"PASS {width}px: checked both complete originals, shared only Maple, and blocked stale account",flush=True)
    finally: ctx.close()


if __name__=="__main__":
    with isolated_server() as origin,sync_playwright() as p:
        engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
        options={"executable_path":os.environ["CHROMIUM_EXECUTABLE"]} if engine=="chromium" and os.environ.get("CHROMIUM_EXECUTABLE") else {}
        with getattr(p,engine).launch(**options) as browser:
            for width in [390,820,1440]: run(browser,origin,width)
