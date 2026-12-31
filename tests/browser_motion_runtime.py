"""Run presentation motion in real browser engines with the site's actual CSP."""
from __future__ import annotations

import json
import os
import statistics
import time
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright
from browser_workspace import isolated_server

PROBE = r"""async () => {
  const api=await import('/assets/motion-runtime.js');
  function withDeadline(promise,label){
    let timeout;
    const limit=new Promise((_,reject)=>{timeout=setTimeout(()=>{
      const active=document.getAnimations().map(a=>({state:a.playState,pending:a.pending,time:a.currentTime}));
      reject(new Error(label+' did not complete in 8 seconds; '+JSON.stringify({hidden:document.hidden,timeline:document.timeline.currentTime,active})));
    },8000);});
    return Promise.race([promise,limit]).finally(()=>clearTimeout(timeout));
  }
  const available=await withDeadline(api.motionReady,'Local motion module');
  const test=document.createElement('section');
  Object.assign(test.style,{position:'fixed',inset:'0 auto auto 0',width:'200px',height:'80px',pointerEvents:'none'});
  const node=document.createElement('span');
  node.style.cssText='display:block;width:40px;height:30px;transform:rotate(3deg);opacity:.84';
  test.append(node);
  document.body.append(test);
  const other=document.createElement('span');
  other.style.cssText='display:block;width:40px;height:30px';
  document.body.append(other);
  const frames=[{transform:'translateY(12px)',opacity:.55},{transform:'none',opacity:1}];
  const a=api.play(node,frames,{duration:340,easing:'spring',spring:{bounce:.14}});
  const timing=a?.effect?.getTiming();
  await new Promise(r=>setTimeout(r,65));
  const intermediate=getComputedStyle(node).transform;
  node.style.transform='rotate(8deg)';
  await withDeadline(a?.finished,'Actual browser animation');
  await withDeadline(new Promise(r=>requestAnimationFrame(r)),'Rendered animation frame');
  const afterFinish={transform:node.style.transform,opacity:node.style.opacity,animations:node.getAnimations().length};
  const first=api.play(node,frames,{duration:900,easing:'spring'});
  const second=api.play(node,frames,{duration:900,easing:'spring'});
  const outside=api.play(other,frames,{duration:900,easing:'spring'});
  const interrupted=first.playState;
  api.cancelWithin(test);
  const within={inside:second.playState,outside:outside.playState,transform:node.style.transform};
  api.cancelAll();
  const remaining=outside.playState;
  const stagger=api.stagger(45,{startDelay:20,from:'center'});
  const delays=Array.from({length:5},(_,i)=>stagger(i,5));
  // Frame sampling of eight brief compositor effects, with no forced layout per frame.
  const samples=[];
  const boxes=Array.from({length:8},()=>{
    const el=node.cloneNode();
    el.removeAttribute('style');
    el.style.cssText='display:inline-block;width:20px;height:20px;background:#d9ee92';
    test.append(el); return el;
  });
  // Anchor the observation window to a frame the engine actually rendered.
  // A delayed first callback is not an empty or zero-latency measurement.
  const firstFrame=await withDeadline(new Promise(r=>requestAnimationFrame(r)),'First compositor frame');
  const started=performance.now();
  const effects=boxes.map((el,i)=>api.play(el,frames,{easing:'spring',duration:340,delay:i*22}));
  const end=Math.max(...effects.map(effect=>Number(effect.effect.getComputedTiming().endTime)))+100;
  const setup=performance.now()-started;
  let last=firstFrame;
  const sampleFrames=new Promise(resolve=>{
    const frame=now=>{
      samples.push(now-last);
      last=now;
      if(now-firstFrame<end || samples.length<2)requestAnimationFrame(frame);
      else resolve();
    };
    requestAnimationFrame(frame);
  });
  await withDeadline(Promise.all([sampleFrames,...effects.map(effect=>effect.finished)]),'Compositor frame sampling');
  const leftovers=boxes.reduce((n,el)=>n+el.getAnimations().length,0);
  api.cancelAll();
  test.remove();other.remove();
  return {available,linearSupport:CSS.supports('animation-timing-function','linear(0, 1)'),timing,intermediate,afterFinish,
    interrupted,within,remaining,delays,samples,setup,leftovers};
}"""
PREFERENCE = r"""async () => {
  const api=await import('/assets/motion-runtime.js');
  await api.motionReady;
  const el=document.createElement('button');
  el.textContent='Animation';
  el.style.transform='rotate(7deg)';
  document.body.append(el);
  const a=api.play(el,[{transform:'scale(.8)'},{transform:'scale(1)'}],{duration:1100,easing:'spring'});
  window.motionProbe={api,el,a};
  return a?.playState;
}"""
PREFERENCE_RESULT = r"""() => {
  const {api, el, a}=window.motionProbe;
  const further=api.enter(el,{spring:true});
  return {state:a.playState,styles:el.style.transform,animationCount:el.getAnimations().length,
          reduce:api.reduced(),newAnimation:!!further};
}"""
FALLBACK = r"""async () => {
  const api=await import('/assets/motion-runtime.js');
  const available=await api.motionReady;
  const node=document.createElement('p'); node.textContent='fallback';document.body.append(node);
  const animation=api.enter(node,{spring:true,duration:60});
  const easing=animation?.effect?.getTiming().easing;
  let timeout;
  try {
    await Promise.race([animation?.finished,new Promise((_,reject)=>{
      timeout=setTimeout(()=>reject(new Error('Fallback browser animation did not complete in 8 seconds; state='+animation?.playState+', pending='+animation?.pending+', time='+animation?.currentTime)),8000);
    })]);
  } finally {clearTimeout(timeout);}
  return {available,easing,inline:node.style.cssText,count:node.getAnimations().length};
}"""
HIDDEN = r"""async () => {
  const api=await import('/assets/motion-runtime.js');
  await api.motionReady;
  const node=document.createElement('button');
  node.style.transform='rotate(4deg)';
  document.body.append(node);
  const effect=api.enter(node,{duration:1300,spring:true});
  // Headless engines do not consistently mark another open tab as hidden.
  // Exercise the visibility event explicitly; actual pagehide is tested separately.
  Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});
  try{
    document.dispatchEvent(new Event('visibilitychange'));
    return {state:effect.playState,inline:node.style.transform,started:!!api.enter(node,{spring:true})};
  } finally {
    delete document.hidden;
    node.remove();
  }
}"""
PAGEHIDE = r"""async () => {
  const api=await import('/assets/motion-runtime.js');
  await api.motionReady;
  const node=document.createElement('p'); node.textContent='page lifetime'; document.body.append(node);
  const effect=api.enter(node,{duration:1300,spring:true});
  window.addEventListener('pagehide',()=>sessionStorage.setItem('motion-lifetime-test',effect.playState),{once:true});
  return effect.playState;
}"""

def wait_until(page, predicate, timeout=8):
    # Evaluate an actual function rather than string eval under the production CSP.
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        if page.evaluate(predicate):return
        page.wait_for_timeout(15)
    raise AssertionError(predicate)

def exercise(browser, origin, width, height, touch):
    context = browser.new_context(
        viewport={"width": width,"height":height}, has_touch=touch,
        is_mobile=touch, locale="zh-CN", reduced_motion="no-preference",
    )
    page = context.new_page()
    errors = []
    external = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("request",lambda request: external.append(request.url)
            if urlsplit(request.url).scheme in ("http","https") and not request.url.startswith(origin+"/") else None)
    page.goto(origin+"/guide")
    # Render real pixels; never disable/fast-forward motion in an acceptance test.
    page.screenshot(animations="allow", timeout=8000)
    data = page.evaluate(PROBE)
    assert data["available"],data
    if data["linearSupport"]:
        assert data["timing"]["easing"].startswith("linear("),data["timing"]
    assert data["intermediate"] != "none",data
    assert data["afterFinish"]=={"transform":"rotate(8deg)","opacity":"0.84","animations":0},data
    assert data["interrupted"]=="idle",data
    assert data["within"]["inside"]=="idle" and data["within"]["outside"]!="idle",data
    assert data["within"]["transform"]=="rotate(8deg)" and data["remaining"]=="idle",data
    assert data["delays"]==[110,65,20,65,110],data
    assert data["leftovers"]==0 and len(data["samples"])>=2 and all(ms>=0 for ms in data["samples"]),data
    assert page.evaluate(PREFERENCE)!="idle"
    if touch:
        page.set_viewport_size({"width":height,"height":width})
    page.emulate_media(reduced_motion="reduce")
    wait_until(page,"()=>window.motionProbe.a.playState==='idle' && matchMedia('(prefers-reduced-motion: reduce)').matches")
    result=page.evaluate(PREFERENCE_RESULT)
    assert result=={"state":"idle","styles":"rotate(7deg)","animationCount":0,"reduce":True,"newAnimation":False},result
    page.emulate_media(reduced_motion="no-preference")
    wait_until(page,"()=>!matchMedia('(prefers-reduced-motion: reduce)').matches")
    assert page.evaluate(HIDDEN)=={"state":"idle","inline":"rotate(4deg)","started":False}
    assert page.evaluate(PAGEHIDE)!="idle"
    page.goto(origin+"/demo")
    assert page.evaluate("sessionStorage.getItem('motion-lifetime-test')")== "idle"
    assert not external and not errors,(external,errors)
    count=len(data["samples"])
    stats={"viewport":[width,height],"touch":touch,"nativeSpring":data["timing"]["easing"].startswith("linear("),
        "setupMs":round(data["setup"],1),"frames":count,"medianMs":round(statistics.median(data["samples"]),1),
        "p95Ms":round(sorted(data["samples"])[min(count-1,int(count*.95))],1) if count>=20 else None,
        "longestFrameMs":round(max(data["samples"]),1)}
    print(json.dumps(stats),flush=True)
    context.close()

def fallback(browser,origin):
    context=browser.new_context(locale="zh-CN",reduced_motion="no-preference")
    page=context.new_page()
    page.route("**/vendor/motion-15.0.3.js",lambda route: route.abort())
    page.goto(origin+"/guide")
    page.screenshot(animations="allow", timeout=8000)
    data=page.evaluate(FALLBACK)
    assert data["available"] is False and data["easing"].startswith("cubic-bezier"),data
    assert data["inline"]=="" and data["count"]==0,data
    details=page.locator("#start > details")
    summary=details.get_by_text("如何迁移已有的物品清单？", exact=True)
    assert details.count()==1 and summary.count()==1 and summary.is_visible()
    assert not details.evaluate("(el)=>el.open")
    summary.click()
    assert details.evaluate("(el)=>el.open")
    assert details.locator("p").is_visible()
    summary.click()
    assert not details.evaluate("(el)=>el.open")
    assert not details.locator("p").is_visible()
    context.close()

if __name__=="__main__":
    engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
    with isolated_server() as origin, sync_playwright() as playwright:
        executable=os.environ.get("CHROMIUM_EXECUTABLE") if engine=="chromium" else None
        browser=getattr(playwright,engine).launch(**({"executable_path":executable,"args":["--no-sandbox"]} if executable else {}))
        try:
            for width,height,touch in [(1440,900,False),(390,844,True),(820,1180,True)]:
                exercise(browser,origin,width,height,touch)
            fallback(browser,origin)
            print(f"{engine}: transient motion, real spring, interruptions, live motion preference, navigation and unavailable asset passed")
        finally:
            browser.close()
