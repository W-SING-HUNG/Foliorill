"""Find older records and keep explicit service-packet selection across filters."""
import os
import zipfile
from uuid import uuid4
from playwright.sync_api import expect,sync_playwright
from browser_workspace import isolated_server


def run(browser, origin, width):
    touch=width!=1440
    ctx=browser.new_context(viewport={"width":width,"height":900},has_touch=touch,is_mobile=touch,
                            locale="zh-CN",reduced_motion="reduce",accept_downloads=True)
    http=ctx.request
    page=ctx.new_page()
    errors=[]
    page.on("pageerror",lambda error: errors.append(str(error)))
    def post(path,data):
        r=http.post(origin+path,data=data)
        assert r.ok,r.text()
        return r.json()
    try:
        post("/api/auth/register",{"email":uuid4().hex+"@example.test","name":"合成档案","password":"Private service history 327!"})
        item=post("/api/items",{"name":"Field 35 便携相机"})["item"]
        path="/api/items/"+item["id"]
        for number in range(60):
            description="维修记录 "+str(number+1) if number%2 else "定期检查 "+str(number+1)
            secret=("送修说明： "+"逐项检查镜头及快门机构，保存测试报告。 "*22+" 工单编号 D-621-04") if number==3 else "PRIVATE-说明"
            post(path+"/events",{"title":description,"date":f"2026-{number//5+1:02d}-{number%5+1:02d}",
                             "notes":secret,"kind":"维修" if number%2 else "保养"})
        page.goto(origin+"/app#item/"+item["id"])
        expect(page.locator("#events")).to_be_visible()
        history=page.locator("#events")
        search=history.get_by_role("searchbox",name="查找记录")
        assert search.count()==1,f"Long history renders {history.locator('.event-row').count()} records with no search."
        expect(history.locator(".event-row")).to_have_count(8)
        expect(history.get_by_role("status")).to_contain_text("60")
        next_page=history.get_by_role("button",name="下一页")
        next_page.click()
        expect(history.get_by_text("维修记录 52",exact=True)).to_have_count(1)
        expect(history.get_by_role("status")).to_contain_text("9–16")
        search.fill("维修记录 4")
        expect(history.locator(".event-row").first).to_contain_text("维修记录 4")
        expect(history.locator(".event-row").first.get_by_role("button",name="编辑记录：维修记录 4",exact=True)).to_be_visible()
        search.fill("d-621-04")
        expect(history.locator(".event-row")).to_have_count(1)
        expect(history.locator(".event-row")).to_contain_text("维修记录 4")
        row=history.locator(".event-row");details=row.locator("details")
        expect(details.locator(".event-note")).not_to_be_visible()
        assert row.bounding_box()["height"] < 280
        details.locator("summary").click()
        expect(details.locator(".event-note")).to_contain_text("工单编号 D-621-04")
        expect(details.locator(".event-note")).to_be_visible()
        details.locator("summary").click()
        expect(details.locator(".event-note")).not_to_be_visible()
        # A correction can invalidate the current search. Preserve that search
        # and place keyboard focus on its still-visible controls, not the main container.
        edit=row.get_by_role("button",name="编辑记录：维修记录 4",exact=True)
        if width==820:
            search.focus()
            # Model pointer activation in a browser that does not focus the button.
            edit.evaluate("button=>button.click()")
        else:
            edit.focus();edit.click()
        form=page.locator("#modal-form")
        notes=form.locator('textarea[name="notes"]')
        notes.fill(notes.input_value().replace("D-621-04","D-621-05"))
        form.locator('[type=submit]').click()
        expect(page.locator("#dialog")).not_to_be_visible()
        expect(search).to_be_focused()
        expect(search).to_have_value("d-621-04")
        expect(history.get_by_text("没有符合条件的记录。")).to_be_visible()
        visibility=search.evaluate("""el=>{
          const r=el.getBoundingClientRect(),top=Math.max(0,document.querySelector('.top').getBoundingClientRect().bottom,
            document.querySelector('.record-nav').getBoundingClientRect().bottom);
          return {top:r.top,bottom:r.bottom,occlusion:top,height:innerHeight};
        }""")
        assert visibility["top"] >= visibility["occlusion"]-1 and visibility["bottom"]<=visibility["height"]+1,visibility
        next_focus=history.get_by_role("combobox",name="记录类型")
        next_focus.focus()
        page.wait_for_timeout(180)  # Beyond the bounded native focus-settlement fallback.
        expect(next_focus).to_be_focused()
        search.fill("D-621-05");expect(history.locator(".event-row")).to_have_count(1)
        search.fill("2026.01")
        expect(history.locator(".event-row")).to_have_count(5)
        kind=history.get_by_role("combobox",name="记录类型")
        kind.select_option("维修")
        expect(history.locator(".event-row")).to_have_count(2)
        search.fill("无匹配记录")
        expect(history.get_by_text("没有符合条件的记录。")).to_be_visible()
        history.get_by_role("button",name="清除筛选").click()
        expect(history.locator(".event-row")).to_have_count(8)
        assert history.get_by_role("status").inner_text()
        page.get_by_role("link",name="制作售后资料单").click()
        picker=page.locator("#case-editor [data-record-search]")
        expect(picker).to_be_visible()
        expect(picker.get_by_role("checkbox")).to_have_count(8)
        case_search=picker.get_by_role("searchbox",name="查找记录")
        case_search.fill("D-621-05")
        chosen=picker.get_by_role("checkbox",name="维修记录 4",exact=False)
        expect(chosen).to_be_visible()
        chosen.check()
        picker.get_by_role("searchbox",name="查找记录").fill("维修记录 60")
        latest=picker.get_by_role("checkbox",name="维修记录 60",exact=False)
        latest.check()
        expect(picker.get_by_role("status")).to_contain_text("已选 2 条")
        expect(picker.get_by_role("status")).to_contain_text("另有 1 条")
        for part in picker.locator(".record-search-count").all():
            assert part.evaluate("""el=>{
              const range=new Range(); range.selectNodeContents(el);
              const text=[...range.getClientRects()];
              const outer=el.closest(".record-search-status").getBoundingClientRect();
              const r=text[0];return text.length===1&&r.left>=outer.left-1&&r.right<=outer.right+1;
            }"""),part.inner_text()
        expect(picker.get_by_role("checkbox")).to_have_count(1)
        if width<800: page.locator('.case-small-nav [data-view-to=proof]').click()
        expect(page.locator("#case-paper")).to_contain_text("维修记录 4")
        expect(page.locator("#case-paper")).to_contain_text("维修记录 60")
        expect(page.locator("#case-paper")).not_to_contain_text("PRIVATE")
        expect(page.locator("#case-paper")).not_to_contain_text("D-621-05")
        with page.expect_download() as result: page.locator('[data-case=download]').click()
        with zipfile.ZipFile(result.value.path()) as archive:
            text=archive.read("request.txt").decode()
            assert "维修记录 4" in text and "维修记录 60" in text
            assert "维修记录 58" not in text and "PRIVATE" not in text and "D-621-04" not in text and "D-621-05" not in text
        if width<800: page.locator('.case-small-nav [data-view-to=edit]').click()
        picker.get_by_role("button",name="清除筛选").click()
        expect(picker.get_by_role("status")).to_contain_text("已选 2 条")
        expect(picker.get_by_role("checkbox",name="维修记录 60",exact=False)).to_be_checked()
        case_search.fill("D-621-05")
        expect(picker.get_by_role("checkbox",name="维修记录 4",exact=False)).to_be_checked()
        # Private search terms and selections stay in this workspace.
        assert "D-621-05" not in page.url
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
        page.get_by_role("link",name="返回物品档案").click()
        search.fill("维修记录 60")
        expect(history.locator(".event-row")).to_have_count(1)
        history.get_by_role("button",name="删除记录：维修记录 60",exact=True).click()
        page.locator("#modal-form").get_by_role("button",name="删除记录",exact=True).click()
        expect(page.locator("#dialog")).not_to_be_visible()
        expect(search).to_be_focused()
        expect(search).to_have_value("维修记录 60")
        expect(history.get_by_text("没有符合条件的记录。")).to_be_visible()
        assert http.post(origin+"/api/auth/logout").ok
        page.reload()
        expect(page).to_have_url(__import__('re').compile("/login"))
        assert page.get_by_role("searchbox",name="查找记录").count()==0 and not errors,errors
        print(f"PASS {width}px · history lookup, filtered selection and exact exported records",flush=True)
    finally:ctx.close()


if __name__=="__main__":
    with isolated_server() as origin,sync_playwright() as pw:
        engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
        exe=os.environ.get("WEBKIT_EXECUTABLE" if engine=="webkit" else "CHROMIUM_EXECUTABLE")
        with getattr(pw,engine).launch(**({"executable_path":exe} if exe else {})) as browser:
            for width in (390,820,1440): run(browser,origin,width)
