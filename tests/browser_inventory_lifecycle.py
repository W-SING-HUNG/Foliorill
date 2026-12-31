"""Exercise inventory discovery, first receipt, and reversible archival."""
from __future__ import annotations

import os
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4
from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server


def run(browser, origin):
    ctx = browser.new_context(viewport={"width":390,"height":844},locale="zh-CN",
                              timezone_id="Asia/Shanghai", has_touch=True)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    fixtures = Path(__file__).resolve().parents[1]/"web"/"showcase"
    def post(path, **opts):
        response = ctx.request.post(origin + path, **opts)
        assert response.ok, (path, response.status, response.text()[:180])
        return response
    def snap(name, full=False):
        dest=os.environ.get("FOLIORILL_TEST_ARTIFACTS")
        if dest:
            Path(dest).mkdir(parents=True,exist_ok=True)
            page.screenshot(path=Path(dest)/name,animations="disabled",full_page=full)
    def item(name, **kwargs):
        return post("/api/items",data={"name":name,**kwargs}).json()["item"]
    def save():
        page.locator("#modal-form [type=submit]").click()
    def count(n):
        expect(page.locator("#results .group-heading")).to_contain_text(f"{n} 件")
    try:
        post("/api/auth/register",data={"name":"林禾","email":f"owner-{uuid4().hex[:12]}@example.test",
             "password":f"Wood-{uuid4().hex}"})
        expires = (date.today()+timedelta(days=4)).isoformat()
        old = item("Field 35 便携相机", brand="拾光",model="F35-S",category="数码电子",merchant="山间器物店",
                   warranty_until=expires,notes="自用记录")
        path = "/api/items/" + old["id"]
        post(path+"/events",data={"kind":"维修","title":"镜头清洁","date":"2026-09-12","notes":"仅私人查看"})
        post(path+"/attachments",multipart={"file":{"name":"Field 35 购买凭证.png","mimeType":"image/png",
                                                    "buffer":(fixtures/"field35-receipt.png").read_bytes()}})
        for index in range(23):
            item("听岬耳机 "+str(index) if index%2 else "青砚台灯 "+str(index),
                 category="数码电子" if index%2 else "家居生活",
                 brand="听岬" if index%2 else "青砚",model="H-12" if index%2 else "L-03",
                 merchant="山间器物店" if index%2 else "家居旗舰店")
        page.goto(origin+"/app")
        count(24)
        # The compact touch filters must all fit and remain individually operable.
        for width, height in ((320,568),(390,844)):
            page.set_viewport_size({"width":width,"height":height})
            for mode,total in (("all",24),("soon",1),("files",1),("missing-files",23),("none",23),("all",24)):
                page.locator(f'[data-filter="{mode}"]').tap()
                expect(page.locator(f'[data-filter="{mode}"]')).to_have_attribute("aria-pressed","true")
                count(total)
                geometry=page.locator(".filters").evaluate("""group=>{
                    const g=group.getBoundingClientRect();
                    return document.documentElement.scrollWidth<=innerWidth+1
                      && group.scrollWidth<=group.clientWidth+1
                      && [...group.querySelectorAll('button')].every(b=>{
                         const r=b.getBoundingClientRect();
                         return r.width>=43.9 && r.height>=43.9
                           && r.left>=g.left && r.right<=g.right
                           && document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)?.closest('button')===b;
                      });
                }""")
                assert geometry,(width,mode)
        print("PASS · 320/390触控筛选五项完整可用，44×44目标与横向布局")
        page.locator("#q").fill("拾光 F35-S")
        count(1)
        expect(page.locator(".item-card")).to_contain_text("Field 35")
        page.locator("#q").fill("山间器物店")
        count(12)
        page.locator("#q").fill("山间器物店 F３５－Ｓ")
        count(1)
        page.locator("#q").fill("")
        page.locator("[data-act=filter-options]").click()
        page.locator("#cat-filter").select_option(label="家居生活")
        count(12)
        page.locator("#cat-filter").select_option("")
        page.locator("[data-act=filter-options]").click()
        card_height = page.evaluate("document.documentElement.scrollHeight")
        page.locator("[data-act=view-list]").click()
        expect(page.locator(".compact-row")).to_have_count(24)
        list_height = page.evaluate("document.documentElement.scrollHeight")
        assert list_height < card_height*.82, (card_height,list_height)
        for width in (320,390,768,1024,1440):
            page.set_viewport_size({"width":width,"height":900})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1"), (width,page.evaluate("Array.from(document.querySelectorAll('*')).map(e=>[e.className,e.getBoundingClientRect().left,e.getBoundingClientRect().right,e.scrollWidth,e.clientWidth]).filter(([c,l,r,s,w])=> l < -2 || r>innerWidth+2 || s>w+5).filter(a=>a[4]>0).slice(0,50)"))
        page.set_viewport_size({"width":1440,"height":930})
        page.evaluate("window.scrollTo(0,0)");snap("inventory-compact.png")
        page.set_viewport_size({"width":390,"height":844})
        page.evaluate("window.scrollTo(0,0)");snap("inventory-compact-phone.png")
        print(f"PASS · 多词（含全角）检索、商家、分类、五种宽度；24件紧凑清单高度 {list_height}，卡片 {card_height}")
        page.locator('[data-act=add]').click()
        page.locator("#modal-form [name=name]").fill("新的便携耳机")
        save()
        expect(page.get_by_role("heading",name="新的便携耳机")).to_be_visible()
        expect(page.get_by_role("button",name="保存购买凭证")).to_be_in_viewport()
        page.get_by_role("button",name="保存购买凭证").click()
        expect(page.locator("#modal-form input[type=file]")).to_be_visible()
        page.locator("#modal-form input[type=file]").set_input_files(fixtures/"field35-receipt.png")
        save()
        expect(page.locator("#files")).to_contain_text("field35-receipt.png")
        expect(page.get_by_role("button",name="保存购买凭证")).to_have_count(0)
        page.locator("a.back").click()
        page.locator("#q").fill("Field 35")
        page.locator(".compact-row").first.click()
        expect(page.get_by_role("heading",name="Field 35 便携相机")).to_be_visible()
        expect(page.locator(".record-state")).to_contain_text("在用档案")
        # A stale dialog cannot archive an edited item without a new review.
        page.get_by_role("button",name="归档物品",exact=True).click()
        assert ctx.request.patch(origin+path,data={"model":"F35-S II"}).ok
        save()
        expect(page.locator("#toast")).to_contain_text("档案已更新")
        expect(page.locator(".record-state")).to_contain_text("在用档案")
        page.get_by_role("button",name="归档物品",exact=True).click()
        expect(page.locator("#modal-form")).to_contain_text("交接卡都保留")
        save()
        expect(page.locator(".record-state")).to_contain_text("已归档")
        expect(page.locator("#files")).to_contain_text("Field 35 购买凭证")
        page.get_by_role("button",name="查看凭证：Field 35 购买凭证.png").click()
        expect(page.locator(".receipt-image img")).to_be_visible()
        page.wait_for_function("document.querySelector('.receipt-image img')?.naturalWidth > 0")
        page.keyboard.press("Escape")
        expect(page.locator(".receipt-image img")).to_have_count(0)
        expect(page.locator("#events")).to_contain_text("镜头清洁")
        snap("archived-detail-phone.png")
        page.locator("a.back").click()
        expect(page.locator(".inventory-scope [data-act=scope-archived]")).to_have_attribute("aria-pressed","true")
        expect(page.locator(".compact-row")).to_have_count(1)
        expect(page.locator(".compact-row")).to_contain_text("已归档")
        page.set_viewport_size({"width":1440,"height":930})
        page.evaluate("window.scrollTo(0,0)");snap("inventory-archived.png")
        page.locator(".inventory-scope [data-act=scope-active]").click()
        expect(page.locator(".priority")).to_have_count(0)
        page.locator("#q").fill("Field 35");count(0)
        page.locator(".inventory-scope [data-act=scope-archived]").click()
        page.locator(".compact-row").first.click()
        page.get_by_role("button",name="恢复为在用").click();save()
        expect(page.locator(".record-state")).to_contain_text("在用档案")
        page.locator("a.back").click()
        expect(page.locator(".priority")).to_contain_text("Field 35")
        page.reload();expect(page.locator(".inventory-scope [data-act=scope-active]")).to_have_attribute("aria-pressed","true")
        print("PASS · 新建立即保存原始凭证；跨页面版本复核；归档与恢复、历史事实、默认活跃提醒全部正确")
        assert not errors,errors
    finally: ctx.close()

if __name__=="__main__":
    with isolated_server() as origin,sync_playwright() as p:
        exe=os.environ.get("CHROMIUM_EXECUTABLE")
        with p.chromium.launch(**({"executable_path":exe} if exe else {})) as browser:run(browser,origin)
