"""An open service sheet safely reconciles a newer version without losing its draft."""
import os
import zipfile
from pathlib import Path
from uuid import uuid4
from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server


def run(browser,origin,width):
    touch=width!=1440
    context=browser.new_context(viewport={"width":width,"height":900},is_mobile=touch,has_touch=touch,
                                locale="zh-CN",reduced_motion="reduce",accept_downloads=True,
                                device_scale_factor=2 if os.environ.get("FOLIORILL_TEST_ARTIFACTS") else 1)
    http=context.request
    def post(path,data):
        r=http.post(origin+path,data=data);assert r.ok,r.text();return r.json()
    try:
        post("/api/auth/register",{"email":uuid4().hex+"@example.test","name":"合成档案","password":"Service record demo 239!"})
        stored=post("/api/items",{"name":"Field 35 便携相机","brand":"拾光","model":"F35-S","merchant":"山间器物店"})["item"]
        iid=stored["id"];path="/api/items/"+iid
        ids={}
        for n in range(12):
            r=post(path+"/events",{"kind":"维修","title":f"维修记录 {n+1:02}","date":f"2026-12-{n+1:02}","notes":f"私有工单 H-{n+1:02}"})
            ids[n+1]=next(e["id"] for e in r["item"]["events"] if e["title"]==f"维修记录 {n+1:02}")
        sample_a=b"%PDF-1.4\n% receipt A\n%%EOF\n"
        sample_b=b"%PDF-1.4\n% receipt B\n%%EOF\n"
        docs={}
        for n,data in (("旧维修凭证.pdf",sample_a),("保留的购入凭证.pdf",sample_b)):
            r=http.post(origin+path+"/attachments",multipart={"file":{"name":n,"mimeType":"application/pdf","buffer":data}})
            assert r.ok,r.text();docs[n]=next(f["id"] for f in r.json()["item"]["attachments"] if f["name"]==n)
        page=context.new_page()
        errors=[];downloads=[]
        page.on("pageerror",lambda err:errors.append(str(err)));page.on("download",lambda d:downloads.append(d))
        page.goto(origin+"/app#case/"+iid)
        expect(page.get_by_role("heading",name="制作售后资料单")).to_be_visible()
        page.locator("#case-description").fill("取景器起雾，常温静置后仍未消散。")
        page.locator("#case-request").fill("请核对工单并安排复检。")
        page.locator('input[name=purpose][value=exchange]').check()
        page.locator('input[name=attachment_ids][value="'+docs["旧维修凭证.pdf"]+'"]').check()
        page.locator('input[name=attachment_ids][value="'+docs["保留的购入凭证.pdf"]+'"]').check()
        picker=page.locator("#case-editor [data-record-search]")
        query=picker.get_by_role("searchbox",name="查找记录")
        query.fill("H-04");picker.get_by_role("checkbox",name="维修记录 04",exact=False).check()
        query.fill("H-02");picker.get_by_role("checkbox",name="维修记录 02",exact=False).check()
        expect(picker.get_by_role("status")).to_contain_text("已选 2 条")
        # An original fetched before another window removes it must not start
        # a private download once the current sheet has learned about deletion.
        page.evaluate("""attachment=>{
          const request=window.fetch.bind(window);
          window.fetch=async (url,options)=>{
            const response=await request(url,options);
            if(String(url).endsWith('/attachments/'+attachment))await new Promise(resolve=>{
              window.releaseOldOriginal=resolve;document.body.dataset.originalWaiting='yes';
            });
            return response;
          };
        }""",docs["旧维修凭证.pdf"])
        page.locator('[data-file="'+docs["旧维修凭证.pdf"]+'"]').click()
        expect(page.locator("body")).to_have_attribute("data-original-waiting","yes")
        query.focus()
        query.evaluate("el=>el.scrollIntoView({block:'center',behavior:'instant'})")
        page.evaluate("document.activeElement.setSelectionRange(0,4)")
        before=query.bounding_box()["y"]
        mobile_nav=page.locator(".case-small-nav [data-view-to=proof]")
        marker=mobile_nav if width<800 else page.locator(".case-revision-jump")
        if width<800: old_nav=mobile_nav.bounding_box()
        # The same account corrects a selected record and removes a selected original in another window.
        latest=http.get(origin+path).json()["item"]
        r=http.patch(origin+path+"/events/"+ids[4],headers={"If-Match":'"'+latest["updated_at"]+'"'},data={"title":"维修已复核 04"})
        assert r.ok,r.text()
        assert http.delete(origin+path+"/attachments/"+docs["旧维修凭证.pdf"]).ok
        latest=http.get(origin+path).json()["item"]
        r=http.delete(origin+path+"/events/"+ids[2]);assert r.ok,r.text()
        extra=http.post(origin+path+"/attachments",multipart={"file":{"name":"新增未选发票.pdf","mimeType":"application/pdf","buffer":b"%PDF-1.4\n% extra\n%%EOF\n"}})
        assert extra.ok,extra.text()
        extraid=next(f["id"] for f in extra.json()["item"]["attachments"] if f["name"]=="新增未选发票.pdf")
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        notice=page.locator(".case-revision")
        expect(notice).to_be_visible(timeout=6000)
        expect(notice).to_contain_text("档案有更新")
        # Until explicit review, draft, selection, search and paper remain as reviewed.
        expect(page.locator("#case-description")).to_have_value("取景器起雾，常温静置后仍未消散。")
        expect(query).to_have_value("H-02")
        expect(query).to_be_focused()
        assert abs(query.bounding_box()["y"]-before)<=12,(before,query.bounding_box())
        expect(page.locator("#case-paper")).to_contain_text("维修记录 04")
        expect(notice).to_contain_text("1 条");expect(notice).to_contain_text("1 份")
        expect(notice).to_contain_text("旧维修凭证.pdf")
        expect(notice).to_contain_text("维修记录 04")
        expect(notice).to_contain_text("维修记录 04 → 维修已复核 04")
        assert query.evaluate("el=>[el.selectionStart,el.selectionEnd]")==[0,4]
        # An update learned deep in the editor is visible without jumping away
        # from the focused query. The existing nav/preview control moves to the
        # complete notice only on the user's explicit action.
        assert notice.bounding_box()["y"]<0,notice.bounding_box()
        marker_box=marker.bounding_box()
        assert marker_box, "A persistent pending-status action must exist in the current view."
        if marker_box["y"]>=0 and marker_box["y"]+marker_box["height"]<=900:
            expect(marker).to_be_in_viewport(ratio=1)
        else:
            # At the end of a short/two-column document the sticky preview
            # stops at its containing block. Announce once in the viewport;
            # the persistent action remains available when navigating back.
            expect(page.locator("#toast")).to_contain_text("档案有更新，核对后再输出。")
            expect(page.locator("#toast")).to_be_in_viewport(ratio=1)
        expect(marker).to_contain_text("资料待核对")
        assert marker.bounding_box()["height"]>=44,marker.bounding_box()
        if width<800:
            new_nav=mobile_nav.bounding_box()
            assert abs(new_nav["width"]-old_nav["width"])<=1 and abs(new_nav["height"]-old_nav["height"])<=1,(new_nav,old_nav)
        page.evaluate("window.releaseOldOriginal()")
        expect(page.locator(".case-file-message")).to_contain_text("原件已移除")
        assert not downloads
        marker.click()
        expect(notice).to_be_in_viewport(ratio=.95)
        expect(notice.locator(".case-revision-title")).to_be_focused()
        expect(notice).to_contain_text("档案有更新")
        expect(page.locator("#case-paper")).to_contain_text("维修记录 04")
        artifact=os.environ.get("FOLIORILL_TEST_ARTIFACTS")
        if artifact:
            dest=Path(artifact);dest.mkdir(parents=True,exist_ok=True)
            page.evaluate("document.activeElement.blur()")
            notice.screenshot(path=str(dest/f"case-refresh-{width}.png"),animations="disabled",scale="device")
        # On phone the proof tab is a separate view; either way output is blocked until review.
        if width<800: page.locator('.case-small-nav [data-view-to=proof]').click()
        expect(page.locator('[data-case="download"]')).to_be_disabled()
        expect(page.locator(".case-revision-output")).to_be_visible()
        assert not downloads
        # Native browser print (not only the app's disabled print button)
        # must not expose revision comparisons or a now-stale sheet.
        page.emulate_media(media="print")
        expect(notice).not_to_be_visible()
        expect(marker).not_to_be_visible()
        expect(page.locator("#case-paper")).not_to_be_visible()
        expect(page.locator(".case-print-hold")).to_be_visible()
        printed=page.locator("body").inner_text()
        assert "旧维修凭证.pdf" not in printed and "维修记录 02" not in printed
        page.emulate_media(media="screen")
        page.locator(".case-revision-output").get_by_role("button",name="核对更新").click()
        expect(page.locator("#case-paper")).to_contain_text("维修已复核 04")
        if width<800:expect(mobile_nav).to_have_text("核对资料单")
        else:expect(marker).not_to_be_visible()
        expect(page.locator("#case-paper")).not_to_contain_text("维修记录 02")
        expect(page.locator("#case-paper")).not_to_contain_text("旧维修凭证.pdf")
        expect(page.locator("#case-paper")).to_contain_text("保留的购入凭证.pdf")
        expect(page.locator("#case-paper")).not_to_contain_text("新增未选发票.pdf")
        page.emulate_media(media="print")
        expect(notice).not_to_be_visible()
        expect(page.locator(".case-print-hold")).not_to_be_visible()
        expect(page.locator("#case-paper")).to_be_visible()
        printed=page.locator("body").inner_text()
        assert "维修已复核 04" in printed and "旧维修凭证.pdf" not in printed and "维修记录 02" not in printed
        assert "新增未选发票.pdf" not in printed and "私有工单" not in printed
        page.emulate_media(media="screen")
        with page.expect_download() as d:page.locator('[data-case="download"]').click()
        with zipfile.ZipFile(d.value.path()) as z:
            text=z.read("request.txt").decode()
            assert "维修已复核 04" in text and "维修记录 02" not in text and "私有工单" not in text
            originals=[n for n in z.namelist() if n.startswith("files/")]
            assert len(originals)==1 and z.read(originals[0])==sample_b
        if width<800: page.locator('.case-small-nav [data-view-to=edit]').click()
        expect(query).to_have_value("H-02")
        expect(page.locator("#case-description")).to_have_value("取景器起雾，常温静置后仍未消散。")
        expect(page.locator('input[name=attachment_ids][value="'+docs["保留的购入凭证.pdf"]+'"]')).to_be_checked()
        expect(page.locator('input[name=attachment_ids][value="'+extraid+'"]')).not_to_be_checked()
        # Read failures preserve the current view and permit an explicit retry.
        def no_read(route):
            if route.request.method=="GET":route.abort()
            else:route.continue_()
        page.route(origin+path+"?include=relationships,actions",no_read)
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(notice).to_contain_text("暂未同步档案")
        expect(page.locator("#case-description")).to_have_value("取景器起雾，常温静置后仍未消散。")
        page.unroute(origin+path+"?include=relationships,actions",no_read)
        notice.get_by_role("button",name="重新读取").click()
        expect(notice).not_to_contain_text("暂未同步档案")
        # A revision discovered while a valid old download is pending must
        # prevent that response from silently starting an outgoing download.
        if width<800:page.locator('.case-small-nav [data-view-to=proof]').click()
        page.evaluate("""() => {
          const request=window.fetch.bind(window);
          window.fetch=async (url,options) => {
            const response=await request(url,options);
            if (String(url).endsWith('/service-kit.zip')) await new Promise(resolve=>{
              window.releaseOldKit=resolve;document.body.dataset.kitWaiting='yes';
            });
            return response;
          };
        }""")
        page.locator('[data-case="download"]').click()
        expect(page.locator("body")).to_have_attribute("data-kit-waiting","yes")
        latest=http.get(origin+path).json()["item"]
        r=http.patch(origin+path+"/events/"+ids[4],headers={"If-Match":'"'+latest["updated_at"]+'"'},data={"title":"维修二次复核 04"})
        assert r.ok,r.text()
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(notice).to_contain_text("档案有更新")
        page.evaluate("window.releaseOldKit()")
        expect(page.locator("#case-message")).to_contain_text("核对")
        expect(page.locator('[data-case="download"]')).to_be_disabled()
        assert len(downloads)==1
        page.locator(".case-revision-output").get_by_role("button",name="核对更新").click()
        expect(page.locator("#case-paper")).to_contain_text("维修二次复核 04")
        # A confirmed deletion is terminal for this open sheet and leaves text available.
        assert http.delete(origin+path).ok
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(notice).to_contain_text("档案已移除")
        expect(page.locator('[data-case="download"]')).to_be_disabled()
        assert len(downloads)==1
        if width<800:page.locator('.case-small-nav [data-view-to=edit]').click()
        expect(page.locator("#case-description")).to_have_value("取景器起雾，常温静置后仍未消散。")
        assert not errors,errors
        fresh=post("/api/items",{"name":"镜头档案"})["item"];other="/api/items/"+fresh["id"]
        image=(Path(__file__).resolve().parents[1]/"web"/"showcase"/"field35-receipt.png").read_bytes()
        r=http.post(origin+other+"/attachments",multipart={"file":{"name":"购入凭证.png","mimeType":"image/png","buffer":image}})
        assert r.ok,r.text();aid=r.json()["item"]["attachments"][0]["id"]
        page.goto(origin+"/app#case/"+fresh["id"])
        page.locator('input[name=attachment_ids][value="'+aid+'"]').check()
        page.locator('[data-file="'+aid+'"]').click()
        expect(page.locator("#case-lightbox img")).to_be_visible()
        assert http.delete(origin+other+"/attachments/"+aid).ok
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(page.locator(".case-revision")).to_contain_text("购入凭证.png")
        expect(page.locator("#case-lightbox")).not_to_be_visible()
        expect(page.locator("#case-lightbox img")).to_have_count(0)
        expect(page.locator('input[name=attachment_ids][value="'+aid+'"]')).to_be_checked()
        page.locator(".case-revision").get_by_role("button",name="核对更新").click()
        expect(page.locator('input[name=attachment_ids][value="'+aid+'"]')).to_have_count(0)
        assert not errors,errors
        print(f"PASS {width}px · foreground revision, preserved draft, explicit review, exact selected output",flush=True)
    finally:context.close()


if __name__=="__main__":
    with isolated_server() as origin,sync_playwright() as pw:
        engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
        exe=os.environ.get("WEBKIT_EXECUTABLE" if engine=="webkit" else "CHROMIUM_EXECUTABLE")
        with getattr(pw,engine).launch(**({"executable_path":exe} if exe else {})) as browser:
            for width in (390,820,1440):run(browser,origin,width)
