"""Long legal labels and real controls in short viewports, including enlarged text."""
from __future__ import annotations

import io
import os
import re
import time
import zipfile
from uuid import uuid4
from urllib.parse import urlsplit
from PIL import Image, ImageDraw
from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server
from browser_locale_service import check_local_text, set_text_scale

PASSWORD="A private sample for long receipts 2027!"
PROFILES=((320,568),(568,320))


def text_value(language, prefix, length):
    source="远山光学相机资料维修保养检验记录" if language=="zh-CN" else "FieldCameraServiceRecordWithoutSpaces"
    return (prefix+source*length)[:length]


def png(color):
    # A real original, not a placeholder or screenshot of the interface.
    image=Image.new("RGB",(540,800),"#fefdf9");draw=ImageDraw.Draw(image)
    draw.rectangle((20,20,520,100),fill=color)
    for index in range(14):
        y=135+40*index;draw.rectangle((32,y,360-index*9,y+8),fill="#193d36")
        draw.rectangle((385,y,495,y+8),fill="#87958a")
    draw.rectangle((20,738,520,775),fill=color)
    output=io.BytesIO();image.save(output,format="PNG");return output.getvalue()


def call(context, origin, method, path, **kwargs):
    reply=context.request.fetch(origin+path,method=method,**kwargs)
    assert reply.ok,(method,path,reply.status,reply.text()[:200])
    return reply.json()


def register(context,origin):
    identity={"name":"Example owner","email":uuid4().hex+"@example.test","password":PASSWORD}
    call(context,origin,"POST","/api/auth/register",data=identity)
    return identity


def fixture(context,origin,language):
    values={"name":text_value(language,"相机档案甲" if language=="zh-CN" else "CameraArchiveA",160),
            "brand":text_value(language,"制造商品牌" if language=="zh-CN" else "BrandIdentity",120),
            "model":text_value(language,"光学设备型号" if language=="zh-CN" else "ModelIdentifier",160),
            "category":"PRIVATE-CATEGORY", "purchased_on":"2026-03-04","warranty_until":"2028-03-04",
            "price":"189.50","merchant":"PRIVATE-MERCHANT","notes":"PRIVATE-LONG-VIEWER-NOTES","serial":"PRIVATE-LONG-VIEWER-SERIAL"}
    item=call(context,origin,"POST","/api/items",data=values)["item"]
    path="/api/items/"+item["id"]
    docs={};events={}
    for index,color in enumerate(("#266840","#73493e","#3a5476","#806935")):
        length=63 if language=="zh-CN" else 190
        if index==3:filename="保修单照片.png" if language=="zh-CN" else "WarrantyPhoto.png"
        else:filename=text_value(language,("原件"+"甲乙乙"[index]) if language=="zh-CN" else "Receipt"+"ABB"[index],length)+".png"
        assert len(filename.encode("utf-8"))<=200 and not any(c.isspace() for c in filename)
        previous={x["id"] for x in item["attachments"]};payload=png(color)
        item=call(context,origin,"POST",path+"/attachments",multipart={"file":{"name":filename,"mimeType":"image/png","buffer":payload}})["item"]
        new=[d for d in item["attachments"] if d["id"] not in previous];assert len(new)==1 and new[0]["name"]==filename,new
        docs[index]={"id":new[0]["id"],"name":filename,"bytes":payload}
    for index in (1,2):
        title=text_value(language,("维修"+"甲乙"[index-1]) if language=="zh-CN" else "ServiceRecord"+"AB"[index-1],160)
        item=call(context,origin,"POST",path+"/events",data={"kind":"维修","title":title,"date":f"2026-12-{index:02}","notes":"Fictional record for the deletion acceptance check."})["item"]
        events[index]=next(x for x in item["events"] if x["title"]==title)
    return {"id":item["id"],"path":path,"values":values,"docs":docs,"events":events}


def geometry(page,selectors,dialog=None):
    """Actual rendered ranges and local horizontal extents, never stage crop."""
    check_local_text(page,selectors)
    measured=page.evaluate("""sel=>[...document.querySelectorAll(sel)].filter(e=>e.getClientRects().length&&
       e.getBoundingClientRect().width>2&&!e.closest('[hidden],.sr-only,[aria-hidden=true]')&&getComputedStyle(e).visibility==='visible')
       .filter(e=>e.clientWidth>0&&e.scrollWidth>e.clientWidth+1).map(e=>[e.className,e.id,e.clientWidth,e.scrollWidth,e.textContent.trim().slice(0,70)])""",selectors)
    assert not measured,measured
    if dialog:
        bounds=page.locator(dialog).evaluate("""e=>{const r=e.getBoundingClientRect();return {left:r.left,right:r.right,top:r.top,bottom:r.bottom,
            width:e.clientWidth,scroll:e.scrollWidth,viewport:innerWidth,height:innerHeight};}""")
        assert bounds["left"]>=-1 and bounds["right"]<=bounds["viewport"]+1,bounds
        assert bounds["top"]>=-1 and bounds["bottom"]<=bounds["height"]+1 and bounds["scroll"]<=bounds["width"]+1,bounds


def measure_hit(control):
    return control.evaluate("""el=>{
      const r=el.getBoundingClientRect();let left=Math.max(0,r.left),right=Math.min(innerWidth,r.right),
        top=Math.max(0,r.top),bottom=Math.min(innerHeight,r.bottom);
      for(let p=el.parentElement;p;p=p.parentElement){
        const s=getComputedStyle(p),b=p.getBoundingClientRect(),x=b.left+p.clientLeft,y=b.top+p.clientTop;
        if(/^(auto|scroll|hidden|clip)$/.test(s.overflowX)){left=Math.max(left,x);right=Math.min(right,x+p.clientWidth);}
        if(/^(auto|scroll|hidden|clip)$/.test(s.overflowY)){top=Math.max(top,y);bottom=Math.min(bottom,y+p.clientHeight);}
      }
      const x=(left+right)/2,y=(top+bottom)/2,hit=document.elementFromPoint(x,y);
      return {w:r.width,h:r.height,visibleW:right-left,visibleH:bottom-top,x,y,hit:el===hit||el.contains(hit),blocked:hit?.className};
    }""")


def reachable(page,control,minimum=48):
    expect(control).to_be_visible();expect(control).to_be_enabled()
    control.scroll_into_view_if_needed()
    result=measure_hit(control)
    def valid(r):return r["visibleW"]>=minimum-.1 and r["visibleH"]>=minimum-.1 and r["hit"]
    # A tall label can exceed the height of a short dialog. Exercise actual
    # browser scrolling to its start or center, then hit a genuinely visible
    # portion inside *all* scroll/clipping ancestors, not its offscreen center.
    for alignment in ("start","center","end"):
        if valid(result):break
        control.evaluate("(e,b)=>e.scrollIntoView({block:b,inline:'nearest',behavior:'instant'})",alignment)
        result=measure_hit(control)
    assert result["w"]>=minimum-.1 and result["h"]>=minimum-.1,result
    assert valid(result),result
    return result

def press(page,control,minimum=48):
    # The actual viewport point is checked *after* scrolling. No force click,
    # DOM click dispatch, or screenshot substitutes for the touch action.
    rect=reachable(page,control,minimum)
    page.touchscreen.tap(rect["x"],rect["y"])


def reader(page,dialog,host,name):
    shell=page.locator(dialog);expect(shell).to_be_visible()
    image=shell.locator(host+" img");expect(image).to_be_visible()
    page.wait_for_function("s=>document.querySelector(s)?.naturalWidth===540",arg=dialog+" "+host+" img")
    expect(image).to_have_attribute("alt",name)
    selectors=",".join(dialog+" "+part for part in ("h2",".dhead",".dhead .eyebrow",".dfoot","header",".reader-toolbar",".reader-meta",".reader-controls",".reader-controls button","[data-reader-scale]"))
    geometry(page,selectors,dialog)
    stage=shell.locator(".reader-stage");stage.scroll_into_view_if_needed()
    visible=measure_hit(stage)
    if not visible["hit"] or visible["visibleH"]<60:
        stage.evaluate("e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'})")
        visible=measure_hit(stage)
    assert visible["w"]>=160 and visible["h"]>=80 and visible["visibleH"]>=60 and visible["visibleW"]>=160 and visible["hit"],visible
    def dimensions():
        result=image.evaluate("e=>{const r=e.getBoundingClientRect();return [r.width,r.height,e.naturalWidth,e.naturalHeight]}")
        assert abs(result[0]/result[1]-result[2]/result[3])<.02,result
        return result
    initial=dimensions()
    press(page,shell.locator('[data-reader="in"]'))
    larger=dimensions();assert larger[0]>initial[0]+1 and larger[1]>initial[1]+1,(initial,larger)
    press(page,shell.locator('[data-reader="out"]'))
    smaller=dimensions();assert smaller[0]<larger[0]-1 and smaller[1]<larger[1]-1,(larger,smaller)
    fit=shell.locator('[data-reader="fit"]')
    if not fit.is_disabled():press(page,fit)
    geometry(page,selectors,dialog)
    return image


def initial_reader_position(page):
    """A newly opened original must not inherit another document's scroll."""
    shell=page.locator("#dialog.receipt-reader-dialog");expect(shell).to_be_visible()
    page.wait_for_function("()=>document.querySelector('#dialog .receipt-image img')?.naturalWidth===540")
    result=shell.evaluate("""e=>{const root=e.querySelector('#dialog-body'),bounds=e.getBoundingClientRect(),
      label=e.querySelector('.dhead .eyebrow').getBoundingClientRect(),active=document.activeElement,
      focus=active.getBoundingClientRect(),top=Math.max(0,bounds.top),bottom=Math.min(innerHeight,bounds.bottom),
      left=Math.max(0,bounds.left),right=Math.min(innerWidth,bounds.right),
      visibleTop=Math.max(focus.top,top),visibleBottom=Math.min(focus.bottom,bottom),
      visibleLeft=Math.max(focus.left,left),visibleRight=Math.min(focus.right,right),
      hit=document.elementFromPoint((visibleLeft+visibleRight)/2,(visibleTop+visibleBottom)/2);
      return {scrollTop:root.scrollTop,labelVisible:label.top>=top-1&&label.bottom<=bottom+1&&label.width>0,
        focusInside:e.contains(active)||active===e,focusVisible:visibleBottom>visibleTop&&visibleRight>visibleLeft,
        focusHit:hit===active||active.contains(hit),label:[label.top,label.bottom],dialog:[top,bottom],
        focus:[active.tagName,active.className,focus.top,focus.bottom]};}""")
    assert result["scrollTop"]<=1 and result["labelVisible"] and result["focusInside"] and result["focusVisible"] and result["focusHit"],result


def case_initial_position(page,short=False):
    shell=page.locator("#case-lightbox");expect(shell).to_be_visible()
    page.wait_for_function("()=>document.querySelector('#case-lightbox img')?.naturalWidth===540")
    state=shell.evaluate("""e=>{const bounds=e.getBoundingClientRect(),title=e.querySelector('h2').getBoundingClientRect(),
      close=e.querySelector('[data-case="close-image"]'),active=document.activeElement;
      const top=Math.max(0,bounds.top),bottom=Math.min(innerHeight,bounds.bottom);
      return {scroll:e.scrollTop,titleTop:title.top-bounds.top,titleVisible:title.top>=top-1&&title.bottom<=bottom+1,
        closeFocused:active===close,focusInside:e.contains(active)};}""")
    target=measure_hit(shell.locator('[data-case="close-image"]'))
    assert state["focusInside"] and state["closeFocused"] and target["hit"] and min(target["visibleW"],target["visibleH"])>=47.9,(state,target)
    if short:assert state["scroll"]<=1 and state["titleVisible"],state
    return state


def original_viewers(page,stored,selected_before):
    original=stored["docs"][0];aid=original["id"]
    enlarged=page.evaluate("parseFloat(getComputedStyle(document.documentElement).fontSize)")>=31.9
    narrow_large=page.viewport_size=={"width":320,"height":568} and enlarged
    direct=page.locator(f'[data-record-entry="{aid}"] a[download]')
    expect(direct).to_have_text(original["name"])
    with page.expect_download() as downloaded:press(page,direct,44)
    assert downloaded.value.path().read_bytes()==original["bytes"]
    trigger=page.locator(f'[data-act="preview-file"][data-id="{aid}"]')
    press(page,trigger)
    initial_reader_position(page)
    reader(page,"#dialog",".receipt-image",original["name"])
    expect(page.locator("#dialog-title")).to_have_text(original["name"])
    with page.expect_download() as download:press(page,page.locator("#dialog a[download]"))
    assert download.value.path().read_bytes()==original["bytes"]
    # Close the first reader at the actual footer after moving through its
    # long heading and image. In the smallest enlarged viewport this really
    # scrolls the outer dialogue, not merely the image's own zoom surface.
    close=page.locator('#dialog .dfoot [data-act="close"]');position=reachable(page,close)
    if narrow_large:
        scrolled=page.locator("#dialog-body").evaluate("e=>e.scrollTop")
        assert scrolled>1,("long reader was not scrolled before closing",scrolled)
    page.touchscreen.tap(position["x"],position["y"])
    expect(page.locator("#dialog")).to_be_hidden();expect(trigger).to_be_focused()
    # Open a different actual original without reloading. The second text
    # size follows deletion of one sibling, so the remaining former duplicate
    # has no number. Both the current content and initial read position matter.
    other=stored["docs"][2 if selected_before else 1];other_id=other["id"]
    row=page.locator(f'[data-record-entry="{other_id}"]');duplicate=row.locator(".file-duplicate")
    if selected_before:expect(duplicate).to_have_count(0);badge=""
    else:expect(duplicate).to_be_visible();badge=duplicate.inner_text()
    language=page.locator("html").get_attribute("lang")
    other_trigger=page.locator(f'[data-act="preview-file"][data-id="{other_id}"]')
    press(page,other_trigger);initial_reader_position(page)
    expect(page.locator("#dialog-title")).to_have_text(other["name"])
    if badge:expect(page.locator("#dialog .file-preview-kicker .file-duplicate")).to_have_text(badge)
    else:expect(page.locator("#dialog .file-preview-kicker .file-duplicate")).to_have_count(0)
    displayed=other["name"]+((", " if language=="en" else "，")+badge if badge else "")
    expect(page.locator("#dialog .receipt-image img")).to_have_attribute("alt",displayed)
    geometry(page,"#dialog .dhead,#dialog .dhead .eyebrow,#dialog-title,#dialog .dfoot .btn","#dialog")
    with page.expect_download() as second_download:press(page,page.locator("#dialog a[download]"))
    assert second_download.value.path().read_bytes()==other["bytes"]
    if narrow_large:
        close=page.locator('#dialog .dfoot [data-act="close"]');position=reachable(page,close)
        scrolled=page.locator("#dialog-body").evaluate("e=>e.scrollTop")
        assert scrolled>1,("second long reader was not scrolled before closing",scrolled)
        page.touchscreen.tap(position["x"],position["y"])
    else:page.keyboard.press("Escape")
    expect(page.locator("#dialog")).to_be_hidden();expect(other_trigger).to_be_focused()
    if narrow_large:
        # A much shorter third name is the precise transition that must not
        # inherit the previous long document's reading position.
        short=stored["docs"][3];short_trigger=page.locator(f'[data-act="preview-file"][data-id="{short["id"]}"]')
        press(page,short_trigger);initial_reader_position(page)
        expect(page.locator("#dialog-title")).to_have_text(short["name"])
        expect(page.locator("#dialog .file-preview-kicker .file-duplicate")).to_have_count(0)
        expect(page.locator("#dialog .receipt-image img")).to_have_attribute("alt",short["name"])
        with page.expect_download() as third_download:press(page,page.locator("#dialog a[download]"))
        assert third_download.value.path().read_bytes()==short["bytes"]
        page.keyboard.press("Escape");expect(page.locator("#dialog")).to_be_hidden();expect(short_trigger).to_be_focused()
    press(page,page.locator('a[href="#case/'+stored["id"]+'"]'),44)
    expect(page.locator("#case-editor")).to_be_visible()
    peek=page.locator(f'#case-editor [data-file="{aid}"]')
    checkbox=page.locator(f'#case-editor input[name="attachment_ids"][value="{aid}"]')
    if selected_before:expect(checkbox).to_be_checked()
    else:expect(checkbox).not_to_be_checked()
    press(page,peek,44)
    first_position=case_initial_position(page) if enlarged else None
    reader(page,"#case-lightbox",".case-image-frame",original["name"])
    expect(page.locator("#case-lightbox-title")).to_have_text(original["name"])
    if enlarged:
        scrolled=page.locator("#case-lightbox").evaluate("e=>e.scrollTop")
        assert scrolled>1,("long service reader was not scrolled",scrolled)
        page.keyboard.press("Escape")
    else:press(page,page.locator('#case-lightbox [data-case="close-image"]'))
    expect(page.locator("#case-lightbox")).to_be_hidden();expect(peek).to_be_focused()
    if enlarged:
        # The service reader keeps this same draft while its next original
        # opens at the new title, not the previous picture's bottom position.
        short=stored["docs"][3];short_id=short["id"]
        short_peek=page.locator(f'#case-editor [data-file="{short_id}"]')
        short_checkbox=page.locator(f'#case-editor input[name="attachment_ids"][value="{short_id}"]')
        expect(short_checkbox).not_to_be_checked()
        # Inspect the exact Blob used by the actual decoded reader image.
        # A browser inspector may evict its network buffer even though the
        # application received every byte. Observe the native URL creation
        # without replacing the response or issuing a second HTTP request.
        page.evaluate("""()=>{
          const original=URL.createObjectURL,blobs=new Map();
          window.__foliorillShortReaderBlob={original,blobs};
          URL.createObjectURL=function(value){
            const url=original.call(this,value);
            if(value instanceof Blob)blobs.set(url,value);
            return url;
          };
        }""")
        try:
            with page.expect_response(lambda r:urlsplit(r.url).path==stored["path"]+"/attachments/"+short_id and r.request.method=="GET") as read:
                press(page,short_peek,44)
            assert read.value.ok
            case_initial_position(page,short=True)
            expect(page.locator("#case-lightbox-title")).to_have_text(short["name"])
            expect(page.locator("#case-lightbox-title .file-duplicate")).to_have_count(0)
            image=page.locator("#case-lightbox .case-image-frame img")
            shown=image.evaluate("""async e=>{
              const url=e.currentSrc,blob=window.__foliorillShortReaderBlob.blobs.get(url);
              if(!blob)throw Error("Reader image did not use a newly created original blob");
              return {url,width:e.naturalWidth,height:e.naturalHeight,alt:e.alt,
                type:blob.type,bytes:Array.from(new Uint8Array(await blob.arrayBuffer()))};
            }""")
            assert shown["url"].startswith("blob:") and shown["width"]==540 and shown["height"]>0 and shown["alt"]==short["name"],shown
            assert shown["type"]=="image/png" and bytes(shown["bytes"])==short["bytes"]
        finally:
            page.evaluate("""()=>{
              const observed=window.__foliorillShortReaderBlob;
              if(observed){URL.createObjectURL=observed.original;observed.blobs.clear();delete window.__foliorillShortReaderBlob;}
            }""")
        reader(page,"#case-lightbox",".case-image-frame",short["name"])
        press(page,page.locator('#case-lightbox [data-case="close-image"]'))
        expect(page.locator("#case-lightbox")).to_be_hidden();expect(short_peek).to_be_focused()
        expect(short_checkbox).not_to_be_checked()
        if selected_before:expect(checkbox).to_be_checked()
        else:expect(checkbox).not_to_be_checked()
    press(page,peek,44);expect(page.locator("#case-lightbox img")).to_be_visible()
    if enlarged:
        repeated=case_initial_position(page)
        # A long heading may legitimately require native focus scrolling, but
        # the same original must begin at the same place each time.
        assert abs(repeated["scroll"]-first_position["scroll"])<=2 and abs(repeated["titleTop"]-first_position["titleTop"])<=2,(first_position,repeated)
        expect(page.locator("#case-lightbox img")).to_have_attribute("alt",original["name"])
    page.keyboard.press("Escape");expect(page.locator("#case-lightbox")).to_be_hidden();expect(peek).to_be_focused()
    if selected_before:expect(checkbox).to_be_checked()
    else:
        expect(checkbox).not_to_be_checked()
        press_share_choice(page,checkbox.locator("xpath=.."));expect(checkbox).to_be_checked()
    page.locator("#case-description").fill("The original is required for a repair review.")
    press(page,page.locator('.case-small-nav [data-view-to="proof"]'),44)
    expect(page.locator("#case-paper")).to_contain_text(stored["values"]["name"])
    expect(page.locator("#case-paper")).to_contain_text(original["name"])
    with page.expect_download() as packet:press(page,page.locator('[data-case="download"]'))
    with zipfile.ZipFile(packet.value.path()) as archive:
        files=[p for p in archive.namelist() if p.startswith("files/")]
        assert len(files)==1 and archive.read(files[0])==original["bytes"],files
    press(page,page.locator(".case-work > .back"),44)
    expect(page.locator(".detail-hero h1")).to_have_text(stored["values"]["name"])


def value_width(value,container):
    # The available column should fit a meaningful part of a long value, not
    # just one glyph. Use the real current font and the real container width.
    width=value.evaluate("""(el,selector)=>{const s=getComputedStyle(el),c=document.createElement('canvas').getContext('2d');
        c.font=s.fontStyle+' '+s.fontWeight+' '+s.fontSize+' '+s.fontFamily;const sample=[...el.textContent].slice(0,6).join('');
        return {actual:el.getBoundingClientRect().width,needed:Math.min(el.closest(selector).getBoundingClientRect().width*.65,c.measureText(sample).width),font:s.font};}""",container)
    assert width["actual"]>=width["needed"]-1,width


def watch_corrected_reopen(page,aid):
    """Observe the first reachable frame after cancelling a changed record."""
    page.evaluate("""aid=>{
      const dialog=document.querySelector('#dialog');
      const trigger=()=>document.querySelector('[data-act="delete-event"][data-id="'+CSS.escape(aid)+'"]');
      const watch={first:null,events:[]};
      let frame=0;
      const measured=()=>{
        const el=trigger();if(!el)return null;
        const r=el.getBoundingClientRect();
        let left=Math.max(0,r.left),right=Math.min(innerWidth,r.right),
            top=Math.max(0,r.top),bottom=Math.min(innerHeight,r.bottom);
        for(let p=el.parentElement;p;p=p.parentElement){
          const s=getComputedStyle(p),b=p.getBoundingClientRect(),x=b.left+p.clientLeft,y=b.top+p.clientTop;
          if(/^(auto|scroll|hidden|clip)$/.test(s.overflowX)){left=Math.max(left,x);right=Math.min(right,x+p.clientWidth);}
          if(/^(auto|scroll|hidden|clip)$/.test(s.overflowY)){top=Math.max(top,y);bottom=Math.min(bottom,y+p.clientHeight);}
        }
        const x=(left+right)/2,y=(top+bottom)/2,hit=document.elementFromPoint(x,y);
        return {x,y,box:[r.left,r.top,r.width,r.height],scroll:[scrollX,scrollY],
          fullyReachable:Math.min(r.width,r.height,right-left,bottom-top)>=47.9&&(hit===el||el.contains(hit)),
          notesOpen:!!el.closest('[data-record-entry]').querySelector('details[open]'),
          time:performance.now()};
      };
      const observe=(phase)=>{
        if(dialog.open||watch.first)return;
        const hit=measured();
        if(hit?.fullyReachable){watch.first={...hit,phase};return;}
        if(!frame)frame=requestAnimationFrame(()=>{frame=0;observe('frame');});
      };
      const observer=new MutationObserver(()=>observe('closed'));
      observer.observe(dialog,{attributes:true,attributeFilter:['open']});
      const capture=event=>{
        if(!watch.first||dialog.open)return;
        const target=event.target.closest('[data-act]');
        watch.events.push({kind:event.type,act:target?.dataset.act,id:target?.dataset.id,
          trusted:event.isTrusted,point:[event.clientX,event.clientY],...measured()});
      };
      for(const type of ['pointerdown','pointerup','click'])document.addEventListener(type,capture,true);
      watch.stop=()=>{
        observer.disconnect();if(frame)cancelAnimationFrame(frame);
        for(const type of ['pointerdown','pointerup','click'])document.removeEventListener(type,capture,true);
      };
      window.__correctedReopen=watch;
    }""",aid)


def press_visible_corrected_entry(page,dialog,aid,corrected):
    # Use the first actual reachable frame, not a later re-measurement after a
    # focus restoration has moved the action. A deliberate 100ms pause models
    # a person aiming while deferred focus restoration may still be running;
    # it must not move the already reachable target.
    try:
        page.wait_for_function("()=>Boolean(window.__correctedReopen.first)")
        first=page.evaluate("()=>window.__correctedReopen.first")
        assert first["fullyReachable"] and not first["notesOpen"],first
        time.sleep(.1)
        page.touchscreen.tap(first["x"],first["y"])
        events=page.evaluate("()=>window.__correctedReopen.events")
        print("Corrected-entry position:",first,"touch:",[{k:e.get(k) for k in ("kind","act","point","scroll","box","time")} for e in events],flush=True)
        assert [e["kind"] for e in events]==["pointerdown","pointerup","click"],(first,events)
        for event in events:
            assert event["trusted"] and event.get("act")=="delete-event" and event.get("id")==aid,(first,event)
            assert event["fullyReachable"] and not event["notesOpen"],(first,event)
            assert max(abs(a-b) for a,b in zip(first["scroll"],event["scroll"]))<=1,(first,event)
            assert max(abs(a-b) for a,b in zip(first["box"],event["box"]))<=1,(first,event)
            assert max(abs(a-b) for a,b in zip((first["x"],first["y"]),event["point"]))<=1,(first,event)
        assert events[0]["time"]-first["time"]>=99,(first,events[0])
        expect(dialog).to_be_visible()
        expect(dialog.locator("[data-delete-review]")).to_have_count(0)
        expect(dialog.locator(".dbody p")).to_contain_text(corrected)
        expect(page.locator(f'[data-record-entry="{aid}"] details[open]')).to_have_count(0)
        print("PASS visible corrected-entry action retained its position and real touch",flush=True)
    finally:
        page.evaluate("()=>{window.__correctedReopen?.stop();delete window.__correctedReopen;}")


def confirm_delete(page,context,peer,origin,stored,index,language,*,verify_reopen_position=False):
    path=stored["path"]
    for kind,record in (("file",stored["docs"][index]),("event",stored["events"][index])):
        aid=record["id"];title=record["name"] if kind=="file" else record["title"]
        endpoint=path+"/"+("attachments" if kind=="file" else "events")+"/"+aid
        trigger=page.locator(f'[data-act="delete-{kind}"][data-id="{aid}"]')
        before=call(context,origin,"GET",path)["item"]
        field="attachments" if kind=="file" else "events"
        previous={part["id"] for part in before[field]};assert aid in previous
        press(page,trigger)
        dialog=page.locator("#dialog")
        expect(dialog.locator(".dbody p")).to_contain_text(title)
        if kind=="file":
            same=[part["id"] for part in before["attachments"] if part["name"]==title]
            if len(same)>1:
                number=("同名 " if language=="zh-CN" else "Same name ")+f"{same.index(aid)+1}/{len(same)}"
                expect(dialog.locator(".dbody p")).to_contain_text(number)
        geometry(page,"#dialog .dhead,#dialog h2,#dialog .dbody p,#dialog .dfoot,#dialog .dfoot button","#dialog")
        press(page,dialog.locator('.dfoot [data-act="close"]'),44)
        expect(dialog).to_be_hidden()
        unchanged=call(context,origin,"GET",path)["item"]
        assert {part["id"] for part in unchanged[field]}==previous
        press(page,trigger)
        expect(dialog.locator(".dbody p")).to_contain_text(title)
        if kind=="event":
            # A second authenticated session corrects the same synthetic row
            # while the original deletion review is still open. The first
            # real DELETE must be blocked by the original revision.
            live=call(peer,origin,"GET",path)["item"]
            corrected=text_value(language,"核实后记录" if language=="zh-CN" else "VerifiedCorrection",160)
            notes=text_value(language,"复核说明" if language=="zh-CN" else "VerifiedExtendedRepairNotes",240)
            call(peer,origin,"PATCH",endpoint,headers={"If-Match":'"'+live["updated_at"]+'"'},data={"title":corrected,"notes":notes})
            with page.expect_response(lambda r:r.url==origin+endpoint+"?include=relationships,actions" and r.request.method=="DELETE") as stale:
                press(page,dialog.locator('.dfoot [type="submit"]'))
            assert stale.value.status==412,stale.value.status
            review=dialog.locator("[data-delete-review]");expect(review).to_be_visible()
            title_value=review.locator("dd").filter(has_text=corrected)
            notes_value=review.locator("dd").filter(has_text=notes)
            expect(title_value).to_have_text(corrected);expect(notes_value).to_have_text(notes)
            geometry(page,"[data-delete-review],[data-delete-review] h3,[data-delete-review] dl,[data-delete-review] dt,[data-delete-review] dd,#dialog .dfoot button","#dialog")
            for value in (title_value,notes_value):
                # A label must not collapse its adjacent value to a one-glyph
                # column at enlarged text. Use the actual font's six-glyph
                # sample and available list width rather than guessed pixels.
                value_width(value,"dl")
            current=call(peer,origin,"GET",path)["item"]
            assert {part["id"] for part in current["events"]}==previous
            if verify_reopen_position:watch_corrected_reopen(page,aid)
            press(page,dialog.locator('.dfoot [data-act="close"]'),44)
            expect(dialog).to_be_hidden()
            preserved=next(e for e in call(peer,origin,"GET",path)["item"]["events"] if e["id"]==aid)
            assert preserved["title"]==corrected and preserved["notes"]==notes
            if verify_reopen_position:
                press_visible_corrected_entry(page,dialog,aid,corrected)
            else:
                press(page,trigger)
                expect(dialog.locator(".dbody p")).to_contain_text(corrected)
        with page.expect_response(lambda r:r.url==origin+endpoint+"?include=relationships,actions" and r.request.method=="DELETE") as reply:
            press(page,dialog.locator('.dfoot [type="submit"]'))
        assert reply.value.ok,reply.value.text()
        expect(dialog).to_be_hidden();expect(trigger).to_have_count(0)
        after=call(context,origin,"GET",path)["item"]
        assert {part["id"] for part in after[field]}==previous-{aid}
        # Other originals remain byte-exact after deleting the synthetic target.
        remaining={part["id"] for part in after["attachments"]}
        for original in stored["docs"].values():
            if original["id"] in remaining:
                response=context.request.get(origin+path+"/attachments/"+original["id"])
                assert response.ok and response.body()==original["bytes"]


def press_share_choice(page,label):
    # The checkbox is at the first line of the selectable label. For a value
    # taller than the viewport, scroll that first line into view instead of
    # assuming the geometric center of the entire multi-line card is visible.
    checkbox=label.locator("input");expect(checkbox).to_be_enabled()
    checkbox.scroll_into_view_if_needed()
    area=measure_hit(label);target=measure_hit(checkbox)
    if not target["hit"] or min(area["visibleW"],area["visibleH"])<47.9:
        checkbox.evaluate("e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'})")
        area=measure_hit(label);target=measure_hit(checkbox)
    assert min(area["w"],area["h"],area["visibleW"],area["visibleH"])>=47.9,area
    assert target["hit"] and target["visibleW"]>0 and target["visibleH"]>0,target
    page.touchscreen.tap(target["x"],target["y"])


def share_and_receive(page,owner,recipient,origin,stored,language,scale):
    path=stored["path"];values=stored["values"]
    create=page.locator('[data-act="share"]')
    before=call(owner,origin,"GET",path+"/passes")["passes"]
    press(page,create,44)
    form=page.locator("#modal-form");expect(form.locator("[data-share-name]")).to_have_text(values["name"])
    geometry(page,"#modal-form h2,#modal-form [data-share-name],#modal-form .share-choice,#modal-form .share-choice small,#modal-form .dfoot button","#dialog")
    brand=form.locator('label.share-choice:has(input[value="brand"])');expect(brand).to_contain_text(values["brand"])
    value_width(brand.locator("small"),"label")
    model=form.locator('label.share-choice:has(input[value="model"])');expect(model).to_contain_text(values["model"])
    value_width(model.locator("small"),"label")
    press_share_choice(page,brand);expect(brand.locator("input")).to_be_checked()
    press(page,form.locator('.dfoot [data-act="close"]'),44)
    discard=page.locator('#discard-panel [data-act="discard"]')
    if discard.is_visible():press(page,discard,44)
    expect(page.locator("#dialog")).to_be_hidden()
    assert call(owner,origin,"GET",path+"/passes")["passes"]==before
    press(page,create,44)
    for field in ("brand","model","purchased_on"):
        label=form.locator('label.share-choice:has(input[value="'+field+'"])')
        if not label.locator("input").is_checked():press_share_choice(page,label)
    expect(form.locator('input[value="category"]')).not_to_be_checked()
    days=form.locator('[name="days"]');reachable(page,days,44);days.select_option("30")
    with page.expect_response(lambda r:r.url==origin+path+"/passes" and r.request.method=="POST") as created:
        press(page,form.locator('.dfoot [type="submit"]'))
    assert created.value.ok,created.value.text()
    expect(page.locator("#share-value")).to_be_visible()
    handoff=page.locator("#share-value").input_value();assert urlsplit(handoff).path.startswith("/p/")
    new=call(owner,origin,"GET",path+"/passes")["passes"]
    assert len(new)==len(before)+1
    geometry(page,"#dialog .dhead,#dialog .dfoot,#dialog .dfoot .btn","#dialog")
    # Delivery actions are real, visible controls: copy precisely the newly
    # created link (or select it when clipboard access is not available), then
    # open that card through its own link before testing the recipient account.
    copy_button=page.locator('#dialog .dfoot [data-act="copy-shown"]')
    open_card=page.locator('#dialog .dfoot a[target="_blank"]')
    expect(open_card).to_have_attribute("href",handoff)
    reachable(page,open_card,44);reachable(page,copy_button,48)
    if owner.browser.browser_type.name=="chromium":
        owner.grant_permissions(["clipboard-read","clipboard-write"],origin=origin)
    copied="链接已复制。" if language=="zh-CN" else "Link copied."
    selected="链接已选中，请使用系统复制操作。" if language=="zh-CN" else "The link is selected. Use your device's copy action."
    press(page,copy_button,48)
    feedback=page.locator("#copy-result")
    expect(feedback).to_have_text(re.compile("^(?:"+re.escape(copied)+"|"+re.escape(selected)+")$"))
    if feedback.inner_text()==selected:
        selection=page.locator("#share-value").evaluate("e=>[e===document.activeElement,e.selectionStart,e.selectionEnd,e.value]")
        assert selection==[True,0,len(handoff),handoff],selection
    else:
        actual=page.evaluate("""async()=>{
          try{return await Promise.race([navigator.clipboard.readText(),new Promise(resolve=>setTimeout(()=>resolve(null),2000))]);}
          catch{return null;}
        }""")
        if actual is None:
            # Some browsers allow a user-triggered copy but not direct script
            # reads. Paste into a temporary field to inspect the actual clipboard.
            page.evaluate("""()=>{const e=document.createElement('textarea');e.id='clipboard-verification';
              document.querySelector('#dialog .dbody').append(e);e.focus();}""")
            try:
                page.keyboard.press("Control+V")
                expect(page.locator("#clipboard-verification")).to_have_value(handoff)
            finally:page.locator("#clipboard-verification").evaluate("e=>e.remove()")
        else:assert actual==handoff,("clipboard link",actual)
    with page.expect_popup() as opened:
        press(page,open_card,44)
    card=opened.value
    try:
        expect(card.locator("#pass-card")).to_have_attribute("data-state","valid")
        assert urlsplit(card.url).path==urlsplit(handoff).path
        expect(card.locator("#name")).to_have_text(values["name"])
        expect(card.locator("#specs")).to_contain_text(values["brand"])
        expect(card.locator("#specs")).to_contain_text(values["model"])
        assert "PRIVATE-" not in card.locator("#pass-card").inner_text()
    finally:card.close()
    press(page,page.locator('#dialog .dhead [data-act="close"]'),44)
    expect(page.locator("#dialog")).to_be_hidden()
    visitor=recipient.new_page();errors=[];visitor.on("pageerror",lambda e:errors.append(str(e)))
    try:
        before_receive=call(recipient,origin,"GET","/api/items")["items"]
        visitor.goto(handoff+"?lang="+language)
        expect(visitor.locator("#pass-card")).to_have_attribute("data-state","valid")
        expect(visitor.locator("#nav-account")).to_have_attribute("href","/app")
        set_text_scale(visitor,scale)
        expect(visitor.locator("#name")).to_have_text(values["name"])
        expect(visitor.locator("#specs")).to_contain_text(values["brand"])
        expect(visitor.locator("#specs")).to_contain_text(values["model"])
        expect(visitor.locator("#item-dates time[datetime='2026-03-04']")).to_be_visible()
        assert "PRIVATE-" not in visitor.locator("#pass-card").inner_text()
        geometry(visitor,"#name,.field-specs dt,.field-specs dd,.field-calendar dt,.field-calendar dd,#receive-title,#receive-note,#save,#print")
        reachable(visitor,visitor.locator("#save"));reachable(visitor,visitor.locator("#print"),44)
        # The recipient can leave a valid card without saving it. The owner
        # selected fields above; the public snapshot is deliberately fixed.
        press(visitor,visitor.locator("#nav-account"),44)
        visitor.wait_for_function("location.pathname==='/app'")
        expect(visitor.locator("main h1")).to_be_visible()
        assert call(recipient,origin,"GET","/api/items")["items"]==before_receive
        visitor.go_back()
        expect(visitor.locator("#pass-card")).to_have_attribute("data-state","valid")
        set_text_scale(visitor,scale)
        token=urlsplit(handoff).path.split("/")[-1]
        with visitor.expect_response(lambda r:r.url==origin+"/api/public/"+token+"/save" and r.request.method=="POST") as saved:
            press(visitor,visitor.locator("#save"))
        assert saved.value.ok,saved.value.text()
        result=saved.value.json();assert result["created"] and result["item_id"]!=stored["id"]
        expect(visitor.locator("#receive")).to_have_attribute("data-save","saved")
        press(visitor,visitor.locator("#my-item"))
        expect(visitor.locator(".detail-hero h1")).to_have_text(values["name"])
        received=call(recipient,origin,"GET","/api/items/"+result["item_id"])["item"]
        for field in ("name","brand","model","purchased_on"):assert received[field]==values[field],field
        for field in ("serial","notes","merchant","price","category","warranty_until"):assert not received.get(field),field
        assert received["events"]==[] and received["attachments"]==[]
        assert not errors,errors
    finally:visitor.close()


def run_profiles(browser,origin,profiles,languages,*,verify_reopen_position=False):
    for width,height in profiles:
        for language in languages:
            settings={"viewport":{"width":width,"height":height},"has_touch":True,"is_mobile":True,
                      "locale":language,"accept_downloads":True,"reduced_motion":"reduce","timezone_id":"Asia/Shanghai"}
            with browser.new_context(**settings) as owner,browser.new_context(**settings) as recipient,browser.new_context() as peer:
                if verify_reopen_position:
                    owner.add_init_script("""document.addEventListener('DOMContentLoaded',()=>{
                      document.documentElement.style.setProperty('--font','"Liberation Sans", "Noto Sans CJK SC", sans-serif');
                    },{once:true})""")
                identity=register(owner,origin);register(recipient,origin)
                call(peer,origin,"POST","/api/auth/login",data={k:identity[k] for k in ("email","password")})
                stored=fixture(owner,origin,language);page=owner.new_page();errors=[]
                page.on("pageerror",lambda e:errors.append(str(e)))
                for index,scale in enumerate((100,200),1):
                    # Revisit the same item through actual in-app navigation.
                    # The second text size must retain the earlier packet draft.
                    if index==1:page.goto(origin+"/app?lang="+language+"#item/"+stored["id"])
                    expect(page.locator("html")).to_have_attribute("lang",language)
                    expect(page.locator(".detail-hero h1")).to_have_text(stored["values"]["name"])
                    set_text_scale(page,scale)
                    geometry(page,".detail-hero h1,.detail-hero .row-actions .btn")
                    original_viewers(page,stored,selected_before=index>1)
                    confirm_delete(page,owner,peer,origin,stored,index,language,verify_reopen_position=verify_reopen_position and index==2)
                    share_and_receive(page,owner,recipient,origin,stored,language,scale)
                    assert not errors,errors
                    print(f"PASS long viewers {width}x{height} {language} {scale}%: original and service reading, actual controls/bytes, 412 corrected deletion, selected handoff and receipt",flush=True)


def run_close_focus_regression(browser,origin):
    # Keep the original eight journeys, with a separate short landscape
    # journey covering the visible action during rapid modal-focus recovery.
    run_profiles(browser,origin,((568,320),),("en",),verify_reopen_position=True)


def run(browser,origin):
    run_profiles(browser,origin,PROFILES,("zh-CN","en"))
    run_close_focus_regression(browser,origin)


def run_device_checks(browser):
    with isolated_server() as origin:run(browser,origin)


if __name__=="__main__":
    with sync_playwright() as pw:
        engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
        executable=os.environ.get({"chromium":"CHROMIUM_EXECUTABLE","webkit":"WEBKIT_EXECUTABLE"}[engine])
        with getattr(pw,engine).launch(**({"executable_path":executable} if executable else {})) as browser:
            run_device_checks(browser)
