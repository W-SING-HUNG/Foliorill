"""Public site and interactive example: browser regression with an isolated application."""
from __future__ import annotations
from pathlib import Path
from urllib.request import urlopen
import os, tempfile, subprocess, sys, time, socket, zipfile
from playwright.sync_api import sync_playwright, expect

root=Path(__file__).resolve().parents[1]
artifacts=os.environ.get('FOLIORILL_TEST_ARTIFACTS')
screens=Path(artifacts)/'public' if artifacts else None
if screens:screens.mkdir(parents=True,exist_ok=True)
chrome=os.environ.get('CHROMIUM_EXECUTABLE')
with socket.socket() as sock:
 sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
base=f'http://127.0.0.1:{port}'
def settled(page):
 for _ in range(100):
  if page.evaluate("() => document.getAnimations().every(a=>a.playState!=='running')"):return
  time.sleep(.04)
 raise AssertionError("Animations did not settle")
def check_bounds(page,label):
 status=page.evaluate("""() => ({scroll:document.documentElement.scrollWidth,client:document.documentElement.clientWidth,w:innerWidth})""")
 assert status['scroll']<=status['client']+1,(label,status)
def box(page,selector):
 b=page.locator(selector).bounding_box();assert b,(selector,'not visible');return b
def contained(inner,outer,label):
 assert inner['x']>=outer['x']-1 and inner['x']+inner['width']<=outer['x']+outer['width']+1,(label,'horizontal',inner,outer)
 assert inner['y']>=outer['y']-1 and inner['y']+inner['height']<=outer['y']+outer['height']+1,(label,'vertical',inner,outer)
with tempfile.TemporaryDirectory(prefix='foliorill-public-chrome-') as data:
 server=subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port',str(port),'--log-level','warning'],cwd=root,env={**os.environ,'FOLIORILL_DATA':data,'FOLIORILL_PUBLIC_ORIGIN':base,'FOLIORILL_SECURE_COOKIES':'0','FOLIORILL_VERIFY_EMAIL':'0','PYTHONDONTWRITEBYTECODE':'1'})
 try:
  deadline=time.monotonic()+45
  while time.monotonic()<deadline:
   if server.poll() is not None:raise RuntimeError(f'Local service exited with status {server.returncode}')
   try:
    if urlopen(base+'/api/health',timeout=.3).status==200:break
   except OSError:time.sleep(.05)
  else:raise RuntimeError('server unavailable')
  with sync_playwright() as pw:
   browser=pw.chromium.launch(**({'executable_path':chrome} if chrome else {}),headless=True)
   for width in (320,390,768,1024,1440):
    ctx=browser.new_context(viewport={'width':width,'height':920},locale='zh-CN',reduced_motion='no-preference',accept_downloads=True,device_scale_factor=1)
    page=ctx.new_page();errs=[];page.on('pageerror',lambda error:errs.append(str(error)))
    page.goto(base);expect(page.locator('.hero-ledger')).to_be_visible()
    expect(page.locator('.proof-media img')).to_have_js_property('complete',True)
    assert page.locator('.proof-media img').evaluate('img => img.naturalWidth > 0')
    if width<=760:
     page.locator('.overview-menu summary').click()
     expect(page.locator('.overview-menu-panel a[href="/guide"]')).to_be_visible()
     page.keyboard.press('Escape')
     expect(page.locator('.overview-menu')).not_to_have_attribute('open','')
    # ARIA tabs must work with keyboard, not just pointer.
    page.locator('#scene-tab-0').focus();page.keyboard.press('ArrowRight')
    expect(page.locator('#scene-tab-1')).to_have_attribute('aria-selected','true')
    expect(page.locator('#hero-open')).to_have_attribute('href','/demo#service-kit')
    page.keyboard.press('Home')
    expect(page.locator('#scene-tab-0')).to_have_attribute('aria-selected','true')

    for step in range(3):
     page.locator(f'[data-phase="{step}"]').click()
     expect(page.locator('.object-hero')).to_have_attribute('data-phase-current',str(step))
     expect(page.locator(f'#scene-tab-{step}')).to_have_attribute('aria-selected','true')
     settled(page)
     check_bounds(page,f'home-{width}-{step}')
     # Read both boxes in one frame, so ongoing native page scrolling cannot
     # change their coordinate frame between separate browser protocol calls.
     geometry=page.evaluate("""() => ['.hero-ledger','.hero-schematic',...Array.from({length:3},(_,i)=>'[data-phase="'+i+'"]'),'.hero-phases'].map(sel=>document.querySelector(sel).getBoundingClientRect().toJSON())""")
     contained(geometry[0],geometry[1],f'ledger-{width}-{step}')
     for i in range(3):contained(geometry[i+2],geometry[5],f'phase-{width}-{i}')
     if screens and width in (390,1440):page.screenshot(path=str(screens/f'home-{width}-phase{step}.png'),full_page=step==2)
    expect(page.locator('#hero-open')).to_have_attribute('href','/demo?view=handoff')
    page.locator('#hero-open').click();expect(page.locator('#tab-handoff')).to_have_attribute('aria-selected','true')
    expect(page.locator('#selected-count')).to_have_text('已选择 3 项')
    for cb in page.locator('.field-choice input').all():cb.set_checked(False)
    expect(page.locator('#selected-count')).to_have_text('已选择 0 项')
    expect(page.locator('#preview-name-only')).to_be_visible()
    page.locator('.field-choice [value="purchased_on"]').check();page.locator('.field-choice [value="model"]').check()
    expect(page.locator('#selected-count')).to_have_text('已选择 2 项')
    expect(page.locator('#pass-fields dd')).to_have_count(2)
    expect(page.locator('#pass-fields')).to_contain_text('2026-09-12')
    settled(page)
    check_bounds(page,f'demo-share-{width}')
    contained(box(page,'.preview-title'),box(page,'.preview-crest'),f'preview-{width}')
    if screens and width in (390,1440):page.screenshot(path=str(screens/f'demo-share-{width}.png'),full_page=True)
    page.locator('#tab-history').click();page.locator('#event-toggle').click()
    page.locator('#event-title').fill(f'检查镜头 {width}')
    page.locator('#event-form [type="submit"]').click();expect(page.locator('#event-count')).to_have_text('3 条')
    expect(page.locator('#timeline')).to_contain_text(f'检查镜头 {width}')
    settled(page)
    check_bounds(page,f'demo-history-{width}')
    if width==1440:
     with page.expect_download() as saved:page.locator('#download-pack').click()
     with zipfile.ZipFile(saved.value.path()) as z:
      assert z.testzip() is None and f'检查镜头 {width}' in z.read('timeline.csv').decode('utf-8-sig')
    page.goto(base+'/demo#service-kit')
    expect(page.locator('#tab-service-kit')).to_have_attribute('aria-selected','true')
    expect(page.locator('#tab-service-kit')).to_be_in_viewport()
    expect(page.locator('#panel-service-kit h2')).to_be_in_viewport()
    check_bounds(page,f'sample-kit-{width}')
    expect(page.locator('#sample-kit-content')).not_to_contain_text('FIELD-SAMPLE-035')
    expect(page.locator('#sample-kit-content')).to_contain_text('F35-S')
    if width<=760:
     page.locator('#show-sample-preview').click()
     expect(page.locator('#sample-sheet-preview')).to_be_focused()
    page.locator('#sample-kit-note').fill('插入存储卡后显示错误。')
    if width in (390,1440):
     with page.expect_download() as saved:page.locator('#download-sample-kit').click()
     with zipfile.ZipFile(saved.value.path()) as z:
      assert z.testzip() is None and sorted(z.namelist())==['index.html','request.txt']
      for entry in z.namelist():
       content=z.read(entry).decode()
       assert '插入存储卡后显示错误。' in content and 'FIELD-SAMPLE-035' not in content
       assert '2,680' not in content and '原盒' not in content
    page.locator('#sample-kit-receipt').check()
    page.locator('#sample-kit-events input').first.check()
    page.locator('input[value="serial"]').check()
    expect(page.locator('#sample-kit-count')).to_have_text('说明单 + 1 份原件')
    expect(page.locator('#sample-kit-content')).to_contain_text('FIELD-SAMPLE-035')
    expect(page.locator('#sample-kit-content')).to_contain_text('清洁镜头，更换腕带')
    if width==1440:
     with page.expect_download() as saved:page.locator('#download-sample-kit').click()
     with zipfile.ZipFile(saved.value.path()) as z:
      assert sorted(z.namelist())==['files/field35-receipt.png','index.html','request.txt']
      assert z.read('files/field35-receipt.png')==(root/'web/showcase/field35-receipt.png').read_bytes()
      assert z.read('request.txt').startswith(b'\xef\xbb\xbf')
      assert 'FIELD-SAMPLE-035' in z.read('request.txt').decode() and '原装腕带放回盒内' not in z.read('request.txt').decode()
    if width==1440:
     # Browsers may deny clipboard in embedded hosts; the selection must still be accurate.
     page.evaluate("Object.defineProperty(navigator,'clipboard',{value:{writeText(){return Promise.reject(new Error('Unavailable'))}},configurable:true})")
     page.locator('#copy-sample-kit').click()
     expect(page.locator('#sample-copy-text')).to_be_visible()
     assert 'FIELD-SAMPLE-035' in page.locator('#sample-copy-text').input_value()
     page.locator('input[value="serial"]').uncheck()
     expect(page.locator('#sample-copy-text')).to_be_hidden()
     assert page.locator('#sample-copy-text').input_value()==''
     page.emulate_media(media='print')
     expect(page.locator('.sample-sheet')).to_be_visible()
     for sel in ('#sample-kit-form','#panel-record','#panel-history','#panel-handoff','.demo-item','.topbar','.demo-heading','.sample-kit-actions','.footer'):
      expect(page.locator(sel)).to_be_hidden()
     assert 'FIELD-SAMPLE-035' not in page.locator('body').inner_text()
     page.emulate_media(media='screen')
    if screens and width in (390,1440):
     expect(page.locator('#toast')).to_have_text('',timeout=5000);settled(page)
     page.screenshot(path=str(screens/f'demo-service-{width}.png'),full_page=True)
    page.locator('#reset').click();page.locator('#perform-reset').click()
    page.locator('#tab-service-kit').click()
    expect(page.locator('#sample-kit-receipt')).not_to_be_checked()
    expect(page.locator('#sample-kit-content')).not_to_contain_text('FIELD-SAMPLE-035')
    check_bounds(page,f'sample-kit-after-choices-{width}')
    page.goto(base+'/guide#dates');expect(page.locator('#dates')).to_be_visible()
    page.locator('#guide-search').fill('日历订阅');expect(page.locator('#search-state')).to_have_text('找到 3 个章节')
    calendar_answer=page.locator('#dates details:has(> summary[data-l10n="public.guide.does.my.calendar.update.automatically.with.foliorill"])')
    expect(calendar_answer).to_have_count(1)
    calendar_question=calendar_answer.locator('summary')
    expect(calendar_question).to_have_text('日历会自动跟着物续笺更新吗？')
    calendar_question.click();expect(calendar_answer.locator('p')).to_be_visible()
    check_bounds(page,f'guide-{width}')
    if screens and width in (390,1440):page.screenshot(path=str(screens/f'guide-{width}.png'),full_page=True)
    assert not errs,errs
    print('PASS',width,'px: 三阶段切换、真实样例、交接字段、维修新增、售后核对与下载、指南筛选，无横向溢出',flush=True)
    ctx.close()
   rc=browser.new_context(viewport={'width':390,'height':844},locale='zh-CN',reduced_motion='reduce')
   p=rc.new_page();p.goto(base);p.locator('[data-phase="1"]').click()
   expect(p.locator('#hero-open')).to_have_attribute('href','/demo#service-kit')
   assert p.evaluate("() => matchMedia('(prefers-reduced-motion:reduce)').matches && document.getAnimations().every(a=>a.playState!=='running')")
   p.locator('#hero-open').click();expect(p.locator('#tab-service-kit')).to_have_attribute('aria-selected','true');p.locator('#tab-history').click();p.locator('#event-toggle').click()
   assert p.evaluate("() => document.getAnimations().every(a=>a.playState!=='running')")
   print('PASS 减少动效：三阶段、打开样例和表单仍工作，无运行中动画',flush=True)
   rc.close();browser.close()
 finally:
  server.terminate()
  try:server.wait(timeout=5)
  except subprocess.TimeoutExpired:server.kill();server.wait()
