"""The user reviews the actual current values before sharing or deleting a record."""
import os
from uuid import uuid4
from playwright.sync_api import expect,sync_playwright
from browser_workspace import isolated_server

PASSWORD="Reviewed private archive 729!"

def run(browser,origin,width):
    touch=width!=1440
    context=browser.new_context(locale="zh-CN",viewport={"width":width,"height":{390:844,820:1180,1440:900}[width]},has_touch=touch,is_mobile=touch,reduced_motion="reduce")
    peer=browser.new_context(locale="zh-CN");visitor=browser.new_context(locale="zh-CN")
    page=context.new_page();errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
    def footer_targets(form):
        minimum=48 if touch else 44
        targets=form.locator('.dfoot button').evaluate_all("""nodes=>nodes.map(node=>{const r=node.getBoundingClientRect(),hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return [r.width,r.height,hit===node||node.contains(hit)];})""")
        assert targets and all(min(w,h)>=minimum-.01 and hit for w,h,hit in targets),(width,minimum,targets)
    def call(method,path,ctx=peer,**kw):
        result=getattr(ctx.request,method)(origin+path,**kw)
        assert result.ok,(method,path,result.status,result.text())
        return result.json() if result.status!=204 else {}
    try:
        email=uuid4().hex+"@example.test"
        call("post","/api/auth/register",context,data={"email":email,"name":"合成档案","password":PASSWORD})
        call("post","/api/auth/login",data={"email":email,"password":PASSWORD})
        item=call("post","/api/items",data={"name":"待转交相机","brand":"原有品牌","model":"原型号","notes":"不能公开的私人说明","serial":"SECRET-SERIAL"})["item"]
        path="/api/items/"+item["id"]
        item=call("post",path+"/events",data={"title":"尚未改正的维修记录","kind":"维修","date":"2026-10-15","notes":"原始维修说明"})["item"]
        event=item["events"][0]
        page.goto(origin+"/app#item/"+item["id"]);expect(page.locator('.detail-hero h1')).to_have_text(item["name"])
        page.locator('[data-act=share]').click();form=page.locator('#modal-form')
        expect(form.locator('[data-share-name]')).to_have_text("待转交相机");footer_targets(form)
        expect(form.locator('label.share-choice').filter(has_text="品牌")).to_contain_text("原有品牌")
        form.locator('[name=fields][value=brand]').check();form.locator('[name=fields][value=model]').check()
        form.locator('[name=days]').select_option('30')
        call("patch",path,data={"name":"另一会话更正的相机","brand":"已核实的新品牌","model":""})
        with page.expect_response(lambda r:r.url==origin+path+'/passes' and r.request.method=='POST') as reply:
            form.locator('[type=submit]').click()
        assert reply.value.status==412,reply.value.status
        expect(form.locator('#share-review')).to_contain_text("重新核对")
        expect(form.locator('#share-review')).to_contain_text("型号")
        expect(form.locator('[data-share-name]')).to_have_text("另一会话更正的相机")
        expect(form.locator('label.share-choice').filter(has_text="品牌")).to_contain_text("已核实的新品牌")
        expect(form.locator('[name=fields][value=brand]')).to_be_checked();expect(form.locator('[name=fields][value=model]')).to_have_count(0)
        expect(form.locator('[name=days]')).to_have_value('30');footer_targets(form)
        assert call("get",path+"/passes")["passes"]==[]
        # User explicitly confirms the new visible content. No private fields are returned.
        form.locator('[type=submit]').click();expect(page.locator('#dialog-title')).to_have_text("链接已生成")
        cards=call("get",path+"/passes")["passes"];assert len(cards)==1
        public=origin+cards[0]["url"].replace('/p/','/api/public/')
        assert visitor.request.get(public).json()["item"]=={"name":"另一会话更正的相机","brand":"已核实的新品牌"}
        page.locator('#dialog [data-act=close]').click();expect(page.locator('#dialog')).to_be_hidden()
        # A remote correction while a destructive dialog is visible must be
        # reviewed anew; it may not delete the updated record on the old click.
        page.locator(f'[data-act=delete-event][data-id="{event["id"]}"]').click()
        expect(form).to_contain_text("尚未改正的维修记录");footer_targets(form)
        latest=call("get",path)["item"]
        call("patch",path+'/events/'+event['id'],data={"title":"已核实的维修记录","notes":"另一处补录的维修说明"},headers={"If-Match":'"'+latest["updated_at"]+'"'})
        with page.expect_response(lambda r:r.url==origin+path+'/events/'+event['id']+'?include=relationships,actions' and r.request.method=='DELETE') as reply:
            form.locator('[type=submit]').click()
        assert reply.value.status==412,reply.value.status
        expect(form.locator('[data-delete-review]')).to_contain_text("已核实的维修记录")
        expect(form.locator('[data-delete-review]')).to_contain_text("另一处补录的维修说明")
        expect(form.locator('[data-delete-review]')).to_be_focused();footer_targets(form)
        assert len(call("get",path)["item"]["events"])==1
        # Cancel leaves the correction intact. Open again then explicitly delete.
        form.get_by_role('button',name='取消',exact=True).click();expect(page.locator('#dialog')).to_be_hidden()
        expect(page.locator('#events')).to_contain_text("已核实的维修记录")
        page.locator(f'[data-act=delete-event][data-id="{event["id"]}"]').click()
        form.locator('[type=submit]').click();expect(page.locator('#dialog')).to_be_hidden()
        expect(page.locator('#events .event-row')).to_have_count(0)
        assert call("get",path)["item"]["events"]==[]
        assert page.evaluate("() => document.documentElement.scrollWidth<=innerWidth+1") and not errors,errors
        print(f"PASS {width}px · confirmed exact handoff values and protected a corrected record until explicit deletion",flush=True)
    finally:context.close();peer.close();visitor.close()

if __name__=="__main__":
    with isolated_server() as origin,sync_playwright() as pw:
        engine=os.environ.get('FOLIORILL_BROWSER_ENGINE','chromium');exe=os.environ.get('WEBKIT_EXECUTABLE' if engine=='webkit' else 'CHROMIUM_EXECUTABLE')
        with getattr(pw,engine).launch(**({'executable_path':exe} if exe else {})) as browser:
            for width in (390,820,1440):run(browser,origin,width)
