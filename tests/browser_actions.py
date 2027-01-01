"""Private follow-ups: real dates, exact record links and explicit completion."""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo
import os
import sqlite3
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright, expect
from browser_workspace import isolated_server
from browser_material_lookup import register, request
from browser_locale_workspace import select_preference
from browser_locale_service import check_local_text, set_text_scale
from browser_long_viewers import reachable, press_share_choice
from browser_relationships import PDF_A, PDF_B

SIZES=((320,568),(390,844),(568,320),(820,1180),(1440,940))
TODAY=datetime.now(ZoneInfo("UTC")).date()
day=lambda n:(TODAY+timedelta(days=n)).isoformat()
INCLUDE="?include=relationships,actions"
FORM="#modal-form[data-editor=action]"

def item_path(iid):return "/api/items/"+iid
def read(ctx,origin,iid):return request(ctx,origin,"GET",item_path(iid)+INCLUDE)["item"]
def write(ctx,origin,iid,endpoint,method,data=None,receipt=True):
    item=read(ctx,origin,iid)
    headers={"If-Match":'"'+item["updated_at"]+'"'}
    if receipt:headers["Idempotency-Key"]=uuid4().hex
    return request(ctx,origin,method,item_path(iid)+endpoint+INCLUDE,headers=headers,**({"data":data} if data is not None else {}))
def add_action(ctx,origin,iid,title,due,source=None):
    reply=write(ctx,origin,iid,"/actions","POST",{"title":title,"due_on":due,"source_event_id":source})
    return reply["action_id"]
def get_action(ctx,origin,iid,aid):
    return next(row for row in read(ctx,origin,iid)["actions"] if row["id"]==aid)

def seed(browser,origin,language):
    tr=lambda zh,en:en if language=="en" else zh
    with browser.new_context(timezone_id="UTC") as ctx:
        identity=register(ctx,origin,tr("家庭物品","Household records"))
        camera=request(ctx,origin,"POST","/api/items",data={"name":tr("Field X35 便携相机","Field X35 camera"),"brand":"Field","model":"X35","category":tr("数码电子","Electronics"),"purchased_on":day(-90),"return_until":day(18),"warranty_until":day(80)})["item"]
        vacuum=request(ctx,origin,"POST","/api/items",data={"name":tr("Field V20 无线吸尘器","Field V20 cordless vacuum"),"category":tr("家电","Home appliances")})["item"]
        iid=camera["id"]
        originals=[];bytes_by={}
        for payload in (PDF_A,PDF_B):
            before={f["id"] for f in read(ctx,origin,iid)["attachments"]}
            item=request(ctx,origin,"POST",item_path(iid)+"/attachments"+INCLUDE,multipart={"file":{"name":"Invoice RC-8124.pdf","mimeType":"application/pdf","buffer":payload}})["item"]
            aid=next(f["id"] for f in item["attachments"] if f["id"] not in before); originals.append(aid);bytes_by[aid]=payload
        events=[]
        for title,kind,when in ((tr("更换对焦马达","Replace autofocus motor"),"维修",day(-7)),(tr("完成清洁检查","Completed cleaning inspection"),"保养",day(-2))):
            before={e["id"] for e in read(ctx,origin,iid)["events"]}
            response=write(ctx,origin,iid,"/events","POST",{"title":title,"kind":kind,"date":when,"notes":"","attachment_ids":[originals[len(events)]]})
            events.append(next(e["id"] for e in response["item"]["events"] if e["id"] not in before))
        label=tr("复查对焦","Check autofocus")
        first=add_action(ctx,origin,iid,label,day(0),events[0])
        second=add_action(ctx,origin,iid,label,day(4),events[1])
        overdue=add_action(ctx,origin,vacuum["id"],tr("复查滤芯吸力","Check filter performance"),day(-2))
        return ctx.storage_state(),{"identity":identity,"camera":camera,"vacuum":vacuum,"events":events,"first":first,"second":second,"overdue":overdue,"originals":originals,"bytes":bytes_by}

def context(browser,state,lang,w,h,scale=100):
    return browser.new_context(storage_state=state,viewport={"width":w,"height":h},locale=lang,timezone_id="UTC",has_touch=w<1000,is_mobile=w<1000,
                               reduced_motion="reduce" if scale==200 else "no-preference",accept_downloads=True)
def setup(page,origin,language,scale,fragment="#items"):
    page.goto(origin+"/app?lang="+language+fragment)
    if fragment=="#items":expect(page.locator(".intro h1")).to_be_visible()
    else:expect(page.locator(".detail-hero h1")).to_be_visible()
    if page.locator("html").get_attribute("lang")!=language:select_preference(page,"data-locale-select",language)
    set_text_scale(page,scale)
    if scale==200:page.evaluate("document.documentElement.style.setProperty('--font','DejaVu Sans, Noto Sans CJK SC, sans-serif')")
    page.evaluate("document.fonts.ready")
def click(page,node,touch,minimum=None):
    expect(node).to_be_visible()
    if minimum is not None:reachable(page,node,minimum)
    if touch:node.tap()
    else:node.click()
def choose(page,label,touch):
    if touch:press_share_choice(page,label)
    else:label.click()
def geometry(page,selectors,scope):
    check_local_text(page,selectors)
    if page.locator("#dialog").is_visible():
        sizes=page.locator("#dialog").evaluate("e=>({w:e.clientWidth,s:e.scrollWidth})")
        assert sizes["s"]<=sizes["w"]+1,(scope,sizes)
def field_text(page,form,scale):
    boxes=form.evaluate("""f=>[...f.querySelectorAll('.field input,.field select,.field textarea')].filter(e=>e.getClientRects().length&&!e.closest('[hidden]')).map(e=>{
      const r=e.getBoundingClientRect();return {name:e.name,type:e.type,font:parseFloat(getComputedStyle(e).fontSize),width:r.width,height:r.height,client:e.clientWidth,scroll:e.scrollWidth};
    })""")
    assert boxes and all(b["font"]>=16*scale/100-.1 and b["width"]>=44 and b["height"]>=48 for b in boxes),boxes
    assert all(b["scroll"]<=b["client"]+1 for b in boxes if b["type"]=="date"),boxes
def targets(page,selectors,minimum):
    for node in page.locator(selectors).all():
        if node.is_visible() and node.is_enabled():reachable(page,node,minimum)
def summary_arrow(page,minimum):
    control=page.locator("[data-action-overview]")
    reachable(page,control,minimum)
    state=control.evaluate("""e=>{
      const box=e.getBoundingClientRect(),arrow=e.querySelector('.fa-summary-arrow').getBoundingClientRect(),text=[];
      for(const node of e.querySelectorAll('.fa-summary-name,.fa-summary-counts strong,.fa-summary-counts span')){
        const range=document.createRange();range.selectNodeContents(node);
        text.push({name:node.textContent,ranges:[...range.getClientRects()].map(r=>r.toJSON())});
      }
      const hit=document.elementFromPoint(box.x+box.width/2,box.y+box.height/2);
      return {box:box.toJSON(),arrow:arrow.toJSON(),text,centerHit:hit===e||e.contains(hit)};
    }""")
    b,a=state["box"],state["arrow"]
    assert b["width"]>=minimum-.1 and b["height"]>=minimum-.1 and state["centerHit"],state
    assert abs((a["top"]+a["bottom"]-b["top"]-b["bottom"])/2)<=1,state
    assert a["left"]>=b["left"]+4 and a["right"]<=b["right"]-4 and len(state["text"])==4,state
    for item in state["text"]:
        assert item["name"] and item["ranges"],state
        for r in item["ranges"]:
            if r["width"]>.1:
                assert r["left"]>=b["left"]-1 and r["right"]<=a["left"]-3 and r["top"]>=b["top"]-1 and r["bottom"]<=b["bottom"]+1,state

def action_row(page,aid):return page.locator(f'[data-action-entry="{aid}"]')
def show_action(page,aid,touch):
    row=action_row(page,aid)
    ended=row.locator("xpath=ancestor::details[@data-action-ended]")
    if ended.count() and ended.get_attribute("open") is None:click(page,ended.locator("> summary"),touch)
    if row.get_attribute("open") is None:click(page,row.locator("> summary"),touch)
    expect(row).to_have_attribute("open","")
    return row
def save(page,form,touch):
    click(page,form.locator(".dfoot button[type=submit]"),touch,48)
    expect(page.locator("#dialog")).to_be_hidden()
    expect(page.locator(FORM)).to_have_count(0)
def cancel(page,form,touch):
    click(page,form.locator(".dfoot [data-act=close]"),touch,44)
    discard=page.locator("#discard-panel [data-act=discard]")
    if discard.is_visible():click(page,discard,touch,44)
    expect(page.locator("#dialog")).to_be_hidden()
def shot(page,name):
    directory=os.environ.get("FOLIORILL_TEST_ARTIFACTS")
    if directory:
        root=Path(directory);root.mkdir(parents=True,exist_ok=True)
        page.screenshot(path=root/(name+".png"),animations="disabled")

def run_state(browser,origin,state,fixture,lang,w,h,scale):
    touch=w<1000;minimum=48 if touch else 44;key=f"{lang}-{w}x{h}-{scale}";iid=fixture["camera"]["id"]
    print("STATE",key,flush=True)
    with context(browser,state,lang,w,h,scale) as ctx:
        page=ctx.new_page();errors=[];page.on("pageerror",lambda error:errors.append(str(error)))
        setup(page,origin,lang,scale)
        expect(page.locator("[data-action-overview]")).to_be_visible()
        assert page.locator(".summary .metric").count()==3
        geometry(page,"[data-action-overview],.fa-summary-name,.fa-summary-counts,.fa-summary-counts strong,.fa-summary-counts span","summary")
        summary_arrow(page,minimum)
        click(page,page.locator("[data-action-overview]"),touch,minimum)
        expect(page.locator("#action-results")).to_be_visible()
        for name,expected in (("overdue",fixture["overdue"]),("today",fixture["first"]),("upcoming",fixture["second"])):
            click(page,page.locator(f'[data-action-window="{name}"]'),touch,minimum)
            expect(page.locator("[data-action-list-row]")).to_have_count(1)
            expect(page.locator(f'[data-action-list-row="{expected}"]')).to_be_visible()
        click(page,page.locator('[data-action-window="all"]'),touch,minimum)
        expect(page.locator("[data-action-list-row]")).to_have_count(3)
        geometry(page,".fa-tab,.fa-window,.fa-list-heading h2,.fa-list-main strong,.fa-list-main small,.fa-state","dates")
        targets(page,".fa-tab,.fa-window,.fa-list-row",minimum)
        if w in (390,820,1440) and scale==100:shot(page,key+"-dates")
        row=page.locator(f'[data-action-list-row="{fixture["second"]}"]')
        click(page,row,touch,minimum)
        expect(page.locator(".detail-hero h1")).to_have_text(fixture["camera"]["name"])
        target=action_row(page,fixture["second"]);expect(target.locator("> summary")).to_be_focused()
        expect(target).to_have_attribute("open","")
        geometry(page,"#record-dates .fa-record>summary,#record-dates .fa-state,#record-dates .fa-source,#record-dates .fa-btn,#record-dates .fa-record-copy strong","detail")
        targets(page,"#record-dates .fa-record>summary,#record-dates .fa-source,#record-dates .fa-btn",minimum)
        click(page,target.locator('[data-action-source-role="source"]'),touch,minimum)
        expect(page.locator(f'#events [data-record-entry="{fixture["events"][1]}"]')).to_be_focused()
        click(page,page.locator("[data-rel-return]"),touch,minimum)
        expect(target.locator('[data-action-source-role="source"]')).to_be_focused()
        click(page,page.locator(".record-topline .back"),touch,44)
        expect(page.locator(f'[data-action-list-row="{fixture["second"]}"]')).to_be_focused()
        # Explicit plan from a saved source. The plan creates no fake history.
        click(page,page.locator(f'[data-action-list-row="{fixture["first"]}"]'),touch,minimum)
        source=page.locator(f'#events [data-record-entry="{fixture["events"][0]}"] [data-act=action-plan-source]')
        click(page,source,touch,minimum)
        form=page.locator(FORM);expect(form).to_be_visible()
        expect(form.locator('[name="source_event_id"]')).to_have_value(fixture["events"][0])
        expect(form.locator('[data-action-source-summary]')).to_contain_text(next(e["title"] for e in read(ctx,origin,iid)["events"] if e["id"]==fixture["events"][0]))
        title=("检修后复查"+"长标题"*50)[:160] if lang=="zh-CN" else "FollowUpAfterRepair"+("RepeatedInspection"*10)
        title=title[:160];before=read(ctx,origin,iid)
        form.locator("[name=title]").fill(title);form.locator("[name=due_on]").fill(day(9))
        geometry(page,FORM+" h2,"+FORM+" .field>span,"+FORM+" .fa-context,"+FORM+" .fa-form-source>summary,"+FORM+" .dfoot .btn","plan")
        targets(page,FORM+" .field input,"+FORM+" .fa-form-source>summary,"+FORM+" .dhead button,"+FORM+" .dfoot .btn",44)
        field_text(page,form,scale)
        if w in (320,390,568) and scale==200:
            form.locator("[name=due_on]").scroll_into_view_if_needed();shot(page,key+"-date-edit")
        save(page,form,touch)
        actual=read(ctx,origin,iid);created=next(a for a in actual["actions"] if a["id"] not in {a["id"] for a in before["actions"]})
        assert created["title"]==title and created["source_event_id"]==fixture["events"][0] and len(actual["events"])==len(before["events"])
        new=show_action(page,created["id"],touch)
        geometry(page,"#record-dates .fa-record>summary,#record-dates .fa-record-copy strong,#record-dates .fa-source,#record-dates .fa-btn","long action")
        click(page,new.locator("[data-act=action-edit]"),touch,minimum)
        expect(form.locator("[name=title]")).to_have_value(title)
        form.locator("[name=due_on]").fill(day(11));save(page,form,touch)
        assert get_action(ctx,origin,iid,created["id"])["due_on"]==day(11)
        # Completion without a history entry is the explicit default.
        new=show_action(page,created["id"],touch)
        click(page,new.locator("[data-act=action-complete]"),touch,minimum)
        expect(form.locator('[name=result_mode][value=only]')).to_be_checked()
        geometry(page,FORM+" h2,"+FORM+" .fa-radio,"+FORM+" .field>span,"+FORM+" .fa-context,"+FORM+" .dfoot .btn","complete")
        targets(page,FORM+" .dfoot .btn,"+FORM+" .dhead button",44)
        field_text(page,form,scale)
        save(page,form,touch)
        actual=read(ctx,origin,iid);closed=next(a for a in actual["actions"] if a["id"]==created["id"])
        assert closed["status"]=="completed" and closed["completion_event_id"] is None and len(actual["events"])==len(before["events"])
        new=show_action(page,created["id"],touch)
        click(page,new.locator("[data-act=action-reopen]"),touch,minimum);save(page,form,touch)
        assert get_action(ctx,origin,iid,created["id"])["status"]=="open"
        new=show_action(page,created["id"],touch)
        click(page,new.locator("[data-act=action-cancel]"),touch,minimum);save(page,form,touch)
        assert get_action(ctx,origin,iid,created["id"])["status"]=="cancelled"
        new=show_action(page,created["id"],touch)
        click(page,new.locator("[data-act=action-remove]"),touch,minimum);save(page,form,touch)
        actual=read(ctx,origin,iid)
        assert created["id"] not in {a["id"] for a in actual["actions"]} and actual["events"]==before["events"]
        assert not errors,(key,errors)
        print("PASS",key,"summary, dates, exact location, source, long action, save/edit/complete/reopen/cancel/delete",flush=True)

def choose_result(page,form,mode,touch):
    choice=form.locator(f'[name=result_mode][value="{mode}"]').locator("xpath=..")
    choose(page,choice,touch)
    expect(form.locator(f'[name=result_mode][value="{mode}"]')).to_be_checked()
def open_completion(page,aid,touch=True):
    row=show_action(page,aid,touch);click(page,row.locator("[data-act=action-complete]"),touch,48 if touch else 44)
    form=page.locator(FORM);expect(form).to_be_visible();return form

def actual_results(browser,origin,state,fixture,lang):
    iid=fixture["camera"]["id"];fids=fixture["originals"];source=fixture["events"][0];result=fixture["events"][1]
    with context(browser,state,lang,320,568,200) as ctx:
        page=ctx.new_page();errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
        first=add_action(ctx,origin,iid,"Explicit existing result",day(2),source)
        second=add_action(ctx,origin,iid,"Explicit new outcome",day(5),source)
        setup(page,origin,lang,200,"#item/"+iid)
        original=read(ctx,origin,iid)
        form=open_completion(page,first);choose_result(page,form,"existing",True)
        picker=form.locator('[data-action-record-choice="completion"]')
        search=picker.locator("input[type=search]")
        selected=next(e["title"] for e in original["events"] if e["id"]==result)
        if search.count():
            search.fill(selected);search.press("Enter")
            expect(form).to_be_visible()
        choose(page,picker.locator(f'input[type=radio][value="{result}"]').locator("xpath=.."),True)
        expect(form.locator('[name=completion_event_id]')).to_have_value(result)
        geometry(page,FORM+" .fa-radio,"+FORM+" .fa-radio strong,"+FORM+" .fa-context,"+FORM+" .dfoot .btn","existing completion")
        save(page,form,True)
        now=read(ctx,origin,iid);assert len(now["events"])==len(original["events"])
        assert get_action(ctx,origin,iid,first)["completion_event_id"]==result
        form=open_completion(page,second);choose_result(page,form,"new",True)
        title="Actual test result after focusing";form.locator('[name=result_title]').fill(title);form.locator('[name=result_notes]').fill("Ten focus cycles completed without interruption.")
        click(page,form.locator("#relation-picker > summary"),True,44)
        box=form.locator(f'input[name=attachment_ids][value="{fids[1]}"]');choose(page,box.locator("xpath=.."),True)
        expect(box).to_be_checked()
        with page.expect_download() as got:
            click(page,form.locator(f'[data-rel-check="{fids[1]}"]'),True,44)
        assert Path(got.value.path()).read_bytes()==fixture["bytes"][fids[1]]
        geometry(page,FORM+" .fa-radio,"+FORM+" .fa-context,"+FORM+" .field>span,"+FORM+" .dfoot .btn,"+FORM+" .rel-choice","new completion")
        field_text(page,form,200)
        save(page,form,True)
        now=read(ctx,origin,iid);created=next(e for e in now["events"] if e["title"]==title)
        assert len(now["events"])==len(original["events"])+1 and created["attachment_ids"]==[fids[1]] and created["date"]==day(0)
        assert get_action(ctx,origin,iid,second)["completion_event_id"]==created["id"]
        row=show_action(page,second,True);click(page,row.locator('[data-action-source-role="result"]'),True,48)
        expect(page.locator(f'#events [data-record-entry="{created["id"]}"]')).to_be_focused()
        click(page,page.locator("[data-rel-return]"),True,44)
        expect(row.locator('[data-action-source-role="result"]')).to_be_focused()
        assert not errors,errors
        print("PASS",lang,"existing result and atomic new history with exact same-name PDF bytes",flush=True)
        # Remove the plans without removing the completed history.
        for aid in (first,second):write(ctx,origin,iid,"/actions/"+aid,"DELETE",receipt=False)
        assert any(e["id"]==created["id"] for e in read(ctx,origin,iid)["events"])

def conflict_and_receipt(browser,origin,state,fixture,lang):
    iid=fixture["camera"]["id"]
    with context(browser,state,lang,390,844,100) as ctx,browser.new_context(storage_state=state) as peer:
        page=ctx.new_page();setup(page,origin,lang,100,"#item/"+iid)
        fresh=write(ctx,origin,iid,"/events","POST",{"title":"Temporary source for review","kind":"保养","date":day(-1),"notes":"","attachment_ids":[]})["item"]
        source=next(e["id"] for e in fresh["events"] if e["title"]=="Temporary source for review")
        page.reload();expect(page.locator(".detail-hero")).to_be_visible()
        trigger=page.locator(f'#events [data-act=action-plan-source][data-id="{source}"]')
        click(page,trigger,True,48);form=page.locator(FORM)
        form.locator("[name=title]").fill("Review after source removal");form.locator("[name=due_on]").fill(day(6))
        write(peer,origin,iid,"/events/"+source,"DELETE",receipt=False)
        # The write is definitely rejected. Simulate only the following read failing.
        url=origin+item_path(iid)+INCLUDE;attempts=[]
        def fail_read(route):
            if route.request.method=="GET" and not attempts:attempts.append(1);route.abort("failed")
            else:route.continue_()
        page.route(url,fail_read)
        click(page,form.locator("[type=submit]"),True,48)
        expect(form.locator("#form-error")).to_be_visible()
        expect(form.locator("[name=title]")).to_be_enabled()
        assert attempts and form.get_attribute("data-create-unconfirmed") is None
        page.unroute(url,fail_read)
        click(page,form.locator("[type=submit]"),True,48)
        expect(form.locator("[data-action-review]")).to_be_visible()
        expect(form.locator("[name=title]")).to_have_value("Review after source removal")
        assert form.get_attribute("data-create-unconfirmed") is None
        click(page,form.locator(".fa-form-source > summary"),True,44)
        click(page,form.locator("[data-action-clear-source]"),True,44)
        expect(form.locator("[data-action-source-summary]")).not_to_contain_text("Temporary source")
        save(page,form,True)
        row=next(a for a in read(ctx,origin,iid)["actions"] if a["title"]=="Review after source removal")
        assert row["source_event_id"] is None
        # Let the real completion succeed, drop its response, then change the
        # item in another session before confirming the original request.
        form=open_completion(page,row["id"]);choose_result(page,form,"new",True)
        form.locator("[name=result_title]").fill("Real result with lost confirmation")
        form.locator("[name=result_notes]").fill("The actual inspection was completed.")
        endpoint=origin+item_path(iid)+"/actions/"+row["id"]+"/complete"+INCLUDE;receipts=[]
        def lose_first(route):
            if route.request.method!="POST":route.continue_();return
            receipts.append((route.request.headers.get("idempotency-key"),route.request.headers.get("if-match"),route.request.post_data))
            if len(receipts)==1:
                answer=route.fetch();assert answer.ok,answer.text();route.abort("failed")
            else:route.continue_()
        page.route(endpoint,lose_first)
        click(page,form.locator("[type=submit]"),True,48)
        expect(form.locator("[name=result_title]")).to_be_disabled()
        expect(form.locator("[type=submit]")).to_be_enabled()
        assert form.get_attribute("data-create-unconfirmed")
        actual=get_action(ctx,origin,iid,row["id"]);assert actual["status"]=="completed" and actual["completion_event_id"]
        result=actual["completion_event_id"]
        write(peer,origin,iid,"/actions/"+row["id"]+"/reopen","POST",{})
        save(page,form,True)
        assert len(receipts)==2 and receipts[0]==receipts[1] and receipts[0][0]
        assert get_action(ctx,origin,iid,row["id"])["status"]=="open"
        assert len([e for e in read(ctx,origin,iid)["events"] if e["id"]==result])==1
        expect(page.locator("#toast")).to_contain_text("后来已有变化" if lang=="zh-CN" else "has since changed")
        print("PASS",lang,"known 412/read failure editable, explicit removal, real lost response same key/body/revision and later reopened state",flush=True)
        write(ctx,origin,iid,"/actions/"+row["id"],"DELETE",receipt=False)

def capacity(browser,origin,state,lang):
    with browser.new_context(storage_state=state,timezone_id="UTC") as ctx:
        item=request(ctx,origin,"POST","/api/items",data={"name":"Archived camera collection"})["item"];iid=item["id"];revision=item["updated_at"]
        target=None
        for n in range(500):
            reply=request(ctx,origin,"POST",item_path(iid)+"/events",headers={"Idempotency-Key":uuid4().hex,"If-Match":'"'+revision+'"',"X-Foliorill-Response":"receipt"},
                data={"title":"Precision alignment reference 001" if not n else "Routine calibration","kind":"保养","date":"1900-01-01" if not n else day(-10),"notes":""})
            revision=reply["updated_at"]
        item=read(ctx,origin,iid);target=next(e["id"] for e in item["events"] if e["title"]=="Precision alignment reference 001")
        for n in range(500):
            # Identity-mode creation is the documented exactly-preserving
            # portable archive path; real API, not direct database injection.
            data={"title":"Precision alignment follow-up" if n==499 else "复"*160 if n==1 else "Routine calibration follow-up",
                  "due_on":"9998-12-31" if n==499 else "1900-01-01" if n==1 else day(n%10),
                  "source_event_id":target if n==499 else None,"status":"open","completion_event_id":None,"completed_on":None,"cancelled_on":None}
            reply=request(ctx,origin,"POST",item_path(iid)+"/actions",headers={"Idempotency-Key":uuid4().hex,"If-Match":'"'+revision+'"',"X-Foliorill-Response":"identity"},data=data)
            revision=reply["updated_at"]
        item=read(ctx,origin,iid);assert len(item["events"])==len(item["actions"])==500
        aid=next(a["id"] for a in item["actions"] if a["title"]=="Precision alignment follow-up")
        stored=ctx.storage_state()
    with context(browser,stored,lang,320,568,200) as ctx:
        page=ctx.new_page();setup(page,origin,lang,200)
        click(page,page.locator("[data-action-overview]"),True,48)
        expect(page.locator("[data-action-list-row]")).to_have_count(50)
        click(page,page.locator('[data-action-page="50"]'),True,48)
        expect(page.locator("[data-action-list-row]")).to_have_count(50)
        geometry(page,".fa-list-main strong,.fa-list-main small,.fa-state,.fa-browse-pages button","bounded listing")
        page.goto(origin+"/app#item/"+iid);expect(page.locator(".detail-hero")).to_be_visible()
        search=page.locator("#action-detail-search");expect(search).to_be_visible()
        expect(page.locator("[data-action-detail-open] .fa-record")).to_have_count(6)
        first=page.locator('[data-action-detail-open] [data-action-entry]').first
        first_id=first.get_attribute("data-action-entry");click(page,first.locator("> summary"),True,48)
        expect(first).to_have_attribute("open","")
        click(page,page.locator('[data-action-detail-open] [data-action-detail-page="1"]'),True,48)
        expect(page.locator('[data-action-detail-open] [data-action-detail-page="0"]')).to_be_visible()
        click(page,page.locator('[data-action-detail-open] [data-action-detail-page="0"]'),True,48)
        expect(action_row(page,first_id)).to_have_attribute("open","")
        search.fill("Precision alignment follow-up");expect(page.locator(".fa-record[data-action-entry]")).to_have_count(1)
        row=show_action(page,aid,True);click(page,row.locator('[data-action-source-role="source"]'),True,48)
        expect(page.locator(f'#events [data-record-entry="{target}"]')).to_be_focused()
        click(page,page.locator("[data-rel-return]"),True,44)
        expect(row.locator('[data-action-source-role="source"]')).to_be_focused()
        form=open_completion(page,aid);choose_result(page,form,"existing",True)
        picker=form.locator('[data-action-record-choice="completion"]')
        picker.locator("input[type=search]").fill("Precision alignment reference 001")
        expect(picker.locator("input[type=radio]")).to_have_count(1)
        choose(page,picker.locator("input[type=radio]").locator("xpath=.."),True)
        expect(form.locator('[name=completion_event_id]')).to_have_value(target)
        save(page,form,True)
        actual=get_action(ctx,origin,iid,aid)
        assert actual["completion_event_id"]==target and actual["source_event_id"]==target and actual["status"]=="completed"
        assert len(read(ctx,origin,iid)["events"])==500
        print("PASS",lang,"500 actual actions/history, bounded 50 account rows, exact old history 1900 and planned 9998",flush=True)


def scope_geometry(page):
    # Read the initially visible scope row without any locator scrolling.
    return page.locator(".scope-row").evaluate("""row=>{
      const scope=row.querySelector('.inventory-scope'), views=row.querySelector('.view-picker');
      const controls=[...row.querySelectorAll('.inventory-scope button,.view-picker button')];
      const boxes=controls.map(e=>{
        const b=e.getBoundingClientRect(),x=b.left+b.width/2,y=b.top+b.height/2;
        const dx=Math.min(10,b.width/4),dy=Math.min(10,b.height/4);
        const hit=(x,y)=>{const n=document.elementFromPoint(x,y);return n===e||e.contains(n)};
        return {action:e.dataset.act,label:e.textContent.trim(),box:b.toJSON(),
          hit:[[x,y],[x-dx,y],[x+dx,y],[x,y-dy],[x,y+dy]].every(([a,b])=>hit(a,b))};
      });
      return {scope:scope.getBoundingClientRect().toJSON(),views:views.getBoundingClientRect().toJSON(),
        row:row.getBoundingClientRect().toJSON(),width:document.documentElement.clientWidth,
        height:innerHeight,scroll:scrollY,boxes};
    }""")


def compatibility(browser,origin,lang,font=None):
    with browser.new_context(timezone_id="UTC") as ctx:
        register(ctx,origin,"No follow-up household")
        item=request(ctx,origin,"POST","/api/items",data={"name":"Field V20 vacuum","return_until":day(18),"warranty_until":day(80)})["item"]
        stored=ctx.storage_state()
    positions=[];scope_boxes=[]
    for old in (True,False):
        with context(browser,stored,lang,390,844,100) as ctx:
            page=ctx.new_page();seen=[]
            def old_cap(route):
                response=route.fetch();value=response.json();value["capabilities"].pop("item_actions",None);value["capabilities"].pop("restore_action_identities",None)
                route.fulfill(response=response,json=value)
            if old:page.route(origin+"/api/items",old_cap)
            page.on("request",lambda req:seen.append(req.url))
            setup(page,origin,lang,100)
            if font is not None:
                # Verify a real installed face, rather than accepting the name of
                # a missing font and silently measuring the generic fallback.
                actual=page.evaluate("""font=>{
                  const c=document.createElement('canvas').getContext('2d');
                  const sample='Active 1 Archived 0 Cards List Dates MWmw 123456789';
                  const width=family=>{c.font='16px '+family;return c.measureText(sample).width};
                  const named=width('"'+font+'", monospace'), fallback=width('monospace');
                  return {named,fallback,available:Math.abs(named-fallback)>.2&&document.fonts.check('16px "'+font+'"')};
                }""",font)
                assert actual["available"],(font,actual)
                page.evaluate("font=>document.documentElement.style.setProperty('--font',font+', sans-serif')",font)
                page.evaluate("document.fonts.ready")
                page.evaluate("()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
                assert font in page.locator(".scope-row button").first.evaluate("e=>getComputedStyle(e).fontFamily")
            expect(page.locator("[data-action-overview]")).to_have_count(0)
            pos=page.locator(".item-card").first.evaluate("e=>e.getBoundingClientRect().y+scrollY")
            positions.append(pos)
            if font is not None:
                scope_boxes.append(scope_geometry(page))
                check_local_text(page,".scope-row .inventory-scope button,.scope-row .view-picker button")
                assert page.evaluate("scrollY")==scope_boxes[-1]["scroll"]
            baseline=page.locator(".priority").inner_text()
            click(page,page.locator('[data-act=toggle-view]'),True)
            expect(page.locator(".deadline-row")).to_have_count(2)
            if old:
                assert not any("/next-actions?" in url for url in seen)
                expect(page.locator(".fa-views")).to_have_count(0)
            else:
                expect(page.locator(".fa-views")).to_be_visible()
            click(page,page.locator(".deadline-row").first,True)
            expect(page.locator(".detail-hero")).to_be_visible()
            if old:expect(page.locator("[data-act=action-plan]")).to_have_count(0)
            else:expect(page.locator("[data-act=action-plan]")).to_be_visible()
    assert abs(positions[0]-positions[1])<=1 and max(positions)<620,positions
    if font is not None:
        assert len(scope_boxes)==2,scope_boxes
        for state in scope_boxes:
            a,b,r=state["scope"],state["views"],state["row"]
            assert abs((a["top"]+a["bottom"]-b["top"]-b["bottom"])/2)<=1,state
            assert r["left"]-1<=a["left"] and a["right"]<=b["left"]+1 and b["right"]<=r["right"]+1,state
            assert {x["action"] for x in state["boxes"]}=={"scope-active","scope-archived","view-cards","view-list","toggle-view"},state
            assert len(state["boxes"])==5,state
            for control in state["boxes"]:
                box=control["box"]
                assert control["label"] and control["hit"],state
                assert box["width"]>=43.9 and box["height"]>=43.9,state
                assert box["left"]>=0 and box["right"]<=state["width"]+1 and box["top"]>=0 and box["bottom"]<=state["height"]+1,state
    if font is None:
        print("PASS",lang,"old capability no requests, empty new summary unchanged first card",positions,flush=True)
    else:
        print("PASS",lang,font,"old capability no requests, empty new summary unchanged first card",positions,flush=True)

def malformed_and_dates(browser,origin,state,fixture,lang):
    iid=fixture["camera"]["id"]
    with browser.new_context(storage_state=state,viewport={"width":390,"height":844},locale=lang,timezone_id="Pacific/Kiritimati",has_touch=True,is_mobile=True) as ctx:
        page=ctx.new_page();seen=[]
        page.on("request",lambda req:seen.append(req.url))
        setup(page,origin,lang,100)
        local=page.evaluate("()=>{let d=new Date();return [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-')}")
        assert any("today="+local in url for url in seen if "/next-actions?" in url),seen
        click(page,page.locator("[data-action-overview]"),True,48)
        expect(page.locator("[data-action-list-row]")).to_have_count(3)
        ids=page.locator("[data-action-list-row]").evaluate_all("a=>a.map(n=>n.dataset.actionListRow)")
        page_url="**/api/items/next-actions?*"
        def invalid(route):
            raw=route.fetch();body=raw.json()
            if len(body["actions"])>=2 and "limit=50" in route.request.url:
                body["actions"][1]["id"]=body["actions"][0]["id"]
                route.fulfill(response=raw,json=body)
            else:route.fulfill(response=raw)
        page.route(page_url,invalid)
        click(page,page.locator('[data-action-window="all"]'),True,48)
        expect(page.locator("[data-action-retry]")).to_be_visible()
        assert page.locator("[data-action-list-row]").evaluate_all("a=>a.map(n=>n.dataset.actionListRow)")==ids
        page.unroute(page_url,invalid);click(page,page.locator("[data-action-retry]"),True,48)
        expect(page.locator("[data-action-retry]")).to_have_count(0)
        click(page,page.locator(f'[data-action-list-row="{fixture["first"]}"]'),True,48)
        expect(page.locator(".detail-hero")).to_be_visible()
        # Complete the archive in a separate session while this item is open.
        # The list must exclude paused reminders, not mutate the plan.
        write(ctx,origin,iid,"/archive","POST",{"archived":True,"expected_updated_at":read(ctx,origin,iid)["updated_at"]},receipt=False)
        assert get_action(ctx,origin,iid,fixture["first"])["status"]=="open"
        click(page,page.locator(".record-topline .back"),True,44)
        expect(page.locator("[data-action-list-row]")).to_have_count(1)
        assert page.locator(f'[data-action-list-row="{fixture["overdue"]}"]').is_visible()
        write(ctx,origin,iid,"/archive","POST",{"archived":False,"expected_updated_at":read(ctx,origin,iid)["updated_at"]},receipt=False)
        print("PASS",lang,"local UTC+14 date, corrupt duplicate page kept latest good data, real archive pauses follow-ups",flush=True)


def malformed_detail_and_receipt(browser,origin,state,fixture,lang):
    iid=fixture["camera"]["id"];aid=fixture["first"]
    with context(browser,state,lang,390,844,100) as ctx,browser.new_context(storage_state=state) as peer:
        page=ctx.new_page();setup(page,origin,lang,100,"#item/"+iid)
        url=origin+item_path(iid)+INCLUDE;target=action_row(page,aid)
        old=get_action(ctx,origin,iid,aid)["title"]
        for index,kind in enumerate(("duplicate","foreign","revision","extra")):
            title="Revised follow-up "+str(index)
            write(peer,origin,iid,"/actions/"+aid,"PATCH",{"title":title},receipt=False)
            hits=[]
            def invalid(route):
                if route.request.method!="GET":route.continue_();return
                raw=route.fetch();body=raw.json();item=body["item"];a=next(a for a in item["actions"] if a["id"]==aid)
                if kind=="duplicate":item["actions"].append(dict(a))
                elif kind=="foreign":a["source_event_id"]=uuid4().hex
                elif kind=="revision":item["updated_at"]="January 1, 2027"
                else:a["unrecognized_data"]="unexpected"
                hits.append(kind);route.fulfill(response=raw,json=body)
            page.route(url,invalid);page.evaluate("window.dispatchEvent(new Event('focus'))")
            expect(page.locator("#toast")).to_contain_text("暂未同步" if lang=="zh-CN" else "Not synced yet")
            assert hits;expect(target.locator("summary")).to_contain_text(old);assert title not in target.inner_text()
            page.unroute(url,invalid);page.evaluate("window.dispatchEvent(new Event('focus'))")
            expect(target.locator("summary")).to_contain_text(title);old=title
        # Deliberately corrupt the *successful* completion's response so a
        # plausible but incorrect existing event ID cannot become a false save.
        check=add_action(ctx,origin,iid,"Receipt verification",day(5))
        page.reload();expect(page.locator(".detail-hero")).to_be_visible()
        form=open_completion(page,check);choose_result(page,form,"existing",True)
        picker=form.locator('[data-action-record-choice="completion"]')
        choice=picker.locator(f'input[type=radio][value="{fixture["events"][0]}"]')
        choose(page,choice.locator("xpath=.."),True)
        endpoint=origin+item_path(iid)+"/actions/"+check+"/complete"+INCLUDE;keys=[]
        def wrong_receipt(route):
            if route.request.method!="POST":route.continue_();return
            keys.append(route.request.headers.get("idempotency-key"))
            raw=route.fetch();payload=raw.json();assert raw.ok
            if len(keys)==1:
                payload["result_event_id"]=fixture["events"][1]
                next(a for a in payload["item"]["actions"] if a["id"]==check)["completion_event_id"]=fixture["events"][1]
            route.fulfill(response=raw,json=payload)
        page.route(endpoint,wrong_receipt)
        click(page,form.locator("[type=submit]"),True,48)
        expect(form.locator("[type=submit]")).to_be_enabled()
        expect(form.locator("[name=completed_on]")).to_be_disabled()
        assert form.get_attribute("data-create-unconfirmed")
        assert get_action(ctx,origin,iid,check)["completion_event_id"]==fixture["events"][0]
        save(page,form,True)
        assert len(keys)==2 and keys[0] and keys[0]==keys[1]
        assert get_action(ctx,origin,iid,check)["completion_event_id"]==fixture["events"][0]
        write(ctx,origin,iid,"/actions/"+check,"DELETE",receipt=False)
        print("PASS",lang,"strict malformed detail duplicate/foreign/revision/extra kept good graph; wrong valid receipt ID locked original intent and recovered",flush=True)

def unicode_fields(browser,origin,state,fixture,lang):
    iid=fixture["camera"]["id"]
    with context(browser,state,lang,390,844,100) as ctx:
        page=ctx.new_page();setup(page,origin,lang,100,"#item/"+iid)
        writes=[]
        page.on("request",lambda req:writes.append(req.post_data_json) if req.method=="POST" and "/actions" in req.url else None)
        form=page.locator(FORM)
        def plan(value):
            click(page,page.locator("#record-dates [data-act=action-plan]"),True,48)
            expect(form).to_be_visible()
            field=form.locator("[name=title]");field.fill(value);expect(field).to_have_value(value)
            form.locator("[name=due_on]").fill(day(6))
        plan("汉"*161)
        n=len(writes);click(page,form.locator("[type=submit]"),True,48)
        expect(form.locator("#form-error")).to_be_visible();assert len(writes)==n
        expect(form.locator("[name=title]")).to_have_value("汉"*161)
        cancel(page,form,True)
        created=[]
        for raw,expected in (("\ufeff\u0085"+"🔧"*160+"\u0085\ufeff","🔧"*160),
                              ("\u1100\u1161\u11a8"*160,"각"*160),
                              ("\u0085Cafe\u0301 👩‍🔧\ufeff","Café 👩‍🔧")):
            plan(raw);before={a["id"] for a in read(ctx,origin,iid)["actions"]}
            save(page,form,True)
            current=read(ctx,origin,iid);a=next(a for a in current["actions"] if a["id"] not in before)
            assert a["title"]==expected and writes[-1]["title"]==expected
            created.append(a["id"])
        form=open_completion(page,created[-1]);choose_result(page,form,"new",True)
        raw="\ufeff\u0085"+"\u1100\u1161\u11a8"*160+"\u0085"
        form.locator("[name=result_title]").fill(raw);expect(form.locator("[name=result_title]")).to_have_value(raw)
        note="\ufeff\u0085Actual check\n\tCompleted 👩‍🔧\u0085\ufeff"
        form.locator("[name=result_notes]").fill(note)
        save(page,form,True)
        item=read(ctx,origin,iid);actual=next(a for a in item["actions"] if a["id"]==created[-1])
        event=next(e for e in item["events"] if e["id"]==actual["completion_event_id"])
        assert event["title"]=="각"*160 and event["notes"]=="Actual check\n\tCompleted 👩‍🔧"
        assert writes[-1]["result_event"]["title"]==event["title"] and writes[-1]["result_event"]["notes"]==event["notes"]
        # Unicode 16 added a combining character that older deployments
        # already accepted; their NFC leaves it between A and dot below.
        # Use the portable text contract instead of the browser's Unicode
        # version to determine the exact title and result sent on the wire.
        legacy="A\u0897\u0323"
        current="\u1ea0\u0897"
        previous=add_action(ctx,origin,iid,current,day(8))
        page.reload();expect(action_row(page,previous)).to_be_visible()
        assert action_row(page,previous).locator(".fa-record-copy strong").text_content()==current
        plan("\ufeff\u0085"+legacy+"\u0085\ufeff")
        before={a["id"] for a in read(ctx,origin,iid)["actions"]}
        save(page,form,True)
        item=read(ctx,origin,iid)
        action=next(a for a in item["actions"] if a["id"] not in before)
        aid=action["id"];created.extend((previous,aid))
        assert action["title"]==legacy and writes[-1]["title"]==legacy
        page.reload();expect(action_row(page,aid)).to_be_visible()
        assert action_row(page,aid).locator(".fa-record-copy strong").text_content()==legacy
        # Both historical NFC representations remain distinct and readable.
        assert action_row(page,previous).locator(".fa-record-copy strong").text_content()==current
        form=open_completion(page,aid);choose_result(page,form,"new",True)
        title="Outcome "+legacy
        notes="Checked "+legacy+"\n\tCompleted 👩‍🔧 "+current
        form.locator("[name=result_title]").fill("\ufeff\u0085"+title+"\u0085")
        form.locator("[name=result_notes]").fill("\ufeff"+notes+"\u0085\ufeff")
        save(page,form,True)
        item=read(ctx,origin,iid)
        actual=next(a for a in item["actions"] if a["id"]==aid)
        event=next(e for e in item["events"] if e["id"]==actual["completion_event_id"])
        assert actual["title"]==legacy and actual["status"]=="completed"
        assert event["title"]==title and event["notes"]==notes
        assert writes[-1]["result_event"]["title"]==title and writes[-1]["result_event"]["notes"]==notes
        page.reload();expect(page.locator(f'#events [data-record-entry="{event["id"]}"]')).to_be_visible()
        assert page.locator(f'#events [data-record-entry="{event["id"]}"] strong').first.text_content()==title
        for aid in created:write(ctx,origin,iid,"/actions/"+aid,"DELETE",receipt=False)
        print("PASS",lang,"actual pasted 160 astral/480 Jamo normalized without truncation, overlength rejected locally, exact new result title/notes; two Unicode-version NFC representations and atomic result retained",flush=True)

def reverse_result(browser,origin,state,fixture,lang):
    iid=fixture["camera"]["id"];source=fixture["events"][0];result=fixture["events"][1]
    with browser.new_context(storage_state=state) as ctx:
        first=add_action(ctx,origin,iid,"Completed inspection A",day(-2),source)
        second=add_action(ctx,origin,iid,"Completed inspection B",day(-1),result)
        third=add_action(ctx,origin,iid,"Completed inspection C",day(-1),source)
        for aid,eid in ((first,result),(second,result)):
            write(ctx,origin,iid,"/actions/"+aid+"/complete","POST",{"completed_on":day(0),"completion_event_id":eid})
        reply=write(ctx,origin,iid,"/actions/"+third+"/complete","POST",{"completed_on":day(0),"result_event":{"title":"Actual service outcome","kind":"维修","date":day(0),"notes":"","attachment_ids":[]}})
        new=result=reply["result_event_id"]
        before=read(ctx,origin,iid)
        two=fixture["events"][1]
    for w,h,scale in ((320,568,200),(1440,940,100)):
        touch=w<1000;minimum=48 if touch else 44
        with context(browser,state,lang,w,h,scale) as ctx:
            page=ctx.new_page();setup(page,origin,lang,scale,"#item/"+iid)
            # Existing result linked to two plans, one also its source: it must
            # appear once, even when both source and result are the same event.
            button=page.locator(f'#events [data-act=action-from-record][data-id="{two}"]')
            # The sample's original second open plan also comes from this event.
            total=sum(a["source_event_id"]==two or a["completion_event_id"]==two for a in before["actions"])
            expect(button).to_contain_text(str(total))
            click(page,button,touch,minimum)
            expect(page.locator("[data-action-ended]")).to_have_attribute("open","")
            assert page.locator("[data-action-entry]").count()==total
            expect(action_row(page,first)).to_be_visible();expect(action_row(page,second)).to_be_visible()
            click(page,page.locator("[data-action-return-history]"),touch,minimum);expect(button).to_be_focused()
            # From a newly created actual history result, exactly one plan,
            # originally completed (folded), opens and receives precise focus.
            trigger=page.locator(f'#events [data-act=action-from-record][data-id="{new}"]')
            click(page,trigger,touch,minimum)
            expect(action_row(page,third)).to_have_attribute("open","")
            expect(action_row(page,third).locator("> summary")).to_be_focused()
            click(page,page.locator("[data-action-return-history]"),touch,minimum);expect(trigger).to_be_focused()
            # Going from a deterministic result row to its exact completed
            # action and back keeps the old history filter and true source.
            print("PASS",lang,w,scale,"two-role de-duplicated reverse and new completion exact return",flush=True)
    with browser.new_context(storage_state=state) as ctx:
        for aid in (first,second,third):write(ctx,origin,iid,"/actions/"+aid,"DELETE",receipt=False)


def delayed_reads(browser,origin,state,fixture,lang):
    iid=fixture["camera"]["id"]
    with context(browser,state,lang,390,844,100) as ctx,browser.new_context(storage_state=state) as peer:
        # Use a distinct real session so logging it out cannot invalidate
        # the owner session reserved for the other acceptance scenarios.
        ctx.clear_cookies()
        request(ctx,origin,"POST","/api/auth/login",data={k:fixture["identity"][k] for k in ("email","password")})
        page=ctx.new_page();setup(page,origin,lang,100)
        base=request(ctx,origin,"GET","/api/items")
        # Hold an earlier *real* inventory snapshot so this test specifically
        # exercises the independent follow-up summary refresh, not a list sort.
        def prior_collection(route):route.fulfill(json=base)
        page.route(origin+"/api/items",prior_collection)
        q=page.locator("#q");q.fill("Field");q.focus();q.evaluate("e=>e.setSelectionRange(1,4)")
        q.evaluate("e=>window.originalCollectionQuery=e")
        extra=add_action(peer,origin,iid,"Follow-up from another window",day(9))
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(page.locator("[data-action-overview]")).to_contain_text("4")
        assert q.evaluate("e=>window.originalCollectionQuery===e&&document.activeElement===e&&e.selectionStart===1&&e.selectionEnd===4")
        page.unroute(origin+"/api/items",prior_collection)
        write(peer,origin,iid,"/actions/"+extra,"DELETE",receipt=False)
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(page.locator("[data-action-overview]")).to_contain_text("3")
        click(page,page.locator("[data-action-overview]"),True,48)
        expect(page.locator("[data-action-list-row]")).to_have_count(3)
        held=[];pattern="**/api/items/next-actions?*"
        def delay(route):
            if "window=overdue" in route.request.url and "limit=50" in route.request.url and not held:
                held.append((route,route.fetch()))
            else:route.continue_()
        page.route(pattern,delay)
        click(page,page.locator('[data-action-window="overdue"]'),True,48)
        page.wait_for_function("document.querySelector('#action-results').getAttribute('aria-busy')==='true'")
        # Wait for the deliberately held real HTTP answer to be captured.
        for _ in range(100):
            if held:break
            page.wait_for_timeout(20)
        assert held
        click(page,page.locator('[data-action-window="today"]'),True,48)
        expect(page.locator(f'[data-action-list-row="{fixture["first"]}"]')).to_be_visible()
        try:held[0][0].fulfill(response=held[0][1])
        except Exception:
            # Aborting the superseded actual browser request may close its
            # route before delivery; either outcome must retain latest data.
            pass
        expect(page.locator("[data-action-list-row]")).to_have_count(1)
        expect(page.locator(f'[data-action-list-row="{fixture["first"]}"]')).to_be_visible()
        page.unroute(pattern,delay)
        # A different account is really authenticated in the same browser
        # context while an old-owner response is still held.
        held.clear()
        page.route(pattern,delay)
        click(page,page.locator('[data-action-window="overdue"]'),True,48)
        page.wait_for_function("document.querySelector('#action-results').getAttribute('aria-busy')==='true'")
        # Wait for the deliberately held real HTTP answer to be captured.
        for _ in range(100):
            if held:break
            page.wait_for_timeout(20)
        assert held
        request(ctx,origin,"POST","/api/auth/logout")
        register(ctx,origin,"Different household")
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(page.locator("#main .empty")).to_be_visible()
        try:held[0][0].fulfill(response=held[0][1])
        except Exception:pass
        expect(page.locator("[data-action-list-row]")).to_have_count(0)
        expect(page.locator("[data-action-overview]")).to_have_count(0)
        assert "Follow-up from another window" not in page.locator("#main").inner_text()
        print("PASS",lang,"summary updates retain actual query DOM/caret; superseded filter/account responses cannot restore old private data",flush=True)


def stable_refresh(browser,origin,state,fixture,lang):
    for w,h,scale in ((390,844,200),(1440,940,100)):
        touch=w<1000
        with context(browser,state,lang,w,h,scale) as ctx:
            page=ctx.new_page();setup(page,origin,lang,scale)
            click(page,page.locator("[data-action-overview]"),touch,48 if touch else 44)
            target=page.locator(f'[data-action-list-row="{fixture["first"]}"]');expect(target).to_be_visible()
            held=[]
            pattern="**/api/items/next-actions?*"
            def delay(route):
                if "window=all" in route.request.url and "limit=50" in route.request.url and not held:
                    held.append((route,route.fetch()))
                else:route.continue_()
            page.route(pattern,delay)
            click(page,page.locator('[data-action-window="all"]'),touch,48 if touch else 44)
            for _ in range(100):
                if held:break
                page.wait_for_timeout(20)
            assert held
            expect(page.locator("#action-results")).to_have_attribute("aria-busy","true")
            rect=reachable(page,target,48 if touch else 44)
            target.evaluate("e=>{window.originalVisibleRow=e;e.focus({preventScroll:true});}")
            before=target.evaluate("e=>({y:e.getBoundingClientRect().y,scroll:scrollY})")
            if not touch:
                page.mouse.move(rect["x"],rect["y"]);page.mouse.down()
            held[0][0].fulfill(response=held[0][1])
            expect(page.locator("#action-results")).to_have_attribute("aria-busy","false")
            after=target.evaluate("e=>({y:e.getBoundingClientRect().y,scroll:scrollY,same:window.originalVisibleRow===e,focus:document.activeElement===e})")
            assert after["same"] and abs(before["y"]-after["y"])<=1 and abs(before["scroll"]-after["scroll"])<=1,(before,after)
            if touch:
                assert after["focus"];page.touchscreen.tap(rect["x"],rect["y"])
            else:page.mouse.up()
            expect(page.locator(f'[data-action-entry="{fixture["first"]}"] > summary')).to_be_focused()
            print("PASS",lang,w,scale,"same real result node, precise hit and stable y across held response",flush=True)


def initial_summary(browser,origin,state,fixture,lang):
    import time
    with context(browser,state,lang,390,844,100) as ctx:
        page=ctx.new_page();held=[];inventory=[]
        page.on("response",lambda resp:inventory.append(time.monotonic()) if resp.url==origin+"/api/items" and resp.ok else None)
        def hold(route):
            if "limit=3" in route.request.url and not held:held.append((route,route.fetch()))
            else:route.continue_()
        pattern="**/api/items/next-actions?*";page.route(pattern,hold)
        page.goto(origin+"/app?lang="+lang,wait_until="domcontentloaded")
        expect(page.locator(".item-card").first).to_be_visible(timeout=8000)
        elapsed=time.monotonic()-inventory[0]
        assert elapsed<4 and held,(elapsed,bool(held))
        expect(page.locator("[data-action-summary-retry]")).to_be_visible()
        q=page.locator("#q");q.fill("Field");q.focus();q.evaluate("e=>e.setSelectionRange(1,3)")
        q.evaluate("e=>window.firstQuery=e")
        try:held[0][0].fulfill(response=held[0][1])
        except Exception:pass
        expect(page.locator("[data-action-summary-retry]")).to_be_visible()
        assert q.evaluate("e=>window.firstQuery===e&&document.activeElement===e&&e.selectionStart===1&&e.selectionEnd===3")
        page.unroute(pattern,hold);click(page,page.locator("[data-action-summary-retry]"),True,48)
        expect(page.locator("[data-action-overview]")).to_contain_text("3")
        seen=[];page.on("request",lambda req:seen.append(req.url))
        page.goto(origin+"/app#item/"+fixture["camera"]["id"])
        expect(page.locator(".detail-hero")).to_be_visible()
        assert not any("/next-actions?" in url for url in seen)
        click(page,page.locator(".record-topline .back"),True,44)
        expect(page.locator("[data-action-overview]")).to_be_visible()
        print("PASS",lang,"initial held summary core visible after",round(elapsed,3),"s, explicit retry, no direct-detail summary read",flush=True)

def long_parent(browser,origin,state,lang):
    name=("物品档案长名称"*24)[:160] if lang=="zh-CN" else "PortableCameraWithLongUnbrokenModelIdentifier"*4
    name=name[:160]
    with browser.new_context(storage_state=state) as ctx:
        iid=request(ctx,origin,"POST","/api/items",data={"name":name})["item"]["id"]
    for w,h in ((320,568),(568,320)):
        with context(browser,state,lang,w,h,200) as ctx:
            page=ctx.new_page();setup(page,origin,lang,200,"#item/"+iid)
            click(page,page.locator("#record-dates [data-act=action-plan]"),True,48)
            form=page.locator(FORM);subject=form.locator(".fa-item-context strong")
            expect(subject).to_have_text(name)
            geometry(page,FORM+" .fa-item-context,"+FORM+" .fa-item-context strong,"+FORM+" h2,"+FORM+" .dfoot .btn","long parent")
            subject.scroll_into_view_if_needed()
            assert subject.evaluate("e=>e.scrollWidth<=e.clientWidth+1")
            form.locator("[name=title]").fill("Inspect the original item")
            form.locator("[name=due_on]").fill(day(4))
            field_text(page,form,200);reachable(page,form.locator("[name=due_on]"),48)
            save(page,form,True)
            row=next(a for a in read(ctx,origin,iid)["actions"] if a["title"]=="Inspect the original item")
            expect(action_row(page,row["id"]).locator("> summary")).to_be_focused()
            form=open_completion(page,row["id"]);expect(form.locator(".fa-item-context strong")).to_have_text(name)
            cancel(page,form,True)
            write(ctx,origin,iid,"/actions/"+row["id"],"DELETE",receipt=False)
            print("PASS",lang,w,h,"actual full 160-character parent and enlarged native date/control in scrollable dialog",flush=True)
    with browser.new_context(storage_state=state) as ctx:
        # Remove only the temporary item used by this independent test.
        current=read(ctx,origin,iid)
        request(ctx,origin,"DELETE",item_path(iid),headers={"If-Match":'"'+current["updated_at"]+'"'})


def responsive_return(browser,origin,state,fixture,lang):
    iid=fixture["camera"]["id"];aid=fixture["first"]
    with context(browser,state,lang,390,844,100) as ctx:
        page=ctx.new_page();setup(page,origin,lang,100)
        click(page,page.locator("[data-action-overview]"),True,48)
        row=page.locator(f'[data-action-list-row="{aid}"]')
        click(page,row,True,48);expect(page.locator(".detail-hero")).to_be_visible()
        pattern="**/api/items/next-actions?*";held=[]
        def delay(route):
            if "limit=50" in route.request.url and not held:held.append((route,route.fetch()))
            else:route.continue_()
        page.route(pattern,delay);click(page,page.locator(".record-topline .back"),True,44)
        for _ in range(100):
            if held:break
            page.wait_for_timeout(20)
        assert held
        expect(page.locator("#action-results")).to_be_visible()
        expect(page.locator("#action-results")).to_have_attribute("aria-busy","true")
        expect(row).to_be_focused()
        row.evaluate("e=>window.cachedReturnRow=e")
        held[0][0].fulfill(response=held[0][1])
        expect(page.locator("#action-results")).to_have_attribute("aria-busy","false")
        assert row.evaluate("e=>e===window.cachedReturnRow")
        page.unroute(pattern,delay);click(page,row,True,48)
        form=open_completion(page,aid);save(page,form,True)
        assert get_action(ctx,origin,iid,aid)["status"]=="completed"
        held.clear();page.route(pattern,delay);click(page,page.locator(".record-topline .back"),True,44)
        for _ in range(100):
            if held:break
            page.wait_for_timeout(20)
        assert held
        expect(page.locator("#action-results")).to_be_visible()
        expect(page.locator("#action-results")).to_have_attribute("aria-busy","true")
        expect(row).to_have_count(0)
        click(page,page.locator('[data-act="view-cards"]'),True,44)
        expect(page.locator(".item-card").first).to_be_visible()
        try:held[0][0].fulfill(response=held[0][1])
        except Exception:pass
        expect(page.locator("#action-results")).to_have_count(0)
        write(ctx,origin,iid,"/actions/"+aid+"/reopen","POST",{})
        print("PASS",lang,"held return immediately usable; known completed row not presented as open; leaving cards rejects late read",flush=True)



def toast_geometry(page, text, *, error=False):
    """The noninteractive status stays fully readable without swallowing input."""
    toast=page.locator("#toast")
    expect(toast).to_be_visible()
    expect(toast).to_have_text(text)
    expect(toast).to_have_attribute("role","status")
    expect(toast).to_have_attribute("aria-live","polite")
    box=toast.evaluate("""e=>{
      const b=e.getBoundingClientRect(),style=getComputedStyle(e),r=document.createRange();
      r.selectNodeContents(e);
      const ranges=[...r.getClientRects()].filter(v=>v.width>1);
      const canvas=document.createElement('canvas').getContext('2d');
      canvas.font=style.fontSize+' '+style.fontFamily;
      const ideal=canvas.measureText(e.textContent).width+
        parseFloat(style.paddingLeft)+parseFloat(style.paddingRight);
      return {left:b.left,right:b.right,top:b.top,bottom:b.bottom,w:b.width,h:b.height,
        scroll:e.scrollWidth,client:e.clientWidth,width:innerWidth,height:innerHeight,
        pointer:style.pointerEvents,warning:e.classList.contains('bad'),font:parseFloat(style.fontSize),
        root:parseFloat(getComputedStyle(document.documentElement).fontSize),ideal,
        rangeFits:ranges.every(v=>v.left>=b.left-1&&v.right<=b.right+1&&v.top>=b.top-1&&v.bottom<=b.bottom+1),
        lines:new Set(ranges.map(v=>Math.round(v.top))).size,hasAction:!!e.querySelector('a,button,input,select,textarea,[tabindex]')};
    }""")
    assert box["pointer"]=="none" and not box["hasAction"] and box["warning"]==error,box
    assert box["left"]>=13 and box["right"]<=box["width"]-13 and box["top"]>=0 and box["bottom"]<=box["height"]+1,box
    assert box["scroll"]<=box["client"]+1 and box["rangeFits"] and box["font"]>=box["root"]*.88-.1,box
    if box["ideal"]<=box["width"]-28-2:assert box["lines"]==1,box
    return box


def toast_accessibility(browser,origin,lang):
    """A real success announcement must not intercept the next record action."""
    tr=lambda zh,en:en if lang=="en" else zh
    with browser.new_context(timezone_id="UTC") as owner:
        register(owner,origin,tr("日常物品","Household records"))
        item=request(owner,origin,"POST","/api/items",data={"name":tr("Field X35 便携相机","Field X35 camera"),"brand":"Field","model":"X35","warranty_until":day(324)})["item"]
        iid=item["id"]
        reply=write(owner,origin,iid,"/events","POST",{"title":tr("更换对焦马达","Replace autofocus motor"),"kind":"维修","date":day(0),"notes":"","attachment_ids":[]})
        eid=reply["item"]["events"][0]["id"]
        state=owner.storage_state()
        for w,h in SIZES:
            for scale in (100,200):
                touch=w<1000;minimum=48 if touch else 44
                with context(browser,state,lang,w,h,scale) as ctx:
                    page=ctx.new_page()
                    setup(page,origin,lang,scale,"#item/"+iid)
                    trigger=page.locator(f'#events [data-record-entry="{eid}"] [data-act=action-plan-source]')
                    click(page,trigger,touch,minimum)
                    form=page.locator(FORM);title=tr("复查自动对焦","Check autofocus")
                    form.locator("[name=title]").fill(title);form.locator("[name=due_on]").fill(day(7))
                    save(page,form,touch)
                    box=toast_geometry(page,tr("后续计划已保存","Follow-up saved"))
                    actions=read(ctx,origin,iid)["actions"];assert len(actions)==1 and actions[0]["source_event_id"]==eid
                    aid=actions[0]["id"]
                    click(page,page.locator(".record-topline .back"),touch,44 if touch else None)
                    click(page,page.locator("[data-action-overview]"),touch,minimum)
                    click(page,page.locator(f'[data-action-list-row="{aid}"]'),touch,minimum)
                    source=action_row(page,aid).locator('[data-action-source-role="source"]')
                    expect(source).to_be_visible()
                    # Natural focus from the actual dates row determines the initial
                    # scroll. On narrow phones the large-text source control may
                    # extend below the viewport; use its visible center.
                    from browser_long_viewers import measure_hit
                    point=measure_hit(source)
                    if point["visibleW"]<minimum-.1 or point["visibleH"]<minimum-.1:
                        point=reachable(page,source,minimum)
                    assert point["hit"],point
                    on=page.locator("#toast").is_visible()
                    if touch:page.touchscreen.tap(point["x"],point["y"])
                    else:page.mouse.click(point["x"],point["y"])
                    expect(page.locator(f'#events [data-record-entry="{eid}"]')).to_be_focused()
                    back=page.locator("[data-rel-return]")
                    expect(back).to_be_visible()
                    back.focus();page.keyboard.press("Enter")
                    expect(source).to_be_focused()
                    if scale==200 and w in (320,568):
                        # Simulate a failed real foreground read (not a fake
                        # toast) while a valid loaded record is still shown.
                        url=origin+item_path(iid)+INCLUDE;hits=[]
                        def unavailable(route):
                            if route.request.method!="GET":route.continue_();return
                            hits.append(1);route.fulfill(status=503,json={"error":"unavailable"})
                        page.route(url,unavailable)
                        page.evaluate("window.dispatchEvent(new Event('focus'))")
                        expected=tr("暂未同步，当前显示上次读取的档案。","Not synced yet. Showing the last loaded record.")
                        expect(page.locator("#toast")).to_have_text(expected)
                        assert hits
                        toast_geometry(page,expected,error=True)
                        expect(source).to_be_focused()
                        page.keyboard.press("Enter")
                        expect(page.locator(f'#events [data-record-entry="{eid}"]')).to_be_focused()
                        expect(page.locator("#toast")).to_have_text(expected)
                        page.unroute(url,unavailable)
                    write(ctx,origin,iid,"/actions/"+aid,"DELETE",receipt=False)
                    assert read(ctx,origin,iid)["actions"]==[]
                    print("PASS toast",lang,w,h,scale,"status",box["w"],box["h"],"visible during next tap",on,flush=True)

def run(browser,origin):
    for lang in ("zh-CN","en"):
        toast_accessibility(browser,origin,lang)
        compatibility(browser,origin,lang)
        if lang=="en":compatibility(browser,origin,lang,font="DejaVu Sans")
        state,fixture=seed(browser,origin,lang)
        initial_summary(browser,origin,state,fixture,lang)
        malformed_and_dates(browser,origin,state,fixture,lang)
        delayed_reads(browser,origin,state,fixture,lang)
        stable_refresh(browser,origin,state,fixture,lang)
        responsive_return(browser,origin,state,fixture,lang)
        malformed_detail_and_receipt(browser,origin,state,fixture,lang)
        reverse_result(browser,origin,state,fixture,lang)
        unicode_fields(browser,origin,state,fixture,lang)
        long_parent(browser,origin,state,lang)
        for w,h in SIZES:
            for scale in (100,200):run_state(browser,origin,state,fixture,lang,w,h,scale)
        actual_results(browser,origin,state,fixture,lang)
        conflict_and_receipt(browser,origin,state,fixture,lang)
        capacity(browser,origin,state,lang)

def upgraded_empty_records(browser,origin,database):
    # Seed the exact historically supported UTC stamp representations in
    # an isolated local archive. The real current GET, If-Match and creation
    # then exercise that persisted pre-upgrade row, not a fabricated reply.
    stamps=("2020-02-29T12:34:56Z","2020-02-29T12:34:56+00:00","2020-02-29T12:34:56.1+00:00","2020-02-29T12:34:56.123456Z")
    with browser.new_context() as ctx:
        register(ctx,origin,"Upgraded archive")
        items=[request(ctx,origin,"POST","/api/items",data={"name":"Older item "+str(n)})["item"] for n in range(len(stamps))]
        with sqlite3.connect(database) as db:
            for item,stamp in zip(items,stamps):db.execute("UPDATE items SET updated_at=? WHERE id=?",(stamp,item["id"]))
        page=ctx.new_page();page.set_viewport_size({"width":390,"height":844})
        for item,stamp in zip(items,stamps):
            actual=read(ctx,origin,item["id"])
            assert actual["updated_at"]==stamp and actual["actions"]==[]
            setup(page,origin,"en",100,"#item/"+item["id"])
            click(page,page.locator("#record-dates [data-act=action-plan]"),False,44)
            form=page.locator(FORM);form.locator("[name=title]").fill("New plan on an older item");form.locator("[name=due_on]").fill(day(1))
            save(page,form,False)
            assert len(read(ctx,origin,item["id"])["actions"])==1
        print("PASS persisted older UTC revisions and new opt-in actions",flush=True)

def guide_followups(browser, origin):
    from browser_relationships import root_text, set_text_scale
    for language, action_q, backup_q, action_words, backup_words in (
        ("zh-CN", "保养或送修后，怎样安排下次复查？", "保养复查的后续行动会随备份迁移吗？",
         ("设后续", "后续行动", "逾期", "今天", "未来", "不会进入", "不会删除"), ("V4", "V1–V3", "不会", "单件资料包")),
        ("en", "How do I plan a follow-up after maintenance or repair?", "Does a personal archive preserve maintenance follow-ups?",
         ("Plan follow-up", "follow-ups", "overdue", "today", "future", "not included", "does not delete"), ("V4", "V1–V3", "do not contain", "individual-item package")),
    ):
        for w, h, scale in ((320,568,200),(1440,940,100)):
            with browser.new_context(locale=language,viewport={"width":w,"height":h},reduced_motion="reduce") as ctx:
                page=ctx.new_page(); page.goto(origin+"/guide?lang="+language)
                expect(page.locator("html")).to_have_attribute("lang",language)
                set_text_scale(page,scale)
                for key,question,words in (("public.guide.followup.question",action_q,action_words),
                                           ("public.guide.followup.archive.question",backup_q,backup_words)):
                    page.locator("#guide-search").fill(question)
                    answer=page.locator('details:has([data-l10n="'+key+'"])')
                    expect(answer).to_be_visible()
                    expect(answer.locator("summary")).to_have_text(question)
                    expect(answer).to_have_attribute("open","")
                    for word in words: expect(answer).to_contain_text(word)
                    answer.scroll_into_view_if_needed()
                    root_text(page,'details:has([data-l10n="'+key+'"]) summary,details:has([data-l10n="'+key+'"]) p',"follow-up guide")
                print(f"PASS follow-up guide {language} {w}px {scale}% · private follow-ups and V4 archive",flush=True)

def run_device_checks(browser):
    with TemporaryDirectory(prefix="foliorill-actions-legacy-") as directory:
        with isolated_server(extra_env={"FOLIORILL_DATA":directory}) as origin:
            upgraded_empty_records(browser,origin,Path(directory)/"foliorill.sqlite3")
            run(browser,origin)
            guide_followups(browser,origin)
if __name__=="__main__":
    with sync_playwright() as pw:
        engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium");executable=os.environ.get({"chromium":"CHROMIUM_EXECUTABLE","webkit":"WEBKIT_EXECUTABLE"}[engine])
        with getattr(pw,engine).launch(**({"executable_path":executable} if executable else {})) as browser:run_device_checks(browser)
