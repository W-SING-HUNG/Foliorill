"""A long-lived inventory reflects local dates without disturbing the current task."""
from __future__ import annotations

import os
from datetime import datetime
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from browser_workspace import isolated_server


def run(browser, origin, zone, width):
    context = browser.new_context(viewport={"width":width,"height":900}, locale="zh-CN",
                                  timezone_id=zone, reduced_motion="reduce")
    page=context.new_page()
    ctx=context.request
    def post(path, data):
        response=ctx.post(origin+path, data=data)
        assert response.ok,(response.status,response.text()[:160])
        return response.json()
    from zoneinfo import ZoneInfo
    def local(s):
        return datetime.fromisoformat(s).replace(tzinfo=ZoneInfo(zone))
    try:
        post("/api/auth/register", {"email":f"reader-{uuid4().hex}@example.test",
            "name":"林琦","password":"Ariafrost-"+uuid4().hex})
        first=post("/api/items", {"name":"原声耳机","return_until":"2027-03-13"})["item"]
        second=post("/api/items", {"name":"随身音箱","return_until":"2027-03-14","warranty_until":"2027-04-13"})["item"]
        unused=post("/api/items", {"name":"旧唱机","warranty_until":"2027-05-01"})["item"]
        update=ctx.post(origin+"/api/items/"+unused["id"]+"/archive", data={"archived":True,"expected_updated_at":unused["updated_at"]})
        assert update.ok,(update.status,update.text())
        # Leave time for slower browsers to open the calendar before the controlled day change.
        page.clock.install(time=local("2027-03-13T23:50:00"))
        page.goto(origin+"/app")
        expect(page.locator(".priority")).to_contain_text("原声耳机")
        page.locator("[data-act=calendar]").click()
        expect(page.locator(".calendar-option").first).to_contain_text("3 个截止日",timeout=2000)
        page.locator('#dialog [data-act=close]').click()
        q=page.locator("#q")
        q.fill("音箱")
        q.focus()
        page.clock.fast_forward(605_000)
        expect(page.locator(".priority")).to_contain_text("随身音箱",timeout=2000)
        expect(page.locator(".priority-count")).to_contain_text("今天")
        expect(page.locator('[data-metric=soon] .metric-number')).to_have_text("1")
        expect(q).to_be_focused(); expect(q).to_have_value("音箱")
        expect(page.locator(".item-card")).to_have_count(1)
        expect(page.locator(".item-card")).to_contain_text("退货今天截止")
        page.locator(".item-card").click()
        expect(page.locator(".deadline-stack")).to_contain_text("今天截止")
        page.locator('[data-act=edit]').click()
        field=page.locator('#dialog input[name=name]'); field.fill("随身音箱（保留草稿）")
        field.focus()
        # After a suspended tab returns, there need not have been an intervening timer.
        page.clock.set_system_time(local("2027-03-15T00:01:00"))
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        expect(page.locator(".deadline-stack")).to_contain_text("已过 1 天",timeout=2000)
        expect(page.locator(".deadline-stack")).to_contain_text("29 天后到期")
        expect(field).to_be_focused(); expect(field).to_have_value("随身音箱（保留草稿）")
        print(f"PASS · {zone}, {width}px: local midnight, active-only calendar, background return and intact draft")
    finally:
        context.close()


def change_zone_in_place(browser):
    from pathlib import Path
    import socket, ssl, subprocess, sys, tempfile, time
    from urllib.request import urlopen
    with tempfile.TemporaryDirectory(prefix="foliorill-calendar-") as tmp:
        root=Path(tmp)
        cert,key=root/"test.pem",root/"test.key"
        subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-keyout",str(key),"-out",str(cert),"-subj","/CN=localhost","-addext","subjectAltName=IP:127.0.0.1","-days","1"],capture_output=True,check=True)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        origin=f"https://127.0.0.1:{port}"
        proc=subprocess.Popen([sys.executable,"-m","uvicorn","app.main:app","--host","127.0.0.1","--port",str(port),"--ssl-keyfile",str(key),"--ssl-certfile",str(cert),"--no-access-log","--log-level","warning"],cwd=Path(__file__).resolve().parents[1],env={**os.environ,"FOLIORILL_DATA":str(root/"data"),"FOLIORILL_PUBLIC_ORIGIN":origin,"FOLIORILL_CALENDAR_SUBSCRIPTIONS":"1","FOLIORILL_SECURE_COOKIES":"1"})
        try:
            end=time.monotonic()+20
            while True:
                try:
                    with urlopen(origin+"/api/health",context=ssl.create_default_context(cafile=str(cert)),timeout=1) as r:
                        if r.status==200: break
                except OSError:
                    if time.monotonic()>end or proc.poll() is not None: raise
                    time.sleep(.1)
            ctx=browser.new_context(ignore_https_errors=True,timezone_id="America/New_York",locale="zh-CN",viewport={"width":390,"height":844})
            try:
                r=ctx.request.post(origin+"/api/auth/register",data={"name":"钟意","email":uuid4().hex+"@example.test","password":"Clouds-"+uuid4().hex});assert r.status==201
                manage=origin+"/api/calendar/subscription"
                original=ctx.request.post(manage,data={"tz_offset":-240}).json()["url"]
                page=ctx.new_page();page.goto(origin+"/app");page.locator("[data-act=calendar]").click()
                expect(page.locator(".cal-zone")).to_contain_text("固定 UTC−04:00")
                page.get_by_role("button",name="使用本设备时区").click()
                expect(page.get_by_role("dialog")).to_contain_text("原订阅链接保持不变")
                page.get_by_role("button",name="更新时区").click()
                expect(page.locator(".cal-state")).to_have_text("已开启")
                expect(page.locator(".cal-zone")).not_to_contain_text("固定 UTC")
                expect(page.locator("[data-act=calendar-zone]")).to_have_count(0)
                assert ctx.request.get(manage).json()["tz_name"]=="America/New_York"
                remaining=ctx.request.get(original)
                assert remaining.status==200 and "BEGIN:VCALENDAR" in remaining.text()
                print("PASS · HTTPS · update a live calendar region without changing the subscription address")
            finally:ctx.close()
        finally:
            proc.terminate()
            try:proc.wait(timeout=5)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()

def run_device_checks(browser):
    with isolated_server() as origin:
        for zone,width in (("Asia/Shanghai",390),("America/New_York",820),("Europe/London",1440)):
            run(browser,origin,zone,width)
    change_zone_in_place(browser)


if __name__=="__main__":
    with sync_playwright() as pw:
        engine=os.environ.get("FOLIORILL_BROWSER_ENGINE","chromium")
        exe=os.environ.get({"chromium":"CHROMIUM_EXECUTABLE","webkit":"WEBKIT_EXECUTABLE"}[engine])
        with getattr(pw,engine).launch(**({"executable_path":exe} if exe else {})) as browser:
            run_device_checks(browser)
