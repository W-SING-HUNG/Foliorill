"""Exercise the reading order, section focus and navigation on actual records."""
from uuid import uuid4

from playwright.sync_api import expect


def check_record_navigation(browser, origin):
    for w, h, touch, reduced in ((320,568,True,"reduce"), (390,844,True,"no-preference"),
                                 (844,390,True,"reduce"), (820,1180,True,"reduce"),
                                 (1440,900,False,"no-preference")):
        context = browser.new_context(viewport={"width":w,"height":h},has_touch=touch,is_mobile=touch,
                                      reduced_motion=reduced,locale="zh-CN")
        try:
            user = context.request.post(origin+"/api/auth/register",data={
                "name":"林禾","email":f"record-nav-{uuid4().hex}@example.test",
                "password":"A fictional long record navigation phrase!",
            })
            assert user.ok,user.text()
            item = context.request.post(origin+"/api/items",data={
                "name":"Field 35 便携相机","brand":"拾光","model":"F35-S",
                "category":"数码电子","warranty_until":"2028-09-11","purchased_on":"2026-09-12",
            })
            assert item.ok,item.text()
            page = context.new_page()
            errors = []
            page.on("pageerror",lambda exc: errors.append(str(exc)))
            page.goto(origin+"/app#item/"+item.json()["item"]["id"])
            expect(page.locator(".detail-hero")).to_be_visible()
            nav = page.locator(".record-nav")
            expect(nav.locator("button")).to_have_count(6)
            primary = page.locator(".detail-hero .row-actions .btn-primary")
            expect(primary).to_have_text("保存购买凭证")
            for button in nav.locator("button").all():
                box=button.bounding_box()
                assert box and box["width"]>0
                if touch:
                    assert min(box["width"],box["height"])>=43.9,box
            assert page.locator(".record-state").bounding_box()["y"]>page.locator("#record-export").bounding_box()["y"]
            for section in ("record-dates","files","events","record-facts","passes","record-export"):
                button = nav.locator(f'[data-id="{section}"]')
                if touch and section in ("files","passes","record-export"):
                    button.tap()
                else:
                    button.focus()
                    button.press("Enter")
                target=page.locator("#"+section)
                expect(target).to_be_focused()
                page.wait_for_function("""id=>{
                  const nav=document.querySelector('.record-nav').getBoundingClientRect();
                  const title=document.querySelector('#'+id+' .panel-heading').getBoundingClientRect();
                  const sticky=matchMedia('(min-height:640px)').matches;
                  return title.top>=(sticky?Math.max(0,nav.bottom):0)-1&&title.bottom<=innerHeight+1;
                }""",arg=section,timeout=6000)
                expect(button).to_have_attribute("aria-current","location")
                expect(nav.locator("[aria-current=location]")).to_have_count(1)
                page.wait_for_function(
                    """id=>+getComputedStyle(document.querySelector('.record-nav [data-id="'+id+'"]'),'::after').opacity>.95""",
                    arg=section,timeout=3000,
                )
                assert page.evaluate("document.documentElement.scrollWidth<=document.documentElement.clientWidth+1")
            # The status shortcut leads to the original lifecycle controls, without
            # archiving or changing the item simply by reading its state.
            badge=page.locator(".record-life-link")
            badge.click()
            expect(page.locator("#record-lifecycle")).to_be_focused()
            expect(page.get_by_role("button",name="归档物品",exact=True)).to_be_visible()
            if w in (390,1440):
                # Manual scrolling must leave the old keyboard-focused section when
                # it is no longer on screen. Use a long real event history.
                identifier=item.json()["item"]["id"]
                for n in range(16):
                    added=context.request.post(origin+f"/api/items/{identifier}/events",data={
                        "kind":"保养","date":"2026-10-03","title":f"镜头保养记录 {n+1}",
                        "notes":"归档前检查镜头和相机附件。",
                    })
                    assert added.ok,added.text()
                page.reload()
                expect(page.locator(".event-row")).to_have_count(8)
                expect(page.locator("#events [role=status]")).to_contain_text("16 条")
                page.locator("#events").get_by_role("button",name="下一页").click()
                expect(page.locator(".event-row")).to_have_count(8)
                expect(page.locator("#events [role=status]")).to_contain_text("第 9–16 条")
                date_link=page.locator('.record-nav [data-id="record-dates"]')
                date_link.click()
                expect(page.locator("#record-dates")).to_be_focused()
                expect(date_link).to_have_attribute("aria-current","location")
                page.wait_for_timeout(600)
                page.locator("#events").evaluate("""el=>{
                  const r=el.getBoundingClientRect();
                  window.scrollTo({top:window.scrollY+r.top+Math.min(650,r.height*.6),behavior:'instant'})
                }""")
                expect(page.locator("#record-dates")).to_be_focused()
                page.wait_for_function("document.querySelector('#record-dates').getBoundingClientRect().bottom<0")
                expect(page.locator('.record-nav [data-id="events"]')).to_have_attribute("aria-current","location")
                expect(page.locator('.record-nav [aria-current="location"]')).to_have_count(1)
            assert not errors,errors
        finally:
            context.close()
        print(f"PASS · Record navigation {w}×{h}, focus and lifecycle",flush=True)
