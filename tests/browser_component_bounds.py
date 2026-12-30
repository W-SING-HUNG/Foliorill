"""Exercise illustrated item cards, compact rows, detail controls and SVG paint bounds.

The browser measures both layout boxes and the actual illustration's drawing
bounds. Cover narrow desktop windows as well as touch devices.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server
from browser_record_navigation import check_record_navigation

JS=r"""(mode)=>{
const issues=[];
const visible=e=>!!e&&e.getClientRects().length>0&&e.getBoundingClientRect().width>0&&e.getBoundingClientRect().height>0&&!e.closest('[hidden]')&&getComputedStyle(e).visibility!=='hidden';
const r=e=>e.getBoundingClientRect();
const check=(cond,name,rects=[])=>{if(!cond)issues.push({name,rects:rects.map(x=>[Math.round(x.left),Math.round(x.top),Math.round(x.width),Math.round(x.height)])})};
const intersects=(a,b)=>Math.min(a.right,b.right)-Math.max(a.left,b.left)>1.2&&Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>1.2;
const contained=(a,b,t=1.5)=>a.left>=b.left-t&&a.top>=b.top-t&&a.right<=b.right+t&&a.bottom<=b.bottom+t;
const separate=(a,b,name)=>{if(visible(a)&&visible(b))check(!intersects(r(a),r(b)),name,[r(a),r(b)])};
const svgPaint=(el)=>{try{const b=el.getBBox(),m=el.getScreenCTM();if(!m||b.width<=0||b.height<=0)return null;let pts=[[b.x,b.y],[b.x+b.width,b.y],[b.x,b.y+b.height],[b.x+b.width,b.y+b.height]].map(([x,y])=>new DOMPoint(x,y).matrixTransform(m));let left=Math.min(...pts.map(p=>p.x)),right=Math.max(...pts.map(p=>p.x)),top=Math.min(...pts.map(p=>p.y)),bottom=Math.max(...pts.map(p=>p.y));return {left,right,top,bottom,width:right-left,height:bottom-top}}catch{return null}};
function textRects(el){const walker=document.createTreeWalker(el,NodeFilter.SHOW_TEXT),rr=[];while(walker.nextNode()){let node=walker.currentNode;if(node.textContent.trim()&&node.parentElement&&visible(node.parentElement)&&!node.parentElement.closest('.sr-only,.visually-hidden,[aria-hidden=true]')){const rg=document.createRange();rg.selectNodeContents(node);for(const b of rg.getClientRects()){if(b.width>0&&b.height>0)rr.push(b)}}}return rr}
function textInside(el,name){if(!visible(el))return;let box=r(el);for(const tr of textRects(el))check(contained(tr,box,2.5),name+" text outside",[tr,box]);}
function siblings(group,selectors,name){const nodes=selectors.map(s=>group.querySelector(s)).filter(visible);for(let i=0;i<nodes.length;i++){check(contained(r(nodes[i]),r(group),2.0),name+" child outside "+nodes[i].className,[r(nodes[i]),r(group)]);for(let j=i+1;j<nodes.length;j++)check(!intersects(r(nodes[i]),r(nodes[j])),name+" sibling overlap "+nodes[i].className+" / "+nodes[j].className,[r(nodes[i]),r(nodes[j])]);}}
if(mode==="card"){
 for(const card of document.querySelectorAll(".item-card")){
  const art=card.querySelector(".item-art"),body=card.querySelector(".card-body");
  separate(art,body,"card art/body");
  const index=art.querySelector(".art-index"),cat=art.querySelector(".art-category"),object=art.querySelector(".object"),paint=svgPaint(object);
  separate(index,cat,"card art header label overlap");
  check(!!paint,"card missing visible illustration geometry");
  if(paint){
   check(contained(paint,r(art),1.5),"card painted illustration outside art",[paint,r(art)]);
   // Preserve a useful visual scale for the camera in a narrow desktop card.
   // Other symbols have different natural proportions; containment remains common.
   const reference=object.querySelector("use")?.getAttribute("href")||"";
   if(matchMedia("(pointer:fine)").matches&&!matchMedia("(any-pointer:coarse)").matches&&innerWidth>=768&&innerWidth<=1100&&reference.endsWith("#camera"))check(paint.height>=60,"narrow desktop camera drawing too small",[paint,r(art)]);
   for(const e of [index,cat])if(visible(e))check(!intersects(paint,r(e)),"card painted illustration overlaps label "+e.className,[paint,r(e)]);
  }
  for(const e of body.querySelectorAll("h3,.card-meta,.status,.file-count"))textInside(e,"card "+e.className);
  siblings(body.querySelector(".card-bottom"),[".status",".file-count"],"card footer");
 }
}
if(mode==="compact"){
 for(const row of document.querySelectorAll(".compact-row")){
  siblings(row,[".item-art",".compact-identity",".compact-category",".compact-status",".compact-files",":scope > .ico"],"compact row");
  for(const e of row.querySelectorAll(".compact-identity strong,.compact-identity small,.compact-category,.compact-status .status,.compact-status small,.compact-files"))textInside(e,"compact "+e.className);
  const object=row.querySelector(".object"),paint=svgPaint(object);
  check(!!paint,"compact missing visible illustration geometry");
  if(paint)check(contained(paint,r(row.querySelector(".item-art")),1.5),"compact painted illustration outside",[paint,r(row.querySelector(".item-art"))]);
 }
}
if(mode==="detail"){
 const hero=document.querySelector(".detail-hero");
 siblings(hero,[".item-art",".detail-title",".row-actions"],"detail hero");
 const paint=svgPaint(hero.querySelector(".object"));check(!!paint,"detail missing visible illustration geometry");if(paint)check(contained(paint,r(hero.querySelector(".item-art")),1.5),"detail illustration outside art",[paint,r(hero.querySelector(".item-art"))]);
 for(const e of document.querySelectorAll(".detail-title h1,.detail-title p,.record-state strong,.record-state small,.detail-hero .btn,.record-state .btn,.record-nav button,.file-name,.event-info strong,.file-info .file-meta,.file-row .btn,.data-destructive button"))textInside(e,"detail "+e.className);
 for(const group of document.querySelectorAll(".detail-hero .row-actions,.record-nav")){
  const nodes=Array.from(group.children).filter(visible);
  for(let i=0;i<nodes.length;i++)for(let j=i+1;j<nodes.length;j++)separate(nodes[i],nodes[j],"detail adjacent controls");
 }
 for(const row of document.querySelectorAll(".file-row"))siblings(row,[".file-mark",".file-info",".receipt-peek",".icon-btn"],"attachment file row");
 for(const row of document.querySelectorAll(".event-row"))siblings(row,[".event-mark",".event-info",".icon-btn"],"event row");
 for(const row of document.querySelectorAll(".pass-row"))siblings(row,[".pass-mark",".pass-info",".icon-btn"],"pass row");
}
// Real text and icon content of controls must stay within the control itself.
for(const control of document.querySelectorAll("button,a.btn,summary")){
 if(!visible(control))continue;
 for(const t of textRects(control))check(contained(t,r(control),2),"control text outside "+(control.id||control.dataset.act||control.className),[t,r(control)]);
 for(const icon of control.querySelectorAll("svg,img"))if(visible(icon))check(contained(r(icon),r(control),1.2),"control icon outside "+(control.id||control.dataset.act||control.className),[r(icon),r(control)]);
}
return issues;
}"""

def seed(ctx,origin,email):
    creds={"email":email,"password":"Long sample amber rain leaf 2027!"}
    assert ctx.request.post(origin+"/api/auth/register",data={**creds,"name":"虚构账户"}).status==201
    for name,cat in [("便携相机","摄影设备"),("轻便耳机","音频"),("咖啡机","厨房电器"),("阅读台灯","家居生活"),("手电钻","工具设备"),("山地自行车","运动户外"),("笔记本电脑","数码电子"),("储物盒","日用品")]:
      r=ctx.request.post(origin+"/api/items",data={"name":name,"brand":"山间","model":"Field 35","category":cat,"warranty_until":"2099-03-01"});assert r.status==201,r.text()
    payload={"name":"工作相机"+("超长商品名称ABCDEF1234"*15)[:150],"brand":"Z"*118+"牌","model":"M"*158+"型","category":"摄影"+"超长分类"*11,"warranty_until":"2099-03-01","serial":"SN"+"X"*178,"merchant":"供应商"+"W"*197}
    r=ctx.request.post(origin+"/api/items",data=payload);assert r.status==201,r.text();iid=r.json()["item"]["id"]
    api=origin+"/api/items/"+iid
    for filename,blob,mime in [("原件-"+("摄影机采购合同"*30)+".PNG",(Path(__file__).resolve().parents[1]/"web/showcase/field35-receipt.png").read_bytes(),"image/png"),("receipt-"+"X"*187+".pdf",b"%PDF-1.4\n% sample\n%%EOF\n","application/pdf")]:
      q=ctx.request.post(api+"/attachments",multipart={"file":{"name":filename,"mimeType":mime,"buffer":blob}});assert q.status==201,q.text()
    assert ctx.request.post(api+"/events",data={"date":"2026-12-02","kind":"检修","title":"A"*160,"notes":"演示"}).status==201
    assert ctx.request.post(api+"/passes",data={"fields":["category","brand","model"]}).status==201
    return iid

TOUCH_SIZES = ((320,568),(390,844),(430,800),(768,1024),(834,1194),(844,390),(1024,1366),(1080,650))
MOUSE_SIZES = ((768,1024),(834,1194),(844,390),(1024,768),(1080,650),(1440,900))


def settle(page):
    page.wait_for_timeout(350)
    page.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
    # External SVG symbols load asynchronously on an initial navigation.
    page.wait_for_function("""()=>Array.from(document.querySelectorAll('.item-art .object'))
       .filter(e=>e.getClientRects().length&&e.getBoundingClientRect().width>0)
       .every(e=>{try{const b=e.getBBox();return b.width>0&&b.height>0}catch{return false}})""")


def audit(browser, engine, origin, touch, artifacts):
    sizes = TOUCH_SIZES if touch else MOUSE_SIZES
    ctx = browser.new_context(viewport={"width":sizes[0][0],"height":sizes[0][1]},
                               has_touch=touch,is_mobile=touch,device_scale_factor=1,
                               locale="zh-CN",reduced_motion="reduce")
    mode_name = "touch" if touch else "mouse"
    checked = 0
    problems = {}
    try:
        iid = seed(ctx,origin,f"{mode_name}-{uuid4().hex[:10]}@example.test")
        page=ctx.new_page()
        page.goto(origin+"/app")
        expect(page.get_by_role("heading",name="我的物品",exact=True)).to_be_visible()
        expect(page.locator(".item-card")).to_have_count(9)
        def check(mode,w,h,label=None):
            nonlocal checked
            settle(page)
            issues=page.evaluate(JS,mode)
            key=label or f"{engine}-{mode_name}-{mode}-{w}x{h}"
            checked+=1
            if issues:
                problems[key]=issues
                if artifacts:
                    page.screenshot(path=artifacts/(key+".png"),animations="disabled",scale="css")
        for mode in ["card","compact","detail"]:
            if mode=="compact":
                page.locator("[data-act=view-list]").click()
                expect(page.locator(".compact-row")).to_have_count(9)
            elif mode=="detail":
                page.goto(origin+"/app#item/"+iid)
                expect(page.locator(".file-row")).to_have_count(2)
            for w,h in sizes:
                page.set_viewport_size({"width":w,"height":h})
                check(mode,w,h)
        if not touch:
            page.goto(origin+"/app")
            page.locator("[data-act=view-cards]").click()
            expect(page.locator(".item-card")).to_have_count(9)
            page.emulate_media(reduced_motion="no-preference")
            for w in (768,834,1024,1440):
                page.set_viewport_size({"width":w,"height":950})
                settle(page)
                for n in range(9):
                    page.locator(".item-card").nth(n).hover()
                    page.wait_for_timeout(470)
                    check("card",w,950,f"{engine}-hover-{w}-item{n+1}")
        if artifacts:
            (artifacts/f"{engine}-{mode_name}-component-issues.json").write_text(json.dumps(problems,ensure_ascii=False,indent=2))
        assert not problems, json.dumps(problems,ensure_ascii=False)[:12000]
        print(f"PASS · {engine} {mode_name}: {checked} card/list/detail/hover states; painted SVG, metadata and button boundaries",flush=True)
    finally:
        ctx.close()


if __name__=="__main__":
    engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
    artifact=os.environ.get("FOLIORILL_TEST_ARTIFACTS")
    dest=Path(artifact) if artifact else None
    if dest:
        dest.mkdir(parents=True,exist_ok=True)
    with isolated_server() as origin,sync_playwright() as p:
        executable=os.environ.get("CHROMIUM_EXECUTABLE") if engine=="chromium" else None
        with getattr(p,engine).launch(**({"executable_path":executable} if executable else {})) as browser:
            check_record_navigation(browser,origin)
            for touch in (True,False):
                audit(browser,engine,origin,touch,dest)
