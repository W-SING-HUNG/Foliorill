"""Check the public recipient's selected fields, local timestamps and paper view."""
from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

from playwright.sync_api import expect


def check_passport_summary(browser, origin):
    owner = browser.new_context(locale="zh-CN")
    try:
        response = owner.request.post(origin + "/api/auth/register", data={
            "name": "林禾", "email": f"passport-{uuid4().hex}@example.test",
            "password": "A fictional long paper passport phrase!",
        })
        assert response.ok, response.text()
        name = "限量版便携相机与配件套装" * 5
        body = {"name": name, "brand": "松间", "model": "F35-S", "purchased_on": "2026-01-02",
                "warranty_until": "2028-01-02", "serial": "NOT-SHARED-482"}
        created = owner.request.post(origin + "/api/items", data=body)
        assert created.ok, created.text()
        path = origin + "/api/items/" + created.json()["item"]["id"] + "/passes"
        for fields, width, zone in (([], 320, "Asia/Kathmandu"),
                                    (["brand"], 390, "America/Los_Angeles"),
                                    (["warranty_until"], 820, "Asia/Kathmandu"),
                                    (["model", "purchased_on", "warranty_until"], 1440, "America/Los_Angeles")):
            response = owner.request.post(path, data={"fields": fields, "expires_days": 7})
            assert response.ok, response.text()
            card = response.json()["pass"]
            visitor = browser.new_context(viewport={"width": width, "height": 900},
                                          timezone_id=zone, locale="zh-CN", reduced_motion="reduce")
            try:
                page = visitor.new_page()
                page.goto(origin + card["url"])
                expect(page.locator('#pass-card')).to_have_attribute("data-state", "valid")
                expect(page.locator('h1')).to_have_text(name)
                expected = [body[k] for k in ["category", "brand", "model", "purchased_on", "warranty_until"] if k in fields]
                assert page.locator("#fields dd").all_text_contents() == expected
                assert page.locator("#name-only").is_visible() == (not fields)
                assert page.locator("#calendar-block").is_visible() == any(k in fields for k in ["purchased_on", "warranty_until"])
                assert page.locator("#specs-block").is_visible() == any(k in fields for k in ["brand", "model"])
                for k in ["purchased_on", "warranty_until"]:
                    if k in fields:
                        date = page.locator(f'#item-dates time[datetime="{body[k]}"]')
                        expect(date).to_have_text(body[k])
                assert "NOT-SHARED-482" not in page.locator("main").inner_text()
                contract = datetime.fromisoformat(card["expires_at"])
                local = contract.astimezone(ZoneInfo(zone))
                head = page.locator("#status time")
                assert datetime.fromisoformat(head.get_attribute("datetime")) == contract
                assert head.inner_text() == f"{local.year}年{local.month}月{local.day}日 {local:%H:%M}"
                lower = page.locator("#expires-at").inner_text()
                offset_minutes = int(local.utcoffset().total_seconds() / 60)
                hh, mm = divmod(abs(offset_minutes), 60)
                expect(page.locator("#expires-at")).to_contain_text(f"UTC{'+' if offset_minutes >= 0 else '-'}{hh}" + (f":{mm:02d}" if mm else ""))
                assert local.strftime("%H:%M") in lower
                assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1")
                assert page.locator("#calendar-block").evaluate("el=>getComputedStyle(el).animationName") == "none"
                if width >= 820:
                    page.emulate_media(media="print")
                    expect(page.locator("#receive")).to_be_hidden()
                    expect(page.locator("#badge")).to_be_hidden()
                    expect(page.locator("#expires-at")).to_be_visible()
                    expect(page.locator("#item-dates time").first).to_be_visible()
            finally:
                visitor.close()
    finally:
        owner.close()
