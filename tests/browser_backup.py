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
    from app.main import app as service
    async def app(scope,receive,send):
        # Keep the earlier protocol covered by real APIs and HTTP faults.
        # Current-format capabilities are withheld on this earlier-protocol test server.
        if scope.get("type")!="http" or scope.get("method")!="GET" or scope.get("path")!="/api/items":
            return await service(scope,receive,send)
        start=None;chunks=[]
        async def older(message):
            nonlocal start
            if message["type"]=="http.response.start":start=message;return
            if message["type"]!="http.response.body":return await send(message)
            chunks.append(message.get("body",b""))
            if message.get("more_body"):return
            data=b"".join(chunks)
            if start["status"]==200:
                value=json.loads(data)
                value["capabilities"].pop("event_attachment_links",None)
                value["capabilities"].pop("restore_identity_receipts",None)
                value["capabilities"].pop("item_actions",None)
                value["capabilities"].pop("restore_action_identities",None)
                value["capabilities"].pop("archive_value_preservation",None)
                data=json.dumps(value,ensure_ascii=False,separators=(",",":")).encode()
                start={**start,"headers":[(k,v) for k,v in start["headers"] if k!=b"content-length"]+[(b"content-length",str(len(data)).encode())]}
            await send(start);await send({**message,"body":data})
        await service(scope,receive,older)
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



async def v3_test_app(scope,receive,send):
    """Earlier V3 protocol against the real service, without V4 negotiation."""
    from app.main import app
    if scope.get("type")!="http" or scope.get("method")!="GET" or scope.get("path")!="/api/items":
        return await app(scope,receive,send)
    start=None;chunks=[]
    async def earlier(message):
        nonlocal start
        if message["type"]=="http.response.start":start=message;return
        if message["type"]!="http.response.body":return await send(message)
        chunks.append(message.get("body",b""))
        if message.get("more_body"):return
        data=b"".join(chunks)
        if start["status"]==200:
            value=json.loads(data)
            for key in ("item_actions","restore_action_identities","archive_value_preservation"):value["capabilities"].pop(key,None)
            data=json.dumps(value,ensure_ascii=False,separators=(",",":")).encode()
            start={**start,"headers":[(k,v) for k,v in start["headers"] if k!=b"content-length"]+[(b"content-length",str(len(data)).encode())]}
        await send(start);await send({**message,"body":data})
    await app(scope,receive,earlier)

def account(browser,origin,email,mobile=False):
    ctx=browser.new_context(locale="zh-CN",viewport={"width":390,"height":844} if mobile else {"width":1440,"height":900},
        has_touch=mobile,is_mobile=mobile,accept_downloads=True,ignore_https_errors=origin.startswith("https://"))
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
        manifest=json.loads(z.read("manifest.json"));assert manifest["format"]==personal.PREVIOUS_FORMAT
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

def verify_linked_backup(browser,origin,root,destination=None,with_actions=False):
    """Actual browser and CLI ZIPs preserve precise same-value identities."""
    from browser_locale_service import check_local_text,set_text_scale
    from browser_locale_workspace import select_preference

    destination=destination or origin
    prefix="actions" if with_actions else "linked"
    source_email=prefix+"-browser-source@example.test"
    source_context,source_page=account(browser,origin,source_email)
    format=personal.FORMAT if with_actions else personal.LINKED_FORMAT
    if with_actions:
        # Reuse the ordinary-write fixture from the actual HTTP archive suite,
        # including a real atomic completion result and a reopened action.
        import sys
        if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
        from test_personal_archive import seed_action_graph
        seed_client=personal.Client(origin);seed_client.login(source_email,PASSWORD)
        try:seed_action_graph(seed_client)
        finally:seed_client.logout()
    else:
        payloads=(b"%PDF-1.4\n% Original A\n%%EOF\n",b"%PDF-1.4\n% Original B\n%%EOF\n")
        meta={"name":"同款相机","notes":"PRIVATE-LINKED-METADATA","archived_at":"2026-01-02T03:04:05.006Z"}
        for index in range(2):
            created=source_context.request.post(origin+"/api/items",data=meta)
            assert created.status==201,created.text()
            iid=created.json()["item"]["id"];path=origin+"/api/items/"+iid
            for data in (payloads[0],payloads[1],payloads[0]) if index==0 else (payloads[1],):
                assert source_context.request.post(path+"/attachments",multipart={"file":{"name":"同名凭证.pdf","mimeType":"application/pdf","buffer":data}}).status==201
            item=source_context.request.get(path+"?include=relationships").json()["item"]
            aids=[f["id"] for f in item["attachments"]]
            links=[[aids[0],aids[1]],[aids[2]],[aids[0],aids[1]]] if index==0 else [[aids[0]]]
            for selected in links:
                revision=source_context.request.get(path+"?include=relationships").json()["item"]["updated_at"]
                response=source_context.request.post(path+"/events",data={"kind":"维修","title":"更换组件","date":"2026-02-03",
                    "notes":"相同维修记录","attachment_ids":selected},headers={"If-Match":'"'+revision+'"'})
                assert response.status==201,response.text()
    source_page.reload();expect(source_page.locator("#archive-count")).to_have_text("1" if with_actions else "2")
    source_page.locator("#export-button").click();expect(source_page.locator("#save-backup")).to_be_visible(timeout=30000)
    expect(source_page.locator("#export-summary")).to_contain_text("凭证关联 6 项")
    if with_actions:expect(source_page.locator("#export-summary")).to_contain_text("后续事项 9 项")
    with source_page.expect_download() as download:source_page.locator("#save-backup").click()
    browser_archive=root/(prefix+"-browser.zip");download.value.save_as(browser_archive)
    expected=personal.verify_archive(browser_archive)
    assert (expected["format"],expected["items"],expected["archived"],expected["events"],expected["attachments"],expected["links"])==((format,3,1,5,5,6) if with_actions else (format,2,2,4,4,6)),expected
    if with_actions:assert [expected[k] for k in ("actions","open_actions","completed_actions","cancelled_actions")]==[9,5,3,1]
    # Both languages and all supported device classes keep the actual new
    # relationship counts and confirmation controls legible at doubled text.
    for language in ("zh-CN","en"):
        if source_page.locator("html").get_attribute("lang")!=language:
            select_preference(source_page,"data-locale-select",language)
        expect(source_page.locator("#export-summary")).to_contain_text("Document links: 6" if language=="en" else "凭证关联 6 项")
        if with_actions:expect(source_page.locator("#export-summary")).to_contain_text("Follow-ups: 9" if language=="en" else "后续事项 9 项")
        for width,height in ((320,568),(390,844),(568,320),(820,1180),(1440,900)):
            source_page.set_viewport_size({"width":width,"height":height})
            for scale in (100,200):
                set_text_scale(source_page,scale)
                check_local_text(source_page,".backup-head h1,.backup-panel-head h2,#export-button,#save-backup,#export-summary")
        set_text_scale(source_page,100)
    source_context.close()
    cli=personal.Client(origin);cli.login(source_email,PASSWORD)
    cli_archive=root/(prefix+"-cli.zip");cli_summary=personal.export_archive(cli,cli_archive);cli.logout()
    assert (cli_summary["format"],cli_summary["links"],cli_summary["events"],cli_summary["attachments"])==((format,6,5,5) if with_actions else (format,6,4,4))
    if with_actions:assert cli_summary["actions"]==9
    cli_target=personal.Client(destination);cli_email=prefix+"-cli-target@example.test"
    cli_target.request("POST","/api/auth/register",{"name":"恢复账户","email":cli_email,"password":PASSWORD},expected=(201,))
    cli_target.login(cli_email,PASSWORD)
    state=browser_archive.with_suffix(".restore.json")
    assert personal.restore_archive(cli_target,browser_archive,state,confirm=lambda _:True)==expected

    def verify_graph(archive,ordered,lookup,download):
        with personal.open_archive(archive) as z:
            manifest,_=personal._verify(z)
            for index,entry in enumerate(manifest["items"]):
                record=personal._record(z,entry,format);iid,docs,events,*action_maps=ordered[index]
                actual=lookup(iid);assert personal._meta(actual)==personal._meta(record["item"])
                assert set(docs)=={d["ref"] for d in record["attachments"]}
                assert set(events)=={e["ref"] for e in record["events"]}
                assert {d["id"] for d in actual["attachments"]}==set(docs.values())
                assert {e["id"] for e in actual["events"]}==set(events.values())
                for doc in record["attachments"]:assert download(iid,docs[doc["ref"]])==z.read(doc["entry"])
                history={e["id"]:e for e in actual["events"]}
                for e in record["events"]:
                    observed=history[events[e["ref"]]]
                    assert personal.count_key(observed)==personal.count_key(e)
                    assert set(observed["attachment_ids"])=={docs[r] for r in e["attachment_refs"]}
                if with_actions:
                    actions=action_maps[0];assert set(actions)=={a["ref"] for a in record["actions"]}
                    assert {a["id"] for a in actual["actions"]}==set(actions.values())
                    plans={a["id"]:a for a in actual["actions"]}
                    for a in record["actions"]:
                        observed=plans[actions[a["ref"]]]
                        assert {k:observed[k] for k in personal.ACTION}=={k:a[k] for k in personal.ACTION}
                        assert observed["source_event_id"]==events.get(a["source_event_ref"])
                        assert observed["completion_event_id"]==events.get(a["completion_event_ref"])
    cli_progress=json.loads(state.read_bytes());ordered=[]
    with personal.open_archive(browser_archive) as z:
        manifest,_=personal._verify(z);groups=personal.batches_for(z,manifest)
        for i,group in enumerate(groups):
            for j,(entry,_) in enumerate(group):
                iid=cli_progress["batches"][i]["ids"][j];record=personal._record(z,entry,format)
                progress=personal.identity_part(state,cli_progress,iid,cli_progress["batches"][i]["revisions"][j],record)
                assert progress["pending"] is None
                ordered.append((iid,dict(progress["docs"]),dict(progress["events"]),*([dict(progress["actions"])] if with_actions else [])))
    verify_graph(browser_archive,ordered,lambda iid:cli_target.detail(iid,relationships=True,actions=with_actions),cli_target.download)
    cli_target.logout()

    target,page=account(browser,destination,prefix+"-browser-target@example.test",mobile=True)
    page.set_viewport_size({"width":390,"height":844})
    lost=[];acknowledgements=[];errors=[]
    page.on("pageerror",lambda error:errors.append(str(error)))
    # Always send the browser's original HTTP request, including its native
    # multipart body. WebKit route.fetch may reconstruct File bodies empty.
    # Drop a response only after the genuine backend has completed its write.
    observe_fetch=r"""dropKind=>{
      const send=window.fetch.bind(window);window.linkedAcknowledgements=[];
      let dropped=false;
      window.fetch=async(input,init)=>{
        const url=new URL(typeof input==='string'?input:input.url,location.href),kind=url.pathname.split('/').at(-1);
        const response=await send(input,init);
        if(init?.method==='POST'&&url.pathname.startsWith('/api/items/')&&['import','attachments','events','actions'].includes(kind)){
          const ack=await response.clone().json(),headers=new Headers(init.headers);
          const key=kind==='import'?JSON.parse(init.body).import_id:headers.get('Idempotency-Key');
          const size=kind==='attachments'?init.body.get('file').size:null;
          const drop=response.ok&&kind===dropKind&&!dropped&&!ack.replayed;
          window.linkedAcknowledgements.push({kind,key,url:url.href,revision:headers.get('If-Match'),
            mode:headers.get('X-Foliorill-Response'),size,status:response.status,ack,dropped:drop});
          if(drop){dropped=true;throw new TypeError('Acknowledgement unavailable');}
        }
        return response;
      };
    }"""
    try:
        phases=("import","attachments","events","actions",None) if with_actions else ("import","attachments","events",None)
        for attempt,phase in enumerate(phases):
            if attempt:page.reload()
            choose_archive(page,cli_archive);expect(page.locator("#restore-preview")).to_be_visible()
            expect(page.locator("#backup-message")).to_contain_text("凭证关联 6 项")
            if with_actions:expect(page.locator("#backup-message")).to_contain_text("后续事项 9 项")
            if attempt==0:
                for language in ("zh-CN","en"):
                    if page.locator("html").get_attribute("lang")!=language:
                        select_preference(page,"data-locale-select",language)
                    expect(page.locator("#backup-message")).to_contain_text("Document links: 6" if language=="en" else "凭证关联 6 项")
                    if with_actions:expect(page.locator("#backup-message")).to_contain_text("Follow-ups: 9" if language=="en" else "后续事项 9 项")
                    for width,height in ((320,568),(390,844),(568,320),(820,1180),(1440,900)):
                        page.set_viewport_size({"width":width,"height":height})
                        for scale in (100,200):
                            set_text_scale(page,scale)
                            check_local_text(page,"#target-info,#backup-message,.backup-preview-metrics dt,#restore-button")
                page.set_viewport_size({"width":390,"height":844});set_text_scale(page,100)
                select_preference(page,"data-locale-select","zh-CN")
                expect(page.locator("#backup-message")).to_contain_text("凭证关联 6 项")
            page.evaluate(observe_fetch,phase)
            page.locator("#confirm-restore").check()
            restore=page.locator("#restore-button");expect(restore).to_be_enabled()
            bounds=restore.bounding_box();assert min(bounds["width"],bounds["height"])>=47.9,bounds
            restore.tap()
            if phase is not None:
                expect(page.locator("#backup-message")).to_contain_text("网络连接中断",timeout=30000)
                expect(page.locator("#operation")).to_be_hidden(timeout=30000)
                expect(page.locator("#resume-note")).to_be_visible(timeout=15000)
                assert page.evaluate("version=>Object.values(localStorage).some(s=>s.includes(version))","foliorill.browser-restore/3" if with_actions else "foliorill.browser-restore/2")
            else:
                expect(page.locator("#backup-message")).to_contain_text("恢复完成",timeout=45000)
                if with_actions:expect(page.locator("#backup-message")).to_contain_text("9 项后续事项")
            for entry in page.evaluate("window.linkedAcknowledgements"):
                assert entry["status"] in (200,201),entry
                if entry["kind"]!="import":
                    assert entry["mode"]=="identity" and entry["revision"],entry
                if entry["kind"]=="attachments":assert entry["size"]==(len(b"%PDF-1.4\n% A\n%%EOF\n") if with_actions else len(payloads[0])),entry
                acknowledgements.append((entry["kind"],entry["key"],entry["url"],entry["revision"],entry["ack"]))
                if entry["dropped"]:lost.append(entry["kind"])
        assert lost==list(phases[:-1]),lost
        assert not page.evaluate("Object.keys(localStorage).some(k=>k.startsWith('foliorill.backup.restore.'))")
        assert not errors,errors
        by_key={}
        for kind,key,url,rev,ack in acknowledgements:
            if key in by_key:
                old_kind,_,old_url,old_rev,old_ack=by_key[key]
                assert (kind,url,rev)==(old_kind,old_url,old_rev)
                assert ack["replayed"] and {k:v for k,v in ack.items() if k!="replayed"}=={k:v for k,v in old_ack.items() if k!="replayed"}
            else:by_key[key]=(kind,key,url,rev,ack)
        restored_ids=[iid for kind,_,_,_,ack in by_key.values() if kind=="import" for iid in ack["ids"]]
        assert len(restored_ids)==len(set(restored_ids))==(3 if with_actions else 2)
        ordered=[]
        with personal.open_archive(cli_archive) as z:
            manifest,_=personal._verify(z)
            for index,entry in enumerate(manifest["items"]):
                iid=restored_ids[index];record=personal._record(z,entry,format)
                identity=lambda kind:[ack["entry_id"] for part,_,url,_,ack in by_key.values() if part==kind and f"/api/items/{iid}/" in url]
                docs=dict(zip((d["ref"] for d in record["attachments"]),identity("attachments"),strict=True))
                events=dict(zip((e["ref"] for e in reversed(record["events"])),identity("events"),strict=True))
                actions=dict(zip((a["ref"] for a in record["actions"]),identity("actions"),strict=True)) if with_actions else None
                ordered.append((iid,docs,events,*([actions] if with_actions else [])))
        assert {r["id"] for r in target.request.get(destination+"/api/items").json()["items"]}==set(restored_ids)
        verify_graph(cli_archive,ordered,lambda iid:target.request.get(destination+"/api/items/"+iid+("?include=relationships,actions" if with_actions else "?include=relationships")).json()["item"],
            lambda iid,aid:target.request.get(destination+"/api/items/"+iid+"/attachments/"+aid).body())
    finally:target.close()
    print("PASS · V4 browser ↔ CLI, exact parent/document/event/action replay, original bytes, all action states and history links" if with_actions else "PASS · linked archive browser ↔ CLI, distinct identical originals, exact V3 parent/document/event replay and full graph",flush=True)


def verify_portable_values(browser,origin,root,destination=None):
    """Actual browser and CLI preserve private earlier-format Unicode and image bytes."""
    from PIL import Image
    from uuid import uuid4
    from browser_locale_service import check_local_text,set_text_scale
    from browser_locale_workspace import select_preference
    destination=destination or origin
    source_email="portable-browser-source@example.test"
    ctx,page=account(browser,origin,source_email,mobile=True)
    row={"name":"\ufeff旧相机","notes":"私有旧值\u0085","brand":"旧\u0085品牌","model":"A\u0897\u0323"}
    exact={"X-Foliorill-Archive-Values":"exact"}
    result=ctx.request.post(origin+"/api/items/import",data={"import_id":uuid4().hex,"require_empty":True,"rows":[row]},headers=exact)
    assert result.status==200,result.text()
    iid=result.json()["ids"][0];path=origin+"/api/items/"+iid;files={}
    for fmt,mime,ext in (("JPEG","image/jpeg","jpg"),("PNG","image/png","png"),("WEBP","image/webp","webp")):
        out=io.BytesIO();Image.new("RGB",(4,5),(32,79,105)).save(out,format=fmt)
        data=out.getvalue()+b"\x00historical trailer"
        name={"jpg":"原件.jpg","png":"Repair-🫩.png","webp":"a\u0301.webp"}[ext]
        response=ctx.request.post(path+"/attachments",multipart={"file":{"name":name,"mimeType":mime,"buffer":data}},
                                  headers={**exact,"X-Foliorill-Archive-Name":personal.archive_name_token(name),"Idempotency-Key":uuid4().hex})
        assert response.status==201,response.text()
        attachment=next(f for f in response.json()["item"]["attachments"] if f["name"]==name)
        files[name]=(data,attachment["id"])
    pdf_name="旧\u2028文件.pdf"
    pdf=PDF1
    response=ctx.request.post(path+"/attachments",multipart={"file":{"name":pdf_name,"mimeType":"application/pdf","buffer":pdf}},
                              headers={**exact,"X-Foliorill-Archive-Name":personal.archive_name_token(pdf_name),"Idempotency-Key":uuid4().hex})
    assert response.status==201,response.text()
    attachment=next(f for f in response.json()["item"]["attachments"] if f["name"]==pdf_name)
    files[pdf_name]=(pdf,attachment["id"])
    event={"kind":"\u0085检查","title":"\ufeff旧标题","notes":"旧\u0085说明 A\u0897\u0323","date":"2026-01-01"}
    for name in ("原件.jpg","a\u0301.webp"):
        detail=ctx.request.get(path).json()["item"]
        response=ctx.request.post(path+"/events?include=relationships",data={**event,"attachment_ids":[files[name][1]]},
            headers={**exact,"Idempotency-Key":uuid4().hex,"If-Match":'"'+detail["updated_at"]+'"'})
        assert response.status==201,response.text()
    titles=("A\u0897\u0323","Ạ\u0897")
    for title in titles:
        detail=ctx.request.get(path).json()["item"]
        response=ctx.request.post(path+"/actions",data={"title":title,"due_on":"2027-01-01"},
            headers={"Idempotency-Key":uuid4().hex,"If-Match":'"'+detail["updated_at"]+'"'})
        assert response.status==201,response.text()
    page.reload();expect(page.locator("#active-count")).to_have_text("1")
    page.locator("#export-button").tap();expect(page.locator("#save-backup")).to_be_visible(timeout=30000)
    expect(page.locator("#export-summary")).to_contain_text("含需新版站点原样恢复的资料")
    browser_archive=root/"portable-browser.zip"
    with page.expect_download() as downloaded:page.locator("#save-backup").tap()
    downloaded.value.save_as(browser_archive)
    inspected=personal.verify_archive(browser_archive)
    assert inspected["requires_exact_legacy"] and inspected["format"]==personal.FORMAT and inspected["attachments"]==4 and inspected["actions"]==2
    choose_archive(page,browser_archive);expect(page.locator("#restore-preview")).to_be_visible()
    expect(page.locator("#backup-message")).to_contain_text("完整性检查通过")
    # A response representing the same-sized bad original must not yield a
    # successful ZIP link or retain a previously verified download.
    corrupt_path=path+"/attachments/"+files["原件.jpg"][1]
    def broken(route):
        response=route.fetch()
        raw=response.body()
        route.fulfill(response=response,body=b"broken"+raw[6:])
    page.route(corrupt_path,broken)
    page.locator("#export-button").tap()
    expect(page.locator("#backup-message")).to_contain_text("原件.jpg",timeout=30000)
    expect(page.locator("#backup-message")).to_contain_text("旧相机")
    expect(page.locator("#save-backup")).to_be_hidden()
    page.unroute(corrupt_path,broken);ctx.close()

    cli=personal.Client(origin);cli.login(source_email,PASSWORD)
    cli_archive=root/"portable-cli.zip";assert personal.export_archive(cli,cli_archive)["requires_exact_legacy"];cli.logout()
    target,page=account(browser,destination,"portable-browser-target@example.test",mobile=True)
    # Actual older-protocol projection against the isolated server. Exact old
    # deployed runtime compatibility is tested independently as well.
    def old_cap(route):
        response=route.fetch();body=response.json();body["capabilities"].pop("archive_value_preservation",None)
        route.fulfill(response=response,json=body)
    page.route("**/api/items",old_cap);page.reload()
    choose_archive(page,cli_archive);expect(page.locator("#restore-preview")).to_be_visible()
    expect(page.locator("#target-info")).to_contain_text("升级目标站点")
    expect(page.locator("#restore-button")).to_be_disabled()
    expect(page.locator("#confirm-restore")).to_be_disabled()
    assert not page.evaluate("Object.keys(localStorage).some(k=>k.startsWith('foliorill.backup.restore.'))")
    assert target.request.get(destination+"/api/items").json()["items"]==[]
    for language in ("zh-CN","en"):
        if page.locator("html").get_attribute("lang")!=language:select_preference(page,"data-locale-select",language)
        expect(page.locator("#target-info")).to_contain_text("destination upgrade" if language=="en" else "升级目标站点")
        for width,height in ((320,568),(390,844),(568,320),(820,1180),(1440,900)):
            page.set_viewport_size({"width":width,"height":height})
            for scale in (100,200):
                set_text_scale(page,scale)
                check_local_text(page,"#target-info,#backup-message,#restore-button")
    page.unroute("**/api/items",old_cap)
    page.set_viewport_size({"width":390,"height":844});set_text_scale(page,100)
    page.reload()
    if page.locator("html").get_attribute("lang")!="zh-CN":select_preference(page,"data-locale-select","zh-CN")
    observed=[];lost=[];errors=[]
    page.on("pageerror",lambda error:errors.append(str(error)))
    try:
        for attempt,phase in enumerate(("import","attachments","events",None)):
            if attempt:page.reload()
            choose_archive(page,cli_archive);expect(page.locator("#restore-preview")).to_be_visible()
            # Capture only after the genuine fetch reaches the backend, and
            # do not reconstruct native multipart requests in WebKit.
            page.evaluate(r"""phase=>{
              const send=window.fetch.bind(window);window.portableAcks=[];let dropped=false;
              window.fetch=async(input,init)=>{
                const url=new URL(typeof input==='string'?input:input.url,location.href),kind=url.pathname.split('/').at(-1);
                const response=await send(input,init);
                if(init?.method==='POST'&&url.pathname.startsWith('/api/items/')&&['import','attachments','events'].includes(kind)){
                  const ack=await response.clone().json(),headers=new Headers(init.headers);
                  const key=kind==='import'?JSON.parse(init.body).import_id:headers.get('Idempotency-Key');
                  const drop=response.ok&&kind===phase&&!dropped&&!ack.replayed;
                  window.portableAcks.push({kind,url:url.pathname,key,revision:headers.get('If-Match'),
                    exact:headers.get('X-Foliorill-Archive-Values'),exactName:headers.get('X-Foliorill-Archive-Name'),ack,status:response.status,drop});
                  if(drop){dropped=true;throw new TypeError('Acknowledgement unavailable');}
                }return response;
              };
            }""",phase)
            page.locator("#confirm-restore").check();expect(page.locator("#restore-button")).to_be_enabled()
            page.locator("#restore-button").tap()
            if phase:
                expect(page.locator("#backup-message")).to_contain_text("网络连接中断",timeout=30000)
                expect(page.locator("#operation")).to_be_hidden()
            else:expect(page.locator("#backup-message")).to_contain_text("恢复完成",timeout=45000)
            for ack in page.evaluate("window.portableAcks"):
                assert ack["status"] in (200,201) and ack["exact"]=="exact",ack
                if ack["kind"]=="attachments":assert ack["exactName"] in {personal.archive_name_token(name) for name in files},ack
                else:assert ack["exactName"] is None,ack
                observed.append(ack)
                if ack["drop"]:lost.append(ack["kind"])
        assert lost==["import","attachments","events"],lost
        assert {x["exactName"] for x in observed if x["kind"]=="attachments"}=={personal.archive_name_token(name) for name in files}
        assert not errors,errors
        by_key={}
        for x in observed:
            if x["key"] in by_key:
                prior=by_key[x["key"]]
                assert (x["url"],x["revision"])==(prior["url"],prior["revision"])
                assert x["ack"]["replayed"] and {k:v for k,v in x["ack"].items() if k!="replayed"}=={k:v for k,v in prior["ack"].items() if k!="replayed"}
            else:by_key[x["key"]]=x
        items=target.request.get(destination+"/api/items").json()["items"];assert len(items)==1
        target_path=destination+"/api/items/"+items[0]["id"]
        restored=target.request.get(target_path+"?include=relationships,actions").json()["item"]
        assert {k:restored[k] for k in row}==row
        assert {action["title"] for action in restored["actions"]}==set(titles)
        assert [personal.count_key(e) for e in restored["events"]]==[personal.count_key(event)]*2
        docs={d["name"]:d for d in restored["attachments"]}
        assert set(docs)==set(files)
        for name,(data,_) in files.items():assert target.request.get(target_path+"/attachments/"+docs[name]["id"]).body()==data
        assert {tuple(e["attachment_ids"]) for e in restored["events"]}=={(docs["原件.jpg"]["id"],),(docs["a\u0301.webp"]["id"],)}
        assert not page.evaluate("Object.keys(localStorage).some(k=>k.startsWith('foliorill.backup.restore.'))")
    finally:target.close()
    print("PASS · browser exact historical values and original bytes, self-verification, capability preview, committed-response recovery",flush=True)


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
                with isolated_server(application="browser_backup:v3_test_app",extra_env={"PYTHONPATH":str(ROOT/"tests")}) as linked_origin:verify_linked_backup(browser,linked_origin,Path(root))
                with isolated_server() as action_origin:verify_linked_backup(browser,action_origin,Path(root),with_actions=True)
                with isolated_server() as portable_origin:verify_portable_values(browser,portable_origin,Path(root))
            finally:browser.close()
