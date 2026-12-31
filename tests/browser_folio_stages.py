"""Exercise the home archive index, ordinary links and motion fallbacks on three displays."""
import json
import os
import time
from pathlib import Path
from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server

PROFILES = [('phone', 390, 844, True), ('tablet', 820, 1180, True), ('desktop', 1440, 900, False)]
LINKS = {'record':'/demo?view=record','dates':'/guide#dates','service':'/demo#service-kit','handoff':'/demo?view=handoff'}
SAMPLE = """()=>{const p=document.querySelector('.folio-scene:not([hidden])'),paper=p.querySelector('.folio-sheet-shape'),box=document.querySelector('[data-folio-book]'),r=box.getBoundingClientRect(),s=p.querySelector('.folio-specimen').getBoundingClientRect(),data=p.querySelector('.folio-paper-data').getBoundingClientRect();return {key:p.dataset.folioScene,current:box.dataset.state,overflow:document.documentElement.scrollWidth-innerWidth,paper:!!paper,contained: s.left>=r.left-1 && s.right<=r.right+1 && data.left>=s.left-1 && data.right<=s.right+1,targets:[...box.querySelectorAll('[role=tab]')].map(b=>[b.clientWidth,b.clientHeight])};}"""
PROBE="""()=>{const book=document.querySelector('[data-folio-book]');window.sheetFrames=[];
 const m=new MutationObserver(records=>{for(const record of records)if(record.target.closest('.folio-sheet-shape')){const d=record.target.getAttribute('d');if(d&&window.sheetFrames.at(-1)!==d)window.sheetFrames.push(d);}});
 m.observe(book,{attributes:true,attributeFilter:['d'],subtree:true});}"""

def check(browser,origin,artifacts):
    details=[]
    for name,width,height,touch in PROFILES:
        context=browser.new_context(viewport={'width':width,'height':height},has_touch=touch,is_mobile=touch,locale='zh-CN')
        try:
            page=context.new_page();errors=[];loaded=[]
            page.on('pageerror',lambda error:errors.append(str(error)))
            page.on('response',lambda r:loaded.append(r.url) if 'd3-interpolate-path' in r.url else None)
            page.goto(origin+'/');book=page.locator('[data-folio-book]');expect(book).to_have_attribute('data-ready','true')
            book.scroll_into_view_if_needed()
            deadline=time.monotonic()+5
            while not loaded and time.monotonic()<deadline:page.wait_for_timeout(30)
            assert loaded, (name,'path module did not load near index')
            page.evaluate(PROBE)
            sizes={}
            for key in LINKS:
                btn=page.locator('#folio-tab-'+key)
                if touch:btn.tap()
                else:btn.click()
                result=page.evaluate(SAMPLE);assert result['key']==result['current']==key and result['paper'] and result['contained'] and result['overflow']<=1, (name,result)
                assert min(min(x) for x in result['targets'])>=44, (name,result)
                expect(page.locator('#folio-'+key+' .folio-go')).to_have_attribute('href',LINKS[key]);sizes[key]=result['targets']
            page.wait_for_timeout(520)
            # A second selection interrupts the first; the visible document wins immediately.
            page.locator('#folio-tab-record').click();page.locator('#folio-tab-service').click();page.wait_for_timeout(450)
            drawn=page.evaluate('sheetFrames.length');assert drawn>=6,(name,drawn)
            page.locator('#folio-tab-service').focus();page.keyboard.press('End');expect(page.locator('#folio-tab-handoff')).to_be_focused()
            page.keyboard.press('Home');expect(page.locator('#folio-tab-record')).to_be_focused()
            if artifacts:
                page.locator('#how-title').click()
                page.wait_for_timeout(450);book.screenshot(path=artifacts/(name+'-record.png'),animations='allow')
                page.locator('#folio-tab-handoff').click();page.wait_for_timeout(450);book.screenshot(path=artifacts/(name+'-handoff.png'),animations='allow')
            # Change the user's system preference during a real in-flight transition.
            page.locator('#folio-tab-dates').click()
            page.evaluate("""()=>{const m=matchMedia('(prefers-reduced-motion: reduce)');window.folioReductionSeen=m.matches;m.addEventListener('change',e=>{if(e.matches)window.folioReductionSeen=true},{once:true})}""")
            page.emulate_media(reduced_motion='reduce')
            deadline=time.monotonic()+5
            while not page.evaluate('window.folioReductionSeen') and time.monotonic()<deadline:
                page.screenshot(animations='allow');page.wait_for_timeout(15)
            assert page.evaluate('window.folioReductionSeen'),(name,'preference event missing')
            terminal=page.locator('#folio-dates .folio-sheet-shape path').get_attribute('d')
            page.wait_for_timeout(150)
            assert terminal==page.locator('#folio-dates .folio-sheet-shape path').get_attribute('d'), (name,'hidden motion after preference change')
            assert page.evaluate("document.querySelector('[data-folio-book]').getAnimations({subtree:true}).every(a=>a.playState!=='running')"), name
            page.locator('#folio-tab-service').click();page.wait_for_timeout(75)
            assert page.evaluate("document.querySelector('[data-folio-book]').getAnimations({subtree:true}).every(a=>a.playState!=='running')"), name
            page.evaluate('sheetFrames.length=0');page.locator('#folio-tab-dates').click();page.wait_for_timeout(430)
            still=page.evaluate('sheetFrames.length');assert still<=1,(name,still)
            page.locator('#folio-dates .folio-go').click();expect(page).to_have_url(origin+'/guide#dates');expect(page.locator('#dates')).to_be_visible()
            assert not errors,(name,errors);assert len(loaded)==1,(name,loaded)
            details.append({'device':name,'width':width,'height':height,'distinctShapes':drawn,'targets':sizes['record'],'reducedShapes':still,'localSvgLibraryRequests':len(loaded)})
        finally:context.close()
    context=browser.new_context(locale="zh-CN",viewport={'width':390,'height':844},has_touch=True)
    try:
        page=context.new_page();page.route('**/vendor/d3-interpolate-path-*',lambda r:r.abort())
        page.goto(origin+'/#how');page.locator('#folio-tab-service').click();expect(page.locator('#folio-service')).to_be_visible()
        page.locator('#folio-service .folio-go').click();expect(page).to_have_url(origin+'/demo#service-kit')
        expect(page.locator('#panel-service-kit')).to_be_visible()
    finally:context.close()
    context=browser.new_context(locale="zh-CN",java_script_enabled=False,viewport={'width':390,'height':844})
    try:
        page=context.new_page();page.goto(origin+'/#how')
        for key,url in LINKS.items():
            expect(page.locator('#folio-'+key+' .folio-go')).to_be_visible()
            expect(page.locator('#folio-'+key+' .folio-go')).to_have_attribute('href',url)
        # Use the native link activation path without imposing scripted scroll timing.
        tab=page.locator('#folio-tab-dates')
        tab.focus();expect(tab).to_be_focused();page.keyboard.press('Enter')
        expect(page).to_have_url(origin+'/#folio-dates')
    finally:context.close()
    if artifacts:(artifacts/'stages.json').write_text(json.dumps(details,ensure_ascii=False,indent=2))
    print('PASS: three display classes, selectable linked records, SVG interpolation, keyboard, reduced motion, blocked module, no-JavaScript content.')
    print(json.dumps(details,ensure_ascii=False))

if __name__=='__main__':
    outfile=os.environ.get('FOLIORILL_TEST_ARTIFACTS');artifacts=Path(outfile) if outfile else None
    if artifacts:artifacts.mkdir(exist_ok=True,parents=True)
    engine=os.environ.get('FOLIORILL_BROWSER_ENGINE','chromium');exe=os.environ.get('CHROMIUM_EXECUTABLE') if engine=='chromium' else os.environ.get('WEBKIT_EXECUTABLE') if engine=='webkit' else None
    with isolated_server() as origin,sync_playwright() as runtime:
        with getattr(runtime,engine).launch(**({'executable_path':exe} if exe else {})) as browser:check(browser,origin,artifacts)
