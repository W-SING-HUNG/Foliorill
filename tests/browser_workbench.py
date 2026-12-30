"""Shared workbench navigation, motion and stale destructive-action check."""
from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4
from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server


def check(browser,origin,*,touch=False):
    context=browser.new_context(viewport={"width":1440,"height":940},locale="zh-CN",reduced_motion="no-preference",has_touch=touch)
    page=context.new_page()
    errors=[]
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.add_init_script("""(() => {
      window.recordTransitions=0;
      window.nativeRecordEvidence=[];
      window.recordObjectAnimations=[];
      const animate=Element.prototype.animate;
      if(animate)Element.prototype.animate=function(...args){
        const animation=animate.apply(this,args);
        if(this.matches('.detail-hero .item-art .object')){
          const frames=animation.effect?.getKeyframes?.() || [];
          window.recordObjectAnimations.push({
            duration:animation.effect?.getTiming?.().duration,
            transforms:frames.map(frame=>frame.transform)
          });
        }
        return animation;
      };
      const start=Document.prototype.startViewTransition;
      if(start)Document.prototype.startViewTransition=function(cb){
        window.recordTransitions++;
        const evidence={
          source:document.querySelector('.item-card .item-art')?.style.viewTransitionName,
          target:null,updated:false,ready:false
        };
        window.nativeRecordEvidence.push(evidence);
        const transition=start.call(this,()=>{
          const result=cb();
          evidence.target=document.querySelector('.detail-hero .item-art')?.style.viewTransitionName;
          return result;
        });
        transition.updateCallbackDone.then(()=>{evidence.updated=true},()=>{});
        transition.ready.then(()=>{evidence.ready=true},()=>{});
        return transition;
      };
    })()""")
    def post(path,**kw):
        r=context.request.post(origin+path,**kw)
        assert r.ok, (path,r.status,r.text()[:200])
        return r.json()
    def snap(name):
        base=os.environ.get("FOLIORILL_TEST_ARTIFACTS")
        if base:
            Path(base).mkdir(parents=True,exist_ok=True)
            page.screenshot(path=Path(base)/name,animations="disabled")
    def open_record_with_motion(*,keyboard=False):
        # The View Transition API alone does not establish that a device has
        # a fine pointer. Some headless engines expose the API but report
        # pointer:none; touch and narrow viewports use the real record instead.
        capabilities=page.evaluate("""() => ({
          source:document.querySelector('.item-card .item-art')?.isConnected === true,
          motion:typeof HTMLElement.prototype.animate === 'function' && !matchMedia('(prefers-reduced-motion: reduce)').matches,
          visible:!document.hidden,
          native:typeof document.startViewTransition === 'function',
          pointer:matchMedia('(min-width:1000px) and (pointer:fine) and (not (any-pointer:coarse))').matches
        })""")
        assert capabilities['source'] and capabilities['motion'] and capabilities['visible'],capabilities
        count=page.evaluate("window.recordTransitions")
        object_count=page.evaluate("window.recordObjectAnimations.length")
        card=page.locator(".item-card")
        if keyboard:
            card.focus()
            expect(card).to_be_focused()
            page.keyboard.press("Enter")
        elif touch:
            card.tap()
        else:
            card.click()
        # The list card also has an identically named h3. Only the detail
        # h1 proves that the asynchronous navigation has committed.
        expect(page.get_by_role("heading",level=1,name="Field 35 便携相机")).to_be_visible()
        page.wait_for_function("() => !document.documentElement.classList.contains('record-transitioning')")
        if capabilities['native'] and capabilities['pointer']:
            assert page.evaluate("window.recordTransitions")==count+1,(count,page.evaluate("window.recordTransitions"),capabilities)
            evidence=page.evaluate("window.nativeRecordEvidence.at(-1)")
            assert evidence=={'source':'record-image','target':'record-image','updated':True,'ready':True},evidence
            print("PASS · 桌面精细指针：原生共享物品过渡")
        else:
            assert page.evaluate("window.recordTransitions")==count,capabilities
            created=page.evaluate("window.recordObjectAnimations.slice("+str(object_count)+")")
            assert len(created)==1,created
            assert created[0]['duration']>0,created
            transforms=created[0]['transforms']
            assert len(transforms)>=2 and transforms[0] and transforms[-1] and transforms[0]!=transforms[-1],created
            print("PASS · 非精细指针或窄屏：真实物品图的弹性过渡")
        expect(page.locator('.detail-hero .item-art .object')).to_be_visible()

    try:
        post("/api/auth/register",data={"name":"林禾","email":"owner-"+uuid4().hex+"@example.test","password":"Paper & Stone 3219"})
        item=post("/api/items",data={"name":"Field 35 便携相机","brand":"拾光","model":"F35-S","category":"数码电子","warranty_until":"2029-09-04"})["item"]
        path="/api/items/"+item["id"]
        page.goto(origin+"/app");expect(page.locator(".item-card")).to_have_count(1)
        assert page.locator(".item-card").bounding_box()["y"]<510
        page.keyboard.press("Tab")
        expect(page.locator(".skip-link")).to_be_focused()
        for width in [320,390,768,1024,1440]:
            page.set_viewport_size({"width":width,"height":940 if width>1000 else 844})
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            if width in (320,390):
                controls=page.evaluate("""()=>['.search-tools .searchbox','.search-tools [data-act=find-serial]','.tools [data-act=filter-options]'].map(selector=>{
                    const el=document.querySelector(selector),r=el.getBoundingClientRect();
                    const x=r.left+r.width/2,y=r.top+r.height/2,hit=document.elementFromPoint(x,y);
                    return {selector,x:r.left,y:r.top,width:r.width,height:r.height,hit:el===hit||el.contains(hit)};
                })""")
                assert all(min(c["width"],c["height"])>=43.9 and c["hit"] for c in controls),(width,touch,controls)
                for left,right in zip(controls,controls[1:]):
                    assert left["x"]+left["width"]<=right["x"]+1,(width,touch,controls)
                    assert abs(left["y"]+left["height"]/2-right["y"]-right["height"]/2)<=2,(width,touch,controls)
                if touch:
                    toggle=page.locator('[data-act=filter-options]')
                    toggle.tap()
                    for selector in ("#cat-filter","#sort"):
                        choice=page.locator(selector)
                        expect(choice).to_be_visible()
                        box=choice.bounding_box()
                        assert min(box["width"],box["height"])>=43.9,(width,selector,box)
                        assert choice.evaluate("""el=>{
                          const r=el.getBoundingClientRect(),hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
                          return el===hit||el.contains(hit);
                        }"""),(width,selector,box)
                    toggle.tap()
                    expect(page.locator("#cat-filter")).not_to_be_visible()
                    expect(page.locator("#sort")).not_to_be_visible()
                    page.locator(".skip-link").focus()
            if width==390:
                assert page.locator(".top-inner").bounding_box()["height"]<62
                first=page.locator(".item-card").bounding_box()["y"]
                assert first<620,(width,touch,first,controls)
                # The labelled serial action has not increased the former
                # results-heading height, even after a successful text search.
                group=page.locator(".group-heading").bounding_box()
                heading=page.locator(".group-heading h2").bounding_box()
                assert abs(group["height"]-heading["height"])<=1,(width,touch,group,heading)
                page.locator("#q").fill("Field 35")
                expect(page.locator(".item-card")).to_have_count(1)
                found=page.locator(".item-card").bounding_box()["y"]
                assert abs(found-first)<=1 and found<620,(first,found,width,touch)
                expect(page.get_by_role("button",name="查序列号",exact=True)).to_have_count(1)
                page.locator("#q").fill("")
                page.locator(".skip-link").focus()
                expect(page.locator(".workspace-menu summary")).to_be_visible()
                page.locator(".workspace-menu summary").click()
                expect(page.locator(".workspace-menu-links a[href='/backup']")).to_be_visible()
                page.keyboard.press("Escape");expect(page.locator(".workspace-menu")).not_to_have_attribute("open")
            if width>=1024:
                expect(page.locator(".workspace-rail")).to_be_visible()
        assert page.evaluate("import('/assets/motion-runtime.js').then(m=>m.motionReady)")
        if touch:
            assert page.evaluate("matchMedia('(any-pointer:coarse)').matches")
        open_record_with_motion()
        page.locator('a.back').click();expect(page.locator(".item-card")).to_be_visible()
        # Exercise the non-snapshot path even on engines that supported the
        # desktop snapshot. The item still opens and a real WAAPI transform
        # animates the actual record artwork.
        page.set_viewport_size({"width":834,"height":940})
        open_record_with_motion(keyboard=not touch)
        page.locator('a.back').click();expect(page.locator(".item-card")).to_be_visible()
        page.set_viewport_size({"width":1440,"height":940})
        page.emulate_media(reduced_motion="reduce")
        page.wait_for_function("() => matchMedia('(prefers-reduced-motion: reduce)').matches")
        count=page.evaluate("window.recordTransitions")
        object_count=page.evaluate("window.recordObjectAnimations.length")
        if touch:page.locator(".item-card").tap()
        else:page.locator(".item-card").click()
        expect(page.get_by_role("heading",level=1,name="Field 35 便携相机")).to_be_visible()
        assert page.evaluate("window.recordTransitions")==count
        assert page.evaluate("window.recordObjectAnimations.length")==object_count
        if touch:
            assert not errors,errors
            return
        page.locator("[data-act=jump-record][data-id=files]").click()
        expect(page.locator("#files")).to_be_focused()
        page.locator("[data-act=delete-item]").click();expect(page.locator("#modal-form")).to_contain_text("0 份原件")
        assert context.request.patch(origin+path,data={"notes":"不应被旧页删除"}).ok
        page.locator("#modal-form [type=submit]").click()
        expect(page.locator("#toast")).to_contain_text("确认最新内容")
        assert context.request.get(origin+path).ok
        print("PASS · 工作台首屏、真实共享物品过渡、减少动效、直达焦点、永久删除冲突保护")
        page.emulate_media(reduced_motion="no-preference")
        for route,heading in [("import","导入"),("backup","备份"),("account","账户设置")]:
            page.locator(".workspace-rail a[href='/"+route+"']").click()
            page.wait_for_url("**/"+route)
            expect(page.locator(".workspace-rail a[aria-current=page]")).to_have_attribute("href","/"+route)
            expect(page.locator("h1")).to_contain_text(heading)
            for width in [320,390,768,1024,1440]:
                page.set_viewport_size({"width":width,"height":940 if width>1000 else 844})
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1"), (route,width)
                if width==390:
                    expect(page.locator(".workspace-menu summary")).to_be_visible()
                    snap(route+"-phone.png")
            snap(route+".png")
        print("PASS · 批量导入、备份与迁移、账户页共用同一导航；五种屏宽无横向溢出")
        assert not errors,errors
    finally:context.close()

if __name__=='__main__':
    with isolated_server() as origin, sync_playwright() as p:
        exe=os.environ.get("CHROMIUM_EXECUTABLE")
        # Full Chromium's modern headless mode provides the ordinary desktop
        # device profile when available. The capability checks above still
        # verify the non-snapshot branch on a pointerless host.
        with p.chromium.launch(**({"executable_path":exe} if exe else {"channel":"chromium"})) as browser:
            check(browser,origin)
            check(browser,origin,touch=True)
