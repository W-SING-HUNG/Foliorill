"""Check wayfinding through sign-in, the compact navigation and long collections."""
from __future__ import annotations

import os
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server, screenshot

PROFILES = ((390, 844, True), (820, 1180, True), (1440, 900, False))


def check_menu(page, selector, name):
    menu = page.locator(selector)
    trigger, panel = menu.locator("summary"), menu.locator(".nav-sheet")
    expect(trigger).to_have_accessible_name("打开" + name)
    trigger.focus()
    trigger.press("Enter")
    expect(panel).to_be_visible()
    expect(trigger).to_have_accessible_name("关闭" + name)
    rect = panel.bounding_box()
    assert rect and rect["x"] >= 11 and rect["x"] + rect["width"] <= page.viewport_size["width"] - 11, rect
    for link in panel.locator("a").all():
        box = link.bounding_box()
        assert box and box["height"] >= 44 and box["width"] >= 44, box
    panel.locator("a").last.focus()
    page.keyboard.press("Tab")
    expect(panel).to_be_hidden()
    expect(trigger).not_to_be_focused()
    trigger.focus()
    trigger.press("Space")
    expect(panel).to_be_visible()
    panel.locator("a").first.focus()
    page.keyboard.press("Escape")
    expect(panel).to_be_hidden()
    expect(trigger).to_be_focused()
    trigger.press("Enter")
    expect(panel).to_be_visible()
    narrow=page.viewport_size
    page.set_viewport_size({"width": 1440, "height": 900})
    page.wait_for_function("(s)=>!document.querySelector(s).open", arg=selector)
    page.set_viewport_size(narrow)
    expect(trigger).to_be_visible()
    expect(panel).to_be_hidden()
    assert menu.evaluate("e=>!e.open")
    page.set_viewport_size({"width":1440,"height":900})


def check_nav_first_frame(browser, origin):
    """Measure native opening within the same turn, before a toggle event can reposition anything."""
    native_geometry = """(menu, repeat=true) => {
      const panel=menu.querySelector(".overview-menu-panel,.workspace-menu-links");
      const summary=menu.querySelector("summary");
      const link=panel.querySelector("a");
      function read(){
        const r=panel.getBoundingClientRect(), q=link.getBoundingClientRect();
        return {left:r.left,right:r.right,top:r.top,bottom:r.bottom,width:r.width,
          viewport:document.documentElement.clientWidth,height:innerHeight,
          hit:link.contains(document.elementFromPoint(q.x+q.width/2,q.y+q.height/2))};
      }
      if(repeat===false)return [read()];
      const samples=[];
      for(let i=0;i<4;i++){menu.open=false;summary.click();samples.push(read());}
      return samples;
    }"""
    def assert_samples(label, samples):
        for r in samples:
            assert r["width"] > 0 and r["left"] >= 11 and r["right"] <= r["viewport"]-11, (label,r)
            assert r["bottom"] <= r["height"]+.5 and r["hit"],(label,r)
    profiles=((320,568),(360,800),(375,812),(390,844),(568,320),(667,375))
    ctx=browser.new_context(viewport={"width":320,"height":568},has_touch=True,is_mobile=True,
                            locale="zh-CN",reduced_motion="no-preference")
    try:
        page=ctx.new_page()
        for width,height in profiles:
            page.set_viewport_size({"width":width,"height":height})
            for target in ("/","/demo","/guide"):
                page.goto(origin+target)
                menu=page.locator(".overview-menu")
                expect(menu).to_have_class("overview-menu nav-disclosure")
                assert_samples((width,target),menu.evaluate(native_geometry))
                # Native touch opens the same menu after dismissal.
                page.keyboard.press("Escape")
                expect(menu.locator(".overview-menu-panel")).to_be_hidden()
                menu.locator("summary").tap()
                assert_samples((width,target,"touch"),menu.evaluate(native_geometry,False))
                page.keyboard.press("Escape")
        response=ctx.request.post(origin+"/api/auth/register",data={
            "name":"林禾","email":f"nav-frame-{uuid4().hex}@example.test",
            "password":"A complete collection for testing navigation!",
        })
        assert response.ok,response.text()
        for width,height in (*profiles,(844,390)):
            page.set_viewport_size({"width":width,"height":height})
            page.goto(origin+"/app")
            menu=page.locator(".workspace-menu")
            expect(menu).to_have_class("workspace-menu nav-disclosure")
            assert_samples((width,"workspace"),menu.evaluate(native_geometry))
        page.close()
        # Deliberately leave the public enhancement request pending until after
        # the first native open. The initial layout and hit must still be valid.
        pending=[]
        delayed=ctx.new_page()
        delayed.route("**/assets/disclosure-nav.js",lambda route:pending.append(route))
        delayed.set_viewport_size({"width":375,"height":812})
        delayed.goto(origin+"/guide",wait_until="domcontentloaded")
        menu=delayed.locator(".overview-menu")
        expect(menu).to_have_class("overview-menu")
        assert_samples(("delayed","native"),menu.evaluate(native_geometry))
        delayed.wait_for_function("document.querySelector('.overview-menu').open")
        assert pending
        pending.pop().continue_()
        expect(menu).to_have_class("overview-menu nav-disclosure")
        expect(menu.locator("summary")).to_have_accessible_name("关闭产品导航")
        assert_samples(("delayed","enhanced"),menu.evaluate(native_geometry))
        delayed.keyboard.press("Escape")
        expect(menu.locator(".overview-menu-panel")).to_be_hidden()
        print("PASS · Compact navigation first frame: six phone sizes, three public pages, seven workspace sizes, repeated opens and delayed enhancement",flush=True)
    finally:
        ctx.close()


def check_pressed_targets(browser, origin):
    """Press and release actual controls while sampling their hit rectangles."""
    ctx=browser.new_context(viewport={"width":320,"height":844},has_touch=True,is_mobile=True,
                            locale="zh-CN",reduced_motion="no-preference")
    sample="""async el=>{
      const frames=[];
      for(let i=0;i<16;i++){
        const r=el.getBoundingClientRect(),hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
        frames.push([r.width,r.height,el.contains(hit)]);
        await new Promise(requestAnimationFrame);
      }
      return frames;
    }"""
    def valid(frames,label,baseline=None):
        for x,y,hit in frames:
            assert min(x,y)>=43.9 and hit,(label,frames)
            if baseline:assert abs(x-baseline["width"])<=.1 and abs(y-baseline["height"])<=.1,(label,frames)
    try:
        r=ctx.request.post(origin+"/api/auth/register",data={"name":"林禾","email":f"press-{uuid4().hex}@example.test","password":"A full collection with stable controls!"})
        assert r.ok,r.text()
        r=ctx.request.post(origin+"/api/items",data={"name":"便携相机","category":"数码"})
        assert r.ok,r.text()
        page=ctx.new_page();page.goto(origin+"/app")
        filter_button=page.locator("[data-act=filter-options]")
        expect(filter_button).to_be_visible();filter_button.scroll_into_view_if_needed()
        initial=filter_button.bounding_box()
        page.mouse.move(initial["x"]+initial["width"]/2,initial["y"]+initial["height"]/2)
        page.mouse.down()
        try:
            page.wait_for_function("document.querySelector('[data-act=filter-options]').matches(':active')")
            valid(filter_button.evaluate(sample),"held filter",initial)
        finally:page.mouse.up()
        # A previous press must not leave a compressed control as the layout changes.
        page.set_viewport_size({"width":390,"height":844})
        valid(filter_button.evaluate(sample),"released and resized filter")
        filter_button.tap()
        valid(filter_button.evaluate(sample),"second touch release")

        page.locator("[data-act=add]").first.click()
        dialog=page.locator("#dialog")
        expect(dialog).to_be_visible()
        dialog.locator(".dfoot [data-act=close]").scroll_into_view_if_needed()
        sizes=dialog.evaluate("""el=>{
          const animation=el.getAnimations().find(a=>a.animationName==="archive-dialog-in");
          if(!animation)return [];
          const control=el.querySelector(".dfoot [data-act=close]");
          const duration=animation.effect.getComputedTiming().duration, samples=[];
          animation.pause();
          for(const fraction of [0,.1,.25,.5,.75,.99,1]){
            animation.currentTime=duration*fraction;
            const r=control.getBoundingClientRect();
            samples.push([r.width,r.height,control.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))]);
          }
          animation.finish();
          return samples;
        }""")
        assert len(sizes)==7,sizes
        for w,h,hit in sizes:assert hit and abs(w-sizes[-1][0])<=.1 and abs(h-sizes[-1][1])<=.1,(sizes,w,h)
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()

        # Inspect the genuine site entrance animation at every sampled phase,
        # including its first presentation, without depending on CI speed.
        public=ctx.new_page()
        public.add_init_script("""(()=>{
          const original=Element.prototype.animate;
          Element.prototype.animate=function(...args){
            const animation=original.apply(this,args);
            if(this.matches('.object-hero')){window.heroArrival=animation;animation.pause();}
            return animation;
          }
        })()""")
        public.goto(origin)
        public.wait_for_function("!!window.heroArrival")
        phase=public.locator(".hero-phases button").first
        phase.scroll_into_view_if_needed()
        frames=phase.evaluate("""el=>{
          const a=window.heroArrival,delay=a.effect.getTiming().delay,duration=a.effect.getComputedTiming().duration,frames=[];
          for(const t of [0,.1,.25,.5,.75,.99,1]){
            a.currentTime=delay+t*duration;
            const r=el.getBoundingClientRect();
            frames.push([r.width,r.height,el.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))]);
          }
          a.finish();
          return frames;
        }""")
        baseline={"width":frames[-1][0],"height":frames[-1][1]}
        valid(frames,"site preview entrance",baseline)
        primary=public.locator(".hero-actions .primary-link")
        primary.scroll_into_view_if_needed()
        initial=primary.bounding_box()
        public.mouse.move(initial["x"]+initial["width"]/2,initial["y"]+initial["height"]/2)
        public.mouse.down()
        try:
            valid(primary.evaluate(sample),"public primary press",initial)
        finally:
            public.mouse.move(2,2)
            public.mouse.up()
        print("PASS · Fixed hit geometry during press, release, viewport change, dialogs and site preview entrance",flush=True)
    finally:ctx.close()


def check_menu_without_resize_events(browser, origin):
    """A viewport can change without delivering layout notifications."""
    ctx=browser.new_context(viewport={"width":390,"height":844},has_touch=True,is_mobile=True,
                            locale="zh-CN",reduced_motion="reduce")
    ctx.add_init_script("""(()=>{
      window.addEventListener("resize",e=>e.stopImmediatePropagation(),true);
      window.ResizeObserver=undefined;
      const native=window.matchMedia;
      window.reportedBreakpoints=[];
      window.matchMedia=function(query){
        const result=native.call(window,query);
        if(query==="(max-width:760px)"||query==="(max-width:1000px)"){
          const listen=result.addEventListener;
          // Also retain the initial value, just as an omitted responsive
          // notification can leave a browser's previously reported state stale.
          window.reportedBreakpoints.push([query,result.matches]);
          Object.defineProperty(result,"matches",{value:result.matches});
          result.addEventListener=function(type,...rest){if(type!=="change")return listen.call(this,type,...rest);};
        }
        return result;
      };
    })()""")
    try:
        r=ctx.request.post(origin+"/api/auth/register",data={"name":"林禾","email":f"resize-{uuid4().hex}@example.test","password":"A complete set of layout checks!"})
        assert r.ok,r.text()
        page=ctx.new_page()
        for route,selector,limit in (("/",".overview-menu",760),("/app",".workspace-menu",1000)):
            for initial in (390,1440):
                page.set_viewport_size({"width":initial,"height":844})
                page.goto(origin+route)
                menu=page.locator(selector)
                trigger=menu.locator("summary")
                panel=menu.locator(".nav-sheet")
                expect(menu).to_have_class(selector[1:]+" nav-disclosure")
                assert [f"(max-width:{limit}px)",initial<=limit] in page.evaluate("window.reportedBreakpoints")
                page.set_viewport_size({"width":390,"height":844})
                expect(trigger).to_be_visible()
                for narrow,wide in ((390,1440),(limit,limit+1)):
                    page.set_viewport_size({"width":narrow,"height":844})
                    expect(trigger).to_be_visible()
                    trigger.focus();trigger.press("Enter")
                    expect(panel).to_be_visible()
                    page.set_viewport_size({"width":wide,"height":844})
                    # The actual native state must close, not merely be hidden by CSS.
                    page.wait_for_function("(selector)=>!document.querySelector(selector).open",arg=selector,timeout=4000)
                    page.set_viewport_size({"width":narrow,"height":844})
                    expect(trigger).to_be_visible();expect(panel).to_be_hidden()
                    assert menu.evaluate("e=>!e.open")
        print("PASS · Both navigation breakpoints dismiss the open state even with resize notifications unavailable",flush=True)
    finally:ctx.close()


def check(browser, origin):
    check_nav_first_frame(browser, origin)
    check_menu_without_resize_events(browser, origin)
    check_pressed_targets(browser, origin)
    for width, height, touch in PROFILES:
        ctx = browser.new_context(viewport={"width":width, "height":height}, has_touch=touch,
                                  is_mobile=touch, locale="zh-CN", reduced_motion="reduce")
        try:
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            for dest,label in (("import", "表格导入"), ("backup","档案备份"), ("p/"+"a"*32,"物品交接卡")):
                page.goto(origin+"/login?next=/"+dest)
                expect(page.locator(".gate-context")).to_have_text(label)
                assert "a"*32 not in page.locator("main").inner_text()
                page.locator('.under-form a').click()
                expect(page.locator(".gate-context")).to_have_text(label)
                expect(page.locator(".description")).to_contain_text("保存恢复密钥")
                if touch:
                    box=page.locator(".under-form a").bounding_box()
                    assert min(box["height"],box["width"])>=44
            page.goto(origin+"/login?next=/other")
            expect(page.locator("#gate-form")).to_be_visible()
            expect(page.locator(".gate-context")).to_have_count(0)
            if width == 390:
                for n in (320,390):
                    page.set_viewport_size({"width":n, "height":height})
                    page.goto(origin+"/guide")
                    check_menu(page,".overview-menu","产品导航")
                page.set_viewport_size({"width":width,"height":height})

            def post(path, data):
                response = ctx.request.post(origin + path, data=data)
                assert response.ok, response.text()
                return response.json()

            post("/api/auth/register", {
                "name":"林禾", "email":f"continuity-{uuid4().hex}@example.test",
                "password":"A complete collection of treasured objects!",
            })
            for n in range(22):
                post("/api/items", {"name":f"相机 {n:02}", "category":"数码",
                                    "warranty_until":"2029-12-01", "return_until":"2029-11-10"})
            page.goto(origin+"/app")
            expect(page.locator(".item-card")).to_have_count(22)
            for key,selector in (("cards",".item-card"),("list",".compact-row"),("dates",".deadline-row")):
                if key!="cards":
                    action="view-list" if key=="list" else "toggle-view"
                    page.locator(f'[data-act="{action}"]').click()
                source=page.locator(selector).nth(18)
                source.evaluate("e=>e.scrollIntoView({block:'center',behavior:'instant'})")
                source.focus()
                top=source.bounding_box()["y"]
                href,term=source.get_attribute("href"),source.get_attribute("data-term")
                source.press("Enter")
                expect(page.locator(".detail-hero")).to_be_visible()
                if key=="list":
                    page.go_back()
                else:
                    page.locator(".record-topline .back").click()
                original=page.locator(f'{selector}[href="{href}"]'+(f'[data-term="{term}"]' if term else ""))
                expect(original).to_be_focused()
                assert abs(original.bounding_box()["y"]-top)<=2,(width,key,top,original.bounding_box())
                if key=="cards":
                    screenshot(page, f"returned-item-{width}.png")
                    # If the device rotates while reading, keep the item visible,
                    # not a stale pixel offset. Restore normal motion as well.
                    page.emulate_media(reduced_motion="no-preference")
                    original.click()
                    expect(page.locator(".detail-hero")).to_be_visible()
                    if touch: page.set_viewport_size({"width":height,"height":width})
                    page.locator(".record-topline .back").click()
                    expect(original).to_be_focused()
                    box=original.bounding_box()
                    assert box and box["y"] >= -1 and box["y"]+box["height"] <= page.viewport_size["height"]+1, box
                    page.emulate_media(reduced_motion="reduce")
                    if touch: page.set_viewport_size({"width":width,"height":height})
            if touch:
                page.evaluate("window.scrollTo({top:0,behavior:'instant'})")
                check_menu(page,".workspace-menu","工作区导航")
            assert not errors,errors
            print(f"PASS · {width}px: relevant sign-in, three exact return positions, keyboard and navigation",flush=True)
        finally:
            ctx.close()


if __name__ == "__main__":
    engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
    executable=os.environ.get("CHROMIUM_EXECUTABLE" if engine=="chromium" else "WEBKIT_EXECUTABLE")
    with isolated_server() as origin, sync_playwright() as runtime:
        with getattr(runtime,engine).launch(**({"executable_path":executable} if executable else {})) as browser:
            check(browser,origin)
