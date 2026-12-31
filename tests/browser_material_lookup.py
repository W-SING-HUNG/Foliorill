"""Find an original record or file across a private library using the actual workbench."""
from __future__ import annotations

import os
import re
import zipfile
from uuid import uuid4
from urllib.parse import unquote, unquote_plus
from playwright.sync_api import Error, expect, sync_playwright
from browser_workspace import isolated_server, screenshot
from browser_locale_service import check_local_text, set_text_scale, check_font_fallbacks

VIEWS = ((320, 568), (390, 844), (568, 320), (820, 1180), (1440, 900))
PASSWORD = "A long private material example 2027!"
ENDPOINT = "/api/items/lookup-materials"
PDF_A = b"%PDF-1.4\n% Example camera receipt A\n%%EOF\n"
PDF_B = b"%PDF-1.4\n% Example camera receipt B\n%%EOF\n"
assert len(PDF_A) == len(PDF_B) and PDF_A != PDF_B
FILE_QUERY = "NW-6137_%"
EVENT_QUERY = "workorder-8762"
NOTE_QUERY = "复位对焦导轨 focus-bridge-3950"
PAGE_QUERY = "service Q_%"
DUP_QUERY = "U73K"
DUP_NAME = "duplicate evidence U73K.pdf"
DUP_BYTES = tuple(b"%PDF-1.4\n% Correct original " + marker + b"\n%%EOF\n" for marker in (b"A",b"B",b"C",b"D"))
assert len({len(data) for data in DUP_BYTES}) == 1 and len(set(DUP_BYTES)) == 4
RANK_QUERY = "P88-group"
RANK_NAME = "Receipt for P88-group.pdf"
ROWS = "#material-results [data-material-result]"
MODE = '[data-material-mode="materials"]'
ANY_MODE = "[data-material-mode]"


def request(ctx, origin, method, path, **options):
    response = ctx.request.fetch(origin + path, method=method, **options)
    assert response.ok, (method, path, response.status, response.text()[:350])
    return response.json()


def register(ctx, origin, name):
    identity = {"name": name, "email": uuid4().hex + "@example.test", "password": PASSWORD}
    request(ctx, origin, "POST", "/api/auth/register", data=identity)
    return identity


def make_fixture(browser, origin):
    """Forty real persisted items; twelve same-model cameras; no personal data."""
    with browser.new_context() as owner, browser.new_context() as other:
        identity = register(owner, origin, "Example camera owner")
        other_identity = register(other, origin, "Other household")
        items, page_ids, active_ids, archived_ids = [], set(), set(), set()
        target_event = target_file = archive_file = None
        def item(ctx, name, merchant, number):
            return request(ctx, origin, "POST", "/api/items", data={
                "name": name, "brand": "Field", "model": "F35-S" if name == "Field 35 camera" else "Example",
                "merchant": merchant, "category": "Equipment", "purchased_on": f"2026-03-{number%28+1:02}",
                "serial": f"CLIENT-PRIVATE-{number:02}-8814", "notes": f"GENERAL-PRIVATE-{number:02}",
            })["item"]
        def event(ctx, stored, title, note="", *, date="2026-11-01"):
            output = request(ctx, origin, "POST", "/api/items/"+stored["id"]+"/events",
                             data={"title": title, "notes": note, "kind": "维修", "date": date})["item"]
            return output, next(e["id"] for e in output["events"] if e["title"] == title)
        def file(ctx, stored, name, data):
            previous = {f["id"] for f in stored["attachments"]}
            output = request(ctx, origin, "POST", "/api/items/"+stored["id"]+"/attachments",
                             multipart={"file": {"name": name, "mimeType": "application/pdf", "buffer": data}})["item"]
            added = [f["id"] for f in output["attachments"] if f["id"] not in previous]
            assert len(added)==1 and next(f for f in output["attachments"] if f["id"]==added[0])["name"]==name
            return output, added[0]
        for n in range(40):
            merchant = "North Camera" if n == 0 else "South Camera" if n == 1 else f"Equipment shop {n:02}"
            stored = item(owner, "Field 35 camera" if n < 12 else f"Household item {n:02}", merchant, n)
            if n < 34:
                stored, lookup_id = event(owner, stored, f"Service Q_% record {n:02}", date=f"2026-12-{n%28+1:02}")
                page_ids.add(lookup_id)
                (archived_ids if n in (1, 10, 33) else active_ids).add(lookup_id)
            if n == 0:
                # A record older than the first history page must still open directly.
                stored, target_event = event(owner, stored, "Lens adjustment "+EVENT_QUERY,
                                             ("Checked the mount and cleaned the housing before the next inspection. "*4)+NOTE_QUERY+"; PRIVATE-NOTE-BODY-DO-NOT-RETURN", date="2026-01-02")
                for j in range(11):
                    stored, _ = event(owner, stored, f"Later inspection {j+1:02}", date=f"2026-11-{j+1:02}")
                stored, target_file = file(owner, stored, FILE_QUERY+" invoice.pdf", PDF_A)
                stored, _ = file(owner, stored, "Personal receipt.pdf", PDF_B)
            if n == 1:
                stored, archive_file = file(owner, stored, FILE_QUERY+" invoice.pdf", PDF_B)
            if n in (1, 10, 33):
                stored = request(owner, origin, "POST", "/api/items/"+stored["id"]+"/archive",
                                 data={"archived": True, "expected_updated_at": stored["updated_at"]})["item"]
            items.append(stored)
        # A plausible near-match demonstrates literal, rather than SQL wildcard, semantics.
        _, near_match = event(owner, items[-1], "Service Qxy record 99")
        # Exact same-name originals on one item, with equal byte sizes but
        # different real contents. Keep a separate upload in another item.
        target=items[0]; duplicate_bytes={}
        for payload in DUP_BYTES[:3]:
            target, aid=file(owner,target,DUP_NAME,payload);duplicate_bytes[aid]=payload
        duplicate_ids=[d["id"] for d in target["attachments"] if d["name"]==DUP_NAME]
        # A case-variant filename remains its own exact-name group, even
        # though the ordinary material query matches case-insensitively.
        target,duplicate_case=file(owner,target,DUP_NAME[:-4].upper()+".pdf",DUP_BYTES[3])
        items[2],duplicate_other=file(owner,items[2],DUP_NAME,DUP_BYTES[3])
        # Interleave a same-item pair across more than 30 matching originals.
        # The first result page must not renumber the full same-name group.
        target,rank_first=file(owner,target,RANK_NAME,PDF_A)
        rank_ids={rank_first}
        for index in range(2,35):
            items[index],aid=file(owner,items[index],RANK_NAME,PDF_A);rank_ids.add(aid)
        target,rank_last=file(owner,target,RANK_NAME,PDF_B);rank_ids.add(rank_last)
        rank_order=[d["id"] for d in target["attachments"] if d["name"]==RANK_NAME]
        items[0]=target
        assert len(duplicate_ids)==3 and len(rank_ids)==35 and rank_order==[rank_first,rank_last]
        external = item(other, "Other household camera", "Other store", 99)
        external, external_event = event(other, external, "Other "+EVENT_QUERY, NOTE_QUERY)
        external, external_file = file(other, external, FILE_QUERY+" invoice.pdf", PDF_B)
        _, external_duplicate = file(other, external, DUP_NAME, DUP_BYTES[0])
        assert len(items) == 40 and sum(x["name"] == "Field 35 camera" for x in items) == 12
        assert len(page_ids) == 34 and target_file and target_event and archive_file
        return {"identity": identity, "other": other_identity, "target": items[0]["id"],
                "archived": items[1]["id"], "file": target_file, "archived_file": archive_file,
                "event": target_event, "page_ids": page_ids, "active_ids": active_ids,
                "archived_ids": archived_ids, "near": near_match,
                "external": {external["id"], external_event, external_file, external_duplicate},
                "duplicate_ids":duplicate_ids,"duplicate_bytes":duplicate_bytes,
                "duplicate_other":duplicate_other,"duplicate_case":duplicate_case,
                "rank_ids":rank_ids,"rank_order":rank_order}


def visible(page, selector):
    return page.locator(selector+":visible").first


def activate(control, touch):
    control.tap() if touch else control.click()


def response_for(response, query, *, offset=None):
    if not (response.url.endswith(ENDPOINT) and response.request.method == "POST"):
        return False
    data = response.request.post_data_json
    return data["query"] == query and (offset is None or data.get("offset", 0) == offset)


def response_data(response):
    assert response.status == 200, (response.status, response.text())
    assert "no-store" in response.headers.get("cache-control", ""), response.headers
    payload = response.json()
    # Every browser response is checked before trusting the matching result.
    raw = str(payload)
    for forbidden in ("PRIVATE-NOTE-BODY-DO-NOT-RETURN", "GENERAL-PRIVATE-", "CLIENT-PRIVATE-"):
        assert forbidden not in raw, (forbidden, payload)
    for entry in payload["matches"]:
        assert entry["item"].get("updated_at"), entry["item"]
    return payload


def row_ids(page):
    return set(page.locator(ROWS).evaluate_all("nodes=>nodes.map(n=>n.dataset.materialResult)"))


def wait_rows(page, expected):
    expect(page.locator(ROWS)).to_have_count(len(expected))
    assert row_ids(page) == set(expected), (row_ids(page), expected)


def start_search(page, query, touch):
    # From the visible collection query, selecting Materials is the explicit
    # search action. This is one typing action followed by one activation.
    page.locator("#q").fill(query)
    entry = visible(page, MODE)
    expect(entry).to_be_visible()
    with page.expect_response(lambda r: response_for(r, query, offset=0)) as completed:
        activate(entry, touch)
    return response_data(completed.value)


def search(page, query, *, submit_button=False, touch=False):
    field = page.locator("#q")
    field.fill(query)
    with page.expect_response(lambda r: response_for(r, query, offset=0)) as completed:
        if submit_button:
            activate(page.locator("[data-material-submit]"), touch)
        else:
            field.press("Enter")
    return response_data(completed.value)


def change_scope(page, selector, value, query):
    with page.expect_response(lambda r: response_for(r, query, offset=0)) as completed:
        page.locator(selector).select_option(value)
    return response_data(completed.value)


def page_number(page, direction, query, offset, touch):
    with page.expect_response(lambda r: response_for(r, query, offset=offset)) as completed:
        activate(page.locator(f'[data-material-page="{direction}"]'), touch)
    return response_data(completed.value)


def result(page, identity):
    return page.locator(f'{ROWS}[data-material-result="{identity}"]')


def open_result(page, item_id, material_id, kind, touch):
    target = result(page, material_id)
    target.scroll_into_view_if_needed()
    location = page.evaluate("scrollY")
    activate(target, touch)
    page.wait_for_function("id=>location.pathname==='/app'&&location.hash==='#item/'+id",arg=item_id)
    entry = page.locator(f'[data-record-entry="{material_id}"][data-record-entry-type="{kind}"]')
    expect(entry).to_be_visible()
    expect(entry).to_be_focused()
    # The focused entry must actually intersect the readable viewport.
    assert entry.evaluate("e=>{const r=e.getBoundingClientRect();return r.bottom>0&&r.top<innerHeight}"), entry.bounding_box()
    return entry, location


def return_to_results(page, query, material_id, location, touch):
    activate(page.locator(".record-topline .back"), touch)
    expect(page.locator("#q")).to_have_value(query)
    found = result(page, material_id)
    expect(found).to_be_focused()
    assert abs(page.evaluate("scrollY") - location) <= 4, (location, page.evaluate("scrollY"))


def check_geometry(page):
    selectors = ",".join(("#q", "#material-type", "#material-archive", "#material-status",
                           "#material-results [data-material-result]", "[data-material-mode]",
                           "[data-material-submit]", "[data-material-page]", "[data-material-retry]"))
    check_local_text(page, selectors)
    issues = page.evaluate("""selectors=>{
      const visible=e=>e.getClientRects().length&&!e.closest('[hidden]')&&getComputedStyle(e).visibility==='visible';
      const touch=matchMedia('(any-pointer:coarse)').matches, bad=[];
      for(const el of document.querySelectorAll(selectors)){
        if(!visible(el)||!el.matches('button,input,select,a'))continue;
        const b=el.getBoundingClientRect(),min=touch&&el.matches('[data-material-submit]')?48:44;
        if(b.width<min-.1||b.height<min-.1)bad.push([el.outerHTML.slice(0,120),b.width,b.height,min]);
      }
      for(const el of document.querySelectorAll('#material-results'))if(visible(el)&&el.scrollWidth>el.clientWidth+1)
        bad.push(['results container', el.clientWidth,el.scrollWidth]);
      return bad;
    }""", selectors)
    assert not issues, issues


def check_hits(page):
    # Actual touch/click hit-testing, not a screenshot or an overall root width alone.
    for control in page.locator("#q,#material-type,#material-archive,[data-material-submit],"+ROWS).all():
        if not control.is_visible() or control.is_disabled():
            continue
        control.scroll_into_view_if_needed()
        measured = control.evaluate("""el=>{
          const r=el.getBoundingClientRect(),top=Math.max(0,r.top),bottom=Math.min(innerHeight,r.bottom);
          const points=[[.5,.5],[.25,.5],[.75,.5],[.5,.25],[.5,.75]].map(([x,y])=>[r.left+r.width*x,top+(bottom-top)*y]);
          return {rect:[r.left,r.top,r.width,r.height],hits:points.map(([x,y])=>el.contains(document.elementFromPoint(x,y)))};
        }""")
        assert all(measured["hits"]), measured


def assert_query_privacy(page, urls, queries):
    for query in queries:
        assert all(query not in unquote(url) and query not in unquote_plus(url) for url in urls), (query, urls)
    data = page.evaluate("""()=>JSON.stringify([location.href,
       Object.entries(localStorage),Object.entries(sessionStorage),document.referrer])""")
    for query in queries:
        assert query not in data, (query, data)


def device_journey(browser, origin, fixture, width, height):
    touch = width != 1440
    zone = "Pacific/Kiritimati" if width in (320,820) else "Etc/GMT+12" if width in (390,568) else "America/Los_Angeles"
    with browser.new_context(viewport={"width":width,"height":height}, has_touch=touch, is_mobile=touch,
                             locale="zh-CN", timezone_id=zone, reduced_motion="reduce", accept_downloads=True) as context:
        request(context, origin, "POST", "/api/auth/login", data={k:fixture["identity"][k] for k in ("email","password")})
        page = context.new_page(); errors=[]; urls=[]
        page.on("pageerror", lambda error:errors.append(str(error)))
        page.on("request", lambda r: urls.append(r.url))
        page.goto(origin+"/app?lang=zh-CN")
        expect(page.locator("#q")).to_be_visible()
        # Start from a reference printed on an invoice, not a known item ID.
        data = start_search(page, FILE_QUERY, touch)
        ids = {fixture["file"], fixture["archived_file"]}
        assert {r["id"] for r in data["matches"]} == ids
        wait_rows(page, ids)
        expect(result(page, fixture["file"])).to_contain_text("North Camera")
        expect(result(page, fixture["archived_file"])).to_contain_text("South Camera")
        check_font_fallbacks(page, check_geometry, "Materials zh-CN")
        set_text_scale(page,200)
        check_font_fallbacks(page, check_geometry, "Materials zh-CN 200%")
        check_hits(page)
        set_text_scale(page,100)
        # Input -> switch to Materials -> result (three actions to exact original);
        # the fourth action downloads the actual bytes, not a generated thumbnail.
        entry, scroll = open_result(page,fixture["target"],fixture["file"],"file",touch)
        with page.expect_download() as received:
            activate(entry.locator("a[download]"), touch)
        assert received.value.path().read_bytes() == PDF_A
        assert received.value.path().read_bytes() != PDF_B
        return_to_results(page,FILE_QUERY,fixture["file"],scroll,touch)
        # Complete match scopes, including archived material from an identical model.
        change_scope(page,"#material-archive","archived",FILE_QUERY)
        wait_rows(page,{fixture["archived_file"]})
        change_scope(page,"#material-archive","active",FILE_QUERY)
        wait_rows(page,{fixture["file"]})
        change_scope(page,"#material-archive","all",FILE_QUERY)
        wait_rows(page,ids)
        # Switch language through actual locale controls, retaining the current result scope.
        from browser_locale_workspace import select_preference
        select_preference(page,"data-locale-select","en")
        expect(page.locator("html")).to_have_attribute("lang","en")
        expect(page.locator("#q")).to_have_value(FILE_QUERY)
        wait_rows(page,ids)
        check_font_fallbacks(page,check_geometry,"Materials en")
        set_text_scale(page,200)
        check_font_fallbacks(page,check_geometry,"Materials en 200%")
        check_hits(page)
        if width==390:screenshot(page,"material-lookup-mobile-en-large.png")
        set_text_scale(page,100)
        if width in (390,820,1440):screenshot(page,f"material-lookup-{width}-en.png")
        # A keyword in a private usage note locates the precise record. The
        # matching note itself does not appear in the cross-library response.
        data=search(page,NOTE_QUERY,submit_button=True,touch=touch)
        assert len(data["matches"]) == 1 and data["matches"][0]["matched_fields"] == ["notes"]
        wait_rows(page,{fixture["event"]})
        expect(page.locator("#material-results")).not_to_contain_text("PRIVATE-NOTE-BODY-DO-NOT-RETURN")
        entry, scroll = open_result(page,fixture["target"],fixture["event"],"event",touch)
        expect(entry).to_contain_text(EVENT_QUERY)
        expect(entry.locator("details.event-note-details")).to_have_attribute("open", "")
        expect(entry.locator(".event-note-body")).to_be_visible()
        expect(entry.locator(".event-note-body")).to_contain_text(NOTE_QUERY)
        return_to_results(page,NOTE_QUERY,fixture["event"],scroll,touch)
        duplicate_device(page,fixture,width,touch,zone)
        assert_query_privacy(page,urls,(FILE_QUERY,NOTE_QUERY,DUP_QUERY))
        assert not errors,errors
        print(f"PASS materials {width}x{height}: both languages, 100/200% geometry, true original bytes, private note search and exact focus",flush=True)


def duplicate_labels(ids):
    return {aid:{"number":position+1,"total":len(ids)} for position,aid in enumerate(ids)} if len(ids)>1 else {}


def duplicate_text(number, language):
    return ("同名 " if language=="zh-CN" else "Same name ")+str(number["number"])+"/"+str(number["total"])


def duplicate_matches(page, data, expected_ids, numbering, language, *, timestamps=False, zone=None):
    """Ordinals refer to the complete exact-name group in its own item."""
    wait_rows(page,expected_ids)
    assert {m["id"] for m in data["matches"]}==set(expected_ids)
    for match in data["matches"]:
        aid=match["id"];row=result(page,aid);expected=numbering.get(aid)
        assert match["duplicate"]==expected,(aid,match["duplicate"],expected)
        assert aid not in row.inner_text() and match["item"]["id"] not in row.inner_text()
        badge=row.locator(".material-duplicate")
        if not expected:
            expect(badge).to_have_count(0)
            continue
        label=duplicate_text(expected,language)
        expect(badge).to_have_text(label)
        expect(row).to_have_accessible_name(re.compile(re.escape(label)))
        if timestamps:
            time=row.locator(".material-uploaded time[datetime]")
            expect(time).to_be_visible()
            expect(row.locator(".material-uploaded")).to_contain_text("入档于" if language=="zh-CN" else "Added to library")
            measured=time.evaluate("""(el,{stamp,language,purchase})=>{
              const region=language==='zh-CN'?'zh-CN':'en-US',instant=new Date(stamp);
              const day=new Intl.DateTimeFormat(region,{year:'numeric',month:'short',day:'numeric'}).format(instant);
              const clock=new Intl.DateTimeFormat(region,{hour:'2-digit',minute:'2-digit',...(language==='zh-CN'?{hourCycle:'h23'}:{})}).format(instant);
              const offset=new Intl.DateTimeFormat('en',{timeZoneName:'shortOffset'}).formatToParts(instant).find(x=>x.type==='timeZoneName').value.replace(/^GMT/,'UTC');
              const purchaseDay=language==='zh-CN'?purchase.replaceAll('-','.'):
                new Intl.DateTimeFormat(region,{year:'numeric',month:'short',day:'numeric',calendar:'gregory',timeZone:'UTC'}).format(new Date(purchase+'T00:00:00Z'));
              return {iso:new Date(el.dateTime).getTime(),original:instant.getTime(),day,clock,offset,purchaseDay,
                text:el.textContent,owner:el.closest('[data-material-result]').innerText};
            }""",{"stamp":match["created_at"],"language":language,"purchase":match["item"]["purchased_on"]})
            assert measured["iso"]==measured["original"], measured
            for part in ("day","clock","offset"):
                assert measured[part] in measured["text"], (part,measured)
            assert measured["purchaseDay"] in measured["owner"],measured
            if zone in {"Pacific/Kiritimati","Etc/GMT+12"}:
                assert measured["offset"]==("UTC+14" if zone=="Pacific/Kiritimati" else "UTC-12"),measured


def current_duplicate_download(page, entry, number, language, payload, touch):
    label=duplicate_text(number,language)
    expect(entry.locator(".file-duplicate")).to_have_text(label)
    link=entry.locator("a[download]")
    expect(link).to_have_text(DUP_NAME)
    expect(link).to_have_accessible_name(re.compile(re.escape(label)))
    assert entry.get_attribute("data-record-entry") not in entry.inner_text()
    with page.expect_download() as received:
        activate(link,touch)
    assert received.value.path().read_bytes()==payload
    # Downloading an original does not rename or rewrite it on the server.
    assert received.value.suggested_filename==DUP_NAME,received.value.suggested_filename


def duplicate_device(page, fixture, width, touch, zone):
    from browser_locale_workspace import select_preference
    data=search(page,DUP_QUERY,submit_button=True,touch=touch)
    group=fixture["duplicate_ids"];numbering=duplicate_labels(group)
    expected=set(group)|{fixture["duplicate_other"],fixture["duplicate_case"]}
    # Search labels distinguish equal filename and equal byte size by the
    # current item's exact-name group, not by guessed contents or result order.
    owned=[m for m in data["matches"] if m["id"] in group]
    assert len(owned)==3 and len({(m["label"],m["size"],m["item"]["id"]) for m in owned})==1
    def all_geometry(p):
        check_geometry(p)
        check_local_text(p,".material-duplicate,.material-uploaded,.material-uploaded time")
    for language in ("zh-CN","en"):
        select_preference(page,"data-locale-select",language)
        expect(page.locator("html")).to_have_attribute("lang",language)
        duplicate_matches(page,data,expected,numbering,language,timestamps=True,zone=zone)
        check_font_fallbacks(page,all_geometry,"Same-name search "+language)
        set_text_scale(page,200)
        check_font_fallbacks(page,all_geometry,"Same-name search "+language+" 200%")
        check_hits(page)
        set_text_scale(page,100)
    # All viewports exercise the bilingual search; downstream item and packet
    # checks cover both languages across phones, tablet and desktop.
    language="zh-CN" if width in (320,568,820) else "en"
    if language=="zh-CN":select_preference(page,"data-locale-select",language)
    aid=group[(width//10)%len(group)];payload=fixture["duplicate_bytes"][aid]
    entry,scroll=open_result(page,fixture["target"],aid,"file",touch)
    current_duplicate_download(page,entry,numbering[aid],language,payload,touch)
    # Confirming which receipt would be removed must preserve the same
    # visible ordinal and exact original identity. Cancel without making a
    # deletion request or losing any file from the item.
    file_rows=page.locator('[data-record-entry-type="file"]')
    before=set(file_rows.evaluate_all("rows=>rows.map(r=>r.dataset.recordEntry)"))
    deletion=[]
    def deleted_request(req):
        if req.method=="DELETE":deletion.append(req.url)
    page.on("request",deleted_request)
    remove=entry.locator('[data-act="delete-file"]')
    expect(remove).to_have_accessible_name(re.compile(re.escape(duplicate_text(numbering[aid],language))))
    assert remove.get_attribute("data-id")==aid
    activate(remove,touch)
    dialog=page.locator("#dialog");expect(dialog).to_be_visible()
    expect(dialog).to_contain_text(DUP_NAME)
    expect(dialog).to_contain_text(duplicate_text(numbering[aid],language))
    activate(dialog.locator('.dfoot [data-act="close"]'),touch)
    expect(dialog).not_to_be_visible()
    expect(entry.locator(".file-duplicate")).to_have_text(duplicate_text(numbering[aid],language))
    assert set(file_rows.evaluate_all("rows=>rows.map(r=>r.dataset.recordEntry)"))==before and not deletion
    page.remove_listener("request",deleted_request)
    set_text_scale(page,200)
    # The same unfiltered history is also present in the item record.
    # Its own paginator must fit its panel, even if the document root fits.
    expect(page.locator("#events .record-search-pages")).to_be_visible()
    check_local_text(page,".file-duplicate,#events,#events .record-search-pages,#events .record-search-pages button,#events .record-search-pages span")
    widths=page.locator("#events .record-search-pages").evaluate("e=>[e.clientWidth,e.scrollWidth]")
    assert widths[1]<=widths[0]+1,widths
    set_text_scale(page,100)
    return_to_results(page,DUP_QUERY,aid,scroll,touch)
    open_result(page,fixture["target"],aid,"file",touch)
    activate(page.locator('a[href="#case/'+fixture["target"]+'"]'),touch)
    editor=page.locator("#case-editor");expect(editor).to_be_visible()
    row=editor.locator('.case-file-choice:has(input[name="attachment_ids"][value="'+aid+'"])')
    expect(row).to_contain_text(duplicate_text(numbering[aid],language))
    checkbox=row.get_by_role("checkbox");peek=row.get_by_role("button")
    expect(checkbox).not_to_be_checked()
    expect(peek).to_have_accessible_name(re.compile(re.escape(duplicate_text(numbering[aid],language))))
    with page.expect_download() as inspected:activate(peek,touch)
    assert inspected.value.path().read_bytes()==payload
    expect(checkbox).not_to_be_checked()
    checkbox.check()
    set_text_scale(page,200)
    # The history has more than one visible page, unlike a filtered single
    # match. The pagination's own text and targets must fit, not merely the
    # outer editor. Paging history must keep the exact chosen original.
    page_controls=editor.locator(".record-search-pages")
    expect(page_controls).to_be_visible()
    selectors=".case-section,.case-file-choice,.case-peek,.record-search-pages,.record-search-pages button,.record-search-pages span"
    check_local_text(page,selectors)
    for control in page_controls.locator("button").all():
        bounds=control.bounding_box();minimum=48 if touch else 44
        assert bounds and bounds["height"]>=minimum-.1 and bounds["width"]>=minimum-.1,bounds
    activate(page_controls.locator('[data-record-page="1"]'),touch)
    expect(page_controls.locator('[data-record-page="-1"]')).to_be_enabled()
    expect(checkbox).to_be_checked()
    check_local_text(page,selectors)
    activate(page_controls.locator('[data-record-page="-1"]'),touch)
    expect(checkbox).to_be_checked()
    set_text_scale(page,100)
    editor.locator("#case-description").fill("Confirm the selected original for the current repair.")
    assert editor.locator('input[name="attachment_ids"]:checked').count()==1
    if width<800:activate(page.locator('.case-small-nav [data-view-to="proof"]'),touch)
    with page.expect_download() as exported:activate(page.locator('[data-case="download"]'),touch)
    with zipfile.ZipFile(exported.value.path()) as archive:
        files=[name for name in archive.namelist() if name.startswith("files/")]
        assert len(files)==1 and archive.read(files[0])==payload,files
        summary=archive.read("request.txt").decode();assert aid not in summary and duplicate_text(numbering[aid],language) not in summary
    print(f"PASS same-name originals {width}: unique current labels, local time, precise item and packet download",flush=True)


def duplicate_mutation(page,browser,origin,fixture):
    # The two target files are on distinct pages; neither page is allowed to
    # invent its own group count or include matches from unrelated items.
    first=start_search(page,RANK_QUERY,True)
    first_ids={m["id"] for m in first["matches"]};rank=fixture["rank_order"]
    assert len(first_ids)==30 and rank[1] in first_ids and rank[0] not in first_ids
    assert first["next_offset"]==30
    duplicate_matches(page,first,first_ids,duplicate_labels(rank),"zh-CN")
    second=page_number(page,"next",RANK_QUERY,30,True)
    second_ids={m["id"] for m in second["matches"]}
    assert len(second_ids)==5 and rank[0] in second_ids and rank[1] not in second_ids
    assert not first_ids&second_ids and first_ids|second_ids==fixture["rank_ids"]
    duplicate_matches(page,second,second_ids,duplicate_labels(rank),"zh-CN")
    data=search(page,DUP_QUERY,submit_button=True,touch=True)
    group=fixture["duplicate_ids"][:];other_id=fixture["duplicate_other"];variant=fixture["duplicate_case"]
    duplicate_matches(page,data,set(group)|{other_id,variant},duplicate_labels(group),"zh-CN")
    # A malformed or incomplete duplicate description must not draw a false
    # number on a valid original. Retry uses an unmodified real response.
    for broken in (True,False):
        def corrupt(route):
            response=route.fetch();payload=response.json()
            victim=next(m for m in payload["matches"] if m["id"] in group)
            if broken:victim["duplicate"]={"number":3,"total":2}
            else:del victim["duplicate"]
            route.fulfill(response=response,json=payload)
        page.route("**"+ENDPOINT,corrupt)
        page.locator("#q").press("Enter")
        expect(page.locator("[data-material-retry]")).to_be_visible()
        wait_rows(page,set())
        page.unroute("**"+ENDPOINT,corrupt)
        with page.expect_response(lambda r:response_for(r,DUP_QUERY,offset=0)) as repaired:
            activate(page.locator("[data-material-retry]"),True)
        duplicate_matches(page,response_data(repaired.value),set(group)|{other_id,variant},duplicate_labels(group),"zh-CN")
    deleted,surviving=group[:2]
    path="/api/items/"+fixture["target"]
    def ids_in(item):return [f["id"] for f in item["attachments"] if f["name"]==DUP_NAME]
    def stale_visit(payload,order):
        entry,_=open_result(page,fixture["target"],surviving,"file",True)
        current_duplicate_download(page,entry,duplicate_labels(order)[surviving],"zh-CN",payload,True)
        expect(page.locator(".material-source-note")).to_contain_text("资料已更新")
        activate(page.locator(".record-topline .back"),True)
        expect(page.locator("#q")).to_have_value(DUP_QUERY)
        # All sibling numbers from the old item revision have become stale.
        # The unrelated item remains available; the old number must not move
        # the user's focus or selection to some other original.
        wait_rows(page,{other_id})
        expect(page.locator("#material-results .material-notice")).to_contain_text("该物品档案已变更")
        expect(page.locator("[data-material-retry]")).to_be_visible()
        with page.expect_response(lambda r:response_for(r,DUP_QUERY,offset=0)) as completed:
            activate(page.locator("[data-material-retry]"),True)
        fresh=response_data(completed.value)
        duplicate_matches(page,fresh,set(order)|{other_id,variant},duplicate_labels(order),"zh-CN")
    with browser.new_context() as parallel:
        request(parallel,origin,"POST","/api/auth/login",data={k:fixture["identity"][k] for k in ("email","password")})
        live=request(parallel,origin,"GET",path)["item"]
        assert ids_in(live)==group
        removed=request(parallel,origin,"DELETE",path+"/attachments/"+deleted)["item"]
        order=ids_in(removed);assert order==group[1:]
        stale_visit(fixture["duplicate_bytes"][surviving],order)
        uploaded=request(parallel,origin,"POST",path+"/attachments",multipart={"file":
            {"name":DUP_NAME,"mimeType":"application/pdf","buffer":DUP_BYTES[3]}})["item"]
        extended=ids_in(uploaded);assert len(extended)==3 and extended[:2]==order
        stale_visit(fixture["duplicate_bytes"][surviving],extended)
        archived=request(parallel,origin,"POST",path+"/archive",data={"archived":True,"expected_updated_at":uploaded["updated_at"]})["item"]
        assert ids_in(archived)==extended
        scoped=change_scope(page,"#material-archive","archived",DUP_QUERY)
        duplicate_matches(page,scoped,set(extended)|{variant},duplicate_labels(extended),"zh-CN")
        active=change_scope(page,"#material-archive","active",DUP_QUERY)
        duplicate_matches(page,active,{other_id},{},"zh-CN")
        restored=request(parallel,origin,"POST",path+"/archive",data={"archived":False,"expected_updated_at":archived["updated_at"]})["item"]
        assert ids_in(restored)==extended
        fresh=search(page,DUP_QUERY,submit_button=True,touch=True)
        duplicate_matches(page,fresh,set(extended)|{other_id,variant},duplicate_labels(extended),"zh-CN")
        # Archive transitions have not changed the originals or their current
        # ordering. Byte equality is checked after the real round trip.
        for aid in extended:
            response=parallel.request.get(origin+path+"/attachments/"+aid);assert response.ok
            payload=fixture["duplicate_bytes"].get(aid,DUP_BYTES[3]);assert response.body()==payload
    activate(page.locator('[data-material-mode="collection"]'),True)
    print("PASS same-name originals: complete group across pages, old group invalidation, delete/add and archive identity",flush=True)


def sign_in_after_logout(account,ctx,origin,other_email,other_password):
    # The sign-out action navigates this tab to login itself. The other
    # tab's invalidation can precede that navigation completing.
    account.wait_for_url(origin+"/login",wait_until="load")
    expect(account.locator("#auth-app")).to_have_attribute("aria-busy","false")
    form=account.locator("#gate-form")
    expect(form).to_be_visible()
    email=form.get_by_label("邮箱",exact=True)
    password=form.get_by_label("密码",exact=True)
    expect(email).to_be_editable();expect(password).to_be_editable()
    assert ctx.request.get(origin+"/api/auth/me").status==401
    email.fill(other_email);password.fill(other_password)
    with account.expect_response(lambda r:r.request.method=="POST" and r.url==origin+"/api/auth/login") as signed_in:
        form.get_by_role("button",name="登录",exact=True).click()
    assert signed_in.value.status==200
    expect(account.get_by_role("heading",name="我的物品",exact=True)).to_be_visible()
    assert ctx.request.get(origin+"/api/auth/me").json()["user"]["email"]==other_email


def pagination_privacy(browser, origin, fixture):
    with browser.new_context(viewport={"width":390,"height":844},has_touch=True,is_mobile=True,
                             locale="zh-CN",reduced_motion="reduce") as ctx:
        request(ctx,origin,"POST","/api/auth/login",data={k:fixture["identity"][k] for k in ("email","password")})
        page=ctx.new_page(); urls=[]; sent=[]; errors=[]
        page.on("pageerror",lambda error:errors.append(str(error)))
        page.on("request",lambda r:urls.append(r.url))
        page.on("request",lambda r:sent.append(r.post_data_json) if r.method=="POST" and r.url.endswith(ENDPOINT) else None)
        page.goto(origin+"/app?lang=zh-CN")
        expect(page.locator("#q")).to_be_visible()
        first=start_search(page,PAGE_QUERY,True)
        a={r["id"] for r in first["matches"]};wait_rows(page,a)
        assert len(a)==30 and first["next_offset"]==30
        second=page_number(page,"next",PAGE_QUERY,30,True)
        b={r["id"] for r in second["matches"]};wait_rows(page,b)
        assert len(b)==4 and not a&b and a|b==fixture["page_ids"] and second["next_offset"] is None
        page_number(page,"prev",PAGE_QUERY,0,True);wait_rows(page,a)
        change_scope(page,"#material-type","attachment",PAGE_QUERY);wait_rows(page,set())
        expect(page.locator("#material-status")).to_be_visible()
        change_scope(page,"#material-type","event",PAGE_QUERY);wait_rows(page,a)
        active=change_scope(page,"#material-archive","active",PAGE_QUERY)
        active_set={m["id"] for m in active["matches"]};wait_rows(page,active_set)
        assert active_set<=fixture["active_ids"] and len(active_set)==30 and active["next_offset"]==30
        rest=page_number(page,"next",PAGE_QUERY,30,True)
        assert active_set|{m["id"] for m in rest["matches"]}==fixture["active_ids"]
        change_scope(page,"#material-archive","archived",PAGE_QUERY);wait_rows(page,fixture["archived_ids"])
        change_scope(page,"#material-archive","all",PAGE_QUERY);wait_rows(page,a)
        # Real browser composition events model the input lifecycle before an
        # accepted Enter. Physical IME software is not part of this fixture.
        field=page.locator("#q");before=len(sent)
        field.dispatch_event("compositionstart",{"data":""})
        field.fill(EVENT_QUERY)
        field.dispatch_event("keydown",{"key":"Enter","code":"Enter","isComposing":True,"keyCode":229})
        page.evaluate("new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)))")
        assert len(sent)==before,("IME submitted an unfinished query",sent[before:])
        field.dispatch_event("compositionend",{"data":EVENT_QUERY})
        with page.expect_response(lambda r:response_for(r,EVENT_QUERY,offset=0)):
            field.press("Enter")
        wait_rows(page,{fixture["event"]})
        before=len(sent)
        field.fill("one two three four five six seven");field.press("Enter")
        expect(page.locator("#material-status")).to_contain_text("6 个关键词")
        assert len(sent)==before,("Invalid query was submitted",sent[before:])
        search(page,EVENT_QUERY,submit_button=True,touch=True);wait_rows(page,{fixture["event"]})
        # Hold a real server response while submitting a newer query. Its
        # later arrival must not replace the new selection, even with 30 rows.
        held=[]; failed=[]
        def delay(route):
            if route.request.post_data_json["query"]==PAGE_QUERY:
                held.append((route,route.fetch()))
            else:route.continue_()
        page.on("requestfailed", lambda req:failed.append(req.post_data_json.get("query")) if req.method=="POST" and req.url.endswith(ENDPOINT) else None)
        page.route("**"+ENDPOINT,delay)
        field.fill(PAGE_QUERY);field.press("Enter")
        for _ in range(100):
            if held:break
            page.wait_for_timeout(30)
        assert held and held[0][1].ok
        search(page,EVENT_QUERY,submit_button=True,touch=True);wait_rows(page,{fixture["event"]})
        route,old_response=held.pop()
        try:route.fulfill(response=old_response)
        except Error:
            assert PAGE_QUERY in failed,"The old request was neither completed nor canceled"
        page.evaluate("new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)))")
        wait_rows(page,{fixture["event"]})
        page.unroute("**"+ENDPOINT,delay)
        # A real service failure can be retried using the original query.
        def unavailable(route):route.fulfill(status=503,content_type="application/json",body='{"detail":"Service unavailable"}')
        page.route("**"+ENDPOINT,unavailable)
        field.fill(EVENT_QUERY);field.press("Enter")
        expect(page.locator("[data-material-retry]")).to_be_visible()
        page.unroute("**"+ENDPOINT,unavailable)
        with page.expect_response(lambda r:response_for(r,EVENT_QUERY)):
            activate(page.locator("[data-material-retry]"),True)
        wait_rows(page,{fixture["event"]})
        assert_query_privacy(page,urls,(PAGE_QUERY,EVENT_QUERY,NOTE_QUERY,FILE_QUERY))
        # Existing serial lookup remains a different capability, independent
        # from the material-only query. No raw serial is put in URLs or matches.
        activate(page.locator('[data-material-mode="collection"]'), True)
        expect(page.locator(ROWS)).to_have_count(0)
        page.get_by_role("button",name="查序列号").click()
        serial=page.locator("#serial-query")
        serial.fill("CLIENT-PRIVATE-00-8814");serial.press("Enter")
        expect(page.locator(".serial-match")).to_have_count(1)
        page.keyboard.press("Escape")
        # The exact ID still opens the current record when only its private
        # note changed in a second real session. The old search must be marked
        # stale even though event title, type and date have not changed.
        first=start_search(page,NOTE_QUERY,True);wait_rows(page,{fixture["event"]})
        previous=first["matches"][0]["item"]["updated_at"]
        with browser.new_context() as parallel:
            request(parallel,origin,"POST","/api/auth/login",data={k:fixture["identity"][k] for k in ("email","password")})
            path="/api/items/"+fixture["target"]
            live=request(parallel,origin,"GET",path)["item"]
            assert previous==live["updated_at"]
            corrected=request(parallel,origin,"PATCH",path+"/events/"+fixture["event"],
                              headers={"If-Match":'"'+live["updated_at"]+'"'},
                              data={"notes":"Revised check: all mount tests completed."})["item"]
            assert corrected["updated_at"]!=previous
        entry,_=open_result(page,fixture["target"],fixture["event"],"event",True)
        expect(entry).to_contain_text("Revised check: all mount tests completed.")
        expect(page.locator(".material-source-note")).to_contain_text("资料已更新")
        activate(page.locator(".record-topline .back"),True)
        expect(page.locator("#q")).to_have_value(NOTE_QUERY)
        wait_rows(page,set())
        expect(page.locator("[data-material-retry]")).to_be_visible()
        with page.expect_response(lambda r:response_for(r,NOTE_QUERY)):
            activate(page.locator("[data-material-retry]"),True)
        wait_rows(page,set())
        # Return to the ordinary collection to begin the account-change test.
        activate(page.locator('[data-material-mode="collection"]'),True)
        duplicate_mutation(page,browser,origin,fixture)
        # Same browser, real sign-out and sign-in as another account while a
        # lookup is pending. Neither a late response nor stored query survives.
        start_search(page,EVENT_QUERY,True);wait_rows(page,{fixture["event"]})
        page.route("**"+ENDPOINT,delay)
        field.fill(PAGE_QUERY);field.press("Enter")
        for _ in range(100):
            if held:break
            page.wait_for_timeout(30)
        assert held
        account=ctx.new_page();account.on("pageerror",lambda error:errors.append(str(error)))
        account.goto(origin+"/account")
        with account.expect_response(lambda r:r.request.method=="POST" and r.url==origin+"/api/auth/logout") as signed_out:
            account.get_by_role("button",name="退出登录").click()
        assert signed_out.value.status==200
        expect(page.get_by_role("heading",name="请重新打开物品库")).to_be_visible()
        expect(page.locator(ROWS)).to_have_count(0)
        expect(page.locator("#q")).to_have_count(0)
        route,old_response=held.pop()
        try:route.fulfill(response=old_response)
        except Error:assert PAGE_QUERY in failed
        sign_in_after_logout(account,ctx,origin,fixture["other"]["email"],PASSWORD)
        expect(page.locator(ROWS)).to_have_count(0)
        expect(page.locator("#q")).to_have_count(0)
        page.unroute("**"+ENDPOINT,delay)
        reply=ctx.request.get(origin+"/api/items/"+fixture["target"])
        assert reply.status==404
        expect(account.locator("#q")).to_be_visible()
        start_search(account,EVENT_QUERY,True)
        expect(account.locator(ROWS)).to_have_count(1)
        assert row_ids(account)<=fixture["external"],row_ids(account)
        expect(account.locator("#material-results")).to_contain_text("Other household camera")
        own_duplicate=search(account,DUP_QUERY,submit_button=True,touch=True)
        assert len(own_duplicate["matches"])==1 and own_duplicate["matches"][0]["duplicate"] is None
        expect(account.locator(".material-duplicate")).to_have_count(0)
        assert row_ids(account)<=fixture["external"]
        assert not errors,errors
        print("PASS materials: 34 literal results, pagination/scopes, composition, stale response/retry, serial lookup, real account switch",flush=True)


def entry_position(page):
    # Separate the document's layout from the viewport's current reading
    # position; an explicitly opened short result page can clamp scrolling.
    position=page.evaluate("""()=>{const root=document.scrollingElement,card=document.querySelector('.item-card'),
      r=card?.getBoundingClientRect(),scroll=scrollY;
      return {scroll,maximum:Math.max(0,root.scrollHeight-root.clientHeight),root:root.clientHeight,
        card:r?{href:card.getAttribute('href'),top:r.top,documentTop:r.top+scroll}:null};}""")
    assert -1<=position["scroll"]<=position["maximum"]+1,position
    return position


def entry_query_focus(page):
    field=page.locator("#q");expect(field).to_be_focused()
    hit=field.evaluate("""e=>{const r=e.getBoundingClientRect(),x=r.left+r.width/2,y=r.top+r.height/2;
      return {x,y,visible:x>=0&&x<innerWidth&&y>=0&&y<innerHeight,hit:e.contains(document.elementFromPoint(x,y))};}""")
    assert hit["visible"] and hit["hit"],hit


def collection_search_entry(browser,origin,fixture):
    """Ordinary search retains its first row and a discoverable archive entry."""
    for touch in (False,True):
        with browser.new_context(locale="zh-CN",viewport={"width":390,"height":844},
                                 has_touch=touch,is_mobile=touch,reduced_motion="reduce") as ctx:
            request(ctx,origin,"POST","/api/auth/login",data={k:fixture["identity"][k] for k in ("email","password")})
            page=ctx.new_page();sent=[];errors=[]
            page.on("request",lambda r:sent.append(r.post_data_json) if r.method=="POST" and r.url.endswith(ENDPOINT) else None)
            page.on("pageerror",lambda error:errors.append(str(error)))
            page.goto(origin+"/app")
            expect(page.locator("#q")).to_be_visible()
            from browser_locale_workspace import select_preference
            for language in ("zh-CN","en"):
                if page.locator("html").get_attribute("lang")!=language:
                    select_preference(page,"data-locale-select",language)
                expect(page.locator("html")).to_have_attribute("lang",language)
                field=page.locator("#q");expect(field).to_have_value("")
                cards=page.locator(".item-card");expect(cards).to_have_count(24)
                first=cards.first.bounding_box()["y"]
                assert first<620,(language,touch,first)
                initial=entry_position(page)
                assert initial["card"] and initial["card"]["documentTop"]<620,initial
                original_field=field.element_handle()
                def entry_control(control=None):
                    if control is None:
                        expect(page.locator(MODE)).to_have_count(1)
                        control=visible(page,MODE)
                        name="查资料" if language=="zh-CN" else "Find materials"
                    else:
                        control.scroll_into_view_if_needed()
                        name="在全部档案中查找" if language=="zh-CN" else "Search all records"
                    expect(control).to_be_visible()
                    named=page.get_by_role("button",name=name,exact=True);expect(named).to_have_count(1)
                    assert control.evaluate("(el,named)=>el===named",named.element_handle())
                    check_local_text(page,"#q,"+MODE)
                    measured=control.evaluate("""e=>{const b=e.getBoundingClientRect(),points=[[.5,.5],[.25,.5],[.75,.5],[.5,.25],[.5,.75]];
                      return {box:[b.x,b.y,b.width,b.height],hits:points.map(([x,y])=>e.contains(document.elementFromPoint(b.x+x*b.width,b.y+y*b.height)))};}""")
                    assert min(measured["box"][2:])>=43.9 and all(measured["hits"]),(language,touch,measured)
                    return control
                entry_control();before=len(sent)
                # This ordinary query is local; its results must remain on the
                # same reading axis while the entry stays available. It matches
                # ten active Field 35 cameras and the separate item numbered 35.
                field.fill("Field 35");expect(cards).to_have_count(11)
                expect(field).to_be_focused();assert original_field.evaluate("el=>el===document.querySelector('#q')")
                found=cards.first.bounding_box()["y"]
                assert abs(found-first)<=1 and found<620,(language,touch,first,found)
                found_position=entry_position(page)
                assert abs(found_position["card"]["documentTop"]-initial["card"]["documentTop"])<=1 and abs(found_position["scroll"]-initial["scroll"])<=1,(initial,found_position)
                entry_control()
                field.fill("");expect(cards).to_have_count(24)
                expect(field).to_be_focused();assert original_field.evaluate("el=>el===document.querySelector('#q')")
                cleared=cards.first.bounding_box()["y"]
                assert abs(cleared-first)<=1 and cleared<620,(language,touch,first,cleared)
                cleared_position=entry_position(page)
                assert cleared_position["card"]["href"]==initial["card"]["href"] and abs(cleared_position["card"]["documentTop"]-initial["card"]["documentTop"])<=1 and abs(cleared_position["scroll"]-initial["scroll"])<=1,(initial,cleared_position)
                control=entry_control();assert len(sent)==before,sent[before:]
                # The stable entry is usable even before typing; opening it
                # with an empty query does not transmit a lookup request.
                if touch:
                    mode_origin=entry_position(page)
                    activate(control,True)
                else:
                    # Reach the permanently available button with real keyboard
                    # navigation from the focused ordinary search field. Its
                    # natural name is the actual visible label, not an alias.
                    for _ in range(24):
                        if control.evaluate("el=>el===document.activeElement"):break
                        page.keyboard.press("Shift+Tab")
                    expect(control).to_be_focused()
                    mode_origin=entry_position(page)
                    page.keyboard.press("Enter")
                expect(page.locator("#material-form")).to_be_visible()
                material_modes=page.locator(".material-lookup [data-material-mode]");expect(material_modes).to_have_count(2)
                for mode,active in (("collection","false"),("materials","true")):
                    button=page.locator(f'.material-lookup [data-material-mode="{mode}"]')
                    expect(button).to_be_visible();expect(button).to_have_attribute("aria-pressed",active)
                check_local_text(page,".material-lookup [data-material-mode]")
                expect(page.locator("#q")).to_have_value("");entry_query_focus(page)
                page.evaluate("()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)))")
                assert len(sent)==before,sent[before:]
                empty_material=entry_position(page)
                assert empty_material["card"] is None and empty_material["maximum"]<initial["maximum"],(initial,empty_material)
                # A short page may still have a little scrollable content in
                # another font. Its actual extent, not zero, bounds scrolling.
                if mode_origin["scroll"]>empty_material["maximum"]+1:
                    assert abs(empty_material["scroll"]-empty_material["maximum"])<=1,(mode_origin,empty_material)
                data=search(page,FILE_QUERY,submit_button=True,touch=touch)
                assert {m["id"] for m in data["matches"]}=={fixture["file"],fixture["archived_file"]}
                wait_rows(page,{fixture["file"],fixture["archived_file"]})
                activate(page.locator('[data-material-mode="collection"]'),touch)
                field=page.locator("#q");expect(field).to_have_value(FILE_QUERY);entry_query_focus(page)
                expect(cards).to_have_count(0)
                first_short=entry_position(page)
                assert first_short["card"] is None and first_short["maximum"]<initial["maximum"],(initial,first_short)
                # With a non-empty query that finds no ordinary item, the
                # result area has a useful contextual shortcut as well as the
                # persistent header entry. It must search the exact same text.
                expect(page.locator(MODE)).to_have_count(2)
                expect(page.locator("#material-scope "+MODE)).to_be_visible()
                shortcut=entry_control(page.locator("#results .material-empty-link"))
                assert len(sent)==before+1,sent[before:]
                with page.expect_response(lambda r:response_for(r,FILE_QUERY,offset=0)) as completed:
                    activate(shortcut,touch)
                contextual=response_data(completed.value)
                assert {m["id"] for m in contextual["matches"]}=={fixture["file"],fixture["archived_file"]}
                expect(page.locator("#q")).to_have_value(FILE_QUERY);entry_query_focus(page)
                wait_rows(page,{fixture["file"],fixture["archived_file"]})
                activate(page.locator('[data-material-mode="collection"]'),touch)
                field=page.locator("#q");expect(field).to_have_value(FILE_QUERY);entry_query_focus(page)
                assert len(sent)==before+2,sent[before:]
                second_short=entry_position(page)
                assert second_short["card"] is None and second_short["maximum"]<initial["maximum"],(initial,second_short)
                field.fill("");expect(cards).to_have_count(24);entry_query_focus(page)
                returned=cards.first.bounding_box()["y"]
                final=entry_position(page)
                # We explicitly used another query and shorter result pages.
                # Their ordinary scroll limits can move the viewport, but the
                # rebuilt collection and its original first record must not move
                # within the document. The same-query case below is different:
                # there we require the original viewport position itself.
                assert final["card"]["href"]==initial["card"]["href"],(initial,final)
                assert abs(final["card"]["documentTop"]-initial["card"]["documentTop"])<=1,(language,touch,initial,final)
                assert abs((returned-first)-(initial["scroll"]-final["scroll"]))<=1,(first,returned,initial,final)
                assert returned<620 and final["card"]["documentTop"]<620,(language,touch,final)
                entry_control();assert len(sent)==before+2,sent[before:]
                assert not errors,errors
                print(f"PASS materials entry: 390 {language} {'touch' if touch else 'pointer'}, ordinary search and clear stable, explicit archive lookup",flush=True)
    same_query_collection_return(browser,origin,fixture)


def same_query_collection_return(browser,origin,fixture):
    # An unchanged ordinary query is a different navigation contract: restore
    # the user's actual reading position, first record and loaded page extent.
    with browser.new_context(locale="zh-CN",viewport={"width":390,"height":844},
                             has_touch=False,is_mobile=False,reduced_motion="reduce") as ctx:
        request(ctx,origin,"POST","/api/auth/login",data={k:fixture["identity"][k] for k in ("email","password")})
        page=ctx.new_page();sent=[];errors=[]
        page.on("request",lambda r:sent.append(r.post_data_json) if r.method=="POST" and r.url.endswith(ENDPOINT) else None)
        page.on("pageerror",lambda error:errors.append(str(error)))
        page.goto(origin+"/app");expect(page.locator("#q")).to_be_visible()
        from browser_locale_workspace import select_preference
        for language in ("zh-CN","en"):
            if page.locator("html").get_attribute("lang")!=language:
                select_preference(page,"data-locale-select",language)
            expect(page.locator("html")).to_have_attribute("lang",language)
            for query,total in (("",37),("Field 35",11)):
                field=page.locator("#q");field.fill(query)
                cards=page.locator(".item-card");expect(cards).to_have_count(24 if not query else total)
                if not query:
                    activate(page.locator('#results [data-act="more"]'),False)
                    expect(cards).to_have_count(total)
                # Scroll with the actual pointer, rather than setting a model
                # variable or creating a scroll position in the application.
                page.mouse.move(180,450);page.mouse.wheel(0,-10000)
                page.wait_for_function("()=>scrollY<=1")
                page.mouse.wheel(0,41)
                page.wait_for_function("()=>Math.abs(scrollY-41)<=1")
                before=entry_position(page)
                assert before["card"] and before["scroll"]>1 and before["maximum"]>before["scroll"],before
                assert before["card"]["documentTop"]<620,before
                button=page.get_by_role("button",name="查资料" if language=="zh-CN" else "Find materials",exact=True)
                expect(button).to_be_visible()
                assert button.evaluate("e=>{const b=e.getBoundingClientRect();return e.contains(document.elementFromPoint(b.x+b.width/2,b.y+b.height/2));}")
                count=len(sent)
                if query:
                    with page.expect_response(lambda r:response_for(r,query,offset=0)) as completed:
                        activate(button,False)
                    response=response_data(completed.value);assert not response["matches"],response
                    wait_rows(page,set())
                else:activate(button,False)
                expect(page.locator("#material-form")).to_be_visible();expect(page.locator("#q")).to_have_value(query);entry_query_focus(page)
                page.evaluate("()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)))")
                assert len(sent)==count+bool(query),sent[count:]
                short=entry_position(page)
                assert short["card"] is None and short["maximum"]<before["scroll"]-1 and abs(short["scroll"]-short["maximum"])<=1 and before["scroll"]-short["scroll"]>1,(before,short)
                activate(page.locator('.material-lookup [data-material-mode="collection"]'),False)
                expect(page.locator("#q")).to_have_value(query);expect(cards).to_have_count(total);entry_query_focus(page)
                after=entry_position(page)
                assert after["card"]["href"]==before["card"]["href"],(before,after)
                assert abs(after["card"]["documentTop"]-before["card"]["documentTop"])<=1,(before,after)
                assert abs(after["card"]["top"]-before["card"]["top"])<=1 and abs(after["scroll"]-before["scroll"])<=1,(language,query,before,after)
                assert after["card"]["top"]<620 and after["card"]["documentTop"]<620,(before,after)
                assert len(sent)==count+bool(query),sent[count:]
                print(f"PASS materials same-query return: 390 {language}, {total} items, reading position, focus and loaded extent restored",flush=True)
            page.locator("#q").fill("");expect(page.locator(".item-card")).to_have_count(24)
            page.mouse.wheel(0,-10000);page.wait_for_function("()=>scrollY<=1")
        assert not errors,errors


def capability_fallback(browser,origin,fixture):
    with browser.new_context(locale="zh-CN",viewport={"width":390,"height":844}) as ctx:
        request(ctx,origin,"POST","/api/auth/login",data={k:fixture["identity"][k] for k in ("email","password")})
        page=ctx.new_page();requests=[]
        def former_list(route):
            response=route.fetch();data=response.json();data.get("capabilities",{}).pop("material_lookup",None)
            route.fulfill(response=response,json=data)
        page.route("**/api/items",former_list)
        page.on("request",lambda r:requests.append(r.url))
        page.goto(origin+"/app")
        field=page.locator("#q");expect(field).to_be_visible()
        cards=page.locator(".item-card");expect(cards).to_have_count(24)
        first=cards.first.bounding_box()["y"];assert first<620,first
        expect(page.locator(ANY_MODE)).to_have_count(0)
        field.fill("Field 35");expect(cards).to_have_count(11);expect(field).to_be_focused()
        found=cards.first.bounding_box()["y"];assert abs(found-first)<=1 and found<620,(first,found)
        expect(page.locator(ANY_MODE)).to_have_count(0)
        field.fill(EVENT_QUERY);expect(cards).to_have_count(0)
        expect(page.locator(ANY_MODE)).to_have_count(0)
        field.fill("");expect(cards).to_have_count(24);expect(field).to_be_focused()
        cleared=cards.first.bounding_box()["y"];assert abs(cleared-first)<=1 and cleared<620,(first,cleared)
        expect(page.locator(ANY_MODE)).to_have_count(0)
        assert not any(url.endswith(ENDPOINT) for url in requests)
        print("PASS materials: older collection capability does not present an unavailable entry",flush=True)
        # The public guide describes the actual entry and the precise fields
        # it searches, in both supported languages, with a discoverable answer.
        for language, question, phrase, shortcut in (
            ("zh-CN", "不知道凭证属于哪件物品，怎么查找？", "查资料", "在全部档案中查找"),
            ("en", "How do I find a document when I do not know its item?", "Find materials", "Search all records"),
        ):
            page.goto(origin+"/guide?lang="+language)
            expect(page.locator("html")).to_have_attribute("lang",language)
            page.locator("#guide-search").fill(question)
            answer=page.locator('details:has([data-l10n="public.guide.how.do.i.find.material.across.items"])')
            expect(answer).to_be_visible()
            expect(answer.locator("summary")).to_have_text(question)
            body=answer.locator('[data-l10n="public.guide.find.materials.across.your.library"]')
            expect(body).to_be_visible();expect(body).to_contain_text(phrase);expect(body).to_contain_text(shortcut)
            duplicate_help=answer.locator('[data-l10n="public.guide.compare.same.name.originals"]')
            expect(duplicate_help).to_be_visible()
            expect(duplicate_help).to_contain_text("同名编号" if language=="zh-CN" else "numbering")
        print("PASS materials: bilingual searchable guide",flush=True)


def run(browser, origin):
    fixture=make_fixture(browser,origin)
    collection_search_entry(browser,origin,fixture)
    for width,height in VIEWS:device_journey(browser,origin,fixture,width,height)
    pagination_privacy(browser,origin,fixture)
    capability_fallback(browser,origin,fixture)


def run_device_checks(browser):
    with isolated_server() as origin:run(browser,origin)


if __name__=="__main__":
    with sync_playwright() as pw:
        engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
        executable=os.environ.get({"chromium":"CHROMIUM_EXECUTABLE","webkit":"WEBKIT_EXECUTABLE"}[engine])
        with getattr(pw,engine).launch(**({"executable_path":executable} if executable else {})) as browser:
            run_device_checks(browser)
