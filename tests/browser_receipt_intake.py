"""Browser acceptance for collecting several original documents in one visit."""
from __future__ import annotations

import os
from hashlib import sha256
from pathlib import Path
from uuid import uuid4
from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server


def capture(page, name):
    root = os.environ.get("FOLIORILL_TEST_ARTIFACTS")
    if root:
        Path(root).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=Path(root) / name, animations="disabled")


def setup(context, origin):
    owner = {"name":"林禾", "email":f"ledger-{uuid4().hex[:8]}@example.test",
             "password":"Receipt-"+uuid4().hex}
    assert context.request.post(origin+"/api/auth/register",data=owner).ok
    item = context.request.post(origin+"/api/items",data={"name":"Field 35 便携相机",
              "category":"数码电子","brand":"拾光","model":"F35-S"}).json()["item"]
    return item


def files():
    receipt = (Path(__file__).resolve().parents[1]/"web/showcase/field35-receipt.png").read_bytes()
    return [{"name":"Field 35 购货发票.png","mimeType":"image/png","buffer":receipt},
            {"name":"厂商保修卡.pdf","mimeType":"application/pdf","buffer":b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"},
            {"name":"镜头维修单.pdf","mimeType":"application/pdf","buffer":b"%PDF-1.4\n% service note\n%%EOF\n"}]


def drop_one_reply(page, browser, target, nth):
    """Commit the real multipart POST but hide its acknowledgement from the form."""
    endpoint=target+"/attachments?include=relationships,actions"
    if browser.browser_type.name=="webkit":
        # WebKit automation cannot replay multipart FormData bodies via route.fetch().
        # Let the original fetch send the selected Files and wait for the actual server reply.
        page.evaluate("""([endpoint,nth])=>{
          window.receiptTestKeys=[];
          const base=window.fetch.bind(window);
          window.fetch=async (url,opts)=>{
            const response=await base(url,opts);
            if(new URL(url,location.href).href===endpoint && opts?.method==='POST'){
              window.receiptTestKeys.push(new Headers(opts.headers).get('Idempotency-Key'));
              if(window.receiptTestKeys.length===nth && response.ok){
                await response.arrayBuffer();throw new TypeError('Connection interrupted');
              }
            }
            return response;
          };
        }""",[endpoint,nth])
        return lambda:page.evaluate("window.receiptTestKeys")
    attempts=[]
    def intercept(route):
        if route.request.method!="POST":return route.continue_()
        key=route.request.headers.get("idempotency-key")
        assert key and len(key)==32
        attempts.append(key)
        if len(attempts)==nth:
            stored=route.fetch()
            assert stored.ok,(stored.status,stored.text())
            return route.abort("connectionreset")
        route.continue_()
    page.route(endpoint,intercept)
    return lambda:attempts


def run(browser, origin):
    ctx=browser.new_context(viewport={"width":1280,"height":900},locale="zh-CN",
                            timezone_id="Asia/Shanghai")
    item=setup(ctx,origin); target=origin+"/api/items/"+item["id"]; page=ctx.new_page()
    errors=[]
    page.on("pageerror",lambda error:errors.append(str(error)))
    page.goto(origin+"/app#item/"+item["id"])
    page.get_by_role("button",name="保存购买凭证").click()
    picker=page.locator('input[name=file]'); rows=page.locator('.intake-row')
    fixtures=files()
    def confirmed(n,total):
        progress=page.get_by_role("progressbar",name="本次确认入档")
        expect(progress).to_have_attribute("aria-valuemax",str(total))
        expect(progress).to_have_attribute("aria-valuenow",str(n))
        expect(page.locator('[data-intake-progress-label]')).to_have_text(f"本次确认入档 {n} / {total} 份")
        # The animated fill must settle at the acknowledged fraction; never
        # assume success from an upload that has not returned to this page.
        page.wait_for_function("""({n,total})=>{
            const fill=document.querySelector('.intake-progress-fill'),m=new DOMMatrixReadOnly(getComputedStyle(fill).transform);
            return Math.abs(m.a-n/total)<.005;
        }""",arg={"n":n,"total":total})
    assert picker.evaluate("e=>e.multiple")
    picker.set_input_files(fixtures); expect(rows).to_have_count(3)
    expect(page.locator(".intake-message")).to_contain_text("已选入 3 份");confirmed(0,3)
    assert not ctx.request.get(target).json()["item"]["attachments"]
    for w,h,device in [(1280,900,"desktop"),(834,950,"tablet"),(390,844,"phone"),(320,568,"small")]:
        page.set_viewport_size({"width":w,"height":h})
        assert page.locator('.intake-list').evaluate("""l=>l.scrollWidth<=l.clientWidth+1 &&
         [...l.querySelectorAll('.intake-remove')].every(b=>b.offsetWidth>=44 && b.offsetHeight>=44) &&
         document.documentElement.scrollWidth<=innerWidth+1"""),(w,device)
        capture(page,f"receipt-intake-{device}.png")
    page.set_viewport_size({"width":390,"height":844})
    picker.set_input_files(fixtures[:2]);expect(rows).to_have_count(3)
    expect(page.locator(".intake-message")).to_contain_text("略过 2 份相同文件")
    page.get_by_role("button",name="移除所选文件：镜头维修单.pdf").click()
    expect(rows).to_have_count(2)
    # File picker cancellation and reopening the picker do not clear the batch.
    picker.set_input_files([]);expect(rows).to_have_count(2)
    bad={"name":"桌面便签.txt","mimeType":"text/plain","buffer":b"example"}
    picker.set_input_files([bad]);expect(page.locator('.intake-message')).to_contain_text("不支持这种格式")
    picker.set_input_files(fixtures[2]);expect(rows).to_have_count(3)
    attempts=drop_one_reply(page,browser,target,2)
    page.locator('#modal-form button[type=submit]').click()
    expect(page.locator(".intake-message")).to_contain_text("请核对")
    expect(rows.nth(0)).to_have_attribute("data-state","saved")
    expect(rows.nth(1)).to_have_attribute("data-state","error")
    expect(rows.nth(2)).to_have_attribute("data-state","queued")
    confirmed(1,3)
    assert len(ctx.request.get(target).json()["item"]["attachments"])==2
    capture(page,"receipt-intake-retry.png")
    picker.set_input_files(fixtures);expect(rows).to_have_count(3)
    expect(page.locator(".intake-message")).to_contain_text("略过 3 份相同文件")
    page.get_by_role("button",name="保存 2 份文件").click()
    expect(page.locator('#dialog')).not_to_be_visible()
    expect(page.locator("#files .file-row")).to_have_count(3)
    attempts=attempts()
    assert len(attempts)==4 and attempts[1]==attempts[2] and len(set(attempts))==3,attempts
    actual=ctx.request.get(target).json()["item"]["attachments"]
    assert len(actual)==3
    for chosen in fixtures:
        saved=next(a for a in actual if a["name"]==chosen["name"])
        raw=ctx.request.get(target+"/attachments/"+saved["id"]).body()
        assert sha256(raw).digest()==sha256(chosen["buffer"]).digest()
    expect(page.locator('.receipt-intake .intake-file')).to_have_count(0)
    # The same display name, MIME type and byte count need not mean the same document.
    page.get_by_role("button", name="添加文件").click()
    one={"name":"补充件.pdf","mimeType":"application/pdf","buffer":b"%PDF-1.4\n% A\n%%EOF\n"}
    two=dict(one,buffer=one["buffer"].replace(b"% A",b"% B"))
    picker.set_input_files([one,two]);expect(rows).to_have_count(2)
    page.keyboard.press("Escape");expect(page.locator('#discard-panel')).to_be_visible()
    page.get_by_role("button",name="放弃修改").click();expect(page.locator('#dialog')).not_to_be_visible()
    assert len(ctx.request.get(target).json()["item"]["attachments"])==3
    # Closing and returning does not retain private local file names.
    page.get_by_role("button",name="添加文件").click()
    expect(rows).to_have_count(0)
    picker.set_input_files([{"name":"尚未提交的凭证.pdf","mimeType":"application/pdf","buffer":one["buffer"]}])
    expect(rows).to_have_count(1)
    # A native reload prompt appears only after a trusted click and unsaved work.
    page.locator(".intake-intro").click()
    with page.expect_event("dialog") as reload_warning:
        page.evaluate("setTimeout(()=>location.reload(),0)")
    assert reload_warning.value.type=="beforeunload"
    reload_warning.value.dismiss()
    expect(rows).to_have_count(1)
    with page.expect_event("dialog") as leave:
        page.evaluate("setTimeout(()=>location.reload(),0)")
    with page.expect_navigation(wait_until="domcontentloaded"):
        leave.value.accept()
    expect(page.locator("#files .file-row")).to_have_count(3)
    assert "尚未提交的凭证" not in page.locator("body").inner_text()
    # A rejected original leaves its valid neighbours intact and names the row to replace.
    page.get_by_role("button",name="添加文件").click()
    raw={"name":"无效凭证.pdf","mimeType":"application/pdf","buffer":b"not a pdf"}
    neighbors=[dict(one,name="保养单.pdf"),raw,dict(two,name="寄修回执.pdf")]
    picker.set_input_files(neighbors)
    page.get_by_role("button",name="保存 3 份文件").click()
    expect(rows.nth(1)).to_have_attribute("data-state","error")
    expect(rows.nth(2)).to_have_attribute("data-state","saved")
    confirmed(2,3)
    expect(page.locator("#files .file-row")).to_have_count(5)
    page.get_by_role("button",name="移除所选文件：无效凭证.pdf").click()
    page.keyboard.press("Escape");expect(page.locator('#dialog')).not_to_be_visible()
    # The quota includes files already in the item and will not silently select excess files.
    page.get_by_role("button",name="添加文件").click()
    picker.set_input_files([dict(one,name=f"原件-{index}.pdf") for index in range(9)])
    expect(rows).to_have_count(7)
    expect(page.locator('.intake-message')).to_contain_text("2 份超出档案容量")
    page.get_by_role("button",name="保存 7 份文件").click()
    expect(page.locator('#dialog')).not_to_be_visible()
    expect(page.locator("#files .file-row")).to_have_count(12)
    page.get_by_role("button",name="添加文件").click()
    expect(picker).to_be_disabled()
    expect(page.get_by_role("button",name="档案已存满")).to_be_disabled()
    page.keyboard.press("Escape")
    # Pause after the current real POST: an already committed original is never rolled back.
    pauseitem=ctx.request.post(origin+'/api/items',data={'name':'便携镜头盒'}).json()['item']
    pause_url=origin+"/api/items/"+pauseitem['id']
    page.goto(origin+"/app#item/"+pauseitem['id'])
    page.get_by_role("button",name="保存购买凭证").click()
    picker.set_input_files(fixtures)
    page.evaluate("""endpoint=>{
      const base=window.fetch.bind(window);let first=true;
      window.fetch=async(url,opts)=>{
        const res=await base(url,opts);
        if(first && new URL(url,location.href).href===endpoint && opts?.method==='POST'){
          first=false;await new Promise(resolve=>{window.finishFirstOriginal=resolve;document.documentElement.dataset.originalReceived="true";});
        }
        return res;
      };
    }""",pause_url+"/attachments?include=relationships,actions")
    page.get_by_role("button",name="保存 3 份文件").click()
    expect(page.locator("html")).to_have_attribute("data-original-received","true");confirmed(0,3)
    expect(page.get_by_role("button",name="正在保存 1 / 3")).to_be_disabled()
    page.get_by_role("button",name="暂停后续").click()
    page.evaluate("finishFirstOriginal()")
    expect(page.locator(".intake-message")).to_contain_text("已暂停")
    assert len(ctx.request.get(pause_url).json()['item']['attachments'])==1
    expect(rows.nth(0)).to_have_attribute("data-state","saved")
    expect(rows.nth(1)).to_have_attribute("data-state","queued")
    confirmed(1,3)
    capture(page,"receipt-intake-paused.png")
    page.get_by_role("button",name="继续保存 2 份文件").click()
    expect(page.locator("#files .file-row")).to_have_count(3)
    # Newly staged local names are discarded when another tab switches the account.
    second=ctx.request.post(origin+'/api/items',data={'name':'胶片收纳盒'}).json()['item']
    page.goto(origin+"/app#item/"+second['id'])
    page.get_by_role("button",name="保存购买凭证").click()
    removed=dict(one,name="核对后移除.pdf")
    picker.set_input_files(removed)
    other=origin+"/api/items/"+second['id']
    observed=drop_one_reply(page,browser,other,1)
    page.get_by_role("button",name="保存 1 份文件").click()
    expect(rows.first).to_have_attribute("data-state","error")
    saved=ctx.request.get(other).json()["item"]["attachments"][0]
    assert ctx.request.delete(other+"/attachments/"+saved['id']).ok
    page.get_by_role("button",name="保存 1 份文件").click()
    expect(rows.first).to_have_attribute("data-state","gone")
    assert not ctx.request.get(other).json()["item"]["attachments"] and observed()[0]==observed()[1]
    picker.set_input_files(removed)
    expect(rows).to_have_count(1)
    expect(rows.first).to_have_attribute("data-state","queued")
    page.get_by_role("button",name="保存 1 份文件").click()
    expect(page.locator("#files .file-row")).to_have_count(1)
    assert observed()[2]!=observed()[1]
    page.get_by_role("button",name="添加文件").click()
    picker.set_input_files(dict(one,name="抽屉中的私人凭证.pdf"))
    expect(rows).to_have_count(1)
    assert ctx.request.post(origin+"/api/auth/logout", data={}).ok
    setup(ctx,origin)
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.locator('#main')).to_contain_text("请重新打开物品库")
    assert "抽屉中的私人凭证" not in page.locator("body").text_content()
    # Item editor and intake share the same guard: changes matter, a reverted edit does not.
    page.goto(origin+"/app")
    page.get_by_role("button",name="添加物品").click()
    name=page.locator('#modal-form input[name="name"]')
    name.click();name.fill("旅行相机")
    with page.expect_event("dialog") as edit_warning:
        page.evaluate("setTimeout(()=>location.reload(),0)")
    assert edit_warning.value.type=="beforeunload"
    edit_warning.value.dismiss()
    expect(name).to_have_value("旅行相机")
    name.fill("")
    unexpected=[]
    def accept_any(dialog):
        unexpected.append(dialog.type);dialog.accept()
    page.on("dialog",accept_any)
    page.reload()
    expect(page.get_by_role("heading",name="我的物品")).to_be_visible()
    assert not unexpected,unexpected
    page.remove_listener("dialog",accept_any)
    # User-initiated Back and Forward can be intra-document; both must preserve the actual history stack.
    record=ctx.request.post(origin+"/api/items",data={"name":"随身录音笔","brand":"原有品牌"}).json()["item"]
    page.goto(origin+"/app")
    page.locator('.item-card').filter(has_text="随身录音笔").click()
    detail_url=page.url
    history_count=page.evaluate("history.length")
    page.get_by_role("button",name="编辑物品").click()
    brand=page.locator('#modal-form input[name="brand"]')
    brand.fill("保留的品牌")
    page.go_back(wait_until="commit")
    expect(page.get_by_role("button",name="放弃并离开")).to_be_visible()
    assert page.url==detail_url
    page.get_by_role("button",name="继续填写").click()
    expect(brand).to_have_value("保留的品牌")
    page.go_back(wait_until="commit")
    page.get_by_role("button",name="放弃并离开").click()
    expect(page.get_by_role("heading",name="我的物品")).to_be_visible()
    assert page.evaluate("history.length")==history_count
    assert ctx.request.get(origin+"/api/items/"+record['id']).json()['item']['brand']=="原有品牌"
    # Forward from a not-yet-created item does not discard the form either.
    page.get_by_role("button",name="添加物品").click()
    page.locator('[name=name]').fill("未保存的新物品")
    page.go_forward(wait_until="commit")
    expect(page.get_by_role("button",name="放弃并离开")).to_be_visible()
    page.get_by_role("button",name="继续填写").click()
    expect(page.locator('[name=name]')).to_have_value("未保存的新物品")
    page.go_forward(wait_until="commit")
    page.get_by_role("button",name="放弃并离开").click()
    expect(page.get_by_role("heading",name="随身录音笔")).to_be_visible()
    assert page.url==detail_url and page.evaluate("history.length")==history_count
    # A staged file survives a cancelled Back without sending bytes to the server.
    page.get_by_role("button",name="保存购买凭证").click()
    picker.set_input_files(one)
    page.go_back(wait_until="commit")
    page.get_by_role("button",name="继续填写").click()
    expect(rows).to_have_count(1)
    assert ctx.request.get(origin+"/api/items/"+record['id']).json()['item']['attachments']==[]
    page.go_back(wait_until="commit")
    page.get_by_role("button",name="放弃并离开").click()
    expect(page.get_by_role("heading",name="我的物品")).to_be_visible()
    assert not errors, errors
    ctx.close()
    print("PASS · 三端批量原件、不重复写入、暂停及续传、删除终止、容量、刷新/返回/前进保护、换账号清理")


def queued_namesake_match(browser, origin):
    """Check a known original by content without uploading or discarding its neighbors."""
    from browser_locale_service import set_text_scale
    from browser_long_viewers import reachable
    from browser_relationships import pdf
    for width, height, scale, lang in ((320,568,200,'en'),(390,844,100,'zh-CN'),(820,1180,100,'en'),(1440,940,100,'zh-CN')):
        touch=width<1000
        with browser.new_context(viewport={"width":width,"height":height},has_touch=touch,is_mobile=touch,
                                 locale='en-US' if lang=='en' else 'zh-CN',
                                 reduced_motion='reduce' if scale==200 else 'no-preference') as ctx:
            item=setup(ctx,origin); target=origin+'/api/items/'+item['id']
            page=ctx.new_page();writes=[];errors=[]
            page.on('request',lambda r:writes.append(r.url) if r.method=='POST' and '/attachments' in r.url else None)
            page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(origin+'/app?lang='+lang+'#item/'+item['id'])
            set_text_scale(page,scale)
            if scale==200:
                page.evaluate("document.documentElement.style.setProperty('--font','DejaVu Sans, Noto Sans CJK SC, sans-serif')")
            page.locator('[data-act=upload]:visible').first.click()
            inputs=page.locator('input[name=file]');rows=page.locator('.intake-row')
            match=page.locator('.intake-match-pick');feedback=page.locator('.intake-match-feedback')
            a,b,other=(dict(name='Service invoice.pdf',mimeType='application/pdf',buffer=pdf(mark)) for mark in 'ABC')
            extra=dict(a,name='Other document.pdf',buffer=pdf('D'))
            inputs.set_input_files([a]);expect(rows).to_have_count(1);expect(match).not_to_be_visible()
            inputs.set_input_files([b,extra,a]);expect(rows).to_have_count(3);expect(match).to_be_enabled()
            labels=rows.locator('button.intake-remove').evaluate_all('bs=>bs.map(b=>b.getAttribute("aria-label"))')
            assert '#1' in labels[0] and '#2' in labels[1] and len(set(labels))==3 and '#' not in labels[2],labels
            if scale==200:
                sizes=rows.first.locator('strong').evaluate("""el=>{const range=document.createRange();range.selectNodeContents(el);
                    return [el.getBoundingClientRect().width,range.getClientRects().length];}""")
                assert sizes[0]>=195 and sizes[1]<=2,sizes
            assert rows.evaluate_all("""rs=>rs.every(r=>r.scrollWidth<=r.clientWidth+1) && document.documentElement.scrollWidth<=innerWidth+1""")
            def choose(data):
                hit=reachable(page,match,44)
                with page.expect_file_chooser() as chooser:
                    if touch:page.touchscreen.tap(hit['x'],hit['y'])
                    else:match.focus();page.keyboard.press('Enter')
                chooser.value.set_files(data)
            choose([])
            expect(rows).to_have_count(3);expect(page.locator('.intake-row.is-matched')).to_have_count(0)
            choose(other);expect(feedback).to_contain_text('No exact match' if lang=='en' else '没有内容一致')
            expect(page.locator('.intake-row.is-matched')).to_have_count(0)
            # A failed local disk read cannot select a guessed row or mark it stored.
            page.evaluate("""()=>{window.originalBlobRead=Blob.prototype.arrayBuffer;Blob.prototype.arrayBuffer=async function(){throw Error('Unreadable file')};}""")
            choose(b);expect(feedback).to_contain_text('Could not read' if lang=='en' else '无法读取')
            page.evaluate('()=>{Blob.prototype.arrayBuffer=window.originalBlobRead;delete window.originalBlobRead}')
            expect(page.locator('.intake-row.is-matched')).to_have_count(0)
            def columns():
                return rows.nth(1).evaluate("""r=>['strong','.intake-remove'].map(sel=>{
                    const b=r.querySelector(sel).getBoundingClientRect();return [b.left,b.width];})""")
            before=columns()
            choose(b);expect(feedback).to_contain_text('#2')
            assert columns()==before,(before,columns())
            expect(rows.nth(1)).to_be_focused()
            expect(rows.nth(1).locator('.intake-file-match')).to_be_visible()
            expect(rows.nth(1)).to_have_attribute('data-state','queued')
            expect(page.get_by_role('progressbar')).to_have_attribute('aria-valuenow','0')
            if scale==200:assert rows.nth(1).evaluate('r=>r.getAnimations().length===0')
            capture(page,f'local-original-match-{width}-{scale}-{lang}.png')
            assert writes==[] and ctx.request.get(target).json()['item']['attachments']==[]
            # Remove exactly the other original, retaining both the identified file and the unrelated one.
            remove=page.get_by_role('button',name=labels[0],exact=True);hit=reachable(page,remove,44)
            if touch:page.touchscreen.tap(hit['x'],hit['y'])
            else:remove.focus();page.keyboard.press('Space')
            expect(rows).to_have_count(2);expect(match).not_to_be_visible()
            expect(rows.first.locator('.intake-remove')).to_have_attribute('aria-label',labels[1])
            page.locator('#modal-form button[type=submit]').click();expect(page.locator('#dialog')).not_to_be_visible()
            record=ctx.request.get(target).json()['item']['attachments'];assert len(record)==len(writes)==2
            saved={f['name']:ctx.request.get(target+'/attachments/'+f['id']).body() for f in record}
            assert saved=={b['name']:b['buffer'],extra['name']:extra['buffer']} and not errors,(saved.keys(),errors)
            if width==390:
                # Leaving during a slow local read must not expose a match in the next form.
                page.locator('[data-act=upload]:visible').first.click()
                # Equal-size PDFs with matching first and last slices still
                # differ in their middle; a sample is never considered proof.
                left=dict(a,buffer=a['buffer'][:-6]+b'%'+b'X'*(512*1024)+b'A'+b'X'*(512*1024)+b'\n%%EOF\n')
                right=dict(b,buffer=left['buffer'].replace(b'XAX',b'XBX',1))
                assert left['buffer']!=right['buffer'] and len(left['buffer'])==len(right['buffer'])
                inputs.set_input_files([left,right,left]);expect(rows).to_have_count(2);expect(match).to_be_enabled()
                choose(right);expect(feedback).to_contain_text('#2');expect(rows.nth(1)).to_be_focused()
                page.evaluate("""()=>{const read=Blob.prototype.arrayBuffer;window.waitingReads=[];
                    Blob.prototype.arrayBuffer=function(){const data=this;return new Promise(resolve=>window.waitingReads.push(()=>resolve(read.call(data))))};
                    window.releaseLocalRead=()=>{Blob.prototype.arrayBuffer=read;for(const resolve of window.waitingReads)resolve();};}""")
                choose(right);page.wait_for_function('window.waitingReads.length>0')
                page.keyboard.press('Escape');page.locator('#discard-panel [data-act=discard]').click()
                expect(page.locator('#dialog')).not_to_be_visible()
                page.locator('[data-act=upload]:visible').first.click()
                page.evaluate('window.releaseLocalRead()')
                expect(rows).to_have_count(0);expect(match).not_to_be_visible()
                expect(page.locator('.intake-match-feedback')).to_have_text('')
                expect(page.get_by_role('progressbar')).not_to_be_visible()
                assert len(writes)==2 and not errors
            print(f'PASS · exact local selection, saved original bytes, {width}px/{scale}%/{lang}',flush=True)


def queued_namesake_projection(browser, origin):
    """Ordinary upload names can become equal even when local path names differ."""
    from browser_locale_service import set_text_scale
    from browser_locale_workspace import select_preference
    from browser_long_viewers import reachable
    from browser_relationships import pdf
    from tempfile import TemporaryDirectory
    samples=(
        ('Café service.pdf','Cafe\u0301 service.pdf','Café service.pdf'),
        ('Service.pdf','Service.pdf ','Service.pdf'),
        ('Repair.PDF','Repair.pdf','Repair.pdf'),
        ('a?b.pdf','a_b.pdf','a_b.pdf'),
        ('a"b.pdf','a%22b.pdf','a%22b.pdf'),
        ('a\nb.pdf','a%0Ab.pdf','a%0Ab.pdf'),
        ('CON.pdf','_CON.pdf','_CON.pdf'),
        ('保'*66+'A.pdf','保'*66+'B.pdf','保'*65+'.pdf'),
    )
    with browser.new_context(viewport={"width":390,"height":844},has_touch=True,is_mobile=True,locale='zh-CN',reduced_motion='reduce') as ctx, TemporaryDirectory() as files_root:
        item=setup(ctx,origin)
        page=ctx.new_page();writes=[];errors=[]
        page.on('request',lambda r:writes.append(r.url) if r.method=='POST' and '/attachments' in r.url else None)
        page.on('pageerror',lambda e:errors.append(str(e)))
        for idx,(first,second,saved) in enumerate(samples):
            if idx:
                item=ctx.request.post(origin+'/api/items',data={'name':f'Family camera {idx}','category':'数码电子'}).json()['item']
            target=origin+'/api/items/'+item['id'];n=len(writes)
            lang='en' if idx%2==0 else 'zh-CN'
            page.goto(origin+'/app?lang='+lang+'#item/'+item['id'])
            if page.locator('html').get_attribute('lang')!=lang:
                select_preference(page,'data-locale-select',lang)
                expect(page.locator('html')).to_have_attribute('lang',lang)
            set_text_scale(page,200 if idx==len(samples)-1 else 100)
            page.locator('[data-act=upload]:visible').first.tap()
            rows=page.locator('.intake-row');picker=page.locator('input[name=file]')
            a=dict(name=first,buffer=pdf('A'),mimeType='application/pdf')
            # A valid PDF selected under a filename with a trailing space may
            # have no browser-supplied MIME information. Name recognition
            # should not discard that original before checking its contents.
            b=dict(name=second,buffer=pdf('B'),mimeType='' if idx==1 else 'application/pdf')
            if idx==1:
                page.evaluate("""()=>document.querySelector('input[name=file]').addEventListener('change',e=>window.selectedType=e.target.files[1]?.type,true)""")
            if idx==1:
                # Use actual file paths: payload-based selection helpers
                # otherwise fill an empty MIME type with octet-stream.
                if os.name!='nt':
                    local_paths=[Path(files_root)/f['name'] for f in (a,b)]
                    for path,fixture in zip(local_paths,(a,b)):path.write_bytes(fixture['buffer'])
                    picker.set_input_files(local_paths)
                else:
                    # Win32 cannot create a distinct ordinary path ending in
                    # a space. File objects can still arrive by drag/drop.
                    page.locator('input[name=file]').evaluate("""(input,files)=>{
                      const transfer=new DataTransfer();
                      for(const f of files)transfer.items.add(new File([new Uint8Array(f.bytes)],f.name,{type:f.type}));
                      input.files=transfer.files;input.dispatchEvent(new Event('change',{bubbles:true}));}
                    """,[{'name':f['name'],'bytes':list(f['buffer']),'type':f['mimeType']} for f in (a,b)])
                assert page.evaluate('window.selectedType')==''
            else:picker.set_input_files([a,b])
            expect(rows).to_have_count(2)
            match=page.locator('.intake-match-pick')
            expect(match).to_be_enabled()
            labels=rows.locator('.intake-remove').evaluate_all('bs=>bs.map(b=>b.getAttribute("aria-label"))')
            assert '#1' in labels[0] and '#2' in labels[1] and labels[0]!=labels[1]
            assert rows.evaluate_all('rs=>rs.every(r=>r.scrollWidth<=r.clientWidth+1)')
            def choose(fi):
                hit=reachable(page,match,44)
                with page.expect_file_chooser() as cf:page.touchscreen.tap(hit['x'],hit['y'])
                cf.value.set_files(fi)
            choose(dict(b,name=saved,buffer=pdf('C')))
            expect(page.locator('.intake-row.is-matched')).to_have_count(0)
            expect(page.locator('.intake-match-feedback')).to_contain_text('No exact match' if lang=='en' else '没有内容一致')
            choose(dict(b,name=saved));expect(rows.nth(1)).to_be_focused()
            expect(page.locator('.intake-match-feedback')).to_contain_text('#2')
            assert not ctx.request.get(target).json()['item']['attachments'] and len(writes)==n
            hit=reachable(page,rows.nth(0).locator('.intake-remove'),44);page.touchscreen.tap(hit['x'],hit['y'])
            expect(rows).to_have_count(1);expect(rows.first.locator('.intake-remove')).to_have_attribute('aria-label',labels[1])
            page.locator('#modal-form button[type=submit]').tap();expect(page.locator('#dialog')).not_to_be_visible()
            docs=ctx.request.get(target).json()['item']['attachments']
            assert len(docs)==1 and docs[0]['name']==saved and len(writes)==n+1,(first,second,docs)
            assert ctx.request.get(target+'/attachments/'+docs[0]['id']).body()==b['buffer']
        # An unchanged, exact-name re-selection is still deduplicated. Two
        # different local names are never collapsed merely by normalized name
        # or byte equivalence. A probe matching both marks both, not one.
        target=origin+'/api/items/'+item['id'];n=len(writes)
        page.goto(origin+'/app?lang=en#item/'+item['id'])
        if page.locator('html').get_attribute('lang')!='en':
            select_preference(page,'data-locale-select','en')
            expect(page.locator('html')).to_have_attribute('lang','en')
        set_text_scale(page,100)
        page.locator('[data-act=upload]:visible').first.tap()
        a=dict(name='Receipt.PDF',mimeType='application/pdf',buffer=pdf('Z'))
        b=dict(a,name='Receipt.pdf')
        picker.set_input_files([a,b,a]);expect(rows).to_have_count(2)
        choose(b)
        expect(page.locator('.intake-row.is-matched')).to_have_count(2)
        expect(page.locator('.intake-match-feedback')).to_have_text('Matches all of these selections: #1, #2.')
        assert len(writes)==n
        page.locator('#modal-form button[type=submit]').tap();expect(page.locator('#dialog')).not_to_be_visible()
        docs=ctx.request.get(target).json()['item']['attachments']
        same=[f for f in docs if f['name']=='Receipt.pdf']
        assert len(same)==2 and len({f['id'] for f in same})==2 and len(writes)==n+2
        assert all(ctx.request.get(target+'/attachments/'+f['id']).body()==a['buffer'] for f in same)
        assert not errors,errors
        print('PASS · canonical, multipart-escaped, truncated, no-MIME and multiple exact original matches',flush=True)


if __name__=="__main__":
    with isolated_server() as origin,sync_playwright() as pw:
        kind=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
        kwargs={"headless":True}
        if kind=="chromium":
            if os.environ.get("CHROMIUM_EXECUTABLE"):kwargs["executable_path"]=os.environ["CHROMIUM_EXECUTABLE"]
            kwargs["args"]=["--no-sandbox"]
        b=getattr(pw,kind).launch(**kwargs)
        try:run(b,origin);queued_namesake_match(b,origin);queued_namesake_projection(b,origin)
        finally:b.close()
