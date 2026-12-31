"""Real receipt viewing, zoom, panning, local motion and immediate cleanup."""
from __future__ import annotations
import io, os, json, math
from pathlib import Path
from uuid import uuid4
from playwright.sync_api import sync_playwright, expect
from PIL import Image, ImageDraw, ImageFont
from browser_workspace import isolated_server

def receipt_image():
    # Natural synthetic merchant receipt, no customer personal data.
    img=Image.new("RGB",(780,2200),"#fffdf5")
    d=ImageDraw.Draw(img)
    big=ImageFont.load_default(size=39)
    med=ImageFont.load_default(size=28)
    small=ImageFont.load_default(size=23)
    ink="#263d32"
    d.rounded_rectangle((28,28,752,2172),radius=8,outline="#bdd0bd",width=2)
    d.text((60,66),"SHANJIAN SUPPLY",font=big,fill=ink)
    d.text((60,124),"Purchase receipt / FIELD 35",font=med,fill=ink)
    d.text((60,174),"Store 035 / Receipt 20260912-035",font=small,fill=ink)
    d.text((60,216),"Purchased  2026-09-12",font=med,fill=ink)
    d.line((60,280,720,280),fill="#7c917c",width=3)
    d.text((60,306),"ITEM DESCRIPTION",font=small,fill=ink)
    d.text((720,306),"CNY",font=small,fill=ink,anchor="ra")
    rows=[("Field 35 camera body","2,199.00"),("35 mm case","129.00"),("Original wrist strap","89.00"),
          ("Battery and charger","119.00"),("Lens cloth","19.00"),("Memory card 64 GB","89.00"),
          ("Accessory pouch","36.00")]
    y=366
    for title,amount in rows:
        d.text((60,y),title,font=med,fill=ink);d.text((720,y),amount,font=med,fill=ink,anchor="ra")
        d.text((60,y+42),"Quantity: 1",font=small,fill="#5b6c5f")
        d.line((60,y+78,720,y+78),fill="#d9e2d3",width=2);y+=105
    d.text((60,y+24),"SUBTOTAL",font=med,fill=ink);d.text((720,y+24),"2,680.00",font=med,fill=ink,anchor="ra")
    d.text((60,y+86),"TOTAL PAID",font=big,fill=ink);d.text((720,y+86),"2,680.00",font=big,fill=ink,anchor="ra")
    d.line((60,y+153,720,y+153),fill="#7c917c",width=3)
    d.text((60,y+184),"PAYMENT",font=med,fill=ink)
    d.text((60,y+230),"Card payment / completed",font=small,fill=ink)
    y+=340
    d.text((60,y),"PRODUCT DETAILS",font=med,fill=ink)
    for j,text in enumerate(["Model F35-S","Serial FIELD-SAMPLE-035","Returns until 2026-09-26","Warranty until 2028-09-11","Keep this receipt for warranty service."]):
        d.text((60,y+58+j*58),text,font=small,fill=ink)
    d.line((60,1980,720,1980),fill="#7c917c",width=3)
    d.text((60,2020),"THANK YOU FOR YOUR PURCHASE",font=med,fill=ink)
    d.text((60,2075),"Synthetic sample receipt",font=small,fill="#5b6c5f")
    b=io.BytesIO();img.save(b,format="PNG");return b.getvalue()

def run(browser,origin,engine,folder=None):
    data=receipt_image()
    results=[]
    for width,height,touch in ((1440,940,False),(768,1024,True),(390,844,True),(844,390,True)):
        ctx=browser.new_context(viewport={"width":width,"height":height},has_touch=touch,
            is_mobile=touch,locale="zh-CN",timezone_id="Asia/Shanghai",reduced_motion="no-preference",accept_downloads=True)
        page=ctx.new_page()
        def post(path,**opts):
            r=ctx.request.post(origin+path,**opts);assert r.ok,(path,r.status,r.text()[:120]);return r.json()
        post("/api/auth/register",data={"name":"林禾","email":"owner-"+uuid4().hex+"@example.test","password":"Paper and stone 3287"})
        item=post("/api/items",data={"name":"Field 35 便携相机","brand":"拾光","model":"F35-S","serial":"FIELD-SAMPLE-035","category":"数码电子","purchased_on":"2026-09-12"})["item"]
        path="/api/items/"+item["id"]
        post(path+"/attachments",multipart={"file":{"name":"Field35 长凭证.png","mimeType":"image/png","buffer":data}})
        page.goto(origin+"/app")
        expect(page.locator(".item-card")).to_be_visible()
        page.evaluate("import('/assets/motion-runtime.js').then(m=>m.motionReady)")
        def press(sel):
            loc=page.locator(sel).first
            loc.tap() if touch else loc.click()
        def snap(name):
            if folder:
                page.screenshot(path=folder/f"{engine}-{width}x{height}-{name}.png",animations="disabled",scale="css")
        def bounds():
            assert page.evaluate("document.documentElement.scrollWidth<=document.documentElement.clientWidth+1")
        press(".item-card")
        expect(page.get_by_role("heading",name="Field 35 便携相机")).to_be_visible()
        pending=[]
        page.route("**/api/items/*/attachments/*",lambda route:pending.append(route))
        press(".receipt-peek")
        expect(page.locator(".reader-stage")).to_be_visible()
        page.wait_for_function("()=>!!document.querySelector('.reader-placeholder')")
        page.wait_for_function("()=>document.querySelector('#dialog').getAnimations().every(a=>a.playState==='finished')")
        before=page.locator(".reader-stage").bounding_box()
        assert before["height"]>=80 and before["width"]>=200,before
        snap("loading")
        page.wait_for_timeout(80)
        assert pending,"image request not observed"
        pending.pop().continue_()
        page.unroute("**/api/items/*/attachments/*")
        photo=page.locator(".receipt-image img")
        expect(photo).to_be_visible()
        page.wait_for_function("()=>document.querySelector('.receipt-image img').naturalWidth===780")
        page.wait_for_function("()=>document.querySelector('.receipt-image img').getAnimations().length===0")
        after=page.locator(".reader-stage").bounding_box()
        # Loading and the complete original share the same stage.
        assert abs(before["width"]-after["width"])<=1 and abs(before["height"]-after["height"])<=1,(width,before,after)
        reading=photo.bounding_box()
        assert abs(reading["width"]/reading["height"]-780/2200)<.01,reading
        assert reading["height"]>after["height"]*1.2
        assert page.locator(".reader-stage").evaluate("el=>el.scrollTop")<=1
        snap("reading-width")
        press('[data-reader="fit"]')
        page.wait_for_function("()=>document.querySelector('.receipt-image img').getAnimations().length===0")
        fit=photo.bounding_box()
        assert fit["height"]<=after["height"]+1
        snap("fit")
        press('[data-reader="in"]')
        # Verify the real spring starts from an intermediate scale with no inline final transform.
        easing=photo.evaluate("el=>el.getAnimations().map(a=>a.effect.getTiming().easing)")
        assert easing and easing[0].startswith(("linear(","cubic-bezier(")),easing
        page.wait_for_function("()=>document.querySelector('.receipt-image img').getAnimations().length===0")
        enlarged=photo.bounding_box()
        assert enlarged["height"]>fit["height"]*1.15,(width,fit,enlarged)
        for _ in range(4):
            if not page.locator('[data-reader="in"]').is_disabled():press('[data-reader="in"]')
        page.wait_for_function("()=>document.querySelector('.receipt-image img').getAnimations().length===0")
        stage=page.locator(".reader-stage")
        stage.evaluate("el=>el.scrollTop=Math.min(el.scrollHeight-el.clientHeight,170)")
        assert stage.evaluate("el=>el.scrollTop")>0
        if touch and engine=="chromium":
            cdp=ctx.new_cdp_session(page)
            r=stage.bounding_box();x,y=r["x"]+r["width"]/2,r["y"]+r["height"]*.75
            start=stage.evaluate("el=>el.scrollTop")
            cdp.send("Input.dispatchTouchEvent",{"type":"touchStart","touchPoints":[{"x":x,"y":y}]})
            for k in range(1,6):
                cdp.send("Input.dispatchTouchEvent",{"type":"touchMove","touchPoints":[{"x":x,"y":y-k*min(12,r["height"]*.05)}]})
                page.wait_for_timeout(12)
            cdp.send("Input.dispatchTouchEvent",{"type":"touchEnd","touchPoints":[]})
            page.wait_for_function("(n)=>document.querySelector('.reader-stage').scrollTop>n",arg=start,timeout=2500)
            cdp.detach()
        snap("zoom")
        # Native touch scrolling surface remains available; real mouse drag is separately exercised.
        if not touch:
            stage.evaluate("el=>el.scrollTop=180")
            r=stage.bounding_box();x,y=r["x"]+r["width"]/2,r["y"]+r["height"]/2
            page.mouse.move(x,y);page.mouse.down();page.mouse.move(x,y-60,steps=5);page.mouse.up()
            assert stage.evaluate("el=>el.scrollTop")>190
        stage.focus();page.keyboard.press("0")
        page.wait_for_function("()=>document.querySelector('.receipt-image img').getAnimations().length===0")
        restored=photo.bounding_box()
        assert abs(restored["width"]-fit["width"])<=1 and abs(restored["height"]-fit["height"])<=1,(restored,fit)
        bounds()
        blob=photo.get_attribute("src")
        image_load="u=>new Promise(resolve=>{const i=new Image();i.onload=()=>resolve(true);i.onerror=()=>resolve(false);i.src=u})"
        assert page.evaluate(image_load,blob)
        with page.expect_download() as value:
            press('#dialog [download]')
        assert Path(value.value.path()).read_bytes()==data
        page.keyboard.press("Escape")
        expect(page.locator("#dialog")).not_to_be_visible()
        expect(page.locator(".receipt-image img")).to_have_count(0)
        assert not page.evaluate(image_load,blob)
        # The service sheet uses the same reader, without affecting selection.
        press('a[href^="#case/"]')
        expect(page.locator("#case-editor")).to_be_visible()
        press("[data-file]")
        expect(page.locator("#case-lightbox .reader-stage")).to_be_visible()
        expect(page.locator("#case-lightbox img")).to_be_visible()
        press('#case-lightbox [data-reader="in"]')
        page.wait_for_function("()=>document.querySelector('#case-lightbox img').getAnimations().length===0")
        press('[data-case="close-image"]');expect(page.locator("#case-lightbox")).not_to_be_visible()
        expect(page.locator("#case-lightbox img")).to_have_count(0)
        field=page.locator('input[name="fields"][value="serial"]')
        if not field.is_checked():field.check()
        if width<760:
            press('.case-small-nav [data-view-to="proof"]')
        expect(page.locator('#case-paper [data-sheet-key="fields:serial"]')).to_contain_text("FIELD-SAMPLE-035")
        snap("paper")
        if width<760:press('.case-small-nav [data-view-to="edit"]')
        field.uncheck()
        expect(page.locator('#case-paper [data-sheet-key="fields:serial"]')).to_have_count(0)
        page.emulate_media(reduced_motion="reduce")
        page.wait_for_function("()=>matchMedia('(prefers-reduced-motion:reduce)').matches")
        press("[data-file]")
        expect(page.locator("#case-lightbox img")).to_be_visible()
        page.wait_for_function("()=>document.querySelector('#case-lightbox img').naturalWidth===780")
        press('#case-lightbox [data-reader="in"]')
        motion=page.locator("#case-lightbox img").evaluate("el=>({matrix:getComputedStyle(el).transform,animations:el.getAnimations().map(a=>({duration:a.effect.getTiming().duration,state:a.playState})),reduce:matchMedia('(prefers-reduced-motion:reduce)').matches})")
        assert motion["matrix"]=="none" and all(a["duration"]<=.02 or a["state"]=="finished" for a in motion["animations"]),motion
        press('[data-case="close-image"]')
        bounds()
        results.append({"size":[width,height],"stage":after,"reading":reading,"fit":fit,"zoom":enlarged,"easing":easing})
        print(f"PASS · {engine} {width}×{height}: stable reader, original ratio, zoom, fit, ZIP source, cleanup, selected rows, reduced motion",flush=True)
        ctx.close()
    if folder:(folder/f"{engine}-receipt-motion.json").write_text(json.dumps(results,indent=2))

def transition_fallback(browser,origin):
    # Exercise the documented fallback when a native engine delays its
    # update callback: the real data must render, but not render twice.
    ctx=browser.new_context(locale="zh-CN",viewport={"width":1440,"height":940},has_touch=False,reduced_motion="no-preference")
    def post(path,**kwargs):
        r=ctx.request.post(origin+path,**kwargs);assert r.ok
    post("/api/auth/register",data={"name":"林禾","email":"owner-"+uuid4().hex+"@example.test","password":"Paper and stone 3287"})
    post("/api/items",data={"name":"相机 A"})
    post("/api/items",data={"name":"咖啡机 B"})
    page=ctx.new_page()
    page.add_init_script("""window.snapshotStarts=0;window.snapshotSkips=0;window.delayedCallbacks=[];
      // This is a deliberate native callback fault injection. Keep ordinary
      // media behavior intact; simulate an eligible pointer for this exact
      // snapshot query rather than depending on the host headless profile.
      const nativeMedia='(min-width:1000px) and (pointer:fine) and (not (any-pointer:coarse))';
      const match=window.matchMedia.bind(window);
      window.matchMedia=query=>{
        const result=match(query);
        if(query===nativeMedia)Object.defineProperty(result,'matches',{value:true});
        return result;
      };
      window.releaseDelayedCallbacks=()=>{for(const callback of window.delayedCallbacks.splice(0))callback()};
      document.startViewTransition=callback=>{
        window.snapshotStarts++;
        let resolveFinished;
        const finished=new Promise(r=>resolveFinished=r);
        const updateCallbackDone=new Promise(resolve=>window.delayedCallbacks.push(()=>{callback();resolve();resolveFinished()}));
        return {updateCallbackDone,ready:updateCallbackDone,finished,skipTransition:()=>{window.snapshotSkips++;resolveFinished()}};
      };""")
    page.goto(origin+"/app")
    page.get_by_role("link",name="相机 A",exact=False).first.click()
    expect(page.get_by_role("heading",level=1,name="相机 A")).to_be_visible(timeout=2500)
    assert page.evaluate("snapshotStarts===1 && snapshotSkips===1"),page.evaluate("[snapshotStarts,snapshotSkips,document.hidden,matchMedia('(min-width:1000px) and (pointer:fine) and (not (any-pointer:coarse))').matches]")
    assert not page.evaluate("document.documentElement.classList.contains('record-transitioning')")
    page.evaluate("window.openedHeading=document.querySelector('.detail-title h1')")
    page.evaluate("releaseDelayedCallbacks()")
    assert page.evaluate("openedHeading===document.querySelector('.detail-title h1')")
    page.locator("a.back").click()
    expect(page.get_by_role("heading",name="我的物品")).to_be_visible()
    page.get_by_role("link",name="咖啡机 B",exact=False).first.click()
    expect(page.get_by_role("heading",level=1,name="咖啡机 B")).to_be_visible(timeout=2500)
    page.locator("a.back").click()
    expect(page.get_by_role("heading",name="我的物品")).to_be_visible()
    page.evaluate("releaseDelayedCallbacks()")
    expect(page.get_by_role("heading",name="我的物品")).to_be_visible()
    assert page.evaluate("snapshotStarts===2 && snapshotSkips===2"),page.evaluate("[snapshotStarts,snapshotSkips]")
    ctx.close()
    print("PASS · Delayed native snapshot callback: prompt fallback, exactly-once render and no stale route repaint",flush=True)

if __name__=="__main__":
    engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium");folder=Path(os.environ["FOLIORILL_TEST_ARTIFACTS"]) if os.environ.get("FOLIORILL_TEST_ARTIFACTS") else None
    if folder:folder.mkdir(parents=True,exist_ok=True)
    with isolated_server() as origin,sync_playwright() as p:
        path=os.environ.get("CHROMIUM_EXECUTABLE") if engine=="chromium" else None
        with getattr(p,engine).launch(**({"executable_path":path} if path else {})) as browser:
            run(browser,origin,engine,folder)
            transition_fallback(browser,origin)
