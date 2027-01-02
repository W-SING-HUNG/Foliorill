"""Complete desktop, phone and tablet journeys with real pointer events and rotation.

Chromium device emulation is a browser test, not a physical-device certification.
"""
from __future__ import annotations

from datetime import date, timedelta
import io
import json
import os
from pathlib import Path
import tempfile
from uuid import uuid4
import zipfile

from PIL import Image
from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = 'Example device passphrase 2027!'
PROFILES = {
    'desktop': {'viewport': {'width': 1440, 'height': 900}, 'has_touch': False, 'is_mobile': False, 'device_scale_factor': 1},
    'phone': {'viewport': {'width': 390, 'height': 844}, 'has_touch': True, 'is_mobile': True, 'device_scale_factor': 3},
    'tablet': {'viewport': {'width': 820, 'height': 1180}, 'has_touch': True, 'is_mobile': True, 'device_scale_factor': 2,
               'user_agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15'},
}
LANDSCAPE = {'phone': {'width': 844, 'height': 390}, 'tablet': {'width': 1180, 'height': 820}}


def device(browser, origin, profile, directory):
    options = PROFILES[profile]
    touch = options['has_touch']
    context = browser.new_context(**options, locale='zh-CN', timezone_id='Asia/Shanghai', accept_downloads=True, reduced_motion='reduce', permissions=['clipboard-read','clipboard-write'])
    second_context = browser.new_context(**options, locale='zh-CN', timezone_id='Asia/Shanghai', accept_downloads=True, reduced_motion='reduce', permissions=['clipboard-read','clipboard-write'])
    recipient_context = browser.new_context(**options, locale='zh-CN', timezone_id='Asia/Shanghai', accept_downloads=True, reduced_motion='reduce', permissions=['clipboard-read','clipboard-write'])
    for c in (context, second_context, recipient_context):
        c.add_init_script("window.devicePointers=[];document.addEventListener('pointerdown', e=>window.devicePointers.push(e.pointerType),true);")
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    artifact = os.environ.get('FOLIORILL_TEST_ARTIFACTS')
    metrics = []
    steps = []
    def snap(p, name):
        if artifact:
            out = Path(artifact) / profile
            out.mkdir(parents=True, exist_ok=True)
            if not p.locator('#finish-key:visible').count():
                p.screenshot(path=out/(name+'.png'), animations='disabled', scale='css')
    def bounds(p, stage):
        info = p.evaluate("""()=>({width:innerWidth,height:innerHeight,clientWidth:document.documentElement.clientWidth,scrollWidth:document.documentElement.scrollWidth,scrollX:window.scrollX,orientation:matchMedia('(orientation: landscape)').matches?'landscape':'portrait',coarse:matchMedia('(pointer: coarse)').matches,dpr:devicePixelRatio})""")
        assert info['scrollWidth'] <= info['clientWidth'] + 1 and abs(info['scrollX']) <= 1, (profile, stage, info)
        assert info['coarse'] == touch, (profile, stage, info)
        return info
    def press(p, loc, name=None):
        loc = loc.first
        expect(loc).to_be_visible()
        loc.scroll_into_view_if_needed()
        if name:
            box = loc.bounding_box()
            assert box, (profile, name)
            metrics.append({'action':name,'width':round(box['width'],1),'height':round(box['height'],1),'viewport':p.viewport_size, 'mode':'touch' if touch else 'mouse'})
            if touch:
                assert min(box['width'], box['height']) >= 43.9, (profile, name, box)
        if touch:
            loc.tap()
        else:
            loc.click()
    def check_label(p, container, selector):
        radio = container.locator(selector).first
        # Actuate the control via a native pointer event, not JS assignment.
        if not radio.is_checked():
            press(p, radio)
        expect(radio).to_be_checked()
    def rotate(p, stage, landscape):
        if not touch:
            return
        p.set_viewport_size(LANDSCAPE[profile] if landscape else options['viewport'])
        info = bounds(p, stage)
        assert (info['orientation'] == 'landscape') == landscape, (profile, stage, info)
        snap(p, stage)
    def dialog_ok(p, stage):
        p.locator('#dialog').wait_for(state='visible')
        p.wait_for_timeout(120)
        box = p.locator('#dialog').bounding_box()
        assert box and box['y'] >= -1 and box['y'] + box['height'] <= p.viewport_size['height'] + 1, (profile, stage, box, p.viewport_size)
    def dates_fit(form, stage):
        # Compare to the browser's own intrinsic width, including localized date
        # segments, native picker, author font and padding. scrollWidth on the
        # host alone does not detect clipping inside a native control.
        sizes = form.locator('input[type="date"]').evaluate_all("""nodes => nodes.map(input => {
            const probe = input.cloneNode();
            probe.removeAttribute('name'); probe.removeAttribute('id'); probe.tabIndex = -1;
            probe.style.cssText = 'position:absolute;visibility:hidden;inline-size:max-content;max-inline-size:none;min-inline-size:0';
            input.parentElement.append(probe);
            const preferred = probe.getBoundingClientRect().width;
            probe.remove();
            return {name:input.name, actual:input.getBoundingClientRect().width, preferred};
        })""")
        assert len(sizes) == 3 and all(row['preferred'] > 0 and row['actual'] + 1 >= row['preferred'] for row in sizes), (profile, stage, sizes)
    def save(p):
        press(p, p.locator('#modal-form [type=submit]'), 'dialog-confirm')
    def navigate(p, route):
        if p.locator('.workspace-rail').is_visible():
            press(p,p.locator(f'.workspace-rail a[href="/{route}"]'), f'nav-{route}')
        else:
            press(p,p.locator('.workspace-menu summary'),'touch-menu')
            expect(p.locator('.workspace-menu')).to_have_attribute('open','')
            press(p,p.locator(f'.workspace-menu-links a[href="/{route}"]'),f'nav-{route}')
        expect(p).to_have_url(origin+'/'+route)
        bounds(p,'nav-'+route)
    def register(p, email, via_home=False, return_to=None):
        if via_home:
            press(p,p.locator('a[href="/register"]:visible'),'public-register')
        elif return_to:
            p.goto(origin+'/'+return_to)
            expect(p).to_have_url(origin+'/login?next=%2F'+return_to)
            press(p,p.locator('a[href^="/register"]:visible'),'register-return')
        else:
            p.goto(origin+'/register')
        expect(p.locator('#gate-form')).to_be_visible()
        p.locator('[name=name]').fill('林禾')
        p.locator('[name=email]').fill(email)
        if profile == 'desktop':
            p.locator('[name=password]').press_sequentially(PASSWORD)
        else:
            p.locator('[name=password]').fill(PASSWORD)
        press(p,p.locator('#gate-form [type=submit]'),'register-submit')
        expect(p.locator('#finish-key')).to_be_visible()
        check_label(p,p.locator('#finish-key'),'input')
        press(p,p.locator('#finish-key [type=submit]'),'finish-registration')
        expect(p).to_have_url(origin+'/'+(return_to or 'app'))
        bounds(p,'signed-in')
    try:
        page.goto(origin)
        bounds(page,'homepage')
        if profile == 'desktop':
            page.locator('#scene-tab-0').focus()
            page.keyboard.press('ArrowRight')
            expect(page.locator('#scene-tab-1')).to_have_attribute('aria-selected','true')
            page.keyboard.press('Home')
        else:
            press(page,page.locator('#scene-tab-1'),'public-service-tab')
            expect(page.locator('#scene-tab-1')).to_have_attribute('aria-selected','true')
            assert page.evaluate("window.devicePointers.includes('touch')")
        press(page,page.locator('#scene-tab-2'),'public-handoff-tab')
        expect(page.locator('#scene-tab-2')).to_have_attribute('aria-selected','true')
        snap(page,'home')
        press(page,page.locator('#hero-open'),'public-open-example')
        expect(page.locator('#tab-handoff')).to_have_attribute('aria-selected','true')
        press(page,page.locator('#tab-history'),'example-history')
        press(page,page.locator('#event-toggle'),'example-new-event')
        page.locator('#event-title').fill('检视镜头')
        press(page,page.locator('#event-form [type=submit]'),'example-save-event')
        expect(page.locator('#timeline')).to_contain_text('检视镜头')
        bounds(page,'public-example-history')
        steps.append('public home, touch/key tabs, example record')
        page.goto(origin)
        register(page,'device-'+profile+'-'+uuid4().hex[:8]+'@example.test',via_home=True)
        expect(page.get_by_role('heading',name='我的物品')).to_be_visible()
        snap(page,'workspace-empty')
        press(page,page.locator('[data-act=add]'),'new-item')
        form=page.locator('#modal-form')
        form.locator('[name=name]').fill('Field 35 便携相机')
        form.locator('[name=brand]').fill('拾光')
        form.locator('[name=model]').fill('F35-S')
        form.locator('[name=category]').select_option(label='数码电子')
        form.locator('[name=purchased_on]').fill((date.today()-timedelta(days=20)).isoformat())
        form.locator('[name=warranty_until]').fill((date.today()+timedelta(days=14)).isoformat())
        dialog_ok(page,'new-item-portrait')
        dates_fit(form, 'portrait dates')
        if touch:
            rotate(page,'new-item-landscape',True)
            dialog_ok(page,'new-item-landscape')
            dates_fit(form, 'landscape dates')
            expect(form.locator('[name=name]')).to_have_value('Field 35 便携相机')
            expect(form.locator('[name=model]')).to_have_value('F35-S')
            rotate(page,'new-item-portrait',False)
            dialog_ok(page,'new-item-portrait')
        save(page)
        expect(page.get_by_role('heading',name='Field 35 便携相机')).to_be_visible()
        press(page,page.locator('[data-act=event]'),'add-event')
        form.locator('[name=title]').fill('清洁镜头')
        form.locator('[name=notes]').fill('合成验收资料')
        save(page)
        expect(page.locator('#events')).to_contain_text('清洁镜头')
        image_buffer=io.BytesIO()
        with Image.open(ROOT/'web/showcase/field35-receipt.png') as source:
            source.convert('RGB').save(image_buffer,format='JPEG',quality=94)
        image_bytes=image_buffer.getvalue()
        press(page,page.locator('[data-act=upload]'),'open-upload')
        # The browser-selected fixture substitutes for the OS file picker; no real camera is used.
        page.locator('[name=file]').set_input_files({'name':'购买凭证.jpg','mimeType':'image/jpeg','buffer':image_bytes})
        save(page)
        expect(page.locator('#files')).to_contain_text('购买凭证.jpg')
        press(page,page.get_by_role('button',name='查看凭证：购买凭证.jpg'),'view-receipt')
        expect(page.locator('.receipt-image img')).to_be_visible()
        assert page.locator('.receipt-image img').evaluate('e=>e.complete && e.naturalWidth>0')
        press(page,page.locator('#dialog [data-act=close]:visible'),'close-receipt')
        snap(page,'record')
        steps.append('register, new item, typed draft survives rotation, event, real uploaded image')
        press(page,page.get_by_role('link',name='制作售后资料单'),'service-kit')
        expect(page.get_by_role('heading',name='制作售后资料单')).to_be_visible()
        edit=page.locator('#case-editor');paper=page.locator('#case-paper')
        small=page.locator('.case-small-nav [data-view-to=edit]')
        if small.is_visible():press(page,small,'service-edit-tab')
        page.locator('#case-description').fill('镜头对焦时偶尔卡顿。')
        page.locator('#case-request').fill('请检查并告知维修时间。')
        check_label(page,edit,'input[name=attachment_ids]')
        check_label(page,edit,'input[name=event_ids]')
        press(page,edit.get_by_role('button',name='查看凭证：购买凭证.jpg'),'service-view-file')
        expect(page.locator('#case-lightbox img')).to_be_visible()
        press(page,page.locator('#case-lightbox [data-case=close-image]'),'service-close-file')
        if touch:
            rotate(page,'service-landscape',True)
            expect(page.locator('#case-description')).to_have_value('镜头对焦时偶尔卡顿。')
            expect(edit.locator('input[name=attachment_ids]:checked')).to_have_count(1)
            if profile=='tablet':
                # A wide touch device with a desktop-identifying UA may be narrowed by
                # its split-view window without reloading or navigating the current form.
                assert 'Macintosh' in page.evaluate('navigator.userAgent') and page.evaluate('navigator.maxTouchPoints')>0
                same_url=page.url
                page.set_viewport_size({'width':507,'height':820})
                bounds(page,'tablet-split-view')
                assert page.url==same_url
                expect(page.locator('#case-description')).to_have_value('镜头对焦时偶尔卡顿。')
                expect(page.locator('#case-request')).to_have_value('请检查并告知维修时间。')
                expect(edit.locator('input[name=event_ids]:checked')).to_have_count(1)
                expect(edit.locator('input[name=attachment_ids]:checked')).to_have_count(1)
                snap(page,'service-tablet-split-edit')
            else:
                rotate(page,'service-portrait',False)
        if page.locator('.case-small-nav [data-view-to=proof]').is_visible():press(page,page.locator('.case-small-nav [data-view-to=proof]'),'service-preview-tab')
        expect(paper).to_be_visible()
        expect(paper).to_contain_text('镜头对焦时偶尔卡顿。')
        expect(paper).to_contain_text('购买凭证.jpg')
        snap(page,'service-review')
        press(page,page.locator('[data-case=copy]'),'service-copy')
        expect(page.locator('#case-message')).to_contain_text('说明已复制')
        copied=page.evaluate('navigator.clipboard.readText()')
        with page.expect_download() as dl:press(page,page.locator('[data-case=download]'),'service-download')
        with zipfile.ZipFile(dl.value.path()) as z:
            files=[n for n in z.namelist() if n.startswith('files/')]
            assert len(files)==1 and z.read(files[0])==image_bytes
            assert '镜头对焦时偶尔卡顿。' in z.read('request.txt').decode()
            assert z.read('request.txt') == copied.encode('utf-8-sig')
        if profile=='tablet':
            assert page.viewport_size['width']==507
            bounds(page,'tablet-split-proof-download')
            snap(page,'service-tablet-split-proof')
            rotate(page,'service-portrait',False)
        page.evaluate('window.print=()=>{window.printRequested=true}')
        press(page,page.locator('[data-case=print]'),'service-print')
        page.wait_for_function('window.printRequested===true')
        page.emulate_media(media='print')
        expect(paper).to_be_visible();expect(edit).not_to_be_visible()
        pdf=page.pdf(format='A4');assert pdf.startswith(b'%PDF') and len(pdf)>5000
        page.emulate_media(media='screen')
        steps.append('selective service sheet, receipt preview, touch tab, rotation, ZIP and A4 print content')
        navigate(page,'app')
        expect(page.locator('.item-card').filter(has_text='Field 35 便携相机').first).to_be_visible()
        snap(page,'workspace')
        press(page,page.get_by_role('link',name='Field 35 便携相机',exact=False).first,'open-item')
        expect(page.get_by_role('heading',name='Field 35 便携相机')).to_be_visible()
        press(page,page.get_by_role('button',name='归档物品',exact=True),'archive-item')
        save(page);expect(page.locator('.record-state')).to_contain_text('已归档')
        expect(page.locator('#files')).to_contain_text('购买凭证.jpg')
        press(page,page.get_by_role('button',name='恢复为在用'),'restore-item')
        save(page);expect(page.locator('.record-state')).to_contain_text('在用档案')
        press(page,page.locator('[data-act=share]'),'create-handoff')
        check_label(page,form,'input[value="brand"]')
        save(page)
        handoff=page.locator('#share-value').input_value();assert '/p/' in handoff
        visitor=recipient_context.new_page();visitor.on('pageerror',lambda exc:errors.append(str(exc)))
        visitor.goto(handoff)
        expect(visitor.get_by_role('heading',name='Field 35 便携相机')).to_be_visible()
        expect(visitor.locator('#save')).to_have_text('登录后存入我的档案')
        bounds(visitor,'guest-handoff');snap(visitor,'guest-handoff')
        press(page,page.locator('#dialog [data-act=close]:visible'),'close-handoff')
        navigate(page,'import')
        page.locator('#paste').fill('物品名称,品牌,购买日期\n青砚折叠台灯,松间,2026-12-01\n听岬头戴耳机,听岬,2026-02-31')
        press(page,page.locator('#preview'),'import-preview')
        expect(page.locator('#rows tr')).to_have_count(2)
        press(page,page.locator('#mapping-details summary'),'import-mapping')
        expect(page.locator('#map select').first).to_be_visible()
        press(page,page.locator('#mapping-details summary'),'import-collapse-mapping')
        press(page,page.get_by_role('button',name='编辑第 3 行'),'import-edit-row')
        page.locator('#edit [name=purchased_on]').fill('2026-02-28')
        if touch:
            rotate(page,'import-edit-landscape',True)
            expect(page.locator('#edit [name=purchased_on]')).to_have_value('2026-02-28')
            rotate(page,'import-edit-portrait',False)
        press(page,page.locator('#edit [type=submit]'),'import-confirm-row')
        expect(page.locator('#save')).to_have_text('确认导入 2 件')
        snap(page,'import-review')
        press(page,page.locator('#save'),'import-confirm')
        expect(page.locator('#done')).to_be_visible()
        assert len(context.request.get(origin+'/api/items').json()['items'])==3
        steps.append('archive/restore with originals; public handoff; import mapping and corrected typed row through rotation')
        navigate(page,'backup')
        expect(page.locator('#backup-page')).to_be_visible()
        press(page,page.locator('#export-button'),'backup-prepare')
        expect(page.locator('#save-backup')).to_be_visible(timeout=30000)
        with page.expect_download() as dl:press(page,page.locator('#save-backup'),'backup-download')
        archive=directory/(profile+'-backup.zip');dl.value.save_as(archive)
        with zipfile.ZipFile(archive) as z:assert z.testzip() is None
        restore_page=second_context.new_page();restore_page.on('pageerror',lambda exc:errors.append(str(exc)))
        register(restore_page,'restore-'+profile+'-'+uuid4().hex[:8]+'@example.test',return_to='backup')
        expect(restore_page.locator('#backup-page')).to_be_visible()
        expect(restore_page.locator('#backup-file')).to_be_enabled()
        restore_page.locator('#backup-file').set_input_files(archive)
        expect(restore_page.locator('#preview-items')).to_have_text('3',timeout=30000)
        if touch:
            rotate(restore_page,'backup-landscape',True)
            expect(restore_page.locator('#preview-items')).to_have_text('3')
            rotate(restore_page,'backup-portrait',False)
        check_label(restore_page,restore_page.locator('#restore-preview'),'#confirm-restore')
        snap(restore_page,'backup-review')
        press(restore_page,restore_page.locator('#restore-button'),'backup-restore')
        expect(restore_page.locator('#backup-message')).to_contain_text('恢复完成',timeout=40000)
        rows=second_context.request.get(origin+'/api/items').json()['items'];assert len(rows)==3
        restored=next(i for i in rows if i['name']=='Field 35 便携相机')
        detail=second_context.request.get(origin+'/api/items/'+restored['id']).json()['item']
        assert len(detail['events'])==1 and len(detail['attachments'])==1
        assert second_context.request.get(origin+'/api/items/'+restored['id']+'/attachments/'+detail['attachments'][0]['id']).body()==image_bytes
        navigate(restore_page,'account');expect(restore_page.get_by_role('heading',name='账户设置')).to_be_visible();snap(restore_page,'account')
        steps.append('complete personal ZIP backup, choose archive, rotate review, restore empty account, exact receipt bytes, account navigation')
        assert not errors,errors
        if artifact:
            out=Path(artifact)/profile
            out.mkdir(parents=True,exist_ok=True)
            (out/'journey.json').write_text(json.dumps({'profile':profile,'touch':touch,'viewport':options['viewport'],'landscape':LANDSCAPE.get(profile),'steps':steps,'targets':metrics},ensure_ascii=False,indent=2),encoding='utf-8')
        print(f'PASS · {profile}: {len(steps)} complete task groups, {len(metrics)} target measurements; touch={touch}; rotation={touch}',flush=True)
        if touch:
            smaller=[m['action'] for m in metrics if min(m['width'],m['height'])<44]
            print('Touch targets below 44 CSS pixels (comfort review): '+', '.join(sorted(set(smaller))),flush=True)
    except BaseException:
        print('FAIL context',profile,page.url,'steps',steps,'last targets',metrics[-4:],flush=True)
        snap(page,'failed')
        raise
    finally:
        context.close();second_context.close();recipient_context.close()


def main():
    chosen=os.environ.get('FOLIORILL_DEVICE_PROFILE')
    if chosen not in (None,*PROFILES):raise ValueError('Unknown device profile')
    with isolated_server() as origin, tempfile.TemporaryDirectory(prefix='foliorill-three-devices-') as d, sync_playwright() as pw:
        exe=os.environ.get('CHROMIUM_EXECUTABLE')
        with pw.chromium.launch(headless=True,**({'executable_path':exe} if exe else {})) as browser:
            for profile in ([chosen] if chosen else PROFILES):device(browser,origin,profile,Path(d))


if __name__=='__main__':main()
