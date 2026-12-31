"""Real same-page language and region controls preserve details and respect unsaved work."""
import os
import math
from collections import Counter
from io import BytesIO
from pathlib import Path
from PIL import Image
from uuid import uuid4
from playwright.sync_api import expect,sync_playwright
from browser_workspace import isolated_server
from browser_locale_service import set_text_scale

SIZES=((320,568,True),(390,844,True),(820,1180,True),(1024,768,True),(1100,800,True),(1440,900,False),(844,390,True))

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

def painted_contrast(first,second):
    def luminance(rgb):
        values=[channel/255 for channel in rgb]
        return sum(weight*(value/12.92 if value<=.04045 else ((value+.055)/1.055)**2.4)
          for weight,value in zip((.2126,.7152,.0722),values))
    low,high=sorted((luminance(first),luminance(second)))
    return (high+.05)/(low+.05)

def painted_locale_value(control,label,dest=None):
    """Measure the painted value, not the declared CSS background of a native widget."""
    metrics=control.evaluate(r"""e=>{
      const s=getComputedStyle(e),canvas=document.createElement('canvas'),ctx=canvas.getContext('2d');
      ctx.font=[s.fontWeight,s.fontSize,s.fontFamily].join(' ');
      const value=e.selectedOptions[0].text;
      const left=parseFloat(s.borderLeftWidth)+parseFloat(s.paddingLeft);
      const right=parseFloat(s.borderRightWidth)+parseFloat(s.paddingRight);
      return {value,width:e.getBoundingClientRect().width,left,right,
        text:ctx.measureText(value).width,color:s.color.match(/\d+/g).slice(0,3).map(Number)};
    }""")
    assert metrics["text"]<=metrics["width"]-metrics["left"]-metrics["right"]+.1,(label,metrics)
    raw=control.screenshot(animations="disabled",**({"path":dest} if dest else {}))
    im=Image.open(BytesIO(raw)).convert("RGB")
    width,height=im.size
    # Sample only the interior text lane. The arrow, borders and focus ring
    # cannot provide evidence that the selected text is actually readable.
    pixels=Counter(im.crop((max(2,math.floor(metrics["left"]-1)),5,
      min(width-2,math.ceil(width-metrics["right"])),height-5)).get_flattened_data())
    background=pixels.most_common(1)[0][0]
    foreground=tuple(metrics["color"])
    # Native platforms can paint a different background from computedStyle.
    # Also require actual dark/light glyph pixels, within a small palette
    # tolerance for antialiasing, well away from the decoration.
    ratio=painted_contrast(background,foreground)
    glyphs=sum(n for color,n in pixels.items() if max(abs(a-b) for a,b in zip(color,foreground))<=12
      and painted_contrast(background,color)>=4.5)
    assert ratio>=4.5 and glyphs>=3,(label,metrics,background,foreground,ratio,glyphs)
    return ratio

def painted_rail_focus(page,control,label,dest=None):
    expect(control).to_be_focused()
    style=control.evaluate(r"""e=>{const s=getComputedStyle(e);return {
      visible:e.matches(':focus-visible'),color:s.outlineColor.match(/\d+/g).slice(0,3).map(Number),
      width:parseFloat(s.outlineWidth),offset:parseFloat(s.outlineOffset)};}""")
    assert style["visible"] and style["width"]>=2 and style["offset"]>=0,(label,style)
    box=control.bounding_box()
    x=round(box["x"]);y=round(box["y"]);height=round(box["height"])
    # At the straight side of the outline, use adjacent actual rail pixels,
    # not a guessed background. A tiny inset excludes rounded corners.
    edge=round(style["offset"]+style["width"])
    start=x-edge
    assert start>=3,(label,box,style)
    image=Image.open(BytesIO(page.screenshot(animations="disabled",**({"path":dest} if dest else {})))).convert("RGB")
    ring=Counter(image.crop((start,y+11,x-round(style["offset"]),y+height-11)).get_flattened_data())
    neighbour=Counter(image.crop((start-3,y+11,start-1,y+height-11)).get_flattened_data())
    background=neighbour.most_common(1)[0][0]
    foreground=tuple(style["color"])
    ratio=painted_contrast(background,foreground)
    visible=sum(n for rgb,n in ring.items() if max(abs(a-b) for a,b in zip(rgb,foreground))<=12
      and painted_contrast(background,rgb)>=3)
    assert ratio>=3 and visible>=3,(label,style,background,foreground,ratio,visible)
    return ratio

def check_locale_paint(page,width,height,dest=None):
    minimum=100.0
    for scale in (100,200):
        set_text_scale(page,scale)
        for language in ("zh-CN","en"):
            lang=verify_control(controls(page),"[data-locale-select]")
            lang.select_option(language)
            expect(page.locator("html")).to_have_attribute("lang",language)
            for selected_region in ("zh-CN","en-US","en-GB"):
                region=verify_control(controls(page),"[data-region-select]")
                region.select_option(selected_region)
                scope=controls(page)
                for name,selector,value in (("language","[data-locale-select]",language),
                    ("region","[data-region-select]",selected_region)):
                    control=verify_control(scope,selector)
                    expect(control).to_have_value(value)
                    label=(width,height,scale,language,selected_region,name)
                    sample=dest/f"locale-paint-{width}-{scale}-{language}-{selected_region}-{name}.png" if dest else None
                    minimum=min(minimum,painted_locale_value(control,label,sample))
    set_text_scale(page,100)
    # Home/End perform real native keyboard selection without a scripted
    # component replacing the browser's control.
    for selector,first,last in (("[data-locale-select]","zh-CN","en"),
      ("[data-region-select]","zh-CN","en-GB")):
        for key,value in (("Home",first),("End",last)):
            control=verify_control(controls(page),selector)
            control.focus();expect(control).to_be_focused();control.press(key)
            if selector=="[data-locale-select]":
                expect(page.locator("html")).to_have_attribute("lang",value)
            expect(verify_control(controls(page),selector)).to_have_value(value)
    if width>1000:
        # Follow the natural tab order in both directions through the genuine
        # controls, then measure the actual keyboard indicator against the rail.
        scope=controls(page)
        lang=verify_control(scope,"[data-locale-select]")
        region=verify_control(scope,"[data-region-select]")
        lang.focus();page.keyboard.press("Tab")
        focus_ratio=painted_rail_focus(page,region,(width,height,"region"),
          dest/f"locale-focus-{width}-region.png" if dest else None)
        page.keyboard.press("Shift+Tab")
        focus_ratio=min(focus_ratio,painted_rail_focus(page,lang,(width,height,"language"),
          dest/f"locale-focus-{width}-language.png" if dest else None))
        print(f"PASS {width}x{height}: Tab/Shift+Tab painted focus >= {focus_ratio:.2f}:1",flush=True)
    if width>1000 and page.context.browser.browser_type.name=="chromium":
        page.emulate_media(forced_colors="active")
        try:
            assert page.evaluate("matchMedia('(forced-colors:active)').matches")
            for selector in ("[data-locale-select]","[data-region-select]"):
                assert verify_control(controls(page),selector).evaluate("e=>getComputedStyle(e).appearance")== "auto"
        finally:page.emulate_media(forced_colors="none")
    dismiss(page)
    print(f"PASS {width}x{height}: all language/region values, normal/200% actual painted contrast >= {minimum:.2f}:1, native keyboard",flush=True)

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
            check_locale_paint(page,width,height,dest)
            assert not errors,(width,errors)
            print(f"PASS {width}x{height}: native controls, real saved record, retained search and source values",flush=True)
        finally:context.close()
    check_fallback_typography(browser,origin,dest)

FALLBACK_SIZES=((320,568,True),(390,844,True),(568,320,True),(820,1180,True),(1440,900,False))

def real_fallback_font(page):
    """Choose an installed wide-metric font rather than assuming a brand font."""
    return page.evaluate("""()=>{
      const c=document.createElement('canvas').getContext('2d'),s='Backup & transfer 2028.04.09';
      const width=f=>{c.font='32px '+f;return c.measureText(s).width};
      const base=width('monospace');
      return ['DejaVu Sans','Liberation Sans','Noto Sans'].find(f=>Math.abs(width('"'+f+'", monospace')-base)>.2)||'sans-serif';
    }""")

def switch_language(page,language):
    if page.locator("html").get_attribute("lang")==language:return
    scope=controls(page)
    verify_control(scope,"[data-locale-select]").select_option(language)
    expect(page.locator("html")).to_have_attribute("lang",language)
    dismiss(page)

def font_geometry(page,selectors,label,*,touch=False):
    """Real text lines, root layout and actual hit areas; no visual truncation."""
    data=page.evaluate(r"""({selectors,touch})=>{
      const vw=document.documentElement.clientWidth,issues=[],controls=[];
      const vis=e=>e&&e.getClientRects().length&&e.getBoundingClientRect().width>1&&e.getBoundingClientRect().height>1
        &&!e.closest('[hidden],.sr-only,[aria-hidden=true]')&&getComputedStyle(e).visibility==='visible'
        &&!(e.closest('details:not([open])')&&!e.closest('summary'));
      const box=r=>[r.x,r.y,r.width,r.height];
      for(const e of document.querySelectorAll(selectors)){
        if(!vis(e))continue;
        const b=e.getBoundingClientRect(),text=e.innerText?.trim(),interactive=e.matches('button,a.btn,.record-topline a.back,.workspace-account-link,.account-link,.workspace-menu summary');
        if(b.left<-1||b.right>vw+1)issues.push(['outside',e.tagName,e.className,text,box(b)]);
        if(interactive&&touch){
          const minimum=e.matches('.detail-hero .btn-primary,[data-act=add],[data-act=upload],[data-act=archive-item],[data-act=restore-item],#modal-form .dfoot button')?48:44;
          if(Math.min(b.width,b.height)<minimum-.1)issues.push(['target-size',e.tagName,e.className,text,box(b),minimum]);
          controls.push({text,minimum,box:box(b)});
        }
        const walker=document.createTreeWalker(e,NodeFilter.SHOW_TEXT);
        while(walker.nextNode()){
          const n=walker.currentNode;
          if(!n.textContent.trim()||!vis(n.parentElement)||n.parentElement.closest('svg,option'))continue;
          const r=document.createRange();r.selectNodeContents(n);
          for(const a of r.getClientRects())if(a.width>1&&
            (a.left<Math.max(0,b.left)-2||a.right>Math.min(vw,b.right)+2||interactive&&(a.top<b.top-3||a.bottom>b.bottom+3)))
              issues.push(['text',n.textContent.trim().slice(0,96),e.tagName,e.className,box(b),box(a)]);
        }
      }
      return {width:vw,scroll:document.documentElement.scrollWidth,issues,controls};
    }""",{"selectors":selectors,"touch":touch})
    assert data["scroll"]<=data["width"]+1 and not data["issues"],(label,data)

def check_fallback_typography(browser,origin,dest=None):
    for width,height,touch in FALLBACK_SIZES:
        context=browser.new_context(locale="zh-CN",viewport={"width":width,"height":height},has_touch=touch,is_mobile=touch,reduced_motion="reduce")
        try:
            def post(path,data=None,multipart=None):
                r=context.request.post(origin+path,**({"data":data} if multipart is None else {"multipart":multipart}))
                assert r.ok,(path,r.status,r.text())
                return r.json()
            post("/api/auth/register",{"name":"Record typography owner","email":uuid4().hex+"@example.test","password":"An independent long record typography phrase!"})
            page=context.new_page();errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
            page.goto(origin+"/app")
            expect(page.locator("main .welcome-copy h2")).to_be_visible()
            family=real_fallback_font(page)
            assert family in ("DejaVu Sans","Liberation Sans","Noto Sans","sans-serif")
            def apply(scale):
                set_text_scale(page,scale)
                page.evaluate("""f=>document.documentElement.style.setProperty('--font',f==='sans-serif'?f:'"'+f+'", sans-serif')""",family)
                page.evaluate("document.fonts.ready")
                assert family in page.locator("body").evaluate("e=>getComputedStyle(e).fontFamily")
            header=".top-inner .account-link,.mast .workspace-account-link,.workspace-menu summary"
            for language in ("zh-CN","en"):
                switch_language(page,language)
                for scale in (100,200):
                    apply(scale)
                    font_geometry(page,"main .welcome-copy h2,main .welcome-copy .btn,"+header,(width,language,scale,"empty"),touch=touch)
                set_text_scale(page,100)
            switch_language(page,"zh-CN")
            item=post("/api/items",{"name":"Field camera and lighting kit","category":"Photography","brand":"Field Instruments","model":"MODEL-LONG-123456789","purchased_on":"2026-04-09","warranty_until":"2028-04-09","serial":"SAMPLE-8844","notes":"Original private note."})["item"]
            path="/api/items/"+item["id"]
            post(path+"/events",{"title":"Warranty service record","kind":"维修","date":"2026-12-01","notes":"Synthetic maintenance description."})
            pdf=b"""%PDF-1.4
% actual typography verification fixture
%%EOF
"""
            post(path+"/attachments",multipart={"file":{"name":"Selected original.pdf","mimeType":"application/pdf","buffer":pdf}})
            post(path+"/passes",{"fields":["brand","purchased_on","warranty_until"],"expires_days":7})
            for language in ("zh-CN","en"):
                page.goto(origin+"/app")
                expect(page.locator(".item-card")).to_be_visible()
                switch_language(page,language)
                for scale in (100,200):
                    apply(scale)
                    font_geometry(page,".collection .filters button,"+header,(width,language,scale,"filters"),touch=touch)
                    if language=="zh-CN" and scale==100 and width in (320,390):
                        row=page.locator(".collection .filters .filter").evaluate_all("els=>els.map(e=>e.getBoundingClientRect().top)")
                        assert len(row)==5 and max(row)-min(row)<=1,(width,row)
                    if scale==200:
                        # Verify real clicks and the application state, not only
                        # an example grid or manually assigned aria flags.
                        for key in ("soon","files","missing-files","none","all"):
                            button=page.locator('.filter[data-filter="'+key+'"]')
                            button.click();expect(button).to_have_attribute("aria-pressed","true")
                        if dest and width==390:
                            page.locator(".collection .filters").screenshot(path=dest/f"filters-fallback-{language}-{width}.png",animations="disabled")
                set_text_scale(page,100)
                page.locator(f'a.item-card[href="#item/{item["id"]}"]').click()
                expect(page.locator(".detail-title h1")).to_have_text(item["name"])
                detail=".detail-title h1,.detail-title p,.record-life-link,.record-topline a.back,.detail-layout .panel-heading h2,.detail-layout .panel-heading .btn,.deadline-fact strong,.deadline-fact .date-label,.detail-hero .btn,.record-state strong,.record-state small,.record-state .btn"+","+header
                for scale in (100,200):
                    apply(scale)
                    font_geometry(page,detail,(width,language,scale,"detail"),touch=touch)
                    nav_geometry(page,(width,height,language,scale,family))
                    if scale==200:
                        jump=page.locator(".record-nav [data-id='events']")
                        jump.focus();jump.press("Enter")
                        expect(page.locator("#events")).to_be_focused()
                        expect(jump).to_have_attribute("aria-current","location")
                        page.wait_for_function("""()=>{const n=document.querySelector('.record-nav'),h=document.querySelector('#events .panel-heading'),r=h.getBoundingClientRect(),b=n.getBoundingClientRect();return r.top>=(getComputedStyle(n).position==='sticky'?Math.max(0,b.bottom):0)-1&&r.bottom<=innerHeight+1}""")
                        if dest and width==390:
                            page.locator("#files .panel-heading").screenshot(path=dest/f"record-fallback-{language}-{width}.png",animations="disabled")
                # Submit through the actual enlarged event form. The existing
                # event IDs and warranty date must survive the visual changes.
                page.locator("[data-act=event]").first.click()
                modal=page.locator("#modal-form")
                expect(modal).to_be_visible()
                font_geometry(page,"#modal-form .dhead h2,#modal-form .dhead .icon-btn,#modal-form label.field,#modal-form .dfoot button",(width,language,200,"event-editor"),touch=touch)
                title="Typography record "+language
                modal.locator("[name=title]").fill(title)
                modal.locator("[type=submit]").click()
                expect(modal).not_to_be_visible()
                data=context.request.get(origin+path).json()["item"]
                assert data["warranty_until"]=="2028-04-09" and any(e["title"]==title for e in data["events"])
                set_text_scale(page,100)
                page.goto(origin+"/account")
                expect(page.locator(".settings-head h1")).to_be_visible()
                for scale in (100,200):
                    apply(scale)
                    font_geometry(page,".settings-head h1,.settings-head p,.settings-head>.btn,"+header,(width,language,scale,"account"),touch=touch)
                    menu=page.locator(".workspace-menu summary")
                    if menu.is_visible():
                        verify_control(page.locator(".workspace-menu"),"summary").click()
                        scope=page.locator(".workspace-menu")
                        verify_control(scope,"[data-locale-select]")
                        expect(scope.locator("a[href='/backup']")).to_be_visible()
                        dismiss(page)
                set_text_scale(page,100)
            assert not errors,(width,errors)
            print(f"PASS {width}x{height}: {family} normal/200%, Chinese and English, actual filter, record, editor and account",flush=True)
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
