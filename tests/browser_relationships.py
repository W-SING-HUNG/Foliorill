"""Private record/original relationships and explicit service packet selection."""
from __future__ import annotations
import io
import os
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote
from uuid import uuid4
from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright, expect
from browser_material_lookup import register, request
from browser_workspace import isolated_server
from browser_locale_workspace import select_preference
from browser_locale_service import check_local_text, set_text_scale
from browser_long_viewers import reachable, measure_hit, press_share_choice

def pdf(mark):
    content = ('BT /F1 16 Tf 50 730 Td (Service invoice ' + mark + ') Tj 0 -32 Td (Field camera repair - focus motor) Tj ET').encode()
    objs = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>', b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>', b'<< /Length ' + str(len(content)).encode() + b' >>\nstream\n' + content + b'\nendstream', b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    output = bytearray(b'%PDF-1.4\n')
    offsets = [0]
    for j, obj in enumerate(objs, 1):
        offsets.append(len(output))
        output += str(j).encode() + b' 0 obj\n' + obj + b'\nendobj\n'
    xref = len(output)
    output += b'xref\n0 6\n0000000000 65535 f \n' + b''.join((f'{n:010d} 00000 n \n'.encode() for n in offsets[1:]))
    output += b'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n' + str(xref).encode() + b'\n%%EOF\n'
    return bytes(output)
PDF_A, PDF_B = (pdf('A'), pdf('B'))
assert len(PDF_A) == len(PDF_B) and PDF_A != PDF_B

def photo():
    im = Image.new('RGB', (480, 320), '#f1efe8')
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((34, 30, 446, 287), radius=24, fill='#d3d2c5', outline='#4c6457', width=4)
    d.ellipse((154, 72, 326, 244), fill='#394f48', outline='#1a4f47', width=7)
    d.ellipse((189, 107, 291, 209), fill='#8ea79a')
    d.rectangle((375, 70, 420, 110), fill='#bcb49c')
    out = io.BytesIO()
    im.save(out, format='JPEG', quality=90)
    return out.getvalue()
IMAGE = photo()

def seed(browser, origin):
    """Create two independent records with equal-size, same-name but byte-distinct PDFs."""
    with browser.new_context(locale='zh-CN', timezone_id='Asia/Shanghai') as ctx:
        register(ctx, origin, 'Foliorill example')
        fixtures = {}
        for lang in ('zh-CN', 'en'):
            en = lang == 'en'
            t = lambda zh, eng: eng if en else zh
            item = request(ctx, origin, 'POST', '/api/items', data={'name': t('Field X35 便携相机', 'Field X35 camera'), 'brand': 'Field', 'model': 'X35', 'category': t('数码电子', 'Electronics'), 'purchased_on': '2026-08-21', 'warranty_until': '2028-08-20', 'merchant': t('方寸相机店', 'Frame & Lens')})['item']
            path = '/api/items/' + item['id']
            ids = []
            bytes_by = {}
            for name, mime, payload in ((t('维修凭证 0318.pdf', 'Service invoice 0318.pdf'), 'application/pdf', PDF_A), (t('维修凭证 0318.pdf', 'Service invoice 0318.pdf'), 'application/pdf', PDF_B), (t('对焦马达复测.jpg', 'Focus motor after repair.jpg'), 'image/jpeg', IMAGE), (t('保修卡.pdf', 'Warranty card.pdf'), 'application/pdf', pdf('W'))):
                before = {f['id'] for f in item['attachments']}
                item = request(ctx, origin, 'POST', path + '/attachments', multipart={'file': {'name': name, 'mimeType': mime, 'buffer': payload}})['item']
                new = next((f['id'] for f in item['attachments'] if f['id'] not in before))
                ids.append(new)
                bytes_by[new] = payload
            evs = []
            for title, kind, date, note in [(t('更换对焦马达', 'Replace autofocus motor'), '维修', '2026-12-27', t('维修后对焦恢复正常，保留维修单据与实拍记录。', 'Autofocus restored after repair. Keep the invoice and inspection photo.')), (t('复测自动对焦', 'Follow-up autofocus check'), '保养', '2026-12-28', t('连续对焦10次，未出现卡顿。', 'Ten focus cycles completed without interruption.'))]:
                before = {x['id'] for x in item['events']}
                chosen = [ids[len(evs)], ids[2]]
                item = request(ctx, origin, 'POST', path + '/events?include=relationships', headers={'If-Match': '"' + item['updated_at'] + '"'}, data={'title': title, 'kind': kind, 'date': date, 'notes': note, 'attachment_ids': chosen})['item']
                evs.append(next((x['id'] for x in item['events'] if x['id'] not in before)))
            actual = request(ctx, origin, 'GET', path + '?include=relationships')['item']
            a, b = [next((f for f in actual['attachments'] if f['id'] == i)) for i in ids[:2]]
            assert a['id'] != b['id'] and a['name'] == b['name'] and (a['size'] == b['size']) and (bytes_by[a['id']] != bytes_by[b['id']])
            fixtures[lang] = {'item': actual, 'ids': ids, 'eventIds': evs, 'links': {evs[0]: [ids[0], ids[2]], evs[1]: [ids[1], ids[2]]}, 'bytes': bytes_by}
        return (ctx.storage_state(), fixtures)

def measure(page, key, group, selector, minsize):
    loc = page.locator(selector)
    for j in range(loc.count()):
        c = loc.nth(j)
        if not c.is_visible():
            continue
        hit = reachable(page, c, minsize)

def click(page, control, touch):
    expect(control).to_be_visible()
    control.tap() if touch else control.click()

def choice_press(page, label, touch):
    if touch:
        press_share_choice(page, label)
    else:
        label.click()

def cancel(page):
    dialog = page.locator('#dialog')
    if not dialog.is_visible():
        return
    control = dialog.locator('.dfoot [data-act=close]')
    control.click()
    discard = dialog.locator('#discard-panel [data-act=discard]')
    if discard.is_visible():
        discard.click()
    expect(dialog).to_be_hidden()

def root_text(page, selector, scope):
    check_local_text(page, selector)
    root = page.evaluate('()=>[document.documentElement.clientWidth,document.documentElement.scrollWidth]')
    assert root[1] <= root[0] + 1, (scope, root)
    if page.locator('#dialog').is_visible():
        box = page.locator('#dialog').evaluate('e=>({w:e.clientWidth,s:e.scrollWidth,r:e.getBoundingClientRect().right})')
        assert box['s'] <= box['w'] + 1, box

def measure_label(page, label, key, group):
    checkbox = label.locator('input')
    checkbox.scroll_into_view_if_needed()
    area = measure_hit(label)
    target = measure_hit(checkbox)
    if not target['hit'] or min(area['visibleW'], area['visibleH']) < 47.9:
        checkbox.evaluate("e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'})")
        area = measure_hit(label)
        target = measure_hit(checkbox)
    assert min(area['w'], area['h'], area['visibleW'], area['visibleH']) >= 47.9, (key, area)
    assert target['hit'] and target['visibleW'] > 0 and (target['visibleH'] > 0), (key, target)

def actual_item(ctx, origin, iid):
    return request(ctx, origin, 'GET', '/api/items/' + iid + '?include=relationships')['item']

def actual_ids(ctx, origin, iid, eid):
    return set(next((ev for ev in actual_item(ctx, origin, iid)['events'] if ev['id'] == eid))['attachment_ids'])

def open_editor(page, eid, touch, links=False):
    if links:
        trigger = page.locator(f'[data-rel-event="{eid}"] > summary')
        if trigger.locator('xpath=..').get_attribute('open') is None:
            click(page, trigger, touch)
        click(page, page.locator(f'[data-act=edit-event-links][data-id="{eid}"]'), touch)
    else:
        click(page, page.locator(f'#events [data-act=edit-event][data-id="{eid}"]'), touch)
    form = page.locator('#modal-form[data-editor=event]')
    expect(form).to_be_visible()
    root = form.locator('#relation-picker')
    if root.get_attribute('open') is None:
        click(page, root.locator('summary'), touch)
    expect(root).to_have_attribute('open', '')
    return form

def toggle_choice(page, form, aid, touch, checked):
    box = form.locator(f'input[name=attachment_ids][value="{aid}"]')
    if box.is_checked() != checked:
        choice_press(page, box.locator('xpath=..'), touch)
    expect(box).to_be_checked() if checked else expect(box).not_to_be_checked()

def save(page, form, touch):
    click(page, form.locator('.dfoot [type=submit]'), touch)
    expect(page.locator('#dialog')).to_be_hidden()
    expect(page.locator("#dialog #relation-picker")).to_have_count(0)

def run_state(browser, origin, state, fixture, lang, w, h, scale):
    """Exercise an actual record, exact original, native selection and packet in one viewport."""
    touch = w < 1000
    minimum = 48 if touch else 44
    key = f'{lang}-{w}x{h}-{scale}'
    item = fixture['item']
    iid = item['id']
    fids = fixture['ids']
    evs = fixture['eventIds']
    print('STATE', key, flush=True)
    with browser.new_context(storage_state=state, viewport={'width': w, 'height': h}, locale=lang, timezone_id='Asia/Shanghai', has_touch=touch, is_mobile=touch, reduced_motion='reduce' if scale == 200 else 'no-preference', accept_downloads=True) as ctx:
        page = ctx.new_page()
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(origin + '/app?lang=' + lang + '#item/' + iid)
        expect(page.locator('.detail-hero h1')).to_have_text(item['name'])
        if page.locator('html').get_attribute('lang') != lang:
            select_preference(page, 'data-locale-select', lang)
        expect(page.locator('html')).to_have_attribute('lang', lang)
        set_text_scale(page, scale)
        if scale == 200:
            page.evaluate("document.documentElement.style.setProperty('--font','DejaVu Sans, Noto Sans CJK SC, sans-serif')")
        page.evaluate('document.fonts.ready')
        assert actual_ids(ctx, origin, iid, evs[0]) == {fids[0], fids[2]}
        event = page.locator(f'#events [data-rel-event="{evs[0]}"]')
        expect(event).to_be_visible()
        click(page, event.locator('summary'), touch)
        expect(event).to_have_attribute('open', '')
        event.locator('summary').scroll_into_view_if_needed()
        measure(page, key, 'history', '#events .rel-disclosure > summary', minimum)
        measure(page, key, 'history', '#events .rel-disclosure[open] .rel-btn', minimum)
        root_text(page, '#events .rel-disclosure > summary,#events .rel-item-copy strong,#events .rel-btn', 'history')
        check = event.locator(f'[data-rel-download="{fids[0]}"]')
        with page.expect_download() as got:
            click(page, check, touch)
        assert Path(got.value.path()).read_bytes() == fixture['bytes'][fids[0]] and got.value.suggested_filename.startswith('1-'), got.value.suggested_filename
        reverse = page.locator(f'#files [data-rel-reverse="{fids[2]}"]')
        click(page, reverse.locator('summary'), touch)
        expect(reverse).to_have_attribute('open', '')
        reverse.locator('summary').scroll_into_view_if_needed()
        measure(page, key, 'files', '#files .rel-disclosure > summary', minimum)
        measure(page, key, 'files', '#files .rel-disclosure[open] .rel-btn', minimum)
        root_text(page, '#files .rel-disclosure > summary,#files .rel-item-copy strong,#files .rel-btn', 'files')
        click(page, reverse.locator(f'[data-rel-jump-event="{evs[0]}"]'), touch)
        expect(page.locator(f'#events [data-record-entry="{evs[0]}"]')).to_be_focused()
        click(page, page.locator('[data-rel-return]'), touch)
        assert reverse.evaluate('e=>e.contains(document.activeElement)')
        form = open_editor(page, evs[0], touch, links=True)
        title = form.locator('[name=title]')
        before = title.input_value()
        if w in (320, 390, 820, 1440):
            form.locator('#relation-picker .rel-choice-row').first.scroll_into_view_if_needed()
        for label in form.locator('.rel-choice').all():
            measure_label(page, label, key, 'editor')
        measure(page, key, 'editor', '#relation-picker > summary', minimum)
        measure(page, key, 'editor', '#relation-picker .rel-btn', minimum)
        expect(form.locator(f'input[name=attachment_ids][value="{fids[0]}"]')).to_be_checked()
        expect(form.locator(f'input[name=attachment_ids][value="{fids[1]}"]')).not_to_be_checked()
        with page.expect_download() as got:
            click(page, form.locator(f'[data-rel-check="{fids[1]}"]'), touch)
        assert Path(got.value.path()).read_bytes() == fixture['bytes'][fids[1]] and got.value.suggested_filename.startswith('2-')
        expect(title).to_have_value(before)
        preview = form.locator(f'[data-rel-inline-view="{fids[2]}"]')
        click(page, preview, touch)
        expect(preview).to_have_attribute('aria-expanded', 'true')
        figure = form.locator(f'#rel-preview-{fids[2]}')
        expect(figure).to_be_visible()
        page.wait_for_function('id=>document.getElementById(id).querySelector("img")?.naturalWidth>0', arg='rel-preview-' + fids[2])
        expect(title).to_have_value(before)
        measure(page, key, 'inline-reader', '#relation-picker .reader-controls button:not([disabled])', minimum)
        figure.scroll_into_view_if_needed()
        click(page, preview, touch)
        toggle_choice(page, form, fids[0], touch, False)
        toggle_choice(page, form, fids[1], touch, True)
        root_text(page, '#relation-picker > summary,#relation-picker .rel-item-copy strong,#relation-picker .rel-btn,#relation-picker .rel-help', 'editor')
        measure(page, key, 'editor-footer', '#modal-form[data-editor=event] .dfoot button', minimum)
        save(page, form, touch)
        assert actual_ids(ctx, origin, iid, evs[0]) == {fids[1], fids[2]}
        form = open_editor(page, evs[0], touch)
        toggle_choice(page, form, fids[0], touch, True)
        toggle_choice(page, form, fids[1], touch, False)
        save(page, form, touch)
        assert actual_ids(ctx, origin, iid, evs[0]) == {fids[0], fids[2]}
        click(page, page.locator('#events [data-act=event]'), touch)
        form = page.locator('#modal-form[data-editor=event]')
        expect(form).to_be_visible()
        name = 'Focus inspection ' + key
        form.locator('[name=title]').fill(name)
        click(page, form.locator('#relation-picker > summary'), touch)
        assert form.locator('input[name=attachment_ids]:checked').count() == 0
        toggle_choice(page, form, fids[3], touch, True)
        save(page, form, touch)
        fresh = actual_item(ctx, origin, iid)
        new = next((ev for ev in fresh['events'] if ev['title'] == name))
        assert set(new['attachment_ids']) == {fids[3]}
        click(page, page.locator(f'''#events [data-act=delete-event][data-id="{new['id']}"]'''), touch)
        expect(page.locator('[data-rel-delete-impact]')).to_be_visible()
        root_text(page, '[data-rel-delete-impact],[data-rel-delete-impact] p,[data-rel-delete-impact] strong', 'delete-record')
        measure(page, key, 'delete-record', '#dialog .dfoot button', minimum)
        click(page, page.locator('#dialog button[type=submit]'), touch)
        expect(page.locator('#dialog')).to_be_hidden()
        fresh = actual_item(ctx, origin, iid)
        assert new['id'] not in {e['id'] for e in fresh['events']} and fids[3] in {f['id'] for f in fresh['attachments']}
        click(page, page.locator(f'#files [data-act=delete-file][data-id="{fids[2]}"]'), touch)
        expect(page.locator('[data-rel-delete-impact]')).to_be_visible()
        measure(page, key, 'delete-file', '#dialog .dfoot button', minimum)
        cancel(page)
        click(page, page.locator(f'a[href="#case/{iid}"]'), touch)
        expect(page.locator('.case-work')).to_be_visible()
        eventChoice = page.locator(f'input[name=event_ids][value="{evs[0]}"]')
        choice_press(page, eventChoice.locator('xpath=..'), touch)
        expect(eventChoice).to_be_checked()
        note = page.locator(f'[data-case-rel-note="{evs[0]}"]')
        expect(note).to_be_visible()
        assert page.locator('input[name=attachment_ids]:checked').count() == 0
        note.scroll_into_view_if_needed()
        measure(page, key, 'case', '[data-case-rel-note]:not([hidden]) .rel-btn', minimum)
        click(page, note.locator('[data-case-rel-review]'), touch)
        exact = page.locator(f'input[name=attachment_ids][value="{fids[0]}"]')
        expect(exact).to_be_focused()
        assert page.locator('input[name=attachment_ids]:checked').count() == 0
        choice_press(page, exact.locator('xpath=..'), touch)
        expect(exact).to_be_checked()
        assert page.locator('input[name=attachment_ids]:checked').count() == 1
        expect(page.locator(f'input[name=attachment_ids][value="{fids[1]}"]')).not_to_be_checked()
        if page.locator('.case-small-nav [data-view-to=proof]').is_visible():
            click(page, page.locator('.case-small-nav [data-view-to=proof]'), touch)
        linked = page.locator('#case-paper .case-doc-linked')
        expect(linked).to_be_visible()
        assert linked.locator('span').count() == 1 and '01' in linked.inner_text()
        assert page.locator('#case-paper .case-doc-file').count() == 1 and '01' in page.locator('#case-paper .case-doc-file').inner_text()
        linked.scroll_into_view_if_needed()
        root_text(page, '#case-paper .case-doc-linked,#case-paper .case-doc-linked span,#case-paper .case-doc-file', 'case-output')
        assert not errors, errors
        print('PASS STATE', key, 'real CRUD, precise bytes, links retained, explicit packet selection', flush=True)

def revised(ctx, origin, iid, method, suffix, **data):
    item = actual_item(ctx, origin, iid)
    path = '/api/items/' + iid + suffix + '?include=relationships'
    options = {'headers': {'If-Match': '"' + item['updated_at'] + '"'}}
    if data:
        options['data'] = data
    return request(ctx, origin, method, path, **options)['item']

def start_page(browser, origin, state, fixture, lang, w=390, h=844, scale=100):
    ctx = browser.new_context(storage_state=state, viewport={'width': w, 'height': h}, locale=lang, timezone_id='Asia/Shanghai', has_touch=True, is_mobile=True, accept_downloads=True, reduced_motion='reduce' if scale == 200 else 'no-preference')
    page = ctx.new_page()
    page.goto(origin + '/app?lang=' + lang + '#item/' + fixture['item']['id'])
    expect(page.locator('.detail-hero h1')).to_have_text(fixture['item']['name'])
    if page.locator('html').get_attribute('lang') != lang:
        select_preference(page, 'data-locale-select', lang)
    set_text_scale(page, scale)
    if scale == 200:
        page.evaluate("document.documentElement.style.setProperty('--font','DejaVu Sans, Noto Sans CJK SC, sans-serif')")
    page.evaluate('document.fonts.ready')
    return (ctx, page)

def two_reverse_sources(browser, origin, state, fixture, language):
    """Return to the last explicitly chosen original, even when filenames coincide."""
    ctx, page = start_page(browser, origin, state, fixture, language)
    ids = fixture['ids']
    events = fixture['eventIds']
    try:
        # This image is linked from both records. Opening the older record's
        # own action must return focus to that exact action, not its peer.
        relations = page.locator(f'#events [data-rel-event="{events[0]}"]')
        click(page, relations.locator('summary'), True)
        preview = relations.locator(f'[data-act=preview-linked-file][data-id="{ids[2]}"]')
        click(page, preview, True)
        reader = page.locator('#dialog.receipt-reader-dialog')
        expect(reader).to_be_visible()
        page.wait_for_function('document.querySelector("#dialog .reader-canvas img")?.naturalWidth > 0')
        with page.expect_download() as download:
            click(page, reader.locator('.dfoot a[download]'), True)
        assert Path(download.value.path()).read_bytes() == fixture['bytes'][ids[2]]
        page.keyboard.press('Escape')
        expect(reader).to_be_hidden()
        expect(preview).to_be_focused()
        first = page.locator(f'#files [data-rel-reverse="{ids[0]}"]')
        click(page, first.locator('summary'), True)
        click(page, first.locator(f'[data-rel-jump-event="{events[0]}"]'), True)
        expect(page.locator(f'#events [data-record-entry="{events[0]}"]')).to_be_focused()
        second = page.locator(f'#files [data-rel-reverse="{ids[1]}"]')
        click(page, second.locator('summary'), True)
        source = second.locator(f'[data-rel-jump-event="{events[1]}"]')
        click(page, source, True)
        expect(page.locator(f'#events [data-record-entry="{events[1]}"]')).to_be_focused()
        click(page, page.locator('[data-rel-return]'), True)
        expect(source).to_be_focused()
        # Discarding a modified relationship preserves stored links and
        # releases the former private picker before opening another surface.
        form = open_editor(page, events[1], True, links=True)
        toggle_choice(page, form, ids[1], True, False)
        click(page, form.locator('.dfoot [data-act=close]'), True)
        discard = page.locator('#discard-panel [data-act=discard]')
        expect(discard).to_be_visible()
        click(page, discard, True)
        expect(page.locator('#dialog')).to_be_hidden()
        expect(page.locator('#dialog #relation-picker')).to_have_count(0)
        expect(page.locator(f'[data-act=edit-event-links][data-id="{events[1]}"]')).to_be_focused()
        assert actual_ids(ctx, origin, fixture['item']['id'], events[1]) == {ids[1], ids[2]}
        click(page, page.locator(f'a[href="#case/{fixture["item"]["id"]}"]'), True)
        expect(page.locator(f'input[name=attachment_ids][value="{ids[1]}"]')).to_have_count(1)
        print('PASS reverse return chooses the latest exact same-name original; discarded picker is cleared', language, flush=True)
    finally:
        ctx.close()

def real_packet(browser, origin, state, fixture, lang):
    """Compare the actual selected ZIP bytes and complete copy text with the reviewed packet."""
    ctx, page = start_page(browser, origin, state, fixture, lang)
    iid = fixture['item']['id']
    fids = fixture['ids']
    eid = fixture['eventIds'][0]
    try:
        click(page, page.locator(f'a[href="#case/{iid}"]'), True)
        event = page.locator(f'input[name=event_ids][value="{eid}"]')
        choice_press(page, event.locator('xpath=..'), True)
        expect(page.locator(f'[data-case-rel-note="{eid}"]')).to_be_visible()
        first = page.locator(f'input[name=attachment_ids][value="{fids[0]}"]')
        choice_press(page, first.locator('xpath=..'), True)
        second = page.locator(f'input[name=attachment_ids][value="{fids[3]}"]')
        choice_press(page, second.locator('xpath=..'), True)
        click(page, page.locator('.case-small-nav [data-view-to=proof]'), True)
        paper = page.locator('#case-paper')
        expect(paper).to_be_visible()
        linked = paper.locator('.case-doc-linked')
        expect(linked).to_be_visible()
        assert linked.locator('span').count() == 1 and '01' in linked.inner_text()
        assert paper.locator('.case-doc-file').count() == 2
        requests = []
        page.on('request', lambda req: requests.append(req.post_data_json) if req.url.endswith('/service-kit.zip') and req.method == 'POST' else None)
        with page.expect_download() as download:
            click(page, page.locator('[data-case=download]'), True)
        assert requests and requests[-1]['include_relationships'] is True and (requests[-1]['attachment_ids'] == [fids[0], fids[3]]) and (requests[-1]['event_ids'] == [eid])
        with zipfile.ZipFile(download.value.path()) as archive:
            names = archive.namelist()
            plain_bytes = archive.read('request.txt')
            plain = plain_bytes.decode('utf-8-sig')
            html = archive.read('index.html').decode('utf-8')
            docs = [n for n in names if n not in ('index.html', 'request.txt')]
            assert len(docs) == 2 and {archive.read(n) for n in docs} == {fixture['bytes'][fids[0]], fixture['bytes'][fids[3]]}
            assert ('关联凭证' if lang == 'zh-CN' else 'Linked documents') in plain and ('关联凭证' if lang == 'zh-CN' else 'Linked documents') in html
            assert ('    文件 01' if lang == 'zh-CN' else '    File 01') in plain
            assert ('    文件 02' if lang == 'zh-CN' else '    File 02') not in plain
            assert next((f['name'] for f in fixture['item']['attachments'] if f['id'] == fids[2])) not in plain
        page.evaluate("Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async()=>{throw Error('Unavailable')}}})")
        click(page, page.locator('[data-case=copy]'), True)
        manual = page.locator('.case-copy-manual')
        expect(manual).to_be_visible()
        assert manual.input_value().encode("utf-8-sig") == plain_bytes, (manual.input_value(), plain)
        page.evaluate('window.print=()=>{window.packetWasPrinted=true}')
        click(page, page.locator('[data-case=print]'), True)
        page.wait_for_function('window.packetWasPrinted===true')
        expect(page.locator('#case-paper .case-doc-linked')).to_contain_text('01')
        assert page.locator('#case-paper .case-doc-linked span').count() == 1
        print('PASS actual packet ZIP', lang, 'preview, exact copy text, print action and selected bytes; omitted linked image', flush=True)
    finally:
        ctx.close()

def actual_conflicts(browser, origin, state, fixture, lang):
    """A second signed-in session changes the parent while the user's real form stays open."""
    ctx, page = start_page(browser, origin, state, fixture, lang, w=320, h=568, scale=200)
    peer = browser.new_context(storage_state=state)
    iid = fixture['item']['id']
    fids = fixture['ids']
    eid = fixture['eventIds'][0]
    try:
        form = open_editor(page, eid, True)
        toggle_choice(page, form, fids[0], True, False)
        toggle_choice(page, form, fids[1], True, True)
        revised(peer, origin, iid, 'PATCH', '/events/' + eid, attachment_ids=[fids[0], fids[1]])
        click(page, form.locator('.dfoot [type=submit]'), True)
        conflict = form.locator('#edit-conflicts [data-resolve=attachment_ids]')
        expect(conflict).to_be_visible()
        text = form.locator('#edit-conflicts').inner_text()
        assert not any((aid in text for aid in fids)), text
        assert ('同名' if lang == 'zh-CN' else 'Same name') in text
        root_text(page, '#edit-conflicts dd,#edit-conflicts select', 'relation-conflict')
        conflict.select_option('mine')
        save(page, form, True)
        assert actual_ids(ctx, origin, iid, eid) == {fids[1], fids[2]}
        form = open_editor(page, eid, True)
        title = form.locator('[name=title]')
        title.fill('Corrected autofocus work')
        toggle_choice(page, form, fids[3], True, True)
        revised(peer, origin, iid, 'DELETE', '/attachments/' + fids[3])
        click(page, form.locator('.dfoot [type=submit]'), True)
        expect(form.locator('[data-rel-warning]')).to_be_visible()
        expect(title).to_have_value('Corrected autofocus work')
        expect(form.locator(f'[data-rel-missing] input[value="{fids[3]}"]')).to_be_checked()
        expect(form.locator(f'input[value="{fids[1]}"]')).to_be_checked()
        toggle_choice(page, form, fids[3], True, False)
        save(page, form, True)
        assert actual_ids(ctx, origin, iid, eid) == {fids[1], fids[2]}
        click(page, page.locator('#events [data-act=event]'), True)
        form = page.locator('#modal-form[data-editor=event]')
        expect(form).to_be_visible()
        new_title = 'Final motor inspection'
        form.locator('[name=title]').fill(new_title)
        click(page, form.locator('#relation-picker > summary'), True)
        toggle_choice(page, form, fids[2], True, True)
        revised(peer, origin, iid, 'PATCH', '', merchant='Field inspection')
        click(page, form.locator('.dfoot [type=submit]'), True)
        expect(form.locator('#form-error')).to_be_visible()
        expect(form.locator('[name=title]')).to_have_value(new_title)
        expect(form.locator(f'input[name=attachment_ids][value="{fids[2]}"]')).to_be_checked()
        assert not [e for e in actual_item(ctx, origin, iid)['events'] if e['title'] == new_title]
        save(page, form, True)
        actual = actual_item(ctx, origin, iid)
        assert len([e for e in actual['events'] if e['title'] == new_title]) == 1
        click(page, page.locator(f'#files [data-act=delete-file][data-id="{fids[2]}"]'), True)
        expect(page.locator('[data-rel-delete-impact]')).to_be_visible()
        fresh = revised(peer, origin, iid, 'POST', '/events', kind='维修', title='Later inspection reference', date='2027-01-01', attachment_ids=[fids[2]])
        new_event = next((e for e in fresh['events'] if e['title'] == 'Later inspection reference'))
        click(page, page.locator('#dialog button[type=submit]'), True)
        expect(page.locator('[data-delete-review]')).to_be_visible()
        expect(page.locator('[data-rel-delete-impact]')).to_contain_text(new_event['title'])
        assert fids[2] in {f['id'] for f in actual_item(ctx, origin, iid)['attachments']}
        cancel(page)
        click(page, page.locator(f'#files [data-act=delete-file][data-id="{fids[2]}"]'), True)
        expect(page.locator('[data-rel-delete-impact]')).to_be_visible()
        click(page, page.locator('#dialog button[type=submit]'), True)
        expect(page.locator('#dialog')).to_be_hidden()
        actual = actual_item(ctx, origin, iid)
        assert fids[2] not in {f['id'] for f in actual['attachments']} and new_event['id'] in {e['id'] for e in actual['events']}
        assert all((fids[2] not in e['attachment_ids'] for e in actual['events']))
        legacy = request(ctx, origin, 'GET', '/api/items/' + iid)['item']
        assert all(('attachment_ids' not in e for e in legacy['events']))
        print('PASS real concurrency', lang, 'set conflict, missing original, stale create, stale file delete and explicit review', flush=True)
    finally:
        ctx.close()
        peer.close()

def capacity_fixture(browser, origin, state):
    """Populate the actual maximum using public receipt-mode writes, not direct database injection."""
    with browser.new_context(storage_state=state) as ctx:
        item = request(ctx, origin, 'POST', '/api/items?include=relationships', data={'name': 'Field calibrated camera', 'brand': 'Field', 'model': 'X35'})['item']
        iid = item['id']
        item = request(ctx, origin, 'POST', '/api/items/' + iid + '/attachments?include=relationships', multipart={'file': {'name': 'Calibration invoice.pdf', 'mimeType': 'application/pdf', 'buffer': PDF_A}})['item']
        aid = item['attachments'][0]['id']
        revision = item['updated_at']
        for i in range(500):
            title = 'Precision alignment reference 000' if i == 0 else 'Routine camera calibration'
            result = request(ctx, origin, 'POST', '/api/items/' + iid + '/events', headers={'Idempotency-Key': uuid4().hex, 'X-Foliorill-Response': 'receipt', 'If-Match': '"' + revision + '"'}, data={'title': title, 'kind': '保养', 'date': '2026-01-01' if i == 0 else '2026-12-01', 'notes': 'Lens inspection completed.', 'attachment_ids': [aid]})
            revision = result['updated_at']
            if (i + 1) % 100 == 0:
                print('CAPACITY seeded', i + 1, flush=True)
        full = actual_item(ctx, origin, iid)
        assert len(full['events']) == 500 and all((e['attachment_ids'] == [aid] for e in full['events']))
        return {'item': full, 'aid': aid, 'target': next((e['id'] for e in full['events'] if e['title'] == 'Precision alignment reference 000'))}

def capacity(browser, origin, state, fixture, lang):
    """Find an old exact record among 500 links while retaining unrelated history filters."""
    ctx, page = start_page(browser, origin, state, fixture, lang, w=320, h=568, scale=200)
    iid = fixture['item']['id']
    aid = fixture['aid']
    target = fixture['target']
    try:
        history = page.locator('#events .record-search-controls input')
        history.fill('Routine camera calibration')
        reverse = page.locator(f'#files [data-rel-reverse="{aid}"]')
        click(page, reverse.locator('summary'), True)
        expect(reverse.locator('summary')).to_contain_text('500')
        expect(reverse.locator('.rel-list > li')).to_have_count(4)
        measure(page, 'capacity-' + lang, 'reverse-pager', '#files .rel-pager button:not(:disabled)', 48)
        click(page, reverse.locator('[data-rel-page="1"]'), True)
        expect(reverse.locator('[data-rel-current="1"]')).to_be_visible()
        click(page, reverse.locator('[data-rel-page="0"]'), True)
        expect(reverse.locator('[data-rel-current="0"]')).to_be_visible()
        search = reverse.locator('[data-rel-filter]')
        reachable(page, search, 48)
        search.fill('nonexistent material')
        expect(reverse.locator('.rel-list > li')).to_have_count(0)
        expect(reverse.locator('summary')).to_contain_text('500')
        search.fill('Precision alignment reference 000')
        expect(reverse.locator('.rel-list > li')).to_have_count(1)
        button = reverse.locator(f'[data-rel-jump-event="{target}"]')
        expect(button).to_be_visible()
        root_text(page, '#files .rel-search span,#files .rel-search input,#files .rel-pager button,#files .rel-range,#files .rel-item-copy strong', 'capacity')
        click(page, button, True)
        expect(page.locator(f'#events [data-record-entry="{target}"]')).to_be_focused()
        click(page, page.locator('[data-rel-return]'), True)
        expect(history).to_have_value('Routine camera calibration')
        expect(search).to_have_value('Precision alignment reference 000')
        expect(button).to_be_focused()
        click(page, page.locator(f'#files [data-act=delete-file][data-id="{aid}"]'), True)
        impact = page.locator('[data-rel-delete-impact]')
        expect(impact).to_contain_text('500')
        filter = impact.locator('[data-rel-filter]')
        reachable(page, filter, 48)
        filter.fill('Precision alignment reference 000')
        filter.press('Enter')
        expect(page.locator('#dialog')).to_be_visible()
        expect(impact.locator('.rel-list > li')).to_have_count(1)
        expect(impact).to_contain_text('500')
        root_text(page, '[data-rel-delete-impact] p,[data-rel-delete-impact] strong,[data-rel-delete-impact] .rel-range,[data-rel-delete-impact] .rel-item-copy strong', 'capacity-delete')
        assert len(actual_item(ctx, origin, iid)['attachments']) == 1
        cancel(page)
        print('PASS 500 actual reverse', lang, '4 rows per page, exact oldest record, independent filters/focus, safe delete search', flush=True)
    finally:
        ctx.close()

def unlinked_offline_packet(browser, origin, state, fixture, lang):
    """Review and reopen two same-name, byte-distinct originals with no records selected."""
    ctx, page = start_page(browser, origin, state, fixture, lang)
    first, second = fixture["ids"][:2]
    ids = [f["id"] for f in fixture["item"]["attachments"] if f["id"] in (first, second)]
    name = next(f["name"] for f in fixture["item"]["attachments"] if f["id"] == first)
    expected = [("文件" if lang == "zh-CN" else "File")+f" {n:02d} · {name}" for n in (1, 2)]
    try:
        click(page, page.locator(f'a[href="#case/{fixture["item"]["id"]}"]'), True)
        for aid in (second, first):
            choice_press(page, page.locator(f'input[name=attachment_ids][value="{aid}"]').locator("xpath=.."), True)
        click(page, page.locator(".case-small-nav [data-view-to=proof]"), True)
        assert page.locator("#case-paper .case-doc-file span").all_text_contents() == expected
        assert not page.locator("#case-paper .case-doc-linked").count()
        page.evaluate("""Object.defineProperty(navigator,'clipboard',{configurable:true,
          value:{writeText:async text=>{window.packetText=text}}})""")
        click(page, page.locator("[data-case=copy]"), True)
        expect(page.locator("#case-message")).not_to_be_empty()
        copied = page.evaluate("window.packetText")
        assert copied.splitlines()[-2:] == expected and not copied.startswith("\ufeff")
        with page.expect_download() as dl:
            click(page, page.locator("[data-case=download]"), True)
        with TemporaryDirectory() as dest, zipfile.ZipFile(dl.value.path()) as archive:
            members=[f"files/{n:02d}-{name}" for n in (1,2)]
            assert archive.namelist() == ["index.html", "request.txt", *members]
            assert archive.read("request.txt") == copied.encode("utf-8-sig")
            for aid, path in zip(ids, members):
                assert archive.read(path) == fixture["bytes"][aid]
            archive.extractall(dest)
            # No application/API is reachable from this local document.
            with browser.new_context(viewport={"width":390,"height":844}, has_touch=True, is_mobile=True) as reader:
                traffic=[]
                def deny_http(route):
                    traffic.append(route.request.url)
                    route.abort()
                reader.route("http://**/*",deny_http)
                reader.route("https://**/*",deny_http)
                local=reader.new_page()
                local.goto((Path(dest)/"index.html").as_uri())
                links=local.locator("a")
                assert links.all_text_contents() == expected
                for i, path in enumerate(members):
                    link=links.nth(i)
                    assert unquote(link.get_attribute("href")) == path
                    assert (Path(dest)/path).read_bytes() == fixture["bytes"][ids[i]]
                    link.focus()
                    assert link.evaluate("""a=>{let b=a.getBoundingClientRect();return b.height>=48&&b.width>=48&&
                        document.activeElement===a&&document.elementFromPoint(b.right-3,b.y+b.height/2)===a}""")
                local.goto((Path(dest)/"request.txt").as_uri())
                assert local.evaluate("document.characterSet.toUpperCase()") == "UTF-8"
                assert local.locator("body").inner_text().rstrip("\n") == copied.rstrip("\n")
                assert not traffic, traffic
        print("PASS independently readable offline packet: exact original bytes, labels, touch links and text",lang,flush=True)
    finally:
        ctx.close()


def old_server(browser, origin, state, fixture):
    """An older capability response must preserve the former UI and protocol."""
    with browser.new_context(storage_state=state) as ctx:
        page = ctx.new_page()
        requested = []

        def capabilities(route):
            reply = route.fetch()
            payload = reply.json()
            payload['capabilities'].pop('event_attachment_links', None)
            payload['capabilities'].pop('restore_identity_receipts', None)
            payload['capabilities'].pop('item_actions', None)
            payload['capabilities'].pop('restore_action_identities', None)
            route.fulfill(response=reply, json=payload)
        page.route(origin + '/api/items', capabilities)
        page.on('request', lambda r: requested.append(r.url))
        page.goto(origin + '/app#item/' + fixture['item']['id'])
        expect(page.locator('.detail-hero h1')).to_be_visible()
        expect(page.locator('[data-rel-event],[data-rel-reverse]')).to_have_count(0)
        click(page, page.locator('#events [data-act=event]'), False)
        expect(page.locator('#modal-form[data-editor=event]')).to_be_visible()
        expect(page.locator('#relation-picker')).to_have_count(0)
        assert not any(('include=relationships' in url for url in requested))
        assert not any(('include=actions' in url or '/next-actions' in url for url in requested))
        expect(page.locator('[data-act=action-plan]')).to_have_count(0)
        cancel(page)
        print('PASS old capability no controls/no opt-in query', flush=True)

def create_form(page, title, ids):
    click(page, page.locator('#events [data-act=event]'), True)
    form = page.locator('#modal-form[data-editor=event]')
    expect(form).to_be_visible()
    form.locator('[name=title]').fill(title)
    form.locator('[name=notes]').fill('Inspection notes must remain.')
    click(page, form.locator('#relation-picker > summary'), True)
    for aid in ids:
        toggle_choice(page, form, aid, True, True)
    return form

def known_creation_conflicts(browser, origin, state, fixture, lang):
    """A known 412 never locks a new draft, even if the subsequent detail request fails."""
    ctx, page = start_page(browser, origin, state, fixture, lang)
    peer = browser.new_context(storage_state=state)
    iid = fixture['item']['id']
    a, b, photo, _ = fixture['ids']
    try:
        name = 'Afternoon service verification'
        form = create_form(page, name, [a, photo])
        revised(peer, origin, iid, 'DELETE', '/attachments/' + a)
        click(page, form.locator('.dfoot [type=submit]'), True)
        expect(form.locator('[data-rel-warning]')).to_be_visible()
        expect(form.locator('#form-error')).to_be_visible()
        assert not [e for e in actual_item(ctx, origin, iid)['events'] if e['title'] == name]
        status = form.evaluate('f=>({titleDisabled:f.querySelector("[name=title]").disabled,notesDisabled:f.querySelector("[name=notes]").disabled,unknown:f.hasAttribute("data-create-unconfirmed"),save:f.querySelector("[type=submit]").textContent,error:f.querySelector("#form-error").textContent})')
        print('MISSING AFTER 412', lang, status, flush=True)
        expect(form.locator('[name=title]')).to_be_enabled()
        expect(form.locator('[name=notes]')).to_be_enabled()
        assert not status['unknown']
        expect(form.locator(f'[data-rel-missing] input[value="{a}"]')).to_be_checked()
        expect(form.locator(f'input[value="{photo}"]')).to_be_checked()
        expect(form.locator('[name=notes]')).to_have_value('Inspection notes must remain.')
        toggle_choice(page, form, a, True, False)
        toggle_choice(page, form, b, True, True)
        new_title = name + ' corrected'
        form.locator('[name=title]').fill(new_title)
        save(page, form, True)
        actual = actual_item(ctx, origin, iid)
        records = [e for e in actual['events'] if e['title'] == new_title]
        assert len(records) == 1 and set(records[0]['attachment_ids']) == {b, photo}
        form = create_form(page, 'Inspection after read failure', [b])
        revised(peer, origin, iid, 'PATCH', '', merchant='Revised camera shop')
        url = origin + '/api/items/' + iid + '?include=relationships,actions'
        attempts = []

        def fail_read(route):
            if route.request.method == 'GET' and (not attempts):
                attempts.append(1)
                route.abort('failed')
            else:
                route.continue_()
        page.route(url, fail_read)
        click(page, form.locator('.dfoot [type=submit]'), True)
        expect(form.locator('#form-error')).to_be_visible()
        assert attempts
        status = form.evaluate('f=>({titleDisabled:f.querySelector("[name=title]").disabled,unknown:f.hasAttribute("data-create-unconfirmed"),error:f.querySelector("#form-error").textContent})')
        print('FAILED READ AFTER 412', lang, status, flush=True)
        expect(form.locator('[name=title]')).to_be_enabled()
        assert not status['unknown']
        expect(form.locator('[name=title]')).to_have_value('Inspection after read failure')
        expect(form.locator(f'input[value="{b}"]')).to_be_checked()
        form.locator('[name=title]').fill('Inspection verified after read')
        page.unroute(url, fail_read)
        click(page, form.locator('.dfoot [type=submit]'), True)
        expect(form.locator('#form-error')).to_be_visible()
        expect(form.locator('[name=title]')).to_be_enabled()
        save(page, form, True)
        actual = actual_item(ctx, origin, iid)
        records = [e for e in actual['events'] if e['title'] == 'Inspection verified after read']
        assert len(records) == 1 and records[0]['attachment_ids'] == [b]
        print('PASS', lang, 'known rejected POST retains editable draft and exactly one correct save', flush=True)
    finally:
        ctx.close()
        peer.close()

def lost_creation(browser, origin, state, fixture, language):
    """A true successful write with a lost response must replay the same key and original set."""
    ctx, page = start_page(browser, origin, state, fixture, language)
    iid = fixture['item']['id']
    a, _, photo, _ = fixture['ids']
    title = 'Optical assembly service'
    try:
        click(page, page.locator('#events [data-act=event]'), True)
        form = page.locator('#modal-form[data-editor=event]')
        expect(form).to_be_visible()
        form.locator('[name=title]').fill(title)
        click(page, form.locator('#relation-picker > summary'), True)
        for aid in (a, photo):
            toggle_choice(page, form, aid, True, True)
        endpoint = origin + '/api/items/' + iid + '/events?include=relationships,actions'
        keys = []

        def lose_first(route):
            if route.request.method != 'POST':
                route.continue_()
                return
            keys.append(route.request.headers.get('idempotency-key'))
            if len(keys) == 1:
                response = route.fetch()
                assert response.ok, response.text()
                route.abort('failed')
            else:
                route.continue_()
        page.route(endpoint, lose_first)
        click(page, form.locator('.dfoot [type=submit]'), True)
        expect(form.locator('.dfoot [type=submit]')).to_have_text('确认保存结果' if language == 'zh-CN' else 'Confirm save result')
        expect(form.locator('.dfoot [type=submit]')).to_be_enabled()
        expect(form.locator('[name=title]')).to_be_disabled()
        expect(form.locator(f'input[name=attachment_ids][value="{a}"]')).to_be_disabled()
        expect(form.locator(f'input[name=attachment_ids][value="{a}"]')).to_be_checked()
        assert form.get_attribute('data-create-unconfirmed')
        stored = [event for event in actual_item(ctx, origin, iid)['events'] if event['title'] == title]
        assert len(stored) == 1 and set(stored[0]['attachment_ids']) == {a, photo}
        save(page, form, True)
        after = [event for event in actual_item(ctx, origin, iid)['events'] if event['title'] == title]
        assert len(after) == 1 and after[0]['id'] == stored[0]['id'] and (set(after[0]['attachment_ids']) == {a, photo})
        assert len(keys) == 2 and keys[0] and (keys[0] == keys[1]), keys
        print('PASS genuine lost successful POST', language, 'same idempotency key, locked exact selection, single actual new record', flush=True)
    finally:
        ctx.close()

def bad_graph(browser, origin, state, fixture, language):
    """Deliberately corrupt only this HTTP response; preserve the last valid record and retry."""
    ctx, page = start_page(browser, origin, state, fixture, language)
    peer = browser.new_context(storage_state=state)
    iid = fixture['item']['id']
    eid = fixture['eventIds'][0]
    target = page.locator(f'#events [data-record-entry="{eid}"]')
    url = origin + '/api/items/' + iid + '?include=relationships,actions'
    try:
        old = next((e['title'] for e in actual_item(ctx, origin, iid)['events'] if e['id'] == eid))
        for n, mode in enumerate(('duplicate', 'foreign')):
            changed = 'Updated optical inspection ' + str(n)
            revised(peer, origin, iid, 'PATCH', '/events/' + eid, title=changed)
            hits = []

            def invalid(route):
                if route.request.method != 'GET':
                    route.continue_()
                    return
                reply = route.fetch()
                payload = reply.json()
                events = payload['item']['events']
                record = next((e for e in events if e['id'] == eid))
                if mode == 'duplicate':
                    events.append(dict(record, attachment_ids=[fixture['ids'][1]]))
                else:
                    record['attachment_ids'] = [uuid4().hex]
                hits.append(mode)
                route.fulfill(response=reply, json=payload)
            page.route(url, invalid)
            page.evaluate("window.dispatchEvent(new Event('focus'))")
            expect(page.locator('#toast')).to_contain_text('暂未同步' if language == 'zh-CN' else 'Not synced yet')
            assert hits and target.count() == 1
            expect(target).to_contain_text(old)
            assert changed not in target.inner_text()
            page.unroute(url, invalid)
            page.evaluate("window.dispatchEvent(new Event('focus'))")
            expect(target).to_contain_text(changed)
            old = changed
            print('PASS rejected modified graph response', language, mode, 'prior actual record unchanged, valid retried refresh', flush=True)
    finally:
        ctx.close()
        peer.close()

def guide_relationships(browser, origin):
    # The two new answers must be discoverable by their exact natural names,
    # localized with the actual workflow labels, and readable at enlarged type.
    for language, relation_question, backup_question, relation_words, backup_words in (
        ("zh-CN", "如何把维修记录和对应原件放在一起？", "个人备份会保留记录与原件的关联吗？",
         ("关联原件", "查找关联记录", "核对关联原件"), ("不能推测", "不会自动转换")),
        ("en", "How do I link a service record to its originals?", "Does a personal archive preserve record-to-original links?",
         ("Link originals", "Find linked records", "Review linked originals"), ("cannot be inferred", "not silently converted")),
    ):
        for w, h, scale in ((320,568,200),(1440,940,100)):
            with browser.new_context(locale=language,viewport={"width":w,"height":h},reduced_motion="reduce") as ctx:
                page=ctx.new_page();page.goto(origin+"/guide?lang="+language)
                expect(page.locator("html")).to_have_attribute("lang",language)
                set_text_scale(page,scale)
                for key,question,words in (("public.guide.link.originals.question",relation_question,relation_words),
                                           ("public.guide.relationship.archive.question",backup_question,backup_words)):
                    page.locator("#guide-search").fill(question)
                    answer=page.locator('details:has([data-l10n="'+key+'"])')
                    expect(answer).to_be_visible()
                    expect(answer.locator("summary")).to_have_text(question)
                    expect(answer).to_have_attribute("open","")
                    for word in words:expect(answer).to_contain_text(word)
                    answer.scroll_into_view_if_needed()
                    root_text(page,'details:has([data-l10n="'+key+'"]) summary,details:has([data-l10n="'+key+'"]) p',"relationship guide")
                print(f"PASS relationship guide {language} {w}px {scale}% · actual linked-record and portable-archive answers",flush=True)

def run(browser, origin):
    state, fixtures = seed(browser, origin)
    for language in ('zh-CN', 'en'):
        for width, height in ((320, 568), (390, 844), (568, 320), (820, 1180), (1440, 940)):
            for scale in (100, 200):
                run_state(browser, origin, state, fixtures[language], language, width, height, scale)
        two_reverse_sources(browser, origin, state, fixtures[language], language)
        real_packet(browser, origin, state, fixtures[language], language)
        unlinked_offline_packet(browser, origin, state, fixtures[language], language)
        actual_conflicts(browser, origin, state, fixtures[language], language)
    old_server(browser, origin, state, fixtures['zh-CN'])
    # Another owner provides intact originals for exact known/unknown POST
    # outcomes independently from the preceding destructive scenarios.
    new_state, new_fixtures = seed(browser, origin)
    for language in ('zh-CN', 'en'):
        lost_creation(browser, origin, new_state, new_fixtures[language], language)
        bad_graph(browser, origin, new_state, new_fixtures[language], language)
        known_creation_conflicts(browser, origin, new_state, new_fixtures[language], language)
    full = capacity_fixture(browser, origin, state)
    for language in ('zh-CN', 'en'):
        capacity(browser, origin, state, full, language)
    guide_relationships(browser, origin)

def run_device_checks(browser):
    with isolated_server() as origin:
        run(browser, origin)
if __name__ == '__main__':
    with sync_playwright() as pw:
        engine = os.environ.get('FOLIORILL_BROWSER_ENGINE', 'chromium')
        executable = os.environ.get({'chromium': 'CHROMIUM_EXECUTABLE', 'webkit': 'WEBKIT_EXECUTABLE'}[engine])
        with getattr(pw, engine).launch(**{'executable_path': executable} if executable else {}) as browser:
            run_device_checks(browser)
