"""The collection stays usable when an optional service editor is unavailable."""
import os
import re
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from browser_workspace import isolated_server


def wait_until(page, predicate, message):
    deadline = monotonic() + 8
    while not predicate() and monotonic() < deadline:
        page.wait_for_timeout(20)
    assert predicate(), message


def check(browser, origin, width):
    with browser.new_context(viewport={"width": width, "height": 920}, locale="en-US") as ctx:
        def post(path, data):
            result = ctx.request.post(origin + path, data=data)
            assert result.ok, (path, result.status)
            return result.json()

        post("/api/auth/register", {"email": uuid4().hex + "@example.test",
             "name": "Owner", "password": "Example-" + uuid4().hex})
        item = post("/api/items", {"name": "Field 35", "category": "Camera"})["item"]
        page = ctx.new_page()
        errors, requests, failures = [], [], []
        page.on("requestfailed", lambda req: failures.append(req.url) if "/assets/case-sheet." in req.url else None)
        page.on("pageerror", lambda error: errors.append(str(error)))
        pattern = "**/assets/case-sheet.*"
        def failed(route):
            requests.append(route.request.url)
            route.abort()

        page.route(pattern, failed)
        page.goto(origin + "/app")
        expect(page.locator('[data-act="add"]').first).to_be_visible()
        page.locator('a[href="#item/' + item["id"] + '"]').first.click()
        entry = page.locator('a[href="#case/' + item["id"] + '"]').first
        expect(entry).to_be_visible()
        assert not requests, "The collection and detail should not fetch the optional editor"
        entry.click()
        retry = page.locator('[data-act="retry"]')
        expect(retry).to_be_visible()
        expect(page.locator("#case-editor")).to_have_count(0)
        # Both initial requests must finish before retrying a failed module/style.
        wait_until(page, lambda: len(failures) == 2, "Expected both editor requests to fail")
        before = list(requests)
        assert sorted(urlsplit(u).path.rsplit(".", 1)[-1] for u in before) == ["css", "js"]
        page.unroute(pattern, failed)
        requests.clear()
        def observe(route):
            requests.append(route.request.url)
            route.continue_()
        page.route(pattern, observe)
        retry.click()
        expect(page.locator("#case-editor")).to_be_visible()
        assert page.locator(".case-work").evaluate("el => getComputedStyle(el).getPropertyValue('--case-ink').trim()") == "#163e34"
        assert sorted(urlsplit(u).path.rsplit(".", 1)[-1] for u in requests) == ["css", "js"]
        request_count = len(requests)
        page.locator("#case-description").fill("Carry the original only")
        # A failed optional editor does not invalidate the in-memory list.
        # Pause the network response on return: the collection must be live
        # before revalidation completes, and the draft must survive leaving.
        held_inventory,held_summary = [],[]
        summary_pattern="**/api/items/next-actions?*"
        inventory_pattern = "**/api/items"
        def pause_inventory(route):
            held_inventory.append(route)
        page.route(inventory_pattern, pause_inventory)
        def pause_summary(route):
            held_summary.append(route)
        page.route(summary_pattern,pause_summary)
        page.evaluate("location.hash='items'")
        wait_until(page,lambda:bool(held_summary),"Expected a current owner-guarded summary")
        try:
            expect(page.locator("#main .loading-state[role=status]")).to_have_text("Opening item records…")
            expect(page.locator("#case-editor,#case-description")).to_have_count(0)
            assert "Carry the original only" not in page.locator("#main").inner_text()
        finally:
            if held_summary:held_summary[0].continue_()
            page.unroute(summary_pattern,pause_summary)
        wait_until(page, lambda: bool(held_inventory), "Expected collection revalidation")
        try:
            expect(page.locator('[data-act="add"]').first).to_be_visible()
            expect(page.locator("#case-editor")).to_have_count(0)
            expect(page.locator('a[href="#item/' + item["id"] + '"]').first).to_be_visible()
        finally:
            if held_inventory:
                held_inventory[0].continue_()
            page.unroute(inventory_pattern, pause_inventory)
        page.evaluate("id=>location.hash='case/'+id", item["id"])
        expect(page.locator("#case-description")).to_have_value("Carry the original only")
        assert len(requests) == request_count, "Reopening the editor must reuse loaded assets"
        page.unroute(pattern, observe)

        # A late optional stylesheet must not replace a newer route or focus.
        hold = []
        page.route("**/assets/case-sheet.css", lambda route: hold.append(route))
        page.reload(wait_until="domcontentloaded")
        wait_until(page, lambda: bool(hold), "Expected the direct visit to request its stylesheet")
        assert not page.locator("#case-editor").count()
        page.evaluate("location.hash='items'")
        expect(page.locator('[data-act="add"]').first).to_be_visible()
        inventory_control = page.locator('[data-act="add"]').first
        inventory_control.focus()
        with page.expect_event("requestfinished", predicate=lambda request: request.url.endswith("/assets/case-sheet.css")):
            hold[0].continue_()
        wait_until(page, lambda: page.evaluate("""!!document.querySelector('link[href$="/case-sheet.css"]')?.sheet"""),
                   "The late stylesheet did not finish loading")
        page.evaluate("()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
        expect(page.locator('[data-act="add"]').first).to_be_visible()
        assert not page.locator("#case-editor").count()
        expect(inventory_control).to_be_focused()
        if width == 1440:
            # Leaving the account in another tab must also retire an in-flight private sheet.
            hold.clear()
            page.evaluate("id=>location.hash='case/'+id", item["id"])
            page.reload(wait_until="domcontentloaded")
            wait_until(page, lambda: bool(hold), "Expected the second direct visit to request styles")
            account = ctx.new_page()
            account.goto(origin + "/account")
            account.locator("#logout").click()
            expect(page.locator('#main a[href="/app"]')).to_be_visible()
            assert ctx.request.get(origin + "/api/auth/me").status == 401
            with page.expect_event("requestfinished", predicate=lambda request: request.url.endswith("/assets/case-sheet.css")):
                hold[0].continue_()
            page.evaluate("()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
            expect(page.locator('#main a[href="/app"]')).to_be_visible()
            assert not page.locator("#case-editor").count()
            assert item["name"] not in page.locator("#main").inner_text()
            assert item["name"] not in page.title()
        assert not errors, errors
        print(f"PASS · {width}px · independent collection, failed editor retry, real styles, neutral state during held owner check, cached list ahead of held inventory, retained draft and late navigation")


def check_retry_session(browser, pw, origin, transition, entry="retry"):
    """Silent cookie replacement/revocation must not re-display the prior list."""
    lang="zh-CN" if transition=="legacy-switch" else "en-US"
    loading="正在打开物品档案…" if lang=="zh-CN" else "Opening item records…"
    with browser.new_context(viewport={"width": 1440, "height": 920}, locale=lang) as ctx:
        def register(client, label):
            result=client.post(origin+"/api/auth/register",data={
                "name":label,"email":uuid4().hex+"@example.test","password":"Example-"+uuid4().hex})
            assert result.status==201,result.text()
            return result.json()["user"]["id"]
        def add(client, label):
            result=client.post(origin+"/api/items",data={"name":label})
            assert result.status==201,result.text()
            return result.json()["item"]["id"]
        previous=register(ctx.request,"Previous account")
        item=add(ctx.request,"Previous private collection marker")
        page=ctx.new_page();errors=[];failures=[]
        page.on("pageerror",lambda error:errors.append(str(error)))
        page.on("requestfailed",lambda req:failures.append(req.url) if "/assets/case-sheet." in req.url else None)
        pattern="**/assets/case-sheet.*"
        if entry=="retry":page.route(pattern,lambda route:route.abort())
        if transition=="legacy-switch":
            # Model a compatible older server without the actions capability;
            # retain its real account guard on all inventory requests.
            def legacy_inventory(route):
                response=route.fetch()
                if response.ok:
                    value=response.json();value["capabilities"].pop("item_actions",None)
                    route.fulfill(response=response,json=value)
                else: route.fulfill(response=response)
            page.route("**/api/items",legacy_inventory)
        if entry=="retry":
            page.goto(origin+"/app#case/"+item)
            retry=page.locator('[data-act="retry"]')
            expect(retry).to_be_visible()
            wait_until(page,lambda:len(failures)==2,"Expected both initial optional assets to fail")
            page.unroute(pattern);retry.click()
        else:
            page.goto(origin+"/app#items")
            expect(page.locator('[data-act="add"]').first).to_be_visible()
            if entry=="service":page.evaluate("id=>location.hash='case/'+id",item)
            else:page.locator('a[href="#item/'+item+'"]').first.click()
        if entry!="detail":
            draft=page.locator("#case-description")
            expect(draft).to_be_visible()
            draft.fill("Previous private draft marker")
        else:expect(page.locator(".detail-hero h1")).to_have_text("Previous private collection marker")
        # Monitor real DOM mutations instead of testing only the final screen.
        page.evaluate("""()=>{window.previousCollectionPainted=false;
          const root=document.querySelector('#main');
          const scan=()=>{if(root.querySelector('[data-act=add]')&&root.textContent.includes('Previous private collection marker'))window.previousCollectionPainted=true;};
          new MutationObserver(scan).observe(root,{childList:true,subtree:true});}""")
        if transition!="logout":
            other=pw.request.new_context()
            try:
                owner=register(other,"Other account")
                assert owner!=previous
                add(other,"Other private collection marker")
                ctx.add_cookies(other.storage_state()["cookies"])
                assert ctx.request.get(origin+"/api/auth/me").json()["user"]["id"]==owner
            finally:
                other.dispose()
            status=409
        else:
            assert ctx.request.post(origin+"/api/auth/logout",data={}).ok
            assert ctx.request.get(origin+"/api/auth/me").status==401
            status=401
        # The credential change bypasses cross-tab notifications. A fresh
        # guarded summary (or full collection read when unable to use one)
        # must detect it, before the previous list can be repainted.
        if transition=="summary-failure-switch":
            page.route("**/api/items/next-actions?*",lambda route:route.abort())
        inventory_check=transition in ("legacy-switch","summary-failure-switch")
        def is_guard(response):
            return response.status==status and (response.url==origin+"/api/items" if inventory_check else "/api/items/next-actions?" in response.url)
        held_guard=[]
        guard_pattern="**/api/items" if inventory_check else "**/api/items/next-actions?*"
        def pause_guard(route):
            held_guard.append(route)
        page.route(guard_pattern,pause_guard)
        # Ordinary service and item visits have a real prior collection
        # history entry. Their native Back must respect the same owner gate.
        if entry=="retry":page.evaluate("location.hash='items'")
        else:page.go_back(wait_until="commit")
        wait_until(page,lambda:bool(held_guard),"Expected the current account verification request")
        try:
            expect(page.locator("#main .loading-state[role=status]")).to_have_text(loading)
            expect(page.locator("#case-editor,#case-description,.detail-hero")).to_have_count(0)
            assert "Previous private" not in page.locator("#main").inner_text()
            assert "Previous private" not in page.title()
        finally:
            with page.expect_response(is_guard) as checked:
                held_guard[0].continue_()
            page.unroute(guard_pattern,pause_guard)
        expect(page.locator('#main a[href="/app"]')).to_be_visible()
        expect(page.locator('#case-editor')).to_have_count(0)
        expect(page.locator('[data-act="add"]')).to_have_count(0)
        assert not page.evaluate("window.previousCollectionPainted")
        assert "Previous private" not in page.locator("#main").inner_text()
        assert "Previous private" not in page.title()
        if transition!="logout":
            page.goto(origin+"/app")
            expect(page.locator(".item-card")).to_have_text(re.compile("Other private collection marker"))
            assert "Previous private" not in page.locator("#main").inner_text()
            assert ctx.request.get(origin+"/api/items/"+item).status==404
        assert not errors,errors
        if entry=="retry":
            print("PASS · session",transition,"status",checked.value.status,"neutral pending view; no prior list paint after credentials changed",flush=True)
        else:
            print("PASS · ordinary",entry,transition,"status",checked.value.status,"native history owner verification before cache paint",flush=True)


def check_owner_outage(browser, origin, entry, verified):
    lang="en-US" if verified else "zh-CN"
    loading="Opening item records…" if verified else "正在打开物品档案…"
    with browser.new_context(viewport={"width":390 if verified else 820,"height":920},locale=lang) as ctx:
        register=ctx.request.post(origin+"/api/auth/register",data={"email":uuid4().hex+"@example.test","name":"Owner","password":"Example-"+uuid4().hex})
        assert register.ok
        owner=register.json()["user"]["id"]
        made=ctx.request.post(origin+"/api/items",data={"name":"Private confirmation marker"})
        assert made.ok
        item=made.json()["item"]["id"];page=ctx.new_page()
        page.goto(origin+"/app#items")
        expect(page.locator('.item-card')).to_be_visible()
        if entry=="service":
            page.evaluate("id=>location.hash='case/'+id",item)
            expect(page.locator('#case-description')).to_be_visible()
            page.locator('#case-description').fill("Private confirmation draft")
        else:
            page.locator('a[href="#item/'+item+'"]').click()
            expect(page.locator('.detail-hero')).to_be_visible()
        summary_pattern,inventory_pattern="**/api/items/next-actions?*","**/api/items"
        summary,inventory=[],[]
        def pause_summary(route):summary.append(route)
        def pause_inventory(route):inventory.append(route)
        page.route(summary_pattern,pause_summary);page.route(inventory_pattern,pause_inventory)
        page.go_back(wait_until="commit")
        wait_until(page,lambda:bool(summary),"Expected guarded summary")
        try:
            expect(page.locator("#main .loading-state")).to_have_text(loading)
            assert "Private confirmation" not in page.locator("#main").inner_text()
            assert summary[0].request.headers.get("x-foliorill-account-id")==owner
        finally:
            if verified:summary[0].continue_()
            else:summary[0].abort()
            page.unroute(summary_pattern,pause_summary)
        wait_until(page,lambda:bool(inventory),"Expected collection read")
        try:
            assert inventory[0].request.headers.get("x-foliorill-account-id")==owner
            if verified:
                expect(page.locator('[data-act="add"]').first).to_be_visible()
                expect(page.locator('.item-card')).to_have_text(re.compile("Private confirmation marker"))
            else:
                expect(page.locator("#main .loading-state")).to_have_text(loading)
                expect(page.locator('#case-editor,.detail-hero,.item-card')).to_have_count(0)
                assert "Private confirmation" not in page.locator("#main").inner_text()
        finally:
            if verified:inventory[0].continue_()
            else:inventory[0].abort()
            page.unroute(inventory_pattern,pause_inventory)
        if not verified:
            expect(page.locator('.fail-state [data-act="retry"]')).to_be_visible()
            assert "Private confirmation" not in page.locator("#main").inner_text()
            page.locator('.fail-state [data-act="retry"]').click()
            expect(page.locator('.item-card')).to_have_text(re.compile("Private confirmation marker"))
        page.go_forward(wait_until="commit")
        if entry=="service":expect(page.locator('#case-description')).to_have_value("Private confirmation draft")
        else:expect(page.locator('.detail-hero h1')).to_have_text("Private confirmation marker")
        kind="confirmed cache before held list" if verified else "unknown owner blocked both reads, no private paint, retry recovered"
        print("PASS · ordinary",entry,kind,flush=True)


HISTORY_PROBE="""()=>{window.serviceHistory=[];
  const capture=(type,target)=>{const main=document.querySelector('#main'),field=main.querySelector('#case-description');
    window.serviceHistory.push({type,target,current:location.hash,index:history.state?.folioRoute,
      editor:!!main.querySelector('#case-editor'),draft:field?.value||'',neutral:!!main.querySelector('.loading-state[role=status]')});};
  // Registered after the application: these are real event deliveries, not
  // simulated dispatches. The first rendering opportunity is recorded too.
  window.addEventListener('popstate',()=>{const target=location.hash;capture('popstate',target);requestAnimationFrame(()=>capture('frame',target));});
  window.addEventListener('hashchange',e=>capture('hashchange',new URL(e.newURL).hash));
}"""

def check_history(browser, origin, width):
    with browser.new_context(viewport={"width":width,"height":920},locale="en-US") as ctx:
        def post(path,data):
            reply=ctx.request.post(origin+path,data=data)
            assert reply.ok,reply.text()
            return reply.json()
        post("/api/auth/register",{"email":uuid4().hex+"@example.test","name":"History owner","password":"Example-"+uuid4().hex})
        a=post("/api/items",{"name":"History Alpha"})["item"]["id"]
        b=post("/api/items",{"name":"History Beta"})["item"]["id"]
        item_a="#item/"+a;item_b="#item/"+b;case="#case/"+a
        page=ctx.new_page();errors=[]
        page.on("pageerror",lambda err:errors.append(str(err)))
        page.goto(origin+"/app");page.locator('a[href="'+item_a+'"]').first.click()
        page.locator('a[href="'+case+'"]').first.click()
        draft=page.locator("#case-description")
        expect(draft).to_be_visible();draft.fill("History private draft marker")
        page.evaluate(HISTORY_PROBE)
        def clear_trace():
            page.evaluate("window.serviceHistory.length=0")
        def verify_exit(target,*,frame=True):
            if frame:
                page.wait_for_function("hash=>window.serviceHistory.some(r=>r.type==='frame'&&r.target===hash)",arg=target)
            trace=page.evaluate("window.serviceHistory")
            recorded=[r for r in trace if r["target"]==target and r["current"]==target and r["type"] in ("popstate","frame")]
            assert any(r["type"]=="popstate" for r in recorded),(target,trace)
            # Every synchronous observation after the app's popstate listener
            # and every first frame belonging to this destination is clean.
            assert all(not r["editor"] and not r["draft"] for r in recorded),(target,trace)
            return trace
        def held_move(pattern,destination,move,*,retired=None):
            clear_trace();held=[]
            def pause(route):held.append(route)
            page.route(pattern,pause)
            try:
                move()
                wait_until(page,lambda:bool(held),"Expected destination request")
                page.wait_for_function("hash=>window.serviceHistory.some(r=>r.type==='hashchange'&&r.target===hash)",arg=destination)
                if retired:verify_exit(retired,frame=retired==destination)
                assert len(held)==1,(destination,len(held),page.evaluate("window.serviceHistory"))
            finally:
                for route in held:
                    route.continue_()
                page.unroute(pattern,pause)
            expect(page).to_have_url(origin+"/app"+destination)
        detail_pattern="**/api/items/"+a+"?*"
        summary_pattern="**/api/items/next-actions?*"
        # Browser Back must retire the editor even before hashchange; Forward
        # remounts the same account's draft once, without a duplicate request.
        held_move(detail_pattern,item_a,lambda:page.go_back(wait_until="commit"),retired=item_a)
        expect(page.locator(".detail-hero h1")).to_have_text("History Alpha")
        held_move(detail_pattern,case,lambda:page.go_forward(wait_until="commit"))
        expect(draft).to_have_value("History private draft marker")
        # Ordinary user click (not synthetic dispatch) also leaves the editor.
        held_move(detail_pattern,item_a,lambda:page.locator('a[href="'+item_a+'"]').first.click(),retired=item_a)
        expect(page.locator(".detail-hero h1")).to_have_text("History Alpha")
        page.go_back(wait_until="commit");expect(draft).to_have_value("History private draft marker")
        held_move(summary_pattern,"#items",lambda:page.evaluate("location.hash='items'"),retired="#items")
        expect(page.locator('[data-act="add"]').first).to_be_visible()
        page.evaluate("hash=>location.hash=hash",case);expect(draft).to_have_value("History private draft marker")
        # Multiple native fragment assignments inside one task must not start
        # an intermediate route, and their history positions remain truthful.
        initial=page.evaluate("history.state.folioRoute")
        beta_reads=[]
        page.on("request",lambda req:beta_reads.append(req.url) if "/api/items/"+b+"?" in req.url else None)
        held_move(summary_pattern,"#items",lambda:page.evaluate("value=>{location.hash=value;location.hash='items';}",item_b),retired="#items")
        expect(page.locator('[data-act="add"]').first).to_be_visible()
        trace=verify_exit(item_b,frame=False)
        assert [r["index"] for r in trace if r["type"]=="popstate"]==[initial+1,initial+2],trace
        assert not beta_reads,beta_reads
        page.go_back(wait_until="commit");expect(page.locator(".detail-hero h1")).to_have_text("History Beta")
        assert page.evaluate("history.state.folioRoute")==initial+1
        # A previously skipped history entry is a genuine Back/Forward
        # neighbour, including the native dirty-form restoration contract.
        count=page.evaluate("history.length")
        page.locator('[data-act="edit"]').first.click()
        name=page.locator('#modal-form [name="name"]')
        name.fill("Kept unsaved edit")
        page.go_back(wait_until="commit")
        expect(page.locator('#discard-panel [data-act="keep"]')).to_be_visible()
        expect(page).to_have_url(origin+"/app"+item_b)
        page.locator('#discard-panel [data-act="keep"]').click()
        expect(name).to_have_value("Kept unsaved edit")
        page.go_back(wait_until="commit")
        page.locator('#discard-panel [data-act="discard"]').click()
        expect(draft).to_have_value("History private draft marker")
        assert page.evaluate("history.state.folioRoute")==initial
        assert page.evaluate("history.length")==count
        assert ctx.request.get(origin+"/api/items/"+b).json()["item"]["name"]=="History Beta"
        # Rapid leave/return to the same URL still needs one real remount,
        # because the first popstate already disposed its old live editor.
        held_move(detail_pattern,case,lambda:page.evaluate("hash=>{location.hash='items';location.hash=hash;}",case),retired="#items")
        expect(draft).to_have_value("History private draft marker")
        assert page.evaluate("history.state.folioRoute")==initial+2
        # Cross-document history remains the browser's: return reloads the
        # protected application document, not a stale fragment controller.
        page.goto(origin+"/guide");expect(page.locator("main")).to_be_visible()
        page.go_back(wait_until="commit")
        expect(page).to_have_url(origin+"/app"+case);expect(draft).to_have_value("")
        assert not errors,errors
        print(f"PASS · {width}px · synchronous popstate/first frame retired private editor, one destination request, true Back/Forward/click/hash/rapid history, dirty guard, document reload",flush=True)


if __name__ == "__main__":
    with sync_playwright() as pw:
        engine = os.environ.get("FOLIORILL_BROWSER_ENGINE", "chromium")
        exe = os.environ.get("WEBKIT_EXECUTABLE" if engine == "webkit" else "CHROMIUM_EXECUTABLE")
        with getattr(pw, engine).launch(**({"executable_path": exe} if exe else {})) as browser:
            # Isolate independent groups so the genuine registration limiter
            # remains active without fixture-account accumulation.
            with isolated_server() as origin:
                for width in (390, 820, 1440):
                    check(browser, origin, width)
            for entry in ("retry","service","detail"):
                with isolated_server() as origin:
                    for transition in ("switch","logout","summary-failure-switch","legacy-switch"):
                        check_retry_session(browser,pw,origin,transition,entry)
            with isolated_server() as origin:
                for entry in ("service","detail"):
                    for verified in (True,False):
                        check_owner_outage(browser,origin,entry,verified)
            with isolated_server() as origin:
                for width in (390,820,1440):
                    check_history(browser,origin,width)
