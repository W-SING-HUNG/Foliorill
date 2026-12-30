"""Private service desk lookup from the inventory, across device sizes."""
import io
import os
import zipfile
from PIL import Image
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server, screenshot


def run(browser, base):
    owner=browser.new_context(locale="zh-CN",has_touch=True)
    other=browser.new_context(locale="zh-CN")
    fetches=[]
    try:
        def create(ctx,path,**body):
            res=ctx.request.post(base+path,data=body)
            assert res.ok,(res.status,res.text()[:100])
            return res.json()
        for ctx in (owner,other):
            create(ctx,"/api/auth/register",name="林禾",email=uuid4().hex+"@example.test",password="Moss book in the forest 27!")
        def item(ctx,serial,merchant):
            return create(ctx,"/api/items",name="同款相机",model="Field 35",serial=serial,merchant=merchant)["item"]
        active=item(owner,"FN–Ａ０–1207","北店")
        past=item(owner,"ZX721207","南店")
        create(owner,"/api/items/"+past["id"]+"/archive",archived=True,expected_updated_at=past["updated_at"])
        item(other,"FN-A0-1207","不同家庭")
        ordinary=owner.request.get(base+"/api/items").json()["items"]
        assert ordinary and all("serial" not in i for i in ordinary)
        page=owner.new_page()
        page.on("request",lambda r:fetches.append((r.method,r.url)))
        page.goto(base+"/app")
        for w,h in ((320,568),(390,844),(820,1180),(1440,900)):
            page.set_viewport_size({"width":w,"height":h})
            page.get_by_role("button",name="查序列号").click()
            fld=page.get_by_role("searchbox",name="序列号")
            expect(fld).to_be_focused()
            # Exercise keyboard focus and compare the actual first text line,
            # not the guide's containing box, with the painted outline bounds.
            fld.press("Shift+Tab")
            page.keyboard.press("Tab")
            expect(fld).to_be_focused()
            def focus_spacing(selector):
                spacing=page.evaluate("""sel=>{
                    const focused=document.querySelector(sel);
                    const guide=document.querySelector('#serial-guide');
                    const label=document.querySelector('label[for=serial-query] span');
                    const textBounds=el=>{
                        const range=document.createRange();
                        range.selectNodeContents(el);
                        return [...range.getClientRects()];
                    };
                    const style=getComputedStyle(focused), rect=focused.getBoundingClientRect();
                    const extension=Math.max(0,parseFloat(style.outlineWidth)+parseFloat(style.outlineOffset));
                    const first=textBounds(guide)[0], last=textBounds(label).at(-1);
                    return {visible:focused.matches(':focus-visible')&&style.outlineStyle!=='none',
                        outline:parseFloat(style.outlineWidth),
                        blank:first.top-rect.bottom-extension,
                        before:rect.top-extension-last.bottom,
                        width:rect.width,height:rect.height};
                }""",selector)
                assert spacing["visible"] and spacing["outline"]>=2,(w,selector,spacing)
                assert spacing["blank"]>=7 and spacing["before"]>=3,(w,selector,spacing)
                assert spacing["width"]>=44 and spacing["height"]>=44,(w,selector,spacing)
                return spacing
            focus_spacing("#serial-query")
            fld.press("Tab")
            expect(page.locator(".serial-input button")).to_be_focused()
            focus_spacing(".serial-input button")
            assert page.evaluate("""()=>!document.querySelector('#serial-query').matches(':focus')""")
            page.keyboard.press("Shift+Tab")
            expect(fld).to_be_focused()
            fld.fill("１２０７");fld.press("Enter")
            result=page.locator(".serial-match")
            expect(result).to_have_count(2)
            expect(page.locator("[data-serial-status]")).to_have_text("找到 2 件物品")
            expect(page.locator("[data-serial-list]")).not_to_contain_text("不同家庭")
            expect(page.locator("[data-serial-list]")).not_to_contain_text("1207")
            positions=page.evaluate("""()=>{
              const panel=document.querySelector('.serial-body'),d=document.querySelector('dialog').getBoundingClientRect();
              const r=panel.getBoundingClientRect();
              return {overflow:panel.scrollWidth-panel.clientWidth,dialog:[d.left,d.right,innerWidth],
                buttons:[...panel.querySelectorAll('.serial-match,.serial-input button')].map(e=>{
                  const b=e.getBoundingClientRect();
                  return [b.width,b.height,b.left-r.left,r.right-b.right,
                    !!document.elementFromPoint(b.left+b.width/2,b.top+b.height/2)?.closest('button,a')];
                })};
            }""")
            left,right,viewport=positions["dialog"]
            assert left>=-1 and right<=viewport+1 and positions["overflow"]<=1,(w,positions)
            assert all(width>=44 and height>=44 and l>=0 and r>=0 and hit for width,height,l,r,hit in positions["buttons"]),(w,positions)
            if w in (390,820,1440):screenshot(page,f"serial-lookup-{w}.png")
            fld.fill("120");fld.press("Enter");expect(result).to_have_count(0)
            expect(page.locator("[data-serial-status]")).to_contain_text("没有匹配")
            fld.fill("fn a0 1207");fld.press("Enter");expect(result).to_have_count(1)
            expect(result).to_contain_text("北店")
            page.keyboard.press("Escape")
            expect(page.get_by_role("dialog")).not_to_be_visible()
            expect(page.locator("[data-serial-lookup]")).to_have_count(0)
        # A delayed reply must not reinsert previous results after the field changes.
        held=[]
        def slow(route):
            if route.request.post_data_json["query"]=="stale-lookup":
                held.append(route)
            else:
                route.continue_()
        page.route("**/api/items/lookup-serial",slow)
        page.get_by_role("button",name="查序列号").click()
        field=page.get_by_role("searchbox",name="序列号")
        field.fill("stale-lookup");field.press("Enter")
        expect(page.locator("[data-serial-status]")).to_have_text("正在查找…")
        field.fill("fn a0 1207");field.press("Enter")
        expect(page.locator(".serial-match")).to_have_count(1);assert held
        with page.expect_event("requestfinished",predicate=lambda r:r.url.endswith("/lookup-serial") and r.post_data_json["query"]=="stale-lookup"):
            held.pop().fulfill(json={"items":[{"id":past["id"],"name":"过期匹配结果"}]})
        page.evaluate("new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)))")
        expect(page.locator(".serial-match")).to_contain_text("北店")
        page.get_by_role("button",name="关闭",exact=True).click()
        page.unroute("**/api/items/lookup-serial",slow)
        page.locator("#q").fill("ZX72-1207")
        page.get_by_role("button",name="查序列号").click()
        expect(page.locator(".serial-match")).to_have_count(1)
        page.locator(".serial-match").click()
        expect(page).to_have_url(base+"/app#item/"+past["id"])
        expect(page.get_by_role("heading",name="同款相机")).to_be_visible()
        expect(page.locator(".record-state")).to_contain_text("已归档")
        assert all("1207" not in url for _,url in fetches)
        assert any(m=="POST" and u.endswith("/api/items/lookup-serial") for m,u in fetches)
        print("PASS: full and final-four lookup through inventory, active/archived, mixed width/hyphens, following result, account privacy and four viewport checks")
    finally:
        owner.close();other.close()


def run_service_journey(browser,origin,width,height):
    with browser.new_context(viewport={'width':width,'height':height},locale='zh-CN',timezone_id='Asia/Shanghai',has_touch=width<900) as ctx:
        p=ctx.new_page(); errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
        def post(path,**opts):
            result=ctx.request.post(origin+path,**opts)
            assert result.ok,(path,result.status,result.text()[:160])
            return result.json()
        # All records, dates and generated receipt images are fictional.
        def add_item(serial,merchant,date,color,title):
            item=post('/api/items',data={'name':'Field 35 便携相机','brand':'拾光','model':'F35-S','category':'数码电子','serial':serial,'merchant':merchant,'purchased_on':date,'notes':'PRIVATENOTE-'+serial})['item']
            path='/api/items/'+item['id']
            post(path+'/events',data={'kind':'维修','date':'2026-12-25','title':title,'notes':'PRIVATEREPAIR-'+serial})
            data=io.BytesIO();Image.new('RGB',(123,59),color).save(data,format='PNG')
            receipt=data.getvalue()
            private=io.BytesIO();Image.new("RGB",(32,32),"#991188").save(private,format="PNG")
            for filename,blob in [('购买凭证.png',receipt),('私人家庭文件.png',private.getvalue())]:
                post(path+'/attachments',multipart={'file':{'name':filename,'mimeType':'image/png','buffer':blob}})
            return item,receipt
        post('/api/auth/register',data={'name':'林禾','email':uuid4().hex+'@example.test','password':'Look up a receipt 27!'})
        target,target_receipt=add_item('F35-ND-0097','北庭相机店','2026-03-19','#235D38','检查快门机构')
        _,other_receipt=add_item('F35-FK-0097','南屿摄影馆','2026-04-03','#B92740','维修取景器')
        p.goto(origin+'/app')
        p.get_by_role('button',name='查序列号').click()
        q=p.locator('#serial-query');q.fill('００９７');q.press('Enter')
        rows=p.locator('.serial-match')
        expect(rows).to_have_count(2)
        expect(rows.filter(has_text='北庭相机店')).to_contain_text('2026-03-19')
        expect(rows.filter(has_text='南屿摄影馆')).to_contain_text('2026-04-03')
        rows.filter(has_text='北庭相机店').click()
        expect(p).to_have_url(origin+'/app#item/'+target['id'])
        for word in ('F35-S','F35-ND-0097','北庭相机店','2026.03.19'):
            expect(p.locator('#main')).to_contain_text(word)
        for word in ('F35-FK-0097','南屿摄影馆','维修取景器'):
            expect(p.locator('#main')).not_to_contain_text(word)
        p.get_by_role('link',name='制作售后资料单').click()
        expect(p.get_by_role('heading',name='制作售后资料单')).to_be_visible()
        if width<800: p.locator('.case-small-nav [data-view-to=edit]').click()
        editor=p.locator('#case-editor')
        editor.locator('input[name=purpose][value=repair]').check()
        editor.locator('input[value=serial]').check()
        editor.locator('input[value=merchant]').check()
        editor.locator('input[value=purchased_on]').check()
        editor.locator('input[value=model]').check()
        p.locator('#case-description').fill('上次维修后快门偶尔无法响应。')
        p.locator('#case-request').fill('请再次检查快门并记录检测结果。')
        editor.locator('label').filter(has_text='购买凭证.png').locator('input').check()
        editor.get_by_role('button',name='查看凭证：购买凭证.png').click()
        expect(p.locator('#case-lightbox img')).to_be_visible()
        p.wait_for_function("document.querySelector('#case-lightbox img').naturalWidth===123")
        p.keyboard.press('Escape')
        expect(p.locator('#case-lightbox')).not_to_be_visible()
        editor.locator('label').filter(has_text='检查快门机构').locator('input').check()
        if width<800:p.locator('.case-small-nav [data-view-to=proof]').click()
        proof=p.locator('#case-paper');expect(proof).to_be_visible()
        for word in ('F35-S','F35-ND-0097','北庭相机店','检查快门机构','购买凭证.png'):
            expect(proof).to_contain_text(word)
        with p.expect_download(timeout=20000) as d:p.locator('[data-case=download]').click()
        with zipfile.ZipFile(d.value.path()) as z:
            assert z.testzip() is None
            text=z.read('request.txt').decode();html=z.read('index.html').decode()
            for good in ('F35-S','F35-ND-0097','北庭相机店','检查快门机构','购买凭证.png','请再次检查快门并记录检测结果。'):
                assert good in text and good in html,good
            for bad in ('F35-FK-0097','南屿摄影馆','维修取景器','PRIVATENOTE','PRIVATEREPAIR','私人家庭文件.png'):
                assert bad not in text and bad not in html and all(bad not in name for name in z.namelist()),bad
            files=[n for n in z.namelist() if n.startswith('files/')]
            assert len(files)==1,files
            assert z.read(files[0])==target_receipt and z.read(files[0])!=other_receipt
        assert not errors,errors
        print(f'PASS {width}×{height}: duplicate serial suffix → purchase verification → selected service proof → byte-accurate ZIP, other item excluded',flush=True)


def run_device_checks(browser):
    with isolated_server() as origin:
        run(browser,origin)
        for width,height in ((390,844),(820,1180),(1440,900)):
            run_service_journey(browser,origin,width,height)


if __name__=="__main__":
    with sync_playwright() as pw:
        engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
        exe=os.environ.get({"chromium":"CHROMIUM_EXECUTABLE","webkit":"WEBKIT_EXECUTABLE"}[engine])
        with getattr(pw,engine).launch(**({"executable_path":exe} if exe else {})) as browser:
            run_device_checks(browser)
