"""Measure real service-history reading lanes, long-record disclosure and controls."""

from __future__ import annotations

import os
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server, screenshot

PROFILES=((320,568,True),(390,844,True),(568,320,True),(820,1180,True),(1440,900,False))
TITLE="第 10 次维修和性能检查 · 镜头对焦偏移与自动曝光校准"
NOTES=("检修后逐项检查镜头及快门机构，保存测试报告。\n"
       "更换前后导轨并复测连续曝光。\n"
       "工单编号 D-621-04，复测全部项目合格。")*8
TYPES=("购入","保养","维修","售后","转手","其他","检查")


def seed(ctx,origin):
    def post(path,data):
        r=ctx.request.post(origin+path,data=data)
        assert r.ok,r.text()
        return r.json()
    post("/api/auth/register",{"name":"林禾","email":uuid4().hex+"@example.test",
        "password":"Private service history 327!"})
    item=post("/api/items",{"name":"Field 35 便携相机","brand":"拾光","model":"F35-S",
        "currency":"CNY","price":2999,"warranty_until":"2028-09-11"})["item"]
    path="/api/items/"+item["id"]
    for index in range(10):
        item=post(path+"/events",{"title":TITLE if index==9 else "第 "+str(index+1)+" 次使用检查",
            "date":f"2026-12-{index+1:02d}","kind":"维修" if index==9 else TYPES[index%len(TYPES)],
            "notes":NOTES if index==9 else "清理机身，检查按键和快门，记录结果。"})["item"]
    return item


def dimensions(row):
    return row.evaluate("""r=>{
      const box=e=>{const b=e.getBoundingClientRect();return {left:b.left,top:b.top,right:b.right,bottom:b.bottom,width:b.width,height:b.height}};
      const get=s=>box(r.querySelector(s)),b=box(r);
      return {row:b,marker:get('.event-mark'),date:get('.event-top'),
        text:get('.event-info'),title:get('strong'),action:get('.event-actions'),
        controls:[...r.querySelectorAll('.event-actions button,summary')].map(box),
        overflow:r.scrollWidth-r.clientWidth};
    }""")


def assert_geometry(row):
    m=dimensions(row)
    def separate(a,b):
        return min(a["right"],b["right"])-max(a["left"],b["left"])<=1 or min(a["bottom"],b["bottom"])-max(a["top"],b["top"])<=1
    for i,a in enumerate(("marker","date","text","action")):
        for b in ("marker","date","text","action")[i+1:]:
            assert separate(m[a],m[b]),m
    assert m["overflow"]<=1,m
    assert all(min(b["width"],b["height"])>=43.9 for b in m["controls"]),m
    if m["row"]["width"]<=520:
        assert abs(m["text"]["right"]-m["row"]["right"])<=1,m
        assert m["row"]["width"]-m["text"]["width"]<=37,m
        assert m["text"]["top"]>=m["action"]["bottom"]-1,m
    else:
        assert m["text"]["width"]>=m["row"]["width"]*.75,m
    return m


def assert_focus_visible(summary):
    summary.page.wait_for_function("""el=>{
        const b=el.getBoundingClientRect(),top=Math.max(0,
          document.querySelector('.top')?.getBoundingClientRect().bottom||0,
          document.querySelector('.record-nav')?.getBoundingClientRect().bottom||0);
        const hit=document.elementFromPoint(b.left+b.width/2,b.top+b.height/2);
        return document.activeElement===el&&b.top>=top-1&&b.bottom<=innerHeight+1&&(hit===el||el.contains(hit));
    }""",arg=summary.element_handle())


def event_editor_measure(form):
    return form.evaluate("""f=>{
      const rect=e=>{const r=e.getBoundingClientRect();return [r.left,r.top,r.width,r.height,r.right,r.bottom]};
      const get=s=>rect(f.querySelector(s)),body=f.querySelector('.dbody');
      return {frame:rect(f.closest('dialog')),head:get('.dhead'),footer:get('.dfoot'),
        body:rect(body),title:get('[name="title"]'),type:get('[name="kind"]'),date:get('[name="date"]'),
        notes:get('[name="notes"]'),save:get('[type="submit"]'),cancel:get('.dfoot [data-act=close]'),
        close:get('.dhead [data-act=close]'),scrollWidth:body.scrollWidth,clientWidth:body.clientWidth,
        viewport:[innerWidth,innerHeight]};
    }""")


def assert_editor_geometry(form,touch):
    m=event_editor_measure(form)
    assert m["scrollWidth"]<=m["clientWidth"]+1,m
    for key in ("title","type","date"):
        assert abs(m[key][3]-48)<=.15,m
    assert m["notes"][3]>=115.9 and m["date"][2]>=169.3,m
    for key in ("save","cancel","close"):
        assert min(m[key][2:4])>=43.9,m
    if touch:
        assert min(m["save"][3],m["cancel"][3])>=47.9,m
    if m["title"][2]<=360:
        for key in ("type","date"):
            assert abs(m[key][0]-m["title"][0])<=.5 and abs(m[key][2]-m["title"][2])<=.5,m
        assert m["type"][5]<=m["date"][1],m
    else:
        assert abs(m["date"][1]-m["type"][1])<=.5 and abs(m["date"][2]-m["type"][2])<=.5,m
    assert m["frame"][1]>=-1 and m["frame"][5]<=m["viewport"][1]+1,m
    assert m["save"][1]>=m["footer"][1] and m["save"][5]<=m["viewport"][1]+1,m
    return m


def assert_frame_stays(form,m):
    current=event_editor_measure(form)
    for key in ("frame","head","footer","save","cancel"):
        assert max(abs(a-b) for a,b in zip(m[key],current[key]))<=1,(key,m,current)


def assert_error_visible(form):
    error=form.locator("#form-error")
    expect(error).to_be_visible()
    measure=error.evaluate("""e=>{
      const r=e.getBoundingClientRect(),body=e.closest('.dbody').getBoundingClientRect();
      return {start:r.top,end:r.bottom,bodyStart:body.top,bodyEnd:body.bottom};
    }""")
    assert measure["start"]>=measure["bodyStart"]-1 and measure["end"]<=measure["bodyEnd"]+1,measure


def check_event_editor(page,ctx,origin,item,history,touch,w,h):
    form=page.locator('#modal-form[data-editor="event"]')
    expect(form).to_be_visible()
    expect(form.locator('[name="title"]')).to_have_value(TITLE)
    expect(form.locator('[name="title"]')).to_be_focused()
    expect(form.locator('[name="notes"]')).to_have_value(NOTES)
    m=assert_editor_geometry(form,touch)
    assert page.locator("#dialog").evaluate("e=>e.getAnimations().filter(a=>a.playState==='running').length===0")
    screenshot(page,f"history-{w}-editor.png")
    record=next(e for e in item["events"] if e["title"]==TITLE)
    path="/api/items/"+item["id"]
    def read():return ctx.request.get(origin+path).json()["item"]

    # Whitespace is rejected without losing any data or moving the action row.
    form.locator('[name="title"]').fill("   ")
    form.locator('[type="submit"]').click()
    expect(form.locator("#form-error")).to_contain_text("请填写记录名称")
    assert_error_visible(form);assert_frame_stays(form,m)
    expect(form.locator('[name="notes"]')).to_have_value(NOTES)
    assert len(read()["events"])==10

    # Cancel a draft, continue editing, then reconcile a genuinely concurrent write.
    preferred="经核对的维修记录"
    form.locator('[name="title"]').fill(preferred)
    form.locator('.dfoot [data-act="close"]').click()
    keep=form.locator('#discard-panel [data-act="keep"]')
    expect(keep).to_be_visible()
    assert keep.bounding_box()["height"]>=43.9
    keep.click()
    expect(form.locator("#discard-panel")).to_have_count(0)
    expect(form.locator('[name="title"]')).to_have_value(preferred)
    assert_frame_stays(form,m)
    latest=read()
    updated_notes=NOTES+"\n已补充原件核对说明。"
    remote=ctx.request.patch(origin+path+"/events/"+record["id"],
      headers={"If-Match":'"'+latest["updated_at"]+'"'},data={"title":"另一处已写入标题","notes":updated_notes})
    assert remote.ok,remote.text()
    form.locator('[type="submit"]').click()
    resolution=form.locator('[data-resolve="title"]')
    expect(resolution).to_be_visible()
    assert_error_visible(form);assert_frame_stays(form,m)
    expect(form.locator('[name="title"]')).to_have_value(preferred)
    assert resolution.bounding_box()["height"]>=47.9
    screenshot(page,f"history-{w}-editor-conflict.png")
    resolution.select_option("mine")
    form.locator('[type="submit"]').click()
    expect(form).to_be_hidden()
    saved=read()
    actual=next(e for e in saved["events"] if e["id"]==record["id"])
    assert len(saved["events"])==10 and actual["title"]==preferred and actual["notes"]==updated_notes,actual
    expect(history.get_by_role("searchbox",name="查找记录")).to_have_value("D-621-04")
    # The same responsive editor creates a new record with actual values.
    history.get_by_role("button",name="记一笔").click()
    expect(form.locator('[name="title"]')).to_be_focused()
    assert_editor_geometry(form,touch)
    form.locator('[name="title"]').fill("镜头保养记录")
    form.locator('[name="kind"]').select_option("保养")
    form.locator('[name="date"]').fill("2026-12-11")
    form.locator('[name="notes"]').fill("清洁后复测对焦。")
    if touch:form.locator('[type="submit"]').tap()
    else:form.locator('[type="submit"]').press("Enter")
    expect(form).to_be_hidden()
    saved=read()["events"]
    created=next(e for e in saved if e["title"]=="镜头保养记录")
    assert len(saved)==11 and created["date"]=="2026-12-11" and created["notes"]=="清洁后复测对焦。",created
    print(f"PASS · Event editor {w}×{h}: aligned 48px fields, type {m['type'][2]:.1f}px, date {m['date'][2]:.1f}px, save {m['save'][3]:.1f}px, stable error/conflict/draft and exact record saves",flush=True)


def check_history_layout(browser,origin):
    for w,h,touch in PROFILES:
        ctx=browser.new_context(viewport={"width":w,"height":h},has_touch=touch,
            is_mobile=touch,locale="zh-CN",reduced_motion="reduce")
        try:
            item=seed(ctx,origin);page=ctx.new_page();errors=[]
            page.on("pageerror",lambda error:errors.append(str(error)))
            page.goto(origin+"/app#item/"+item["id"])
            history=page.locator("#events")
            expect(history.locator(".event-row")).to_have_count(8)
            page.locator('.record-nav [data-id="events"]').click()
            newest=history.locator(".event-row").first
            expect(newest).to_contain_text(TITLE)
            measure=assert_geometry(newest)
            assert newest.locator("time").get_attribute("datetime")=="2026-12-10"
            assert newest.get_attribute("data-record-entry") in {event["id"] for event in item["events"]}
            # Each label has readable contrast, independently of its color.
            tones=history.locator(".event-row .badge").evaluate_all(r"""nodes=>{
              const luminance=rgb=>{
                const pixels=rgb.match(/[\d.]+/g).slice(0,3).map(Number).map(v=>{const x=v/255;return x<=.04045?x/12.92:((x+.055)/1.055)**2.4});
                return pixels[0]*.2126+pixels[1]*.7152+pixels[2]*.0722;
              };
              return nodes.map(n=>{const st=getComputedStyle(n),a=luminance(st.color),b=luminance(st.backgroundColor);
                return [n.textContent,(Math.max(a,b)+.05)/(Math.min(a,b)+.05)]});
            }""")
            assert {kind for kind,_ in tones}==set(TYPES),tones
            assert all(ratio>=4.5 for _,ratio in tones),tones
            screenshot(page,f"history-{w}-collapsed.png")
            description=newest.locator(".event-note-details")
            summary=description.locator("summary")
            summary.focus();summary.press("Enter")
            expect(description).to_have_js_property("open",True)
            note=description.locator(".event-note")
            expect(note).to_have_text(NOTES,use_inner_text=True)
            # Long, wrapped notes stay inside the reading lane.
            note_box=note.bounding_box()
            assert note_box and note_box["width"]>=measure["text"]["width"]-27,(w,note_box,measure)
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            screenshot(page,f"history-{w}-expanded.png")
            close=description.get_by_role("button",name="收起完整说明")
            assert close.bounding_box()["height"]>=43.9
            close.scroll_into_view_if_needed()
            if touch:close.tap()
            else:close.focus();close.press("Enter")
            expect(description).to_have_js_property("open",False)
            expect(summary).to_be_focused()
            assert_focus_visible(summary)
            # Search/edit/delete actions retain their exact record identity after layout changes.
            search=history.get_by_role("searchbox",name="查找记录")
            search.fill("D-621-04")
            expect(history.locator(".event-row")).to_have_count(1)
            edit=newest.get_by_role("button",name="编辑记录："+TITLE)
            edit.click()
            check_event_editor(page,ctx,origin,item,history,touch,w,h)
            assert not errors,errors
            print(f"PASS · History {w}×{h}: text lane {measure['text']['width']:.1f}px / {measure['row']['width']:.1f}px, full note {note_box['width']:.1f}px, color contrast ≥{min(ratio for _,ratio in tones):.2f}:1, controls and returned focus",flush=True)
        finally:ctx.close()
    check_history_motion(browser,origin)


def check_history_motion(browser,origin):
    ctx=browser.new_context(viewport={"width":390,"height":844},has_touch=True,is_mobile=True,
        locale="zh-CN",reduced_motion="no-preference")
    try:
        item=seed(ctx,origin);page=ctx.new_page()
        page.add_init_script("""(()=>{
          const animate=Element.prototype.animate;
          window.noteMotions=[];
          Element.prototype.animate=function(...args){
            const animation=animate.apply(this,args);
            if(this.matches('.event-note-body'))window.noteMotions.push({animation,element:this});
            return animation;
          };
        })()""")
        page.goto(origin+"/app#item/"+item["id"])
        newest=page.locator("#events .event-row").first
        disclosure=newest.locator("details")
        summary=disclosure.locator("summary")
        expect(summary).to_be_visible()
        summary.click()
        page.wait_for_function("()=>window.noteMotions.length===1")
        probe=page.evaluate("""()=>{
          const {animation:a,element:e}=window.noteMotions[0],timing=a.effect.getTiming();
          const button=e.querySelector('button'),sizes=[];
          a.pause();
          for(const f of [0,.15,.4,.7,1]){
            a.currentTime=f*timing.duration;
            const b=button.getBoundingClientRect();sizes.push([b.width,b.height]);
          }
          a.finish();
          return {duration:timing.duration,frames:a.effect.getKeyframes().map(f=>f.transform||''),sizes};
        }""")
        assert 0<probe["duration"]<=1600 and len(probe["frames"])>=2,probe
        assert not any("scale" in f for f in probe["frames"]),probe
        assert all(min(size)>=43.9 and max(abs(a-b) for a,b in zip(size,probe["sizes"][-1]))<=.1 for size in probe["sizes"]),probe
        summary.click()
        expect(disclosure).to_have_js_property("open",False)
        # Interrupt a newly started animation while it is visibly running.
        summary.click()
        expect(disclosure).to_have_js_property("open",True)
        page.wait_for_function("()=>window.noteMotions.length===2")
        page.evaluate("window.noteMotions[1].animation.pause()")
        summary.click()
        expect(disclosure).to_have_js_property("open",False)
        page.wait_for_function("()=>window.noteMotions[1].animation.playState==='idle'")
        # Programmatic restoration of an open disclosure must not replay arrival.
        disclosure.evaluate("e=>e.open=true")
        expect(disclosure).to_have_js_property("open",True)
        page.wait_for_function("""()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true))))""")
        assert page.evaluate("window.noteMotions.length")==2
        disclosure.evaluate("e=>e.open=false")
        page.emulate_media(reduced_motion="reduce")
        summary.click()
        expect(disclosure).to_have_js_property("open",True)
        expect(disclosure.locator(".event-note")).to_have_text(NOTES,use_inner_text=True)
        assert page.evaluate("window.noteMotions.length")==2
        print("PASS · History disclosure: measured native Motion frames and full controls; interruption, restored state and reduced motion",flush=True)
        page.emulate_media(reduced_motion="no-preference")
        newest.get_by_role("button",name="编辑记录："+TITLE).click()
        form=page.locator('#modal-form[data-editor="event"]')
        expect(form).to_be_visible()
        frames=form.evaluate("""f=>{
          const d=f.closest('dialog'),a=d.getAnimations().find(a=>a.effect instanceof KeyframeEffect);
          if(!a)return null;
          const timing=a.effect.getTiming(),button=f.querySelector('[type=submit]'),sizes=[];
          a.pause();
          for(const t of [0,.15,.5,1]){
            a.currentTime=t*timing.duration;
            const b=button.getBoundingClientRect();sizes.push([b.width,b.height]);
          }
          a.finish();
          return {duration:timing.duration,keyframes:a.effect.getKeyframes().map(x=>x.transform||''),sizes};
        }""")
        assert frames and 0<frames["duration"]<=600,frames
        assert not any("scale" in f for f in frames["keyframes"]),frames
        assert all(min(size)>=43.9 and max(abs(a-b) for a,b in zip(size,frames["sizes"][-1]))<=.1 for size in frames["sizes"]),frames
        page.emulate_media(reduced_motion="reduce")
        assert form.evaluate("f=>f.closest('dialog').getAnimations().filter(a=>a.playState==='running').length===0")
        expect(form.locator('[name="title"]')).to_have_value(TITLE)
        print("PASS · Event editor arrival: actual animation does not shrink controls; reduced motion retains values",flush=True)
    finally:ctx.close()


if __name__=="__main__":
    engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
    executable=os.environ.get("CHROMIUM_EXECUTABLE" if engine=="chromium" else "WEBKIT_EXECUTABLE")
    with isolated_server() as origin,sync_playwright() as pw:
        with getattr(pw,engine).launch(**({"executable_path":executable} if executable else {})) as browser:
            check_history_layout(browser,origin)
