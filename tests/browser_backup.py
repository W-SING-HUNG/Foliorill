"""Browser portable archive -> CLI verification -> new account -> resume."""
import importlib.util
import asyncio
import io
import json
import os
from pathlib import Path
import tempfile
import time
import zipfile
from email import policy
from email.parser import BytesParser

from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("personal_archive", ROOT/"scripts/personal_archive.py")
personal=importlib.util.module_from_spec(spec);spec.loader.exec_module(personal)
PASSWORD="a long sample amber day 2035!"
PDF1=b"%PDF-1.4\n% first receipt\n%%EOF\n"
PDF2=b"%PDF-1.4\n% second receipt\n%%EOF\n"


async def network_test_app(scope,receive,send):
    """Delay complete incoming requests or outgoing inventory bodies on a disposable server."""
    from app.main import app
    late_root=os.environ.get("FOLIORILL_BROWSER_DELAYED_ROOT")
    if late_root and scope.get("type")=="http" and scope.get("method")=="POST":
        part=scope.get("path","").rsplit("/",1)[-1]
        if scope["path"].startswith("/api/items/") and part in ("events","attachments"):
            root=Path(late_root)
            try:(root/(part+".hold")).unlink()
            except FileNotFoundError:pass
            else:
                chunks=[]
                while True:
                    message=await receive()
                    if message["type"]=="http.disconnect":return
                    chunks.append(message.get("body",b""))
                    if not message.get("more_body"):break
                # The browser has transmitted the entire POST. Hold those exact
                # bytes before the application sees them, like a delayed proxy.
                body=b"".join(chunks)
                headers=dict(scope["headers"])
                (root/(part+".capture")).write_text(json.dumps({
                    "type":headers.get(b"content-type",b"").decode("ascii"),
                    "key":headers.get(b"idempotency-key",b"").decode("ascii"),
                    "response":headers.get(b"x-foliorill-response",b"").decode("ascii"),
                    "body":body.hex()
                }),encoding="utf-8")
                (root/(part+".ready")).touch()
                async with asyncio.timeout(90):
                    while not (root/(part+".release")).exists():await asyncio.sleep(.025)
                sent=False
                async def forward():
                    nonlocal sent
                    if not sent:
                        sent=True
                        return {"type":"http.request","body":body,"more_body":False}
                    return await receive()
                await app(scope,forward,send)
                return
    gate=os.environ.get("FOLIORILL_BROWSER_SLOW_BODY")
    if gate and scope.get("type")=="http" and scope.get("method")=="GET" and scope.get("path")=="/api/items":
        try:Path(gate).unlink()
        except FileNotFoundError:pass
        else:
            async def slow_send(message):
                if message["type"]=="http.response.body" and message.get("body") and not message.get("more_body"):
                    body=message["body"]
                    await send({**message,"body":body[:1],"more_body":True})
                    await asyncio.sleep(12)
                    await send({**message,"body":body[1:]})
                else:await send(message)
            await app(scope,receive,slow_send)
            return
    await app(scope,receive,send)


def account(browser,origin,email):
    ctx=browser.new_context(locale="zh-CN",viewport={"width":1440,"height":900},accept_downloads=True,ignore_https_errors=origin.startswith("https://"))
    page=ctx.new_page()
    page.goto(origin+"/backup")
    expect(page).to_have_url(origin+"/login?next=%2Fbackup")
    page.locator('a[href^="/register"]').click()
    page.locator('[name="name"]').fill("档案持有人")
    page.locator('[name="email"]').fill(email)
    page.locator('[name="password"]').fill(PASSWORD)
    page.locator('#gate-form [type="submit"]').click()
    page.locator('#finish-key input').check()
    page.locator('#finish-key [type="submit"]').click()
    expect(page).to_have_url(origin+"/backup")
    expect(page.locator("#backup-page")).to_be_visible()
    expect(page.locator("#owner-email")).to_have_text(email)
    expect(page.locator("#backup-file")).to_be_enabled()
    return ctx,page


def seed(ctx,origin):
    meta={"name":"档案相机","brand":"溪谷","notes":"PRIVATE-NOTES：仅本人","serial":"PRIVATE-SERIAL","currency":"HKD","price":"138.40","warranty_until":"2099-03-01","archived_at":"2026-12-27T01:02:03.004Z"}
    data=ctx.request.post(origin+"/api/items",data=meta);assert data.status==201,data.text()
    item=data.json()["item"];path=origin+"/api/items/"+item["id"]
    for _ in range(2):
        assert ctx.request.post(path+"/events",data={"date":"2026-03-02","kind":"维修","title":"检查","notes":"相同记录"}).status==201
    for blob in (PDF1,PDF2):
        assert ctx.request.post(path+"/attachments",multipart={"file":{"name":"收据.pdf","mimeType":"application/pdf","buffer":blob}}).status==201
    assert ctx.request.post(origin+"/api/items",data={"name":"在用台灯","brand":"琥珀"}).status==201
    return meta


def drop_once(page,pattern):
    seen=[]
    def tamper(route):
        response=route.fetch();seen.append(response.status);route.abort("failed");page.unroute(pattern,tamper)
    page.route(pattern,tamper)
    return seen


def choose_archive(page,archive):
    expect(page.locator("#backup-file")).to_be_enabled(timeout=15000)
    page.locator("#backup-file").set_input_files(archive)


def assert_unverified(page,*,checkpoint):
    expect(page.locator("#retry-inventory")).to_be_visible(timeout=15000)
    expect(page.locator("#retry-inventory")).to_be_enabled()
    expect(page.locator("#inventory-note")).to_contain_text("暂时无法核对账户资料")
    expect(page.locator("#discard-checkpoint")).to_be_hidden()
    expect(page.locator("#restore-button")).to_be_disabled()
    expect(page.locator("#export-button")).to_be_disabled()
    expect(page.locator("#backup-file")).to_be_disabled()
    expect(page.locator("#active-count")).to_have_text("—")
    if page.locator("#restore-preview").is_visible():
        expect(page.locator("#target-info")).to_contain_text("账户资料尚未核对")
    if checkpoint:
        expect(page.locator("#resume-note")).to_contain_text("恢复进度已保留")
        assert page.evaluate("Object.values(localStorage).some(s=>s.includes('foliorill.browser-restore/1'))")
    else:
        expect(page.locator("#resume-note")).to_be_hidden()


# The interactive target must remain usable even as the page enters or the
# button is held. Measure its rendered bounds, not just CSS min-height.
FIRST_RETRY_FRAME = """requestAnimationFrame(function sample(){
  const el=document.getElementById('retry-inventory');
  if(!el || el.disabled || !el.getClientRects().length) return requestAnimationFrame(sample);
  const {width,height}=el.getBoundingClientRect();
  window.firstRetryFrame={width,height,layout:el.offsetHeight};
})"""

def check_retry_target(page,retry,label):
    frames=retry.evaluate("""el => new Promise(resolve=>{
        el.scrollIntoView({block:'center',behavior:'instant'});
        const frames=[];
        function sample(){
          const r=el.getBoundingClientRect(), x=r.x+r.width/2, y=r.y+r.height/2;
          const hit=(x,y)=>el.contains(document.elementFromPoint(x,y));
          frames.push({width:r.width,height:r.height,pressed:el.matches(':active'),
              hit:hit(x,y)&&hit(x,y-21.5)&&hit(x,y+21.5)&&hit(x-21.5,y)&&hit(x+21.5,y)});
          if(frames.length===12) resolve(frames); else requestAnimationFrame(sample);
        }
        sample();
    })""")
    assert all(v["width"]>=44 and v["height"]>=44 and v["hit"] for v in frames),(label,frames)
    print(f"PASS · retry {label}: min rendered {min(v['width'] for v in frames):.2f} × "
          f"{min(v['height'] for v in frames):.2f}px, center and edge hit tests",flush=True)

def check(browser,origin,temp,slow_gate=None):
    ctx,page=account(browser,origin,"source@example.test");meta=seed(ctx,origin)
    page.reload();expect(page.locator("#archive-count")).to_have_text("1")
    expect(page.locator("#active-count")).to_have_text("1");expect(page.locator("#event-count")).to_have_text("2")
    for width in [320,390,768,1024,1440]:
        page.set_viewport_size({"width":width,"height":900})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1"),width
    page.locator("#export-button").click();expect(page.locator("#save-backup")).to_be_visible(timeout=30000)
    with page.expect_download() as dl:page.locator("#save-backup").click()
    archive=temp/"browser.zip";dl.value.save_as(archive)
    summary=personal.verify_archive(archive)
    assert (summary["items"],summary["events"],summary["attachments"],summary["archived"])==(2,2,2,1),summary
    with zipfile.ZipFile(archive) as z:
        manifest=json.loads(z.read("manifest.json"));assert manifest["format"]==personal.FORMAT
        assert z.testzip() is None
        docs=[z.read(name) for name in z.namelist() if name.endswith(".bin")];assert set(docs)=={PDF1,PDF2}
    # The actual CLI uses deflate for its metadata entries; restore this independently
    # generated archive in a browser, not only browser-created stored ZIP.
    cli=personal.Client(origin);cli.login("source@example.test",PASSWORD)
    cli_archive=temp/"cli.zip";personal.export_archive(cli,cli_archive);cli.logout()
    ctx.close()
    new,page=account(browser,origin,"target@example.test")
    errors=[];writes=[];page.on("pageerror",lambda error:errors.append(str(error)))
    page.on("request",lambda req:writes.append(req.url) if req.method=="POST" and "/api/items" in req.url else None)
    page.set_viewport_size({"width":390,"height":844})
    # A failed initial inventory request is recoverable without re-registration
    # or confusing a previously displayed zero with a verified empty account.
    failed_reads=[]
    def fail_inventory(route):
        failed_reads.append(route.request.method);route.abort("failed")
    page.route("**/api/items",fail_inventory)
    page.add_init_script(FIRST_RETRY_FRAME)
    page.reload()
    assert_unverified(page,checkpoint=False)
    first=page.wait_for_function("()=>window.firstRetryFrame").json_value()
    assert first["width"]>=44 and first["height"]>=44,first
    print(f"PASS · first enabled retry frame: {first}",flush=True)
    assert failed_reads and all(method=="GET" for method in failed_reads),failed_reads
    retry=page.locator("#retry-inventory")
    for width,height in [(320,568),(390,844),(820,1180),(1440,900)]:
        page.set_viewport_size({"width":width,"height":height})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1"),width
        check_retry_target(page,retry,f"{width}px")
        if width==390:
            box=retry.bounding_box()
            page.mouse.move(box["x"]+box["width"]/2,box["y"]+box["height"]/2)
            page.mouse.down()
            try:
                assert retry.evaluate("el=>el.matches(':active')")
                check_retry_target(page,retry,"pressed")
            finally:
                page.mouse.move(0,0);page.mouse.up()
            retry.focus();expect(retry).to_be_focused()
            check_retry_target(page,retry,"focused")
            with page.expect_request(lambda q:q.url==origin+"/api/items" and q.method=="GET"):
                page.keyboard.press("Enter")
            assert_unverified(page,checkpoint=False)
        if os.environ.get("FOLIORILL_TEST_ARTIFACTS"):
            dest=Path(os.environ["FOLIORILL_TEST_ARTIFACTS"]);dest.mkdir(parents=True,exist_ok=True)
            page.screenshot(path=dest/f"backup-network-{width}.png",full_page=True,animations="disabled")
    touch=browser.new_context(locale="zh-CN",viewport={"width":390,"height":844},has_touch=True,
                              storage_state=new.storage_state())
    try:
        phone=touch.new_page()
        phone.route("**/api/items",lambda r:r.abort("failed"))
        phone.goto(origin+"/backup")
        assert_unverified(phone,checkpoint=False)
        touch_retry=phone.locator("#retry-inventory")
        check_retry_target(phone,touch_retry,"touch")
        with phone.expect_request(lambda q:q.url==origin+"/api/items" and q.method=="GET"):
            touch_retry.tap()
        assert_unverified(phone,checkpoint=False)
    finally:
        touch.close()
    page.set_viewport_size({"width":390,"height":844})
    page.unroute("**/api/items",fail_inventory)
    # The disposable ASGI test server sends real response headers and one
    # body byte before pausing. The same deadline must cover stream reads.
    if slow_gate is not None:
        slow_gate.touch()
        with page.expect_response(lambda r:r.url==origin+"/api/items" and r.request.method=="GET",timeout=7000) as header:
            retry.click()
        assert header.value.status==200 and not slow_gate.exists()
        assert_unverified(page,checkpoint=False)
        print("PASS · actual inventory response headers received; stalled response body bounded")
        # A quick reconnection while that same status read is in flight must
        # eventually start a fresh, read-only check instead of losing the event.
        slow_gate.touch()
        with page.expect_response(lambda r:r.url==origin+"/api/items" and r.request.method=="GET",timeout=7000) as header:
            retry.click()
        assert header.value.status==200 and not slow_gate.exists()
        new.set_offline(True);expect(retry).to_be_visible()
        new.set_offline(False)
        expect(page.locator("#backup-file")).to_be_enabled(timeout=15000)
        print("PASS · reconnect during outstanding inventory read rechecks without mutation")
    else:retry.click()
    expect(page.locator("#active-count")).to_have_text("0")
    choose_archive(page,cli_archive)
    expect(page.locator("#restore-preview")).to_be_visible(timeout=30000)
    expect(page.locator("#preview-items")).to_have_text("2");expect(page.locator("#preview-archived")).to_have_text("1")
    page.locator("#confirm-restore").check()
    # First interruption occurs before the server receives any mutation. Dropping
    # the local empty-account checkpoint must be possible without deleting data.
    aborted=[];held=[]
    def abort_import(route):
        aborted.append(route.request.method);route.abort("failed")
    def hold_inventory(route):
        # Let the recovery code's preflight read through. Hold the read
        # that follows the actual failed POST until the app's own deadline.
        if aborted:held.append(route)
        else:route.continue_()
    page.route("**/api/items/import",abort_import,times=1)
    page.route("**/api/items",hold_inventory)
    started=time.monotonic()
    page.locator("#restore-button").click()
    expect(page.locator("#backup-message")).to_contain_text("网络连接中断")
    expect(page.locator("#operation")).to_be_hidden()
    expect(page.locator("#resume-note")).to_contain_text("恢复进度已保留")
    assert_unverified(page,checkpoint=True)
    assert time.monotonic()-started<15,(aborted,len(held))
    assert aborted==["POST"] and len(held)==1,(aborted,len(held))
    assert new.request.get(origin+"/api/items").json()["items"]==[]
    attempted_writes=len(writes)
    # The held request must not be able to change the new status after abort.
    page.unroute("**/api/items",hold_inventory)
    for route in held:
        try:route.continue_()
        except Exception:route.fallback()
    assert_unverified(page,checkpoint=True)
    page.route("**/api/items",fail_inventory)
    read_count=len(failed_reads)
    page.locator("#retry-inventory").click()
    assert_unverified(page,checkpoint=True)
    assert len(failed_reads)>read_count,failed_reads
    page.unroute("**/api/items",fail_inventory)
    page.locator("#retry-inventory").click()
    expect(page.locator("#discard-checkpoint")).to_be_visible(timeout=30000)
    expect(page.locator("#discard-checkpoint")).to_be_enabled(timeout=30000)
    assert new.request.get(origin+"/api/items").json()["items"]==[]
    assert len(writes)==attempted_writes,"A status retry must not restart a mutation."
    # A separate client may write after the last successful read. The discard
    # button must verify fresh server state under the lock, not trust prior zero.
    other=new.request.post(origin+"/api/items",data={"name":"另一个页面新建的物品"})
    assert other.status==201,other.text()
    other_id=other.json()["item"]["id"]
    page.locator("#discard-checkpoint").click()
    expect(page.locator("#backup-message")).to_contain_text("账户已有恢复资料")
    expect(page.locator("#active-count")).to_have_text("1")
    expect(page.locator("#discard-checkpoint")).to_be_hidden()
    assert page.evaluate("Object.values(localStorage).some(s=>s.includes('foliorill.browser-restore/1'))")
    assert new.request.get(origin+"/api/items/"+other_id).ok
    assert new.request.delete(origin+"/api/items/"+other_id).ok
    page.reload();expect(page.locator("#discard-checkpoint")).to_be_visible();expect(page.locator("#discard-checkpoint")).to_be_enabled()
    page.locator("#discard-checkpoint").click();expect(page.locator("#backup-message")).to_contain_text("已清除本机未开始的恢复进度")
    assert new.request.get(origin+"/api/items").json()["items"]==[]
    choose_archive(page,cli_archive);expect(page.locator("#preview-items")).to_have_text("2")
    page.locator("#confirm-restore").check();lost=drop_once(page,"**/api/items/import")
    def fail_after_commit(route):
        if lost:route.abort("failed")
        else:route.continue_()
    page.route("**/api/items",fail_after_commit)
    page.locator("#restore-button").click()
    expect(page.locator("#resume-note")).to_be_visible(timeout=30000);assert lost==[200]
    assert_unverified(page,checkpoint=True)
    expect(page.locator("#discard-checkpoint")).to_be_hidden(timeout=30000)
    assert len(new.request.get(origin+"/api/items").json()["items"])==2
    # A reconnect and reload must recognize the persisted checkpoint, not offer
    # to abandon a recovery whose initial server write actually succeeded.
    page.reload();assert_unverified(page,checkpoint=True)
    committed_writes=len(writes)
    page.unroute("**/api/items",fail_after_commit)
    new.set_offline(True);expect(page.locator("#retry-inventory")).to_be_visible()
    new.set_offline(False)
    expect(page.locator("#backup-file")).to_be_enabled(timeout=15000)
    expect(page.locator("#resume-note")).to_contain_text("上次的恢复进度")
    expect(page.locator("#discard-checkpoint")).to_be_hidden()
    assert len(new.request.get(origin+"/api/items").json()["items"])==2
    assert len(writes)==committed_writes,"Reconnection must never submit an archive again."
    # Re-select the same archive. Lose a committed attachment response as well;
    # the next resume must not create duplicate files or events.
    choose_archive(page,cli_archive);expect(page.locator("#preview-items")).to_have_text("2")
    page.locator("#confirm-restore").check()
    if browser.browser_type.name=="webkit":
        # WebKit's interception API cannot reliably replay multipart Blob bytes.
        # Send the original browser request, then simulate the lost acknowledgement
        # at the application fetch boundary only after the actual server response.
        page.evaluate(r"""() => {
          const send=window.fetch.bind(window);window.attachmentStatuses=[];
          window.fetch=async (input,init)=>{
            const url=new URL(typeof input==='string'?input:input.url,location.href);
            if(init?.method==='POST'&&/^\/api\/items\/[^/]+\/attachments$/.test(url.pathname)){
              window.fetch=send;
              const response=await send(input,init);await response.clone().arrayBuffer();
              window.attachmentStatuses.push(response.status);
              throw new TypeError('Acknowledgement unavailable');
            }
            return send(input,init);
          };
        }""")
        lost_file=None
    else:lost_file=drop_once(page,"**/api/items/*/attachments")
    page.locator("#restore-button").click()
    expect(page.locator("#backup-message")).to_contain_text("网络连接中断",timeout=30000)
    expect(page.locator("#resume-note")).to_be_visible(timeout=30000)
    expect(page.locator("#operation")).to_be_hidden(timeout=30000)
    if lost_file is None:lost_file=page.evaluate("window.attachmentStatuses")
    assert lost_file==[201],lost_file
    # A committed original must be present on the server before resume.
    imported=new.request.get(origin+"/api/items").json()["items"]
    uploaded=[(row["id"],f["id"]) for row in imported for f in new.request.get(origin+"/api/items/"+row["id"]).json()["item"]["attachments"]]
    assert len(uploaded)==1,uploaded
    i,f=uploaded[0]
    assert new.request.get(origin+"/api/items/"+i+"/attachments/"+f).body() in (PDF1,PDF2)
    state=page.evaluate("Object.values(localStorage).filter(s=>s.includes('foliorill.browser-restore/1'))")
    assert len(state)==1 and "PRIVATE-" not in state[0] and "收据.pdf" not in state[0]
    page.reload();expect(page.locator("#resume-note")).to_be_visible();choose_archive(page,cli_archive)
    expect(page.locator("#preview-items")).to_have_text("2");page.locator("#confirm-restore").check();page.locator("#restore-button").click()
    expect(page.locator("#backup-message")).to_contain_text("恢复完成",timeout=40000)
    result=new.request.get(origin+"/api/items").json()["items"];assert len(result)==2
    archived=next(x for x in result if x["name"]==meta["name"]);assert archived["archived_at"]==meta["archived_at"]
    item=new.request.get(origin+"/api/items/"+archived["id"]).json()["item"]
    assert (item["serial"],item["notes"],item["currency"],item["price"])==(meta["serial"],meta["notes"],meta["currency"],meta["price"])
    assert len(item["events"])==2 and len(item["attachments"])==2
    assert {new.request.get(origin+"/api/items/"+archived["id"]+"/attachments/"+f["id"]).body() for f in item["attachments"]}=={PDF1,PDF2}
    assert not page.evaluate("Object.values(localStorage).some(s=>s.includes('foliorill.browser-restore/1'))")
    choose_archive(page,archive);expect(page.locator("#preview-items")).to_have_text("2")
    expect(page.locator("#restore-button")).to_be_disabled();expect(page.locator("#target-info")).to_contain_text("当前账户已有")
    assert not errors,errors
    if os.environ.get("FOLIORILL_TEST_ARTIFACTS"):
        dest=Path(os.environ["FOLIORILL_TEST_ARTIFACTS"]);dest.mkdir(parents=True,exist_ok=True)
        page.evaluate("document.activeElement?.blur();window.scrollTo(0,0)")
        page.screenshot(path=dest/"backup-mobile.png",full_page=True,animations="disabled")
        page.set_viewport_size({"width":1440,"height":1060});page.evaluate("window.scrollTo(0,0)")
        page.screenshot(path=dest/"backup-workspace.png",full_page=False,animations="disabled")
    new.close()
    print("PASS · unreachable inventory bounded, safe retry, not-started versus committed checkpoint, reconnect and reload")
    print("PASS · browser export verified by CLI, CLI deflate archive verified in browser, lost import + attachment response retry across reload, exact original bytes and duplicates, archive dates, populated target blocked, five layout widths")



def verify_reconnect_status_generation(browser,origin):
    ctx,page=account(browser,origin,"reconnect-generation@example.test")
    endpoint=origin+"/api/items";retry=page.locator("#retry-inventory")
    picker=page.locator("#backup-file")
    reads=[];writes=[];errors=[]
    def observed(r):
        if "/api/items" in r.url:
            (reads if r.method=="GET" else writes).append(r.url)
    page.on("request",observed);page.on("pageerror",lambda e:errors.append(str(e)))
    # Count the actual fetch calls synchronously in the page. Automation
    # transport events for cancelled requests can be delivered independently
    # of the application's state and are useful for diagnostics, not as the
    # count of requests it initiated.
    page.evaluate("""endpoint=>{
      const send=window.fetch.bind(window);
      window.inventoryCalls=[];window.inventoryMutations=[];
      window.fetch=(input,init)=>{
        const url=new URL(typeof input==="string"?input:input.url,location.href);
        const method=init?.method||"GET";
        if(url.pathname.startsWith("/api/items")&&method!=="GET")window.inventoryMutations.push([url.href,method]);
        if(url.href!==endpoint||method!=="GET")return send(input,init);
        const call={status:null,error:null,aborted:!!init?.signal?.aborted};
        window.inventoryCalls.push(call);
        const onAbort=()=>{call.aborted=true;};
        init?.signal?.addEventListener("abort",onAbort,{once:true});
        return send(input,init).then(response=>{call.status=response.status;return response;},
          error=>{call.error=error.name;throw error;}).finally(()=>init?.signal?.removeEventListener("abort",onAbort));
      };
    }""",endpoint)
    def calls():return page.evaluate("() => window.inventoryCalls")
    def reset_calls():
        reads.clear();page.evaluate("() => {window.inventoryCalls=[];}")
    from playwright.sync_api import Error
    try:
        # Model notification delivery while a manually restarted status read is
        # still pending. Its error may arrive after the network is already online.
        # The actual CDP/WebKit disconnect is independently exercised in check().
        held=[]
        page.evaluate("() => window.dispatchEvent(new Event('offline'))")
        expect(retry).to_be_visible()
        page.route(endpoint,lambda route:held.append(route),times=1)
        retry.click()
        deadline=time.monotonic()+5
        while not held:
            assert time.monotonic()<deadline,"status request was not held"
            page.wait_for_timeout(25)
        assert picker.is_disabled()
        page.evaluate("() => window.dispatchEvent(new Event('online'))")
        try:held[0].abort("connectionreset")
        except Error:pass # Superseded browser request may already be cancelled.
        expect(picker).to_be_enabled(timeout=15000)
        expect(page.locator("#active-count")).to_have_text("0")
        started=calls()
        assert len(held)==1 and held[0].request.method=="GET"
        assert len(started)==2 and started[0]["aborted"] and started[1]["status"]==200,(started,reads)

        # A real short network outage can recover before the first GET is able
        # to reach the server. A bounded follow-up must finish without a click.
        reset_calls();failed=[]
        ctx.set_offline(True);expect(retry).to_be_visible()
        def first_reconnect(route):
            failed.append(route.request.method);route.abort("connectionreset")
        page.route(endpoint,first_reconnect,times=1)
        ctx.set_offline(False)
        expect(picker).to_be_enabled(timeout=15000)
        expect(retry).to_be_hidden()
        started=calls()
        assert failed==["GET"] and len(started)==2 and started[0]["error"] and started[1]["status"]==200,(failed,started,reads)

        # An obsolete request can complete even after cancellation. Deliver
        # its actual old inventory only after a new read has observed a write
        # from another session; it must not replace the fresh count.
        reset_calls()
        page.evaluate("""endpoint=>{
          const send=window.fetch.bind(window);let once=true;
          window.fetch=async(input,init)=>{
            if(once&&new URL(input,location.href).href===endpoint&&init?.method==='GET'){
              once=false;
              const response=await send(input,{...init,signal:undefined});
              window.previousInventory=await response.clone().json();
              await new Promise(resolve=>{window.releasePrevious=resolve;});
              window.previousDelivered=true;
              return response;
            }
            return send(input,init);
          };
        }""",endpoint)
        page.evaluate("() => window.dispatchEvent(new Event('offline'))");expect(retry).to_be_visible()
        retry.click()
        page.wait_for_function("() => typeof window.releasePrevious==='function'")
        assert page.evaluate("() => window.previousInventory.items.length")==0
        assert picker.is_disabled()
        separate=personal.Client(origin);separate.login("reconnect-generation@example.test",PASSWORD)
        created=separate.request("POST","/api/items",{"name":"另一个会话新建的档案"},expected=(201,))["item"]
        try:
            page.evaluate("() => window.dispatchEvent(new Event('online'))")
            expect(picker).to_be_enabled(timeout=15000)
            expect(page.locator("#active-count")).to_have_text("1")
            page.evaluate("() => window.releasePrevious()")
            page.wait_for_function("() => window.previousDelivered===true")
            # Flush promise continuation from the released fetch before asserting.
            page.evaluate("() => new Promise(resolve=>setTimeout(resolve,0))")
            expect(page.locator("#active-count")).to_have_text("1")
            started=calls()
            assert len(started)==2 and [c["status"] for c in started]==[200,200],(started,reads)
        finally:separate.logout()
        assert ctx.request.get(endpoint).json()["items"][0]["id"]==created["id"]
        mutations=page.evaluate("() => window.inventoryMutations")
        assert not mutations and not writes and not errors,(mutations,writes,errors)
    finally:ctx.close()
    print("PASS · reconnect replaces pending reads, retries a transient switch failure once, and ignores stale data without mutations")

def verify_late_recovery_requests(browser,origin,root,delay_root):
    source=personal.Client(origin)
    source.request("POST","/api/auth/register",{"email":"late-source@example.test","name":"合成资料","password":PASSWORD},expected=(201,))
    source.login("late-source@example.test",PASSWORD)
    iid=source.request("POST","/api/items",{"name":"合成相机"},expected=(201,))["item"]["id"]
    event={"kind":"检查","date":"2026-01-01","title":"检查镜头","notes":""}
    for _ in range(2):
        source.event(iid,event)
        source.attachment(iid,{"name":"收据.pdf","mime":"application/pdf"},PDF1)
    archive=root/"late-source.zip";personal.export_archive(source,archive);source.logout()
    ctx,page=account(browser,origin,"late-target@example.test")
    for part in ("events","attachments"):(delay_root/(part+".hold")).touch()
    # Send the native browser POST immediately; the test HTTP server buffers it
    # before processing. Only its acknowledgement is hidden from the caller.
    # Keeping an unsent multipart Request object would test browser object
    # lifetime rather than a genuinely delayed network request.
    page.evaluate("""() => {
      const send=window.fetch.bind(window),held=new Map();
      window.deliverDelayed=()=>Promise.all(held.values());
      window.fetch=async(input,init)=>{
        const url=new URL(input,location.href);
        const part=url.pathname.split('/').at(-1);
        if(init?.method==='POST' && ['events','attachments'].includes(part) && !held.has(part)){
          const pending=send(input,{...init,signal:undefined}).then(async r=>({status:r.status,body:await r.json()}),
            e=>({status:0,error:String(e)}));
          held.set(part,pending);
          throw new TypeError('Connection lost before acknowledgement');
        }
        return send(input,init);
      };
    }""")
    captures={}
    try:
        for count in range(3):
            choose_archive(page,archive);expect(page.locator("#preview-items")).to_have_text("1")
            page.locator("#confirm-restore").check();page.locator("#restore-button").click()
            if count<2:
                expect(page.locator("#backup-message")).to_contain_text("网络连接中断")
                expect(page.locator("#resume-note")).to_be_visible()
                part=("events","attachments")[count]
                deadline=time.monotonic()+20
                while not (delay_root/(part+".ready")).exists():
                    assert time.monotonic()<deadline,f"{part} not received by HTTP server"
                    page.wait_for_timeout(50)
                captures[part]=json.loads((delay_root/(part+".capture")).read_text("utf-8"))
            else:expect(page.locator("#backup-message")).to_contain_text("恢复完成")
        assert json.loads(bytes.fromhex(captures["events"]["body"]))==event
        # Prove this is a complete held upload, not a request containing an empty file.
        upload=captures["attachments"]
        message=BytesParser(policy=policy.default).parsebytes(
            ("Content-Type: "+upload["type"]+"\r\nMIME-Version: 1.0\r\n\r\n").encode("ascii")+bytes.fromhex(upload["body"]))
        assert message.is_multipart()
        parts=list(message.iter_parts())
        assert len(parts)==1 and parts[0].get_param("name",header="content-disposition")=="file"
        assert parts[0].get_content_type()=="application/pdf" and parts[0].get_payload(decode=True)==PDF1
        items=ctx.request.get(origin+"/api/items").json()["items"];assert len(items)==1
        path=origin+"/api/items/"+items[0]["id"]
        before=ctx.request.get(path).json()["item"]
        assert (len(before["events"]),len(before["attachments"]))==(2,2)
        # Even collection of outdated browser objects cannot change octets
        # already received by a proxy.
        page.request_gc()
        for part in captures:(delay_root/(part+".release")).touch()
        delivered=page.evaluate("window.deliverDelayed()")
        assert [r["status"] for r in delivered]==[201,201],delivered
        item=ctx.request.get(path).json()["item"]
        actual=(len(item["events"]),len(item["attachments"]))
        assert actual==(2,2),actual
        expected={"accepted":True,"item_id":item["id"],"updated_at":before["updated_at"],"replayed":True}
        assert all(r["body"]==expected for r in delivered),delivered
        assert item==before
        assert all(len(x["key"])==32 and x["response"]=="receipt" for x in captures.values())
        for file in item["attachments"]:
            assert ctx.request.get(path+"/attachments/"+file["id"]).body()==PDF1
    finally:
        for part in ("events","attachments"):(delay_root/(part+".release")).touch()
        ctx.close()
    print("PASS · complete delayed HTTP requests confirmed as replays; two intentional copies and unchanged revision")


def verify_compact_receipt_boundary(browser,origin,root):
    source=personal.Client(origin)
    source.request("POST","/api/auth/register",{"email":"receipt-source@example.test","name":"资料来源","password":PASSWORD},expected=(201,))
    source.login("receipt-source@example.test",PASSWORD)
    item=source.request("POST","/api/items",{"name":"长期档案"},expected=(201,))["item"]
    event={"kind":"维修","date":"2026-01-01","title":"检查镜头","notes":"实际原始说明"}
    source.event(item["id"],event);source.attachment(item["id"],{"name":"凭证.pdf","mime":"application/pdf"},PDF1)
    archive=root/"receipt-boundary.zip";personal.export_archive(source,archive);source.logout()
    ctx,page=account(browser,origin,"receipt-target@example.test")
    try:
        page.evaluate("""() => {
          const send=window.fetch.bind(window);window.receipts=[];
          window.fetch=async(input,init)=>{
            const url=new URL(input,location.href),part=url.pathname.split('/').at(-1);
            const r=await send(input,init);
            if(init?.method==='POST'&&['events','attachments'].includes(part)){
              const ack=await r.clone().json();
              window.receipts.push({part,status:r.status,request:new Headers(init.headers).get('X-Foliorill-Response'),ack});
              if(part==='events')return new Response(JSON.stringify({...ack,updated_at:'2027-02-30T00:00:00.000Z'}),{status:r.status,headers:r.headers});
            }
            return r;
          };
        }""")
        choose_archive(page,archive);expect(page.locator("#preview-items")).to_have_text("1")
        page.locator("#confirm-restore").check();page.locator("#restore-button").click()
        expect(page.locator("#backup-message")).to_contain_text("未收到完整保存回执")
        expect(page.locator("#resume-note")).to_be_visible()
        seen=page.evaluate("() => window.receipts")
        rows=ctx.request.get(origin+"/api/items").json()["items"];assert len(rows)==1
        path=origin+"/api/items/"+rows[0]["id"];current=ctx.request.get(path).json()["item"]
        assert len(current["events"])==1 and not current["attachments"]
        assert seen==[{"part":"events","status":201,"request":"receipt","ack":{"accepted":True,"item_id":current["id"],"updated_at":current["updated_at"],"replayed":False}}],seen
        assert page.evaluate("Object.values(localStorage).some(s=>s.includes('foliorill.browser-restore/1'))")
        # A server that advertises small receipts must not make the recovery
        # client read a full history instead. The actual original may already
        # have committed when its intentionally oversized reply is rejected.
        page.reload()
        page.evaluate("""() => {
          const send=window.fetch.bind(window);window.receipts=[];
          window.fetch=async(input,init)=>{
            const url=new URL(input,location.href),r=await send(input,init);
            if(init?.method==='POST'&&url.pathname.endsWith('/attachments')){
              const ack=await r.clone().json();
              window.receipts.push({status:r.status,request:new Headers(init.headers).get('X-Foliorill-Response'),ack});
              return new Response(JSON.stringify({...ack,unexpected:'x'.repeat(2048)}),{status:r.status,headers:{'Content-Type':'application/json'}});
            }
            return r;
          };
        }""")
        choose_archive(page,archive);expect(page.locator("#preview-items")).to_have_text("1")
        page.locator("#confirm-restore").check();page.locator("#restore-button").click()
        expect(page.locator("#backup-message")).to_contain_text("超过支持范围")
        expect(page.locator("#resume-note")).to_be_visible()
        stored=ctx.request.get(path).json()["item"]
        seen=page.evaluate("() => window.receipts")
        assert len(stored["events"])==1 and len(stored["attachments"])==1
        assert seen==[{"status":201,"request":"receipt","ack":{"accepted":True,"item_id":stored["id"],"updated_at":stored["updated_at"],"replayed":False}}],seen
        assert ctx.request.get(path+"/attachments/"+stored["attachments"][0]["id"]).body()==PDF1
        assert page.evaluate("Object.values(localStorage).some(s=>s.includes('foliorill.browser-restore/1'))")
        # Resume on a clean request boundary and re-read actual stored contents.
        page.reload();choose_archive(page,archive);expect(page.locator("#preview-items")).to_have_text("1")
        page.locator("#confirm-restore").check();page.locator("#restore-button").click()
        expect(page.locator("#backup-message")).to_contain_text("恢复完成")
        final=ctx.request.get(path).json()["item"]
        assert len(final["events"])==1 and all(final["events"][0][k]==v for k,v in event.items())
        assert len(final["attachments"])==1
        assert ctx.request.get(path+"/attachments/"+final["attachments"][0]["id"]).body()==PDF1
        assert not page.evaluate("Object.values(localStorage).some(s=>s.includes('foliorill.browser-restore/1'))")
    finally:ctx.close()
    print("PASS · invalid or oversized compact receipts pause recovery, preserve verified progress, and resume without duplicates")

def verify_final_snapshot(browser,origin,root):
    # The second session changes only a private field. Membership and counts
    # stay unchanged; an old detail response must not clear the recovery record.
    source=personal.Client(origin)
    source.request("POST","/api/auth/register",{"email":"snapshot-source@example.test","name":"资料来源","password":PASSWORD},expected=(201,))
    source.login("snapshot-source@example.test",PASSWORD)
    source.request("POST","/api/items",{"name":"合成相机","notes":"原始备注"},expected=(201,))
    archive=root/"final-snapshot.zip";personal.export_archive(source,archive);source.logout()
    ctx,page=account(browser,origin,"snapshot-target@example.test")
    editor=personal.Client(origin);editor.login("snapshot-target@example.test",PASSWORD)
    reads=[];changed=[]
    def intercept(route):
        response=route.fetch()
        item=response.json()["item"];reads.append(item["id"])
        if len(reads)==3:
            editor.request("PATCH","/api/items/"+item["id"],{"notes":"另一台设备的备注"})
            changed.append(item["id"])
        route.fulfill(response=response)
    import re
    path=re.compile(r"/api/items/[a-f0-9]{32}$")
    try:
        choose_archive(page,archive);expect(page.locator("#preview-items")).to_have_text("1")
        page.route(path,intercept)
        page.locator("#confirm-restore").check();page.locator("#restore-button").click()
        expect(page.locator("#backup-message")).to_contain_text("核对期间",timeout=12000)
        assert len(changed)==1 and len(editor.list_items())==1
        assert editor.detail(changed[0])["notes"]=="另一台设备的备注"
        assert page.evaluate("Object.values(localStorage).some(s=>s.includes('foliorill.browser-restore/1'))")
        page.unroute(path,intercept)
        editor.request("PATCH","/api/items/"+changed[0],{"notes":"原始备注"})
        page.reload();choose_archive(page,archive);expect(page.locator("#preview-items")).to_have_text("1")
        page.locator("#confirm-restore").check();page.locator("#restore-button").click()
        expect(page.locator("#backup-message")).to_contain_text("恢复完成",timeout=12000)
        assert len(editor.list_items())==1
        assert not page.evaluate("Object.values(localStorage).some(s=>s.includes('foliorill.browser-restore/1'))")
    finally:
        editor.logout();ctx.close()
    print("PASS · final verification detects another session editing a checked record without changing counts")

if __name__=="__main__":
    with tempfile.TemporaryDirectory() as root:
        gate=Path(root)/"inventory-slow.once"
        delay_root=Path(root)/"delayed";delay_root.mkdir()
        env={"PYTHONPATH":str(ROOT/"tests"),"FOLIORILL_BROWSER_SLOW_BODY":str(gate),
             "FOLIORILL_BROWSER_DELAYED_ROOT":str(delay_root)}
        with isolated_server(application="browser_backup:network_test_app",extra_env=env) as base,sync_playwright() as pw:
            engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
            exe=os.environ.get("CHROMIUM_EXECUTABLE" if engine=="chromium" else "WEBKIT_EXECUTABLE")
            browser=getattr(pw,engine).launch(headless=True,**({"executable_path":exe} if exe else {}))
            try:
                check(browser,base,Path(root),slow_gate=gate)
                verify_final_snapshot(browser,base,Path(root))
                verify_reconnect_status_generation(browser,base)
                verify_late_recovery_requests(browser,base,Path(root),delay_root)
                verify_compact_receipt_boundary(browser,base,Path(root))
            finally:browser.close()
