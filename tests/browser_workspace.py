"""Optional Chromium acceptance test. See docs/browser-checks.md."""

from __future__ import annotations

import io
import os
import socket
import subprocess
import sys
import tempfile
import time
import zipfile
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from urllib.request import urlopen
from uuid import uuid4

from PIL import Image

try:
    from playwright.sync_api import Page, expect, sync_playwright
except ImportError:
    sync_playwright = None


ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = os.environ.get("FOLIORILL_TEST_ARTIFACTS")


@contextmanager
def isolated_server(*,application="app.main:app",extra_env=None):
    """Start a local server on an ephemeral port with an empty temporary database."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    origin = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory(prefix="foliorill-browser-") as data:
        env = {
            **os.environ,
            "FOLIORILL_DATA": data,
            "FOLIORILL_PUBLIC_ORIGIN": origin,
            "FOLIORILL_SECURE_COOKIES": "0",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        if extra_env:env.update(extra_env)
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", application, "--host", "127.0.0.1",
             "--port", port, "--log-level", "warning"],
            cwd=ROOT,
            env=env,
        )
        try:
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                if server.poll() is not None:
                    raise RuntimeError("测试服务未能启动。")
                try:
                    if urlopen(f"{origin}/api/health", timeout=0.5).status == 200:
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("测试服务未能按时启动。")
            yield origin
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


def screenshot(page: Page, filename: str) -> None:
    if ARTIFACTS:
        target = Path(ARTIFACTS)
        target.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=target / filename, full_page="calendar" not in filename, animations="disabled")


VIEWPORTS = [320, 390, 768, 1024, 1440]


def check_viewports(page: Page, surface: str) -> None:
    """Verify layout width on the current page, then restore the desktop viewport."""
    for width in VIEWPORTS:
        page.set_viewport_size({"width": width, "height": 900})
        assert page.evaluate(
            "document.documentElement.scrollWidth <= innerWidth + 1"
        ), f"{surface} 在 {width}px 出现横向溢出"
        if width == 390:
            screenshot(page, f"{surface}-mobile.png")
    page.set_viewport_size({"width": 1440, "height": 980})


def act(page: Page, name: str) -> None:
    page.locator(f'[data-act="{name}"]').first.click()


def save(page: Page) -> None:
    page.locator("#modal-form [type=submit]").click()


def test_browser(browser, origin: str) -> None:
    ctx = browser.new_context(viewport={"width": 1440, "height": 980}, locale="zh-CN")
    page = ctx.new_page()
    page.add_init_script("""(() => {
      window.motionCalls = 0;
      const native = Element.prototype.animate;
      Element.prototype.animate = function(frames, options) {
        window.motionCalls++;
        return native.call(this, frames, options);
      };
    })();""")
    page.set_default_timeout(12000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    page.goto(origin)
    expect(page.locator("h1").first).to_be_visible()
    check_viewports(page, "home")
    page.locator('a[href="/login"]').first.click()
    expect(page.get_by_role("heading", name="欢迎回来")).to_be_visible()
    check_viewports(page, "login")
    page.locator('a[href="/register"]').first.click()
    expect(page.locator("#gate-form")).to_be_visible()
    check_viewports(page, "register")
    page.locator("[name=name]").fill("示例账户")
    page.locator("[name=email]").fill(f"sample-{uuid4().hex[:12]}@example.test")
    page.locator("[name=password]").fill(f"Example-{uuid4().hex}")
    page.locator("#gate-form [type=submit]").click()
    expect(page.locator("#finish-key")).to_be_visible()
    # Do not save screenshots of the recovery secret.
    for width in VIEWPORTS:
        page.set_viewport_size({"width": width, "height": 900})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    page.set_viewport_size({"width": 1440, "height": 980})
    page.locator("#finish-key input").check()
    page.locator("#finish-key [type=submit]").click()
    expect(page.locator("h1")).to_have_text("我的物品")
    assert page.evaluate("window.motionCalls") > 0, "视图进入应触发真实原生动画"
    screenshot(page, "workspace-empty.png")
    check_viewports(page, "workspace-empty")
    print("PASS · 创建账户、保存恢复方式、进入空物品库")

    act(page, "add")
    form = page.locator("#modal-form")
    form.locator("[name=name]").fill("半格胶片相机")
    form.locator("[name=category]").select_option(label="数码电子")
    form.locator("[name=brand]").fill("溪谷")
    form.locator("[name=model]").fill("S4")
    form.locator("[name=purchased_on]").fill("2024-01-03")
    form.locator("[name=warranty_until]").fill((date.today() + timedelta(days=14)).isoformat())
    form.locator("summary").click()
    form.locator("[name=serial]").fill("EXAMPLE-SERIAL-2197")
    form.locator("[name=merchant]").fill("示例相机商店")
    form.locator("[name=price]").fill("860.50")
    form.locator("[name=notes]").fill("只有物主能看到这条示例备注。")
    save(page)
    expect(page.locator("h1")).to_have_text("半格胶片相机")

    act(page, "event")
    form.locator("[name=title]").fill("镜头清洁")
    form.locator("[name=notes]").fill("服务点已交还相机。")
    save(page)
    expect(page.locator("#events")).to_contain_text("镜头清洁")

    stream = io.BytesIO()
    Image.new("RGB", (60, 30), "#ddefc8").save(stream, format="PNG")
    act(page, "upload")
    page.locator("[name=file]").set_input_files(
        {"name": "示例凭证.png", "mimeType": "image/png", "buffer": stream.getvalue()}
    )
    save(page)
    expect(page.locator("#files")).to_contain_text("示例凭证.png")
    with page.expect_download() as dl:
        page.locator('a[href$="/export.zip"]').click()
    with zipfile.ZipFile(dl.value.path()) as dossier:
        names = dossier.namelist()
        for extension in (".png", ".html", ".json", ".csv"):
            assert any(name.endswith(extension) for name in names), extension
    print("PASS · 完整物品档案、使用记录、原始凭证、导出文件可读")

    act(page, "share")
    form.locator('input[value="brand"]').check()
    form.locator('input[value="model"]').check()
    save(page)
    public_url = page.locator("#share-value").input_value()
    assert "/p/" in public_url
    visitor = browser.new_context(locale="zh-CN")
    public = visitor.new_page()
    public.goto(public_url)
    expect(public.locator("body")).to_contain_text("半格胶片相机")
    check_viewports(public, "handoff")
    expect(public.locator("body")).to_contain_text("溪谷")
    expect(public.locator("body")).to_contain_text("S4")
    for private_value in ("EXAMPLE-SERIAL-2197", "示例相机商店", "860.50", "示例凭证.png",
                          "只有物主能看到这条示例备注。", "2024-01-03"):
        expect(public.locator("body")).not_to_contain_text(private_value)
    act(page, "close")
    screenshot(page, "workspace-record.png")
    act(page, "revoke")
    save(page)
    expect(page.locator("#passes")).to_contain_text("尚未创建")
    public.reload()
    expect(public.locator("body")).to_contain_text("失效")
    expect(public.locator("body")).not_to_contain_text("半格胶片相机")
    visitor.close()
    print("PASS · 独立匿名窗口只见指定字段，撤销立即生效")

    page.locator("a.back").click()
    expect(page.locator(".grid")).to_contain_text("半格胶片相机")
    check_viewports(page, "workspace")
    page.locator("#q").fill("不存在的物品")
    expect(page.locator("#results")).to_contain_text("没有匹配")
    act(page, "clear")
    page.locator("[data-filter=soon]").click()
    expect(page.locator(".grid")).to_contain_text("半格胶片相机")
    act(page, "toggle-view")
    expect(page.locator(".deadline-row")).to_contain_text("保修期截止")
    act(page, "calendar")
    expect(page.locator("#cal-status")).to_contain_text("本站尚未开放")
    check_viewports(page, "calendar")
    with page.expect_download() as dl:
        act(page, "calendar-download")
    act(page, "close")
    assert "BEGIN:VCALENDAR" in Path(dl.value.path()).read_text(encoding="utf-8")
    page.locator(".deadline-row").click()
    expect(page.locator("h1")).to_have_text("半格胶片相机")
    page.emulate_media(reduced_motion="reduce")
    before = page.evaluate("window.motionCalls")
    page.locator("a.back").click()
    expect(page.locator(".deadline-row")).to_be_visible()
    page.locator(".deadline-row").click()
    expect(page.locator("h1")).to_have_text("半格胶片相机")
    assert page.evaluate("window.motionCalls") == before, "减少动效时不可调用视图动画"
    act(page, "edit")
    assert page.locator("dialog").evaluate("e => parseFloat(getComputedStyle(e).animationDuration) <= .0001")
    page.keyboard.press("Escape")
    page.emulate_media(reduced_motion="no-preference")
    print("PASS · 原生进入动画实际发生，系统减少动效关闭运动但功能不变")

    for width in VIEWPORTS:
        page.set_viewport_size({"width": width, "height": 850})
        expect(page.locator("h1")).to_have_text("半格胶片相机")
        overflow = page.evaluate(
            "document.documentElement.scrollWidth > innerWidth + 1"
        )
        assert not overflow, f"{width}px 下页面横向溢出"
        if width == 390:
            screenshot(page, "workspace-mobile-record.png")
        main_bounds = page.locator("main").evaluate("e => [e.getBoundingClientRect().x,e.getBoundingClientRect().width]")
        act(page, "edit")
        assert page.locator("main").evaluate("e => [e.getBoundingClientRect().x,e.getBoundingClientRect().width]") == main_bounds
        assert page.locator("dialog").evaluate("e => e.scrollWidth <= e.clientWidth + 1")
        page.keyboard.press("Escape")
        expect(page.locator("dialog")).not_to_be_visible()
    print("PASS · 搜索、期限过滤、日历导出、五种屏宽、键盘关闭弹窗")

    act(page, "edit")
    form.locator("[name=name]").fill("还没保存的名称")
    page.keyboard.press("Escape")
    expect(page.locator("#discard-panel")).to_be_visible()
    assert page.locator("dialog").evaluate(
        """e => {const r=e.getBoundingClientRect(), h=e.querySelector('.dhead').getBoundingClientRect(),
                       f=e.querySelector('.dfoot').getBoundingClientRect();
                 return h.top>=r.top-1 && f.bottom<=r.bottom+1 && h.bottom < f.top}"""
    ), "长编辑表单滚动不能遮挡标题、关闭和操作栏"
    act(page, "keep")
    expect(form.locator("[name=name]")).to_have_value("还没保存的名称")
    form.locator("[name=name]").fill("半格相机 · 已校验")
    save(page)
    expect(page.locator("h1")).to_have_text("半格相机 · 已校验")
    page.reload()
    expect(page.locator("h1")).to_have_text("半格相机 · 已校验")
    expect(page.locator("#events")).to_contain_text("镜头清洁")
    other = ctx.new_page()
    other.goto(page.url)
    expect(other.locator("h1")).to_have_text("半格相机 · 已校验")
    act(page, "edit")
    form.locator("[name=notes]").fill("这边的维修说明。")
    act(other, "edit")
    other.locator("[name=notes]").fill("另一处的说明。")
    save(other)
    expect(other.locator("dialog")).not_to_be_visible()
    save(page)
    expect(page.locator("#edit-conflicts")).to_contain_text("另一处的说明。")
    expect(form.locator("[name=notes]")).to_have_value("这边的维修说明。")
    form.locator('[data-resolve=notes]').select_option("mine")
    save(page)
    expect(page.locator(".note-content")).to_have_text("这边的维修说明。")
    other.reload()
    expect(other.locator(".note-content")).to_have_text("这边的维修说明。")
    other.close()
    print("PASS · 两个页面的旧编辑不会覆盖最新记录，冲突按字段核对")

    for action in ("delete-file", "delete-event"):
        act(page, action)
        save(page)
        expect(page.locator(f"[data-act={action}]")).to_have_count(0)
    act(page, "delete-item")
    save(page)
    expect(page.locator(".welcome")).to_be_visible()
    act(page, "add")
    page.locator("[name=name]").fill("旧页面尚未提交的内容")
    other = ctx.new_page()
    other.goto(origin + "/account")
    other.get_by_role("button", name="退出登录").click()
    other.get_by_role("link", name="创建账户").click()
    other.locator("[name=name]").fill("另一个示例账户")
    other.locator("[name=email]").fill(f"example-{uuid4().hex[:12]}@example.test")
    other.locator("[name=password]").fill(f"Example-{uuid4().hex}")
    other.locator("#gate-form [type=submit]").click()
    other.locator("#finish-key input").check()
    other.locator("#finish-key [type=submit]").click()
    expect(other.locator(".welcome")).to_be_visible()
    # If changing the active tab has already revalidated its session, it must be closed.
    if page.locator("#modal-form").is_visible():
        try:
            save(page)
        except Exception:
            if not page.get_by_role("heading", name="请重新打开物品库").is_visible():
                raise
    expect(page.get_by_role("heading", name="请重新打开物品库")).to_be_visible()
    expect(page.locator("dialog")).not_to_be_visible()
    other.reload()
    expect(other.locator(".welcome")).to_be_visible()
    assert not errors, errors
    other.close()
    print("PASS · 另一个账户登录时旧标签表单拒绝提交并清除，无错存资料")
    ctx.close()
    print("PASS · 未保存编辑保护、刷新持久性、删除资料与文件")


if __name__ == "__main__":
    if sync_playwright is None:
        raise SystemExit("先安装浏览器测试依赖：python -m pip install -r requirements-browser.txt")
    with isolated_server() as url, sync_playwright() as runtime:
        executable = os.environ.get("CHROMIUM_EXECUTABLE")
        launch_options = {"executable_path": executable} if executable else {}
        with runtime.chromium.launch(**launch_options) as browser:
            test_browser(browser, url)
