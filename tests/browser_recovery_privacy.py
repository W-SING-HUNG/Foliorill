"""Browser checks for one-time recovery keys when an account changes in another tab."""
import os
import re
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server

KEY = re.compile(r"FR-(?:[A-Z2-7]{4}-){7}[A-Z2-7]{4}")
PASSWORD = "Example-words-for-recovery-82"


def fill_new(page, base, email):
    page.goto(base + "/register")
    page.get_by_label("怎么称呼你").fill("示例物主")
    page.get_by_label("邮箱", exact=True).fill(email)
    page.get_by_label("密码", exact=True).fill(PASSWORD)
    page.get_by_role("button", name="创建账户").click()
    expect(page.locator("#recovery-key")).to_have_text(KEY)


def login(page, base, email, password=PASSWORD):
    page.goto(base + "/login")
    page.get_by_label("邮箱", exact=True).fill(email)
    page.get_by_label("密码", exact=True).fill(password)
    page.get_by_role("button", name="登录", exact=True).click()
    expect(page.get_by_role("heading", name="我的物品", exact=True)).to_be_visible()


def check(browser, base):
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, locale="zh-CN", accept_downloads=True)
    errors = []
    key, other = ctx.new_page(), ctx.new_page()
    for pg in (key, other):
        pg.on("pageerror", lambda err: errors.append(str(err)))
    address = f"account-{uuid4().hex[:10]}@example.test"
    # Open both sign-in screens before another tab establishes its account.
    stale_login, stale_register = ctx.new_page(), ctx.new_page()
    stale_login.goto(base+"/login");stale_register.goto(base+"/register")
    stale_login.get_by_label("邮箱",exact=True).fill(address)
    stale_login.get_by_label("密码",exact=True).fill(PASSWORD)
    stale_register.get_by_label("邮箱",exact=True).fill("unused@example.test")
    stale_register.get_by_label("怎么称呼你").fill("另一份表单")
    stale_register.get_by_label("密码",exact=True).fill(PASSWORD)
    fill_new(key, base, address)
    for old, button, endpoint in [(stale_login,"登录","login"),(stale_register,"创建账户","register")]:
        with old.expect_response(lambda r:r.url.endswith("/api/auth/"+endpoint)) as response:
            old.get_by_role("button",name=button,exact=True).click()
        assert response.value.status==409
        expect(old.get_by_role("heading",name="这个浏览器已登录")).to_be_visible()
        assert ctx.request.get(base+"/api/auth/me").json()["user"]["email"]==address
        old.close()
    print("PASS · 旧登录/注册页不会替换另一个标签建立的账户")
    # A normal download is usable, with the complete owner email and one-time code.
    secret = key.locator("#recovery-key").text_content()
    with key.expect_download() as download:
        key.get_by_role("button", name="下载密钥").click()
    document = Path(download.value.path()).read_text(encoding="utf-8")
    assert address in document and secret in document
    # The same account can return from another tab, including after a temporary network loss.
    key.route("**/api/auth/me", lambda route: route.abort("internetdisconnected"))
    key.get_by_role("button", name="下载密钥").click()
    expect(key.locator("#recovery-key")).to_have_text("")
    expect(key.get_by_role("button", name="复制密钥")).to_be_disabled()
    key.unroute("**/api/auth/me")
    key.get_by_role("button", name="重新显示密钥").click()
    expect(key.locator("#recovery-key")).to_have_text(KEY)
    assert key.locator("#recovery-key").text_content() == secret
    print("PASS · 正常下载和网络恢复；离线时隐藏密钥、暂停复制与下载")
    # Real sign-out in a separate tab automatically retires this registration card.
    other.goto(base + "/account")
    other.get_by_role("button", name="退出登录").click()
    expect(key.get_by_role("heading", name="密钥页面已关闭")).to_be_visible()
    assert not key.locator("#recovery-key").count()
    # Resetting a password signs out every session. Its fresh key must still be usable.
    key.goto(base+"/login?mode=recover")
    key.get_by_label("邮箱", exact=True).fill(address)
    key.get_by_label("恢复密钥", exact=True).fill(secret)
    key.get_by_label("新密码", exact=True).fill(PASSWORD+"-changed")
    key.get_by_role("button", name="重设密码").click()
    expect(key.locator("#recovery-key")).to_have_text(KEY)
    assert key.locator("#recovery-key").text_content() != secret
    # Another account signing in must not inherit the old owner's display/download.
    second = f"second-{uuid4().hex[:10]}@example.test"
    fill_new(other, base, second)
    expect(key.get_by_role("heading", name="密钥页面已关闭")).to_be_visible()
    expect(key.get_by_role("button", name="复制密钥")).to_have_count(0)
    assert other.locator("#recovery-key").text_content() != secret
    print("PASS · 跨标签退出、恢复后换账号，上一账户的密钥页面自动关闭")
    # A new key generated for the SAME account also retires its former key card.
    key.goto(base+"/account")
    key.get_by_text("更新恢复密钥", exact=True).click()
    key.locator("#rotate-password").fill(PASSWORD)
    key.get_by_role("button", name="生成新密钥").click()
    expect(key.locator("#recovery-key")).to_have_text(KEY)
    expect(other.get_by_role("heading", name="密钥页面已关闭")).to_be_visible()
    assert not errors, errors
    print("PASS · 同账户更新恢复密钥后，旧卡不再显示；无页面脚本错误")
    ctx.close()

def check_delayed_reset(browser, base):
    """An old reset response must not erase a newer account's cookie."""
    ctx=browser.new_context(locale="zh-CN")
    first=f"delay-first-{uuid4().hex[:8]}@example.test"
    second=f"delay-second-{uuid4().hex[:8]}@example.test"
    def register(address):
        result=ctx.request.post(base+"/api/auth/register",data={"name":"示例用户","email":address,"password":PASSWORD})
        assert result.status==201
        ctx.request.post(base+"/api/auth/logout")
        return result.json()
    old=register(first);current=register(second)
    reset,login_page=ctx.new_page(),ctx.new_page()
    reset.goto(base+"/login?mode=recover")
    reset.get_by_label("邮箱",exact=True).fill(first)
    reset.get_by_label("恢复密钥",exact=True).fill(old["recovery_code"])
    reset.get_by_label("新密码",exact=True).fill(PASSWORD+"-new")
    responses=[]
    reset.route("**/api/auth/recover",lambda route:responses.append((route,route.fetch())))
    reset.get_by_role("button",name="重设密码",exact=True).click()
    for _ in range(100):
        if responses:break
        reset.wait_for_timeout(75)
    assert responses, "恢复接口未响应"
    route,response=responses[0]
    assert response.status==200 and "set-cookie" not in response.headers
    login(login_page,base,second)
    assert ctx.request.get(base+"/api/auth/me").json()["user"]["id"]==current["user"]["id"]
    route.fulfill(response=response)
    expect(reset.get_by_role("heading",name="密钥页面已关闭")).to_be_visible()
    expect(reset.locator("#recovery-key")).to_have_count(0)
    expect(login_page.get_by_role("heading",name="我的物品",exact=True)).to_be_visible()
    assert ctx.request.get(base+"/api/auth/me").json()["user"]["id"]==current["user"]["id"]
    print("PASS · 延迟到达的旧恢复密钥响应不会退出随后登录的另一账户")
    ctx.close()




if __name__ == "__main__":
    with isolated_server() as base, sync_playwright() as runtime:
        options = {"executable_path": os.environ["CHROMIUM_EXECUTABLE"]} if os.environ.get("CHROMIUM_EXECUTABLE") else {}
        with runtime.chromium.launch(**options) as browser:
            check(browser, base)
            check_delayed_reset(browser, base)
