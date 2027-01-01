import assert from "node:assert/strict";
import {test} from "node:test";
import {DatabaseSync} from "node:sqlite";
import {readFileSync} from "node:fs";
import {itemsRoute,itemDetail,getAttachment,drainDeletedAttachments,ownedAttachmentIDsStatement} from "../edge/items.mjs";

class D1 {
  constructor(native){this.native=native}
  prepare(query){
    const db=this.native;
    return {bind(...args){
      const s=db.prepare(query);
      return {
        first:async()=>s.get(...args)??null,
        run:async()=>({meta:{changes:s.run(...args).changes}}),
        all:async()=>({results:s.all(...args)}),
        apply:()=>/^\s*(?:select|with)\b/i.test(query)?{results:s.all(...args)}:{results:[],meta:{changes:s.run(...args).changes}}
      };
    }};
  }
  async batch(stmts){this.native.exec("BEGIN");try{const r=stmts.map(x=>x.apply());this.native.exec("COMMIT");return r;}catch(e){this.native.exec("ROLLBACK");throw e;}}
}
class R2 {
  map=new Map(); failDel=false; failPut=false; delSizes=[];
  async put(k,v){if(this.failPut)throw Error("temporarily unavailable");this.map.set(k,Uint8Array.from(new Uint8Array(v)));}
  async get(k){const v=this.map.get(k);if(!v)return null;return {body:new Blob([v]).stream(),size:v.length};}
  async delete(keys){if(this.failDel)throw Error("temporarily unavailable");const batch=Array.isArray(keys)?keys:[keys];assert.ok(batch.length<=1000);this.delSizes.push(batch.length);for(const k of batch)this.map.delete(k);}
}
function setup(){
  const native=new DatabaseSync(":memory:"); native.exec("PRAGMA foreign_keys=ON; CREATE TABLE users(id TEXT PRIMARY KEY); INSERT INTO users VALUES('owner'),('other');");
  const migration=readFileSync(new URL("../edge/migrations/0002_items.sql",import.meta.url),"utf8");
  for(const stmt of migration.split("--> statement-breakpoint"))native.exec(stmt);
  native.exec(readFileSync(new URL("../edge/migrations/0005_import.sql",import.meta.url),"utf8"));
  native.exec(readFileSync(new URL("../edge/migrations/0007_item_archive.sql",import.meta.url),"utf8"));
  native.exec(readFileSync(new URL("../edge/migrations/0008_receipt_uploads.sql",import.meta.url),"utf8"));
  native.exec(readFileSync(new URL("../edge/migrations/0009_attachment_integrity.sql",import.meta.url),"utf8"));
  native.exec(readFileSync(new URL("../edge/migrations/0012_event_attachments.sql",import.meta.url),"utf8"));
  native.exec(readFileSync(new URL("../edge/migrations/0013_item_actions.sql",import.meta.url),"utf8"));
  const env={DB:new D1(native),BUCKET:new R2()};return {env,native};
}
async function api(env,method,path,value,user="owner",extra={}){
  const file=value instanceof FormData, headers={...(file||value===undefined?{}:{"content-type":"application/json"}),...extra};
  const req=new Request("https://inventory.example"+path,{method,headers,body:file?value:(value===undefined?undefined:JSON.stringify(value))});
  try{return await itemsRoute(req,env,new URL(req.url).pathname,user?{id:user}:null);}catch(e){if(e instanceof Response)return e;throw e;}
}
function fileForm(name,bytes){const f=new FormData();f.set("file",new Blob([bytes]),name);return f;}
const img64={"png": "iVBORw0KGgoAAAANSUhEUgAAAAUAAAAECAIAAADJUWIXAAAAFElEQVR4nGMU8VZmQAJMDKiAEB8AIK0AinYfxRUAAAAASUVORK5CYII=", "jpeg": "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAAEAAUDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDzWiiiuU8o/9k=", "webp": "UklGRjIAAABXRUJQVlA4ICYAAABwAQCdASoFAAQAAUAmJZACdAFAAAD++HyzBskU3I/xb9o/vbCgAA=="};
async function create(env,v={}){const r=await api(env,"POST","/api/items",{name:"显示器",notes:"私人备注",price:"24.70",serial:"SN-049",purchased_on:"2026-01-02",...v});assert.equal(r.status,201);return (await r.json()).item;}
async function upload(env,iid,name,data){return api(env,"POST","/api/items/"+iid+"/attachments",fileForm(name,data));}
test("item lifecycle, ownership, independent detail and dates",async()=>{
  const {env,native}=setup(),a=await create(env),path="/api/items/"+a.id;
  assert.equal(a.price,"24.70");assert.equal((await api(env,"GET",path,undefined,"other")).status,404);
  assert.equal((await api(env,"GET",path,undefined,null)).status,401);
  assert.equal((await api(env,"PATCH",path,{return_until:"2025-03-01"})).status,422);
  assert.equal((await api(env,"PATCH",path,{warranty_until:"2027-02-29"})).status,422);
  assert.equal((await api(env,"PATCH",path,{owner_id:"other"})).status,422);
  let resp=await api(env,"PATCH",path,{model:"S2",currency:"eur",return_until:"2026-01-09"});assert.equal((await resp.json()).item.currency,"EUR");
  resp=await api(env,"POST",path+"/events",{kind:"维修",date:"2026-05-01",title:"更换电源线"});assert.equal(resp.status,201);
  const event=(await resp.json()).item.events[0];assert.equal(event.title,"更换电源线");
  let overview=(await (await api(env,"GET","/api/items")).json()).items[0];
  assert.equal(overview.event_count,1);assert.equal(overview.notes,undefined);assert.equal(overview.serial,undefined);
  assert.equal((await api(env,"DELETE",path+"/events/"+event.id,undefined,"other")).status,404);
  assert.equal((await api(env,"DELETE",path+"/events/"+event.id)).status,200);
  assert.deepEqual((await itemDetail(env,"owner",a.id)).events,[]);
  assert.equal((await api(env,"DELETE",path)).status,200);assert.equal((await api(env,"GET",path)).status,404);native.close();
});
test("private documents preserve original bytes and reject unsupported/mislabeled files",async()=>{
  const {env,native}=setup(),a=await create(env),path="/api/items/"+a.id;
  for(const ext of ["png","jpeg","webp","pdf"]){
    const bytes=ext==="pdf"?Buffer.from("%PDF-1.4\n1 0 obj\n<< >>\nendobj\n%%EOF\n"):Buffer.from(img64[ext],"base64");
    const r=await upload(env,a.id,"原始凭证."+ext,bytes),j=await r.json();assert.equal(r.status,201,JSON.stringify(j));
    const info=j.item.attachments.find(x=>x.name.endsWith("."+ext)),d=await api(env,"GET",path+"/attachments/"+info.id);
    assert.equal(d.status,200);assert.match(d.headers.get("content-disposition"),/^attachment;/);assert.deepEqual(Buffer.from(await d.arrayBuffer()),bytes);
    assert.equal((await api(env,"GET",path+"/attachments/"+info.id,undefined,"other")).status,404);
    assert.equal((await api(env,"DELETE",path+"/attachments/"+info.id,undefined,"other")).status,404);
  }
  assert.equal((await upload(env,a.id,"wrong.png",Buffer.from(img64.webp,"base64"))).status,415);
  assert.equal((await upload(env,a.id,"hello.txt",Buffer.from("test"))).status,415);
  assert.equal((await upload(env,a.id,"small.png",Buffer.alloc(0))).status,422);
  assert.equal((await upload(env,a.id,"broken.pdf",Buffer.from("%PDF-1.4\n"))).status,415);
  const f=(await itemDetail(env,"owner",a.id)).attachments[0];
  assert.equal((await api(env,"DELETE",path+"/attachments/"+f.id)).status,200);
  assert.equal(env.BUCKET.map.size,3);assert.equal((await api(env,"DELETE",path)).status,200);assert.equal(env.BUCKET.map.size,0);native.close();
});
test("upload failure is rolled back, quotas count reservations, failed purges retry",async()=>{
  const {env,native}=setup(),a=await create(env),bytes=Buffer.from(img64.png,"base64");
  env.BUCKET.failPut=true;assert.equal((await upload(env,a.id,"test.png",bytes)).status,503);env.BUCKET.failPut=false;
  assert.equal(native.prepare("SELECT count(*) AS n FROM item_attachments").get().n,0);
  for(let n=0;n<12;n++)assert.equal((await upload(env,a.id,n+".png",bytes)).status,201);
  assert.equal((await upload(env,a.id,"full.png",bytes)).status,409);
  env.BUCKET.failDel=true;assert.equal((await api(env,"DELETE","/api/items/"+a.id)).status,200);
  assert.equal(native.prepare("SELECT count(*) AS n FROM item_discard_queue").get().n,12);
  env.BUCKET.failDel=false;await drainDeletedAttachments(env);await drainDeletedAttachments(env);
  assert.equal(env.BUCKET.map.size,0);assert.equal(native.prepare("SELECT count(*) AS n FROM item_discard_queue").get().n,0);
  native.close();
});
test("account-level cascading removal revokes and clears private files",async()=>{
  const {env,native}=setup(),a=await create(env),bytes=Buffer.from(img64.png,"base64");
  const info=(await (await upload(env,a.id,"scan.png",bytes)).json()).item.attachments[0];
  native.prepare("DELETE FROM users WHERE id=?").run("owner");
  assert.equal(native.prepare("SELECT count(*) AS n FROM items").get().n,0);
  await assert.rejects(getAttachment(env,"owner",a.id,info.id),x=>x.status===404);
  await drainDeletedAttachments(env);assert.equal(env.BUCKET.map.size,0);native.close();
});

test("batch import is atomic and the same request can be safely retried",async()=>{
  const {env,native}=setup(),key="ff".repeat(16),rows=[{name:"投影仪"},{name:"借阅灯",price:"6.90",notes:"备注"}];
  const path="/api/items/import", good={import_id:key,rows};
  let r=await api(env,"POST",path,{import_id:key,rows:[rows[0],{name:"",purchased_on:"2026-02-28"}]});
  assert.equal(r.status,422);assert.match((await r.json()).detail,/第 2 条/);
  assert.equal(native.prepare("SELECT count(*) AS n FROM items").get().n,0);
  r=await api(env,"POST",path,good);assert.equal(r.status,200);const first=await r.json();
  assert.equal(first.imported,2);assert.equal(first.replayed,false);
  const again=await (await api(env,"POST",path,good)).json();assert.equal(again.replayed,true);assert.deepEqual(again.ids,first.ids);
  r=await api(env,"POST",path,{import_id:key,rows:[{name:"不同清单"}]});assert.equal(r.status,409);
  assert.equal(native.prepare("SELECT count(*) AS n FROM items").get().n,2);
  assert.equal((await api(env,"POST",path,good,"other")).status,200);
  assert.equal((await itemDetail(env,"owner",first.ids[1])).price,"6.90");native.close();
});

test("private inventory sheet round-trips through the published importer into an independent account",async()=>{
  const {env,native}=setup();
  const {parseSheet,autoMap,prepareRows}=await import("../web/import-core.js");
  const original=await create(env,{name:"=1+1",brand:"'Field",model:'+型号,1',notes:'带引号 "一"\n第二行',serial:"000512",price:"19.50",currency:"EUR"});
  await api(env,"POST","/api/items",{name:"仅乙方所有"}, "other");
  await api(env,"POST","/api/items/"+original.id+"/events",{title:"保养记录不属于清单",date:"2026-02-22"});
  assert.equal((await api(env,"GET","/api/items/export.csv",undefined,null)).status,401);
  const csv=await api(env,"GET","/api/items/export.csv");
  assert.equal(csv.status,200);assert.match(csv.headers.get("cache-control"),/private, no-store/);
  assert.match(csv.headers.get("content-disposition"),/foliorill-inventory\.csv/);
  const bytes=Buffer.from(await csv.arrayBuffer()),raw=bytes.toString("utf8");
  assert.equal(bytes.subarray(0,3).toString("hex"),"efbbbf");
  assert.ok(raw.includes("'=1+1"));assert.ok(raw.includes("''Field"));assert.ok(raw.includes("'+型号"));assert.equal(/仅乙方所有|保养记录不属于清单/.test(raw),false);
  const sheet=parseSheet(raw),parsed=prepareRows(sheet.data,autoMap(sheet.headers));
  assert.ok(sheet.exported);assert.deepEqual(parsed[0].errors,[]);
  const result=await api(env,"POST","/api/items/import",{import_id:"f".repeat(32),rows:parsed.map(r=>r.value)},"other");
  assert.equal(result.status,200);const id=(await result.json()).ids[0],copy=await itemDetail(env,"other",id);
  for(const k of ["name","brand","model","notes","serial","price","currency","purchased_on"])assert.equal(copy[k],original[k],k);
  assert.deepEqual(copy.events,[]);assert.deepEqual(copy.attachments,[]);native.close();
});

test("full capacity exports all 1000 items in order without duplicating or omitting rows",async()=>{
  const {env,native}=setup(),{parseSheet,prepareRows,autoMap}=await import("../web/import-core.js");
  for(let n=0;n<10;n++){
    const rows=Array.from({length:100},(_,i)=>({name:"实物 "+(100*n+i),serial:"序列"+(100*n+i)}));
    const r=await api(env,"POST","/api/items/import",{import_id:String(n).padStart(32,"0"),rows});assert.equal(r.status,200);
  }
  const resp=await api(env,"GET","/api/items/export.csv");assert.equal(resp.status,200);
  const parsed=parseSheet(await resp.text()),rows=prepareRows(parsed.data,autoMap(parsed.headers));
  assert.equal(rows.length,1000);assert.equal(new Set(rows.map(x=>x.value.serial)).size,1000);
  assert.deepEqual(rows.map(x=>x.value.serial),native.prepare("SELECT serial FROM items WHERE owner_id=? ORDER BY created_at,id").all("owner").map(x=>x.serial));
  assert.ok(rows.every(x=>!x.errors.length));native.close();
});

test("an updated record cannot be overwritten by an already opened edit form",async()=>{
  const {env,native}=setup(),v=await create(env),path="/api/items/"+v.id,header={"If-Match":'"'+v.updated_at+'"'};
  const first=await api(env,"PATCH",path,{model:"新型号"},"owner",header);assert.equal(first.status,200);const fresh=(await first.json()).item;
  assert.equal((await api(env,"PATCH",path,{model:"旧表单改的型号"},"owner",header)).status,412);
  const merged=await api(env,"PATCH",path,{notes:"新备注"},"owner",{"If-Match":'"'+fresh.updated_at+'"'});
  assert.equal(merged.status,200);assert.equal((await merged.json()).item.model,"新型号");native.close();
});
test("long Unicode document names stay below the byte limit and keep the extension",async()=>{
  const {env,native}=setup(),v=await create(env),r=await upload(env,v.id,"家🌿庭凭证".repeat(260)+".PNG",Buffer.from(img64.png,"base64"));
  assert.equal(r.status,201);const name=(await r.json()).item.attachments[0].name;
  assert.ok(Buffer.byteLength(name)<=200);assert.ok(name.endsWith(".png"));assert.equal(name.includes("\ufffd"),false);native.close();
});
test("cascading deletion prioritizes all of its own objects and scheduled maintenance clears a durable backlog",async()=>{
  const {env,native}=setup(),itemsDone=101,perItem=12;
  const other=await api(env,"POST","/api/items",{name:"另一位所有者"},"other");
  const ownOther=(await other.json()).item.id;
  const otherDoc=await api(env,"POST","/api/items/"+ownOther+"/attachments",fileForm("receipt.pdf",Buffer.from("%PDF-1.4\n1 0 obj\n<< >>\nendobj\n%%EOF\n")),"other");
  const otherID=(await otherDoc.json()).item.attachments[0].id;
  const stamp="2027-01-01T00:00:00.000Z",bytes=new Uint8Array([1,2,3]);
  const make=(index)=>String(index).padStart(32,"a");
  native.exec("BEGIN");
  for(let n=0;n<itemsDone;n++){
    const iid=make(n);native.prepare("INSERT INTO items(id,owner_id,name,created_at,updated_at) VALUES(?,'owner',?,?,?)").run(iid,"台灯 "+n,stamp,stamp);
    for(let k=0;k<perItem;k++){
      const id=make(10000+n*perItem+k);
      native.prepare("INSERT INTO item_attachments(id,item_id,name,mime,size,created_at,state) VALUES(?,?,'凭证.pdf','application/pdf',3,?,'ready')").run(id,iid,stamp);
      env.BUCKET.map.set("receipts/"+id+".bin",bytes);
    }
  }
  for(let k=0;k<1201;k++){
    const id=make(k+22000);native.prepare("INSERT INTO item_discard_queue(id) VALUES(?)").run(id);env.BUCKET.map.set("receipts/"+id+".bin",bytes);
  }
  native.exec("COMMIT");
  const [owned,deletion]=await env.DB.batch([ownedAttachmentIDsStatement(env,"owner"),env.DB.prepare("DELETE FROM users WHERE id=?").bind("owner")]);
  assert.equal(owned.results.length,itemsDone*perItem);assert.equal(deletion.meta.changes,1);
  const preferred=owned.results.map(x=>x.id);
  env.BUCKET.failDel=true;await assert.rejects(drainDeletedAttachments(env,{preferred}));assert.equal(native.prepare("SELECT count(*) AS n FROM item_discard_queue").get().n,itemsDone*perItem+1201);
  env.BUCKET.failDel=false;
  const remaining=await drainDeletedAttachments(env,{preferred,globalBatches:0});
  assert.equal(remaining,1201);assert.deepEqual(env.BUCKET.delSizes.slice(-2),[1000,212]);
  for(const id of preferred)assert.equal(env.BUCKET.map.has("receipts/"+id+".bin"),false);
  const app=(await import("../edge/index.mjs")).default;
  let maintenance;await app.scheduled({},env,{waitUntil(promise){maintenance=promise}});await maintenance;
  assert.equal(native.prepare("SELECT count(*) AS n FROM item_discard_queue").get().n,0);
  assert.equal(env.BUCKET.map.size,1);assert.ok(env.BUCKET.map.has("receipts/"+otherID+".bin"));
  native.close();
});

test("account service-record ceiling is independent of item and owner",async()=>{
  const {env,native}=setup(),a=await create(env),b=await create(env,{name:"B"});
  const own=(await api(env,"POST","/api/items",{name:"Neighbor"},"other"));
  assert.equal(own.status,201);const other=(await own.json()).item;
  const createRow=native.prepare("INSERT INTO items(id,owner_id,name,created_at,updated_at) VALUES(?,?,?,?,?)"),
    createEvent=native.prepare("INSERT INTO item_events VALUES(?,?,?,?,?,?,?)"),
    stamp="2027-01-01T00:00:00.000Z",rid=()=>crypto.randomUUID().replaceAll("-","");
  let firstItem,firstEvent;
  native.exec("BEGIN");
  for(let i=0;i<10;i++){
    const k=rid();createRow.run(k,"owner","Fixture",stamp,stamp);
    for(let n=0;n<500;n++){const e=rid();createEvent.run(e,k,"维修","Example","2027-01-01","",stamp);if(!firstItem){firstItem=k;firstEvent=e;}}
  }
  native.exec("COMMIT");
  const event={title:"New service",date:"2027-02-01"},route=id=>"/api/items/"+id+"/events";
  let denied=await api(env,"POST",route(a.id),event);assert.equal(denied.status,409);assert.match((await denied.json()).detail,/5000/);
  assert.equal((await api(env,"DELETE",route(firstItem)+"/"+firstEvent)).status,200);
  const results=await Promise.all([api(env,"POST",route(a.id),event),api(env,"POST",route(b.id),event)]);
  assert.deepEqual(results.map(r=>r.status).sort(),[201,409]);
  assert.equal((await api(env,"POST",route(other.id),event,"other")).status,201);
  assert.equal(native.prepare("SELECT count(*) AS n FROM item_events e JOIN items i ON e.item_id=i.id WHERE i.owner_id='owner'").get().n,5000);
  assert.deepEqual(native.prepare("PRAGMA foreign_key_check").all(),[]);
  native.close();
});

test("receipt retries deal with lost acknowledgements, races, capacity and storage outages", async()=>{
  const {env,native}=setup(),one=await create(env),two=await create(env),key="a".repeat(32),body="%PDF-1.4\nfirst\n%%EOF\n";
  const send=(iid,bytes=body,name="receipt.pdf",user="owner",k=key)=>
    api(env,"POST","/api/items/"+iid+"/attachments",fileForm(name,bytes),user,{"Idempotency-Key":k});
  try{
    env.BUCKET.failPut=true;
    assert.equal((await send(one.id)).status,503);
    assert.equal((await itemDetail(env,"owner",one.id)).attachments.length,0);
    env.BUCKET.failPut=false;
    const attempts=await Promise.all(Array.from({length:6},()=>send(one.id)));
    assert.ok(attempts.every(r=>r.status===201));
    const results=await Promise.all(attempts.map(r=>r.json())),a=results[0].item.attachments;
    assert.equal(a.length,1);assert.equal(results.filter(r=>!r.replayed).length,1);
    assert.ok(results.every(r=>r.item.attachments.length===1&&r.item.attachments[0].id===a[0].id));
    const stamp=(await itemDetail(env,"owner",one.id)).updated_at;
    const retry=await(await send(one.id)).json();assert.equal(retry.replayed,true);assert.equal(retry.item.updated_at,stamp);
    assert.equal(env.BUCKET.map.size,1);
    assert.equal(await new Response((await getAttachment(env,"owner",one.id,a[0].id)).body).text(),body);
    assert.equal((await send(one.id,body.replace("first","other"))).status,409);
    assert.equal((await send(one.id,body,"other.pdf")).status,409);
    assert.equal((await send(one.id,body,"receipt.pdf","owner","bad")).status,422);
    assert.equal((await send(one.id,body,"receipt.pdf","other")).status,404);
    assert.equal((await send(two.id)).status,201);assert.equal(env.BUCKET.map.size,2);
    for(let i=1;i<12;i++)assert.equal((await upload(env,one.id,"archive"+i+".pdf",body)).status,201);
    assert.equal((await send(one.id,body,"receipt.pdf","owner","b".repeat(32))).status,409);
    const atLimit=await(await send(one.id)).json();assert.ok(atLimit.replayed);assert.equal(atLimit.item.attachments.length,12);
    assert.equal((await api(env,"DELETE","/api/items/"+one.id+"/attachments/"+a[0].id)).status,200);
    assert.equal((await send(one.id)).status,410);assert.equal((await itemDetail(env,"owner",one.id)).attachments.length,11);
    const removed=native.prepare("SELECT attachment_id,upload_digest,expires_at-unixepoch() as ttl FROM item_receipt_uploads WHERE item_id=? AND upload_key=?").get(one.id,key);
    assert.equal(removed.attachment_id,null);assert.equal(removed.upload_digest,null);assert.ok(removed.ttl>86390&&removed.ttl<=86400);
    assert.equal((await send(one.id,body,"receipt.pdf","owner","c".repeat(32))).status,201);
    native.prepare("UPDATE item_receipt_uploads SET expires_at=unixepoch()-1 WHERE item_id=? AND upload_key=?").run(one.id,key);
    await drainDeletedAttachments(env);
    assert.equal(native.prepare("SELECT count(*) n FROM item_receipt_uploads WHERE item_id=? AND upload_key=?").get(one.id,key).n,0);
    await api(env,"DELETE","/api/items/"+one.id);assert.equal(env.BUCKET.map.size,1);
    assert.equal(native.prepare("SELECT count(*) AS n FROM item_receipt_uploads WHERE item_id=?").get(one.id).n,0);
  }finally{native.close();}
});

test("removing a confirmed receipt also cancels a slower overlapping upload",async()=>{
  const {env,native}=setup(),item=await create(env),path="/api/items/"+item.id+"/attachments";
  const key={"Idempotency-Key":"e".repeat(32)},file=()=>fileForm("receipt.pdf","%PDF-1.4\n1 0 obj\nendobj\n%%EOF\n");
  let started,release,first=true;
  const waiting=new Promise(done=>{started=done}),resume=new Promise(done=>{release=done}),put=env.BUCKET.put.bind(env.BUCKET);
  env.BUCKET.put=async(...args)=>{if(first){first=false;started();await resume;}return put(...args);};
  const send=()=>api(env,"POST",path,file(),"owner",key);
  try{
    const slow=send();await waiting;
    const won=await send();assert.equal(won.status,201);const rid=(await won.json()).item.attachments[0].id;
    assert.equal((await api(env,"DELETE",path+"/"+rid)).status,200);
    release();assert.equal((await slow).status,410);assert.equal(env.BUCKET.map.size,0);
    assert.equal((await itemDetail(env,"owner",item.id)).attachments.length,0);
    assert.equal((await send()).status,410);
  }finally{release();native.close();}
});
test("an interrupted unfinished receipt releases its reservation during cleanup",async()=>{
  const {env,native}=setup(),item=await create(env),path="/api/items/"+item.id+"/attachments",key={"Idempotency-Key":"f".repeat(32)};
  const send=()=>api(env,"POST",path,fileForm("receipt.pdf","%PDF-1.4\ntest\n%%EOF\n"),"owner",key);
  try{
    env.BUCKET.failPut=true;assert.equal((await send()).status,503);
    native.prepare("UPDATE item_attachments SET created_at='2000-01-01T00:00:00.000Z' WHERE item_id=? AND state='staging'").run(item.id);
    await drainDeletedAttachments(env);
    assert.equal(native.prepare("SELECT count(*) n FROM item_receipt_uploads WHERE item_id=?").get(item.id).n,0);
    env.BUCKET.failPut=false;assert.equal((await send()).status,201);assert.equal(env.BUCKET.map.size,1);
  }finally{native.close();}
});

test("manual creation retries reuse only the same owner's original request",async()=>{
  const {env,native}=setup(),key="3".repeat(32),header={"Idempotency-Key":key},body={name:"同款无线耳机",serial:"000389"};
  const create=(user="owner",data=body,h=header)=>api(env,"POST","/api/items",data,user,h);
  const calls=await Promise.all([create(),create(),create()]);
  assert.ok(calls.every(r=>r.status===201));
  const got=await Promise.all(calls.map(r=>r.json())),iid=got[0].item.id;
  assert.equal(new Set(got.map(r=>r.item.id)).size,1);
  assert.equal(got.filter(x=>x.replayed).length,2);
  assert.equal((await create("owner",{name:"不同资料"})).status,409);
  assert.equal((await create("owner",body,{"Idempotency-Key":"bad"})).status,422);
  await api(env,"PATCH","/api/items/"+iid,{model:"其他设备修改"});
  assert.equal((await(await create()).json()).item.model,"其他设备修改");
  const other=(await(await create("other")).json()).item.id;
  const fresh=(await(await create("owner",body,{"Idempotency-Key":"4".repeat(32)})).json()).item.id;
  const imported=(await(await api(env,"POST","/api/items/import",{import_id:key,rows:[body]})).json()).ids[0];
  assert.equal(new Set([iid,other,fresh,imported]).size,4);
  assert.equal((await api(env,"DELETE","/api/items/"+iid)).status,200);
  assert.equal((await create()).status,410);
  assert.equal((await(await api(env,"GET","/api/items")).json()).items.length,2);
  const r=native.prepare("SELECT digest,result_json FROM item_import_batches WHERE owner_id=? AND batch_id=?").get("owner","create:"+key);
  assert.equal(r.digest,"");assert.equal(r.result_json,"{}");
});

test("service entry retries protect original records and deletions",async()=>{
  const {env,native}=setup(),one=await create(env),two=await create(env),other=(await(await api(env,"POST","/api/items",{name:"另一账户的显示器"},"other")).json()).item;
  try{
    const key="7".repeat(32),headers={"Idempotency-Key":key},body={kind:"保养",title:"镜头清洁",date:"2026-12-30"};
    const save=(iid=one.id,user="owner",data=body,h=headers)=>api(env,"POST","/api/items/"+iid+"/events",data,user,h);
    const results=await Promise.all([save(),save(),save()]);assert.ok(results.every(r=>r.status===201));
    const got=await Promise.all(results.map(r=>r.json())),eid=got[0].item.events[0].id;
    assert.ok(got.every(r=>r.item.events.length===1));assert.equal(got.filter(r=>r.replayed).length,2);
    assert.equal(new Set(got.map(r=>r.item.updated_at)).size,1);
    assert.equal((await save(one.id,"owner",{...body,notes:"另一次"})).status,409);
    assert.equal((await save(one.id,"owner",body,{"Idempotency-Key":"bad"})).status,422);
    assert.equal((await save(one.id,"other")).status,404);assert.equal((await save(two.id)).status,409);
    assert.equal((await api(env,"DELETE","/api/items/"+two.id+"/events/"+eid)).status,404);
    assert.ok((await(await save()).json()).replayed);
    assert.equal((await save(other.id,"other")).status,201);
    assert.equal((await api(env,"DELETE","/api/items/"+one.id+"/events/"+eid)).status,200);
    assert.equal((await save()).status,410);
    const tomb=k=>native.prepare("SELECT digest,result_json FROM item_import_batches WHERE owner_id=? AND batch_id=?").get("owner","event:"+k);
    assert.equal(tomb(key).digest,"");assert.equal(tomb(key).result_json,"{}");
    const next="8".repeat(32),h={"Idempotency-Key":next};
    assert.equal((await save(one.id,"owner",body,h)).status,201);
    await api(env,"DELETE","/api/items/"+one.id);
    assert.equal((await save(one.id,"owner",body,h)).status,404);
    assert.equal(tomb(next).digest,"");assert.equal(tomb(next).result_json,"{}");
  }finally{native.close();}
});

test("an outdated event removal cannot erase a revised record or invalidate its creation receipt",async()=>{
  const {env,native}=setup(), item=await create(env), path="/api/items/"+item.id;
  try{
    const draft={title:"原检查",kind:"检查",date:"2026-01-02",notes:"原说明"},key={"Idempotency-Key":"e".repeat(32)};
    const before=(await(await api(env,"POST",path+"/events",draft,"owner",key)).json()).item;
    const eid=before.events[0].id,endpoint=path+"/events/"+eid,old={"If-Match":'"'+before.updated_at+'"'};
    const changed=await api(env,"PATCH",endpoint,{title:"已复核的新记录",notes:"保存另一窗口的修改"},"owner",old);
    assert.equal(changed.status,200);const current=(await changed.json()).item,reviewed={"If-Match":'"'+current.updated_at+'"'};
    assert.equal((await api(env,"DELETE",endpoint,undefined,"other",reviewed)).status,404);
    assert.equal((await api(env,"DELETE",endpoint,undefined,"owner",old)).status,412);
    assert.deepEqual((await(await api(env,"GET",path)).json()).item,current);
    assert.deepEqual(await(await api(env,"POST",path+"/events",draft,"owner",key)).json(),{item:current,replayed:true});
    const removed=await api(env,"DELETE",endpoint,undefined,"owner",reviewed);
    assert.equal(removed.status,200);assert.deepEqual((await removed.json()).item.events,[]);
    assert.equal((await api(env,"POST",path+"/events",draft,"owner",key)).status,410);
    assert.equal((await api(env,"DELETE",endpoint,undefined,"owner",reviewed)).status,404);
    const legacy=(await(await api(env,"POST",path+"/events",draft)).json()).item.events[0].id;
    assert.equal((await api(env,"DELETE",path+"/events/"+legacy)).status,200);
    const racing=(await(await api(env,"POST",path+"/events",draft)).json()).item;
    const target=path+"/events/"+racing.events[0].id,stamp={"If-Match":'"'+racing.updated_at+'"'};
    const race=await Promise.all([
      api(env,"PATCH",target,{title:"并发复核结果"},"owner",stamp),
      api(env,"DELETE",target,undefined,"owner",stamp)
    ]);
    const statuses=race.map(r=>r.status);
    assert(statuses[0]===200&&statuses[1]===412||statuses[0]===404&&statuses[1]===200,statuses);
    assert.deepEqual((await(await api(env,"GET",path)).json()).item.events.map(x=>x.title),statuses[0]===200?["并发复核结果"]:[]);
  }finally{native.close();}
});

test("repair record edits preserve identity, original creation time and ownership",async()=>{
  const {env,native}=setup(), item=await create(env), path="/api/items/"+item.id;
  const draft={kind:"检查",title:"服务单",date:"2026-12-03",notes:"旧说明"};
  const key={"Idempotency-Key":"d".repeat(32)};
  const made=await api(env,"POST",path+"/events",draft,"owner",key);
  assert.equal(made.status,201);
  const base=(await made.json()).item, event=base.events[0], endpoint=path+"/events/"+event.id;
  const headers={"If-Match":'"'+base.updated_at+'"'};
  const stamp=native.prepare("SELECT created_at FROM item_events WHERE id=?").get(event.id).created_at;
  assert.equal((await api(env,"PATCH",endpoint,{title:"盲写"})).status,428);
  assert.equal((await api(env,"PATCH",endpoint,{title:"他人更新"},"other",headers)).status,404);
  const wrong=await create(env,{name:"另一台设备"});
  assert.equal((await api(env,"PATCH","/api/items/"+wrong.id+"/events/"+event.id,{title:"错误设备"},"owner",{"If-Match":'"'+wrong.updated_at+'"'})).status,404);
  for (const body of [{title:""},{date:null},{date:"2026-02-30"},{id:"x"},{notes:"\0"}])
    assert.equal((await api(env,"PATCH",endpoint,body,"owner",headers)).status,422);
  const result=await Promise.all([
    api(env,"PATCH",endpoint,{notes:"已核对维修编号"},"owner",headers),
    api(env,"PATCH",endpoint,{date:"2026-12-05"},"owner",headers),
  ]);
  assert.deepEqual(result.map(r=>r.status).sort(),[200,412]);
  const revised=(await (await api(env,"GET",path)).json()).item;
  assert.notEqual(revised.updated_at,base.updated_at);
  assert.equal(revised.events.length,1);
  assert.equal(revised.events[0].id,event.id);
  assert.equal(revised.events[0].kind,"检查");
  assert.equal(native.prepare("SELECT created_at FROM item_events WHERE id=?").get(event.id).created_at,stamp);
  assert.equal((await api(env,"PATCH",endpoint,{title:"旧页面覆盖"},"owner",headers)).status,412);
  const latest={"If-Match":'"'+revised.updated_at+'"'};
  const unchanged=await api(env,"PATCH",endpoint,{title:revised.events[0].title},"owner",latest);
  assert.deepEqual((await unchanged.json()).item,revised);
  const replay=await api(env,"POST",path+"/events",draft,"owner",key);
  assert.equal(replay.status,201);
  assert.deepEqual(await replay.json(),{item:revised,replayed:true});
  assert.equal((await api(env,"DELETE",endpoint)).status,200);
  assert.equal((await api(env,"POST",path+"/events",draft,"owner",key)).status,410);
  assert.equal((await api(env,"PATCH",endpoint,{title:"不能复活"},"owner",latest)).status,404);
  assert.deepEqual((await (await api(env,"GET",path)).json()).item.events,[]);
});

test("identity reservation cleanup and late R2 delivery preserve the exactly committed replacement",async()=>{
  const {env,native}=setup(),item=await create(env),iid=item.id,path="/api/items/"+iid,route=path+"/attachments?include=relationships";
  const pdf=Buffer.from("%PDF-1.4\n% delayed synthetic original\n%%EOF\n"),key="13".repeat(16),heads={"Idempotency-Key":key,"If-Match":'"'+item.updated_at+'"',"X-Foliorill-Response":"identity"};
  const put=env.BUCKET.put.bind(env.BUCKET);let begin,release;const started=new Promise(r=>begin=r),gate=new Promise(r=>release=r);let first=true;
  env.BUCKET.put=async(k,data,opts)=>{if(first){first=false;begin();await gate;}return put(k,data,opts);};
  const pending=api(env,"POST",route,fileForm("same.pdf",pdf),"owner",heads);
  try{
    await started;
    const stage=native.prepare("SELECT attachment_id,state FROM item_receipt_uploads u JOIN item_attachments a ON a.id=u.attachment_id WHERE u.item_id=? AND upload_key=?").get(iid,key);
    assert.equal(stage.state,"staging");assert.equal((await itemDetail(env,"owner",iid,null,true)).attachments.length,0);
    assert.equal((await api(env,"POST",route,fileForm("same.pdf",pdf),"owner",{"Idempotency-Key":key})).status,409);
    assert.equal((await api(env,"POST",route,fileForm("same.pdf",pdf),"owner",{...heads,"If-Match":'"2026-01-01T00:00:00.000Z"'})).status,409);
    // The scheduled cleanup may remove a reservation which never committed.
    native.prepare("UPDATE item_attachments SET created_at='2000-01-01T00:00:00.000Z' WHERE id=?").run(stage.attachment_id);
    await drainDeletedAttachments(env);assert.equal(native.prepare("SELECT identity_abandoned AS abandoned FROM item_receipt_uploads WHERE item_id=? AND upload_key=?").get(iid,key).abandoned,1);
    assert.equal((await api(env,"POST",route,fileForm("same.pdf",pdf),"owner",{"Idempotency-Key":key})).status,409);
    const resumed=await api(env,"POST",route,fileForm("same.pdf",pdf),"owner",heads);assert.equal(resumed.status,201,await resumed.clone().text());
    const ack=await resumed.json();assert.notEqual(ack.entry_id,stage.attachment_id);assert.equal(ack.replayed,false);
    release();const late=await pending;
    assert.equal(late.status,201,await late.clone().text());assert.deepEqual(await late.json(),{...ack,replayed:true});
    assert.deepEqual([...env.BUCKET.map.keys()],["receipts/"+ack.entry_id+".bin"]);
    assert.deepEqual(Buffer.from(await (await api(env,"GET",path+"/attachments/"+ack.entry_id)).arrayBuffer()),pdf);
    assert.equal(native.prepare("SELECT count(*) AS n FROM item_discard_queue").get().n,0);
    const current=await itemDetail(env,"owner",iid);assert.equal(current.updated_at,ack.updated_at);assert.equal(current.attachments.length,1);
  }finally{release();await pending;native.close();}
});
