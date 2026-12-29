"""Verify motion never locks out actual users or requests a remote runtime."""
from __future__ import annotations

import os
import zipfile
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server

PROFILES = [('desktop', 1440, 940, False), ('phone', 390, 844, True),
            ('tablet', 834, 1194, True)]
VENDOR = '/assets/vendor/motion-15.0.3.js'

# Test observable browser animations, not CSS class names alone.
POSITION_PROPERTIES = {'transform', 'translate', 'scale', 'rotate', 'left', 'top', 'width', 'height'}
ACTIVE = """() => document.getAnimations().filter(a => a.playState === 'running').map(a => ({
 duration: a.effect?.getTiming?.().duration,
 props: [...new Set((a.effect?.getKeyframes?.() || []).flatMap(k => Object.keys(k)))]
}))"""


def run(browser, origin, profile, width, height, touch, missing_vendor=False):
    context = browser.new_context(
        viewport={'width': width, 'height': height}, locale='zh-CN',
        has_touch=touch, is_mobile=profile == 'phone',
        accept_downloads=True, reduced_motion='no-preference',
    )
    page = context.new_page()
    external = []
    errors = []
    local_vendor = []
    page.on('pageerror', lambda error: errors.append(str(error)))

    def intercept(route):
        url = route.request.url
        if not url.startswith(origin + '/') and not url.startswith(('blob:', 'data:')):
            external.append(url)
            route.abort()
        elif url == origin + VENDOR:
            local_vendor.append(url)
            if missing_vendor:
                route.abort()
            else:
                route.continue_()
        else:
            route.continue_()

    context.route('**/*', intercept)
    page.set_default_timeout(15000)

    def press(selector):
        loc = page.locator(selector).first
        expect(loc).to_be_visible()
        if touch:
            # The exact painted hit zone matters, not the driver's heuristic
            # that waits for two stable animation frames from the headless UI.
            loc.evaluate("el=>el.scrollIntoView({block:'nearest',inline:'nearest',behavior:'instant'})")
            b = loc.evaluate("""el=>{const r=el.getBoundingClientRect(), x=r.left+r.width/2, y=r.top+r.height/2;
              return {x,y,hit:el.contains(document.elementFromPoint(x,y))}}""")
            assert b['hit'], (profile, selector, b)
            page.touchscreen.tap(b['x'], b['y'])
        else:
            loc.scroll_into_view_if_needed()
            loc.click()

    def assert_width():
        assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1')

    def expect_settled():
        # A changed preference must not leave an in-progress transform behind.
        page.wait_for_function("""() => document.getAnimations().every(a =>
          a.playState !== 'running' ||
          (Number(a.effect?.getTiming?.().duration) || 0) <= 50 ||
          !a.effect?.getKeyframes?.().some(k =>
            ['transform','translate','scale','rotate','left','top','width','height'].some(p => p in k)))""")
        long_position = [
            a for a in page.evaluate(ACTIVE)
            if isinstance(a['duration'], (float, int)) and a['duration'] > 50
            and POSITION_PROPERTIES.intersection(a['props'])
        ]
        assert not long_position, (profile, long_position)

    try:
        page.goto(origin, wait_until='domcontentloaded')
        expect(page.locator('#scene-tab-0')).to_have_attribute('aria-selected', 'true')
        # Wait for the same-origin optional module to load; when deliberately
        # blocked, controls still operate using the documented fallback.
        available = page.evaluate("import('/assets/motion-runtime.js').then(m=>m.motionReady)")
        assert available is (not missing_vendor) and local_vendor, (profile, missing_vendor, available, local_vendor)
        press('#scene-tab-1')
        expect(page.locator('#scene-tab-1')).to_have_attribute('aria-selected', 'true')
        press('#scene-tab-0')
        expect(page.locator('#scene-tab-0')).to_have_attribute('aria-selected', 'true')
        assert_width()

        page.goto(origin + '/demo', wait_until='domcontentloaded')
        expect(page.locator('#tab-record')).to_have_attribute('aria-selected', 'true')
        press('#receipt-toggle')
        expect(page.locator('#receipt-toggle')).to_have_attribute('aria-expanded', 'true')
        press('#tab-history')
        press('#tab-service-kit')
        expect(page.locator('#tab-service-kit')).to_have_attribute('aria-selected', 'true')
        page.locator('#sample-kit-note').fill('相机快门需要维修')
        page.locator('#sample-kit-form input[value=serial]').check()

        # Rapid *real* keyboard state changes during motion. The sample must
        # keep edited data, focus, and the last selected panel.
        press('#tab-handoff')
        page.locator('#tab-handoff').focus()
        page.keyboard.press('Home')
        page.keyboard.press('ArrowRight')
        page.keyboard.press('ArrowRight')
        expect(page.locator('#tab-service-kit')).to_have_attribute('aria-selected', 'true')
        expect(page.locator('#tab-service-kit')).to_be_focused()
        expect(page.locator('#sample-kit-note')).to_have_value('相机快门需要维修')
        expect(page.locator('#sample-kit-form input[value=serial]')).to_be_checked()

        page.emulate_media(reduced_motion='reduce')
        expect_settled()
        press('#tab-handoff')
        press('#tab-service-kit')
        expect_settled()
        expect(page.locator('#sample-kit-note')).to_have_value('相机快门需要维修')
        assert_width()
        with page.expect_download() as download:
            press('#download-sample-kit')
        with zipfile.ZipFile(download.value.path()) as z:
            assert z.testzip() is None and z.namelist()
            content = '\n'.join(z.read(n).decode('utf-8') for n in z.namelist() if n.endswith(('.html', '.txt')))
            assert '相机快门需要维修' in content
        if missing_vendor:
            assert local_vendor and not errors and not external, (local_vendor, errors, external)
            print('PASS · 本地动效模块不可用时仍可切换、编辑和下载。', flush=True)
            return

        # Normal private workbench. Synthetic data only; no persisted browser
        # profile, recovery key screenshot or outside account is used.
        page.emulate_media(reduced_motion='no-preference')
        r = context.request.post(origin + '/api/auth/register', data={
            'name': '示例账户', 'email': 'motion-' + uuid4().hex + '@example.test',
            'password': 'Sample archive 0834 colour',
        })
        assert r.ok
        for name in ('Field 35 便携相机', '手冲水壶', '折叠台灯'):
            r = context.request.post(origin + '/api/items', data={'name': name, 'category': '数码电子'})
            assert r.ok
        page.goto(origin + '/app', wait_until='domcontentloaded')
        expect(page.locator('.item-card')).to_have_count(3)
        page.locator('#q').fill('Field 35')
        expect(page.locator('.item-card')).to_have_count(1)
        page.locator('#q').fill('')
        expect(page.locator('.item-card')).to_have_count(3)
        loc = page.locator('.item-card').filter(has_text='Field 35').first
        if touch:
            loc.evaluate("el=>el.scrollIntoView({block:'nearest',inline:'nearest',behavior:'instant'})")
            # Tap the painted heading immediately, without locator stability
            # waiting through the transition. The real hit target must be this
            # item's link, not a moving neighbour or an animation snapshot.
            b = loc.locator('h3').bounding_box()
            assert b is not None
            x, y = b['x'] + b['width'] / 2, b['y'] + b['height'] / 2
            hit = page.evaluate("([x,y])=>document.elementFromPoint(x,y)?.closest('a')?.getAttribute('href')", [x, y])
            assert hit == loc.get_attribute('href'), (profile, hit, loc.get_attribute('href'))
            page.touchscreen.tap(x,y)
        else:
            loc.click()
        expect(page.locator('h1')).to_contain_text('Field 35')
        page.emulate_media(reduced_motion='reduce')
        expect_settled()
        press('a.back')
        expect(page.locator('.item-card')).to_have_count(3)
        expect_settled()
        press('[data-act=add]')
        expect(page.locator('dialog[open]')).to_be_visible()
        page.locator('#modal-form [name=name]').fill('便携收纳袋')
        page.keyboard.press('Escape')
        expect(page.locator('[data-act=discard]')).to_be_visible()
        press('[data-act=discard]')
        expect(page.locator('dialog[open]')).to_have_count(0)
        expect(page.locator('[data-act=add]').first).to_be_focused()
        expect_settled()
        assert_width()
        assert local_vendor and not external and not errors, (profile, local_vendor, external, errors)
        print(f'PASS · {profile} {width}×{height}: 连续操作、系统减少动效、真实资料输出、焦点及同源资源。', flush=True)
    finally:
        context.close()


if __name__ == '__main__':
    engine = os.environ.get('FOLIORILL_BROWSER_ENGINE', 'chromium')
    with isolated_server() as origin, sync_playwright() as p:
        options = {}
        if engine == 'chromium' and os.environ.get('CHROMIUM_EXECUTABLE'):
            options['executable_path'] = os.environ['CHROMIUM_EXECUTABLE']
        with getattr(p, engine).launch(**options) as browser:
            for args in PROFILES:
                run(browser, origin, *args)
            run(browser, origin, *PROFILES[1], missing_vendor=True)
