"""Verify a lost spreadsheet-import receipt cannot cause a duplicate write."""
import os

from playwright.sync_api import expect, sync_playwright

from browser_import_lifecycle import user, preview
from browser_workspace import isolated_server


def collect(browser, origin, failure):
    ctx = user(browser, origin)
    page = ctx.new_page()
    page.goto(origin + "/import")
    preview(page, "物品名称\n书桌\n冰箱")
    # Both browser engines perform the real JSON POST. Only its reply to the
    # application is interrupted, after reading the actual successful response.
    page.evaluate("""mode => {
      const native = window.fetch.bind(window);
      window.sentImport = [];
      window.fetch = async (input, options={}) => {
        const reply = await native(input, options);
        if (input !== '/api/items/import') return reply;
        window.sentImport.push(JSON.parse(options.body));
        if(window.sentImport.length>1) return reply;
        const result = await reply.json();
        if(!reply.ok || result.imported!==2) throw Error('Original write did not succeed');
        if(mode==='invalid')return new Response('{"imported":2,"ids":[]}');
        if(mode==='dropped')throw new TypeError('Response lost');
        return new Response(new ReadableStream({start(stream){
          const stop=()=>stream.error(new DOMException('Test connection closed','AbortError'));
          if(options.signal.aborted)stop();else options.signal.addEventListener('abort',stop,{once:true});
        }}));
      };
    }""", failure)
    page.locator("#save").click()
    expect(page.locator("#notice")).to_contain_text("尚未收到完整回执", timeout=29000)
    expect(page.locator("#save")).to_have_text("确认原批次")
    expect(page.locator('[aria-label="导入第 3 行"]')).to_be_disabled()
    expect(page.locator('[aria-label="编辑第 2 行"]')).to_be_disabled()
    expect(page.locator("#restart")).to_be_disabled()
    expect(page.locator("#clean")).to_be_disabled()
    expect(page.locator("#map select").first).to_be_disabled()
    before = ctx.request.get(origin + "/api/items").json()["items"]
    assert sorted(i["name"] for i in before) == ["书桌", "冰箱"]
    page.locator("#save").focus()
    page.keyboard.press("Enter")
    expect(page.locator("#done-title")).to_have_text("已确认 2 件物品")
    assert page.evaluate("sentImport.length===2 && JSON.stringify(sentImport[0])===JSON.stringify(sentImport[1])")
    after = ctx.request.get(origin + "/api/items").json()["items"]
    assert {i["id"] for i in before} == {i["id"] for i in after} and len(after)==2
    ctx.close()


def interrupted_second_batch(browser, origin):
    ctx=user(browser, origin)
    page=ctx.new_page()
    page.goto(origin+"/import")
    # Less than the ordinary 256 KiB limit but large enough for two batches.
    names=[f"物品{n}" for n in range(10)]
    preview(page,"物品名称,备注\n"+"\n".join(f"{name},{'字'*6200}" for name in names))
    page.evaluate("""() => {
      const native=window.fetch.bind(window); window.receipts=[];
      window.fetch=async (path,options={})=>{
        const r=await native(path,options);
        if(path!='/api/items/import')return r;
        window.receipts.push(JSON.parse(options.body).import_id);
        if(window.receipts.length===2){await r.json();throw new TypeError('Receipt lost');}
        return r;
      };
    }""")
    page.locator("#save").click()
    expect(page.locator("#notice")).to_contain_text("已保存")
    expect(page.locator("#save")).to_have_text("确认原批次")
    page.locator("#save").click()
    expect(page.locator("#done-title")).to_have_text("已确认 10 件物品")
    assert page.evaluate("receipts.length===3 && receipts[0]!==receipts[1] && receipts[1]===receipts[2]")
    stored=ctx.request.get(origin+"/api/items").json()["items"]
    assert sorted(s["name"] for s in stored)==sorted(names)
    ctx.close()


def reject_before_write(browser, origin):
    ctx=user(browser,origin)
    page=ctx.new_page()
    page.goto(origin+"/import")
    preview(page,"物品名称\n台灯")
    page.route("**/api/items/import",lambda route:route.fulfill(status=422,json={"detail":"第 1 条：请核对字段。"}),times=1)
    page.locator("#save").click()
    expect(page.locator("#notice")).to_contain_text("此批未写入")
    expect(page.locator('[aria-label="编辑第 2 行"]')).to_be_enabled()
    expect(page.locator("#restart")).to_be_enabled()
    assert not ctx.request.get(origin+"/api/items").json()["items"]
    page.locator("#save").click()
    expect(page.locator("#done-title")).to_have_text("已导入 1 件物品")
    ctx.close()


def long_list_confirmation(browser, origin):
    ctx=user(browser,origin)
    page=ctx.new_page()
    page.goto(origin+"/import")
    preview(page,"物品名称\n"+"\n".join(f"物品 {i}" for i in range(20)))
    # Interrupt only the receipt after the server has saved every row.
    page.evaluate("""() => {
      const native=window.fetch.bind(window);
      let lost=false;
      window.fetch=async(path,options={})=>{
        const reply=await native(path,options);
        if(path==='/api/items/import'&&!lost){
          lost=true;const data=await reply.json();
          if(!reply.ok||data.imported!==20)throw Error('Original write failed');
          throw new TypeError('Receipt lost');
        }
        return reply;
      };
    }""")
    button=page.locator("#save")
    button.focus();page.keyboard.press("Enter")
    expect(button).to_have_text("确认原批次")
    expect(button).to_be_focused()
    expect(page.locator("#notice")).to_contain_text("尚未收到完整回执")
    for index,(width,height) in enumerate(((390,844),(320,568),(844,390),(820,1180),(1440,900))):
        # The first view must recover itself; do not scroll it on the test's behalf.
        if index:
            page.set_viewport_size({"width":width,"height":height})
            page.locator("#import-feedback").evaluate("el=>el.scrollIntoView({block:'start',behavior:'instant'})")
        # Check actual hit zones and full presence, not just DOM visibility.
        b=page.evaluate("""()=>{const button=document.querySelector('#save'),notice=document.querySelector('#notice');
          const a=button.getBoundingClientRect(),n=notice.getBoundingClientRect();
          return {visible:[a,n].every(r=>r.top>=0&&r.bottom<=innerHeight&&r.left>=0&&r.right<=innerWidth),
            hit:button.contains(document.elementFromPoint(a.left+a.width/2,a.top+a.height/2)),
            single:document.querySelectorAll('#save').length===1};}""")
        assert b=={"visible":True,"hit":True,"single":True},(width,height,b)
    page.keyboard.press("Enter")
    expect(page.locator("#done-title")).to_have_text("已确认 20 件物品")
    expect(page.locator("#confirm-area")).not_to_be_visible()
    assert len(ctx.request.get(origin+"/api/items").json()["items"])==20
    ctx.close()


if __name__=="__main__":
    engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
    with isolated_server() as origin, sync_playwright() as pw:
        exe=os.environ.get("CHROMIUM_EXECUTABLE") if engine=="chromium" else None
        browser=getattr(pw,engine).launch(headless=True,**({"executable_path":exe} if exe else {}))
        try:
            for mode in ("dropped","invalid","stalled"): collect(browser,origin,mode)
            interrupted_second_batch(browser,origin)
            reject_before_write(browser,origin)
            long_list_confirmation(browser,origin)
        finally: browser.close()
    print(f"PASS · {engine}: lost, incomplete and stalled import replies, original-batch confirmation, editable rejected rows")
