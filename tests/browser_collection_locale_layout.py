"""English collection reflows labels and cards without shortening accessible meanings."""
from datetime import date,timedelta
from pathlib import Path
import os
from uuid import uuid4
from playwright.sync_api import expect,sync_playwright
from browser_workspace import isolated_server

SIZES=((320,568,True),(390,844,True),(820,1180,True),(1440,900,False))

def layout(page,label):
    metrics=page.evaluate("""()=>{
        const root=document.documentElement,errors=[],controls=[];
        const rect=e=>e.getBoundingClientRect();
        for(const node of document.querySelectorAll('.overview .metric,.filters .filter')){
            if(!node.getClientRects().length)continue;
            const r=rect(node),texts=[];
            const w=document.createTreeWalker(node,NodeFilter.SHOW_TEXT);
            for(let t;t=w.nextNode();){
              if(!t.textContent.trim()||!t.parentElement.getClientRects().length)continue;
              const range=document.createRange();range.selectNodeContents(t);
              for(const box of range.getClientRects()){
                texts.push([t.textContent.trim(),box.left,box.right,box.top,box.bottom]);
                if(box.left<r.left-1||box.right>r.right+1||box.top<r.top-1||box.bottom>r.bottom+1)errors.push([t.textContent.trim(),box.toJSON(),r.toJSON()]);
              }
            }
            controls.push({name:node.getAttribute('aria-label'),width:r.width,height:r.height,top:r.top,left:r.left,bottom:r.bottom,right:r.right,texts});
        }
        const over=[...document.querySelectorAll('body *')].filter(e=>e.getClientRects().length).map(e=>[e,rect(e)]).filter(([e,r])=>r.right>root.clientWidth+1).slice(0,8).map(([e,r])=>[e.tagName,e.className?.baseVal||e.className,r.right]);
        return {client:root.clientWidth,scroll:root.scrollWidth,controls,errors,over};
    }""")
    assert metrics["scroll"]<=metrics["client"]+1 and not metrics["errors"],(label,metrics)
    assert len(metrics["controls"])==8,(label,metrics)
    for control in metrics["controls"]:
        assert control["width"]>=43.9 and control["height"]>=43.9,(label,control)
    return metrics

def check(browser,origin,artifacts=None):
    for width,height,touch in SIZES:
        ctx=browser.new_context(locale="en-US",viewport={"width":width,"height":height},has_touch=touch,is_mobile=touch,reduced_motion="reduce")
        try:
            def post(path,**kwargs):
                r=ctx.request.post(origin+path,**kwargs);assert r.ok,(path,r.status,r.text());return r.json()
            post("/api/auth/register",data={"name":"Example owner","email":uuid4().hex+"@example.test","password":"A complete collection example phrase!"})
            due=(date.today()+timedelta(days=12)).isoformat()
            names=["Camera with receipt","Camera due soon","Lamp without date","Headphones with date"]
            for i,name in enumerate(names):
                item=post("/api/items",data={"name":name,"category":"Electronics","warranty_until":None if i==2 else due})["item"]
                if i==0:post("/api/items/"+item["id"]+"/attachments",multipart={"file":{"name":"sample.pdf","mimeType":"application/pdf","buffer":b"%PDF-1.4\n% sample receipt\n%%EOF\n"}})
            p=ctx.new_page();errors=[];p.on("pageerror",lambda e:errors.append(str(e)))
            p.goto(origin+"/app");expect(p.locator(".item-card")).to_have_count(4)
            expect(p.locator('.filters [data-filter="soon"]')).to_have_accessible_name("Due soon")
            expect(p.locator('.filters [data-filter="files"]')).to_have_accessible_name("With files")
            expect(p.locator('[data-metric="files"]')).to_have_accessible_name("Documents for active items: 1")
            for font in ("100%","200%"):
                p.evaluate("s=>document.documentElement.style.fontSize=s",font)
                metrics=layout(p,(width,height,font))
                if artifacts and width in (320,390):
                    p.locator(".filters").screenshot(path=artifacts/f"filters-{width}-{font[:-1]}.png",animations="disabled")
                    p.locator(".summary").screenshot(path=artifacts/f"metrics-{width}-{font[:-1]}.png",animations="disabled")
            p.evaluate("document.documentElement.style.fontSize=''")
            for key,count in [("soon",3),("files",1),("missing-files",3),("none",1),("all",4)]:
                p.locator(f".filters [data-filter='{key}']").click()
                expect(p.locator(".item-card")).to_have_count(count)
            assert not errors,(width,errors)
            print(f"PASS {width}x{height}: English normal and 200% text, all targets and accessibility labels; five actual filters",flush=True)
        finally:ctx.close()

if __name__=="__main__":
    dest=Path(os.environ["FOLIORILL_TEST_ARTIFACTS"]) if "FOLIORILL_TEST_ARTIFACTS" in os.environ else None
    if dest:dest.mkdir(parents=True,exist_ok=True)
    engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
    exe=os.environ.get("CHROMIUM_EXECUTABLE") if engine=="chromium" else os.environ.get("WEBKIT_EXECUTABLE")
    with isolated_server() as origin,sync_playwright() as pw:
        b=getattr(pw,engine).launch(headless=True,**({"executable_path":exe} if exe else {}))
        try:check(b,origin,dest)
        finally:b.close()
