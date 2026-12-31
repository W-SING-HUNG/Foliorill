"""Real bilingual import and backup/restore entry points, retaining in-progress choices."""
from __future__ import annotations
import csv
import io
import os
from pathlib import Path
from uuid import uuid4
from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server
from browser_locale_service import check_local_text, set_text_scale, check_font_fallbacks

LOCALE_TRANSFER_VIEWPORTS=((320,900),(390,844),(568,320),(820,1180),(1440,900))


def request_language(page, lang):
    visible=[x for x in page.locator("[data-locale-select]").all() if x.is_visible()]
    if not visible:
        for toggle in page.locator("details:has([data-locale-select]) > summary").all():
            if toggle.is_visible():
                toggle.click()
                visible=[x for x in page.locator("[data-locale-select]").all() if x.is_visible()]
                if visible:break
    if visible:visible[0].select_option(lang)
    else:raise AssertionError("Workspace language control is not reachable")


def check_backup_metrics(page):
    """Rendered label lines must fit their own cell, including enlarged text."""
    page.locator(".backup-metrics dt").first.wait_for()
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
    problems=page.evaluate("""()=>{
      const labels=[...document.querySelectorAll('.backup-metrics dt,.backup-preview-metrics dt')].filter(e=>e.getClientRects().length);
      function overlaps(){return labels.flatMap(label=>{
        const range=document.createRange();range.selectNodeContents(label);
        const cell=label.getBoundingClientRect();
        return [...range.getClientRects()].filter(r=>r.left<cell.left-1.5||r.right>cell.right+1.5||r.right>innerWidth+1).map(r=>[label.textContent,cell.width,r.width]);
      })}
      const normal=overlaps();
      const styles=labels.map(label=>[label,label.style.fontSize,parseFloat(getComputedStyle(label).fontSize)]);
      for(const [label,,size] of styles)label.style.fontSize=(size*2.3)+'px';
      const enlarged=overlaps();
      for(const [label,old] of styles)label.style.fontSize=old;
      return {normal,enlarged};
    }""")
    assert not problems["normal"] and not problems["enlarged"],problems


def check_backup_panel_layout(page):
    """Visible panel headings and file controls must fit their own frames."""
    check_local_text(page,".backup-head h1,.backup-head p,.backup-head>.btn,.backup-panel-head h2,.backup-panel>p,.backup-checklist li,.backup-select strong,.backup-select small,.backup-select .btn,.backup-help summary,.backup-help p,.backup-actions .btn,#restore-button,.backup-note,.backup-preview h3,.backup-preview p,.backup-confirm,.backup-message,.backup-completed,.backup-metrics dt,.backup-metrics dd,.backup-preview-metrics dt,.backup-preview-metrics dd")
    frames=page.evaluate(r"""()=>{
      return [...document.querySelectorAll('.backup-head,.backup-panel-head,.backup-select,.backup-actions')].filter(e=>e.getClientRects().length).map(e=>{
        const box=e.getBoundingClientRect(),children=[...e.children].filter(c=>c.getClientRects().length);
        const outside=children.filter(c=>{const r=c.getBoundingClientRect();return r.left<box.left-1||r.right>box.right+1}).map(c=>[c.textContent.trim(),c.getBoundingClientRect().width]);
        return {text:e.textContent.trim().replace(/\s+/g,' '),client:e.clientWidth,scroll:e.scrollWidth,outside};
      });
    }""")
    assert frames and all(f["scroll"]<=f["client"]+1 and not f["outside"] for f in frames),frames
    lines=page.evaluate("""()=>{
      if(document.documentElement.lang!=='en'||parseFloat(getComputedStyle(document.documentElement).fontSize)>16.1)return [];
      const heading=document.querySelector('.backup-head h1'),walker=document.createTreeWalker(heading,NodeFilter.SHOW_TEXT),byLine=new Map();
      while(walker.nextNode()){
        const n=walker.currentNode;
        for(let i=0;i<n.length;i++){
          const r=document.createRange();r.setStart(n,i);r.setEnd(n,i+1);
          for(const b of r.getClientRects())if(b.width>0){const y=Math.round(b.y);byLine.set(y,(byLine.get(y)||'')+n.data[i]);}
        }
      }
      return [...byLine.values()].map(line=>line.trim());
    }""")
    assert "&" not in lines,lines
    targets=page.evaluate("""()=>{
      const touch=matchMedia('(any-pointer:coarse)').matches,issues=[];
      for(const e of document.querySelectorAll('.backup-head>.btn,#export-button,#save-backup,#restore-button,.backup-select,.backup-select .btn,.backup-help summary')){
        if(!e.getClientRects().length||e.closest('[hidden]'))continue;
        if(!touch&&e.matches('.backup-help summary'))continue;
        const r=e.getBoundingClientRect(),minimum=touch&&e.matches('#export-button,#save-backup,#restore-button')?48:44;
        if(r.width<minimum-.1||r.height<minimum-.1)issues.push([e.textContent.trim(),r.width,r.height,minimum]);
      }
      return issues;
    }""")
    assert not targets,targets


def check_backup_font_fallback(page):
    """Verify readable frames under actual available system fonts, at either text size."""
    check_font_fallbacks(page,check_backup_panel_layout,"Backup layout")


def check_import_control(page,selector):
    def measure(p):
        check_local_text(p,selector)
        dimensions=p.locator(selector).first.evaluate("""e=>{const r=e.getBoundingClientRect();return {w:r.width,h:r.height,minimum:matchMedia('(any-pointer:coarse)').matches?48:44}}""")
        assert dimensions["w"]>=dimensions["minimum"]-.1 and dimensions["h"]>=dimensions["minimum"]-.1,dimensions
    check_font_fallbacks(page,measure,"Import action")


def run(browser,origin,width,height=900):
    touch=width!=1440
    settings={"viewport":{"width":width,"height":height},"locale":"zh-CN","is_mobile":touch,
              "has_touch":touch,"reduced_motion":"reduce","accept_downloads":True}
    owner=browser.new_context(**settings)
    def register(context):
        r=context.request.post(origin+"/api/auth/register",data={"name":"Transfer owner","email":uuid4().hex+"@example.test","password":"A long transfer passphrase!"})
        assert r.ok,r.text()
    def switch(page,lang):
        request_language(page,lang)
        expect(page.locator("html")).to_have_attribute("lang",lang)
    try:
        register(owner)
        page=owner.new_page();errors=[];page.on("pageerror",lambda err:errors.append(str(err)))
        page.goto(origin+"/import")
        expect(page.locator("h1")).to_have_text("从表格导入")
        check_import_control(page,"#preview")
        raw="Item name,Category,Purchase date,Currency,Amount paid,Serial number,Notes\n相机 A,摄影设备,2026-01-02,CHF,1234.5600,S-001,原备注\nCamera B,Photography,2026-02-30,USD,8.50,S-002,original note\n未勾选 C,摄影设备,2026-03-01,EUR,3.25,S-003,not selected\n"
        page.locator("#paste").fill(raw)
        switch(page,"en")
        expect(page.locator("h1")).to_have_text("Import items")
        expect(page.locator("#paste")).to_have_value(raw)
        check_import_control(page,"#preview")
        set_text_scale(page,200)
        check_import_control(page,"#preview")
        set_text_scale(page,100)
        page.locator("#preview").click()
        expect(page.locator("#review")).to_be_visible(timeout=15000)
        expect(page.locator("#import-item-3")).to_contain_text("Camera B")
        page.locator('[data-edit-row="3"]').click()
        expect(page.locator("#edit-title")).to_have_text("Edit row 3")
        expect(page.locator('#edit-fields [name=purchased_on]')).to_have_value("2026-02-30")
        page.locator('#edit-fields [name=purchased_on]').fill("2026-02-28")
        page.locator('#edit-fields [name=notes]').fill("An unchanged free-text edit / 保留")
        page.locator('#edit-form [type=submit]').click()
        row3=page.locator("#rows tr").filter(has_text="未勾选 C")
        row3.get_by_role("checkbox").uncheck()
        expect(page.locator("#metric-selected")).to_have_text("2")
        map_before=page.locator("#map select").evaluate_all("nodes=>nodes.map(n=>n.value)")
        selected_before=page.locator("#rows input[type=checkbox]").evaluate_all("nodes=>nodes.map(n=>n.checked)")
        switch(page,"zh-CN")
        expect(page.locator("#review-title")).to_have_text("核对导入记录")
        check_import_control(page,"#save")
        assert page.locator("#map select").evaluate_all("nodes=>nodes.map(n=>n.value)")==map_before
        assert page.locator("#rows input[type=checkbox]").evaluate_all("nodes=>nodes.map(n=>n.checked)")==selected_before
        page.locator('[data-edit-row="3"]').click()
        expect(page.locator('#edit-fields [name=notes]')).to_have_value("An unchanged free-text edit / 保留")
        expect(page.locator('#edit-fields [name=purchased_on]')).to_have_value("2026-02-28")
        page.locator("#cancel-edit").click()
        switch(page,"en")
        expect(page.locator("#metric-selected")).to_have_text("2")
        check_import_control(page,"#save")
        set_text_scale(page,200)
        check_import_control(page,"#save")
        set_text_scale(page,100)
        # A real save reply remains in flight. Locale change must not clear the
        # batch key/selection or trigger a replacement request.
        page.evaluate("""()=>{
          const request=window.fetch.bind(window);
          window.fetch=async(url,options)=>{
            const response=await request(url,options);
            if(String(url).endsWith('/api/items/import')&&options?.method==='POST')
              await new Promise(resolve=>{window.releaseImport=resolve;document.body.dataset.importHeld='yes'});
            return response;
          };
        }""")
        page.locator("#save").click()
        expect(page.locator("body")).to_have_attribute("data-import-held","yes")
        request_language(page,"zh-CN")
        expect(page.locator("html")).to_have_attribute("lang","en")
        expect(page.locator("#locale-feedback")).to_contain_text("Finish the current spreadsheet")
        page.evaluate("window.releaseImport()")
        expect(page.locator("#done")).to_be_visible(timeout=20000)
        expect(page.locator("#done-title")).to_have_text("Imported 2 items")
        items=owner.request.get(origin+"/api/items").json()["items"]
        assert len(items)==2,{i["name"] for i in items}
        camera_a=next(i for i in items if i["name"]=="相机 A")
        camera_b=next(i for i in items if i["name"]=="Camera B")
        a=owner.request.get(origin+"/api/items/"+camera_a["id"]).json()["item"]
        b=owner.request.get(origin+"/api/items/"+camera_b["id"]).json()["item"]
        assert a["price"]=="1234.5600" and a["currency"]=="CHF" and a["category"]=="摄影设备",a
        assert b["purchased_on"]=="2026-02-28" and b["notes"]=="An unchanged free-text edit / 保留",b
        switch(page,"zh-CN");expect(page.locator("#done-title")).to_have_text("已导入 2 件物品")
        page.locator("#again").click();switch(page,"en")
        with page.expect_download() as csv_download:page.locator("#export-inventory").click()
        csv_data=Path(csv_download.value.path()).read_text(encoding="utf-8-sig")
        rows=list(csv.reader(io.StringIO(csv_data)))
        assert rows[0][0]=="Item name" and rows[0][-1]=="Foliorill format"
        assert len(rows)==3 and all(row[-1]=="Foliorill CSV 1" for row in rows[1:])
        # Re-open into the real import preview using the trusted exported file.
        page.locator("#file").set_input_files(str(csv_download.value.path()))
        expect(page.locator("#review")).to_be_visible(timeout=15000)
        expect(page.locator("#metric-all")).to_have_text("2")
        expect(page.locator("#metric-similar")).to_have_text("2")
        # Add a private original to the item before the backup. The binary must
        # survive restore and the language switch without changing its content.
        original=b"%PDF-1.4\n% transfer sample\n%%EOF\n"
        r=owner.request.post(origin+"/api/items/"+camera_a["id"]+"/attachments",
              multipart={"file":{"name":"凭证 original.pdf","mimeType":"application/pdf","buffer":original}})
        assert r.ok,r.text()
        page.goto(origin+"/backup")
        expect(page.locator("h1")).to_have_text("Backup & transfer")
        expect(page.locator("#export-button")).to_be_enabled(timeout=10000)
        check_backup_metrics(page)
        geometry=".backup-head h1,.backup-head>.btn,.backup-metrics dt,#export-button"
        check_local_text(page,geometry)
        check_backup_panel_layout(page)
        check_backup_font_fallback(page)
        set_text_scale(page,200)
        check_local_text(page,geometry)
        check_backup_font_fallback(page)
        page.locator("#export-button").click()
        expect(page.locator("#save-backup")).to_be_visible(timeout=30000)
        check_local_text(page,geometry+",#save-backup")
        check_backup_font_fallback(page)
        set_text_scale(page,100)
        href=page.locator("#save-backup").get_attribute("href")
        expect(page.locator("#export-summary")).to_contain_text("2 items")
        switch(page,"zh-CN")
        expect(page.locator("h1")).to_have_text("备份与迁移")
        expect(page.locator("#export-summary")).to_contain_text("2 件物品")
        check_backup_font_fallback(page)
        set_text_scale(page,200)
        check_backup_font_fallback(page)
        set_text_scale(page,100)
        assert page.locator("#save-backup").get_attribute("href")==href
        with page.expect_download() as dl:page.locator("#save-backup").click()
        backup=Path(dl.value.path())
        assert backup.stat().st_size>500
        recipient=browser.new_context(**settings)
        try:
            register(recipient)
            restore=recipient.new_page();restore_errors=[];restore.on("pageerror",lambda err:restore_errors.append(str(err)))
            restore.goto(origin+"/backup")
            expect(restore.locator("#backup-file")).to_be_enabled(timeout=10000)
            switch(restore,"en")
            restore.locator("#backup-file").set_input_files(backup)
            expect(restore.locator("#restore-preview")).to_be_visible(timeout=30000)
            expect(restore.locator("#preview-items")).to_have_text("2")
            expect(restore.locator("#preview-docs")).to_have_text("1")
            check_backup_metrics(restore)
            check_backup_font_fallback(restore)
            name=restore.locator("#selected-file").inner_text()
            restore.locator("#confirm-restore").check()
            switch(restore,"zh-CN")
            expect(restore.locator("#confirm-restore")).to_be_checked()
            assert restore.locator("#selected-file").inner_text()==name
            switch(restore,"en")
            expect(restore.locator("#confirm-restore")).to_be_checked()
            expect(restore.locator("#restore-button")).to_be_enabled()
            assert restore.locator("#selected-file").inner_text()==name
            set_text_scale(restore,200)
            check_local_text(restore,".backup-head h1,.backup-head>.btn,.backup-preview-metrics dt,#restore-button")
            check_backup_font_fallback(restore)
            restore.locator("#restore-button").click()
            expect(restore.locator("#backup-message")).to_contain_text("Restore complete",timeout=45000)
            check_backup_font_fallback(restore)
            set_text_scale(restore,100)
            switch(restore,"zh-CN")
            expect(restore.locator("#backup-message")).to_contain_text("恢复完成")
            check_backup_font_fallback(restore)
            restored=recipient.request.get(origin+"/api/items").json()["items"]
            assert len(restored)==2
            received=next(i for i in restored if i["name"]=="相机 A")
            detail=recipient.request.get(origin+"/api/items/"+received["id"]).json()["item"]
            assert detail["price"]==a["price"] and detail["category"]==a["category"]
            file=detail["attachments"][0]
            assert file["name"]=="凭证 original.pdf"
            assert recipient.request.get(origin+"/api/items/"+received["id"]+"/attachments/"+file["id"]).body()==original
            assert not restore_errors,restore_errors
        finally:recipient.close()
        assert not errors,errors
        print(f"PASS {width}: bilingual import, in-flight guard, trusted CSV, backup URL and restore selection preserved",flush=True)
    finally:owner.close()


if __name__=="__main__":
    with isolated_server() as origin,sync_playwright() as pw:
        engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
        exe=os.environ.get("WEBKIT_EXECUTABLE" if engine=="webkit" else "CHROMIUM_EXECUTABLE")
        with getattr(pw,engine).launch(**({"executable_path":exe} if exe else {})) as browser:
            for width,height in LOCALE_TRANSFER_VIEWPORTS:run(browser,origin,width,height)
