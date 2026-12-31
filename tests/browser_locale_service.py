"""Bilingual service documents and handoff through the production browser surfaces."""
from __future__ import annotations

import os
import zipfile
from pathlib import Path
from uuid import uuid4
from urllib.parse import urlsplit,parse_qs
from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server


def check_local_text(page, selectors):
    """Actual rendered text and icons must remain inside their own controls."""
    result=page.evaluate("""selectors=>{
      const width=document.documentElement.clientWidth,issues=[];
      const visible=e=>e.getClientRects().length&&e.getBoundingClientRect().width>2&&
        e.getBoundingClientRect().height>2&&!e.closest('[hidden],.sr-only,[aria-hidden=true]')&&
        getComputedStyle(e).visibility==='visible';
      const outside=(r,b)=>r.left<Math.max(0,b.left)-2||r.right>Math.min(width,b.right)+2;
      for(const owner of document.querySelectorAll(selectors)){
        if(!visible(owner))continue;
        const b=owner.getBoundingClientRect(),interactive=owner.matches('button,a.btn,select');
        if(b.left<-1||b.right>width+1||(interactive&&(b.width<43.9||b.height<43.9)))issues.push(['control',owner.className,owner.textContent.trim(),b.width,b.height]);
        const walker=document.createTreeWalker(owner,NodeFilter.SHOW_TEXT);
        while(walker.nextNode()){
          const n=walker.currentNode;
          if(!n.textContent.trim()||!visible(n.parentElement)||n.parentElement.closest('svg'))continue;
          const range=document.createRange();range.selectNodeContents(n);
          for(const r of range.getClientRects())if(r.width>1&&(outside(r,b)||interactive&&(r.top<b.top-3||r.bottom>b.bottom+3)))
            issues.push(['text',n.textContent.trim(),b.width,r.width]);
        }
        if(interactive)for(const icon of owner.querySelectorAll('svg')){
          const r=icon.getBoundingClientRect();
          if(r.width&&r.height&&(outside(r,b)||r.top<b.top-2||r.bottom>b.bottom+2))issues.push(['icon',owner.textContent.trim(),b.width,r.width]);
        }
      }
      return {width,scroll:document.documentElement.scrollWidth,issues};
    }""",selectors)
    assert result["scroll"]<=result["width"]+1 and not result["issues"],result


def set_text_scale(page, scale):
    result=page.evaluate("scale=>{document.documentElement.style.fontSize=scale===100?'':scale+'%';return parseFloat(getComputedStyle(document.documentElement).fontSize)}",scale)
    assert abs(result-16*scale/100)<.1,result


def check_pass_header(page,width,height):
    """The localized document keeps the shared masthead and a first-screen language control."""
    layout=page.evaluate("""()=>{
      const box=x=>{const r=x.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height,right:r.right,bottom:r.bottom}};
      const header=box(document.querySelector('.pass-nav')),logo=box(document.querySelector('.pass-nav .brand img'));
      const brand=box(document.querySelector('.pass-nav .brand')),actions=[...document.querySelectorAll('.pass-account-actions a')].filter(e=>e.getClientRects().length).map(box);
      const lang=box(document.querySelector('.pass-locale select')),context=box(document.querySelector('.pass-context'));
      return {header,logo,brand,actions,lang,context};
    }""")
    expected=64 if width<600 or (height<=540 and width>height) else 72
    assert abs(layout["header"]["h"]-expected)<=1,layout
    assert abs(layout["logo"]["y"]+layout["logo"]["h"]/2-(expected-1)/2)<=1,layout
    assert layout["lang"]["h"]>=43.9 and layout["lang"]["w"]>=43.9,layout
    assert layout["lang"]["y"]>=layout["context"]["y"] and layout["lang"]["bottom"]<=height,layout
    assert layout["lang"]["right"]<=width+1 and layout["brand"]["right"]<=layout["actions"][0]["x"]+1,layout
    assert all(a["h"]>=43.9 and a["w"]>=43.9 and a["right"]<=width+1 for a in layout["actions"]),layout


def run(browser, origin, width, height=900):
    touch=width!=1440
    owner=browser.new_context(viewport={"width":width,"height":height},locale="zh-CN",
                              timezone_id="America/Los_Angeles",has_touch=touch,is_mobile=touch,
                              reduced_motion="reduce",accept_downloads=True)
    http=owner.request
    def post(path,data):
        r=http.post(origin+path,data=data);assert r.ok,r.text();return r.json()
    def change_interface(page,lang):
        candidates=[candidate for candidate in page.locator("[data-locale-select]").all() if candidate.is_visible()]
        if not candidates:
            for toggle in page.locator("details:has([data-locale-select]) > summary").all():
                if toggle.is_visible():
                    toggle.click()
                    candidates=[candidate for candidate in page.locator("[data-locale-select]").all() if candidate.is_visible()]
                    if candidates: break
        if candidates:candidates[0].select_option(lang)
        else:raise AssertionError("The production workspace language selector is not reachable")
        expect(page.locator("html")).to_have_attribute("lang",lang)
    try:
        post("/api/auth/register",{"email":uuid4().hex+"@example.test","name":"Locale owner","password":"A long service packet passphrase!"})
        stored=post("/api/items",{"name":"Field 35 相机 / Camera","brand":"拾光","model":"F35-S",
             "purchased_on":"2026-01-02","warranty_until":"2028-01-02","merchant":"山间器物店",
             "currency":"CHF","price":"2680.1234","serial":"PRIVATE-SERIAL","notes":"Never disclose these notes."})["item"]
        path="/api/items/"+stored["id"]
        ids={}
        for n in range(10):
            result=post(path+"/events",{"kind":"维修" if n==3 else "维护","title":f"记录 {n+1:02} / Record","date":f"2026-12-{n+1:02}","notes":f"PRIVATE H-{n+1:02}"})
            ids[n+1]=next(e["id"] for e in result["item"]["events"] if e["title"]==f"记录 {n+1:02} / Record")
        a=b"%PDF-1.4\n% Original A\n%%EOF\n";b=b"%PDF-1.4\n% Original B\n%%EOF\n"
        files={}
        for name,body in [("原始凭证 A.pdf",a),("Private document B.pdf",b)]:
            response=http.post(origin+path+"/attachments",multipart={"file":{"name":name,"mimeType":"application/pdf","buffer":body}})
            assert response.ok,response.text()
            files[name]=next(f["id"] for f in response.json()["item"]["attachments"] if f["name"]==name)
        page=owner.new_page();errors=[];page.on("pageerror",lambda error:errors.append(str(error)))
        page.goto(origin+"/app#case/"+stored["id"])
        expect(page.locator(".case-heading h1")).to_have_text("制作售后资料单")
        draft="取景器起雾 / Lens fogging & glare"
        page.locator("#case-description").fill(draft)
        page.locator("#case-request").fill("请检查密封 / Please check seals")
        page.locator('input[name=purpose][value=repair]').check()
        page.locator('input[name=fields][value=merchant]').check()
        page.locator('input[name=fields][value=price]').check()
        page.locator('input[name=attachment_ids][value="'+files["原始凭证 A.pdf"]+'"]').check()
        query=page.locator(".record-search-controls input")
        query.fill("H-05")
        page.locator('input[name=event_ids][value="'+ids[5]+'" ]').check()
        query.fill("H-04")
        page.locator('input[name=event_ids][value="'+ids[4]+'"]').check()
        expect(page.locator("#case-paper")).to_contain_text("记录 04 / Record")
        if width<800:page.locator('.case-small-nav [data-view-to=proof]').click()
        selector=page.locator("#case-output-language")
        selector.select_option("en")
        expect(page.locator("#case-paper")).to_have_attribute("lang","en")
        expect(page.locator("#case-paper")).to_contain_text("Service packet")
        expect(page.locator("#case-paper")).to_contain_text("Requested resolution")
        expect(page.locator("#case-paper")).to_contain_text("2026-12-04 · Repair")
        expect(page.locator("#case-paper")).to_contain_text("2026-12-05 · 维护")
        expect(page.locator("#case-paper")).to_contain_text("CHF")
        expect(page.locator("#case-paper")).to_contain_text(draft)
        expect(page.locator("#case-paper")).to_contain_text("原始凭证 A.pdf")
        expect(page.locator(".case-heading h1")).to_have_text("制作售后资料单")
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
        # Independent output language never changes the item or draft.
        assert http.get(origin+path).json()["item"]["name"]==stored["name"]
        if width<800:page.locator('.case-small-nav [data-view-to=edit]').click()
        expect(query).to_have_value("H-04")
        expect(page.locator("#case-description")).to_have_value(draft)
        assert page.locator('input[name=event_ids][value="'+ids[4]+'"]').is_checked()
        # Staged changes and selected original survive a UI locale switch.
        latest=http.get(origin+path).json()["item"]
        edit=http.patch(origin+path+"/events/"+ids[4],headers={"If-Match":'"'+latest["updated_at"]+'"'},data={"title":"已复核 04 / Reviewed"})
        assert edit.ok,edit.text()
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(page.locator(".case-revision")).to_contain_text("档案有更新")
        change_interface(page,"en")
        expect(page.locator(".case-heading h1")).to_have_text("Prepare a service packet")
        expect(page.locator(".record-search-results .case-choice small")).to_contain_text("Repair")
        expect(page.locator(".record-search-results .case-choice small")).not_to_contain_text("维修")
        expect(page.locator(".case-revision")).to_contain_text("Record updated")
        expect(page.locator(".case-revision")).to_contain_text("记录 04 / Record → 已复核 04 / Reviewed")
        expect(page.locator("#case-description")).to_have_value(draft)
        expect(query).to_have_value("H-04")
        expect(page.locator('input[name=event_ids][value="'+ids[4]+'"]')).to_be_checked()
        expect(page.locator('input[name=attachment_ids][value="'+files["原始凭证 A.pdf"]+'"]')).to_be_checked()
        if width<800:page.locator('.case-small-nav [data-view-to=proof]').click()
        expect(page.locator('[data-case="download"]')).to_be_disabled()
        expect(page.locator("#case-paper")).to_contain_text("记录 04 / Record")
        page.locator("#case-output-language").select_option("zh-CN")
        expect(page.locator("#case-paper")).to_have_attribute("lang","zh-CN")
        expect(page.locator("#case-paper")).to_contain_text("售后资料单")
        expect(page.locator("#case-paper")).to_contain_text("2026-12-04 · 维修")
        expect(page.locator('[data-case="download"]')).to_be_disabled()
        page.locator("#case-output-language").select_option("en")
        page.locator(".case-revision-output [data-case=review-update]").click()
        expect(page.locator("#case-paper")).to_contain_text("已复核 04 / Reviewed")
        expect(page.locator("#case-paper")).not_to_contain_text("Never disclose")
        expect(page.locator("#case-paper")).not_to_contain_text("PRIVATE")
        expect(page.locator("#case-paper")).not_to_contain_text("Private document B.pdf")
        artifacts=os.environ.get("FOLIORILL_TEST_ARTIFACTS")
        if artifacts:
            target=Path(artifacts);target.mkdir(parents=True,exist_ok=True)
            page.evaluate("document.activeElement.blur()")
            page.locator("#case-proof").scroll_into_view_if_needed()
            page.screenshot(path=str(target/f"case-en-{width}.png"),animations="disabled")
        # Text enlargement must not hide document controls or split an action
        # across its own edge. The actual output runs through the enlarged view.
        geometry=".case-language label,.case-language select,.case-language small,.case-tools .btn"
        check_local_text(page,geometry)
        set_text_scale(page,200)
        check_local_text(page,geometry)
        page.locator("#case-output-language").select_option("zh-CN")
        expect(page.locator("#case-paper")).to_contain_text("售后资料单")
        page.locator("#case-output-language").select_option("en")
        check_local_text(page,geometry)
        # The real copy handler and downloadable ZIP are compared byte for byte.
        # A test clipboard sink avoids operating-system clipboard differences in WebKit.
        page.evaluate("Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async s=>{window.copiedPacket=s}}})")
        page.locator('[data-case=copy]').click()
        expect(page.locator("#case-message")).to_contain_text("Summary copied")
        copied=page.evaluate("window.copiedPacket")
        with page.expect_download() as download:page.locator('[data-case=download]').click()
        with zipfile.ZipFile(download.value.path()) as z:
            assert z.read("request.txt").decode()==copied
            exported=z.read("index.html").decode()
            assert '<html lang="en">' in exported and "Service packet" in exported and "Requested resolution" in exported
            assert draft in copied and "已复核 04 / Reviewed" in copied
            assert "2026-12-04 · Repair" in copied and "2026-12-05 · 维护" in copied
            assert "Repair" in exported and "维护" in exported
            source={r["id"]:r["kind"] for r in http.get(origin+path).json()["item"]["events"]}
            assert source[ids[4]]=="维修" and source[ids[5]]=="维护",source
            originals=[n for n in z.namelist() if n.startswith("files/")]
            assert len(originals)==1 and z.read(originals[0])==a
            assert "PRIVATE" not in copied and "PRIVATE" not in exported
        set_text_scale(page,100)
        page.emulate_media(media="print")
        expect(page.locator("#case-output-language")).not_to_be_visible()
        expect(page.locator("#case-paper")).to_be_visible()
        expect(page.locator("#case-paper")).to_contain_text("Service packet")
        page.emulate_media(media="screen")
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
        if width<800:page.locator('.case-small-nav [data-view-to=edit]').click()
        change_interface(page,"zh-CN")
        expect(page.locator(".case-heading h1")).to_have_text("制作售后资料单")
        expect(page.locator("#case-description")).to_have_value(draft)
        expect(query).to_have_value("H-04")
        expect(page.locator("#case-paper")).to_have_attribute("lang","en")
        assert not errors,errors

        # Same published handoff and data, displayed in the recipient's chosen language.
        shared=post(path+"/passes",{"fields":["brand","purchased_on","warranty_until"],"expires_days":7})["pass"]
        visitor=browser.new_context(viewport={"width":width,"height":height},locale="zh-CN",timezone_id="America/Los_Angeles",
                                    is_mobile=touch,has_touch=touch,reduced_motion="reduce")
        try:
            viewing=visitor.new_page();view_errors=[];viewing.on("pageerror",lambda err:view_errors.append(str(err)))
            viewing.goto(origin+shared["url"])
            expect(viewing.locator("#pass-card")).to_have_attribute("data-state","valid")
            exact=viewing.url;instant=viewing.locator("#expires-at").get_attribute("datetime")
            viewing.locator("[data-locale-select]").select_option("en")
            expect(viewing.locator("html")).to_have_attribute("lang","en")
            expect(viewing.locator(".pass-nav .brand strong")).to_have_text("Foliorill")
            expect(viewing.locator(".pass-nav .brand>span")).not_to_be_visible()
            expect(viewing.locator(".pass-nav .brand")).to_have_attribute("aria-label","Foliorill home")
            check_pass_header(viewing,width,height)
            geometry=".field-specs dt,.field-specs dd,.pass-locale select,.pass-account-actions .btn"
            check_local_text(viewing,geometry)
            set_text_scale(viewing,200)
            check_local_text(viewing,geometry)
            viewing.locator("[data-locale-select]").select_option("zh-CN")
            expect(viewing.locator("#specs dt")).to_have_text("品牌")
            check_local_text(viewing,geometry)
            viewing.locator("[data-locale-select]").select_option("en")
            expect(viewing.locator("#specs dt")).to_have_text("Brand")
            check_local_text(viewing,geometry)
            set_text_scale(viewing,100)
            expect(viewing.locator("#name")).to_have_text(stored["name"])
            expect(viewing.locator("#specs dt")).to_have_text("Brand")
            expect(viewing.locator('#item-dates time[datetime="2026-01-02"]')).to_have_text("Jan 2, 2026")
            assert viewing.locator("#expires-at").get_attribute("datetime")==instant
            before,after=urlsplit(exact),urlsplit(viewing.url)
            assert before.path==after.path and before.netloc==after.netloc
            assert {k:v for k,v in parse_qs(before.query).items() if k!="lang"}=={k:v for k,v in parse_qs(after.query).items() if k!="lang"}
            expect(viewing.locator("#pass-card")).not_to_contain_text("PRIVATE-SERIAL")
            assert viewing.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            if artifacts:
                viewing.evaluate("window.scrollTo(0,0)")
                viewing.locator("body").evaluate("()=>document.activeElement.blur()")
                viewing.screenshot(path=str(target/f"pass-en-{width}.png"),animations="disabled")
            viewing.emulate_media(media="print")
            expect(viewing.locator(".pass-locale")).not_to_be_visible()
            expect(viewing.locator('#item-dates time[datetime="2026-01-02"]')).to_be_visible()
            viewing.emulate_media(media="screen")
            viewing.locator("[data-locale-select]").select_option("zh-CN")
            expect(viewing.locator("#specs dt")).to_have_text("品牌")
            expect(viewing.locator(".pass-nav .brand strong")).to_have_text("物续笺")
            check_pass_header(viewing,width,height)
            expect(viewing.locator("#name")).to_have_text(stored["name"])
            assert not view_errors,view_errors
        finally:visitor.close()
        print(f"PASS {width}×{height}: independent packet language, draft and update preserved, handoff snapshot unchanged",flush=True)
    finally:owner.close()


if __name__=="__main__":
    with isolated_server() as origin,sync_playwright() as pw:
        engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
        exe=os.environ.get("WEBKIT_EXECUTABLE" if engine=="webkit" else "CHROMIUM_EXECUTABLE")
        with getattr(pw,engine).launch(**({"executable_path":exe} if exe else {})) as browser:
            for width,height in ((320,568),(375,812),(390,844),(820,1180),(1440,900)):
                run(browser,origin,width,height)
