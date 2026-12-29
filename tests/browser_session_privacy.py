"""Verify account changes also reach other visible workspaces, with resumable imports."""
import os
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server
from browser_recovery_privacy import fill_new, login

PASSWORD = "Example-words-for-recovery-82"


def exercise(browser, base, *, fallback=False):
    ctx = browser.new_context(viewport={"width": 1100, "height": 900}, locale="zh-CN")
    if fallback:
        ctx.add_init_script("Object.defineProperty(window, 'BroadcastChannel',{value:undefined})")
    errors = []
    name = f"parallel-{uuid4().hex[:10]}@example.test"
    result = ctx.request.post(base + "/api/auth/register", data={
        "name": "示例账户", "email": name, "password": PASSWORD,
    })
    assert result.status == 201, result.text()
    owner = result.json()["user"]["id"]
    item = ctx.request.post(base + "/api/items", data={
        "name": "示例档案", "serial": "DEMO-SERIAL-8934", "notes": "仅本人查看的示例记录",
    }).json()["item"]
    work, importer, account, settings = [ctx.new_page() for _ in range(4)]
    for page in (work, importer, account, settings):
        page.on("pageerror", lambda error: errors.append(str(error)))
    work.goto(base + "/app#item/" + item["id"])
    expect(work.get_by_text("仅本人查看的示例记录", exact=True)).to_be_visible()
    importer.goto(base + "/import")
    importer.locator("#paste").fill("物品名称,备注\n示例导入草稿,仅本人查看的表格")
    importer.locator("#preview").click()
    expect(importer.locator("#rows")).to_contain_text("示例导入草稿")
    # All three pages may be simultaneously visible in separate windows.
    account.goto(base + "/account")
    settings.goto(base + "/account")
    expect(settings.locator("#owner-email")).to_have_text(name)
    # A second settings page is waiting for a network response when logout occurs.
    pending=[]
    settings.route("**/api/auth/profile", lambda route: pending.append(route))
    settings.locator("#profile-name").fill("尚未提交的新称呼")
    settings.get_by_role("button",name="保存称呼").click()
    for _ in range(30):
        if pending: break
        settings.wait_for_timeout(100)
    assert pending, "模拟中的资料更新未发出"
    # An active dialog contains an additional unsaved edit.
    importer.locator("#rows").get_by_role("button").first.click()
    importer.locator("#edit [name=notes]").fill("尚未保存的表格编辑")
    expect(importer.locator("#edit")).to_be_visible()
    work.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    importer.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    account.get_by_role("button", name="退出登录").click()
    expect(account.get_by_role("button", name="登录", exact=True)).to_be_visible()
    assert ctx.request.get(base + "/api/auth/me").status == 401
    expect(settings.get_by_role("heading",name="登录已结束")).to_be_visible()
    expect(settings.locator("#owner-email")).to_have_count(0)
    expect(settings.locator("#profile-name")).to_have_count(0)
    pending[0].abort("internetdisconnected")
    expect(work.get_by_text("仅本人查看的示例记录", exact=True)).to_have_count(0)
    expect(work.get_by_role("heading", name="请重新打开物品库")).to_be_visible()
    assert "示例档案" not in work.title()
    expect(importer.locator("#review")).not_to_be_visible()
    expect(importer.locator("#input")).not_to_be_visible()
    expect(importer.locator("#edit")).not_to_be_visible()
    expect(importer.get_by_role("link", name="重新登录")).to_be_visible()
    # A fresh session for the same owner restores the private draft and open editor.
    login(account, base, name)
    expect(importer.locator("#review")).to_be_visible()
    expect(importer.locator("#edit")).to_be_visible()
    expect(importer.locator("#edit [name=notes]")).to_have_value("尚未保存的表格编辑")
    importer.locator("#edit-form [type=submit]").click()
    expect(importer.locator("#edit")).not_to_be_visible()
    expect(importer.locator("#rows")).to_contain_text("示例导入草稿")
    importer.locator("#save").click()
    expect(importer.locator("#done")).to_be_visible()
    old_items = ctx.request.get(base + "/api/items").json()["items"]
    restored = next(x for x in old_items if x["name"] == "示例导入草稿")
    detail = ctx.request.get(base+"/api/items/"+restored["id"]).json()["item"]
    assert detail["notes"] == "尚未保存的表格编辑"
    print("PASS ·", "存储通知后备" if fallback else "跨页会话通知", "：退出即时关闭工作台、遮住导入；同账户恢复未保存编辑并正常写入")
    importer.locator("#again").click()
    importer.locator("#paste").fill("物品名称,备注\n另一个私人草稿,示例保留")
    importer.locator("#preview").click()
    expect(importer.locator("#rows")).to_contain_text("另一个私人草稿")
    account.goto(base + "/account")
    account.get_by_role("button", name="退出登录").click()
    expect(importer.locator("#review")).not_to_be_visible()
    expect(account.get_by_role("button", name="登录", exact=True)).to_be_visible()
    second = f"second-{uuid4().hex[:10]}@example.test"
    fill_new(account, base, second)
    expect(importer.locator("#notice")).to_contain_text("登录账户已更换")
    expect(importer.locator("#rows")).to_be_empty()
    expect(importer.locator("#paste")).to_have_value("")
    expect(importer.locator("#save")).to_be_disabled()
    assert not importer.locator("#edit").is_visible()
    new = ctx.request.get(base+"/api/auth/me").json()["user"]
    assert new["id"] != owner
    assert ctx.request.get(base+"/api/items").json()["items"] == []
    assert ctx.request.get(base+"/api/items/"+restored["id"]).status == 404
    assert not errors, errors
    print("PASS · 换账户清除旧草稿，新账户仍为空且无法访问上一账户档案")
    ctx.close()


if __name__ == "__main__":
    with isolated_server() as base, sync_playwright() as runtime:
        options = {"executable_path": os.environ["CHROMIUM_EXECUTABLE"]} if os.environ.get("CHROMIUM_EXECUTABLE") else {}
        with runtime.chromium.launch(**options) as browser:
            exercise(browser, base)
            exercise(browser, base, fallback=True)
