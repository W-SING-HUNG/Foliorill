"""Refresh the open record without losing the reader's position or overwriting a newer save."""
import os
from uuid import uuid4
from playwright.sync_api import expect,sync_playwright,Error
from browser_workspace import isolated_server

PASSWORD="Private maintenance archive 927!"
PDF=b"%PDF-1.4\n% synthetic original\n%%EOF\n"

def run(browser,origin,width):
    touch=width!=1440
    context=browser.new_context(locale="zh-CN",viewport={"width":width,"height":{390:844,820:1180,1440:900}[width]},has_touch=touch,is_mobile=touch,reduced_motion="reduce")
    peer=browser.new_context(locale="zh-CN")
    def request(method,path,ctx=peer,**kw):
        reply=getattr(ctx.request,method)(origin+path,**kw)
        assert reply.ok,(method,path,reply.status,reply.text())
        return reply.json() if reply.status!=204 else {}
    page=context.new_page();second=peer.new_page();errors=[];reads=[];writes=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    def focus():
        second.bring_to_front();page.bring_to_front()
        page.evaluate("() => {window.dispatchEvent(new Event('focus'));document.dispatchEvent(new Event('visibilitychange'));}")
    try:
        email=uuid4().hex+"@example.test"
        request("post","/api/auth/register",context,data={"email":email,"name":"维修档案","password":PASSWORD})
        request("post","/api/auth/login",data={"email":email,"password":PASSWORD})
        # Preserve a real collection row to navigate back to if the record is removed.
        other=request("post","/api/items",data={"name":"另一件常用物品"})["item"]
        item=request("post","/api/items",data={"name":"正在使用的相机","brand":"原品牌","notes":"私人备注"})["item"]
        path="/api/items/"+item["id"]
        for n in range(10):
            request("post",path+"/events",data={"title":f"定期保养 {n}","date":f"2026-10-{n+1:02d}","kind":"保养"})
        reply=request("post",path+"/events",data={"title":"年度镜头检查 初版","date":"2026-11-05","kind":"维修","notes":"维修说明："+"逐项核对维修报告。"*35})["item"]
        event=next(e for e in reply["events"] if e["title"]=="年度镜头检查 初版")
        reply=request("post",path+"/attachments",multipart={"file":{"name":"购买原件.pdf","mimeType":"application/pdf","buffer":PDF}})["item"]
        file=reply["attachments"][0]
        oldpass=request("post",path+"/passes",data={"fields":["brand"],"expires_days":7})["pass"]
        page.goto(origin+"/app");page.locator(f'a.item-card[href="#item/{item["id"]}"]').click()
        expect(page.locator(".detail-hero h1")).to_have_text("正在使用的相机")
        search=page.locator('#events input[type=search]');search.fill("年度镜头检查")
        history=page.locator("#events")
        expect(history.locator(".event-row")).to_have_count(1)
        history.locator("details summary").click()
        expect(history.locator("details")).to_have_attribute("open","")
        search.focus();search.evaluate("e=>{e.scrollIntoView({block:'center'});e.setSelectionRange(2,5);window.priorSearch=e;}")
        former_y=search.bounding_box()["y"]
        page.on("request",lambda r:(reads if r.method=="GET" else writes).append(r.url) if "/api/items/" in r.url else None)
        request("patch",path,data={"name":"已经更正的相机","brand":"新品牌"})
        latest=request("get",path)["item"]
        request("patch",path+"/events/"+event["id"],data={"title":"年度镜头检查 已改"},headers={"If-Match":'"'+latest["updated_at"]+'"'})
        current=request("get",path)["item"]
        request("post",path+"/archive",data={"archived":True,"expected_updated_at":current["updated_at"]})
        request("delete",path+"/passes/"+oldpass["id"])
        newpass=request("post",path+"/passes",data={"fields":[],"expires_days":7})["pass"]
        focus()
        expect(page.locator(".detail-hero h1")).to_have_text("已经更正的相机")
        expect(history.locator(".event-row")).to_contain_text("年度镜头检查 已改")
        expect(page.locator(".record-life-link")).to_contain_text("已归档")
        expect(page.locator("#passes")).to_have_count(1)
        expect(page.locator(f'#passes [data-id="{newpass["id"]}"]').first).to_be_visible()
        assert not page.locator(f'#passes [data-id="{oldpass["id"]}"]').count()
        expect(search).to_have_value("年度镜头检查")
        expect(search).to_be_focused()
        assert search.evaluate("e=>e===window.priorSearch&&e.selectionStart===2&&e.selectionEnd===5")
        assert abs(search.bounding_box()["y"]-former_y)<12,(width,former_y,search.bounding_box())
        expect(history.locator("details")).to_have_attribute("open","")
        assert not writes,writes
        # Without a focused control, a real row remains the reading anchor
        # even when the wide two-column layout exposes both columns.
        search.fill("");expect(history.locator(".event-row")).to_have_count(8)
        anchor=history.locator(".event-row").nth(4)
        anchor.evaluate("e=>{e.scrollIntoView({block:'center'});document.querySelector('#main').focus({preventScroll:true});}")
        page.wait_for_timeout(120);before_y=anchor.bounding_box()["y"]
        for n in range(6):
            request("post",path+"/attachments",multipart={"file":{"name":f"新凭证-{n}.pdf","mimeType":"application/pdf","buffer":PDF}})
        focus();expect(page.locator('#files .file-row')).to_have_count(7)
        assert abs(anchor.bounding_box()["y"]-before_y)<=3,(width,before_y,anchor.bounding_box())
        # A focused disclosure removed by a correction must not become the
        # unrelated delete control when the record no longer has a long note.
        search.fill("年度镜头检查");close_note=history.locator('[data-event-note-close]')
        if not close_note.is_visible():history.locator("details summary").click()
        close_note.focus();close_note.scroll_into_view_if_needed()
        latest=request("get",path)["item"]
        request("patch",path+"/events/"+event["id"],data={"notes":"核对后的短说明"},headers={"If-Match":'"'+latest["updated_at"]+'"'})
        focus();expect(history.locator("details")).to_have_count(0)
        expect(history.locator('[data-act=edit-event]')).to_be_focused()
        # Passes change independently from the item. A later revocation must
        # update the pass section even though the parent revision is the same.
        before=request("get",path)["item"]["updated_at"]
        request("delete",path+"/passes/"+newpass["id"])
        assert request("get",path)["item"]["updated_at"]==before
        focus();expect(page.locator("#passes .pass-row")).to_have_count(0)
        # Read already started when another window removes a focused entry.
        # The filtered search remains and keyboard focus is not lost.
        event_button=history.locator('[data-act=edit-event]');event_button.focus();event_button.scroll_into_view_if_needed()
        request("delete",path+"/events/"+event["id"])
        focus();expect(history.locator(".record-search-empty")).to_be_visible()
        expect(search).to_be_focused();expect(search).to_have_value("年度镜头检查")
        assert search.evaluate("e=>{const r=e.getBoundingClientRect();return r.bottom>0&&r.top<innerHeight}")
        # Remote original removal restores focus in the same files section.
        for extra in request("get",path)["item"]["attachments"]:
            if extra["id"]!=file["id"]:request("delete",path+"/attachments/"+extra["id"])
        focus();expect(page.locator('#files .file-row')).to_have_count(1)
        link=page.locator('#files a[download]');link.focus();link.scroll_into_view_if_needed()
        request("delete",path+"/attachments/"+file["id"])
        focus();expect(page.locator("#files .file-row")).to_have_count(0)
        expect(page.locator("#files [data-act=upload]")).to_be_focused()
        # A modal is never rebuilt by a foreground refresh, even when other
        # attributes change. Saving merges disjoint fields as before.
        page.locator('.detail-hero [data-act=edit]').click();form=page.locator('#modal-form')
        name=form.locator('[name=name]');name.fill("本窗口保存的名称");name.evaluate("e=>e.setSelectionRange(1,4)")
        request("patch",path,data={"merchant":"另一窗口已保存的商家"})
        focus();expect(name).to_have_value("本窗口保存的名称")
        assert name.evaluate("e=>[e.selectionStart,e.selectionEnd]")==[1,4]
        form.locator('[type=submit]').click();expect(page.locator('#dialog')).to_be_hidden()
        expect(page.locator('.detail-hero h1')).to_have_text("本窗口保存的名称")
        expect(page.locator('#record-facts')).to_contain_text("另一窗口已保存的商家")
        # Hold a real older JSON response, save a new local edit, then release
        # the old response. It must not roll the working page back.
        held=[]
        def hold(route):
            held.append((route,route.fetch()))
        page.route(origin+path+"?include=relationships,actions",hold,times=1)
        focus()
        for _ in range(100):
            if held:break
            page.wait_for_timeout(25)
        assert held and held[0][1].ok
        page.locator('.detail-hero [data-act=edit]').click();form.locator('[name=name]').fill("本窗口最终名称")
        form.locator('[type=submit]').click();expect(page.locator('#dialog')).to_be_hidden()
        expect(page.locator('.detail-hero h1')).to_have_text("本窗口最终名称")
        try:held[0][0].fulfill(response=held[0][1])
        except Error:pass # Superseded read may already have been cancelled.
        page.wait_for_timeout(300);expect(page.locator('.detail-hero h1')).to_have_text("本窗口最终名称")
        assert request("get",path)["item"]["name"]=="本窗口最终名称"
        # Complete remote deletion while viewing, leave no stale item on screen.
        request("delete",path)
        focus();expect(page.locator('.intro h1')).to_have_text("我的物品")
        expect(page.locator(f'a.item-card[href="#item/{other["id"]}"]')).to_be_visible()
        expect(page.locator(f'a.item-card[href="#item/{other["id"]}"]')).to_be_focused()
        assert not page.locator(f'a[href="#item/{item["id"]}"]').count()
        assert not errors,errors
        print(f"PASS {width}px · record refresh, preserved search/caret/expanded notes, independent handoff state, remote removals, current save wins and safe collection return",flush=True)
    except Exception:
        print("record failure",width,page.url,errors,page.locator("#main").inner_text()[:700],flush=True)
        raise
    finally:context.close();peer.close()

if __name__=="__main__":
    with isolated_server() as origin,sync_playwright() as pw:
        engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
        exe=os.environ.get("WEBKIT_EXECUTABLE" if engine=="webkit" else "CHROMIUM_EXECUTABLE")
        with getattr(pw,engine).launch(**({"executable_path":exe} if exe else {})) as browser:
            for width in (390,820,1440):run(browser,origin,width)
