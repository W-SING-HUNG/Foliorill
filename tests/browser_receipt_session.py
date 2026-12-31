"""A signed-out workspace drops original files selected in another open page."""
import os

from playwright.sync_api import expect, sync_playwright

from browser_receipt_intake import files, setup
from browser_pdf_proof import run as check_pdf_originals
from browser_workspace import isolated_server


def check(browser, origin, mode):
    context = browser.new_context(viewport={"width": 820, "height": 1000}, locale="zh-CN")
    try:
        closed = "Object.defineProperty(window, 'BroadcastChannel', {value: undefined})"
        if mode == "storage":
            context.add_init_script(closed)
        item = setup(context, origin)
        observer = context.new_page()
        observer.goto(origin + "/guide")
        observer.evaluate("""async () => {
          window.notices = [];
          (await import('/assets/account-sync.js')).onAccountChange(v => window.notices.push(v));
        }""")
        work, account = context.new_page(), context.new_page()
        if mode == "mixed":
            work.add_init_script(closed)
        work.goto(origin + "/app#item/" + item["id"])
        work.get_by_role("button", name="保存购买凭证").click()
        fixture = files()[1]
        work.locator('input[type="file"]').set_input_files([fixture])
        expect(work.locator(".intake-row")).to_have_count(1)
        expect(work.locator(".intake-file")).to_contain_text(fixture["name"])
        account.goto(origin + "/account")
        account.get_by_role("button", name="退出登录").click()
        expect(account.get_by_role("button", name="登录", exact=True)).to_be_visible()
        assert context.request.get(origin + "/api/auth/me").status == 401
        expect(work.locator(".intake-row")).to_have_count(0)
        observer.wait_for_function("window.notices.includes('logout')")
        assert observer.evaluate("window.notices.filter(x => x === 'logout').length") == 1

        expect(work.get_by_text(fixture["name"], exact=True)).to_have_count(0)
        expect(work.get_by_role("heading", name="请重新打开物品库")).to_be_visible()
        second = setup(context, origin)
        work.get_by_role("link", name="打开当前物品库").click()
        expect(work.locator("main")).to_contain_text(second["name"])
        work.goto(origin + "/app#item/" + second["id"])
        expect(work.get_by_role("button", name="保存购买凭证")).to_be_visible()
        assert not context.request.get(origin + "/api/items/" + second["id"]).json()["item"]["attachments"]
        expect(work.get_by_text(fixture["name"], exact=True)).to_have_count(0)
    finally:
        context.close()


if __name__ == "__main__":
    engine = os.environ.get("FOLIORILL_BROWSER", os.environ.get("FOLIORILL_BROWSER_ENGINE", "chromium"))
    executable = os.environ.get("WEBKIT_EXECUTABLE" if engine == "webkit" else "CHROMIUM_EXECUTABLE")
    with isolated_server() as origin, sync_playwright() as pw:
        browser = getattr(pw, engine).launch(headless=True, **({"executable_path": executable} if executable else {}))
        try:
            for mode in ("native", "storage", "mixed"):
                check(browser, origin, mode)
            with isolated_server() as receipts_origin:
                for width in (390, 820, 1440):
                    check_pdf_originals(browser, receipts_origin, width)
        finally:
            browser.close()
    print("PASS: selected originals are cleared after sign-out in all notification modes")
