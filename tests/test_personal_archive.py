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
from uuid import uuid4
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
    def create_account(self,email,legacy_protocol=True):
        c=pa.Client(self.origin)
        passwd="Private archive test phrase 48!"
        c.request("POST","/api/auth/register",{"email":email,"name":"迁移账户","password":passwd},expected=(201,))
        c.login(email,passwd);self.addCleanup(c.logout)
        if legacy_protocol:
            # Exercise the earlier archive protocol against the real service,
            # even when the destination now advertises additional capabilities.
            actual=c.request
            def earlier(method,path,*args,**kwargs):
                result=actual(method,path,*args,**kwargs)
                if method=="GET" and path=="/api/items":
                    if legacy_protocol is True:
                        result["capabilities"].pop("event_attachment_links",None)
                        result["capabilities"].pop("restore_identity_receipts",None)
                    result["capabilities"].pop("item_actions",None)
                    result["capabilities"].pop("restore_action_identities",None)
                    result["capabilities"].pop("archive_value_preservation",None)
                return result
            c.request=earlier
        return c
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
        def lost_attachment(*args,**kwargs):
            actual_attachment(*args,**kwargs);raise pa.ArchiveError("未收到确认。")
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

class LinkedPersonalArchive(unittest.TestCase):
    setUpClass=classmethod(PersonalArchive.setUpClass.__func__)

    def account(self,email,legacy=False):
        return PersonalArchive.create_account(self,email,legacy_protocol=True if legacy else "v3")

    def source_archive(self,tag):
        source=self.account(f"links-source-{tag}@example.test")
        meta={"name":"同款相机","notes":"PRIVATE-REPAIR-NOTES","archived_at":"2026-01-02T03:04:05.006Z"}
        entries=[]
        for index in range(2):
            iid=source.request("POST","/api/items",meta,expected=(201,))["item"]["id"]
            docs=[image((1,2,3)),image((10,20,30)),image((1,2,3))] if index==0 else [image((30,20,10))]
            for data in docs:source.attachment(iid,{"name":"同名凭证.png","mime":"image/png"},data)
            detail=source.detail(iid,relationships=True);aids=[d["id"] for d in detail["attachments"]]
            links=[[aids[0],aids[1]],[aids[2]],[aids[0],aids[1]]] if index==0 else [[aids[0]]]
            for chosen in links:
                revision=source.detail(iid,relationships=True)["updated_at"]
                source.request("POST",f"/api/items/{iid}/events",
                    {"kind":"维修","title":"更换组件","date":"2026-02-03","notes":"相同维修记录","attachment_ids":chosen},
                    expected=(201,),if_match='"'+revision+'"')
            entries.append(iid)
        archive=Path(self.temp.name)/f"linked-{tag}.zip"
        summary=pa.export_archive(source,archive)
        self.assertEqual((summary["format"],summary["items"],summary["archived"],summary["events"],summary["attachments"],summary["links"]),
                         (pa.LINKED_FORMAT,2,2,4,4,6))
        return source,archive

    def verify_actual_graph(self,target,archive,state):
        progress=json.loads(state.read_bytes())
        self.assertEqual(progress["format"],pa.IDENTITY_STATE_FORMAT)
        self.assertIsNone(progress["pending"])
        with pa.open_archive(archive) as z:
            manifest,summary=pa._verify(z);groups=pa.batches_for(z,manifest)
            known=set()
            for i,group in enumerate(groups):
                for j,(entry,meta) in enumerate(group):
                    iid=progress["batches"][i]["ids"][j];known.add(iid)
                    record=pa._record(z,entry,pa.LINKED_FORMAT)
                    part=pa.identity_part(state,progress,iid,progress["batches"][i]["revisions"][j],record)
                    self.assertIsNone(part["pending"])
                    self.assertEqual(len(part["docs"]),len(record["attachments"]))
                    self.assertEqual(len(part["events"]),len(record["events"]))
                    actual=target.detail(iid,relationships=True)
                    self.assertEqual(actual["updated_at"],part["revision"])
                    self.assertEqual(pa._meta(actual),meta)
                    self.assertEqual({f["id"] for f in actual["attachments"]},{aid for _,aid in part["docs"]})
                    self.assertEqual({e["id"] for e in actual["events"]},{eid for _,eid in part["events"]})
                    docs=dict(part["docs"]);events=dict(part["events"])
                    for d in record["attachments"]:
                        self.assertEqual(target.download(iid,docs[d["ref"]]),z.read(d["entry"]))
                    by_id={e["id"]:e for e in actual["events"]}
                    for e in record["events"]:
                        observed=by_id[events[e["ref"]]]
                        self.assertEqual(pa.count_key(observed),pa.count_key(e))
                        self.assertEqual(set(observed["attachment_ids"]),{docs[r] for r in e["attachment_refs"]})
            self.assertEqual({r["id"] for r in target.list_items()},known)

    def test_exact_v3_recovery_after_parent_document_and_event_acknowledgements_are_lost(self):
        _,archive=self.source_archive("resume")
        target=self.account("links-target-resume@example.test")
        state=archive.with_suffix(".restore.json")
        actual=target.request;lost=[];replayed=[]
        for part in ("import","attachments","events"):
            def interrupt(method,path,*args,**kwargs):
                result=actual(method,path,*args,**kwargs)
                if method=="POST" and path.endswith("/"+part):
                    if (part=="import" and not result["replayed"] or part!="import" and kwargs.get("identity") and not result["replayed"]) and not any(x[0]==part for x in lost):
                        lost.append((part,path,kwargs,result))
                        raise pa.ArchiveError("连接中断。")
                return result
            target.request=interrupt
            with self.assertRaises(pa.ArchiveError):pa.restore_archive(target,archive,state,confirm=lambda _:True)
            target.request=actual
            self.assertTrue(any(row[0]==part for row in lost))
        def observe(method,path,*args,**kwargs):
            result=actual(method,path,*args,**kwargs)
            if method=="POST" and isinstance(result,dict) and result.get("replayed"):
                replayed.append((path,result,kwargs))
            return result
        target.request=observe
        completed=pa.restore_archive(target,archive,state,confirm=lambda _:True)
        target.request=actual
        if os.name=="posix":
            self.assertEqual(state.stat().st_mode&0o777,0o600)
            progress=json.loads(state.read_bytes());directory=pa.identity_parts_path(state,progress)
            self.assertEqual(directory.stat().st_mode&0o777,0o700)
            for part in directory.glob("*.json"):
                self.assertEqual(part.stat().st_mode&0o777,0o600)
                self.assertNotIn("PRIVATE-REPAIR-NOTES",part.read_text())
                self.assertNotIn("同名凭证.png",part.read_text())
        self.assertEqual(completed,pa.verify_archive(archive))
        self.verify_actual_graph(target,archive,state)
        self.assertTrue(any(path.endswith("/events") and ack["replayed"] for path,ack,_ in replayed))
        writes=[]
        def no_writes(method,path,*args,**kwargs):
            if method=="POST":writes.append(path)
            return actual(method,path,*args,**kwargs)
        target.request=no_writes
        self.assertEqual(pa.restore_archive(target,archive,state,confirm=lambda _:True),completed)
        target.request=actual
        self.assertEqual(writes,[])

    def test_v3_unsupported_target_and_missing_batch_receipt_never_create_records(self):
        _,archive=self.source_archive("guard")
        legacy=self.account("links-v2-only@example.test",legacy=True);state=archive.with_suffix(".unsupported")
        with self.assertRaises(pa.ArchiveError):pa.restore_archive(legacy,archive,state,confirm=lambda _:True)
        self.assertFalse(state.exists());self.assertEqual(legacy.list_items(),[])
        target=self.account("links-target-guard@example.test");state=archive.with_suffix(".guard")
        actual=target.import_items
        def before_write(*args,**kwargs):raise pa.ArchiveError("连接中断。")
        target.import_items=before_write
        with self.assertRaises(pa.ArchiveError):pa.restore_archive(target,archive,state,confirm=lambda _:True)
        target.import_items=actual
        extra=target.request("POST","/api/items",{"name":"同款相机","notes":"PRIVATE-REPAIR-NOTES","archived_at":"2026-01-02T03:04:05.006Z"},expected=(201,))["item"]
        with self.assertRaises(pa.ArchiveError):pa.restore_archive(target,archive,state,confirm=lambda _:True)
        self.assertEqual([r["id"] for r in target.list_items()],[extra["id"]])

    def test_uncommitted_parent_retry_requires_explicit_missing_receipt_and_same_empty_collection(self):
        _,archive=self.source_archive("not-delivered")
        target=self.account("links-target-not-delivered@example.test");state=archive.with_suffix(".pending")
        actual=target.import_items
        def before_write(*args,**kwargs):raise pa.ArchiveError("连接中断。")
        target.import_items=before_write
        with self.assertRaises(pa.ArchiveError):pa.restore_archive(target,archive,state,confirm=lambda _:True)
        target.import_items=actual
        self.assertEqual(target.list_items(),[])
        pending=json.loads(state.read_bytes())["pending"];seen=[]
        def observed(*args,**kwargs):
            try:result=actual(*args,**kwargs)
            except pa.ArchiveError as error:
                seen.append((args[0],kwargs,error.status,error.code));raise
            seen.append((args[0],kwargs,result));return result
        target.import_items=observed
        self.assertEqual(pa.restore_archive(target,archive,state,confirm=lambda _:True),pa.verify_archive(archive))
        self.assertEqual(seen[0],(pending["key"],{"expected_ids":[],"replay_only":True},409,"RESTORE_BATCH_RECEIPT_MISSING"))
        self.assertEqual(seen[1][:2],(pending["key"],{"expected_ids":[]}))
        self.assertFalse(seen[1][2]["replayed"])
        self.assertEqual(len(seen),2)
        self.verify_actual_graph(target,archive,state)

    def test_lost_parent_ack_replays_original_revision_and_detects_change_then_revert(self):
        _,archive=self.source_archive("revert")
        target=self.account("links-target-revert@example.test");state=archive.with_suffix(".revert")
        actual=target.import_items
        def lost(*args,**kwargs):
            ack=actual(*args,**kwargs);assert not ack["replayed"]
            raise pa.ArchiveError("连接中断。")
        target.import_items=lost
        with self.assertRaises(pa.ArchiveError):pa.restore_archive(target,archive,state,confirm=lambda _:True)
        target.import_items=actual
        peer=pa.Client(self.origin);peer.login("links-target-revert@example.test","Private archive test phrase 48!")
        self.addCleanup(peer.logout)
        iid=peer.list_items()[0]["id"];before=peer.detail(iid)
        peer.request("PATCH","/api/items/"+iid,{"notes":"另一窗口修改"},if_match='"'+before["updated_at"]+'"')
        changed=peer.detail(iid)
        peer.request("PATCH","/api/items/"+iid,{"notes":before["notes"]},if_match='"'+changed["updated_at"]+'"')
        restored=peer.detail(iid);self.assertNotEqual(restored["updated_at"],before["updated_at"])
        child_writes=[];write=target.request
        def observe(method,path,*args,**kwargs):
            if method=="POST" and path.endswith(("/events","/attachments")):child_writes.append(path)
            return write(method,path,*args,**kwargs)
        target.request=observe
        with self.assertRaises(pa.ArchiveError):pa.restore_archive(target,archive,state,confirm=lambda _:True)
        self.assertEqual(child_writes,[])
        self.assertEqual(peer.detail(iid),restored)
        self.assertEqual(len(peer.list_items()),2)

    def test_v3_cli_rejects_zip32_variant_not_understood_by_browser(self):
        _,archive=self.source_archive("zip-layout")
        for variant in ("comment","extra","compression"):
            with self.subTest(variant=variant):
                altered=archive.with_suffix("."+variant+".zip")
                with zipfile.ZipFile(archive,"r") as old,zipfile.ZipFile(altered,"w") as new:
                    if variant=="comment":new.comment=b"unsupported extra archive comment"
                    for name in old.namelist():
                        info=zipfile.ZipInfo(name)
                        if variant=="extra" and name=="manifest.json":info.extra=b"\x34\x12\x02\x00ab"
                        if variant=="compression" and name=="manifest.json":info.compress_type=zipfile.ZIP_BZIP2
                        new.writestr(info,old.read(name))
                with self.assertRaises(pa.ArchiveError):pa.verify_archive(altered)

    def test_wrong_document_identity_is_detected_before_any_relationship_is_created(self):
        _,archive=self.source_archive("wrong-id");target=self.account("links-target-invalid@example.test")
        state=archive.with_suffix(".invalid");actual=target.attachment;events=[]
        def wrong_id(*args,**kwargs):
            ack=actual(*args,**kwargs)
            if kwargs.get("identity"):return {**ack,"entry_id":"f"*32}
            return ack
        target.attachment=wrong_id
        event=target.event
        def capture(*args,**kwargs):
            events.append(args);return event(*args,**kwargs)
        target.event=capture
        with self.assertRaises(pa.ArchiveError):pa.restore_archive(target,archive,state,confirm=lambda _:True)
        self.assertEqual(events,[])
        self.assertTrue(state.exists())
        for row in target.list_items():
            item=target.detail(row["id"],relationships=True);self.assertEqual(item["events"],[])


def seed_action_graph(source):
    """Fictional completed and planned actions, using ordinary real writes."""
    meta={"name":"同款相机","notes":"PRIVATE-ARCHIVE-ACTIONS"}
    created=[]
    payload_a=b"%PDF-1.4\n% A\n%%EOF\n";payload_b=b"%PDF-1.4\n% B\n%%EOF\n"
    for index in range(3):
        item=source.request("POST","/api/items",{**meta,**({"archived_at":"2026-01-02T03:04:05.006Z"} if index==2 else {})},expected=(201,))["item"]
        iid=item["id"];path="/api/items/"+iid
        for blob in (payload_a,payload_b,payload_a) if index==0 else (payload_a,):
            source.attachment(iid,{"name":"同名凭证.pdf","mime":"application/pdf"},blob)
        def current():return source.detail(iid,relationships=True,actions=True)
        def post(suffix,body,status=201):
            return source.request("POST",path+suffix+"?include=relationships,actions",body,expected=(status,),
                retry_key=uuid4().hex,if_match='"'+current()["updated_at"]+'"')
        docs=[d["id"] for d in current()["attachments"]]
        for a in ([docs[0],docs[1]],[docs[-1]]) if index==0 else ([docs[0]],):
            source.request("POST",path+"/events",{"date":"2026-02-03","kind":"维修","title":"更换组件","notes":"相同维修历史","attachment_ids":a},
                expected=(201,),if_match='"'+current()["updated_at"]+'"')
        events=[e["id"] for e in current()["events"]]
        def action(title,due,source_id):
            result=post("/actions",{"title":title,"due_on":due,"source_event_id":source_id})
            assert not result["replayed"] and result["committed_revision"]==result["item"]["updated_at"] and result["result_event_id"] is None
            return result["action_id"]
        if index==0:
            pair=[action("PRIVATE-复查","2027-01-12",events[0]),action("PRIVATE-复查","2027-01-12",events[0]),action("PRIVATE-复查","2027-01-12",events[1])]
            completed=action("复查并真实记录","2026-03-03",events[0])
            done=post("/actions/"+completed+"/complete",{"completed_on":"2026-03-03",
                "result_event":{"date":"2026-03-03","kind":" \ufeff\u0085维修\u0085\ufeff ","title":"\ufeff\u0085实际完成复查 e\u0301 👩‍🔧\u0085\ufeff",
                                "notes":"\ufeff\u0085确认结果\r\n\t附记\u0085\ufeff","attachment_ids":[docs[1]]}},200)
            assert done["action_id"]==completed and done["result_event_id"] and any(e["id"]==done["result_event_id"] for e in done["item"]["events"])
            emitted=next(e for e in done["item"]["events"] if e["id"]==done["result_event_id"])
            assert (emitted["kind"],emitted["title"],emitted["notes"])==("维修","实际完成复查 é 👩‍🔧","确认结果\n\t附记"),emitted
            no_result=action("仅确认完成","2026-03-04",None)
            before=len(current()["events"])
            done2=post("/actions/"+no_result+"/complete",{"completed_on":"2026-03-04"},200)
            assert done2["result_event_id"] is None and len(current()["events"])==before
            cancelled=action("取消计划","2027-01-12",None)
            post("/actions/"+cancelled+"/cancel",{"cancelled_on":"2026-03-04"},200)
            reopened=action("\ufeff\u0085重新处理 e\u0301 👩‍🔧\u0085\ufeff","2026-03-04",events[1])
            post("/actions/"+reopened+"/complete",{"completed_on":"2026-03-04","completion_event_id":events[0]},200)
            post("/actions/"+reopened+"/reopen",{},200)
            actual=current();row=next(a for a in actual["actions"] if a["id"]==reopened)
            assert row["title"]=="重新处理 é 👩‍🔧" and row["status"]=="open" and row["completed_on"] is None and row["completion_event_id"] is None and len(actual["events"])==before
            assert len(set(pair))==3
        elif index==1:
            aid=action("同一条真实历史兼作结果","2026-03-04",events[0])
            post("/actions/"+aid+"/complete",{"completed_on":"2026-03-04","completion_event_id":events[0]},200)
        else:action("已归档仍保计划","2099-01-12",events[0])
        created.append(iid)
    return created

class ActionPersonalArchive(unittest.TestCase):
    setUpClass=classmethod(PersonalArchive.setUpClass.__func__)
    def account(self,email,earlier=False):
        return PersonalArchive.create_account(self,email,legacy_protocol="v3" if earlier else False)
    def fixture(self,tag):
        source=self.account(f"actions-source-{tag}@example.test")
        seed_action_graph(source)
        archive=Path(self.temp.name)/f"actions-{tag}.zip"
        summary=pa.export_archive(source,archive)
        self.assertEqual((summary["format"],summary["items"],summary["archived"],summary["events"],summary["attachments"],summary["links"],
                          summary["actions"],summary["open_actions"],summary["completed_actions"],summary["cancelled_actions"]),
                         (pa.FORMAT,3,1,5,5,6,9,5,3,1))
        return source,archive
    def assert_graph(self,target,archive,state):
        progress=json.loads(state.read_bytes())
        self.assertEqual(progress["format"],pa.ACTION_STATE_FORMAT)
        self.assertIsNone(progress["pending"])
        with pa.open_archive(archive) as z:
            manifest,summary=pa._verify(z);groups=pa.batches_for(z,manifest);ids=set()
            for i,group in enumerate(groups):
                for j,(entry,meta) in enumerate(group):
                    iid=progress["batches"][i]["ids"][j];ids.add(iid);source=pa._record(z,entry,pa.FORMAT)
                    part=pa.identity_part(state,progress,iid,progress["batches"][i]["revisions"][j],source)
                    actual=target.detail(iid,relationships=True,actions=True)
                    self.assertIsNone(part["pending"]);self.assertEqual(actual["updated_at"],part["revision"]);self.assertEqual(pa._meta(actual),meta)
                    docs=dict(part["docs"]);events=dict(part["events"]);actions=dict(part["actions"])
                    self.assertEqual(set(docs),{d["ref"] for d in source["attachments"]})
                    self.assertEqual(set(events),{e["ref"] for e in source["events"]})
                    self.assertEqual(set(actions),{a["ref"] for a in source["actions"]})
                    self.assertEqual(set(docs.values()),{d["id"] for d in actual["attachments"]})
                    self.assertEqual(set(events.values()),{e["id"] for e in actual["events"]})
                    self.assertEqual(set(actions.values()),{a["id"] for a in actual["actions"]})
                    for d in source["attachments"]:
                        self.assertEqual(target.download(iid,docs[d["ref"]]),z.read(d["entry"]))
                    history={e["id"]:e for e in actual["events"]};plans={a["id"]:a for a in actual["actions"]}
                    for e in source["events"]:
                        observed=history[events[e["ref"]]];self.assertEqual(pa.count_key(observed),pa.count_key(e))
                        self.assertEqual(set(observed["attachment_ids"]),{docs[r] for r in e["attachment_refs"]})
                    for a in source["actions"]:
                        observed=plans[actions[a["ref"]]]
                        self.assertEqual({k:observed[k] for k in pa.ACTION},{k:a[k] for k in pa.ACTION})
                        self.assertEqual(observed["source_event_id"],events.get(a["source_event_ref"]))
                        self.assertEqual(observed["completion_event_id"],events.get(a["completion_event_ref"]))
            self.assertEqual(ids,{r["id"] for r in target.list_items(actions=True)})
    def test_v4_four_lost_acknowledgements_resume_exact_actions_no_new_history(self):
        _,archive=self.fixture("resume");target=self.account("actions-target-resume@example.test")
        state=archive.with_suffix(".resume");actual=target.request;lost=[];ack_by_key={}
        for part in ("import","attachments","events","actions",None):
            def interrupted(method,path,*args,**kwargs):
                result=actual(method,path,*args,**kwargs)
                if method=="POST" and path.startswith("/api/items/") and path.rsplit("/",1)[-1] in ("import","attachments","events","actions"):
                    kind=path.rsplit("/",1)[-1]
                    key=args[0]["import_id"] if kind=="import" else kwargs["retry_key"]
                    stamp=kwargs.get("if_match")
                    if key in ack_by_key:
                        prior_path,prior_stamp,prior=ack_by_key[key]
                        self.assertEqual((path,stamp),(prior_path,prior_stamp))
                        self.assertTrue(result["replayed"])
                        self.assertEqual({k:v for k,v in result.items() if k!="replayed"},{k:v for k,v in prior.items() if k!="replayed"})
                    else:ack_by_key[key]=(path,stamp,result)
                    if kind==part and not result["replayed"] and kind not in lost:
                        lost.append(kind);raise pa.ArchiveError("lost committed response")
                return result
            target.request=interrupted
            if part is None:self.assertEqual(pa.restore_archive(target,archive,state,confirm=lambda _:True),pa.verify_archive(archive))
            else:
                with self.assertRaises(pa.ArchiveError):pa.restore_archive(target,archive,state,confirm=lambda _:True)
                self.assertIn(part,lost)
        target.request=actual;self.assertEqual(lost,["import","attachments","events","actions"]);self.assert_graph(target,archive,state)
        self.assertEqual(len([a for a in ack_by_key.values() if a[0].endswith("/actions")]),9)
        self.assertEqual(len([a for a in ack_by_key.values() if a[0].endswith("/events")]),5)
        if os.name=="posix":
            self.assertEqual(state.stat().st_mode&0o777,0o600)
            directory=pa.identity_parts_path(state,json.loads(state.read_bytes()));self.assertEqual(directory.stat().st_mode&0o777,0o700)
            for part in directory.glob("*.json"):
                self.assertEqual(part.stat().st_mode&0o777,0o600);self.assertNotIn("PRIVATE-复查",part.read_text())
        writes=[]
        def read_only(method,path,*args,**kwargs):
            if method=="POST":writes.append(path)
            return actual(method,path,*args,**kwargs)
        target.request=read_only;pa.restore_archive(target,archive,state,confirm=lambda _:True);self.assertEqual(writes,[])
    def test_v4_partial_capabilities_and_uncommitted_parent_guard(self):
        source,archive=self.fixture("guard")
        legacy=self.account("actions-older-target@example.test",earlier=True);state=archive.with_suffix(".older")
        with self.assertRaises(pa.ArchiveError):pa.restore_archive(legacy,archive,state,confirm=lambda _:True)
        self.assertFalse(state.exists());self.assertEqual(legacy.list_items(),[])
        request=source.request
        def partial(method,path,*args,**kwargs):
            result=request(method,path,*args,**kwargs)
            if method=="GET" and path.startswith("/api/items"):result.get("capabilities",{}).pop("restore_action_identities",None)
            return result
        source.request=partial;bad=archive.with_suffix(".partial.zip")
        with self.assertRaises(pa.ArchiveError):pa.export_archive(source,bad)
        self.assertFalse(bad.exists())
        target=self.account("actions-target-guard@example.test");state=archive.with_suffix(".uncommitted")
        original=target.import_items
        def unsent(*args,**kwargs):raise pa.ArchiveError("not transmitted")
        target.import_items=unsent
        with self.assertRaises(pa.ArchiveError):pa.restore_archive(target,archive,state,confirm=lambda _:True)
        target.import_items=original;self.assertEqual(target.list_items(),[])
        pending=json.loads(state.read_bytes())["pending"];seen=[]
        def observed(*args,**kwargs):
            try:ack=original(*args,**kwargs)
            except pa.ArchiveError as error:
                seen.append((args[0],kwargs,error.code));raise
            seen.append((args[0],kwargs,ack));return ack
        target.import_items=observed;pa.restore_archive(target,archive,state,confirm=lambda _:True)
        self.assertEqual(seen[0],(pending["key"],{"expected_ids":[],"replay_only":True},"RESTORE_BATCH_RECEIPT_MISSING"))
        self.assertEqual(len(seen),2);self.assert_graph(target,archive,state)
    def test_v4_wrong_event_identity_rejected_before_any_action_write(self):
        _,archive=self.fixture("wrong-event");target=self.account("actions-target-wrong-event@example.test");state=archive.with_suffix(".wrong")
        original=target.event;observe_action=target.action;writes=[]
        def wrong(*args,**kwargs):
            ack=original(*args,**kwargs);return {**ack,"entry_id":"f"*32}
        def capture(*args,**kwargs):writes.append(args);return observe_action(*args,**kwargs)
        target.event=wrong;target.action=capture
        with self.assertRaises(pa.ArchiveError):pa.restore_archive(target,archive,state,confirm=lambda _:True)
        self.assertEqual(writes,[]);self.assertTrue(state.exists())
        self.assertTrue(all(r["action_count"]==0 for r in target.list_items(actions=True)))
    def test_v4_lost_action_ack_modified_then_reverted_stops_at_original_revision(self):
        _,archive=self.fixture("action-revert");target=self.account("action-revert-target@example.test");state=archive.with_suffix(".revert-action")
        original=target.action;committed=[]
        def lost(*args,**kwargs):
            ack=original(*args,**kwargs);committed.append((args,kwargs,ack))
            raise pa.ArchiveError("lost actual action response")
        target.action=lost
        with self.assertRaises(pa.ArchiveError):pa.restore_archive(target,archive,state,confirm=lambda _:True)
        target.action=original;self.assertEqual(len(committed),1)
        args,kwargs,ack=committed[0];iid=args[0];aid=ack["entry_id"]
        peer=pa.Client(self.origin);peer.login("action-revert-target@example.test","Private archive test phrase 48!");self.addCleanup(peer.logout)
        before=peer.detail(iid,actions=True);row=next(a for a in before["actions"] if a["id"]==aid)
        if row["status"]=="open":
            peer.request("PATCH",f"/api/items/{iid}/actions/{aid}",{"title":"另一窗口修改"},if_match='"'+before["updated_at"]+'"')
            revised=peer.detail(iid,actions=True)
            peer.request("PATCH",f"/api/items/{iid}/actions/{aid}",{"title":row["title"]},if_match='"'+revised["updated_at"]+'"')
        else:
            # A metadata edit then reversion preserves all actual action and
            # event values but must not make the acknowledged revision current.
            peer.request("PATCH",f"/api/items/{iid}",{"notes":"另一窗口修改"},if_match='"'+before["updated_at"]+'"')
            revised=peer.detail(iid,actions=True)
            peer.request("PATCH",f"/api/items/{iid}",{"notes":before["notes"]},if_match='"'+revised["updated_at"]+'"')
        now=peer.detail(iid,actions=True);self.assertEqual(now["actions"],before["actions"]);self.assertNotEqual(now["updated_at"],before["updated_at"])
        attempts=[]
        def observe(*a,**kw):
            val=original(*a,**kw);attempts.append((a,kw,val));return val
        target.action=observe
        with self.assertRaises(pa.ArchiveError):pa.restore_archive(target,archive,state,confirm=lambda _:True)
        self.assertEqual(len(attempts),1);self.assertEqual(attempts[0][:2],(args,kwargs))
        self.assertEqual(attempts[0][2],{**ack,"replayed":True})
        self.assertEqual(peer.detail(iid,actions=True),now)
    def test_legacy_unconfirmed_parent_with_new_action_is_rejected_before_replaying_import(self):
        # A current tool can see newly added follow-ups even when the old
        # archive itself has no action field and its pending batch was V2.
        legacy=PersonalArchive.create_account(self,"legacy-action-source@example.test",legacy_protocol=True)
        legacy.request("POST","/api/items",{"name":"合成档案"},expected=(201,))
        archive=Path(self.temp.name)/"legacy-action.zip";self.assertEqual(pa.export_archive(legacy,archive)["format"],pa.PREVIOUS_FORMAT)
        target=self.account("legacy-action-target@example.test");state=archive.with_suffix(".state")
        original=target.import_items
        def lost(*args,**kwargs):
            original(*args,**kwargs);raise pa.ArchiveError("lost first response")
        target.import_items=lost
        with self.assertRaises(pa.ArchiveError):pa.restore_archive(target,archive,state,confirm=lambda _:True)
        target.import_items=original
        iid=target.list_items()[0]["id"];peer=pa.Client(self.origin)
        peer.login("legacy-action-target@example.test","Private archive test phrase 48!");self.addCleanup(peer.logout)
        read=target.detail;inserted=[];writes=[]
        def add_between_list_and_detail(item_id,*args,**kwargs):
            if not inserted:
                revision=peer.detail(iid)["updated_at"]
                ack=peer.request("POST","/api/items/"+iid+"/actions",{"title":"新加入的私人计划","due_on":"2099-01-01"},
                    expected=(201,),retry_key=uuid4().hex,if_match='"'+revision+'"')
                inserted.append(ack["action_id"])
            return read(item_id,*args,**kwargs)
        def track(*args,**kwargs):writes.append(args);return original(*args,**kwargs)
        target.detail=add_between_list_and_detail;target.import_items=track
        with self.assertRaisesRegex(pa.ArchiveError,"目标档案"):pa.restore_archive(target,archive,state,confirm=lambda _:True)
        self.assertEqual(writes,[]);self.assertEqual(len(inserted),1)
        self.assertEqual([a["id"] for a in peer.detail(iid,actions=True)["actions"]],inserted)
    def test_v4_full_account_action_archive_capacity(self):
        def make(path,counts):
            meta={k:"" for k in pa.TEXT};meta.update({k:None for k in pa.DATES},name="合成档案",currency="CNY",price=None,archived_at=None)
            items=[];total=0
            with zipfile.ZipFile(path,"w",compression=zipfile.ZIP_DEFLATED) as z:
                for n,count in enumerate(counts,1):
                    iid=f"{n:032x}";entry=f"records/{iid}.json"
                    event={"date":"2026-03-03","kind":"保养","title":"复查","notes":"","ref":"e0001","attachment_refs":[]}
                    actions=[{"ref":pa.action_ref(j),"title":"🧭"*160,"due_on":"2099-01-01","status":"open",
                              "source_event_ref":"e0001","completion_event_ref":None,"completed_on":None,"cancelled_on":None}
                             for j in range(1,count+1)]
                    record={"id":iid,"item":meta,"events":[event],"attachments":[],"actions":actions}
                    body=pa.encode(record);z.writestr(entry,body);items.append({"id":iid,"entry":entry,"size":len(body),"sha256":pa.sha(body)})
                    total+=count
                z.writestr("manifest.json",pa.encode({"format":pa.FORMAT,"created_at":"2027-01-01T00:00:00Z","items":items,
                    "events":len(counts),"attachments":0,"attachment_bytes":0,"links":0,"actions":total}))
        counts=[500]*10;path=Path(self.temp.name)/"action-maximum.zip";make(path,counts)
        self.assertEqual(pa.verify_archive(path)["actions"],5000)
        for name,invalid in (("item-action-cap",[501]),("account-action-cap",counts+[1])):
            path=Path(self.temp.name)/(name+".zip");make(path,invalid)
            with self.assertRaises(pa.ArchiveError):pa.verify_archive(path)
    def test_v4_archive_rejects_invalid_action_reference_status_and_count(self):
        _,archive=self.fixture("malformed")
        for tag,change in [
            ("source",lambda a:a.update(source_event_ref="e9999")),
            ("duplicate",lambda a:a.update(ref="a0099")),
            ("status",lambda a:a.update(status="bad")),
            ("date",lambda a:a.update(due_on="2027-02-31")),
            ("missing",lambda a:a.pop("cancelled_on")),
            ("result",lambda a:a.update(completion_event_ref="e9999")),
            ("bom",lambda a:a.update(title="\ufeff复查")),
            ("nextline",lambda a:a.update(title="复\u0085查")),
            ("line-separator",lambda a:a.update(title="复\u2028查")),
            ("surrogate",lambda a:a.update(title="\ud800"))]:
            with self.subTest(tag=tag):
                altered=archive.with_name(tag+".zip")
                with zipfile.ZipFile(archive) as old:
                    manifest=json.loads(old.read("manifest.json"));entry=next(e for e in manifest["items"] if json.loads(old.read(e["entry"]))["actions"])
                    record=json.loads(old.read(entry["entry"]));change(record["actions"][0])
                    body=json.dumps(record,ensure_ascii=True,separators=(",",":"),sort_keys=True).encode() if tag=="surrogate" else pa.encode(record)
                    entry.update(size=len(body),sha256=pa.sha(body))
                    with zipfile.ZipFile(altered,"w") as out:
                        for name in old.namelist():out.writestr(name,pa.encode(manifest) if name=="manifest.json" else body if name==entry["entry"] else old.read(name))
                with self.assertRaises(pa.ArchiveError):pa.verify_archive(altered)
        altered=archive.with_name("bad-action-count.zip")
        with zipfile.ZipFile(archive) as old,zipfile.ZipFile(altered,"w") as out:
            manifest=json.loads(old.read("manifest.json"));manifest["actions"]+=1
            for name in old.namelist():out.writestr(name,pa.encode(manifest) if name=="manifest.json" else old.read(name))
        with self.assertRaises(pa.ArchiveError):pa.verify_archive(altered)


class PortablePersonalArchive(unittest.TestCase):
    """Restore historically valid values without normalizing or truncating originals."""
    setUpClass=classmethod(PersonalArchive.setUpClass.__func__)

    def account(self,email):
        return PersonalArchive.create_account(self,email,legacy_protocol=False)

    def test_historical_value_restoration_all_formats_and_committed_response_loss(self):
        source=self.account("portable-source@example.test")
        # Exact-value import restores a historical raw value; no ordinary editor
        # or database manipulation can accidentally normalize this fixture.
        row={"name":"\ufeff旧相机","brand":"旧\u0085品牌","notes":"私有旧值\u0085","category":"原始\u2028类别"}
        ack=source.request("POST","/api/items/import",{"import_id":uuid4().hex,"require_empty":True,"rows":[row]},exact_values=True)
        iid=ack["ids"][0];path="/api/items/"+iid
        self.assertEqual({k:source.detail(iid)[k] for k in row},row)
        originals={}
        for format,mime,ext in (("JPEG","image/jpeg","jpg"),("PNG","image/png","png"),("WEBP","image/webp","webp")):
            encoded=io.BytesIO();Image.new("RGB",(4,5),(23,45,91)).save(encoded,format=format)
            raw=encoded.getvalue()+b"\x00historical suffix\x00"
            filename="旧原件."+ext
            current=source.detail(iid)
            saved=source.request("POST",path+"/attachments",expected=(201,),multipart=(filename,mime,raw),
                retry_key=uuid4().hex,identity=True,if_match='"'+current["updated_at"]+'"',exact_values=True)
            originals[filename]=(raw,saved["entry_id"])
            self.assertEqual(source.download(iid,saved["entry_id"]),raw)
        event={"kind":"\u0085检查","title":"\ufeff旧标题","notes":"旧\u0085说明","date":"2026-01-01"}
        events=[]
        for filename in ("旧原件.jpg","旧原件.webp"):
            current=source.detail(iid)
            saved=source.request("POST",path+"/events",{**event,"attachment_ids":[originals[filename][1]]},
                expected=(201,),retry_key=uuid4().hex,identity=True,if_match='"'+current["updated_at"]+'"',exact_values=True)
            events.append(saved["entry_id"])
        source.request("POST",path+"/actions",{"title":"后续复查","due_on":"2027-02-04","source_event_id":events[0]},
            expected=(201,),retry_key=uuid4().hex,if_match='"'+source.detail(iid)["updated_at"]+'"')
        normal_request=source.request
        archives={}
        for version in (pa.PREVIOUS_FORMAT,pa.LINKED_FORMAT,pa.FORMAT):
            def projected(method,request_path,*args,**kwargs):
                result=normal_request(method,request_path,*args,**kwargs)
                if method=="GET" and request_path.startswith("/api/items") and isinstance(result,dict) and "capabilities" in result:
                    caps=result["capabilities"]
                    if version!=pa.FORMAT:
                        for k in ("item_actions","restore_action_identities"):caps.pop(k,None)
                    if version==pa.PREVIOUS_FORMAT:
                        for k in ("event_attachment_links","restore_identity_receipts"):caps.pop(k,None)
                return result
            source.request=projected
            archive=Path(self.temp.name)/("historical-"+version[-1]+".zip")
            summary=pa.export_archive(source,archive)
            self.assertEqual(summary["format"],version);self.assertTrue(summary["requires_exact_legacy"])
            self.assertEqual(pa.verify_archive(archive),summary)
            archives[version]=archive
        source.request=normal_request
        # A genuine V2 payload is also a valid V1 once its one historical
        # metadata difference is removed and the record digest is recomputed.
        v1=Path(self.temp.name)/"historical-1.zip"
        with pa.open_archive(archives[pa.PREVIOUS_FORMAT]) as old,zipfile.ZipFile(v1,"w") as out:
            manifest=json.loads(old.read("manifest.json"));manifest["format"]=pa.LEGACY_FORMAT
            for doc in old.namelist():
                if doc.startswith("documents/"):out.writestr(doc,old.read(doc))
            for entry in manifest["items"]:
                record=json.loads(old.read(entry["entry"]));record["item"].pop("archived_at")
                data=pa.encode(record);entry.update(size=len(data),sha256=pa.sha(data));out.writestr(entry["entry"],data)
            out.writestr("manifest.json",pa.encode(manifest))
        archives[pa.LEGACY_FORMAT]=v1
        for version,archive in archives.items():
            with self.subTest(version=version):
                target=self.account("portable-target-"+version[-1]+"@example.test")
                original=target.request
                state=archive.with_suffix(".restore")
                writes=[]
                def no_cap(method,request_path,*args,**kwargs):
                    result=original(method,request_path,*args,**kwargs)
                    if method=="GET" and request_path.startswith("/api/items") and isinstance(result,dict) and "capabilities" in result:
                        result["capabilities"].pop("archive_value_preservation",None)
                    if method=="POST":writes.append(request_path)
                    return result
                target.request=no_cap
                with self.assertRaisesRegex(pa.ArchiveError,"原样恢复"):pa.restore_archive(target,archive,state,confirm=lambda _:True)
                self.assertEqual(writes,[]);self.assertFalse(state.exists());self.assertEqual(target.list_items(),[])
                target.request=original
                lost=[];seen={}
                order=["import","attachments","events"] if pa.has_links(version) else ["import","events","attachments"]
                for part in (*order,None):
                    def intercept(method,request_path,*args,**kwargs):
                        result=original(method,request_path,*args,**kwargs)
                        path_kind=request_path.rsplit("/",1)[-1]
                        if method=="POST" and path_kind in ("import","events","attachments"):
                            self.assertTrue(kwargs.get("exact_values"),(version,request_path,kwargs))
                            key=args[0]["import_id"] if path_kind=="import" else kwargs["retry_key"]
                            if key in seen and pa.has_links(version):
                                self.assertTrue(result["replayed"])
                                self.assertEqual({k:v for k,v in result.items() if k!="replayed"},{k:v for k,v in seen[key].items() if k!="replayed"})
                            seen[key]=result
                            if part==path_kind and part not in lost:
                                lost.append(part);raise pa.ArchiveError("committed response lost")
                        return result
                    target.request=intercept
                    if part is None:pa.restore_archive(target,archive,state,confirm=lambda _:True)
                    else:
                        with self.assertRaisesRegex(pa.ArchiveError,"committed response lost"):
                            pa.restore_archive(target,archive,state,confirm=lambda _:True)
                target.request=original
                self.assertEqual(lost,order)
                restored=target.detail(target.list_items()[0]["id"],relationships=True,actions=True)
                self.assertEqual({k:restored[k] for k in row},row)
                self.assertEqual([pa.count_key(e) for e in restored["events"]],[pa.count_key(event)]*2)
                files={d["name"]:d for d in restored["attachments"]}
                self.assertEqual(set(files),set(originals))
                for name,(data,_) in originals.items():self.assertEqual(target.download(restored["id"],files[name]["id"]),data)
                if pa.has_links(version):
                    self.assertEqual({tuple(e["attachment_ids"]) for e in restored["events"]},
                        {(files["旧原件.jpg"]["id"],),(files["旧原件.webp"]["id"],)})
                else:self.assertTrue(all(e["attachment_ids"]==[] for e in restored["events"]))
                if pa.has_actions(version):
                    self.assertEqual(len(restored["actions"]),1)
                    source_id=restored["actions"][0]["source_event_id"]
                    self.assertEqual(next(e for e in restored["events"] if e["id"]==source_id)["attachment_ids"],[files["旧原件.jpg"]["id"]])
                else:self.assertEqual(restored["actions"],[])

    def test_independent_parent_and_history_only_values_never_require_the_other_marker(self):
        cases=(
            ("parent",{"name":"\ufeff","notes":"旧\u0085内容"},{"kind":"检查","title":"常规历史","notes":"","date":"2026-01-01"}),
            ("event",{"name":"普通父档案","notes":"正常备注"},{"kind":"\u0085","title":"\ufeff","notes":"A\u0085B","date":"2026-01-01"}),
            ("separators",{"name":"普通父档案","notes":"正常备注"},{"kind":"A\u2029B","title":"A\u2028B","notes":"旧\u2029说明","date":"2026-01-01"}),
        )
        for label,row,event in cases:
            source=self.account(f"portable-isolated-{label}@example.test")
            iid=source.request("POST","/api/items/import",{"import_id":uuid4().hex,"rows":[row]},exact_values=label=="parent")["ids"][0]
            source.request("POST",f"/api/items/{iid}/events",event,expected=(201,),retry_key=uuid4().hex,exact_values=label!="parent")
            archive=Path(self.temp.name)/f"isolated-{label}.zip"
            self.assertTrue(pa.export_archive(source,archive)["requires_exact_legacy"])
            target=self.account(f"portable-isolated-target-{label}@example.test");actual=target.request;calls=[]
            def observe(method,path,*args,**kwargs):
                if method=="POST":calls.append((path.rsplit("/",1)[-1],bool(kwargs.get("exact_values"))))
                return actual(method,path,*args,**kwargs)
            target.request=observe
            state=archive.with_suffix(".state")
            pa.restore_archive(target,archive,state,confirm=lambda _:True)
            self.assertEqual(calls,[("import",label=="parent"),("events",label!="parent")])
            restored=target.detail(target.list_items()[0]["id"])
            self.assertEqual({k:restored[k] for k in row},row)
            self.assertEqual(pa.count_key(restored["events"][0]),pa.count_key(event))

    def test_historical_filenames_alone_require_exact_preservation(self):
        source=self.account("portable-filenames-source@example.test")
        iid=source.request("POST","/api/items",{"name":"普通档案"},expected=(201,))["item"]["id"]
        payload=image((19,76,120))
        names=["Repair-🫩.png","a\u0301.png","旧\u2028文件.png","旧\u2029文件.png","\u00a0.png"]
        for filename in names:
            source.request("POST",f"/api/items/{iid}/attachments",expected=(201,),
                multipart=(filename,"image/png",payload),retry_key=uuid4().hex,exact_values=True)
        archive=Path(self.temp.name)/"names-only.zip"
        summary=pa.export_archive(source,archive);self.assertTrue(summary["requires_exact_legacy"])
        target=self.account("portable-filenames-target@example.test");actual=target.request;calls=[]
        def older(method,path,*args,**kwargs):
            result=actual(method,path,*args,**kwargs)
            if method=="GET" and isinstance(result,dict) and "capabilities" in result:result["capabilities"].pop("archive_value_preservation",None)
            if method=="POST":calls.append(path)
            return result
        target.request=older;state=archive.with_suffix(".state")
        with self.assertRaisesRegex(pa.ArchiveError,"原样恢复"):pa.restore_archive(target,archive,state,confirm=lambda _:True)
        self.assertEqual(calls,[]);self.assertFalse(state.exists());self.assertEqual(target.list_items(),[])
        target.request=actual
        pa.restore_archive(target,archive,state,confirm=lambda _:True)
        restored=target.detail(target.list_items()[0]["id"])
        self.assertEqual({d["name"] for d in restored["attachments"]},set(names))
        for d in restored["attachments"]:self.assertEqual(target.download(restored["id"],d["id"]),payload)

    def test_stable_unicode_normalization_of_ordinary_new_items_history_and_actions(self):
        source=self.account("portable-stable-source@example.test")
        target=self.account("portable-stable-target@example.test")
        raw="A\u0897\u0323";alternate="Ạ\u0897"
        iid=source.request("POST","/api/items",{"name":"新物品","model":raw},expected=(201,))["item"]["id"]
        for title in (raw,alternate):
            source.event(iid,{"title":title,"kind":"检查","date":"2026-01-01","notes":title})
            source.request("POST",f"/api/items/{iid}/actions",{"title":title,"due_on":"2027-01-01"},
                expected=(201,),retry_key=uuid4().hex,if_match='"'+source.detail(iid)["updated_at"]+'"')
        detail=source.detail(iid,relationships=True,actions=True)
        self.assertEqual(detail["model"],raw)
        self.assertEqual({e["title"] for e in detail["events"]},{raw,alternate})
        self.assertEqual({a["title"] for a in detail["actions"]},{raw,alternate})
        archive=Path(self.temp.name)/"stable-unicode.zip"
        self.assertTrue(pa.export_archive(source,archive)["requires_exact_legacy"])
        state=archive.with_suffix(".state");pa.restore_archive(target,archive,state,confirm=lambda _:True)
        restored=target.detail(target.list_items()[0]["id"],relationships=True,actions=True)
        self.assertEqual(restored["model"],raw)
        self.assertEqual({e["title"] for e in restored["events"]},{raw,alternate})
        self.assertEqual({a["title"] for a in restored["actions"]},{raw,alternate})

    def test_malformed_original_has_actionable_context_and_no_output(self):
        source=self.account("portable-broken@example.test")
        item=source.request("POST","/api/items",{"name":"需核对的物品"},expected=(201,))["item"]
        iid=item["id"];blob=image((12,34,56))
        source.attachment(iid,{"name":"需核对的原件.png","mime":"image/png"},blob)
        actual=source.download
        # Model a consistent but historically admitted damaged envelope being
        # sent by the source. The downloaded file length remains exact.
        def damaged(*args):
            original=actual(*args)
            return b"broken"+original[6:]
        source.download=damaged
        path=Path(self.temp.name)/"invalid-original.zip"
        with self.assertRaisesRegex(pa.ArchiveError,"需核对的物品.*需核对的原件"):
            pa.export_archive(source,path)
        self.assertFalse(path.exists())


if __name__=="__main__":unittest.main()
