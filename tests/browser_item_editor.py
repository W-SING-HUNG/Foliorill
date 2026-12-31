"""Exercise purchase entry, custom categories, full currency selection and form geometry."""
from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server, screenshot

ROOT=Path(__file__).resolve().parents[1]
CURRENCIES=set(json.loads((ROOT/"web/currencies.json").read_text("utf-8")))
PROFILES=((320,568,True),(390,844,True),(568,320,True),(820,1180,True),(1440,900,False))


def check_editor_motion(browser,origin):
    """Measure actual presentation animations without delaying real input."""
    ctx=browser.new_context(viewport={"width":390,"height":844},has_touch=True,is_mobile=True,
                            locale="zh-CN",reduced_motion="no-preference")
    try:
        response=ctx.request.post(origin+"/api/auth/register",data={"name":"林禾",
            "email":f"editor-motion-{uuid4().hex}@example.test","password":"A collection of real transitions!"})
        assert response.ok,response.text()
        page=ctx.new_page()
        page.add_init_script("""(()=>{
          const native=Element.prototype.animate;
          window.editorAnimations=[];
          Element.prototype.animate=function(...args){
            const animation=native.apply(this,args);
            if(this.matches('.editor-picker-panel,.editor-custom-category,.editor-more-content,.editor-filled-count'))
              window.editorAnimations.push({element:this,animation});
            return animation;
          };
        })()""")
        page.goto(origin+"/app")
        page.locator("[data-act=add]").first.click()
        form=page.locator('#modal-form[data-editor="item"]')
        form.locator("[name=name]").fill("Field 35 便携相机")
        def probe(selector,control=None):
            page.wait_for_function("(s)=>window.editorAnimations.some(r=>r.element.matches(s))",arg=selector)
            result=page.evaluate("""([selector,control])=>{
              const record=window.editorAnimations.filter(r=>r.element.matches(selector)).at(-1);
              const a=record.animation,e=record.element,target=control?e.querySelector(control):e;
              const timing=a.effect.getTiming(),frames=a.effect.getKeyframes(),sizes=[];
              a.pause();
              for(const f of [0,.15,.4,.7,1]){
                a.currentTime=(timing.delay||0)+f*timing.duration;
                const b=target.getBoundingClientRect();sizes.push([b.width,b.height]);
              }
              a.finish();
              return {frames:frames.map(f=>f.transform||""),duration:timing.duration,sizes};
            }""",[selector,control])
            assert 0<result["duration"]<=1600 and len(result["frames"])>=2,result
            assert not any("scale" in frame for frame in result["frames"]),result
            for w,h in result["sizes"]:
                assert abs(w-result["sizes"][-1][0])<=.1 and abs(h-result["sizes"][-1][1])<=.1,result
            return result
        category=form.locator('[data-editor-picker="category"]')
        button=category.get_by_role("button",name="查找分类")
        button.click()
        expect(category.locator("[data-picker-query]")).to_be_focused()
        probe(".editor-picker-panel","input")
        category.locator("[data-picker-query]").fill("摄影器材")
        screenshot(page,"editor-motion-category-search.png")
        category.get_by_role("button",name="新建分类：摄影器材").click()
        expect(form.locator("[name=category_draft]")).to_have_value("摄影器材")
        probe(".editor-custom-category","input")
        form.locator(".editor-more summary").click()
        probe(".editor-more-content","input")
        form.locator("[name=serial]").fill("FIELD-35-001")
        expect(form.locator(".editor-filled-count")).to_have_text("1 项已填写")
        probe(".editor-filled-count")
        currency=form.locator('[data-editor-picker="currency"]')
        currency.get_by_role("button",name="查找币种").click()
        currency.locator("[data-picker-query]").fill("CHF")
        screenshot(page,"editor-motion-currency-search.png")
        currency.locator("[data-picker-results] button").first.click()
        expect(form.locator("[name=currency]")).to_have_value("CHF")

        # Dismiss a newly opening panel before its animation finishes.
        currency.get_by_role("button",name="查找币种").click()
        currency.locator("[data-picker-query]").press("Escape")
        expect(currency.locator(".editor-picker-panel")).to_be_hidden()
        assert page.evaluate("""()=>window.editorAnimations.filter(r=>r.element.matches('.editor-picker-panel')).every(r=>r.animation.playState!=='running')""")
        count=page.evaluate("window.editorAnimations.length")
        page.emulate_media(reduced_motion="reduce")
        currency.get_by_role("button",name="查找币种").click()
        expect(currency.locator("[data-picker-query]")).to_be_focused()
        assert page.evaluate("window.editorAnimations.length")==count
        currency.locator("[data-picker-query]").fill("CHF")
        currency.locator("[data-picker-results] button").first.click()
        expect(form.locator("[name=currency]")).to_have_value("CHF")
        expect(form.locator("[name=category_draft]")).to_have_value("摄影器材")
        assert not ctx.request.get(origin+"/api/items").json()["items"]
        print("PASS · Editor motion: real staged feedback, no scaling of controls, interruption and reduced motion preserve values",flush=True)
    finally:ctx.close()


def editor_frame_geometry(form):
    return form.evaluate("""f=>{
      const rect=e=>{const b=e.getBoundingClientRect();return [b.x,b.y,b.width,b.height]};
      return [rect(f.closest('dialog')),rect(f.querySelector('.dhead')),
        rect(f.querySelector('.dfoot')),rect(f.querySelector('[type=submit]'))];
    }""")


def picker_geometry(picker):
    return picker.evaluate("""root=>{
      const rect=e=>{const b=e.getBoundingClientRect();return [b.x,b.y,b.width,b.height]};
      const panel=root.querySelector('.editor-picker-panel'),box=rect(panel);
      return {row:rect(root.parentElement),panel:box,query:rect(panel.querySelector('input')),
        buttons:[...panel.querySelectorAll('[data-picker-results] button')].map(rect),
        columns:getComputedStyle(panel.querySelector('[data-picker-results]')).gridTemplateColumns,
        width:panel.clientWidth,scrollWidth:panel.scrollWidth};
    }""")


def check_picker_geometry(form, picker, query, value, frame, width, height):
    empty=picker_geometry(picker)
    query.fill(value)
    filled=picker_geometry(picker)
    assert max(abs(a-b) for old,new in zip(frame,editor_frame_geometry(form)) for a,b in zip(old,new))<=1, (width,height,frame,editor_frame_geometry(form))
    for measure in (empty,filled):
        row,panel=measure["row"],measure["panel"]
        assert abs(row[0]-panel[0])<=.5 and abs(row[2]-panel[2])<=.5,(width,height,measure)
        assert measure["query"][3]>=47.9 and measure["query"][0]-panel[0]>=11.5,(width,height,measure)
        assert measure["scrollWidth"]<=measure["width"]+1,(width,height,measure)
        assert all(b[3]>=43.9 for b in measure["buttons"]),(width,height,measure)
    if width>600 and height>540:
        # Typing must not move the field being edited. A short phone viewport
        # may legitimately scroll its content for the focused keyboard field.
        assert abs(empty["query"][1]-filled["query"][1])<=1,(width,height,empty,filled)
        if len(filled["buttons"])==2:
            first,last=filled["buttons"]
            assert abs(first[1]-last[1])<=.5 and abs(first[2]-last[2])<=1,(width,height,filled)
    return filled

def check(browser, origin):
    for width,height,touch in PROFILES:
        ctx=browser.new_context(viewport={"width":width,"height":height},has_touch=touch,
                                is_mobile=touch,locale="zh-CN",reduced_motion="reduce")
        try:
            page=ctx.new_page()
            errors=[]
            page.on("pageerror",lambda exc:errors.append(str(exc)))
            def post(path,data):
                result=ctx.request.post(origin+path,data=data)
                assert result.ok,result.text()
                return result.json()
            def all_items():
                return ctx.request.get(origin+"/api/items").json()["items"]

            post("/api/auth/register",{"name":"林禾","email":f"editor-{uuid4().hex}@example.test",
                "password":"A complete collection of recorded items!"})
            archived=post("/api/items",{"name":"旧设备","category":"收藏器材","currency":"KRW"})["item"]
            post("/api/items/"+archived["id"]+"/archive",{"archived":True,
                "expected_updated_at":archived["updated_at"]})
            page.goto(origin+"/app")
            page.locator("[data-act=add]").first.click()
            form=page.locator('#modal-form[data-editor="item"]')
            expect(form).to_be_visible()
            expect(form.locator("legend").first).to_have_text("基本信息")
            expect(form.locator('[name=name]')).to_be_focused()
            expect(form.locator('[name=category] option[value="收藏器材"]')).to_have_count(1)
            measure=form.evaluate("""f=>{
              const r=e=>{const b=e.getBoundingClientRect();return [b.x,b.y,b.width,b.height,b.right,b.bottom]};
              const get=s=>r(f.querySelector(s)),body=f.querySelector('.dbody'),d=body.getBoundingClientRect();
              return {body:r(body),footer:get('.dfoot'),summary:get('.editor-more summary'),
                name:get('[name=name]'),category:get('[name=category]'),brand:get('[name=brand]'),
                model:get('[name=model]'),purchase:get('[name=purchased_on]'),returnDate:get('[name=return_until]'),
                warranty:get('[name=warranty_until]'),find:get('[data-editor-picker=category] button'),
                brandFocusPadding:f.querySelector('[name=brand]').getBoundingClientRect().left-d.left,
                scrollWidth:body.scrollWidth,clientWidth:body.clientWidth};
            }""")
            assert measure["scrollWidth"]<=measure["clientWidth"]+1,(width,measure)
            assert measure["name"][3]>=47.9 and abs(measure["category"][3]-measure["name"][3])<=.1,(width,measure)
            assert abs(measure["brand"][3]-measure["model"][3])<=.1,(width,measure)
            assert measure["summary"][3]>=52 and min(measure["find"][2:4])>=47.9,(width,measure)
            assert all(measure[key][2]>=169.3 for key in ("purchase","returnDate","warranty")),(width,measure)
            date_axes=[round(measure[key][1],1) for key in ("purchase","returnDate","warranty")]
            if width==1440:
                assert len(set(date_axes))==1,(width,measure)
            if width==390:
                # The initial form includes the entire meaningful disclosure, not just its title.
                assert measure["summary"][5]<=measure["body"][5]+1,(width,measure)
            if height==320:
                assert measure["body"][3]>=155,(width,measure)
            screenshot(page,f"editor-{width}-initial.png")
            form.locator("[name=name]").fill("便携相机")
            category=form.locator('[data-editor-picker="category"]')
            # Search the actual reusable classification, including one from an archived item.
            frame=editor_frame_geometry(form)
            category.get_by_role("button",name="查找分类").click()
            q=category.locator("[data-picker-query]")
            expect(q).to_be_focused()
            geometry=check_picker_geometry(form,category,q,"收藏",frame,width,height)
            screenshot(page,f"editor-{width}-category-search.png")
            category.get_by_role("button",name="收藏器材",exact=True).click()
            assert max(abs(a-b) for old,new in zip(frame,editor_frame_geometry(form)) for a,b in zip(old,new))<=1
            print(f"PASS · Category search {width}×{height}: panel={geometry['panel'][2]:.1f}px, row={geometry['row'][2]:.1f}px, result columns={geometry['columns']}, stable dialog and actions",flush=True)
            expect(form.locator("[name=category]")).to_have_value("收藏器材")
            # Search and create a new classification by keyboard.
            category.get_by_role("button",name="查找分类").click()
            q.fill("摄影器材")
            q.press("Enter")
            expect(form).to_be_visible()
            expect(form.locator("[name=category]")).to_have_value("收藏器材")
            assert len(all_items())==1,"Search Enter submitted the parent item."
            expect(category.get_by_role("button",name="新建分类：摄影器材")).to_be_focused()
            page.keyboard.press("Enter")
            draft=form.locator("[name=category_draft]")
            expect(draft).to_be_visible();expect(draft).to_be_focused();expect(draft).to_have_value("摄影器材")
            form.locator("[name=brand]").fill("拾光")
            form.locator("[name=model]").fill("F35-S")
            form.locator("[name=purchased_on]").fill("2026-09-12")
            form.locator("[name=warranty_until]").fill("2026-01-01")
            expect(form.locator("[name=warranty_until]")).to_have_attribute("aria-invalid","true")
            expect(form.locator("#item-date-error")).to_contain_text("不能早于购买日期")
            form.locator("[name=warranty_until]").fill("2028-09-11")
            expect(form.locator("#item-date-error")).to_be_hidden()
            expect(form.locator("[name=warranty_until]")).not_to_have_attribute("aria-invalid","true")
            form.locator("[name=return_until]").fill("2026-09-25")
            summary=form.locator(".editor-more summary")
            summary.focus();summary.press("Enter")
            more=form.locator(".editor-more")
            expect(more).to_have_js_property("open",True)
            # Every currency served by the backend is available through native selection.
            actual=set(form.locator('[name=currency] option').evaluate_all("opts=>opts.map(o=>o.value)"))
            assert actual==CURRENCIES,(actual^CURRENCIES)
            currency=form.locator('[data-editor-picker="currency"]')
            currency.get_by_role("button",name="查找币种").click()
            cq=currency.locator("[data-picker-query]")
            expect(cq).to_be_focused()
            # Escape only closes the local search, not the unfinished record.
            cq.press("Escape")
            expect(currency.locator(".editor-picker-panel")).to_be_hidden()
            expect(form).to_be_visible()
            frame=editor_frame_geometry(form)
            currency.get_by_role("button",name="查找币种").click()
            geometry=check_picker_geometry(form,currency,cq,"A",frame,width,height)
            assert len(geometry["buttons"])==6,(width,height,geometry)
            screenshot(page,f"editor-{width}-currency-search.png")
            geometry=check_picker_geometry(form,currency,cq,"zzzz",frame,width,height)
            cq.press("Enter")
            expect(cq).to_be_focused()
            expect(form).to_be_visible()
            assert len(all_items())==1,"No-result search submitted the parent item."
            geometry=check_picker_geometry(form,currency,cq,"CHF",frame,width,height)
            print(f"PASS · Currency search {width}×{height}: panel={geometry['panel'][2]:.1f}px, row={geometry['row'][2]:.1f}px, stable dialog and actions",flush=True)
            cq.press("Enter")
            expect(form).to_be_visible()
            expect(form.locator("[name=currency]")).to_have_value("CNY")
            assert len(all_items())==1,"Currency search Enter submitted the parent item."
            expect(currency.locator("[data-picker-results] button").first).to_be_focused()
            page.keyboard.press("Enter")
            expect(form.locator("[name=currency]")).to_have_value("CHF")
            form.locator("[name=price]").fill("123.45")
            form.locator("[name=merchant]").fill("山间器物店")
            form.locator("[name=serial]").fill("FIELD-35-001")
            form.locator("[name=notes]").fill("保留原始收据。")
            expect(more.locator(".editor-filled-count")).to_have_text("4 项已填写")
            screenshot(page,f"editor-{width}-filled.png")
            form.locator("[type=submit]").click()
            expect(page.get_by_role("heading",level=1,name="便携相机")).to_be_visible()
            listed=next(item for item in all_items() if item["name"]=="便携相机")
            assert "serial" not in listed # The private serial is only returned via the record route.
            saved=ctx.request.get(origin+"/api/items/"+listed["id"]).json()["item"]
            assert saved["category"]=="摄影器材" and saved["currency"]=="CHF" and saved["serial"]=="FIELD-35-001",saved
            assert float(saved["price"])==123.45 and saved["warranty_until"]=="2028-09-11",saved
            # Reopen, preserve the full saved record and change only one meaningful field.
            page.locator("[data-act=edit]").first.click()
            expect(form.locator("[name=category]")).to_have_value("摄影器材")
            expect(form.locator("[name=currency]")).to_have_value("CHF")
            expect(form.locator("[name=merchant]")).to_have_value("山间器物店")
            form.locator("[name=notes]").fill("新备注。")
            form.locator("[type=submit]").click()
            expect(form).to_be_hidden()
            after=ctx.request.get(origin+"/api/items/"+saved["id"]).json()["item"]
            assert after["category"]=="摄影器材" and after["currency"]=="CHF" and after["notes"]=="新备注。",after
            # A name alone is still sufficient; the new category is available next time.
            page.locator(".record-topline .back").click()
            page.locator("[data-act=add]").first.click()
            expect(form.locator('[name=category] option[value="摄影器材"]')).to_have_count(1)
            form.locator("[name=name]").fill("另一件物品")
            form.locator("[name=category]").select_option(value="摄影器材")
            form.locator("[type=submit]").click()
            expect(page.get_by_role("heading",level=1,name="另一件物品")).to_be_visible()
            assert not errors,errors
            print(f"PASS · Item editor {width}×{height}: form geometry, keyboard category search/creation/reuse, {len(CURRENCIES)} currencies, validation and exact saving",flush=True)
        finally:
            ctx.close()
    check_editor_motion(browser,origin)

if __name__=="__main__":
    engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
    executable=os.environ.get("CHROMIUM_EXECUTABLE" if engine=="chromium" else "WEBKIT_EXECUTABLE")
    with isolated_server() as origin,sync_playwright() as pw:
        with getattr(pw,engine).launch(**({"executable_path":executable} if executable else {})) as browser:
            check(browser,origin)
