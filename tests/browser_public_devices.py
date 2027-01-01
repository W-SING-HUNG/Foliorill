"""Public journeys on desktop, touch phone and touch tablets, including rotation."""
from __future__ import annotations

import json
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from browser_workspace import isolated_server
from browser_navigation_continuity import check as check_navigation_continuity
from browser_inventory_updates import check as check_inventory_updates

TABLET_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15"
SIZES = [
    ("desktop", 1440, 900, False),
    ("phone-small", 320, 568, True),
    ("phone", 390, 844, True),
    ("phone-landscape", 844, 390, True),
    ("tablet-768-portrait", 768, 1024, True),
    ("tablet", 820, 1180, True),
    ("tablet-834-portrait", 834, 1194, True),
    ("tablet-1024-landscape", 1024, 768, True),
    ("tablet-landscape", 1180, 820, True),
    ("tablet-1194-landscape", 1194, 834, True),
]


def assert_public_local_geometry(page, surface):
    """Check what fits inside each actual component, not only document width.

    Thumbnails intentionally crop their art; measure the visible bounds after
    overflow clipping. Text uses each actual rendered line, not scrollWidth.
    A dropdown may layer above page content, but its own labels still fit.
    """
    problems = page.evaluate(r"""() => {
      const failures = [];
      const visible = e => {
        if (!e || !e.getClientRects().length || e.closest('[hidden]') || getComputedStyle(e).visibility !== 'visible') return false;
        for (let d = e.closest('details:not([open])'); d; d = d.parentElement.closest('details:not([open])')) {
          if (!d.querySelector(':scope > summary').contains(e)) return false;
        }
        return true;
      };
      const lines = e => {
        const result = [], nodes = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
        while (nodes.nextNode()) {
          const n = nodes.currentNode;
          if (!n.textContent.trim() || !visible(n.parentElement) || n.parentElement.closest('svg')) continue;
          const range = document.createRange();
          range.selectNodeContents(n);
          for (const r of range.getClientRects()) if (r.width > 1 && r.height > 1) result.push({r, text:n.textContent.trim().slice(0,32)});
        }
        return result;
      };
      const outside = (r,b,tol=1.5) => r.left < b.left-tol || r.right > b.right+tol || r.top < b.top-tol || r.bottom > b.bottom+tol;
      const intersects = (r,b) => Math.min(r.right,b.right)-Math.max(r.left,b.left)>1.5 && Math.min(r.bottom,b.bottom)-Math.max(r.top,b.top)>2;
      const painted = (media, owner) => {
        const r = media.getBoundingClientRect(), b = owner.getBoundingClientRect(), css = getComputedStyle(owner);
        const clipped = v => ['hidden','clip','auto','scroll'].includes(v);
        return {
          left: clipped(css.overflowX) ? Math.max(r.left,b.left):r.left,
          right: clipped(css.overflowX) ? Math.min(r.right,b.right):r.right,
          top: clipped(css.overflowY) ? Math.max(r.top,b.top):r.top,
          bottom: clipped(css.overflowY) ? Math.min(r.bottom,b.bottom):r.bottom
        };
      };
      for (const owner of document.querySelectorAll('.preview-thumbnail,.rail-camera,.rail-icon,.own-symbol')) {
        const media = owner.querySelector('img,svg');
        if (!visible(owner)||!visible(media)) continue;
        const paint = painted(media,owner), b=owner.getBoundingClientRect();
        if (outside(paint,b)) failures.push(['media outside frame',owner.className]);
        // A clipped image can be bigger than its frame, but may never cover
        // the adjacent item name or its information.
        const label = owner.nextElementSibling;
        if (visible(label)) for (const t of lines(label)) {
          if (intersects(paint,t.r)) failures.push(['media covers text',owner.className,t.text]);
        }
      }
      for (const el of document.querySelectorAll('.nav-inner .nav-cta,.nav-inner .login-link,.hero-actions a,.hero-phases button,#hero-open,.proof .primary-link,.getting-started .primary-link,.overview-menu-panel a,.guide-demo-link,.guide-index nav a,.guide-index button,.guide-section summary,.guide-text-link,.file-choices dt,.file-choices dd,.scheme-steps > div')) {
        if (!visible(el)) continue;
        const b=el.getBoundingClientRect(), css=getComputedStyle(el);
        // Unbordered inline text links may have font line bearings outside
        // their typographic line height; horizontal fit still matters.
        const boxed = css.backgroundColor !== 'rgba(0, 0, 0, 0)' && css.backgroundColor !== 'transparent' || parseFloat(css.borderLeftWidth)>0;
        for (const t of lines(el)) {
          const r=t.r;
          if (r.left < b.left-1.5 || r.right > b.right+1.5 || (boxed && r.height>2 && (r.top < b.top-3 || r.bottom > b.bottom+3))) failures.push(['text outside component',el.id||el.className||el.tagName,t.text]);
        }
      }
      const scheme=document.querySelector('.scheme-steps');
      if (visible(scheme)) {
        const arrow=scheme.querySelector('svg'), bounds=arrow.getBoundingClientRect();
        if (outside(bounds,scheme.getBoundingClientRect())) failures.push(['guide arrow outside scheme']);
        for (const item of scheme.querySelectorAll(':scope>div')) {
          for (const t of lines(item)) if (intersects(bounds,t.r)) failures.push(['guide arrow covers text',t.text]);
        }
      }
      const preview=document.querySelector('.proof-media img');
      if (visible(preview) && outside(preview.getBoundingClientRect(),preview.closest('figure').getBoundingClientRect())) failures.push(['guide/workspace preview outside figure']);
      return failures;
    }""")
    assert not problems, (surface, problems)


def check(browser, origin, target_dir=None):
    metrics = []
    for profile, width, height, touch in SIZES:
        context = browser.new_context(
            viewport={"width": width, "height": height},
            has_touch=touch, is_mobile=touch, device_scale_factor=2 if touch else 1,
            locale="zh-CN", reduced_motion="reduce", accept_downloads=True,
            **({"user_agent": TABLET_UA} if profile.startswith("tablet") else {}),
        )
        page = context.new_page()
        page.add_init_script("window.devicePointerKinds=[];document.addEventListener('pointerdown',e=>window.devicePointerKinds.push(e.pointerType),true)")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def press(selector, *, action=True, minimum=True):
            loc = page.locator(selector).first
            expect(loc).to_be_visible()
            loc.scroll_into_view_if_needed()
            b = loc.bounding_box()
            assert b is not None
            metrics.append({"profile": profile, "selector": selector, "width": round(b["width"], 1), "height": round(b["height"], 1)})
            if touch and minimum:
                assert b["width"] >= 43.9 and b["height"] >= 43.9, (profile, selector, b)
            if action:
                loc.tap() if touch else loc.click()
            return loc

        def bounds():
            layout = page.evaluate("""() => ({clientWidth:document.documentElement.clientWidth,scrollWidth:document.documentElement.scrollWidth,scrollX:window.scrollX})""")
            assert layout["scrollWidth"] <= layout["clientWidth"] + 1 and abs(layout["scrollX"]) <= 1, (profile, layout)

        def snap(kind):
            if target_dir and profile in {"desktop", "phone", "tablet", "tablet-landscape"}:
                target = target_dir / profile
                target.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=target / f"{kind}.png", animations="disabled", scale="css")

        page.goto(origin)
        expect(page.locator("#scene-tab-0")).to_have_attribute("aria-selected", "true")
        assert page.evaluate("matchMedia('(any-pointer:coarse)').matches") == touch
        bounds()
        snap("home")
        assert_public_local_geometry(page, (profile, "home record"))
        # Register in header and marketing CTA must both be tappable. Measure
        # rather than submit a real registration because the shared journey tests do that.
        press('.nav-inner .nav-cta', action=False)
        press('.hero-actions .primary-link', action=False)
        if width <= 760:
            press(".overview-menu summary")
            assert_public_local_geometry(page, (profile, "open menu"))
            # Keyboard users can leave the disclosure without a panel covering the page.
            page.locator('.overview-menu-panel a').last.focus()
            page.keyboard.press('Tab')
            expect(page.locator('.login-link')).to_be_focused()
            expect(page.locator('.overview-menu-panel')).to_be_hidden()
            press('.overview-menu summary')
            press('.overview-menu-panel a[href="/guide"]')
            expect(page).to_have_url(origin + "/guide")
            page.goto(origin)
        press("#scene-tab-1")
        expect(page.locator("#scene-tab-1")).to_have_attribute("aria-selected", "true")
        assert_public_local_geometry(page, (profile, "home service"))
        press("#hero-open")
        page.wait_for_url(origin + "/demo#service-kit")
        page.wait_for_load_state("domcontentloaded")
        expect(page.locator("#tab-service-kit")).to_have_attribute("aria-selected", "true")
        bounds()
        if profile in {"tablet", "tablet-768-portrait", "tablet-834-portrait"}:
            rot = {"width": height, "height": width}
            page.set_viewport_size(rot)
            bounds()
            expect(page.locator("#tab-service-kit")).to_have_attribute("aria-selected", "true")
            page.set_viewport_size({"width":width,"height":height})
            bounds()
        snap("service")
        page.locator("#sample-kit-note").fill("相机快门异常")
        field_label = '#sample-kit-form label:has(input[value="serial"])'
        press(field_label)
        expect(page.locator('input[value="serial"]')).to_be_checked()
        press("#download-sample-kit", action=False)
        press("#copy-sample-kit", action=False)
        press("#print-sample-kit", action=False)
        if width <= 760:
            press("#show-sample-preview")
            expect(page.locator("#sample-sheet-preview")).to_be_focused()
            expect(page.locator("#sample-sheet-preview")).to_contain_text("相机快门异常")
        press("#tab-history")
        press("#event-toggle")
        page.locator("#event-title").fill("更换相机电池")
        press("#event-form [type=submit]")
        expect(page.locator("#timeline")).to_contain_text("更换相机电池")
        bounds()
        page.goto(origin)
        press("#scene-tab-2")
        expect(page.locator("#scene-tab-2")).to_have_attribute("aria-selected", "true")
        assert_public_local_geometry(page, (profile, "home handoff"))
        press("#hero-open")
        page.wait_for_url(origin + "/demo?view=handoff")
        page.wait_for_load_state("domcontentloaded")
        expect(page.locator("#tab-handoff")).to_have_attribute("aria-selected","true")
        press('.field-choice label:has(input[value="purchased_on"])')
        expect(page.locator("#pass-fields")).to_contain_text("2026-09-12")
        bounds()
        press("#pass-download", action=False)
        if touch:
            assert page.evaluate("devicePointerKinds.includes('touch')")
        page.goto(origin+"/guide")
        assert_public_local_geometry(page, (profile, "guide"))
        page.locator("#guide-search").fill("备份")
        expect(page.locator("#backup")).to_be_visible()
        press("#backup summary",minimum=False)
        expect(page.locator("#backup .file-choices")).to_be_visible()
        assert_public_local_geometry(page, (profile, "guide expanded"))
        bounds()
        # A result should expose its answer and take the reader there, including
        # when the selected chapter is already the current URL fragment.
        search = page.locator("#guide-search")
        search.fill("提前 3 天")
        expect(page.locator("#search-state")).to_have_text("找到 1 个章节")
        answer = page.locator('#dates details:has(> summary[data-l10n="public.guide.does.my.calendar.update.automatically.with.foliorill"])')
        expect(answer).to_have_count(1)
        summary = answer.locator("summary")
        expect(summary).to_have_text("日历会自动跟着物续笺更新吗？")
        expect(answer.locator("p")).to_be_visible()
        press('.guide-index nav a[href="#dates"]')
        expect(search).to_have_value("提前 3 天")
        expect(summary).to_be_focused()
        expect(summary).to_be_in_viewport(ratio=0.75)
        expect(page.locator("#dates")).to_be_visible()
        search.focus()
        search.press("Enter")
        expect(summary).to_be_focused()
        if page.evaluate("!!globalThis.CSS?.highlights && typeof Highlight === 'function'"):
            assert page.evaluate("Array.from(CSS.highlights.get('guide-result') || []).some(range => range.toString() === '提前 3 天')")
        page.locator("#clear-search").click()
        expect(search).to_be_focused()
        expect(answer.locator("p")).to_be_hidden()
        # A search never closes a disclosure the reader deliberately opened.
        summary.click()
        search.fill("提前 3 天")
        page.locator("#clear-search").click()
        expect(answer.locator("p")).to_be_visible()
        # A fragment outside the current results must still resolve on arrival.
        search.fill("提前 3 天")
        page.evaluate("location.hash='security'")
        expect(page.locator("#security h2")).to_be_focused()
        expect(page.locator("#security h2")).to_be_in_viewport(ratio=0.75)
        expect(search).to_have_value("")
        status = page.goto(origin + "/unavailable-example")
        assert status is not None and status.status == 404
        bounds()
        for selector in (".status-brand", ".status-help", ".status-actions .btn-primary",
                         ".status-actions .btn:not(.btn-primary)", ".status-sample"):
            control = press(selector, action=False)
            assert control.evaluate("""e => {
                const r=e.getBoundingClientRect(), target=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
                return r.height>=44 && (e===target||e.contains(target));
            }"""), (profile, selector)
        # Portrait and narrow windows present the explanation first and align
        # the illustration with its reading column. Phone actions share a row.
        geometry = page.evaluate("""() => Object.fromEntries(
          [".status-art",".status-copy",".status-actions .btn-primary",
           ".status-actions .btn:not(.btn-primary)"].map(s=>
                [s,document.querySelector(s).getBoundingClientRect().toJSON()]))""")
        art, copy = geometry[".status-art"], geometry[".status-copy"]
        if width <= 959:
            assert abs(art["x"]-copy["x"]) <= 1, (profile, art, copy)
            assert abs(art["width"]-copy["width"]) <= 1 and art["top"] >= copy["bottom"]-1
        first, second = geometry[".status-actions .btn-primary"], geometry[".status-actions .btn:not(.btn-primary)"]
        assert abs(first["y"]-second["y"]) <= 1 and min(first["height"], second["height"])>=48
        if width <= 599:
            assert abs(first["width"]-second["width"]) <= 1
        press(".status-help")
        expect(page).to_have_url(origin + "/guide")
        assert not errors, (profile,errors)
        print("PASS",profile,width,height,"public controls, status recovery and touch/rotation",flush=True)
        context.close()
    if target_dir:
        (target_dir/"public-device-targets.json").write_text(json.dumps(metrics,ensure_ascii=False,indent=2))


if __name__ == "__main__":
    artifact = os.environ.get("FOLIORILL_TEST_ARTIFACTS")
    dest = Path(artifact) if artifact else None
    if dest:
        dest.mkdir(parents=True,exist_ok=True)
    with isolated_server() as origin, sync_playwright() as pw:
        engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
        if engine not in {"chromium","webkit"}:
            raise ValueError("Browser engine must be chromium or webkit.")
        chrome=os.environ.get("CHROMIUM_EXECUTABLE") if engine=="chromium" else None
        b=getattr(pw,engine).launch(**({"executable_path":chrome} if chrome else {}),headless=True)
        try:
            check(b,origin,dest)
            from browser_public_locale import check as check_public_locale
            with isolated_server() as locale_origin:
                check_public_locale(b,locale_origin)
            from browser_collection_locale_layout import check as check_collection_locale
            with isolated_server() as locale_origin:
                check_collection_locale(b,locale_origin)
            with isolated_server() as inventory_origin:
                check_navigation_continuity(b,inventory_origin)
            with isolated_server() as inventory_origin:
                check_inventory_updates(b,inventory_origin)
        finally:
            b.close()
