"""Account setup and email recovery through an isolated SMTP mailbox and browser."""
import os
from pathlib import Path
import re
import socketserver
import sys
import threading
import time
from unittest.mock import patch
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server, ROOT
sys.path.insert(0,str(ROOT))
from test_auth_mail import Inbox

PASSWORD = "Cedar and paper account 8831"
NEW_PASSWORD = "New account password with cedar 760!"
KEY = re.compile(r"FR-(?:[A-Z2-7]{4}-){7}[A-Z2-7]{4}")


def wait_message(server, count):
    deadline = time.monotonic()+10
    while len(server.messages)<count and time.monotonic()<deadline:
        time.sleep(.03)
    assert len(server.messages)>=count,"本机测试邮件未到达"
    return server.messages[count-1]


def code_from(message):
    return re.search("验证码是：([A-Z2-9]{10})",message.get_content()).group(1)


def capture(page, filename):
    if directory:=os.getenv("FOLIORILL_ACCOUNT_ARTIFACTS"):
        path=Path(directory);path.mkdir(parents=True,exist_ok=True)
        page.wait_for_timeout(750)
        page.screenshot(path=path/filename,full_page=True,animations="disabled")


def exercise(browser,base,server):
    ctx=browser.new_context(viewport={"width":390,"height":844},locale="zh-CN")
    page=ctx.new_page();errors=[]
    page.on("pageerror",lambda err:errors.append(str(err)))
    address=f"owner-{uuid4().hex[:8]}@example.test"
    page.goto(base+"/register")
    page.get_by_label("怎么称呼你").fill("示例账户")
    page.get_by_label("邮箱",exact=True).fill(address)
    page.get_by_role("button",name="发送验证码",exact=True).click()
    msg=wait_message(server,1)
    assert str(msg["To"])==address
    page.get_by_label("邮箱验证码",exact=True).fill(code_from(msg))
    page.get_by_label("密码",exact=True).fill(PASSWORD)
    page.get_by_role("button",name="创建账户",exact=True).click()
    expect(page.locator("#recovery-key")).to_have_text(KEY)
    original=page.locator("#recovery-key").text_content()
    page.locator("#finish-key input").check()
    page.locator("#finish-key [type=submit]").click()
    expect(page).to_have_url(re.compile("/app$"))
    item=ctx.request.post(base+"/api/items",data={"name":"找回账户后仍在的示例档案"}).json()["item"]
    owner=ctx.request.get(base+"/api/auth/me").json()["user"]["id"]
    other=browser.new_context(locale="zh-CN")
    assert other.request.post(base+"/api/auth/login",data={"email":address,"password":PASSWORD}).status==200
    page.goto(base+"/account")
    expect(page.locator("#recovery-method-note")).to_contain_text("邮箱验证码或恢复密钥")
    expect(page.locator("#verification-status")).to_have_text("邮箱已验证")
    expect(page.locator("#data-settings a[href='/backup']").first).to_be_visible()
    for width in (320,390,768,1024,1440):
        page.set_viewport_size({"width":width,"height":900})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1"),f"账户设置 {width}px 横向溢出"
        if width>=1024:
            expect(page.locator(".workspace-rail a[href='/account']")).to_have_attribute("aria-current","page")
            expect(page.locator(".workspace-rail")).to_be_visible()
        else:
            expect(page.locator(".workspace-menu summary")).to_be_visible()
        if width in (390,1440):capture(page,f"account-verified-{width}.png")
    page.set_viewport_size({"width":390,"height":844})
    page.get_by_role("button",name="退出登录",exact=True).click()
    expect(page.get_by_role("button",name="登录",exact=True)).to_be_visible()
    page.get_by_role("link",name="忘记密码？").click()
    expect(page.get_by_role("heading",name="找回账户")).to_be_visible()
    expect(page.locator(".recovery-methods a[aria-current=page]")).to_have_text("邮箱验证码")
    # Both real recovery methods remain available; the key route needs no SMTP.
    page.get_by_role("link",name="恢复密钥",exact=True).click()
    expect(page.get_by_label("恢复密钥",exact=True)).to_be_visible()
    page.get_by_role("link",name="邮箱验证码",exact=True).click()
    page.get_by_label("邮箱",exact=True).fill(address)
    page.get_by_role("button",name="发送验证码",exact=True).click()
    reset_mail=wait_message(server,2)
    assert str(reset_mail["To"])==address and "重设密码" in str(reset_mail["Subject"])
    expect(page.locator("[data-mail-status]")).to_contain_text("验证码已请求")
    # Capture only sanitized form state; never capture the code or new password.
    for width in (320,390,768,1024,1440):
        page.set_viewport_size({"width":width,"height":900})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1"),f"邮箱找回 {width}px 横向溢出"
        if width in (390,1440):capture(page,f"email-recovery-{width}.png")
    page.set_viewport_size({"width":390,"height":844})
    page.get_by_label("邮箱验证码",exact=True).fill("ZZZZ2222ZZ")
    page.get_by_label("新密码",exact=True).fill(NEW_PASSWORD)
    page.get_by_role("button",name="重设密码",exact=True).click()
    expect(page.locator("#gate-form [data-msg]")).to_contain_text("验证码无效")
    expect(page.locator("#gate-form [data-msg]")).to_be_focused()
    page.get_by_label("邮箱验证码",exact=True).fill(code_from(reset_mail))
    page.get_by_role("button",name="重设密码",exact=True).click()
    expect(page.locator("#recovery-key")).to_have_text(KEY)
    assert page.locator("#recovery-key").text_content()!=original
    reset_notice=wait_message(server,3)
    assert "密码已重设" in str(reset_notice["Subject"])
    assert NEW_PASSWORD not in reset_notice.get_content()
    assert other.request.get(base+"/api/auth/me").status==401
    assert ctx.request.get(base+"/api/auth/me").status==401
    page.locator("#finish-key input").check()
    page.locator("#finish-key [type=submit]").click()
    expect(page.get_by_role("button",name="登录",exact=True)).to_be_visible()
    page.get_by_label("邮箱",exact=True).fill(address)
    page.get_by_label("密码",exact=True).fill(NEW_PASSWORD)
    page.get_by_role("button",name="登录",exact=True).click()
    expect(page).to_have_url(re.compile("/app$"))
    assert ctx.request.get(base+"/api/auth/me").json()["user"]["id"]==owner
    assert ctx.request.get(base+"/api/items/"+item["id"]).json()["item"]["name"]=="找回账户后仍在的示例档案"
    print("PASS · 本机SMTP注册验证、账户设置、五屏宽、两种找回方式、错误焦点、密码重设通知、会话撤销和档案完整")
    # Generate a second verified account. Retain the first reset response until
    # the second account has signed in, then verify its session is untouched.
    ctx.request.post(base+"/api/auth/logout")
    different=f"new-owner-{uuid4().hex[:8]}@example.test"
    count=len(server.messages)+1
    send=ctx.request.post(base+"/api/auth/email-code",data={"email":different});assert send.status==200
    reg=ctx.request.post(base+"/api/auth/register",data={"name":"另一示例账户","email":different,"password":PASSWORD,
        "challenge_id":send.json()["challenge_id"],"email_code":code_from(wait_message(server,count))})
    assert reg.status==201;different_id=reg.json()["user"]["id"]
    ctx.request.post(base+"/api/auth/logout")
    page.goto(base+"/login?mode=recover")
    page.get_by_label("邮箱",exact=True).fill(address)
    count=len(server.messages)+1
    page.get_by_role("button",name="发送验证码",exact=True).click()
    page.get_by_label("邮箱验证码",exact=True).fill(code_from(wait_message(server,count)))
    page.get_by_label("新密码",exact=True).fill(NEW_PASSWORD+"-after")
    held=[]
    page.route("**/api/auth/recover-email/complete",lambda route:held.append((route,route.fetch())))
    page.get_by_role("button",name="重设密码",exact=True).click()
    for _ in range(100):
        if held:break
        page.wait_for_timeout(75)
    assert held
    route,response=held[0];assert response.status==200 and "set-cookie" not in response.headers
    newer=ctx.new_page();newer.goto(base+"/login")
    newer.get_by_label("邮箱",exact=True).fill(different);newer.get_by_label("密码",exact=True).fill(PASSWORD)
    newer.get_by_role("button",name="登录",exact=True).click()
    expect(newer).to_have_url(re.compile("/app$"))
    route.fulfill(response=response)
    expect(page.get_by_role("heading",name="密钥页面已关闭")).to_be_visible()
    expect(page.locator("#recovery-key")).to_have_count(0)
    assert ctx.request.get(base+"/api/auth/me").json()["user"]["id"]==different_id
    expect(newer.get_by_role("heading",name="我的物品",exact=True)).to_be_visible()
    print("PASS · 延迟到达的邮箱找回响应不会退出随后登录的另一账户")
    assert not errors,errors
    ctx.close();other.close()


if __name__=="__main__":
    with socketserver.ThreadingTCPServer(("127.0.0.1",0),Inbox) as server:
        server.daemon_threads=True;server.messages=[]
        thread=threading.Thread(target=server.serve_forever,kwargs={"poll_interval":.03},daemon=True);thread.start()
        config={"FOLIORILL_VERIFY_EMAIL":"1","FOLIORILL_SMTP_MODE":"loopback","FOLIORILL_SMTP_HOST":"127.0.0.1",
                "FOLIORILL_SMTP_PORT":str(server.server_address[1]),"FOLIORILL_SMTP_FROM":"accounts@example.test",
                "FOLIORILL_SMTP_USER":"","FOLIORILL_SMTP_PASSWORD":""}
        try:
            with patch.dict(os.environ,config), isolated_server() as base,sync_playwright() as runtime:
                opts={"executable_path":os.environ["CHROMIUM_EXECUTABLE"]} if os.environ.get("CHROMIUM_EXECUTABLE") else {}
                with runtime.chromium.launch(**opts) as browser:
                    exercise(browser,base,server)
        finally:
            server.shutdown();thread.join(2)
