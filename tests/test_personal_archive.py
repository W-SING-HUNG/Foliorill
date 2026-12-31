"""Private account archive and resumable migration through the real HTTP application."""
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from collections import Counter
from PIL import Image
from scripts import personal_archive as pa

ROOT=Path(__file__).resolve().parents[1]

def image(rgb):
    buf=io.BytesIO();Image.new("RGB",(3,5),rgb).save(buf,format="PNG");return buf.getvalue()

class PersonalArchive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory(prefix="foliorill archive ")
        cls.addClassCleanup(cls.temp.cleanup)
        with socket.socket() as s:s.bind(("127.0.0.1",0));port=s.getsockname()[1]
        cls.origin=f"http://127.0.0.1:{port}"
        env={**os.environ,"FOLIORILL_DATA":str(Path(cls.temp.name)/"data"),"FOLIORILL_VERIFY_EMAIL":"0",
             "FOLIORILL_SECURE_COOKIES":"0","FOLIORILL_PUBLIC_ORIGIN":cls.origin,"PYTHONDONTWRITEBYTECODE":"1"}
        server=subprocess.Popen([sys.executable,"-m","uvicorn","app.main:app","--host","127.0.0.1","--port",str(port),"--log-level","warning","--no-access-log"],cwd=ROOT,env=env,stdout=subprocess.DEVNULL)
        def stop():
            server.terminate()
            try:server.wait(timeout=5)
            except subprocess.TimeoutExpired:server.kill();server.wait()
        cls.addClassCleanup(stop)
        deadline=time.monotonic()+45
        while time.monotonic()<deadline:
            if server.poll() is not None:
                raise RuntimeError(f"Local service exited with status {server.returncode}")
            try:
                if pa.Client(cls.origin).request("GET","/api/health")=={"status":"ok"}:break
            except pa.ArchiveError:pass
            time.sleep(.1)
        else:raise RuntimeError("Local service did not become ready within 45 seconds")
    def create_account(self,email):
        c=pa.Client(self.origin)
        passwd="Private archive test phrase 48!"
        c.request("POST","/api/auth/register",{"email":email,"name":"迁移账户","password":passwd},expected=(201,))
        c.login(email,passwd);self.addCleanup(c.logout);return c
    def test_late_recovery_request_after_successful_retry(self):
        # A proxy may still deliver a request after the client has lost the connection.
        # Counts must remain exact even if identical source records are intentional.
        source=self.create_account("late-source@example.test")
        iid=source.request("POST","/api/items",{"name":"合成相机"},expected=(201,))["item"]["id"]
        event={"title":"检查镜头","kind":"检查","date":"2026-03-02","notes":"记录"}
        receipt=image((16,32,48));file={"name":"收据.png","mime":"image/png"}
        for _ in range(2):
            source.event(iid,event);source.attachment(iid,file,receipt)
        archive=Path(self.temp.name)/"late.zip";pa.export_archive(source,archive)
        for method in ("event","attachment"):
            with self.subTest(method=method):
                target=self.create_account(f"late-{method}@example.test")
                state=archive.with_name(method+".json");original=getattr(target,method);held=[]
                def interrupted(*args,**kwargs):
                    held.append((args,kwargs))
                    raise pa.ArchiveError("连接中断。")
                setattr(target,method,interrupted)
                with self.assertRaises(pa.ArchiveError):
                    pa.restore_archive(target,archive,state,confirm=lambda _:True)
                self.assertEqual(len(held),1)
                setattr(target,method,original)
                summary=pa.restore_archive(target,archive,state,confirm=lambda _:True)
                self.assertEqual((summary["events"],summary["attachments"]),(2,2))
                args,kwargs=held.pop();original(*args,**kwargs)
                restored=target.detail(target.list_items()[0]["id"])
                self.assertEqual((len(restored["events"]),len(restored["attachments"])),(2,2))
                for doc in restored["attachments"]:
                    self.assertEqual(target.download(restored["id"],doc["id"]),receipt)

    def test_roundtrip_lost_responses_and_private_metadata(self):
        source=self.create_account("source@example.test")
        unrelated=self.create_account("other@example.test")
        target=self.create_account("target@example.test")
        outsider=unrelated.request("POST","/api/items",{"name":"不可纳入归档"},expected=(201,))["item"]
        meta={"name":"灯具·相同品名","brand":"林间","serial":"00029","currency":"USD","price":"0.0250","notes":"一行\\n第二行“中文”","purchased_on":"2026-01-02","warranty_until":"2099-01-02"}
        first=source.request("POST","/api/items",meta,expected=(201,))["item"]
        source.request("POST","/api/items",meta,expected=(201,))
        event={"title":"更换按键","kind":"维修","date":"2026-02-02","notes":"保留两个同日记录"}
        source.event(first["id"],event);source.event(first["id"],event)
        files=[image((1,2,3)),image((10,20,30)),image((1,2,3))]
        for content in files:source.attachment(first["id"],{"name":"相同🌿凭证.png","mime":"image/png"},content)
        shared=source.request("POST",f'/api/items/{first["id"]}/passes',{"fields":["brand"],"expires_days":7},expected=(201,))["pass"]
        current=source.detail(first["id"])
        archived=source.request("POST",f'/api/items/{first["id"]}/archive',
            {"archived":True,"expected_updated_at":current["updated_at"]})["item"]["archived_at"]
        self.assertIsInstance(archived,str)
        archive=Path(self.temp.name)/"personal.zip";state=archive.with_name("resume.json")
        summary=pa.export_archive(source,archive)
        self.assertEqual((summary["items"],summary["archived"],summary["events"],summary["attachments"]),(2,1,2,3))
        self.assertEqual(pa.verify_archive(archive),summary)
        self.assertFalse(os.name=="posix" and archive.stat().st_mode&0o077)
        with zipfile.ZipFile(archive) as z:
            text=b"".join(z.read(f) for f in z.namelist() if f.endswith(".json")).decode()
            self.assertNotIn("source@example.test",text);self.assertNotIn(shared["url"],text)
            self.assertNotIn("Private archive test phrase",text);self.assertNotIn(outsider["id"],text)
        with self.assertRaises(pa.ArchiveError):pa.restore_archive(unrelated,archive,archive.with_name("other.json"),confirm=lambda _:True)
        self.assertEqual(len(unrelated.list_items()),1)
        with self.assertRaises(pa.ArchiveError):pa.restore_archive(target,archive,state,confirm=lambda _:False)
        self.assertEqual(target.list_items(),[]);self.assertFalse(state.exists())
        # Simulate a severed connection after a successful real request. The same state may resume.
        actual_import=target.import_items
        def lost_import(*args):
            actual_import(*args);raise pa.ArchiveError("未收到确认。")
        target.import_items=lost_import
        with self.assertRaises(pa.ArchiveError):pa.restore_archive(target,archive,state,confirm=lambda _:True)
        self.assertEqual(len(target.list_items()),2)
        target.import_items=actual_import
        actual_event=target.event
        def lost_event(*args):
            actual_event(*args);raise pa.ArchiveError("未收到确认。")
        target.event=lost_event
        with self.assertRaises(pa.ArchiveError):pa.restore_archive(target,archive,state,confirm=lambda _:True)
        self.assertEqual(sum(len(target.detail(x["id"])["events"]) for x in target.list_items()),1)
        target.event=actual_event
        actual_attachment=target.attachment
        def lost_attachment(*args):
            actual_attachment(*args);raise pa.ArchiveError("未收到确认。")
        target.attachment=lost_attachment
        with self.assertRaises(pa.ArchiveError):pa.restore_archive(target,archive,state,confirm=lambda _:True)
        target.attachment=actual_attachment
        self.assertEqual(pa.restore_archive(target,archive,state,confirm=lambda _:True),summary)
        self.assertEqual(pa.restore_archive(target,archive,state,confirm=lambda _:True),summary)
        details=[target.detail(x["id"]) for x in target.list_items()]
        self.assertEqual(len(details),2);self.assertTrue(all(x["serial"]=="00029" and x["price"]=="0.0250" for x in details))
        restored=next(x for x in details if x["attachments"])
        self.assertEqual(len(restored["events"]),2)
        self.assertEqual(restored["archived_at"],archived)
        self.assertEqual([x["archived_at"] for x in details if not x["attachments"]],[None])
        self.assertEqual(Counter(pa.sha(target.download(restored["id"],f["id"])) for f in restored["attachments"]),Counter(pa.sha(x) for x in files))
        self.assertEqual(len(restored["attachments"]),3)
        self.assertNotIn(first["id"],[x["id"] for x in details])
        restored_state=json.loads(state.read_text())
        self.assertNotIn("target@example.test",state.read_text());self.assertEqual(restored_state["target_id"],target.user_id)
        # A subsequent human edit is never overwritten during another restore.
        target.request("PATCH",f'/api/items/{restored["id"]}',{"notes":"目标已自行修改"})
        with self.assertRaises(pa.ArchiveError):pa.restore_archive(target,archive,state,confirm=lambda _:True)
        self.assertEqual(target.detail(restored["id"])["notes"],"目标已自行修改")
        self.assertEqual(source.detail(first["id"])["notes"],meta["notes"])
        # A self-contained ZIP must match its whole manifest before any restoration.
        damaged=archive.with_name("changed.zip")
        with zipfile.ZipFile(archive) as src,zipfile.ZipFile(damaged,"w") as dst:
            for name in src.namelist():dst.writestr(name,b"changed" if name.endswith("/01.bin") else src.read(name))
        with self.assertRaises(pa.ArchiveError):pa.verify_archive(damaged)
        with self.assertRaises(pa.ArchiveError):pa.export_archive(source,archive)
    def test_malformed_compact_receipt_stops_and_resumes_with_unchanged_data(self):
        source=self.create_account("receipt-source@example.test")
        target=self.create_account("receipt-target@example.test")
        iid=source.request("POST","/api/items",{"name":"长期记录"},expected=(201,))["item"]["id"]
        event={"title":"检查电路","kind":"维修","date":"2026-03-02","notes":"原说明"}
        receipt=image((16,32,48));file={"name":"收据.png","mime":"image/png"}
        source.event(iid,event);source.attachment(iid,file,receipt)
        archive=Path(self.temp.name)/"invalid-receipt.zip";state=archive.with_name("receipt-progress.json")
        expected=pa.export_archive(source,archive)
        request=target.request;invalid=[]
        def altered(method,path,*a,**kw):
            result=request(method,path,*a,**kw)
            if method=="POST" and path.endswith("/events"):
                self.assertTrue(kw.get("receipt"));self.assertEqual(kw.get("limit"),1024);self.assertTrue(result["accepted"])
                invalid.append(result);return {**result,"item_id":"0"*32}
            if method=="POST" and path.endswith("/attachments"):self.fail("invalid event receipt did not pause recovery")
            return result
        target.request=altered
        with self.assertRaisesRegex(pa.ArchiveError,"保存回执"):
            pa.restore_archive(target,archive,state,confirm=lambda _:True)
        self.assertEqual(len(invalid),1);self.assertTrue(state.exists())
        current=target.detail(target.list_items()[0]["id"])
        self.assertEqual(len(current["events"]),1);self.assertEqual(current["attachments"],[])
        # Capability withdrawal retains the earlier progress and full legacy response.
        def legacy(method,path,*a,**kw):
            self.assertFalse(kw.get("receipt"))
            result=request(method,path,*a,**kw)
            if method=="GET" and path=="/api/items":result["capabilities"].pop("compact_restore_receipts")
            if method=="POST" and path.endswith("/attachments"):self.assertIn("item",result)
            return result
        target.request=legacy
        self.assertEqual(pa.restore_archive(target,archive,state,confirm=lambda _:True),expected)
        current=target.detail(target.list_items()[0]["id"])
        self.assertEqual(len(current["events"]),1);self.assertEqual(len(current["attachments"]),1)
        self.assertEqual(target.download(current["id"],current["attachments"][0]["id"]),receipt)
        target.request=request

    def test_final_check_detects_same_account_edit_in_another_session(self):
        source=self.create_account("snapshot-source@example.test")
        target=self.create_account("snapshot-target@example.test")
        editor=pa.Client(self.origin)
        editor.login("snapshot-target@example.test","Private archive test phrase 48!")
        self.addCleanup(editor.logout)
        source.request("POST","/api/items",{"name":"合成相机","notes":"原始备注"},expected=(201,))
        archive=Path(self.temp.name)/"final-snapshot.zip"
        state=archive.with_suffix(".progress.json")
        summary=pa.export_archive(source,archive)
        original=target.detail; edits=[]
        def concurrent_edit(iid):
            item=original(iid)
            # Return the already-read detail even if a second session edits it in flight.
            # Once editing starts, repeated reads see the genuine updated record.
            if not edits:
                edits.append(iid)
            elif len(edits)==1:
                editor.request("PATCH","/api/items/"+iid,{"notes":"另一台设备的备注"})
                edits.append(iid)
            return item
        target.detail=concurrent_edit
        with self.assertRaisesRegex(pa.ArchiveError,"核对期间"):
            pa.restore_archive(target,archive,state,confirm=lambda _:True)
        self.assertEqual(len(edits),2);self.assertTrue(state.exists())
        target.detail=original
        self.assertEqual(original(edits[0])["notes"],"另一台设备的备注")
        self.assertEqual(len(target.list_items()),1)
        editor.request("PATCH","/api/items/"+edits[0],{"notes":"原始备注"})
        self.assertEqual(pa.restore_archive(target,archive,state,confirm=lambda _:True),summary)
        self.assertEqual(len(target.list_items()),1)

    def test_legacy_archive_and_unsupported_target(self):
        source=self.create_account("legacy-source@example.test")
        target=self.create_account("legacy-target@example.test")
        older=self.create_account("older-server@example.test")
        item=source.request("POST","/api/items",{"name":"历史台灯","brand":"自然","serial":"0004"},expected=(201,))["item"]
        current=source.request("POST",f'/api/items/{item["id"]}/archive',
            {"archived":True,"expected_updated_at":item["updated_at"]})["item"]
        new=Path(self.temp.name)/"versioned.zip"
        pa.export_archive(source,new)
        # Simulate the protocol of an older empty destination. No account write is allowed.
        original=older.request
        def older_api(method,path,*a,**kw):
            if method=="GET" and path=="/api/items":
                result=original(method,path,*a,**kw);result.pop("capabilities",None);return result
            if method!="GET":
                self.fail("unsupported destination received a write")
            return original(method,path,*a,**kw)
        older.request=older_api
        with self.assertRaisesRegex(pa.ArchiveError,"尚不支持"):
            pa.restore_archive(older,new,confirm=lambda _:True)
        self.assertFalse(Path(str(new)+".restore.json").exists())
        older.request=original
        self.assertEqual(older.list_items(),[])
        # A structurally genuine former manifest uses the old field set and matching hashes.
        legacy=new.with_name("legacy.zip")
        damage=new.with_name("invalid-versioned.zip")
        with zipfile.ZipFile(new) as z:
            manifest=json.loads(z.read("manifest.json"))
            entry=manifest["items"][0]
            record=json.loads(z.read(entry["entry"]))
            record["item"].pop("archived_at")
            raw=pa.encode(record);entry.update(size=len(raw),sha256=pa.sha(raw))
            with zipfile.ZipFile(damage,"w") as dst:
                dst.writestr(entry["entry"],raw);dst.writestr("manifest.json",pa.encode(manifest))
            manifest["format"]=pa.LEGACY_FORMAT
            with zipfile.ZipFile(legacy,"w") as dst:
                dst.writestr(entry["entry"],raw);dst.writestr("manifest.json",pa.encode(manifest))
        with self.assertRaises(pa.ArchiveError):pa.verify_archive(damage)
        self.assertEqual(pa.verify_archive(legacy)["archived"],0)
        pa.restore_archive(target,legacy,confirm=lambda _:True)
        copied=target.detail(target.list_items()[0]["id"])
        self.assertIsNone(copied["archived_at"])
        self.assertEqual((copied["name"],copied["serial"]),("历史台灯","0004"))
        self.assertEqual(source.detail(item["id"])["archived_at"],current["archived_at"])

    def test_guarded_first_restore_and_legacy_pending_receipt(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        source=self.create_account("parallel-source@example.test")
        target=self.create_account("parallel-target@example.test")
        second=pa.Client(self.origin)
        second.login("parallel-target@example.test","Private archive test phrase 48!")
        self.addCleanup(second.logout)
        source.request("POST","/api/items",{"name":"青砚台灯"},expected=(201,))
        archive=Path(self.temp.name)/"parallel.zip"
        summary=pa.export_archive(source,archive)
        barrier=Barrier(2,timeout=15)
        def restore(actor,filename):
            try:
                out=pa.restore_archive(actor,archive,archive.with_name(filename),confirm=lambda _:barrier.wait()>=0)
                return ("ok",out)
            except pa.ArchiveError as e:
                return ("stopped",str(e))
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs=[pool.submit(restore,actor,filename) for actor,filename in ((target,"parallel-one.json"),(second,"parallel-two.json"))]
            outcomes=[f.result(timeout=30) for f in jobs]
        self.assertEqual(sorted(x[0] for x in outcomes),["ok","stopped"])
        self.assertEqual(len(target.list_items()),1)
        self.assertEqual(target.detail(target.list_items()[0]["id"])["name"],"青砚台灯")
        for filename in ("parallel-one.json","parallel-two.json"):
            state=json.loads(archive.with_name(filename).read_bytes())
            self.assertEqual(state["format"],pa.STATE_FORMAT)
            self.assertIs(state["require_empty"],True)

        legacy=self.create_account("pending-legacy@example.test")
        checkpoint=archive.with_name("pending-legacy.json")
        with pa.open_archive(archive) as z:
            manifest,observed=pa._verify(z)
            groups=pa.batches_for(z,manifest)
        restore_id="9"*32
        # A real pre-1.4 wire request succeeded before its response was lost.
        saved=legacy.import_items(pa.batch_id(observed,0,restore_id),[x[1] for x in groups[0]])
        pa.write_state(checkpoint,{"format":pa.LEGACY_STATE_FORMAT,"origin":legacy.origin,"target_id":legacy.user_id,
                                   "fingerprint":observed["fingerprint"],"restore_id":restore_id,"batches":[{"pending":True}]})
        self.assertEqual(pa.restore_archive(legacy,archive,checkpoint,confirm=lambda _:True),summary)
        self.assertEqual([x["id"] for x in legacy.list_items()],saved["ids"])
        self.assertEqual(json.loads(checkpoint.read_bytes())["batches"][0]["ids"],saved["ids"])

    def test_origin_and_canonical_preflight(self):
        for origin in ("http://example.test","https://name:password@example.test","https://@example.test","https://example.test/path","https://example.test/?x=1"):
            with self.assertRaises(pa.ArchiveError):pa.site_origin(origin)
        self.assertEqual(pa.site_origin("http://127.0.0.1:8000/"),"http://127.0.0.1:8000")
        self.assertEqual(pa.site_origin("https://EXAMPLE.test:443"),"https://example.test")
        self.assertEqual(pa.site_origin("http://[::1]:8000"),"http://[::1]:8000")
        normal={k:"" for k in pa.TEXT};normal.update({k:None for k in pa.DATES},name="灯具",currency="CNY",price="0.0020")
        pa.validate_meta(normal)
        for change in ({"currency":"FOO"},{"notes":" leading space"},{"brand":"e\u0301"},{"price":"001.50"},
                       {"archived_at":"2026-02-31T00:00:00.000Z"},{"archived_at":"2026-01-02T09:00:00+08:00"},{"archived_at":"٢٠٢٦-01-02T00:00:00.000Z"}):
            with self.assertRaises(pa.ArchiveError):pa.validate_meta({**normal,**change})

if __name__=="__main__":unittest.main()
