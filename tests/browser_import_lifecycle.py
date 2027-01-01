"""Check archived and in-use inventory across the actual CSV import/export UI."""
from __future__ import annotations

import csv
import io
import os
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from browser_workspace import isolated_server

STAMP = "2026-12-03T08:15:42.125Z"
ARTIFACTS = os.environ.get("FOLIORILL_TEST_ARTIFACTS")


def user(browser, origin):
    ctx = browser.new_context(
        viewport={"width": 390, "height": 844}, locale="zh-CN",
        reduced_motion="reduce", accept_downloads=True,
    )
    email = f"sample-{uuid4().hex[:10]}@example.test"
    login = {"email": email, "password": f"Local-{uuid4().hex}"}
    r = ctx.request.post(origin + "/api/auth/register", data={**login, "name": "物品示例"}, headers={"Origin": origin})
    assert r.status == 201
    return ctx


def overview(page):
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1")


def preview(page, value):
    page.locator("#paste").fill(value)
    page.locator("#preview").click()
    expect(page.locator("#review")).to_be_visible()


def check(browser, origin):
    owner = user(browser, origin)
    page = owner.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(origin + "/import")
    # Import ordinary CSVs, including a manually entered archive date. Heading
    # contains the English field alias and a private serial to be round-tripped.
    cols = ["物品名称", "购买日期", "保修截止日", "序列号", "品牌", "型号", "archived_at"]
    until = (date.today() + timedelta(days=14)).isoformat()
    row_active = ["在用台灯", "2024-01-02", until, "00042", "青叶", "L1", ""]
    row_archive = ["已退货显示器", "2024-01-02", until, "00023", "=品牌", "'=型号", STAMP]
    source = io.StringIO()
    csv.writer(source).writerows([cols, row_active, row_archive])
    preview(page, source.getvalue())
    expect(page.locator("#rows tr")).to_have_count(2)
    expect(page.locator(".history-label")).to_have_text("将归档")
    expect(page.locator("#summary")).to_contain_text("1 行将归档")
    page.locator('[aria-label="编辑第 3 行"]').click()
    archive = page.locator('#edit [name="archived_at"]')
    expect(archive).to_have_value(STAMP)
    archive.fill("2026-02-30T08:15:42.125Z")
    page.locator('#edit [type=submit]').click()
    expect(page.locator("#rows tr").nth(1)).to_contain_text("归档时间")
    expect(page.locator("#summary")).to_contain_text("1 行需修订")
    page.locator('[aria-label="编辑第 3 行"]').click()
    page.locator('#edit [name="archived_at"]').fill(STAMP)
    page.locator('#edit [type=submit]').click()
    expect(page.locator("#rows tr").nth(1)).to_contain_text("将归档")
    expect(page.locator("#save")).to_have_text("确认导入 2 件")
    overview(page)
    if ARTIFACTS:
        p=Path(ARTIFACTS);p.mkdir(parents=True,exist_ok=True)
        page.screenshot(path=p/"import-history-preview.png", animations="disabled")
    page.locator("#save").click()
    expect(page.locator("#done-text")).to_contain_text("1 件可在物品库的「已归档」")
    # Default workbench and dates must exclude retired items; "已归档" finds them.
    page.goto(origin + "/app")
    expect(page.locator("#results")).to_contain_text("在用台灯")
    expect(page.locator("#results")).not_to_contain_text("已退货显示器")
    r=owner.request.get(origin+"/api/calendar.ics")
    assert r.ok and "在用台灯" in r.text() and "已退货显示器" not in r.text()
    page.locator('[data-act="scope-archived"]').click()
    expect(page.locator("#results")).to_contain_text("已退货显示器")
    page.locator('#results a[href^="#item/"]').first.click()
    expect(page.locator(".record-state")).to_contain_text("已归档")
    expect(page.locator("h1")).to_have_text("已退货显示器")
    expect(page.locator(".facts")).to_contain_text("00023")
    path=page.url.split("#item/")[-1]
    item=owner.request.get(origin+"/api/items/"+path).json()["item"]
    assert item["archived_at"]==STAMP and item["brand"]=="=品牌" and item["model"]=="'=型号"
    # The same CSV includes both historical and active records. Re-importing to
    # the same account flags both as duplicates instead of silently resurrecting them.
    page.goto(origin + "/import")
    with page.expect_download() as event:
        page.locator("#export-inventory").click()
    contents=Path(event.value.path()).read_bytes()
    exported=list(csv.DictReader(io.StringIO(contents.decode("utf-8-sig"))))
    assert len(exported)==2
    old=next(r for r in exported if r["物品名称"]=="已退货显示器")
    assert old["归档时间"]==STAMP and old["序列号"]=="00023" and old["品牌"]=="'=品牌" and old["型号"]=="''=型号"
    page.locator("#file").set_input_files({"name":"物品清单.csv","mimeType":"text/csv","buffer":contents})
    expect(page.locator("#summary")).to_contain_text("2 行相似")
    expect(page.locator("#save")).to_be_disabled()
    # Import exported CSV in a fresh account and check archive semantics and exact bytes.
    receiver=user(browser,origin)
    other=receiver.new_page()
    other.on("pageerror",lambda e:errors.append(str(e)))
    other.goto(origin+"/import")
    other.locator("#file").set_input_files({"name":"物品清单.csv","mimeType":"text/csv","buffer":contents})
    expect(other.locator("#rows tr")).to_have_count(2)
    expect(other.locator(".history-label")).to_have_text("将归档")
    other.locator("#save").click()
    expect(other.locator("#done-text")).to_contain_text("1 件可在物品库的「已归档」")
    other.goto(origin+"/app")
    expect(other.locator("#results")).to_contain_text("在用台灯")
    expect(other.locator("#results")).not_to_contain_text("已退货显示器")
    other.locator('[data-act="scope-archived"]').click()
    other.locator('#results a[href^="#item/"]').first.click()
    expect(other.locator(".facts")).to_contain_text("00023")
    item2=receiver.request.get(origin+"/api/items/"+other.url.split("#item/")[-1]).json()["item"]
    assert item2["archived_at"]==STAMP and item2["brand"]=="=品牌" and item2["serial"]=="00023" and item2["model"]=="'=型号"
    # v1.2 official schema: removing only the new field preserves version semantics.
    legacy=io.StringIO()
    old_fields=[f for f in exported[0] if f!="归档时间"]
    w=csv.DictWriter(legacy,fieldnames=old_fields,extrasaction="ignore")
    w.writeheader()
    w.writerow({**old,"物品名称":"旧版本物品"})
    other.goto(origin+"/import")
    other.locator("#file").set_input_files({"name":"旧清单.csv","mimeType":"text/csv","buffer":legacy.getvalue().encode("utf-8-sig")})
    expect(other.locator("#save")).to_have_text("确认导入 1 件")
    other.locator("#save").click()
    expect(other.locator("#done-title")).to_contain_text("1 件物品")
    data=receiver.request.get(origin+"/api/items").json()["items"]
    legacy_row=next(i for i in data if i["name"]=="旧版本物品")
    legacy_detail=receiver.request.get(origin+"/api/items/"+legacy_row["id"]).json()["item"]
    assert legacy_detail["archived_at"] is None
    assert legacy_detail["brand"]=="=品牌" and legacy_detail["serial"]=="00023" and legacy_detail["model"]=="'=型号"
    assert not errors, errors
    receiver.close()
    owner.close()
    print("PASS · 390px lifecycle CSV edit/validate, active/history separation, calendar exclusion, complete export, same-account duplicate detection, cross-account round-trip, legacy CSV")


if __name__=="__main__":
    with isolated_server() as origin, sync_playwright() as pw:
        executable=os.environ.get("CHROMIUM_EXECUTABLE")
        browser=pw.chromium.launch(headless=True,**({"executable_path":executable} if executable else {}))
        try:
            check(browser,origin)
        finally:
            browser.close()
