"""Check a live collection after another session changes the same account."""
from __future__ import annotations
from datetime import date, timedelta
from uuid import uuid4
from playwright.sync_api import expect

PDF=b"%PDF-1.4\n% purchase\n%%EOF\n"


def check(browser,origin):
    for width,height,touch in ((320,568,True),(820,1180,True),(1440,900,False)):
        ctx=browser.new_context(locale="zh-CN",viewport={'width':width,'height':height},has_touch=touch,is_mobile=touch,reduced_motion='reduce')
        try:
            page=ctx.new_page(); other=ctx.new_page()
            def post(path,data=None,multipart=None):
                res=other.request.post(origin+path,**({'multipart':multipart} if multipart is not None else {'data':data}));assert res.ok,res.text();return res.json()
            def make(name,**extra):return post('/api/items',{'name':name,'category':'实验设备',**extra})['item']
            post('/api/auth/register',{'name':'林禾','email':f'collection-sync-{uuid4().hex}@example.test','password':'A complete personal inventory across tabs!'})
            proof=make('设备 有凭证');post('/api/items/'+proof['id']+'/attachments',multipart={'file':{'name':'票据.pdf','mimeType':'application/pdf','buffer':PDF}})
            ref=make('共享 初始物品')
            for n in range(22):make(f'归集设备 {n:02}',warranty_until=(date.today()+timedelta(days=22)).isoformat())
            # WebKit's network inspector can report the old cached 200 even
            # when the page received 304. Observe the untouched, real response
            # until deliberately simulating a legacy proxy that strips its tag.
            page.add_init_script("""window.inventoryReads=[];const originalFetch=window.fetch;
                window.fetch=async function(url,opts){const r=await originalFetch.call(this,url,opts);
                if(url!=='/api/items')return r;
                window.inventoryReads.push([r.status,r.headers.get('etag'),opts.headers['If-None-Match']||null]);
                if(!window.omitInventoryTag)return r;
                const h=new Headers(r.headers);h.delete('ETag');
                return new Response(r.status===304?null:r.body,{status:r.status,headers:h});};""")
            page.goto(origin+'/app');expect(page.locator('.item-card')).to_have_count(24)
            def focus_return():
                other.bring_to_front();page.bring_to_front()
                # Headless WebKit may not synthesize window focus on bring_to_front.
                # Dispatch the actual foreground notification, never call the app's private functions.
                page.evaluate("window.dispatchEvent(new Event('focus'))")
            def count(n):expect(page.locator('#results .group-heading')).to_contain_text(f'{n} 件')
            def verify_focus():
                # The independent action summary starts only after this foreground
                # collection read has been accepted and processed by the page.
                with page.expect_request(lambda r:r.url.startswith(origin+'/api/items/next-actions?')):
                    with page.expect_response(lambda r:r.url==origin+'/api/items') as listing:
                        page.evaluate("window.dispatchEvent(new Event('focus'))")
                return listing.value
            verify_focus();status,etag,sent=page.evaluate('window.inventoryReads.at(-1)')
            assert status==304 and etag and etag==sent,(width,status,etag,sent)
            # A proxy that drops a validator must cause one complete recovery
            # read. An older deployment returning no tags remains usable.
            page.evaluate('window.omitInventoryTag=true;window.inventoryReads.length=0')
            verify_focus()
            seen=page.evaluate('window.inventoryReads')
            assert len(seen)==2 and seen[0][0]==304 and seen[0][2] and seen[1][0]==200 and seen[1][2] is None,(width,seen)
            verify_focus();latest=page.evaluate('window.inventoryReads.at(-1)')
            assert latest[0]==200 and latest[2] is None,(width,latest)
            page.evaluate('window.omitInventoryTag=false');count(24)
            # A tab normally returns without a focused control; no keyboard
            # interaction should be required for an automatic refresh.
            page.evaluate('document.activeElement?.blur()');make('无焦点新增');focus_return();count(25)
            expect(page.locator('.item-card').filter(has_text='无焦点新增')).to_have_count(1)
            page.locator('[data-filter="missing-files"]').click();count(24)
            expect(page.locator('.item-card').filter(has_text='设备 有凭证')).to_have_count(0)
            # Touch surfaces keep the existing 44px standard. The desktop
            # workbench retains its measured compact 34px pointer controls.
            geometry=page.locator('.filters').evaluate("""(group,touch)=>{
              const rect=group.getBoundingClientRect();return group.scrollWidth<=group.clientWidth+1&&
                document.documentElement.scrollWidth<=innerWidth+1&&[...group.querySelectorAll('button')].every(b=>{
                const r=b.getBoundingClientRect(),hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
                return r.width>=43.9&&r.height>=(touch?43.9:33.9)&&r.left>=rect.left&&r.right<=rect.right+1&&b.contains(hit);});}
            """,touch);assert geometry,(width,'full set of receipt filters')
            page.locator('[data-filter="all"]').click();count(25)
            # The same visible reading anchor survives a new record inserted above it.
            anchor=page.locator('.item-card').nth(12);href=anchor.get_attribute('href')
            anchor.evaluate("el=>el.scrollIntoView({block:'center',behavior:'instant'})");anchor.focus();before=anchor.bounding_box()['y']
            make('跨页新增')
            focus_return();count(26)
            retained=page.locator(f'.item-card[href="{href}"]');expect(retained).to_be_focused()
            assert abs(retained.bounding_box()['y']-before)<=3,(width,before,retained.bounding_box())
            # At the very bottom a row may be physically unable to return to
            # its old center after insertion. It must stay visible at the exact
            # nearest reachable scroll boundary, with its focus preserved.
            tail=page.locator('.item-card').nth(17);tail_href=tail.get_attribute('href')
            tail.evaluate("el=>el.scrollIntoView({block:'center',behavior:'instant'})");tail.focus();y0=tail.bounding_box()['y']
            make('跨页第二件新增');focus_return();count(27)
            tail=page.locator(f'.item-card[href="{tail_href}"]');expect(tail).to_be_focused();rect=tail.bounding_box()
            position=page.evaluate('({y:scrollY,max:document.documentElement.scrollHeight-innerHeight})')
            if abs(rect['y']-y0)>3:
                assert (position['max']-position['y']<=1 and rect['y']>y0 or position['y']<=1 and rect['y']<y0) and 0<=rect['y']<height,(width,y0,rect,position)
            # Delete and archive focused records from the second session. The
            # replacement must be an actual visible neighbour, not a heading
            # thousands of pixels above the current reading position.
            for verb,total in (('delete',26),('archive',25)):
                target=page.locator('.item-card').nth(14);href=target.get_attribute('href');iid=href.split('/')[-1]
                target.evaluate("el=>el.scrollIntoView({block:'center',behavior:'instant'})");target.focus()
                detail=other.request.get(origin+'/api/items/'+iid).json()['item']
                if verb=='delete':
                    result=other.request.delete(origin+'/api/items/'+iid,headers={'If-Match':'"'+detail['updated_at']+'"'})
                else:
                    result=other.request.post(origin+'/api/items/'+iid+'/archive',data={'archived':True,'expected_updated_at':detail['updated_at']})
                assert result.ok,result.text();focus_return();count(total)
                expect(page.locator(f'.item-card[href="{href}"]')).to_have_count(0)
                visible=page.evaluate("""()=>{const e=document.activeElement,r=e.getBoundingClientRect(),top=document.querySelector('.top').getBoundingClientRect().bottom;return e.matches('.item-card')&&r.bottom>Math.max(0,top)&&r.top<innerHeight;}""")
                assert visible,(width,verb,'keyboard focus lost from visible list')
            # Preserve query and selection/caret when a matching item appears.
            q=page.locator('#q');q.fill('共享');count(1);q.focus()
            q.evaluate("el=>el.setSelectionRange(0,1)")
            r=other.request.patch(origin+'/api/items/'+ref['id'],data={'name':'共享 已更正'});assert r.ok,r.text()
            make('共享 新增')
            focus_return();count(2)
            expect(page.locator('.item-card').filter(has_text='共享 已更正')).to_have_count(1)
            expect(q).to_be_focused();expect(q).to_have_value('共享');assert q.evaluate('el=>[el.selectionStart,el.selectionEnd]')==[0,1]
            # External changes never dismiss or rewrite an unfinished form.
            page.locator('[data-act=add]').click();name=page.locator('#modal-form [name=name]');expect(name).to_be_visible();name.fill('还没保存的物品')
            make('共享 窗口中新增');focus_return()
            expect(name).to_have_value('还没保存的物品');expect(page.locator('#dialog')).to_be_visible();count(2)
            page.locator('#dialog .dfoot [data-act=close]').click()
            expect(page.locator('[data-act=discard]')).to_be_visible();page.locator('[data-act=discard]').click()
            expect(page.locator('#dialog')).to_be_hidden();count(3)
            # Hold an older collection response, then open a real record and
            # change inventory in the other page. The old response may not
            # replace that record or overwrite the newer list after returning.
            stale=other.request.get(origin+'/api/items').json();held=[]
            page.route(origin+'/api/items',lambda route:held.append(route));focus_return()
            for _ in range(100):
                if held:break
                page.wait_for_timeout(25)
            assert held,'foreground read did not start'
            target=page.locator('.item-card').filter(has_text='共享 已更正');target.click()
            expect(page.locator('.detail-hero h1')).to_have_text('共享 已更正')
            make('共享 更新中新增');held.pop().fulfill(status=200,json=stale);page.unroute(origin+'/api/items')
            expect(page.locator('.detail-hero h1')).to_have_text('共享 已更正')
            page.locator('.record-topline .back').click();count(4)
            expect(page.locator('.item-card').filter(has_text='共享 更新中新增')).to_have_count(1)
            print(f'PASS · {width}px: missing receipts, foreground sync preserves focus, scroll, query and unfinished form; stale response ignored',flush=True)
        finally:ctx.close()

if __name__=='__main__':
    import os
    from playwright.sync_api import sync_playwright
    from browser_workspace import isolated_server
    with isolated_server() as origin,sync_playwright() as pw:
        engine=os.environ.get('FOLIORILL_BROWSER_ENGINE','chromium')
        exe=os.environ.get('CHROMIUM_EXECUTABLE' if engine=='chromium' else 'WEBKIT_EXECUTABLE')
        browser=getattr(pw,engine).launch(headless=True,**({'executable_path':exe} if exe else {}))
        try:check(browser,origin)
        finally:browser.close()
