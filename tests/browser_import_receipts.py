"""Verify a lost spreadsheet-import receipt cannot cause a duplicate write."""
import os
from pathlib import Path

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


def serial_identity_roundtrip(browser, origin):
    ctx=user(browser,origin)
    page=ctx.new_page()
    page.goto(origin+"/import")
    head="物品名称,品牌,型号,购买日期,序列号"
    row="随身投影仪,山间,X,2025-06-01,"
    preview(page,"\n".join([head,row+"A-45588",row+"B-45588",row+"Ｂ‐４５５８８",row]))
    expect(page.locator("#save")).to_have_text("确认导入 2 件")
    expect(page.locator("#rows tr").nth(2)).to_contain_text("与第 3 行相似")
    expect(page.locator("#rows tr").nth(3)).to_contain_text("与第 2 行相似")
    expect(page.locator("#rows")).not_to_contain_text("A-45588")
    page.locator("#save").click()
    expect(page.locator("#done-title")).to_have_text("已导入 2 件物品")
    own=ctx.request.get(origin+"/api/items").json()["items"]
    assert len(own)==2 and all("serial" not in item for item in own)
    assert {ctx.request.get(origin+"/api/items/"+item["id"]).json()["item"]["serial"] for item in own}=={"A-45588","B-45588"}
    page.goto(origin+"/import")
    with page.expect_download() as event: page.locator("#export-inventory").click()
    content=Path(event.value.path()).read_bytes()
    file={"name":"物品清单.csv","mimeType":"text/csv","buffer":content}
    page.locator("#file").set_input_files(file)
    expect(page.locator("#summary")).to_contain_text("2 行相似")
    expect(page.locator("#save")).to_be_disabled()
    new=user(browser,origin); fresh=new.new_page()
    fresh.goto(origin+"/import"); fresh.locator("#file").set_input_files(file)
    expect(fresh.locator("#save")).to_have_text("确认导入 2 件")
    fresh.locator("#save").click()
    expect(fresh.locator("#done-title")).to_have_text("已导入 2 件物品")
    copied=new.request.get(origin+"/api/items").json()["items"]
    assert {new.request.get(origin+"/api/items/"+item["id"]).json()["item"]["serial"] for item in copied}=={"A-45588","B-45588"}
    # Cross-page references use spreadsheet row numbers, including blank rows.
    fresh.goto(origin+"/import")
    lines=["物品名称,序列号","","记录夹,Z-1234",*[f"编号 {n}," for n in range(30)],"记录夹,Z-1234"]
    preview(fresh,"\n".join(lines));fresh.locator("#next").click()
    ref=fresh.get_by_role("button",name="查看相似的第 3 行")
    expect(ref).to_be_visible();ref.focus();fresh.keyboard.press("Enter")
    expect(fresh.locator("#import-item-3")).to_be_focused()
    expect(fresh.locator("#import-item-3")).to_contain_text("第 3 行 · 尾号 1234")
    expect(fresh.locator("#rows")).not_to_contain_text("Z-1234")
    fresh.goto(origin+"/import")
    preview(fresh,"物品名称,币种,实付金额\n键盘,rmb,1280\n书架,NQQ,18\n台灯,CNY,99")
    expect(fresh.locator("#save")).to_have_text("确认导入 2 件")
    expect(fresh.locator("#rows tr").nth(1)).to_contain_text("币种不受支持")
    fresh.locator("#save").click();expect(fresh.locator("#done-title")).to_have_text("已导入 2 件物品")
    saved={r["name"]:r for r in new.request.get(origin+"/api/items").json()["items"]}
    assert saved["键盘"]["currency"]==saved["台灯"]["currency"]=="CNY" and "书架" not in saved
    new.close();ctx.close()


def large_review_rows(browser,origin):
    # Parsing a large file and remapping columns use separate worker messages.
    # Blank sheet rows still count in a reference on either side of a chunk.
    import csv,io
    titles="物品名称 分类 品牌 型号 购买日期 退货截止日 保修截止日 商家 币种 实付金额 序列号 备注 归档时间 清单格式".split()
    stream=io.StringIO();writer=csv.writer(stream);writer.writerow(titles);writer.writerow([])
    for n in range(301):
        name="样本文件夹" if n in (0,300) else f"工具 {n}"
        serial="ABC-1000" if n in (0,300) else ""
        writer.writerow([name,"","","","","","","","CNY","",serial,"纸"*200,"","Foliorill CSV 1"])
    payload=stream.getvalue().encode("utf-8")
    assert len(payload)>128*1024
    c=user(browser,origin);p=c.new_page();p.goto(origin+"/import")
    p.locator("#file").set_input_files({"name":"清单.csv","mimeType":"text/csv","buffer":payload})
    expect(p.locator("#save")).to_have_text("确认导入 300 件")
    p.locator("#mapping-details summary").click()
    p.get_by_role("combobox",name="选择「分类」的对应字段").select_option("")
    expect(p.locator("#mapping-count")).to_contain_text("1 列跳过")
    for _ in range(10):p.locator("#next").click()
    p.get_by_role("button",name="查看相似的第 3 行").click()
    expect(p.locator("#import-item-3")).to_be_focused()
    c.close()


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
            serial_identity_roundtrip(browser,origin)
            large_review_rows(browser,origin)
        finally: browser.close()
    print(f"PASS · {engine}: lost, incomplete and stalled import replies, original-batch confirmation, editable rejected rows")
