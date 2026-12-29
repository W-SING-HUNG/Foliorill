"""Check inner geometry, not only the document width, of the public archive sample."""
from __future__ import annotations

import json
import os
from pathlib import Path
from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server

PHONE_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_2 like Mac OS X) "
            "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.2 Mobile/15E148 Safari/604.1")
TABLET_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
             "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.2 Safari/605.1.15")
SIZES = [(320,568,True),(390,844,True),(430,900,True),(507,830,True),
         (620,844,True),(621,844,True),(720,900,True),(768,1024,True),(820,1180,True),
         (1024,768,True),(1100,820,True),(1101,820,True),(1194,834,True),
         (1440,940,False)]
GEOMETRY = """()=>{
 const q=s=>document.querySelector(s), rect=s=>q(s).getBoundingClientRect();
 const overlap=(a,b)=>Math.max(0,Math.min(a.right,b.right)-Math.max(a.left,b.left))
                    *Math.max(0,Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top));
 const contained=(a,b,t=1)=>a.left>=b.left-t && a.right<=b.right+t
                   && a.top>=b.top-t && a.bottom<=b.bottom+t;
 const photo=rect('.photo-plate'), photoImg=rect('.photo-plate img'), aside=rect('.aside-content');
 const label=rect('.item-chip'), title=rect('.aside-content h2'), model=rect('.aside-content .model');
 const reset=rect('#reset'), heading=rect('.demo-heading>div'), download=rect('#download-pack');
 const errors=[];
 const note=(condition,description)=>{if(!condition)errors.push(description)};
 note(document.documentElement.scrollWidth<=document.documentElement.clientWidth+1,'document width');
 note(contained(photo,rect('.demo-item')),'photo extends outside item');
 note(contained(photoImg,photo),'camera illustration extends outside photo plate');
 note(contained(rect('.photo-plate>span'),photo,1),'archive label extends outside photo plate');
 note(contained(aside,rect('.demo-item')),'aside extends outside item');
 note(overlap(photo,aside)<.5,'photo overlaps aside');
 note(overlap(photo,title)<.5 && overlap(photo,label)<.5 && overlap(photo,model)<.5,'camera covers item identity');
 note(overlap(model,download)<.5,'model and download collide');
 note(overlap(heading,reset)<.5,'reset collides with heading');
 let vertical=Math.min(photo.bottom,aside.bottom)-Math.max(photo.top,aside.top);
 let gap=vertical>0?aside.left-photo.right:aside.top-photo.bottom;
 note(gap>=8 || vertical<=0,'thumbnail gap is below 8 CSS px');
 const visible=e=>e.getClientRects().length>0 && getComputedStyle(e).visibility==='visible' && !e.closest('[hidden]');
 // Inspect every rendered button text fragment and structural icon. Ignore
 // the hidden accessible text rather than confusing it with visible overflow.
 const textBox=(e, container, desc)=>{
   const walker=document.createTreeWalker(e,NodeFilter.SHOW_TEXT);
   for(let node=walker.nextNode();node;node=walker.nextNode()){
     const parent=node.parentElement;
     if(!node.textContent.trim()||!visible(parent)||parent.closest('.sr-only'))continue;
     const range=document.createRange();range.selectNodeContents(node);
     for(const r of range.getClientRects()) {
       if(r.width>0 && r.height>0 && !contained(r,container,2))
         errors.push(desc+' text outside its own box: '+node.textContent.slice(0,40));
     }
   }
 };
 for(const btn of document.querySelectorAll('button,a.nav-cta,a.primary-link')){
    if(visible(btn))textBox(btn,btn.getBoundingClientRect(),btn.id||btn.className);
 }
 for(const icon of document.querySelectorAll('.receipt-icon,.item-chip>span,.preview-mark,.preview-badge i,.sample-preview-jump i,.workspace-tabs button>span,.full-export>span,.next-view>span')){
    if(visible(icon))note(contained(icon.getBoundingClientRect(),icon.parentElement.getBoundingClientRect(),2),'icon outside parent: '+icon.className);
 }
 if(visible(q('.receipt-button'))){
    const receiptIcon=rect('.receipt-icon'), desc=rect('.receipt-button span:nth-child(2)'), verb=rect('.receipt-button strong');
    note(overlap(receiptIcon,desc)<.5 && overlap(receiptIcon,verb)<.5 && overlap(desc,verb)<.5,'receipt row overlap');
 }
 if(visible(q('.preview-mark'))){
    const mark=rect('.preview-mark'), detail=rect('.preview-title>div');
    note(overlap(mark,detail)<.5,'handoff icon overlaps title');
 }
 return {width:innerWidth,photoWidth:photo.width,photoHeight:photo.height,gap,resetWidth:reset.width,overlap:overlap(photo,aside),errors};
}"""

def check(browser, origin, engine, folder=None):
    metrics=[]
    for width,height,touch in SIZES:
        options={"viewport":{"width":width,"height":height},"has_touch":touch,
                 "is_mobile":touch and width<621,"device_scale_factor":3 if width<=430 else 1,
                 "locale":"zh-CN","timezone_id":"Asia/Shanghai","reduced_motion":"reduce"}
        if touch:options["user_agent"]=PHONE_UA if width<621 else TABLET_UA
        context=browser.new_context(**options)
        page=context.new_page()
        page.goto(origin+"/demo")
        expect(page.locator(".photo-plate img")).to_be_visible()
        page.wait_for_function("()=>document.querySelector('.photo-plate img').complete")
        def press(selector):
            loc=page.locator(selector).first
            loc.scroll_into_view_if_needed()
            try:
                page.wait_for_function("""el=>{const b=el.getBoundingClientRect();return el.contains(document.elementFromPoint(b.x+b.width/2,b.y+b.height/2))}""",arg=loc.element_handle(),timeout=2200)
            except Exception:
                print(selector, loc.evaluate("""el=>{const b=el.getBoundingClientRect(),hit=document.elementFromPoint(b.x+b.width/2,b.y+b.height/2);return {rect:b.toJSON(),hit:hit?.outerHTML.slice(0,400),vw:innerWidth,vh:innerHeight}}"""),flush=True)
                if folder:page.screenshot(path=folder/f"{engine}-{width}-hit-failure.png",scale="css")
                raise
            assert loc.evaluate("""el=>{const b=el.getBoundingClientRect();return el.contains(document.elementFromPoint(b.x+b.width/2,b.y+b.height/2))}"""),(width,selector)
            loc.tap() if touch else loc.click()
        def measure(state):
            data=page.evaluate(GEOMETRY);data["state"]=state;metrics.append(data)
            assert not data["errors"],(engine,width,state,data)
        def snap(state):
            if folder and width in (320,430,768,1024,1440):
                page.screenshot(path=folder/f"{engine}-{width}-{state}.png",animations="disabled",scale="css")
        measure("record");snap("record")
        press("#receipt-toggle")
        expect(page.locator("#receipt")).to_be_visible()
        measure("receipt-open")
        press("#tab-history")
        press("#event-toggle")
        page.locator("#event-title").fill("维修服务编号-ＦＩＥＬＤ３５-按键异常-1234567890-更换备用部件并复核收据")
        page.locator("#event-form textarea").fill("更换腕带及快门配件；保留 original-receipt-2026-09-12.png。")
        press("#event-form [type=submit]")
        expect(page.locator("#timeline")).to_contain_text("更换备用部件")
        measure("history")
        expect(page.locator("#toast")).to_contain_text("记录已添加")
        if width in (320,390):
            page.locator("#tab-history").focus()
            page.keyboard.press("ArrowRight")
            expect(page.locator("#tab-service-kit")).to_be_focused()
        else:
            press("#tab-service-kit")
        expect(page.locator("#toast")).to_be_empty()
        expect(page.locator("#tab-service-kit")).to_have_attribute("aria-selected","true")
        page.locator("#sample-kit-note").fill("请核对 Field35-维修编号-202612280000000000000000000000001；维修后提供凭证。")
        press("#sample-kit-receipt")
        expect(page.locator("#sample-sheet-preview")).to_contain_text("维修编号")
        measure("service");snap("service")
        press("#tab-handoff")
        press('.field-choice label:has(input[value="purchased_on"])')
        expect(page.locator("#pass-fields")).to_contain_text("2026-09-12")
        measure("handoff");snap("handoff")
        press("#reset")
        expect(page.locator("#reset-dialog")).to_be_visible()
        press("#cancel-reset")
        measure("reset-cancel")
        press("#tab-record")
        if width in (320,390,430,720,768,1024,1440):
            # Spacing override from WCAG 1.4.12; real element geometry is checked.
            spacing=page.add_style_tag(content="*{line-height:1.5!important;letter-spacing:.12em!important;word-spacing:.16em!important} p{margin-block-end:2em!important}")
            measure("text-spacing")
            spacing.evaluate("el=>el.remove()")
            # Double the actual selected UI text sizes. This is a targeted
            # text-resize test, not a claim about native OS/physical browser zoom.
            page.evaluate("""()=>{const sels='.demo-heading h1,.demo-heading p,.demo-heading #reset,.aside-content h2,.aside-content .model,.item-chip,#download-pack';const values=[...document.querySelectorAll(sels)].map(e=>[e,e.style.fontSize,parseFloat(getComputedStyle(e).fontSize)]);window.restoreDemoFonts=()=>values.forEach(([e,s])=>e.style.fontSize=s);values.forEach(([e,s,n])=>e.style.fontSize=n*2+'px')}""")
            measure("text-resize");snap("text-resize")
            page.evaluate("window.restoreDemoFonts()")
            # A synthetic long name is used solely to stress this public demo.
            page.locator(".aside-content h2").evaluate("el=>el.textContent='Field35-PortableCamera-ProfessionalSeries-超长型号专属便携相机'")
            old=page.locator(".aside-content .model").inner_text()
            page.locator(".aside-content .model").evaluate("el=>el.textContent='拾光影像设备 · F35-S-EX1234567890'")
            measure("long-label")
            page.locator(".aside-content .model").evaluate("(el,s)=>el.textContent=s",old)
        context.close()
        print(f"PASS · {engine} {width}×{height}: camera illustration bounds, title, icons, reset, receipt and 4 sample views",flush=True)
    if folder:
        (folder/f"{engine}-layout.json").write_text(json.dumps(metrics,indent=2,ensure_ascii=False))

if __name__=="__main__":
    folder=Path(os.environ["FOLIORILL_TEST_ARTIFACTS"]) if os.environ.get("FOLIORILL_TEST_ARTIFACTS") else None
    if folder:folder.mkdir(parents=True,exist_ok=True)
    engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
    with isolated_server() as origin,sync_playwright() as playwright:
        path=os.environ.get("CHROMIUM_EXECUTABLE") if engine=="chromium" else None
        with getattr(playwright,engine).launch(**({"executable_path":path} if path else {})) as browser:
            check(browser,origin,engine,folder)
