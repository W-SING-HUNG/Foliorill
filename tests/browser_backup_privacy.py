"""A logged-out old backup tab loses its generated file even when network recheck fails."""
import os
import time
from playwright.sync_api import expect,sync_playwright
from browser_workspace import isolated_server

def verify(browser,origin):
    c=browser.new_context(locale="zh-CN")
    # Exercise the cross-tab fallback rather than relying on BroadcastChannel.
    c.add_init_script("Object.defineProperty(window,'BroadcastChannel',{value:undefined})")
    p=c.new_page()
    p.goto(origin+"/register")
    p.locator("[name=name]").fill("私人物品");p.locator("[name=email]").fill("privacy@example.test");p.locator("[name=password]").fill("Long amber sun and leaf 2037!")
    p.locator("#gate-form [type=submit]").click();p.locator("#finish-key input").check();p.locator("#finish-key [type=submit]").click()
    expect(p.locator("h1")).to_have_text("我的物品")
    c.request.post(origin+"/api/items",data={"name":"私有物品"})
    p.goto(origin+"/backup");expect(p.locator("#owner-email")).to_have_text("privacy@example.test")
    p.locator("#export-button").click();expect(p.locator("#save-backup")).to_be_visible();old=p.locator("#save-backup").get_attribute("href")
    assert old.startswith("blob:")
    q=c.new_page();q.goto(origin+"/account");expect(q.locator("#logout")).to_be_visible()
    # Retain a real successful response for the old account, then sign out
    # while it is still in flight. A late response cannot reveal that account.
    delayed=[]
    def hold_inventory(route):
        response=route.fetch()
        delayed.append((route,response))
    p.route("**/api/items",hold_inventory)
    c.set_offline(True);expect(p.locator("#retry-inventory")).to_be_visible()
    c.set_offline(False)
    deadline=time.monotonic()+5
    while not delayed and time.monotonic()<deadline:p.wait_for_timeout(25)
    assert len(delayed)==1 and delayed[0][1].ok
    expect(p.locator("#inventory-note")).to_contain_text("正在核对账户资料")
    p.route("**/api/auth/me",lambda route:route.abort("failed"))
    q.locator("#logout").click()
    expect(p.locator("#backup-page")).to_be_hidden();expect(p.locator("#loading")).to_contain_text("登录状态已改变")
    p.unroute("**/api/items",hold_inventory)
    for route,response in delayed:
        try:route.fulfill(response=response)
        except Exception:route.fallback()
    expect(p.locator("#backup-page")).to_be_hidden()
    expect(p.locator("#owner-email")).to_have_text("")
    expect(p.locator("#active-count")).to_have_text("")
    expect(p.locator("#inventory-note")).to_have_text("")
    assert p.locator("#save-backup").get_attribute("href") is None
    assert p.evaluate("(url)=>fetch(url).then(()=>false,()=>true)",old)
    expect(p.locator("#restore-preview")).to_be_hidden()
    c.close()
    print("PASS · shared storage logout fallback immediately revokes private download URL; failed identity or late successful inventory response cannot expose old account")

if __name__=="__main__":
    with isolated_server() as origin,sync_playwright() as pw:
        engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
        if engine not in ("chromium","webkit"):
            raise ValueError(f"Unsupported backup privacy browser: {engine}")
        exe=os.environ.get({"chromium":"CHROMIUM_EXECUTABLE","webkit":"WEBKIT_EXECUTABLE"}[engine])
        browser=getattr(pw,engine).launch(headless=True,**({"executable_path":exe} if exe else {}))
        assert browser.browser_type.name==engine, (engine,browser.browser_type.name)
        print(f"Backup privacy: {browser.browser_type.name} {browser.version}",flush=True)
        try:verify(browser,origin)
        finally:browser.close()
