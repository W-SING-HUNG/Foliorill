"""Bilingual public journeys preserve state and keep controls usable on all three devices."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import re
import zipfile
from urllib.parse import urlparse, parse_qs
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server

SIZES=((320,568,True),(390,844,True),(820,1180,True),(1440,900,False),(844,390,True))

def choose(page,language,keyboard=False):
    mobile=page.locator(".overview-menu summary")
    if mobile.count() and mobile.is_visible():
        trigger=mobile;target=page.locator(".overview-menu-panel [data-locale-choice='"+language+"']")
    else:
        trigger=page.locator(".locale-switch summary");target=page.locator(".locale-switch [data-locale-choice='"+language+"']")
    if keyboard:
        trigger.focus();trigger.press("Enter");target.focus();target.press("Enter")
        expect(trigger).to_be_focused()
    else:trigger.click();target.click()
    expect(page.locator("html")).to_have_attribute("lang",language)

def bounds(page,label):
    metrics=page.evaluate("""()=>{
        const root=document.documentElement;
        const nav=document.querySelector('.topbar .nav-inner');
        const rect=e=>e.getBoundingClientRect();
        const children=nav?[...nav.querySelectorAll(':scope > .brandmark,:scope > nav > a,:scope > nav > details > summary')].filter(e=>e.getClientRects().length).map(e=>[e.textContent.trim(),...['left','right','top','bottom','width','height'].map(k=>rect(e)[k])]):[];
        const collisions=[];
        for(let i=0;i<children.length;i++)for(let j=i+1;j<children.length;j++){
          const a=children[i],b=children[j];if(Math.min(a[2],b[2])-Math.max(a[1],b[1])>1&&Math.min(a[4],b[4])-Math.max(a[3],b[3])>1)collisions.push([a,b]);
        }
        return {scroll:root.scrollWidth,client:root.clientWidth,children,collisions};
    }""")
    assert metrics["scroll"]<=metrics["client"]+1,(label,metrics)
    assert not metrics["collisions"],(label,metrics)
    for name,left,right,top,bottom,width,height in metrics["children"]:
        assert left>=-1 and right<=metrics["client"]+1 and height>=43.9,(label,name,left,right,height)
    # Labels and controls should fit their containing card, not just be clipped.
    invalid=page.evaluate("""()=>{
      const selectors=['.hero-phases button','.folio-switches a','.workspace-tabs button','.sample-kit-actions button','.locale-links a'];
      return [...document.querySelectorAll(selectors.join(','))].filter(n=>n.getClientRects().length&&n.clientWidth>0&&(n.scrollWidth>n.clientWidth+1||n.scrollHeight>n.clientHeight+1)).map(n=>[n.textContent.trim(),n.clientWidth,n.scrollWidth,n.clientHeight,n.scrollHeight]);
    }""")
    assert not invalid,(label,invalid)

def check_query_continuity(browser,origin):
    owner=browser.new_context(locale="zh-CN")
    try:
        r=owner.request.post(origin+"/api/auth/register",data={"name":"Example owner","email":uuid4().hex+"@example.test","password":"A long example locale password!"})
        assert r.ok,r.text()
        r=owner.request.post(origin+"/api/items",data={"name":"Example camera","brand":"Fieldlight"})
        assert r.ok,r.text();item=r.json()["item"]
        r=owner.request.post(origin+"/api/items/"+item["id"]+"/passes",data={"fields":["brand"],"expires_days":7})
        assert r.ok,r.text()
        share="/p/"+r.json()["pass"]["url"].split("/")[-1]
    finally:owner.close()
    ctx=browser.new_context(locale="en-US",viewport={"width":390,"height":844},has_touch=True,is_mobile=True,reduced_motion="reduce")
    try:
        page=ctx.new_page()
        for route,selector,expected in [
            ("/missing-example?lang=en&ref=example#anchor",".status-footer [data-locale-choice='zh-CN']",{"ref":["example"]}),
            ("/login?mode=recover&method=key&lang=en&next=%2Fapp#anchor",".auth-footer [data-locale-select]",{"mode":["recover"],"method":["key"],"next":["/app"]}),
            (share+"?lang=en&ref=example#anchor",".pass-context [data-locale-select]",{"ref":["example"]}),
        ]:
            page.goto(origin+route);expect(page.locator("html")).to_have_attribute("lang","en")
            recovery=route.startswith("/login")
            if recovery:
                expect(page.locator("#gate-form button[type=submit]")).to_have_text("Reset password")
                expect(page.locator("#recovery-code")).to_be_visible()
            elif route.startswith("/p/"):expect(page.locator("#name")).to_have_text("Example camera")
            else:page.wait_for_function("""()=>document.querySelector('.status-footer [data-locale-choice="zh-CN"]').href.includes('ref=example')""")
            control=page.locator(selector);expect(control).to_be_visible()
            if control.evaluate("n=>n.tagName==='SELECT'"):control.select_option("zh-CN")
            else:control.click()
            expect(page.locator("html")).to_have_attribute("lang","zh-CN")
            url=urlparse(page.url);args=parse_qs(url.query)
            assert args.get("lang")==["zh-CN"] and url.path==urlparse(route).path and url.fragment=="anchor",(route,url)
            assert all(args.get(k)==value for k,value in expected.items()),(route,args)
            # The language marker changes on the old document before the
            # account screen loads its localized form. Wait for the visible
            # control a reader uses, then issue a separate manual refresh.
            if recovery:
                expect(page.locator("#gate-form button[type=submit]")).to_have_text("重设密码")
                expect(page.locator("#recovery-code")).to_be_visible()
            page.reload();expect(page.locator("html")).to_have_attribute("lang","zh-CN")
            after=urlparse(page.url);assert after.fragment=="anchor" and parse_qs(after.query)==args,(after,args)
            if recovery:
                expect(page.locator("#gate-form button[type=submit]")).to_have_text("重设密码")
                expect(page.locator("#recovery-code")).to_be_visible()
            elif route.startswith("/p/"):expect(page.locator("#name")).to_have_text("Example camera")
    finally:ctx.close()
    print("PASS explicit language URLs preserve recovery mode, public share and missing-page route on reload; localized recovery form verified before and after refresh",flush=True)

def check(browser,origin,artifacts=None):
    check_query_continuity(browser,origin)
    for width,height,touch in SIZES:
        c=browser.new_context(viewport={"width":width,"height":height},has_touch=touch,is_mobile=touch and width<=844,locale="en-US",reduced_motion="reduce",accept_downloads=True)
        p=c.new_page();errors=[];p.on("pageerror",lambda error:errors.append(str(error)))
        p.goto(origin+"/?lang=en");expect(p.locator("#hero-title")).to_contain_text("Everything")
        expect(p.locator("html")).to_have_attribute("lang","en")
        expect(p.locator(".proof-media img")).to_have_count(1)
        p.wait_for_function("""()=>{const i=document.querySelector('.proof-media img');return i.complete&&i.naturalWidth>0&&/-en[.]webp$/.test(i.currentSrc)}""")
        bounds(p,(width,height,"home"))
        for step in range(3):
            p.locator(f"[data-phase='{step}']").click();bounds(p,(width,height,"phase",step))
        expect(p.locator("#hero-open")).to_have_attribute("href","/demo?view=handoff")
        choose(p,"zh-CN",keyboard=True);expect(p.locator(".object-hero")).to_have_attribute("data-phase-current","2")
        p.wait_for_function("""()=>{const i=document.querySelector('.proof-media img');return i.complete&&i.naturalWidth>0&&!/-en[.]webp$/.test(i.currentSrc)}""")
        choose(p,"en",keyboard=True);expect(p.locator(".object-hero")).to_have_attribute("data-phase-current","2")
        if artifacts and width in (390,820,1440):
            p.screenshot(path=artifacts/f"home-en-{width}.png",animations="disabled")
        p.locator("#hero-open").click()
        expect(p.locator("html")).to_have_attribute("lang","en")
        expect(p.locator("#tab-handoff")).to_have_attribute("aria-selected","true")
        p.locator(".field-choice input[value='purchased_on']").check()
        expect(p.locator("#pass-fields")).to_contain_text("Sep 12, 2026")
        p.evaluate("""async()=>{const lang=await import('/assets/locale.js');lang.setRegion('en-GB')}""")
        expect(p.locator("#pass-fields")).to_contain_text("12 Sept 2026" if p.evaluate("new Intl.DateTimeFormat('en-GB',{month:'short'}).format(new Date('2026-09-12T00:00:00Z'))")== "Sept" else "12 Sep 2026")
        p.evaluate("""async()=>{const lang=await import('/assets/locale.js');lang.setRegion('en-US')}""")
        choose(p,"zh-CN");expect(p.locator(".field-choice input[value='purchased_on']")).to_be_checked()
        choose(p,"en");expect(p.locator(".field-choice input[value='purchased_on']")).to_be_checked()
        bounds(p,(width,height,"handoff"))
        p.locator("#tab-history").click();p.locator("#event-toggle").click()
        p.locator("#event-kind").select_option("维修");p.locator("#event-title").fill("Personal note / 自定义名称")
        p.locator("#event-notes").fill("Keep 原始说明")
        choose(p,"zh-CN");expect(p.locator("#event-title")).to_have_value("Personal note / 自定义名称")
        expect(p.locator("#event-kind")).to_have_value("维修")
        choose(p,"en");p.locator("#event-form [type=submit]").click()
        expect(p.locator("#event-count")).to_have_text("3 records")
        expect(p.locator("#timeline")).to_contain_text("Personal note / 自定义名称")
        expect(p.locator("#timeline")).to_contain_text("Repair")
        p.locator("#tab-service-kit").click();p.locator("#sample-kit-note").fill("Keep this issue / 客户内容")
        p.locator("#sample-kit-receipt").check();p.locator("#sample-kit-events input").first.check()
        choose(p,"zh-CN");expect(p.locator("#sample-kit-note")).to_have_value("Keep this issue / 客户内容")
        expect(p.locator("#sample-kit-receipt")).to_be_checked()
        choose(p,"en");expect(p.locator("#sample-kit-events input").first).to_be_checked()
        expect(p.locator("#sample-kit-content")).to_contain_text("Personal note / 自定义名称")
        expect(p.locator("#sample-kit-count")).to_have_text("Summary + 1 original")
        bounds(p,(width,height,"service"))
        if artifacts and width in (390,820,1440):
            p.locator("#sample-sheet-preview").scroll_into_view_if_needed()
            p.screenshot(path=artifacts/f"service-en-{width}.png",animations="disabled")
        if width==390:
            with p.expect_download() as saved:p.locator("#download-sample-kit").click()
            with zipfile.ZipFile(saved.value.path()) as z:
                assert z.testzip() is None
                assert 'lang="en"' in z.read("index.html").decode()
                assert "Keep this issue / 客户内容" in z.read("request.txt").decode()
                assert "Personal note / 自定义名称" in z.read("request.txt").decode()
                assert z.read("files/field35-receipt.png")== (Path(__file__).parents[1]/"web/showcase/field35-receipt.png").read_bytes()
                with TemporaryDirectory() as dest:
                    z.extractall(dest)
                    local=c.new_page()
                    local.goto((Path(dest)/"index.html").as_uri())
                    receipt=local.locator("a")
                    assert receipt.count()==1 and receipt.get_attribute("href")=="files/field35-receipt.png"
                    assert receipt.bounding_box()["height"]>=48
                    receipt.tap()
                    expect(local.locator("img")).to_be_visible()
                    assert local.locator("img").evaluate("img=>img.naturalWidth>0")
                    local.close()
        p.goto(origin+"/guide?lang=en");p.locator("#guide-search").fill("3 days")
        expect(p.locator("#search-state")).to_have_text("1 chapter found")
        calendar_answer=p.locator('#dates details:has(> summary[data-l10n="public.guide.does.my.calendar.update.automatically.with.foliorill"])')
        expect(calendar_answer).to_have_count(1)
        expect(calendar_answer.locator("summary")).to_have_text("Does my calendar update automatically with Foliorill?")
        expect(calendar_answer).to_have_attribute("open","")
        choose(p,"zh-CN");expect(p.locator("#guide-search")).to_have_value("3 days")
        expect(calendar_answer.locator("summary")).to_have_text("日历会自动跟着物续笺更新吗？")
        expect(calendar_answer).to_have_attribute("open","")
        choose(p,"en");bounds(p,(width,height,"guide"))
        p.goto(origin+"/page-does-not-exist?lang=en");expect(p.locator("html")).to_have_attribute("lang","en")
        expect(p.locator("main h1")).to_contain_text("This page")
        bounds(p,(width,height,"404"))
        assert not errors,(width,height,errors)
        print(f"PASS {width}x{height}: two languages, state, files, keyboard controls and layout",flush=True)
        c.close()

if __name__=="__main__":
    artifacts=os.environ.get("FOLIORILL_TEST_ARTIFACTS")
    dest=Path(artifacts) if artifacts else None
    if dest:dest.mkdir(parents=True,exist_ok=True)
    engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
    with isolated_server() as origin,sync_playwright() as pw:
        executable=os.environ.get("CHROMIUM_EXECUTABLE") if engine=="chromium" else os.environ.get("WEBKIT_EXECUTABLE")
        browser=getattr(pw,engine).launch(headless=True,**({"executable_path":executable} if executable else {}))
        try:check(browser,origin,dest)
        finally:browser.close()
