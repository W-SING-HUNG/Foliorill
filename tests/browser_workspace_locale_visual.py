"""Real same-page language and region controls preserve details and respect unsaved work."""
import os
from pathlib import Path
from uuid import uuid4
from playwright.sync_api import expect,sync_playwright
from browser_workspace import isolated_server

SIZES=((320,568,True),(390,844,True),(820,1180,True),(1024,768,True),(1440,900,False),(844,390,True))

def controls(page):
    if page.locator(".workspace-menu summary").is_visible():
        if not page.locator(".workspace-menu").evaluate("e=>e.open"):
            page.locator(".workspace-menu summary").click()
        return page.locator(".workspace-menu")
    return page.locator(".workspace-rail")

def verify_control(scope,selector):
    control=scope.locator(selector)
    expect(control).to_be_visible()
    control.scroll_into_view_if_needed()
    b=control.bounding_box()
    assert b and b["width"]>=44 and b["height"]>=43.9,(selector,b)
    assert control.evaluate("""e=>{const r=e.getBoundingClientRect();const at=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);return at===e||e.contains(at)}""")
    return control

def dismiss(page):
    if page.locator(".workspace-menu").is_visible() and page.locator(".workspace-menu").evaluate("e=>e.open"):
        page.keyboard.press("Escape")

def nav_geometry(page,label):
    nav=page.locator(".record-nav")
    nav.scroll_into_view_if_needed()
    data=nav.evaluate("""node=>{
      const rect=e=>e.getBoundingClientRect();
      const a=[...node.querySelectorAll('button')].map(e=>{
        const r=rect(e),span=[...e.querySelectorAll('span.record-wide-label,span.record-short-label')].find(n=>n.getClientRects().length),s=rect(span),range=document.createRange();
        range.selectNodeContents(span);const leaves=[...range.getClientRects()].map(t=>({l:t.left,r:t.right,t:t.top,b:t.bottom}));
        return {id:e.dataset.id,w:r.width,h:r.height,l:r.left,r:r.right,t:r.top,b:r.bottom,leaves};
      });
      return {a,w:node.clientWidth,scroll:node.scrollWidth};
    }""")
    assert len(data["a"])==6 and data["scroll"]<=data["w"]+1,(label,data)
    for a in data["a"]:
        assert a["w"]>=43.9 and a["h"]>=43.9,(label,a)
        assert all(t["l"]>=a["l"]-1 and t["r"]<=a["r"]+1 and t["t"]>=a["t"]-1 and t["b"]<=a["b"]+1 for t in a["leaves"]),(label,a)
    for i,a in enumerate(data["a"]):
        for b in data["a"][i+1:]:
            assert min(a["r"],b["r"])-max(a["l"],b["l"])<=1 or min(a["b"],b["b"])-max(a["t"],b["t"])<=1,(label,a,b)

def check(browser,origin,dest=None):
    for width,height,touch in SIZES:
        context=browser.new_context(locale="zh-CN",viewport={"width":width,"height":height},has_touch=touch,is_mobile=touch and width<=844,reduced_motion="reduce")
        try:
            def post(path,data):
                r=context.request.post(origin+path,data=data)
                assert r.ok,(path,r.status,r.text())
                return r.json()
            post("/api/auth/register",{"name":"测试用户","email":uuid4().hex+"@example.test","password":"Language workspace check! 123"})
            item=post("/api/items",{"name":"保留原名 / Camera","brand":"拾光","purchased_on":"2026-09-12","price":2680,"currency":"CNY"})["item"]
            path="/api/items/"+item["id"]
            for n in range(10):
                post(path+"/events",{"title":("Unique camera hinge" if n==3 else f"Mirror service {n}"),"date":f"2026-10-{n+1:02d}","kind":"维修" if n%2 else "Repair"})
            page=context.new_page();errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
            page.goto(origin+"/app")
            page.locator(f'a.item-card[href="#item/{item["id"]}"]').click()
            expect(page.locator(".detail-hero h1")).to_have_text("保留原名 / Camera")
            search=page.locator("#history .record-search-controls input,#events .record-search-controls input").first
            expect(search).to_be_visible()
            search.fill("Unique camera hinge")
            expect(page.locator(".event-row")).to_have_count(1)
            scope=controls(page)
            lang=verify_control(scope,"[data-locale-select]")
            region=verify_control(scope,"[data-region-select]")
            if dest and width in (390,820,1024,1440):
                page.screenshot(path=dest/f"workspace-zh-{width}.png",animations="disabled")
            if scope.evaluate("n=>n.matches('details')"):
                # A rejected change is not a success. The same menu must remain
                # usable and the actual language/region should not be modified.
                page.evaluate("""async()=>{const {guardLocaleChange}=await import('/assets/locale.js');window.releaseVisualGuard=guardLocaleChange(()=>false)}""")
                lang.select_option("en")
                expect(page.locator("html")).to_have_attribute("lang","zh-CN")
                expect(scope).to_have_attribute("open","")
                expect(page.locator("#locale-feedback")).to_be_visible()
                expect(lang).to_have_value("zh-CN")
                page.evaluate("window.releaseVisualGuard()")
            lang.select_option("en")
            expect(page.locator("html")).to_have_attribute("lang","en")
            if scope.evaluate("n=>n.matches('details')"):
                expect(scope).not_to_have_attribute("open","")
                expect(scope.locator("summary")).to_be_focused()
            expect(search).to_have_value("Unique camera hinge")
            expect(page.locator(".event-row")).to_have_count(1)
            expect(page.locator(".event-row")).to_contain_text("Repair")
            expect(page.locator(".event-row")).to_have_attribute("data-event-tone","repair")
            expect(page.locator(".detail-hero h1")).to_have_text("保留原名 / Camera")
            scope=controls(page)
            region=verify_control(scope,"[data-region-select]")
            region.select_option("en-GB")
            if scope.evaluate("n=>n.matches('details')"):
                expect(scope).not_to_have_attribute("open","")
                expect(scope.locator("summary")).to_be_focused()
            expect(page.locator("html")).to_have_attribute("lang","en")
            expect(search).to_have_value("Unique camera hinge")
            expect(page.locator(".event-row")).to_have_count(1)
            scope=controls(page)
            if dest and width in (390,820,1024,1440):
                page.screenshot(path=dest/f"workspace-en-{width}.png",animations="disabled")
            dismiss(page)
            if width<=1000:expect(page.locator(".top-inner .brand-home [data-l10n='public.brand']")).to_have_text("Foliorill")
            nav_geometry(page,(width,height,"normal"))
            if dest and width in (390,820,1024,1440):page.screenshot(path=dest/f"directory-en-{width}.png",animations="disabled")
            # Zoom the text while keeping the viewport fixed. Every label must
            # remain inside its own measured button and all six jumps survive.
            page.evaluate("document.documentElement.style.fontSize='200%'")
            nav_geometry(page,(width,height,"200% text"))
            jump=page.locator(".record-nav [data-id='events']")
            jump.click()
            expect(page.locator("#events")).to_be_focused()
            expect(jump).to_have_attribute("aria-current","location")
            page.evaluate("document.documentElement.style.fontSize=''")
            nav_geometry(page,(width,height,"reset"))
            # Starting in English must not drop the semantic color of stored
            # Chinese kinds. It must also preserve the native source values.
            page.reload()
            expect(page.locator(".detail-hero h1")).to_have_text("保留原名 / Camera")
            search.fill("Unique camera hinge")
            expect(page.locator(".event-row")).to_have_attribute("data-event-tone","repair")
            assert page.evaluate("document.documentElement.scrollWidth<=document.documentElement.clientWidth+1"),(width,height)
            data=context.request.get(origin+path).json()["item"]
            assert data["name"]=="保留原名 / Camera" and data["purchased_on"]=="2026-09-12"
            assert {e["kind"] for e in data["events"]}=={"维修","Repair"}
            assert not errors,(width,errors)
            print(f"PASS {width}x{height}: native controls, real saved record, retained search and source values",flush=True)
        finally:context.close()

if __name__=="__main__":
    dest=Path(os.environ["FOLIORILL_TEST_ARTIFACTS"]) if "FOLIORILL_TEST_ARTIFACTS" in os.environ else None
    if dest:dest.mkdir(parents=True,exist_ok=True)
    engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
    executable=os.environ.get("CHROMIUM_EXECUTABLE") if engine=="chromium" else os.environ.get("WEBKIT_EXECUTABLE")
    with isolated_server() as origin,sync_playwright() as pw:
        browser=getattr(pw,engine).launch(headless=True,**({"executable_path":executable} if executable else {}))
        try:check(browser,origin,dest)
        finally:browser.close()
