"""Independent public masthead, content-grid and responsive media checks."""
from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from browser_workspace import isolated_server
from browser_passport_summary import check_passport_summary

PROFILES = (
    (1440, 900, False), (834, 1194, True), (768, 1024, True),
    (1194, 834, True), (390, 844, True), (375, 812, True),
    (320, 568, True), (844, 390, True),
)


def source_pass(browser, origin):
    account = browser.new_context(locale="zh-CN")
    try:
        response = account.request.post(origin + "/api/auth/register", data={
            "name": "示例用户", "email": f"grid-{uuid4().hex}@example.test",
            "password": "A long sample forest path 2027!",
        })
        assert response.ok, response.text()
        response = account.request.post(origin + "/api/items", data={
            "name": "Field 35 便携相机", "brand": "拾光",
            "model": "F35-S", "category": "数码电子",
            "purchased_on": "2026-09-12", "warranty_until": "2028-09-11",
        })
        assert response.ok, response.text()
        item = response.json()["item"]
        response = account.request.post(origin + f"/api/items/{item['id']}/passes", data={
            "fields": ["brand", "model", "category", "purchased_on", "warranty_until"],
            "expires_days": 7,
        })
        assert response.ok, response.text()
        return "/p/" + response.json()["pass"]["url"].split("/")[-1]
    finally:
        account.close()


def check(browser, origin, dest=None):
    check_passport_summary(browser, origin)
    share = source_pass(browser, origin)
    report = []
    for width, height, touch in PROFILES:
        ctx = browser.new_context(viewport={"width": width, "height": height},
                                  has_touch=touch, is_mobile=touch, locale="zh-CN",
                                  reduced_motion="reduce")
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        try:
            def press(selector):
                loc = page.locator(selector).first
                expect(loc).to_be_visible()
                loc.evaluate("el=>el.scrollIntoView({block:'nearest',behavior:'instant'})")
                hit = loc.evaluate("""el=>{const r=el.getBoundingClientRect(),
                  x=r.left+r.width/2,y=r.top+r.height/2;return [x,y,el.contains(document.elementFromPoint(x,y))]}""")
                assert hit[2], (width, selector, hit)
                if touch:
                    page.touchscreen.tap(hit[0], hit[1])
                else:
                    page.mouse.click(hit[0], hit[1])

            titles = {}
            for name, route, selector, logo in (
                ("home", "/", ".topbar", ".topbar .brandmark img"),
                ("demo", "/demo", ".topbar", ".topbar .brandmark img"),
                ("guide", "/guide", ".topbar", ".topbar .brandmark img"),
                ("login", "/login", ".mast", ".mast .brand img"),
                ("register", "/register", ".mast", ".mast .brand img"),
                ("share", share, ".pass-nav", ".pass-nav .brand img"),
                ("notfound", "/alignment-missing-page", ".status-nav", ".status-brand img"),
            ):
                response = page.goto(origin + route)
                assert response and (response.status == 404 if name == "notfound" else response.ok), (route, response.status if response else None)
                if name in {"login", "register"}:
                    brand = page.get_by_role("link", name="物续笺 Foliorill 首页", exact=True)
                    expect(brand).to_have_count(1)
                    expect(brand).to_have_attribute("href", "/")
                if name == "share":
                    expect(page.locator("#fields")).to_be_visible()
                if name in ("login", "register"):
                    expect(page.locator("#gate-form")).to_be_visible()
                expect(page.locator(logo)).to_be_visible()
                current = page.evaluate("""([head,logo])=>{
                  const r=e=>e.getBoundingClientRect();
                  const h=r(document.querySelector(head)),i=r(document.querySelector(logo));
                  return {head:h.height,logoX:i.left,logoY:i.top,logoW:i.width,logoH:i.height,
                    client:document.documentElement.clientWidth,scroll:document.documentElement.scrollWidth};
                }""", [selector, logo])
                expected_gutter = 12 if width <= 359 else 16 if width < 600 else 24 if width < 1200 else 48
                gutter = max(expected_gutter, (current["client"] - 1352) / 2)
                header_h = 64 if width < 600 or (height <= 540 and width > height) else 72
                assert abs(current["logoX"]-gutter) <= 1, (width, name, current, gutter)
                assert abs(current["head"]-header_h) <= 1, (width, name, current, header_h)
                assert abs(current["logoY"] + current["logoH"]/2 - (header_h-1)/2) <= 1, (width, name, current)
                assert current["scroll"] <= current["client"]+1, (width, name, current)
                titles[name] = current

                if name in ("home","guide","demo"):
                    if width <= 760:
                        expect(page.locator(".overview-menu summary")).to_be_visible()
                        press(".overview-menu summary")
                        panel=page.locator(".overview-menu-panel")
                        expect(panel).to_be_visible()
                        r=panel.bounding_box()
                        assert r and r["x"] >= 0 and r["x"] + r["width"] <= width+.1, (width,r)
                        expect(panel.locator('a[href="/guide"]')).to_be_visible()
                        page.keyboard.press("Escape")
                        expect(panel).not_to_be_visible()
                    else:
                        expect(page.locator(".overview-menu summary")).not_to_be_visible()
                        assert page.locator(".nav-inner .wide-nav:visible").count() == 3
                    if touch:
                        for target in page.locator(".nav-inner .nav-cta,.nav-inner .login-link").all():
                            b=target.bounding_box()
                            assert b and b["height"]>=43.9 and b["width"]>=43.9

                if name == "home":
                    box = page.locator(".hero-actions a").evaluate_all("nodes=>nodes.map(e=>{let r=e.getBoundingClientRect();return [r.top,r.height]})")
                    assert len(box)==2 and abs(box[0][0]-box[1][0])<.5 and abs(box[0][1]-box[1][1])<.5, (width,box)
                    if height<=540:
                        assert max(a[0]+a[1] for a in box)<=height-12,(width,box)
                    if width<=390:
                        orphans=page.evaluate("""()=>[...document.querySelectorAll('.overview-heading h2,.proof h2,.getting-started h2')].map(e=>{
                          let w=document.createTreeWalker(e,NodeFilter.SHOW_TEXT),ln=new Map();
                          while(w.nextNode()){const n=w.currentNode;for(let i=0;i<n.length;i++){let r=document.createRange();r.setStart(n,i);r.setEnd(n,i+1);for(let b of r.getClientRects()) if(b.width>0){let y=Math.round(b.y);ln.set(y,(ln.get(y)||'')+n.data[i]);}}}
                          return [...ln.values()];
                        }).filter(lines=>lines.length>1 && lines.at(-1).length<=2)""")
                        assert not orphans, (width,orphans)
                    if touch and 761 <= width <= 900 and height>width:
                        bounds=page.evaluate("""()=>['.hero-copy','.product-preview'].map(s=>{let r=document.querySelector(s).getBoundingClientRect();return [r.left,r.right]})""")
                        assert abs(bounds[0][0]-bounds[1][0])<.5, (width,bounds)
                    img=page.locator(".proof-media img")
                    page.wait_for_function("()=>document.querySelector('.proof-media img').complete")
                    current_src=img.evaluate("e=>e.currentSrc")
                    mobile_media=width<=760 or (width<=960 and height<=540)
                    tablet_media=761<=width<=900 and height>width
                    expected_media="service-sheet-phone.webp" if mobile_media else "service-workspace-tablet.webp" if tablet_media else "service-workspace.webp"
                    assert current_src.endswith(expected_media),(width,current_src)
                    if tablet_media:
                        rects=page.evaluate("""()=>['.proof-copy','.proof-media'].map(s=>{let r=document.querySelector(s).getBoundingClientRect();return [r.left,r.right]})""")
                        assert abs(rects[0][0]-rects[1][0])<.5 and abs(rects[0][1]-rects[1][1])<.5,(width,rects)
                    cards=page.locator(".own-grid article a").evaluate_all("els=>els.map(e=>e.getBoundingClientRect().bottom)")
                    if width>=1000:
                        assert max(cards)-min(cards)<1,(width,cards)
                    press("#scene-tab-1")
                    expect(page.locator("#scene-tab-1")).to_have_attribute("aria-selected","true")
                elif name=="demo":
                    sizes=page.locator(".workspace-tabs button").evaluate_all("nodes=>nodes.map(e=>e.getBoundingClientRect().width)")
                    total=page.locator(".workspace-tabs").evaluate("e=>e.clientWidth")
                    assert len(sizes)==4 and max(sizes)-min(sizes)<.5 and abs(sum(sizes)-total)<2,(width,sizes,total)
                    press("#tab-service-kit")
                    expect(page.locator("#tab-service-kit")).to_have_attribute("aria-selected","true")
                    page.locator("#sample-kit-note").fill("检查镜头")
                    press("#tab-history")
                    press("#tab-service-kit")
                    assert page.locator("#sample-kit-note").input_value()=="检查镜头"
                elif name=="guide":
                    axes=page.locator(".guide-index-number").evaluate_all("nodes=>nodes.map(e=>e.getBoundingClientRect().left)")
                    expected_columns=2 if width<=760 else 1
                    assert len(axes)==7 and len(set(round(x,1) for x in axes))==expected_columns, (width,axes)
                    for a in page.locator(".guide-index nav a").all():
                        if touch:
                            b=a.bounding_box()
                            assert b and b["height"]>=43.9,(width,b)
                if dest:
                    page.screenshot(path=dest/f"{width}-{height}-{name}.png",animations="allow",scale="css")
            spread=max(a["logoX"] for a in titles.values())-min(a["logoX"] for a in titles.values())
            assert spread<=1, (width,titles)
            assert not errors,(width,errors)
            report.append({"viewport":[width,height],"headers":titles})
            if dest:
                (dest/"alignment.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
            print(f"PASS · {width}×{height}: public header axes, action baselines and task layout",flush=True)
        finally:
            ctx.close()


if __name__=="__main__":
    artifact=os.environ.get("FOLIORILL_TEST_ARTIFACTS")
    dest=Path(artifact) if artifact else None
    if dest: dest.mkdir(parents=True,exist_ok=True)
    engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
    executable=os.environ.get("CHROMIUM_EXECUTABLE") if engine=="chromium" else None
    with isolated_server() as origin,sync_playwright() as runtime:
        with getattr(runtime,engine).launch(**({"executable_path":executable} if executable else {})) as browser:
            check(browser,origin,dest)
