"""Public motion carries actual document state; transient visuals cannot own it."""
from __future__ import annotations

import os
import time
from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server
from browser_public_devices import assert_public_local_geometry, TABLET_UA


PROFILES = (("desktop", 1440, 900, False), ("phone", 390, 844, True), ("tablet", 820, 1180, True))


# A real click can complete its animation before a busy headless compositor
# produces a single rAF callback. Observe all actual frames in the normal
# journey, and independently sample the actual native keyframes in a replay.
PUBLIC_MOTION_PROBE = r"""window.publicMotionEvents=[];
window.publicMotionFrames=[];
window.publicMotionControlled=[];
window.publicMotionControlErrors=[];
window.controlPublicMotion=false;
function markerGeometry(marker){
  const r=marker.getBoundingClientRect(),s=marker.parentElement.getBoundingClientRect();
  const hits=[...marker.parentElement.querySelectorAll('button')].map(button=>{const b=button.getBoundingClientRect(),x=b.left+b.width/2,y=b.top+b.height/2;return x<0||x>innerWidth||y<0||y>innerHeight||document.elementFromPoint(x,y)?.closest('button')===button});
  const selected=marker.parentElement.querySelector('[aria-selected="true"]').getBoundingClientRect();
  return {kind:'marker',contained:r.left>=s.left-1.5&&r.right<=s.right+1.5&&r.top>=s.top-1.5&&r.bottom<=s.bottom+1.5,
    actualHits:hits.every(Boolean),pointer:getComputedStyle(marker).pointerEvents,center:[r.left+r.width/2,r.top+r.height/2],
    selectedGap:Math.max(...['left','top','width','height'].map(k=>Math.abs(r[k]-selected[k])))};
}
function transferGeometry(packet,progress){
  const route=packet.closest('.material-transfer'),b=route.getBoundingClientRect(),t=packet.getBoundingClientRect(),
    f=document.querySelector('#sample-kit-form').getBoundingClientRect(),s=document.querySelector('#sample-sheet-preview').getBoundingClientRect();
  const painted={left:Math.max(b.left,t.left),right:Math.min(b.right,t.right)};
  const center=[t.left+t.width/2,t.top+t.height/2],style=getComputedStyle(route);
  const result={kind:'transfer',contained:painted.left<=painted.right&&painted.left>=f.right-1.5&&painted.right<=s.left+1.5,
    pointer:style.pointerEvents,tokenPointer:getComputedStyle(packet).pointerEvents,
    clipped:style.overflowX==='hidden'&&style.overflowY==='hidden',center};
  if(progress!==undefined){
    // Compare the real native interpolated packet center with the
    // measured SVG route between its adjacent 13 equal-length keyframes.
    const path=route.querySelector('path'),length=path.getTotalLength(),u=Math.min(12,Math.max(0,progress*12)),i=Math.floor(u);
    const a=path.getPointAtLength(length*i/12),c=path.getPointAtLength(length*Math.min(i+1,12)/12);
    const m=path.getScreenCTM(),point=new DOMPoint(a.x+(c.x-a.x)*(u-i),a.y+(c.y-a.y)*(u-i)).matrixTransform(m);
    result.pathGap=Math.hypot(point.x-center[0],point.y-center[1]);
  }
  return result;
}
function sampleEffect(original,target,kind){
  const effect=original.effect,timing=effect.getTiming(),duration=Number(timing.duration);
  if(!(duration>0))throw Error('Public motion has no positive native duration');
  // The copied effect overlays only the same animated element and uses
  // its native keyframes and easing. Both-sided fill exposes both exact
  // endpoints; the production effect's fill, timeline and callbacks are
  // untouched. This instrumentation is enabled only in the separate replay.
  const probe=new Animation(new KeyframeEffect(target,effect.getKeyframes(),{...timing,fill:'both'}),document.timeline);
  const samples=[];
  try{
    for(const fraction of [0,.25,.5,.75,1]){
      probe.currentTime=timing.delay+duration*fraction;
      const progress=probe.effect.getComputedTiming().progress;
      if(!Number.isFinite(progress))throw Error('Native effect did not render a sampled position');
      const geometry=kind==='marker'?markerGeometry(target):transferGeometry(target,progress);
      samples.push({...geometry,fraction,progress,transform:getComputedStyle(target).transform});
    }
  }finally{probe.cancel();}
  window.publicMotionControlled.push({kind,samples,duration,easing:timing.easing,released:probe.playState==='idle'&&!target.getAnimations().includes(probe)});
}
const nativeAnimate=Element.prototype.animate;
Element.prototype.animate=function(frames,options){
  const animation=nativeAnimate.call(this,frames,options);
  const entry={id:this.id,classes:typeof this.className==='string'?this.className:'svg',frameCount:frames.length,easing:options?.easing};
  const route=this.closest('.material-transfer');
  if(route){const b=route.getBoundingClientRect(),f=document.querySelector('#sample-kit-form').getBoundingClientRect(),s=document.querySelector('#sample-sheet-preview').getBoundingClientRect();entry.gutter={left:b.left,right:b.right,formRight:f.right,sheetLeft:s.left};}
  window.publicMotionEvents.push(entry);
  if(window.controlPublicMotion&&this.matches('.phase-travel,.material-token')){
    try{sampleEffect(animation,this,this.matches('.phase-travel')?'marker':'transfer');}
    catch(error){window.publicMotionControlErrors.push(String(error));}
  }
  return animation;
};
function inspectFrame(){
  const marker=document.querySelector('.phase-travel'),packet=document.querySelector('.material-token');
  if(marker?.getAnimations().some(a=>a.playState==='running'))window.publicMotionFrames.push(markerGeometry(marker));
  if(packet)window.publicMotionFrames.push(transferGeometry(packet));
  if(window.publicMotionFrames.length<700)requestAnimationFrame(inspectFrame);
}requestAnimationFrame(inspectFrame);"""


def assert_controlled_motion(page, name, kind, expected):
    controls = page.evaluate("publicMotionControlled")
    errors = page.evaluate("publicMotionControlErrors")
    assert not errors, (name, kind, errors)
    entries = [entry for entry in controls if entry["kind"] == kind]
    assert len(entries) >= expected, (name, kind, entries)
    for entry in entries:
        frames = entry["samples"]
        assert entry["duration"] > 0 and entry["released"], (name, entry)
        assert [f["fraction"] for f in frames] == [0, .25, .5, .75, 1], (name, entry)
        assert abs(frames[0]["progress"]) < .01 and abs(frames[-1]["progress"] - 1) < .01, (name, entry)
        assert all(f["contained"] and f["pointer"] == "none" for f in frames), (name, entry)
        assert len({f["transform"] for f in frames}) > 1, (name, entry)
        assert max(abs(a - b) for a, b in zip(frames[0]["center"], frames[-1]["center"])) > 1, (name, entry)
        if kind == "marker":
            assert all(f["actualHits"] for f in frames) and frames[-1]["selectedGap"] <= 1.5, (name, entry)
            if page.evaluate("CSS.supports('animation-timing-function','linear(0, 1)')"):
                assert entry["easing"].startswith("linear("), (name, entry)
        else:
            assert all(f["clipped"] and f["tokenPointer"] == "none" and f["pathGap"] <= 1.5 for f in frames), (name, entry)
    return len(entries)


def check(browser, origin):
    for name, width, height, touch in PROFILES:
        context = browser.new_context(
            viewport={"width": width, "height": height}, has_touch=touch, is_mobile=touch,
            device_scale_factor=1, locale="zh-CN", reduced_motion="no-preference",
            **({"user_agent": TABLET_UA} if name == "tablet" else {}),
        )
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        # Observe the real animation invocation, including a very short effect
        # that may already be finished when a slower engine returns from tap().
        page.add_init_script(PUBLIC_MOTION_PROBE)

        def press(selector):
            loc=page.locator(selector)
            expect(loc).to_be_visible()
            loc.scroll_into_view_if_needed()
            loc.tap() if touch else loc.click()

        def settle():
            deadline=time.monotonic()+5
            while time.monotonic()<deadline:
                if page.evaluate("() => document.getAnimations().every(a=>a.playState!=='running'&&!a.pending)"):return
                page.wait_for_timeout(30)
            raise AssertionError((name,'animations did not settle'))

        def reduce_now():
            # Headless engines can defer frame delivery. Observe the actual
            # MediaQueryList change, not a wall-clock guess after emulation.
            # The screenshot requests a genuine render; animations are allowed.
            page.evaluate("""()=>{window.publicReduction=[];const media=matchMedia('(prefers-reduced-motion: reduce)');
              media.addEventListener('change',event=>{
                const at=performance.now(),entry={matches:event.matches,checks:[]};window.publicReduction.push(entry);
                const check=()=>{
                  const active=document.getAnimations().filter(a=>a.playState==='running'||a.pending).map(a=>({type:a.constructor.name,duration:a.effect?.getTiming()?.duration,target:a.effect?.target?.id||a.effect?.target?.className||a.effect?.target?.tagName}));
                  const time=performance.now()-at;entry.checks.push({time,active});
                  if(active.some(a=>a.type==='Animation'||a.duration>1)&&time<100)setTimeout(check,8);
                };queueMicrotask(check);setTimeout(check,30);
              },{once:true});}""")
            page.emulate_media(reduced_motion='reduce')
            page.screenshot(animations='allow')
            deadline=time.monotonic()+8
            while time.monotonic()<deadline:
                observed=page.evaluate('publicReduction')
                if observed and observed[0]['checks']:break
                page.wait_for_timeout(25)
            else:raise AssertionError((name,'browser did not deliver the motion preference change'))
            assert observed[0]['matches'] and page.evaluate("matchMedia('(prefers-reduced-motion:reduce)').matches"),(name,observed)
            assert any(c['time']<=100 and not [a for a in c['active'] if a['type']=='Animation' or a['duration']>1] for c in observed[0]['checks']),(name,'active motion remained after the actual preference event',observed)
            settle()

        page.goto(origin)
        assert page.evaluate("import('/assets/motion-runtime.js').then(m => m.motionReady)") is True
        expect(page.locator('#scene-tab-0')).to_have_attribute('aria-selected','true')
        page.screenshot(animations='allow')
        initial=page.evaluate("""() => {const a=document.querySelector('.phase-travel').getBoundingClientRect(),b=document.querySelector('#scene-tab-0').getBoundingClientRect();return Math.max(Math.abs(a.left-b.left),Math.abs(a.top-b.top),Math.abs(a.width-b.width),Math.abs(a.height-b.height));}""")
        assert initial<=1,(name,'initial selection surface misaligned',initial)
        press('#scene-tab-1')
        expect(page.locator('#hero-open')).to_have_attribute('href','/demo#service-kit')
        assert_public_local_geometry(page, (name, 'home transition'))
        # The new actual selection remains immediately available; keyboard
        # changes in both directions cannot leave a marker on a stale tab.
        page.locator('#scene-tab-1').focus()
        page.keyboard.press('ArrowRight');page.keyboard.press('ArrowLeft')
        expect(page.locator('#scene-tab-1')).to_have_attribute('aria-selected','true')
        events=page.evaluate('publicMotionEvents')
        marker_events=[e for e in events if 'phase-travel' in e['classes']]
        assert marker_events, (name,events)
        if page.evaluate("CSS.supports('animation-timing-function','linear(0, 1)')"):
            assert any(e['easing'].startswith('linear(') for e in marker_events), (name,marker_events)
        reduce_now()
        frames=page.evaluate('publicMotionFrames')
        marker_frames=[f for f in frames if f['kind']=='marker']
        assert all(f['contained'] and f['actualHits'] and f['pointer']=='none' for f in marker_frames),(name,marker_frames)
        gap=page.evaluate("""() => {const a=document.querySelector('.phase-travel').getBoundingClientRect(), b=document.querySelector('#scene-tab-1').getBoundingClientRect();return Math.max(Math.abs(a.left-b.left),Math.abs(a.top-b.top),Math.abs(a.width-b.width),Math.abs(a.height-b.height));}""")
        assert gap<=1.5, (name,gap)
        expect(page.locator('#scene-panel')).to_contain_text('本次售后资料单')
        page.emulate_media(reduced_motion='no-preference')
        press('#hero-open')
        page.wait_for_url(origin+'/demo#service-kit');page.wait_for_load_state('domcontentloaded')
        expect(page.locator('#tab-service-kit')).to_have_attribute('aria-selected','true')
        assert page.evaluate("import('/assets/motion-runtime.js').then(m => m.motionReady)") is True
        page.evaluate("window.originalModel=document.querySelector('[data-material-row=\"field:model\"]')")
        press('#sample-kit-form label:has(input[value="serial"])')
        expect(page.locator('[data-material-row="field:serial"]')).to_contain_text('FIELD-SAMPLE-035')
        assert page.evaluate("window.originalModel===document.querySelector('[data-material-row=\"field:model\"]')")
        expect(page.locator('#sample-kit-content')).to_contain_text('F35-S')
        events=page.evaluate('publicMotionEvents')
        packing=[e for e in events if e.get('gutter')]
        if width>=820:
            assert any('material-token' in e['classes'] and e['frameCount']>=10 for e in packing), (name,events)
            for e in packing:
                g=e['gutter']; assert g['left']>=g['formRight'] and g['right']<=g['sheetLeft'], (name,g)
        else:
            assert not packing, (name,packing)
            expect(page.locator('#sample-preview-summary')).to_have_text('已选 3 项')
        # Removing a row commits the business state immediately, not after a
        # decorative exit. A fast repeat cannot leave ghost rows or packets.
        press('#sample-kit-form label:has(input[value="serial"])')
        expect(page.locator('[data-material-row="field:serial"]')).to_have_count(0)
        press('#sample-kit-form label:has(input[value="serial"])')
        press('#sample-kit-receipt')
        expect(page.locator('[data-material-row="receipt"]')).to_be_visible()
        expect(page.locator('#sample-kit-count')).to_have_text('说明单 + 1 份原件')
        assert page.locator('.material-transfer').count()<=1
        if width<=760:
            expect(page.locator('#sample-preview-summary')).to_have_text('已选 3 项 · 含原件')
            bar=page.locator('.sample-preview-jump').bounding_box()
            assert bar is not None and bar['y']>=-1 and bar['y']<height-44,(name,bar)
            assert page.locator('#sample-kit-receipt').evaluate("""e=>{const r=e.getBoundingClientRect(),hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return hit===e||hit?.closest('label')===e.closest('label')}"""),(name,'preview shortcut obscures the receipt control')
        transfers=[]
        if width>=820:
            frames=page.evaluate('publicMotionFrames');transfers=[f for f in frames if f['kind']=='transfer']
            assert all(f['contained'] and f['pointer']=='none' and f['tokenPointer']=='none' and f['clipped'] for f in transfers),(name,transfers)
            # Interrupt the transition by changing the actual viewport.
            page.set_viewport_size({'width':height,'height':width})
            expect(page.locator('.material-transfer')).to_have_count(0)
            expect(page.locator('#sample-kit-count')).to_have_text('说明单 + 1 份原件')
            assert page.evaluate('document.documentElement.scrollWidth<=document.documentElement.clientWidth+1')
            page.set_viewport_size({'width':width,'height':height})
        reduce_now()
        expect(page.locator('.material-transfer')).to_have_count(0)
        expect(page.locator('#sample-kit-count')).to_have_text('说明单 + 1 份原件')
        if width<=760:press('#show-sample-preview');expect(page.locator('#sample-sheet-preview')).to_be_focused()
        press('#tab-history');press('#event-toggle');page.locator('#event-title').fill('更换电池');press('#event-form [type=submit]')
        expect(page.locator('#timeline')).to_contain_text('更换电池')
        press('#tab-handoff');press('.field-choice label:has(input[value="purchased_on"])')
        expect(page.locator('#pass-fields')).to_contain_text('2026-09-12')
        settle()
        page.goto(origin+'/guide')
        page.locator('#guide-search').fill('备份');expect(page.locator('#search-state')).to_contain_text('找到')
        press('#backup details:first-of-type summary');expect(page.locator('#backup .file-choices')).to_be_visible()
        assert_public_local_geometry(page,(name,'guide expanded'))
        # Controlled replay is separate from the preceding normal journey. Do
        # not seek, pause or replace animations in the real user interactions.
        page.goto(origin)
        page.emulate_media(reduced_motion='no-preference')
        assert page.evaluate("import('/assets/motion-runtime.js').then(m=>m.motionReady)")
        page.screenshot(animations='allow')
        settle()
        page.evaluate("window.controlPublicMotion=true")
        press('#scene-tab-1')
        expect(page.locator('#hero-open')).to_have_attribute('href','/demo#service-kit')
        settle()
        press('#scene-tab-2')
        expect(page.locator('#scene-tab-2')).to_have_attribute('aria-selected','true')
        settle()
        press('#scene-tab-0')
        expect(page.locator('#scene-tab-0')).to_have_attribute('aria-selected','true')
        settle()
        marker_count=assert_controlled_motion(page,name,'marker',3)
        page.goto(origin+'/demo#service-kit')
        assert page.evaluate("import('/assets/motion-runtime.js').then(m=>m.motionReady)")
        page.screenshot(animations='allow')
        settle()
        page.evaluate("window.controlPublicMotion=true")
        press('#sample-kit-form label:has(input[value="serial"])')
        expect(page.locator('[data-material-row="field:serial"]')).to_contain_text('FIELD-SAMPLE-035')
        settle()
        press('#sample-kit-form label:has(input[value="serial"])')
        expect(page.locator('[data-material-row="field:serial"]')).to_have_count(0)
        settle()
        if width>=820:
            transfer_count=assert_controlled_motion(page,name,'transfer',2)
        else:
            assert not page.evaluate("publicMotionControlled") and not page.evaluate("publicMotionControlErrors")
            transfer_count=0
        assert not errors,(name,errors)
        print('PASS',name,'actual spring, keyed material transfer, immediate data, rapid selection, reduced motion and guide;',
              'natural samples',len(marker_frames),len(transfers),'; native seek samples',marker_count*5,transfer_count*5,flush=True)
        context.close()
    initial=browser.new_context(viewport={'width':390,'height':844},has_touch=True,is_mobile=True,locale='zh-CN',reduced_motion='reduce')
    page=initial.new_page();page.goto(origin);page.screenshot(animations='allow')
    page.locator('#scene-tab-1').tap()
    expect(page.locator('#hero-open')).to_have_attribute('href','/demo#service-kit')
    page.screenshot(animations='allow')
    assert page.evaluate("matchMedia('(prefers-reduced-motion:reduce)').matches&&document.getAnimations().every(a=>a.playState!=='running'&&!a.pending)")
    print('PASS initial reduced motion, real touch selection without running animations',flush=True)
    initial.close()


if __name__=='__main__':
    engine=os.environ.get('FOLIORILL_BROWSER_ENGINE','chromium')
    if engine not in {'chromium','webkit'}:raise ValueError('Browser engine must be chromium or webkit.')
    chrome=os.environ.get('CHROMIUM_EXECUTABLE') if engine=='chromium' else None
    with isolated_server() as origin,sync_playwright() as p:
        browser=getattr(p,engine).launch(**({'executable_path':chrome} if chrome else {}),headless=True)
        try:check(browser,origin)
        finally:browser.close()
