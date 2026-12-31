import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {readFile,readdir} from 'node:fs/promises';
import {Miniflare,convertV4MiniflareOptions} from 'miniflare';
const mf=new Miniflare(convertV4MiniflareOptions({cf:false,modules:true,scriptPath:'dist/worker.mjs',compatibilityDate:'2026-12-01',port:0,bindings:{FOLIORILL_PUBLIC_ORIGIN:'https://foliorill.example',FOLIORILL_CALENDAR_SUBSCRIPTIONS:'1'},d1Databases:{DB:'foliorill'},r2Buckets:['BUCKET']}));
try{
const db=await mf.getD1Database('DB');
for(const n of (await readdir('edge/migrations')).filter(n=>n.endsWith('.sql')&&n<'0007').sort()){const ss=(await readFile('edge/migrations/'+n,'utf8')).split('--> statement-breakpoint').filter(s=>s.trim());await db.batch(ss.map(s=>db.prepare(s)));}
const origin='https://foliorill.example';function client(){let cookie='';return async(method,path,data,want=200,raw=false,extra={})=>{const headers={Origin:origin,Cookie:cookie,...extra};let body;if(data instanceof FormData){const encoded=new Response(data);headers['Content-Type']=encoded.headers.get('content-type');body=new Uint8Array(await encoded.arrayBuffer());}else if(data!==undefined){headers['Content-Type']='application/json';body=JSON.stringify(data);}const r=await mf.dispatchFetch(new URL(path,origin).href,{method,headers,body,redirect:'manual'});const sc=r.headers.get('set-cookie');if(sc) cookie=sc.split(';')[0];if(Array.isArray(want)){assert(want.includes(r.status),method+' '+path+' : '+r.status);}else assert.equal(r.status,want,method+' '+path+' : '+(r.status>=400?await r.text():r.status));return raw?r:(r.status===204?{}:r.json());}}
const a=client(),b=client(),v=client();
await v('GET','/api/health',undefined,503,true);
const aa={name:'江月',email:'river@example.test',password:'river-basin-breeze-34'},bb={name:'南乔',email:'green@example.test',password:'green-meadow-leaf-72'};
const oldOwner=(await a('POST','/api/auth/register',aa,201)).user.id; await b('POST','/api/auth/register',bb,201);
// Seed the previous release's real schema and private original before migration.
const oldId="f".repeat(32),oldFile="e".repeat(32),oldPdf=new TextEncoder().encode("%PDF-1.4\n% old receipt\n%%EOF\n"),oldStamp="2026-12-20T00:00:00.000Z";
await db.prepare("INSERT INTO items(id,owner_id,name,created_at,updated_at) VALUES(?,?,?,?,?)").bind(oldId,oldOwner,"旧物档案",oldStamp,oldStamp).run();
await db.prepare("INSERT INTO item_attachments(id,item_id,name,mime,size,created_at) VALUES(?,?,?,?,?,?)").bind(oldFile,oldId,"old.pdf","application/pdf",oldPdf.length,oldStamp).run();
await (await mf.getR2Bucket("BUCKET")).put("receipts/"+oldFile+".bin",oldPdf);
await db.prepare(await readFile("edge/migrations/0007_item_archive.sql","utf8")).run();
await v('GET','/api/health',undefined,503,true);
const uploadMigration=(await readFile("edge/migrations/0008_receipt_uploads.sql","utf8")).split('--> statement-breakpoint').filter(s=>s.trim());
await db.batch(uploadMigration.map(s=>db.prepare(s)));
await db.batch(uploadMigration.map(s=>db.prepare(s)));
await v('GET','/api/health',undefined,503,true);
const oldTracked="c".repeat(32),oldDigest=Buffer.from(await crypto.subtle.digest("SHA-256",oldPdf)).toString("hex");
await db.prepare("INSERT INTO item_attachments(id,item_id,name,mime,size,created_at) VALUES(?,?,?,?,?,?)").bind(oldTracked,oldId,"tracked.pdf","application/pdf",oldPdf.length,oldStamp).run();
await db.prepare("INSERT INTO item_receipt_uploads(item_id,upload_key,attachment_id,upload_digest) VALUES(?,?,?,?)").bind(oldId,"9".repeat(32),oldTracked,oldDigest).run();
await (await mf.getR2Bucket("BUCKET")).put("receipts/"+oldTracked+".bin",oldPdf);
const integrityMigration=(await readFile("edge/migrations/0009_attachment_integrity.sql","utf8")).split('--> statement-breakpoint').filter(s=>s.trim());
await db.batch(integrityMigration.map(s=>db.prepare(s)));
assert.equal((await db.prepare("SELECT content_sha256 AS hash FROM item_attachments WHERE id=?").bind(oldFile).first()).hash,null);
assert.equal((await db.prepare("SELECT content_sha256 AS hash FROM item_attachments WHERE id=?").bind(oldTracked).first()).hash,oldDigest);
await v('GET','/api/health',undefined,503,true);
for(const n of (await readdir('edge/migrations')).filter(n=>n.endsWith('.sql')&&n>'0009_attachment_integrity.sql').sort()){
  const statements=(await readFile('edge/migrations/'+n,'utf8')).split('--> statement-breakpoint').filter(s=>s.trim());
  await db.batch(statements.map(s=>db.prepare(s)));
}
assert.deepEqual(await v('GET','/api/health'),{status:'ok'});
const zoneFeed=await a("POST","/api/calendar/subscription",{tz_offset:-300,tz_name:"America/New_York"},201);
const oldFeed=new URL(zoneFeed.url).pathname;
await b("PATCH","/api/calendar/subscription",{tz_name:"America/Chicago"},404,true);
await a("PATCH","/api/calendar/subscription",{tz_name:"America/Chicago",tz_offset:-360},204);
assert.equal((await a("GET","/api/calendar/subscription")).tz_name,"America/Chicago");
const feedContents=await(await v("GET",oldFeed,undefined,200,true)).text();assert.match(feedContents,/BEGIN:VCALENDAR/);
await a("POST","/api/calendar/subscription",{tz_name:"Invalid/Foliorill"},422,true);
await v("GET",oldFeed,undefined,200,true);
await a("DELETE","/api/calendar/subscription",undefined,204);
await v("GET",oldFeed,undefined,404,true);
const oldPath="/api/items/"+oldId;
assert.equal((await a("GET",oldPath)).item.archived_at,null);
assert.deepEqual(new Uint8Array(await(await a("GET",oldPath+"/attachments/"+oldFile,undefined,200,true)).arrayBuffer()),oldPdf);
await a('POST','/api/auth/logout',{});await a('POST','/api/auth/login',{email:aa.email,password:aa.password});
for(const path of ['/app','/account','/import','/guide'])assert.match(await(await a('GET',path,undefined,200,true)).text(),/<!doctype html>/i);
const item=(await a('POST','/api/items',{name:'闪光灯',model:'FL-20',notes:'私人记录',return_until:'2032-02-14'},201)).item;
const createHeader={"Idempotency-Key":"3".repeat(32)},createDraft={name:"备用闪光灯",serial:"003891"};
const created=await Promise.all([a("POST","/api/items",createDraft,201,false,createHeader),a("POST","/api/items",createDraft,201,false,createHeader)]);
assert.equal(created[0].item.id,created[1].item.id);assert.deepEqual(created.map(x=>x.replayed).sort(),[false,true]);
await a("POST","/api/items",{...createDraft,name:"不同时修改"},409,true,createHeader);
await a("DELETE","/api/items/"+created[0].item.id);
await a("POST","/api/items",createDraft,410,true,createHeader);
const path='/api/items/'+item.id;await b('GET',path,undefined,404,true);
const eventData={title:'更换电池',date:'2026-12-16',kind:'维修'},eventHeader={"Idempotency-Key":"3".repeat(32)};
const entries=await Promise.all([a('POST',path+'/events',eventData,201,false,eventHeader),a('POST',path+'/events',eventData,201,false,eventHeader)]);
assert.deepEqual(entries.map(x=>x.replayed).sort(),[false,true]);
assert.equal(entries[0].item.events.length,1);
await a('POST',path+'/events',{...eventData,notes:'不同内容'},409,true,eventHeader);
const savedRecord=(await a("GET",path)).item,eventID=savedRecord.events[0].id,eventPath=path+"/events/"+eventID;
const eventVersion={"If-Match":'"'+savedRecord.updated_at+'"'};
await b("PATCH",eventPath,{title:"非本账户内容"},404,true,eventVersion);
await a("PATCH",eventPath,{notes:"缺少版本"},428,true);
const race=await Promise.all([
  a("PATCH",eventPath,{notes:"维修工单已核对"},[200,412],true,eventVersion),
  a("PATCH",eventPath,{date:"2026-12-17"},[200,412],true,eventVersion),
]);
assert.deepEqual(race.map(r=>r.status).sort(),[200,412]);
const edited=(await a("GET",path)).item;
assert.notEqual(edited.updated_at,savedRecord.updated_at);
assert.deepEqual(edited.events.map(e=>e.id),[eventID]);
const late=await a("POST",path+"/events",eventData,201,false,eventHeader);
assert.deepEqual(late,{item:edited,replayed:true});
const removeDraft={title:"待核对的保养",kind:"保养",date:"2026-12-15",notes:"旧说明"};
const removeKey={"Idempotency-Key":"2".repeat(32)};
const removeBase=(await a("POST",path+"/events",removeDraft,201,false,removeKey)).item;
const removeID=removeBase.events.find(e=>e.title===removeDraft.title).id;
const removePath=path+"/events/"+removeID,oldDeleteVersion={"If-Match":'"'+removeBase.updated_at+'"'};
const removeEdited=(await a("PATCH",removePath,{title:"核对后的保养记录"},200,false,oldDeleteVersion)).item;
const reviewedDelete={"If-Match":'"'+removeEdited.updated_at+'"'};
await b("DELETE",removePath,undefined,404,true,reviewedDelete);
await a("DELETE",removePath,undefined,412,true,oldDeleteVersion);
assert.deepEqual((await a("GET",path)).item,removeEdited);
assert.deepEqual(await a("POST",path+"/events",removeDraft,201,false,removeKey),{item:removeEdited,replayed:true});
const removeDone=(await a("DELETE",removePath,undefined,200,false,reviewedDelete)).item;
assert.deepEqual(removeDone.events.map(e=>e.id),[eventID]);
assert.notEqual(removeDone.updated_at,removeEdited.updated_at);
await a("POST",path+"/events",removeDraft,410,true,removeKey);
await a("DELETE",removePath,undefined,404,true,reviewedDelete);
const removalRaceBase=(await a("POST",path+"/events",removeDraft,201)).item;
const removalRacePath=path+"/events/"+removalRaceBase.events.find(e=>e.title===removeDraft.title).id;
const removalRaceStamp={"If-Match":'"'+removalRaceBase.updated_at+'"'};
const removalRace=await Promise.all([
  a("PATCH",removalRacePath,{title:"并发保养核对"},[200,404],true,removalRaceStamp),
  a("DELETE",removalRacePath,undefined,[200,412],true,removalRaceStamp),
]);
assert(removalRace[0].status===200&&removalRace[1].status===412||removalRace[0].status===404&&removalRace[1].status===200);
const removalRaceDetail=(await a("GET",path)).item;
if(removalRace[0].status===200){
  assert(removalRaceDetail.events.some(e=>e.title==="并发保养核对"));
  await a("DELETE",removalRacePath,undefined,200,false,{"If-Match":'"'+removalRaceDetail.updated_at+'"'});
}else assert.deepEqual(removalRaceDetail.events.map(e=>e.id),[eventID]);



const pdf=new TextEncoder().encode('%PDF-1.4\n1 0 obj\n<< >>\nendobj\n%%EOF\n');const f=new FormData();f.append('file',new Blob([pdf],{type:'application/pdf'}),'receipt.pdf');
const uploadHeaders={'Idempotency-Key':'f'.repeat(32)};
const sent=await a('POST',path+'/attachments',f,201,false,uploadHeaders);
const sentAgain=await a('POST',path+'/attachments',f,201,false,uploadHeaders);
assert.ok(sentAgain.replayed);assert.equal(sentAgain.item.updated_at,sent.item.updated_at);
assert.equal(sentAgain.item.attachments.length,1);assert.equal(sentAgain.item.attachments[0].id,sent.item.attachments[0].id);

const file=(await a('GET',path)).item.attachments[0],doc=path+'/attachments/'+file.id;assert.deepEqual(new Uint8Array(await(await a('GET',doc,undefined,200,true)).arrayBuffer()),pdf);
const bytesHash=await crypto.subtle.digest("SHA-256",pdf);
const expectedHash=Buffer.from(bytesHash).toString("hex");
assert.equal((await db.prepare("SELECT content_sha256 AS hash FROM item_attachments WHERE id=?").bind(file.id).first()).hash,expectedHash);
const stored=await (await mf.getR2Bucket("BUCKET")).head("receipts/"+file.id+".bin");
assert.equal(Buffer.from(stored.checksums.sha256).toString("hex"),expectedHash);
await b('GET',doc,undefined,404,true);
const share=(await a('POST',path+'/passes',{fields:['model'],expires_days:7},201)).pass;const pub='/api/public/'+share.url.split('/').at(-1);
assert.deepEqual((await v('GET',pub)).item,{name:'闪光灯',model:'FL-20'});const saved=await b('POST',pub+'/save',{});assert.ok(saved.created);assert.ok(!(await b('POST',pub+'/save',{})).created);
await a('DELETE',path+'/passes/'+share.id,undefined,204);await v('GET',pub,undefined,404,true);assert.ok(!(await b('GET','/api/items/'+saved.item_id)).item.notes);
const passHeader={"Idempotency-Key":"8".repeat(32)},passDraft={fields:["model"],expires_days:3};
const shareRetries=await Promise.all([a("POST",path+"/passes",passDraft,201,false,passHeader),a("POST",path+"/passes",passDraft,201,false,passHeader)]);
assert.deepEqual(shareRetries[0].pass,shareRetries[1].pass);
assert.deepEqual(shareRetries.map(r=>r.replayed).sort(),[false,true]);
await a("POST",path+"/passes",{...passDraft,fields:["brand"]},409,true,passHeader);
await a("DELETE",path+"/passes/"+shareRetries[0].pass.id,undefined,204);
await a("POST",path+"/passes",passDraft,410,true,passHeader);
await v("GET",shareRetries[0].pass.url.replace("/p/","/api/public/"),undefined,404,true);
assert.deepEqual((await a("GET",path+"/passes")).passes,[]);
const guardedItem=(await a("POST","/api/items",{name:"旧版待分享",brand:"旧品牌",notes:"仅本人"},201)).item;
const guardedPath="/api/items/"+guardedItem.id,guardedURL=guardedPath+"/passes";
const guardKey={"Idempotency-Key":"a".repeat(32),"If-Match":'"'+guardedItem.updated_at+'"'};
const guardBody={fields:["brand"],expires_days:7};
const revised=(await a("PATCH",guardedPath,{name:"新名称",brand:"新品牌"})).item;
await a("POST",guardedURL,guardBody,412,true,guardKey);
assert.deepEqual((await a("GET",guardedURL)).passes,[]);
assert.equal((await db.prepare("SELECT count(*) n FROM item_import_batches WHERE batch_id=?").bind("pass:"+guardedItem.id+":"+"a".repeat(32)).first()).n,0);
const reviewKey={...guardKey,"If-Match":'"'+revised.updated_at+'"'};
const guarded=(await a("POST",guardedURL,guardBody,201,false,reviewKey)).pass;
const guardedPub=guarded.url.replace("/p/","/api/public/");
assert.deepEqual((await v("GET",guardedPub)).item,{name:"新名称",brand:"新品牌"});
await a("PATCH",guardedPath,{name:"再更新"});
assert.deepEqual(await a("POST",guardedURL,guardBody,201,false,reviewKey),{pass:guarded,replayed:true});
await a("DELETE",guardedURL+"/"+guarded.id,undefined,204);
await a("POST",guardedURL,guardBody,410,true,reviewKey);
await v("GET",guardedPub,undefined,404,true);
await a("DELETE",guardedPath);


assert.match(await(await a('GET','/api/calendar.ics',undefined,200,true)).text(),/20320214/);
const z=new Uint8Array(await(await a('GET',path+'/export.zip',undefined,200,true)).arrayBuffer());assert.equal(z[0],80);assert.equal(z[1],75);
// The portable document uses the same layout as the self-hosted archive.
const portable=spawnSync('python',['-c',`import io,sys,json,zipfile
from pathlib import Path
layout=json.loads(Path('app/item_report_layout.json').read_text(encoding='utf-8'))
with zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())) as doc:
 html=doc.read('index.html').decode()
 assert chr(10).join(layout['css']) in html and '<main>' in html and len([n for n in doc.namelist() if n.startswith('files/')])>0`],{input:z});
assert.equal(portable.status,0,portable.stderr.toString());
// Check the downloadable packet in the actual Worker, D1, and R2 runtime.
const chosen=(await a('GET',path)).item;
const selection={purpose:'repair',description:'快门偶发卡顿',request:'检查快门',fields:['model'],event_ids:[chosen.events[0].id],attachment_ids:[file.id],expected_updated_at:chosen.updated_at};
// Private originals must agree with their upload receipts before they can be delivered.
{
  const bucket=await mf.getR2Bucket("BUCKET"),key="receipts/"+file.id+".bin";
  const changed=Uint8Array.from(pdf);changed[13]^=1;
  const digest=bytes=>crypto.subtle.digest("SHA-256",bytes);
  assert.deepEqual(new Uint8Array((await bucket.head(key)).checksums.sha256),new Uint8Array(await digest(pdf)));
  await bucket.put(key,changed,{sha256:await digest(changed)});
  await a("GET",doc,undefined,410,true);
  await a("GET",path+"/export.zip",undefined,410,true);
  await a("POST",path+"/service-kit.zip",selection,410,true);
  // An older stored object can lack a storage-side checksum. A mismatch must
  // stop the stream rather than finish a ZIP containing the wrong original.
  await bucket.put(key,changed);
  await a("GET",doc,undefined,410,true);
  for(const [verb,route,data] of [["GET",path+"/export.zip"],["POST",path+"/service-kit.zip",selection]]){
    const packet=await a(verb,route,data,200,true);await assert.rejects(packet.arrayBuffer());
  }
  await bucket.put(key,pdf,{sha256:await digest(pdf)});
  assert.deepEqual(new Uint8Array(await(await a("GET",doc,undefined,200,true)).arrayBuffer()),pdf);
}
await b('POST',path+'/service-kit.zip',selection,404,true);
const sheet=Buffer.from(await(await a('POST',path+'/service-kit.zip',selection,200,true)).arrayBuffer());
const unpack=spawnSync('python',['-c',`import io,sys,zipfile
z=zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read()));assert z.testzip() is None
assert z.namelist()==['index.html','request.txt','files/01-receipt.pdf'];assert z.read(z.namelist()[-1]).startswith(b'%PDF-')
for n in ['index.html','request.txt']:
    d=z.read(n).decode();assert all(v in d for v in ['快门偶发卡顿','检查快门','更换电池','FL-20'])
    assert '私人记录' not in d and '2032-02-14' not in d and sys.argv[1] not in d`,item.id],{input:sheet});
assert.equal(unpack.status,0,unpack.stderr.toString());
await a('PATCH',path,{brand:'定焦'});await a('POST',path+'/service-kit.zip',selection,409,true);
const current=(await a("GET",path)).item;
const archived=(await a("POST",path+"/archive",{archived:true,expected_updated_at:current.updated_at})).item;
assert(archived.archived_at);assert.equal(archived.attachments[0].id,file.id);assert.equal(archived.events[0].id,chosen.events[0].id);
assert.doesNotMatch(await(await a("GET","/api/calendar.ics",undefined,200,true)).text(),/20320214/);
await a("POST",path+"/archive",{archived:false,expected_updated_at:current.updated_at},409,true);
assert.equal((await a("POST",path+"/archive",{archived:false,expected_updated_at:archived.updated_at})).item.archived_at,null);
assert.match(await(await a("GET","/api/calendar.ics",undefined,200,true)).text(),/20320214/);
const guardA=client(),guardB=client(),guardCred={email:"empty-guard@example.test",password:"Long amber leaf under rain 2030!"};
await guardA("POST","/api/auth/register",{...guardCred,name:"恢复申请"},201);await guardB("POST","/api/auth/login",guardCred);
const firstA={import_id:"1".repeat(32),rows:[{name:"甲批次"}],require_empty:true},firstB={import_id:"2".repeat(32),rows:[{name:"乙批次"}],require_empty:true};
const contenders=await Promise.all([guardA("POST","/api/items/import",firstA,[200,409],true),guardB("POST","/api/items/import",firstB,[200,409],true)]);
assert.deepEqual(contenders.map(r=>r.status).sort(),[200,409]);const won=contenders[0].status===200?0:1;
const winningReceipt=await contenders[won].json(),retry=await [guardA,guardB][won]("POST","/api/items/import",[firstA,firstB][won]);assert(retry.replayed);assert.deepEqual(retry.ids,winningReceipt.ids);
assert.equal((await guardA("GET","/api/items")).items.length,1);
const batch={import_id:'a'.repeat(32),rows:[{name:'收音机'},{name:'小冰箱'}]};const im=await a('POST','/api/items/import',batch,200);assert.equal(im.imported,2);
await a('POST','/api/items/import',batch,200);assert.equal((await a('GET','/api/items')).items.length,4);
console.log('Passed native Workerd + D1 + R2: own signup, sessions, protected pages, inventory, event, file roundtrip, account separation, revocable pass, transfer, calendar, ZIP, selective service packet, non-destructive archive/restore, pre-upgrade original, repeatable receipt migration and retried private upload, atomic empty-target restore guard, idempotent batch import.');
}finally{await mf.dispose();}
