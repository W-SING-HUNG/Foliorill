"""Correct an existing repair record without deleting it or losing other work."""
import os
import re
import zipfile
from uuid import uuid4
from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server


def run(browser, origin, width):
    ctx = browser.new_context(viewport={"width":width,"height":900}, locale="zh-CN",
                              has_touch=width!=1440, is_mobile=width!=1440, accept_downloads=True,
                              reduced_motion="reduce")
    http = ctx.request
    page = ctx.new_page()
    errors = []
    page.on("pageerror",lambda exc: errors.append(str(exc)))
    def post(path,body):
        r=http.post(origin+path,data=body)
        assert r.ok,r.text()
        return r.json()
    try:
        post("/api/auth/register",{"email":uuid4().hex+"@example.test","name":"会话核对","password":"Household Care Record 72!"})
        item=post("/api/items",{"name":"Field 35 便携相机"})["item"]
        path="/api/items/"+item["id"]
        added=post(path+"/events",{"date":"2026-12-06","kind":"检查","title":"门店返修","notes":"工单：SVC-851"})["item"]
        event_id=added["events"][0]["id"]
        post(path+"/events",{"date":"2026-11-04","kind":"保养","title":"清洁快门机构","notes":"例行保养"})
        page.goto(origin+"/app#item/"+item["id"])
        event=page.locator(".event-row").filter(has_text="门店返修")
        expect(event).to_be_visible()
        edit=event.get_by_role("button",name="编辑记录：门店返修")
        assert edit.count()==1,"Established events have no correction control."
        edit.scroll_into_view_if_needed()
        bounds=edit.bounding_box()
        assert bounds and bounds["width"]>=44 and bounds["height"]>=44,bounds
        edit.click()
        form=page.locator("#modal-form")
        expect(form.locator('input[name=title]')).to_have_value("门店返修")
        expect(form.locator('textarea[name=notes]')).to_have_value("工单：SVC-851")
        expect(form.locator('input[name=date]')).to_have_value("2026-12-06")
        expect(form.locator('select[name=kind]')).to_have_value("检查")
        form.locator('input[name=title]').fill("快门振动检查")
        form.locator('input[name=date]').fill("2026-12-07")
        # A second page changes a different field and the same title.
        latest=http.get(origin+path).json()["item"]
        response=http.patch(origin+path+"/events/"+event_id,
            headers={"If-Match":'"'+latest["updated_at"]+'"'},data={"title":"另一处写入的维修标题","notes":"工单：SVC-815（已核对）"})
        assert response.status==200,response.text()
        form.locator('[type=submit]').click()
        choice=form.locator('[data-resolve=title]')
        expect(choice).to_be_visible()
        expect(form.locator('input[name=title]')).to_have_value("快门振动检查")
        expect(form.locator('#edit-conflicts')).to_contain_text("另一处写入的维修标题")
        assert form.locator('[data-resolve=notes]').count()==0
        choice.select_option("mine")
        form.locator('[type=submit]').click()
        expect(page.locator("dialog")).not_to_be_visible()
        history=http.get(origin+path).json()["item"]
        result=next(e for e in history["events"] if e["id"]==event_id)
        assert result["title"]=="快门振动检查" and result["notes"]=="工单：SVC-815（已核对）"
        assert result["date"]=="2026-12-07" and len(history["events"])==2 and result["kind"]=="检查"
        expect(page.locator(".event-row").filter(has_text=result["title"])).to_contain_text(result["notes"])
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
        # A lost response after a committed edit is checked rather than re-creating anything.
        page.get_by_role("button",name="编辑记录：快门振动检查").click()
        form.locator('textarea[name=notes]').fill("工单：SVC-815（已交维修方）")
        hits=[]
        def lost(route):
            if route.request.method=="PATCH":
                response=route.fetch()
                assert response.status==200
                hits.append(response.status)
                route.abort()
            else: route.continue_()
        masked=origin+path+"/events/"+event_id+"?include=relationships,actions"
        page.route(masked,lost)
        form.locator('[type=submit]').click()
        expect(form.locator("#form-error")).to_be_visible()
        assert hits==[200]
        page.unroute(masked,lost)
        form.locator('[type=submit]').click()
        expect(page.locator("dialog")).not_to_be_visible()
        state=http.get(origin+path).json()["item"]
        assert len(state["events"])==2 and next(e for e in state["events"] if e["id"]==event_id)["notes"]=="工单：SVC-815（已交维修方）"
        # Keep an already-open, explicitly selected summary tied to the same record ID.
        page.get_by_role("link",name="制作售后资料单").click()
        selected=page.locator('input[name=event_ids][value="'+event_id+'"]')
        selected.check()
        latest=http.get(origin+path).json()["item"]
        response=http.patch(origin+path+"/events/"+event_id,
            headers={"If-Match":'"'+latest["updated_at"]+'"'},data={"title":"快门振动已复测"})
        assert response.status==200,response.text()
        if width<800: page.locator('.case-small-nav [data-view-to=proof]').click()
        page.locator('[data-case=download]').click()
        expect(page.locator("#case-message")).to_contain_text("请核对最新资料")
        expect(page.locator("#case-paper")).to_contain_text("快门振动已复测")
        expect(selected).to_be_checked()
        if width<800: page.locator('.case-small-nav [data-view-to=proof]').click()
        with page.expect_download() as download:
            page.locator('[data-case=download]').click()
        with zipfile.ZipFile(download.value.path()) as z:
            text=z.read("request.txt").decode()
            assert "快门振动已复测" in text and "快门振动检查" not in text
            assert "工单" not in text
        # A deleted record cannot be implicitly recreated by a pending edit.
        page.get_by_role("link",name="返回物品档案").click()
        page.get_by_role("button",name="编辑记录：快门振动已复测").click()
        form.locator('input[name=title]').fill("已删除的维修单")
        assert http.delete(origin+path+"/events/"+event_id).ok
        form.locator('[type=submit]').click()
        expect(form.locator("#form-error")).to_contain_text("已移除")
        expect(form.locator('input[name=title]')).to_have_value("已删除的维修单")
        assert len(http.get(origin+path).json()["item"]["events"])==1
        assert not errors,errors
        print(f"PASS · {width}px, retained record ID, resolved concurrent update, checked and exported latest selection",flush=True)
    finally: ctx.close()


if __name__=="__main__":
    with isolated_server() as origin,sync_playwright() as pw:
        engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
        exe=os.environ.get("WEBKIT_EXECUTABLE" if engine=="webkit" else "CHROMIUM_EXECUTABLE")
        with getattr(pw,engine).launch(**({"executable_path":exe} if exe else {})) as browser:
            for width in (390,820,1440): run(browser,origin,width)
