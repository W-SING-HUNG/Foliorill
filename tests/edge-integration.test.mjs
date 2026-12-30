import test from "node:test";
import assert from "node:assert/strict";
import {DatabaseSync} from "node:sqlite";
import {readFileSync,readdirSync} from "node:fs";
import {spawnSync} from "node:child_process";
import app from "../edge/index.mjs";

function fixture(){
  const native=new DatabaseSync(":memory:");native.exec("PRAGMA foreign_keys=ON");
  let dir=new URL("../edge/migrations/",import.meta.url);
  for(const name of readdirSync(dir).filter(s=>s.endsWith(".sql")).sort())
    for(const statement of readFileSync(new URL(name,dir),"utf8").split("--> statement-breakpoint"))if(statement.trim())native.exec(statement);
  const make=(sql,args=[])=>{
    const q=native.prepare(sql);
    const execute=()=>{
      if(/\bRETURNING\b/i.test(sql))return {results:q.all(...args),meta:{changes:native.prepare("SELECT changes() n").get().n}};
      if(/^\s*(SELECT|WITH)\b/i.test(sql))return {results:q.all(...args),meta:{changes:0}};
      return {results:[],meta:{changes:q.run(...args).changes}};
    };
    return {bind:(...a)=>make(sql,a),async first(){return q.get(...args)??null},async all(){return {results:q.all(...args)}},async run(){return execute()},execute};
  };
  const DB={prepare:make,async batch(stmts){native.exec("BEGIN");try{const rs=stmts.map(q=>q.execute());native.exec("COMMIT");return rs}catch(e){native.exec("ROLLBACK");throw e}}};
  const store=new Map();
  const BUCKET={async put(k,data){store.set(k,new Uint8Array(data))},async head(k){return store.has(k)?{size:store.get(k).length}:null},async get(k){return store.has(k)?{body:new Blob([store.get(k)]).stream(),size:store.get(k).length}:null},async delete(key){for(const k of [].concat(key))store.delete(k)}};
  const env={DB,BUCKET};
  function client(){let cookie="";return async(method,path,body,headers={})=>{
    const opts={method,headers:{Origin:"https://foliorill.example","CF-Connecting-IP":"192.0.2.4",Cookie:cookie,...headers}};
    if(body!==undefined){if(body instanceof FormData)opts.body=body;else{opts.body=JSON.stringify(body);opts.headers["Content-Type"]="application/json";}}
    const res=await app.fetch(new Request("https://foliorill.example"+path,opts),env);
    if(res.headers.has("Set-Cookie"))cookie=res.headers.get("Set-Cookie").split(";")[0];
    return res;
  }}
  return {client,native,env};
}
test("two households share a limited snapshot, save a copy, and revoke the original link",async()=>{
  const {client,native}=fixture(),a=client(),b=client(),anon=client();
  try{
    assert.equal((await a("GET","/api/health")).status,200);
    assert.equal((await anon("GET","/app")).status,303);
    for(const [c,email] of [[a,"left@example.test"],[b,"right@example.test"]]){
      const r=await c("POST","/api/auth/register",{name:"记录人",email,password:"Fields of clover 2027!"});
      assert.equal(r.status,201,await r.text());
    }
    const item=await (await a("POST","/api/items",{name:"相机",brand:"F35",serial:"not-shared",notes:"只有原主可读",warranty_until:"2099-03-01"})).json();
    const id=item.item.id,p="/api/items/"+id;
    const o=await a("POST",p+"/passes",{fields:["brand"],expires_days:3});
    assert.equal(o.status,201);const share=(await o.json()).pass,publicURL=share.url.replace("/p/","/api/public/");
    await a("PATCH",p,{brand:"new brand"});
    assert.deepEqual((await (await anon("GET",publicURL)).json()).item,{name:"相机",brand:"F35"});
    assert.equal((await anon("POST",publicURL+"/save",{})).status,401);
    const s=await (await b("POST",publicURL+"/save",{})).json();
    assert.ok(s.created,JSON.stringify(s));assert.equal((await (await b("POST",publicURL+"/save",{})).json()).created,false);
    const saved=(await (await b("GET","/api/items/"+s.item_id)).json()).item;
    assert.equal(saved.serial,"");assert.equal(saved.notes,"");assert.equal(saved.brand,"F35");assert.equal(saved.warranty_until,null);
    const receipt=Buffer.from("%PDF-1.4\n1 0 obj\n<< >>\nendobj\n%%EOF\n"),f=new FormData();f.set("file",new Blob([receipt],{type:"application/pdf"}),"凭证.pdf");
    assert.equal((await a("POST",p+"/attachments",f)).status,201);
    const r=await a("GET",p+"/export.zip");assert.equal(r.status,200);
    const zip=Buffer.from(await r.arrayBuffer());
    const inspect=spawnSync("python",["-c","import sys,io,zipfile,json; z=zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())); assert z.testzip() is None; assert json.loads(z.read('inventory.json'))['item']['name']=='相机'; assert z.read('files/01-凭证.pdf').startswith(b'%PDF-'); assert 'index.html' in z.namelist()"],{input:zip});
    assert.equal(inspect.status,0,inspect.stderr.toString());const cal=await (await a("GET","/api/calendar.ics")).text();assert.match(cal,/DTSTART;VALUE=DATE:20990301/);
    assert.equal((await a("DELETE",p+"/passes/"+share.id)).status,204);assert.equal((await anon("GET",publicURL)).status,404);
    assert.equal((await b("GET","/api/items/"+s.item_id)).status,200);
  }finally{native.close();}
});

test("a household can enable, update, rotate, and revoke its limited calendar feed",async()=>{
  const {client,native,env}=fixture(),a=client(),b=client(),v=client(),manage="/api/calendar/subscription";
  try{
    for(const [c,email] of [[a,"a@calendar.test"],[b,"b@calendar.test"]])assert.equal((await c("POST","/api/auth/register",{name:"记录人",email,password:"Calendars on the sea 9912!"})).status,201);
    assert.equal((await v("GET",manage)).status,401);
    assert.deepEqual(await (await a("GET",manage)).json(),{available:false,active:false,created_at:null});
    assert.equal((await a("POST",manage,{})).status,409);
    env.FOLIORILL_PUBLIC_ORIGIN="https://calendar.example.test";env.FOLIORILL_CALENDAR_SUBSCRIPTIONS="1";
    const item=(await (await a("POST","/api/items",{name:"镜头",notes:"private-note",serial:"private-serial",warranty_until:"2099-04-01"})).json()).item;
    await b("POST","/api/items",{name:"家庭B专属物品",warranty_until:"2099-01-01"});
    const res=await a("POST",manage,{tz_offset:480});assert.equal(res.status,201);
    const url=new URL((await res.json()).url);assert.equal(url.origin,"https://calendar.example.test");
    assert.deepEqual((await (await a("GET",manage)).json()).active,true);assert.equal((await (await b("GET",manage)).json()).active,false);
    const first=await (await v("GET",url.pathname)).text();
    assert.match(first,/镜头/);assert.match(first,/DTSTART;VALUE=DATE:20990401/);assert.match(first,/TRIGGER:-P3D/);
    assert.doesNotMatch(first,/家庭B专属物品|private-note|private-serial/);
    assert.equal(await (await v("GET",url.pathname)).text(),first);assert.equal((await v("HEAD",url.pathname)).status,200);
    await a("PATCH","/api/items/"+item.id,{name:"镜头已更名",warranty_until:"2099-04-19"});
    assert.match(await (await v("GET",url.pathname)).text(),/DTSTART;VALUE=DATE:20990419/);
    const fresh=new URL((await (await a("POST",manage,{tz_offset:0})).json()).url).pathname;
    assert.notEqual(fresh,url.pathname);assert.equal((await v("GET",url.pathname)).status,404);assert.equal((await v("GET",fresh)).status,200);
    env.FOLIORILL_CALENDAR_SUBSCRIPTIONS="0";assert.equal((await v("GET",fresh)).status,404);assert.equal((await a("DELETE",manage)).status,204);
    env.FOLIORILL_CALENDAR_SUBSCRIPTIONS="1";assert.equal((await v("GET",fresh)).status,404);
  }finally{native.close()}
});
test("readiness requires database migrations and the private storage binding",async()=>{
  const {client,native,env}=fixture(),read=client();
  try{
    assert.equal((await read('GET','/api/health')).status,200);
    const bucket=env.BUCKET;delete env.BUCKET;
    assert.equal((await read('GET','/api/health')).status,503);env.BUCKET=bucket;
    native.exec("DROP TABLE calendar_links");
    assert.equal((await read('GET','/api/health')).status,503);
  }finally{native.close();}
});

test("a stale bound browser cannot write another account or clear its session",async()=>{
  const {client,native}=fixture(),old=client(),current=client(),guest=client();
  try{
    const pw="Sample book and leaves";
    const reg=async(c,n)=>{const r=await c("POST","/api/auth/register",{email:n+"@example.test",name:n,password:pw});assert.equal(r.status,201);return r.json()};
    const a=await reg(old,"old"),b=await reg(current,"current"),h={"X-Foliorill-Account-ID":a.user.id};
    const recover={email:"old@example.test",recovery_code:a.recovery_code,new_password:"Sample recovery book leaf"};
    for(const [method,p,body] of [
      ["GET","/api/auth/me"],["GET","/api/items"],["POST","/api/items",{name:"old tab data"}],
      ["PATCH","/api/auth/profile",{name:"wrong owner"}],["POST","/api/items/import",{import_id:"a".repeat(32),rows:[{name:"Old table"}]}],
      ["POST","/api/auth/logout",{}],["POST","/api/auth/recover",recover]
    ]){
      const r=await current(method,p,body,h);
      assert.equal(r.status,409,p);assert.equal((await r.json()).code,"ACCOUNT_CHANGED");
    }
    assert.deepEqual(await(await current("GET","/api/items")).json(),{items:[],capabilities:{archive_status:true,restore_empty:true,attachment_idempotency:true,creation_idempotency:true,event_idempotency:true,pass_idempotency:true}});
    assert.equal((await(await current("GET","/api/auth/me")).json()).user.name,"current");
    assert.equal((await guest("GET","/api/items",undefined,h)).status,401);
    const recovery=await current("POST","/api/auth/recover",recover);
    assert.equal(recovery.status,409);assert.equal((await recovery.json()).code,"ACCOUNT_CHANGED");
    assert.equal((await(await current("GET","/api/auth/me")).json()).user.id,b.user.id);
    assert.equal((await old("POST","/api/items",{name:"old own data"},h)).status,201);
    assert.equal((await old("POST","/api/auth/recover",recover)).status,200);
    assert.equal((await old("GET","/api/auth/me")).status,401);
    assert.equal((await current("POST","/api/items",{name:"Current account record"})).status,201);
  }finally{native.close();}
});

test("service desk packet matches the explicit selection and rejects stale or unavailable records",async()=>{
  const {client,native,env}=fixture(),a=client(),b=client(),v=client();
  try{
    for(const [c,name] of [[a,"first"],[b,"other"]]){
      const r=await c("POST","/api/auth/register",{email:name+"@example.test",name,password:"Long-amber-leaf-2027+"});assert.equal(r.status,201);
    }
    const account=(await(await a("GET","/api/auth/me")).json()).user.id;
    let item=(await(await a("POST","/api/items",{name:"相机 {{sections}}",brand:"山径",price:"123.40",currency:"HKD",serial:"HIDDEN-SERIAL",notes:"HIDDEN-NOTE"})).json()).item;
    const path="/api/items/"+item.id,route=path+"/service-kit.zip";
    for(const title of ["光圈检查","HIDDEN-EVENT"]){
      item=(await(await a("POST",path+"/events",{date:"2026-03-13",kind:"检查",title,notes:"HIDDEN-EVENT-NOTE"})).json()).item;
    }
    const pdf="%PDF-1.4\n% selected-original\n%%EOF\n";
    for(const [name,src] of [["检修 #1.pdf",pdf],["HIDDEN-FILE.pdf","%PDF-1.4\n% HIDDEN-CONTENT\n%%EOF\n"]]){
      const form=new FormData();form.set("file",new Blob([src],{type:"application/pdf"}),name);item=(await(await a("POST",path+"/attachments",form)).json()).item;
    }
    const f=item.attachments.find(f=>f.name==="检修 #1.pdf").id,e=item.events.find(e=>e.title==="光圈检查").id;
    const body={purpose:"repair",description:"屏幕异常\n<细节>",request:"检查镜头",fields:["brand","price"],event_ids:[e],attachment_ids:[f],expected_updated_at:item.updated_at};
    assert.equal((await v("POST",route,body)).status,401);assert.equal((await b("POST",route,body)).status,404);
    assert.equal((await(await b("POST",route,body,{"X-Foliorill-Account-ID":account})).json()).code,"ACCOUNT_CHANGED");
    const response=await a("POST",route,body);assert.equal(response.status,200);assert.equal(response.headers.get("Content-Type"),"application/zip");
    assert(!response.headers.get("content-disposition").includes(item.id.slice(0,8)));
    const inspect=spawnSync("python",["-c",`import sys,io,zipfile
z=zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())); assert z.testzip() is None
assert z.namelist()==['index.html','request.txt','files/01-检修 #1.pdf']; assert z.read(z.namelist()[-1])==b'%PDF-1.4\\n% selected-original\\n%%EOF\\n'
html=z.read('index.html').decode();plain=z.read('request.txt').decode()
for doc in [html,plain]:
    for v in ['山径','123.40 HKD','光圈检查','检查镜头','检修 #1.pdf','{{sections}}']:assert v in doc,v
    for v in ['HIDDEN',*sys.argv[1:]]:assert v not in doc,v
assert '&lt;细节&gt;' in html and '<细节>' in plain and '@media print' in html`,account,item.id,e,f],{input:Buffer.from(await response.arrayBuffer())});
    assert.equal(inspect.status,0,inspect.stderr.toString());
    for(const change of [{fields:["notes"]},{fields:["brand","brand"]},{description:"a".repeat(2001)},{description:"line\u0000value"},{purpose:"invalid"},{tz_offset:true},{tz_offset:841},{tz_offset:"480"},{tz_offset:3.25},{notes:"unexpected"},{event_ids:["bad-id"]}]){
      const r=await a("POST",route,{...body,...change});assert.equal(r.status,422,await r.text());
    }
    for(const change of [{event_ids:["f".repeat(32)]},{attachment_ids:["f".repeat(32)]},{expected_updated_at:"old"}]){
      const r=await a("POST",route,{...body,...change});assert.equal(r.status,409,await r.text());
    }
    const dates=[];
    for(const offset of [-840,840]){
      const r=await a("POST",route,{...body,tz_offset:offset,attachment_ids:[]});assert.equal(r.status,200);
      const bytes=Buffer.from(await r.arrayBuffer()),expected=new Date(Date.now()+offset*60000).toISOString().slice(0,10);dates.push(expected);
      const check=spawnSync("python",["-c","import io,sys,zipfile; z=zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())); assert all(sys.argv[1] in z.read(n).decode() for n in ['request.txt','index.html'])",expected],{input:bytes});
      assert.equal(check.status,0,check.stderr.toString());
    }
    assert.notEqual(...dates);
    await env.BUCKET.delete(["receipts/"+f+".bin"]);
    assert.equal((await a("POST",route,body)).status,410);
    const edit=(await(await a("POST",path+"/events",{date:"2026-04-04",title:"新检查"})).json()).item;
    assert.notEqual(edit.updated_at,body.expected_updated_at);assert.equal((await a("POST",route,body)).status,409);
  }finally{native.close();}
});

test("archiving removes only active calendar entries, retains originals and snapshots, and restores",async()=>{
  const {client,native,env}=fixture(),a=client(),b=client(),v=client();
  try{
    for(const [c,n] of [[a,"alpha"],[b,"beta"]])assert.equal((await c("POST","/api/auth/register",{email:n+"@example.test",name:n,password:"Long-amber-leaf-2027+"})).status,201);
    let item=(await(await a("POST","/api/items",{name:"旧相机",warranty_until:"2099-01-01",serial:"keep-private"})).json()).item;
    const p="/api/items/"+item.id;
    assert.equal(item.archived_at,null);
    const pdf="%PDF-1.4\n% archive original\n%%EOF\n",f=new FormData();f.set("file",new Blob([pdf]),"原始凭证.pdf");
    item=(await(await a("POST",p+"/attachments",f)).json()).item;
    item=(await(await a("POST",p+"/events",{title:"清洁检查",date:"2026-01-01"})).json()).item;
    const pass=(await(await a("POST",p+"/passes",{fields:["warranty_until"]})).json()).pass,pub=pass.url.replace("/p/","/api/public/");
    env.FOLIORILL_PUBLIC_ORIGIN="https://calendar.example.test";env.FOLIORILL_CALENDAR_SUBSCRIPTIONS="1";
    const feed=new URL((await(await a("POST","/api/calendar/subscription",{tz_offset:480})).json()).url).pathname;
    assert.match(await(await v("GET",feed)).text(),/旧相机/);
    const state={archived:true,expected_updated_at:item.updated_at},owner=(await(await a("GET","/api/auth/me")).json()).user.id;
    assert.equal((await v("POST",p+"/archive",state)).status,401);
    assert.equal((await b("POST",p+"/archive",state)).status,404);
    assert.equal((await(await b("POST",p+"/archive",state,{"X-Foliorill-Account-ID":owner})).json()).code,"ACCOUNT_CHANGED");
    assert.equal((await a("POST",p+"/archive",{...state,archived:"true"})).status,422);
    const archived=(await(await a("POST",p+"/archive",state)).json()).item;
    assert.match(archived.archived_at,/^\d{4}-\d{2}-\d{2}T\d\d:\d\d:\d\d\.\d{3}Z$/);
    assert.notEqual(archived.updated_at,item.updated_at);
    assert.deepEqual(archived.events,item.events);assert.deepEqual(archived.attachments,item.attachments);
    assert.equal(await(await a("GET",p+"/attachments/"+item.attachments[0].id)).text(),pdf);
    const list=await(await a("GET","/api/items")).json();assert.equal(list.items[0].archived_at,archived.archived_at);assert.equal(list.capabilities.archive_status,true);
    assert.doesNotMatch(await(await v("GET",feed)).text(),/旧相机/);
    assert.doesNotMatch(await(await a("GET","/api/calendar.ics")).text(),/旧相机/);
    assert.equal((await(await a("POST",p+"/archive",{archived:true,expected_updated_at:archived.updated_at})).json()).item.updated_at,archived.updated_at);
    assert.equal((await a("POST",p+"/archive",{...state,archived:false})).status,409);
    assert(!Object.hasOwn((await(await v("GET",pub)).json()).item,"archived_at"));
    const copy=(await(await b("POST",pub+"/save",{})).json()).item_id;
    assert.equal((await(await b("GET","/api/items/"+copy)).json()).item.archived_at,null);
    const sheet=await(await a("GET","/api/items/export.csv")).text();assert.match(sheet,/归档时间/);assert(sheet.includes(archived.archived_at));
    const restored=(await(await a("POST",p+"/archive",{archived:false,expected_updated_at:archived.updated_at})).json()).item;
    assert.equal(restored.archived_at,null);assert.match(await(await v("GET",feed)).text(),/旧相机/);
    assert.equal((await a("PATCH",p,{archived_at:null})).status,422);
    for(const stamp of ["2026-02-30T00:00:00.000Z","2026-12-28","2026-12-28T00:00:00.000+08:00","2026-12-28T24:00:00.000Z",123])
      assert.equal((await a("POST","/api/items",{name:"无效",archived_at:stamp})).status,422);
    const time="2026-08-02T17:33:44.019Z",imported=await a("POST","/api/items/import",{import_id:"a".repeat(32),rows:[{name:"导入历史",archived_at:time},{name:"旧版活动"}]});
    assert.equal(imported.status,200);const all=(await(await a("GET","/api/items")).json()).items;
    assert.equal(all.find(x=>x.name==="导入历史").archived_at,time);assert.equal(all.find(x=>x.name==="旧版活动").archived_at,null);
    // Migration readiness: ordinary data survives an old schema's nullable-column upgrade.
    native.exec("ALTER TABLE items DROP COLUMN archived_at");assert.equal((await v("GET","/api/health")).status,503);
    native.exec(readFileSync(new URL("../edge/migrations/0007_item_archive.sql",import.meta.url),"utf8"));
    assert.equal((await v("GET","/api/health")).status,200);
    assert.equal((await(await a("GET",p)).json()).item.archived_at,null);
    assert.equal(await(await a("GET",p+"/attachments/"+item.attachments[0].id)).text(),pdf);
    assert.equal((await v("GET",pub)).status,200);
  }finally{native.close();}
});

test("a stale deletion cannot discard a newly uploaded original",async()=>{
  const {client,native}=fixture(),a=client(),b=client();
  try{
    const creds={email:"new-original@example.test",password:"Long-amber-leaf-2027+"};
    assert.equal((await a("POST","/api/auth/register",{name:"原件持有人",...creds})).status,201);
    assert.equal((await b("POST","/api/auth/login",creds)).status,200);
    const old=(await(await a("POST","/api/items",{name:"需检查的旧档案"})).json()).item,path="/api/items/"+old.id;
    const pdf="%PDF-1.4\n% new receipt\n%%EOF\n",form=new FormData();form.set("file",new Blob([pdf]),"new.pdf");
    const fresh=(await(await b("POST",path+"/attachments",form)).json()).item;
    assert.notEqual(fresh.updated_at,old.updated_at);
    assert.equal((await a("DELETE",path,undefined,{"If-Match":'"'+old.updated_at+'"'})).status,412);
    assert.equal(await(await b("GET",path+"/attachments/"+fresh.attachments[0].id)).text(),pdf);
    assert.equal((await a("DELETE",path,undefined,{"If-Match":'"'+fresh.updated_at+'"'})).status,200);
    assert.equal((await b("GET",path)).status,404);
  }finally{native.close();}
});

test("different restore identities cannot race the empty-account guard",async()=>{
  const {client,native}=fixture(),a=client(),b=client();
  try{
    const credentials={email:"empty-restore@example.test",password:"Long-amber-leaf-2027+"};
    assert.equal((await a("POST","/api/auth/register",{name:"恢复者",...credentials})).status,201);
    assert.equal((await b("POST","/api/auth/login",credentials)).status,200);
    const requestA={import_id:"a".repeat(32),rows:[{name:"恢复甲"}],require_empty:true},requestB={import_id:"b".repeat(32),rows:[{name:"恢复乙"}],require_empty:true};
    const responses=await Promise.all([a("POST","/api/items/import",requestA),b("POST","/api/items/import",requestB)]);
    assert.deepEqual(responses.map(r=>r.status).sort(),[200,409]);
    const winner=responses[0].status===200?0:1,success=await responses[winner].json(),call=[a,b][winner],payload=[requestA,requestB][winner];
    const replay=await(await call("POST","/api/items/import",payload)).json();assert.equal(replay.replayed,true);assert.deepEqual(replay.ids,success.ids);
    assert.equal((await(await a("GET","/api/items")).json()).items.length,1);
    assert.equal((await call("POST","/api/items/import",{...payload,require_empty:false})).status,409);
  }finally{native.close();}
});

test("lost share confirmation retries the same snapshot and never revives a revoked link",async()=>{
  const {client,native}=fixture(),a=client(),b=client(),v=client();
  try{
    for(const [c,email] of [[a,"share-owner@example.test"],[b,"share-bystander@example.test"]])
      assert.equal((await c("POST","/api/auth/register",{name:"试用",email,password:"A blue camera on a shelf 74!"})).status,201);
    const item=(await(await a("POST","/api/items",{name:"相机",brand:"初始品牌",notes:"private",serial:"hidden"})).json()).item;
    const path="/api/items/"+item.id,url=path+"/passes",headers={"Idempotency-Key":"7".repeat(32)},body={fields:["brand"],expires_days:1};
    const replies=await Promise.all(Array.from({length:3},()=>a("POST",url,body,headers)));
    for(const r of replies)assert.equal(r.status,201);
    const results=await Promise.all(replies.map(r=>r.json())),original=results[0].pass;
    assert(results.every(x=>x.pass.id===original.id&&x.pass.url===original.url));
    assert.deepEqual(results.map(x=>x.replayed).sort(),[false,true,true]);
    assert.equal((await b("POST",url,body,headers)).status,404);
    assert.equal((await a("POST",url,body,{"Idempotency-Key":"bad"})).status,422);
    assert.equal((await a("POST",url,{...body,fields:["model"]},headers)).status,409);
    await a("PATCH",path,{brand:"更新后品牌"});
    const retry=(await(await a("POST",url,body,headers)).json()).pass;
    assert.deepEqual(retry,original);
    const publicURL=original.url.replace("/p/","/api/public/");
    assert.deepEqual((await(await v("GET",publicURL)).json()).item,{name:"相机",brand:"初始品牌"});
    const second=(await(await a("POST",url,body,{"Idempotency-Key":"8".repeat(32)})).json()).pass;
    assert.notEqual(second.id,original.id);
    assert.equal((await a("DELETE",url+"/"+original.id)).status,204);
    assert.equal((await a("POST",url,body,headers)).status,410);
    assert.equal((await v("GET",publicURL)).status,404);
    assert.deepEqual((await(await a("GET",url)).json()).passes,[second]);
    native.prepare("UPDATE passports SET expires_at='2000-01-01T00:00:00.000Z' WHERE id=?").run(second.id);
    assert.equal((await a("POST",url,body,{"Idempotency-Key":"8".repeat(32)})).status,410);
    assert.deepEqual((await(await a("GET",url)).json()).passes,[]);
  }finally{native.close();}
});
