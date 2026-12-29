"""Real Chromium portable archive -> CLI verification -> new account -> resume."""
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import zipfile

from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("personal_archive", ROOT/"scripts/personal_archive.py")
personal=importlib.util.module_from_spec(spec);spec.loader.exec_module(personal)
PASSWORD="a long sample amber day 2035!"
PDF1=b"%PDF-1.4\n% first receipt\n%%EOF\n"
PDF2=b"%PDF-1.4\n% second receipt\n%%EOF\n"


def account(browser,origin,email):
    ctx=browser.new_context(viewport={"width":1440,"height":900},accept_downloads=True,ignore_https_errors=origin.startswith("https://"))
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


def check(browser,origin,temp):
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
    errors=[];page.on("pageerror",lambda error:errors.append(str(error)))
    page.set_viewport_size({"width":390,"height":844})
    page.locator("#backup-file").set_input_files(cli_archive)
    expect(page.locator("#restore-preview")).to_be_visible(timeout=30000)
    expect(page.locator("#preview-items")).to_have_text("2");expect(page.locator("#preview-archived")).to_have_text("1")
    page.locator("#confirm-restore").check()
    # First interruption occurs before the server receives any mutation. Dropping
    # the local empty-account checkpoint must be possible without deleting data.
    page.route("**/api/items/import",lambda route:route.abort("failed"),times=1)
    page.locator("#restore-button").click()
    expect(page.locator("#discard-checkpoint")).to_be_visible(timeout=30000)
    expect(page.locator("#discard-checkpoint")).to_be_enabled(timeout=30000)
    assert new.request.get(origin+"/api/items").json()["items"]==[]
    page.locator("#discard-checkpoint").click();expect(page.locator("#backup-message")).to_contain_text("已清除本机未开始的恢复进度")
    assert new.request.get(origin+"/api/items").json()["items"]==[]
    page.locator("#backup-file").set_input_files(cli_archive);expect(page.locator("#preview-items")).to_have_text("2")
    page.locator("#confirm-restore").check();lost=drop_once(page,"**/api/items/import")
    page.locator("#restore-button").click()
    expect(page.locator("#resume-note")).to_be_visible(timeout=30000);assert lost==[200]
    expect(page.locator("#discard-checkpoint")).to_be_hidden(timeout=30000)
    assert len(new.request.get(origin+"/api/items").json()["items"])==2
    # Re-open the page and re-select the same archive. Lose a committed attachment
    # response as well; the next resume must not create duplicate files or events.
    page.reload();expect(page.locator("#resume-note")).to_be_visible()
    page.locator("#backup-file").set_input_files(cli_archive);expect(page.locator("#preview-items")).to_have_text("2")
    page.locator("#confirm-restore").check();lost_file=drop_once(page,"**/api/items/*/attachments")
    page.locator("#restore-button").click()
    expect(page.locator("#resume-note")).to_be_visible(timeout=30000)
    expect(page.locator("#operation")).to_be_hidden(timeout=30000);assert lost_file==[201],lost_file
    state=page.evaluate("Object.values(localStorage).filter(s=>s.includes('foliorill.browser-restore/1'))")
    assert len(state)==1 and "PRIVATE-" not in state[0] and "收据.pdf" not in state[0]
    page.reload();expect(page.locator("#resume-note")).to_be_visible();page.locator("#backup-file").set_input_files(cli_archive)
    expect(page.locator("#preview-items")).to_have_text("2");page.locator("#confirm-restore").check();page.locator("#restore-button").click()
    expect(page.locator("#backup-message")).to_contain_text("恢复完成",timeout=40000)
    result=new.request.get(origin+"/api/items").json()["items"];assert len(result)==2
    archived=next(x for x in result if x["name"]==meta["name"]);assert archived["archived_at"]==meta["archived_at"]
    item=new.request.get(origin+"/api/items/"+archived["id"]).json()["item"]
    assert (item["serial"],item["notes"],item["currency"],item["price"])==(meta["serial"],meta["notes"],meta["currency"],meta["price"])
    assert len(item["events"])==2 and len(item["attachments"])==2
    assert {new.request.get(origin+"/api/items/"+archived["id"]+"/attachments/"+f["id"]).body() for f in item["attachments"]}=={PDF1,PDF2}
    assert not page.evaluate("Object.values(localStorage).some(s=>s.includes('foliorill.browser-restore/1'))")
    page.locator("#backup-file").set_input_files(archive);expect(page.locator("#preview-items")).to_have_text("2")
    expect(page.locator("#restore-button")).to_be_disabled();expect(page.locator("#target-info")).to_contain_text("当前账户已有")
    assert not errors,errors
    if os.environ.get("FOLIORILL_TEST_ARTIFACTS"):
        dest=Path(os.environ["FOLIORILL_TEST_ARTIFACTS"]);dest.mkdir(parents=True,exist_ok=True)
        page.evaluate("document.activeElement?.blur();window.scrollTo(0,0)")
        page.screenshot(path=dest/"backup-mobile.png",full_page=True,animations="disabled")
        page.set_viewport_size({"width":1440,"height":1060});page.evaluate("window.scrollTo(0,0)")
        page.screenshot(path=dest/"backup-workspace.png",full_page=False,animations="disabled")
    new.close()
    print("PASS · browser export verified by CLI, CLI deflate archive verified in browser, lost import + attachment response retry across reload, exact original bytes and duplicates, archive dates, populated target blocked, five layout widths")


if __name__=="__main__":
    with isolated_server() as base,tempfile.TemporaryDirectory() as root,sync_playwright() as pw:
        exe=os.environ.get("CHROMIUM_EXECUTABLE")
        browser=pw.chromium.launch(headless=True,**({"executable_path":exe} if exe else {}))
        try:check(browser,base,Path(root))
        finally:browser.close()
