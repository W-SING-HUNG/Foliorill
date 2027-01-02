import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {readFile,readdir} from 'node:fs/promises';
import {Miniflare,convertV4MiniflareOptions} from 'miniflare';
import {MATERIAL_LOOKUP_SQL} from '../edge/items.mjs';
import {verifyItemActions,verifyActionCapacity} from '../tests/item-action-runtime.mjs';
import {verifyArchiveValues} from '../tests/archive-value-runtime.mjs';
import {verifyRecordAttachments,verifyRelationshipCapacity} from '../tests/record-attachment-runtime.mjs';
import {verifyRelationshipExports} from '../tests/relationship-exports.mjs';
import {verifyActionExportPrivacy} from '../tests/action-export-privacy.mjs';
import {verifyPortableOutputCSV} from '../tests/portable-csv-output.mjs';
const mf=new Miniflare(convertV4MiniflareOptions({cf:false,modules:true,scriptPath:'dist/worker.mjs',compatibilityDate:'2026-12-01',port:0,bindings:{FOLIORILL_PUBLIC_ORIGIN:'https://foliorill.example',FOLIORILL_CALENDAR_SUBSCRIPTIONS:'1'},d1Databases:{DB:'foliorill'},r2Buckets:['BUCKET']}));
try{
const db=await mf.getD1Database('DB');
for(const n of (await readdir('edge/migrations')).filter(n=>n.endsWith('.sql')&&n<'0007').sort()){const ss=(await readFile('edge/migrations/'+n,'utf8')).split('--> statement-breakpoint').filter(s=>s.trim());await db.batch(ss.map(s=>db.prepare(s)));}
const origin='https://foliorill.example';function client(){let cookie='';return async(method,path,data,want=200,raw=false,extra={})=>{const headers={Origin:origin,Cookie:cookie,...extra};let body;if(data instanceof FormData){const encoded=new Response(data);headers['Content-Type']=encoded.headers.get('content-type');body=new Uint8Array(await encoded.arrayBuffer());}else if(data!==undefined){headers['Content-Type']='application/json';body=JSON.stringify(data);}const r=await mf.dispatchFetch(new URL(path,origin).href,{method,headers,body,redirect:'manual'});const sc=r.headers.get('set-cookie');if(sc) cookie=sc.split(';')[0];if(Array.isArray(want)){assert(want.includes(r.status),method+' '+path+' : '+r.status);}else if(r.status!==want)assert.equal(r.status,want,method+' '+path+' : '+(r.status>=400?await r.text():r.status));return raw?r:(r.status===204?{}:r.json());}}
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
  if(n==='0012_event_attachments.sql')await v('GET','/api/health',undefined,503,true);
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
// Presentation language is request-local; it must not change records, authority,
// retry identity, original bytes, calendar links or machine-readable exports.
const en={"X-Foliorill-Locale":"en"},zh={"X-Foliorill-Locale":"zh-CN"};
const localeOwner=client(),localeGuest=client(),localeOther=client();
await localeOwner("POST","/api/auth/register",{name:"合成账户",email:"locale-owner@example.test",password:"Private locale contract 2027!"},201);
const otherUid=(await localeOther("POST","/api/auth/register",{name:"其他账户",email:"locale-other@example.test",password:"Private locale contract 2027!"},201)).user.id;
const unauth=await localeGuest("GET","/api/items",undefined,401,true);
assert.deepEqual(await unauth.json(),{detail:"请登录物续笺账户。"});
for(const [position,r] of (await Promise.all(Array.from({length:12},(_,n)=>localeGuest("GET","/api/items",undefined,401,true,n%2?zh:en)))).entries()){
  assert.equal(r.headers.get("Content-Language"),position%2?"zh-CN":"en");
  assert.deepEqual(await r.json(),{detail:position%2?"请登录物续笺账户。":"Sign in to your Foliorill account.",code:"SIGN_IN_REQUIRED"});
}
const wrong=await localeOwner("GET","/api/items",undefined,409,true,{...en,"X-Foliorill-Account-ID":otherUid});
assert.equal((await wrong.json()).code,"ACCOUNT_CHANGED");
await localeOwner("GET","/api/items",undefined,200);
const chosenPage=await localeGuest("GET","/?lang=en",undefined,200,true,{"Accept-Language":"zh-CN"});
assert.match(chosenPage.headers.get("Set-Cookie"),/foliorill_locale=en; Path=\/; Max-Age=31536000; SameSite=Lax; Secure/);
assert.equal((await localeGuest("GET","/guide",undefined,200,true,{"Accept-Language":"zh-CN"})).headers.get("Content-Language"),"en");
for(const [path,heads,lang,want] of [
 ["/?lang=en",{"Accept-Language":"zh-CN"},"en",200],
 ["/guide",{"Cookie":"foliorill_locale=en","Accept-Language":"zh-CN"},"en",200],
 ["/demo",{"Accept-Language":"en-US;q=0.8,zh-CN;q=0.9"},"zh-CN",200],
 ["/?lang=evil",{"Accept-Language":"fr"},"zh-CN",200],
 ["/missing?lang=en",{},"en",404],
]){
 const reply=await localeGuest("GET",path,undefined,want,true,{"Cookie":"",...heads});
 assert.equal(reply.headers.get("Content-Language"),lang);assert.match(await reply.text(),new RegExp('<html lang="'+lang+'">'));
 assert.match(reply.headers.get("Cache-Control"),/no-store/);assert.match(reply.headers.get("Content-Security-Policy"),/script-src 'self'/);
}
await localeGuest("GET","/app?lang=en",undefined,303,true);
const localizedItem={name:"混合原文 Camera",brand:"Lumen",category:"维修",serial:"001234",price:"0.0250",currency:"USD",notes:"第一行\n第二行",purchased_on:"2026-12-03",warranty_until:"2099-12-31"};
const createLocaleHeaders={"Idempotency-Key":"1".repeat(32)};
const local=(await localeOwner("POST","/api/items",localizedItem,201,false,{...en,...createLocaleHeaders})).item;
assert.deepEqual(await localeOwner("POST","/api/items",localizedItem,201,false,{...zh,...createLocaleHeaders}),{item:local,replayed:true});
const localPath="/api/items/"+local.id;
const localEvent=(await localeOwner("POST",localPath+"/events",{kind:"维修",title:"原始售后记录",date:"2026-12-14",notes:"原始说明\n多行"},201,false,en)).item.events[0];
const uploadForm=new FormData();uploadForm.set("file",new Blob([pdf],{type:"application/pdf"}),"receipt.pdf");
const currentLocal=(await localeOwner("POST",localPath+"/attachments",uploadForm,201,false,zh)).item;
assert.equal(currentLocal.notes,localizedItem.notes);
const invalidText=await localeOwner("POST","/api/items",{name:"多\n行"},422,true,en);assert.equal((await invalidText.json()).code,"TEXT_ONE_LINE");
const bad={import_id:"2".repeat(32),rows:[{name:"Valid"},{name:"Invalid",purchased_on:"2027-02-30"}]};
for(const heads of [en,zh,{}]){
 const response=await localeOwner("POST","/api/items/import",bad,422,true,heads);
 const payload=await response.json();
 if(heads["X-Foliorill-Locale"]){assert.equal(payload.code,"DATE_INVALID");assert.equal(payload.row,2);assert(payload.reason);}
 else{assert.match(payload.detail,/^第 2 条：/);assert(!Object.hasOwn(payload,"row"));}
}
assert.equal((await localeOwner("GET","/api/items")).items.length,1);
const oldCsv=await(await localeOwner("GET","/api/items/export.csv",undefined,200,true)).text();
const csvResponse=await localeOwner("GET","/api/items/export.csv?lang=en",undefined,200,true,zh);
assert.equal(csvResponse.headers.get("Content-Language"),"en");
const translatedCsv=await csvResponse.text();
assert.match(translatedCsv,/"Item name","Category","Brand","Model","Purchase date","Return deadline","Warranty deadline","Seller","Currency","Amount paid","Serial number","Notes","Archived at","Foliorill format"/);
assert.equal(translatedCsv.slice(translatedCsv.indexOf("\r\n")),oldCsv.slice(oldCsv.indexOf("\r\n")));
await localeOwner("GET","/api/items/export.csv?lang=en&lang=zh-CN",undefined,422,true);
await localeOwner("GET","/api/items/export.csv?lang=invalid",undefined,422,true,en);
for(const lang of ["zh-CN","en"]){
 const pack=await localeOwner("GET",localPath+"/export.zip?lang="+lang,undefined,200,true,zh);
 assert.equal(pack.headers.get("Content-Language"),lang);
 const kit=await localeOwner("POST",localPath+"/service-kit.zip",{purpose:"repair",description:"原始描述",request:"原始要求",fields:["brand"],event_ids:[localEvent.id],attachment_ids:[currentLocal.attachments[0].id],expected_updated_at:currentLocal.updated_at,lang},200,true,en);
 for(const [r,isKit] of [[pack,false],[kit,true]]){
   const binary=Buffer.from(await r.arrayBuffer());
   const verified=spawnSync("python",["-c",`import io,sys,zipfile
z=zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read()))
assert z.testzip() is None
h=z.read('index.html').decode();lang=sys.argv[1]
assert '<html lang="'+lang+'">' in h and '混合原文 Camera' in h
assert z.read('files/01-receipt.pdf')==bytes.fromhex(sys.argv[3])
if sys.argv[2]=='true':
 p=z.read('request.txt').decode()
 assert '原始描述' in p and '原始售后记录' in h and '原始说明' not in h and '001234' not in p
 assert ('Service packet' if lang=='en' else '售后资料单') in p`,lang,String(isKit),Buffer.from(pdf).toString("hex")],{input:binary});
   assert.equal(verified.status,0,verified.stderr.toString());
 }
}
await localeOther("GET",localPath+"/export.zip?lang=en",undefined,404,true,en);
assert.deepEqual((await localeOwner("GET",localPath)).item,currentLocal);
const languageManage="/api/calendar/subscription";
const localeLink=new URL((await localeOwner("POST",languageManage,{tz_name:"America/New_York",tz_offset:-300},201)).url).pathname;
const oldLocaleFeed=await localeGuest("GET",localeLink,undefined,200,true,en);
assert.equal(oldLocaleFeed.headers.get("Content-Language"),"zh-CN");const oldFeedText=await oldLocaleFeed.text();
assert.match(oldFeedText,/保修截止/);
await localeOther("PATCH",languageManage,{lang:"en"},404,true,en);
await localeOwner("PATCH",languageManage,{lang:"en"},204,true,en);
const enFeed=await localeGuest("GET",localeLink+"?lang=zh-CN",undefined,200,true,zh);
assert.equal(enFeed.headers.get("Content-Language"),"en");const enFeedText=await enFeed.text();assert.match(enFeedText,/Warranty deadline/);
const identity=txt=>txt.match(/^(?:UID|DTSTART|DTEND|TRIGGER).*$/gm);assert.deepEqual(identity(oldFeedText),identity(enFeedText));
const localeState=await localeOwner("GET",languageManage,undefined,200,false,en);
assert.equal(localeState.tz_name,"America/New_York");assert.equal(localeState.tz_offset,-300);assert.equal(localeState.lang,"en");
assert.equal((await localeOwner("GET",languageManage)).lang,undefined);
await localeOwner("PATCH",languageManage,{tz_name:"America/Chicago",tz_offset:-360},204,true);
assert.equal((await localeOwner("GET",languageManage,undefined,200,false,en)).lang,"en");
for(const invalid of [null,"es","../en"])await localeOwner("PATCH",languageManage,{lang:invalid},422,true,en);
await localeOwner("DELETE",languageManage,undefined,204,true);
await localeGuest("GET",localeLink,undefined,404,true);
// Share lifetimes are exact UTC durations; a language preference never shifts
// the stored instant or a civil purchase date, even after an account replay.
for(const days of [1,7,90]){
 const payload={fields:["purchased_on","warranty_until"],expires_days:days},idem={"Idempotency-Key":(10000+days).toString(16).padStart(32,"0")};
 const previous=(await localeOwner("GET",localPath)).item,revision={"If-Match":'"'+previous.updated_at+'"'};
 const card=(await localeOwner("POST",localPath+"/passes",payload,201,false,{...idem,...revision,...en})).pass;
 assert.equal(Date.parse(card.expires_at)-Date.parse(card.created_at),days*86400000);
 const publicURL=card.url.replace("/p/","/api/public/");
 for(const heads of [en,zh,{}]){
   const observed=await localeGuest("GET",publicURL,undefined,200,false,heads);
   assert.equal(observed.expires_at,card.expires_at);assert.equal(observed.created_at,card.created_at);
   assert.equal(observed.item.purchased_on,"2026-12-03");assert.equal(observed.item.warranty_until,"2099-12-31");
 }
 // Repeating the same request under another locale retains the original receipt,
 // not a newly signed card with a new expiry or URL.
 assert.deepEqual(await localeOwner("POST",localPath+"/passes",payload,201,false,{...idem,...revision,...zh}),{pass:card,replayed:true});
}
// Missing-resource codes have the same context in both deployments. The
// traditional Chinese response strings remain compatible with old callers.
const strangerPath="/api/items/"+"a".repeat(32),missingChild="b".repeat(32);
const foreignLocaleItem=(await localeOther("POST","/api/items",{name:"独立他人"},201)).item;
const localeDoc=currentLocal.attachments[0].id;
async function missingResource(method,path,data,code){
  for(const headers of [en,zh,{}]){
    const result=await localeOwner(method,path,data,404,true,{...headers,"If-Match":'"'+currentLocal.updated_at+'"'});
    const payload=await result.json();
    if(Object.hasOwn(headers,"X-Foliorill-Locale"))assert.equal(payload.code,code,method+" "+path);
    else assert.deepEqual(payload,{detail:"没有找到这条记录。"});
    if(headers===zh)assert.equal(payload.detail,"没有找到这条记录。");
  }
}
for(const base of [strangerPath,"/api/items/"+foreignLocaleItem.id]){
 await missingResource("GET",base,undefined,"ITEM_NOT_FOUND");
 await missingResource("PATCH",base,{name:"不能修改"},"ITEM_NOT_FOUND");
 await missingResource("DELETE",base,undefined,"ITEM_NOT_FOUND");
 await missingResource("POST",base+"/archive",{archived:true,expected_updated_at:currentLocal.updated_at},"ITEM_NOT_FOUND");
 await missingResource("POST",base+"/events",{kind:"维修",title:"不能添加",date:"2026-12-15"},"ITEM_NOT_FOUND");
 await missingResource("PATCH",base+"/events/"+localEvent.id,{title:"不能修改"},"ITEM_NOT_FOUND");
 await missingResource("DELETE",base+"/events/"+localEvent.id,undefined,"ITEM_NOT_FOUND");
 await missingResource("GET",base+"/attachments/"+localeDoc,undefined,"ATTACHMENT_NOT_FOUND");
 await missingResource("DELETE",base+"/attachments/"+localeDoc,undefined,"ITEM_NOT_FOUND");
}
await missingResource("GET","/api/items/not-an-id",undefined,"ITEM_NOT_FOUND");
const missingEdit=await localeOwner("PATCH",localPath+"/events/"+missingChild,{title:"不能修改"},404,true,en);assert.equal((await missingEdit.json()).code,"EVENT_NOT_FOUND");
const oldEdit=await localeOwner("PATCH",localPath+"/events/"+missingChild,{title:"不能修改"},404,true);assert.deepEqual(await oldEdit.json(),{detail:"这条使用记录已移除。"});
await missingResource("DELETE",localPath+"/events/"+missingChild,undefined,"EVENT_NOT_FOUND");
await missingResource("DELETE",localPath+"/events/not-an-id",undefined,"EVENT_NOT_FOUND");
await missingResource("GET",localPath+"/attachments/"+missingChild,undefined,"ATTACHMENT_NOT_FOUND");
await missingResource("GET",localPath+"/attachments/not-an-id",undefined,"ATTACHMENT_NOT_FOUND");
await missingResource("DELETE",localPath+"/attachments/"+missingChild,undefined,"ATTACHMENT_NOT_FOUND");
assert.deepEqual((await localeOwner("GET",localPath)).item,currentLocal);
assert.deepEqual((await localeOther("GET","/api/items/"+foreignLocaleItem.id)).item,foreignLocaleItem);
const knownKinds={"Purchase":"购入","Maintenance":"保养","Repair":"维修","Service":"售后","Handoff":"转手","Other":"其他","Record":"记录"},customKinds=["维护","Transfer","repair","Repair follow-up"];
const kindRaw=[...Object.keys(knownKinds),...Object.values(knownKinds),...customKinds];
const kindRecord=(await localeOwner("POST","/api/items",{name:"类型原始数据"},201)).item,kindPath="/api/items/"+kindRecord.id;
for(const [position,kind] of kindRaw.entries())await localeOwner("POST",kindPath+"/events",{kind,title:"原始记录 "+position,date:"2026-12-14"},201);
const kindLatest=(await localeOwner("GET",kindPath)).item;
assert.deepEqual(kindLatest.events.map(e=>e.kind).sort(),kindRaw.slice().sort());
for(const lang of ["en","zh-CN"]){
 const selected={purpose:"repair",description:"自定义说明",request:"",fields:[],event_ids:kindLatest.events.map(e=>e.id),attachment_ids:[],expected_updated_at:kindLatest.updated_at,lang};
 const packet=await localeOwner("POST",kindPath+"/service-kit.zip",selected,200,true,en);
 const report=await localeOwner("GET",kindPath+"/export.zip?lang="+lang,undefined,200,true,en);
 for(const [res,isKit] of [[packet,true],[report,false]]){
  const bin=Buffer.from(await res.arrayBuffer());
  const check=spawnSync("python",["-c",`import io,sys,zipfile,csv,json
z=zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read()))
assert z.testzip() is None
labels=['Purchase','Maintenance','Repair','Service','Handoff','Other','Record'] if sys.argv[1]=='en' else ['购入','保养','维修','售后','转手','其他','记录']
custom=['维护','Transfer','repair','Repair follow-up']
raw=['Purchase','Maintenance','Repair','Service','Handoff','Other','Record','购入','保养','维修','售后','转手','其他','记录',*custom]
h=z.read('index.html').decode()
if sys.argv[2]=='true':
 p=z.read('request.txt').decode()
 assert all(p.count(' · '+label+' · ')==2 and h.count(' · '+label+' · ')==2 for label in labels)
 assert all(p.count(' · '+label+' · ')==1 for label in custom)
else:
 assert all(h.count('</time> · '+label+'<b>')==2 for label in labels)
 assert all(h.count('</time> · '+label+'<b>')==1 for label in custom)
 assert sorted(e['kind'] for e in json.loads(z.read('inventory.json'))['item']['events'])==sorted(raw)
 assert sorted(row[1] for row in list(csv.reader(io.StringIO(z.read('timeline.csv').decode('utf-8-sig'))))[1:])==sorted(raw)`,lang,String(isKit)],{input:bin});
  assert.equal(check.status,0,check.stderr.toString());
 }
}
assert.deepEqual((await localeOwner("GET",kindPath)).item,kindLatest);
// A real Worker search of an owner's private metadata. Originals are written
// via actual R2, with a separate staging row that must never appear in results.
{
 const owner=client(),other=client(),endpoint="/api/items/lookup-materials";
 const uid=(await owner("POST","/api/auth/register",{name:"Material owner",email:"runtime-material-owner@example.test",password:"Synthetic materials contract 2027!"},201)).user.id;
 const otherID=(await other("POST","/api/auth/register",{name:"Another household",email:"runtime-material-other@example.test",password:"Synthetic materials contract 2027!"},201)).user.id;
 const item=async(c,name)=>(await c("POST","/api/items",{name,model:"S-125",merchant:"Camera shop",serial:"PRIVATE-NATIVE-SERIAL",notes:"PRIVATE-NATIVE-ITEM",purchased_on:"2026-03-04"},201)).item;
 const a=await item(owner,"同名相机"),archived=await item(owner,"同名相机"),b=await item(other,"Other household");
 const original=new TextEncoder().encode("%PDF-1.4\n% runtime synthetic data\n%%EOF\n");
 const upload=async(c,id,name,payload=original)=>{const f=new FormData();f.set("file",new Blob([payload],{type:"application/pdf"}),name);return (await c("POST","/api/items/"+id+"/attachments",f,201)).item;};
 const latest=await upload(owner,a.id,"ECL-4972_%_invoice.pdf"),doc=latest.attachments[0];
 const old=await upload(owner,archived.id,"RV-2061.pdf");
 await owner("POST","/api/items/"+archived.id+"/archive",{archived:true,expected_updated_at:old.updated_at});
 await upload(other,b.id,"ECL-4972_%_invoice.pdf");
 const withRecord=(await owner("POST","/api/items/"+a.id+"/events",{kind:"维修",title:"Order R-108",date:"2026-04-02",notes:"复位对焦导轨\nPRIVATE-NATIVE-HISTORY"},201)).item,record=withRecord.events[0];
 await other("POST","/api/items/"+b.id+"/events",{kind:"维修",title:"Other R-108",date:"2026-04-02",notes:"复位对焦导轨"},201);
 await db.prepare("INSERT INTO item_attachments(id,item_id,name,mime,size,created_at,state) VALUES(?,?,?,?,?,?,?)").bind(crypto.randomUUID().replaceAll("-",""),a.id,"unfinished-native.pdf","application/pdf",23,new Date().toISOString(),"staging").run();
 const search=async(query,extra={})=>owner("POST",endpoint,{query,...extra},200,false,en);
 // Apply the actual search statement to real D1's planner. A state-only
 // attachment index inside the owner loop scans every site's ready rows.
 const plan=(await db.prepare("EXPLAIN QUERY PLAN "+MATERIAL_LOOKUP_SQL).bind(
   JSON.stringify([["ecl-4972"]]),uid,"all","all","all","all",uid,"all","all","all","all",31,0).all()).results.map(r=>r.detail);
 assert(plan.some(line=>line.includes("items_owner_updated")&&line.includes("owner_id=?")),plan);
 assert(plan.some(line=>line.includes("SEARCH a ")&&line.includes("item_attachments_by_item")&&line.includes("item_id=?")),plan);
 assert(plan.some(line=>line.includes("SEARCH d ")&&line.includes("item_attachments_by_item")&&line.includes("item_id=?")),plan);
 assert(plan.some(line=>line.includes("MATERIALIZE page")),plan);
 assert(plan.some(line=>line.includes("item_events_by_item")&&line.includes("item_id=?")),plan);
 assert(!plan.some(line=>line.includes("item_attachments_staging")&&line.includes("state=?")),plan);
 const result=await search("ＥＣＬ－４９７２",{type:"attachment"});
 assert.equal(result.matches.length,1);assert.equal(result.matches[0].id,doc.id);assert.deepEqual(result.matches[0].matched_fields,["name"]);
 assert.equal(result.matches[0].item.id,a.id);assert.equal(result.matches[0].item.updated_at,withRecord.updated_at);assert.equal(result.matches[0].date,null);assert.equal(result.matches[0].duplicate,null);assert.equal(result.next_offset,null);
 assert.deepEqual(new Uint8Array(await(await owner("GET","/api/items/"+a.id+"/attachments/"+doc.id,undefined,200,true)).arrayBuffer()),original);
 assert.deepEqual((await search("unfinished-native")).matches,[]);
 assert.deepEqual((await search("runtime synthetic data")).matches,[]);
 assert.equal((await search("RV-2061",{scope:"archived"})).matches[0].item.id,archived.id);
 assert.deepEqual((await search("RV-2061",{scope:"active"})).matches,[]);
 const events=await search("R-108 复位对焦导轨",{type:"event"});
 assert.equal(events.matches.length,1);assert.equal(events.matches[0].id,record.id);assert.deepEqual(events.matches[0].matched_fields,["title","notes"]);assert.equal(events.matches[0].duplicate,null);
 assert.doesNotMatch(JSON.stringify(events),/PRIVATE-NATIVE-HISTORY|PRIVATE-NATIVE-SERIAL|PRIVATE-NATIVE-ITEM/);
 assert.deepEqual((await search("PRIVATE-NATIVE-SERIAL")).matches,[]);
 assert.equal((await other("POST",endpoint,{query:"R-108 复位对焦导轨"},200,false,en)).matches[0].item.id,b.id);
 await v("POST",endpoint,{query:"R-108"},401,true,en);
 await owner("POST",endpoint,{query:"R-108"},409,true,{...en,"X-Foliorill-Account-ID":otherID});
 const revision=(await owner("PATCH","/api/items/"+a.id+"/events/"+record.id,{notes:"changed native work details"},200,false,{"If-Match":'"'+withRecord.updated_at+'"'})).item.updated_at;
 assert.notEqual(revision,withRecord.updated_at);
 assert.deepEqual((await search("R-108 复位对焦导轨")).matches,[]);
 const freshMatch=(await search("R-108 changed")).matches[0];assert.equal(freshMatch.id,record.id);assert.equal(freshMatch.item.updated_at,revision);
 const key="Q_%",ids=new Set();
 for(let n=0;n<32;n++){
    const title="Native material "+n+" "+key,current=(await owner("POST","/api/items/"+a.id+"/events",{kind:"记录",title,date:"2026-05-"+String(n%28+1).padStart(2,"0"),notes:""},201)).item;
    ids.add(current.events.find(e=>e.title===title).id);
 }
 await owner("POST","/api/items/"+a.id+"/events",{kind:"记录",title:"Different QXY",date:"2026-05-01",notes:""},201);
 const first=await search(key),last=await search(key,{offset:30});assert.equal(first.matches.length,30);assert.equal(first.next_offset,30);
 assert.equal(last.matches.length,2);assert.equal(last.next_offset,null);assert.deepEqual(new Set(first.matches.concat(last.matches).map(e=>e.id)),ids);
 assert.deepEqual((await search("' OR 1=1 --")).matches,[]);
 await owner("POST",endpoint,{query:"",scope:"all"},422,true,en);
 const raw=await owner("POST",endpoint,{query:"ECL-4972"},200,true,en);assert.match(raw.headers.get("Cache-Control"),/no-store/);
 await owner("DELETE","/api/items/"+a.id+"/attachments/"+doc.id,undefined,200);
 assert.deepEqual((await search("ECL-4972")).matches,[]);
 // Equal-name, equal-time, equal-length originals may contain different bytes.
 // Keep the current sibling number independent of search pages, other names,
 // other items/accounts and unfinished uploads.
 const groupItem=await item(owner,"Duplicate camera"),anotherItem=await item(owner,"Another camera");
 const duplicateName="DUPE-Q-042.pdf",pdf2=new TextEncoder().encode("%PDF-1.4\n% runtime different data\n%%EOF\n");
 assert.equal(pdf2.length,original.length);assert.notDeepEqual(pdf2,original);
 const firstDoc=(await upload(owner,groupItem.id,duplicateName)).attachments[0];
 const secondDoc=(await upload(owner,groupItem.id,duplicateName,pdf2)).attachments.find(f=>f.id!==firstDoc.id);
 const caseDoc=(await upload(owner,groupItem.id,"dupe-Q-042.pdf")).attachments.find(f=>f.name==="dupe-Q-042.pdf");
 const elsewhere=(await upload(owner,anotherItem.id,duplicateName)).attachments[0],foreignDoc=(await upload(other,b.id,duplicateName)).attachments.find(f=>f.name===duplicateName);
 const staged=crypto.randomUUID().replaceAll("-","");
 await db.prepare("INSERT INTO item_attachments(id,item_id,name,mime,size,created_at,state) VALUES(?,?,?,?,?,?,?)").bind(staged,groupItem.id,duplicateName,"application/pdf",original.length,"2026-05-04T06:00:00.000Z","staging").run();
 for(let n=0;n<29;n++)await owner("POST","/api/items/"+groupItem.id+"/events",{kind:"维修",title:"Record DUPE-Q-042 "+n,date:"2026-05-04",notes:""},201);
 await db.batch([
   ...[firstDoc.id,secondDoc.id].map(id=>db.prepare("UPDATE item_attachments SET created_at=? WHERE id=?").bind("2026-05-04T08:00:00.000Z",id)),
   ...[caseDoc.id,elsewhere.id].map(id=>db.prepare("UPDATE item_attachments SET created_at=? WHERE id=?").bind("2026-05-04T07:00:00.000Z",id)),
   db.prepare("UPDATE item_events SET created_at=? WHERE item_id=?").bind("2026-05-04T12:00:00.000Z",groupItem.id)
 ]);
 const groupPath="/api/items/"+groupItem.id,groupDetail=(await owner("GET",groupPath)).item;
 const siblings=groupDetail.attachments.filter(f=>f.name===duplicateName);
 assert.deepEqual(siblings.map(f=>f.id),[firstDoc.id,secondDoc.id].sort());
 assert(groupDetail.attachments.every(f=>Object.keys(f).sort().join(",")==="id,mime,name,size"));
 const duplicateFirst=await search("dupe-q-042"),duplicateLast=await search("dupe-q-042",{offset:30});
 assert.equal(duplicateFirst.matches.length,30);assert.equal(duplicateFirst.next_offset,30);
 assert.equal(duplicateLast.matches.length,3);assert.equal(duplicateLast.next_offset,null);
 assert.equal(duplicateFirst.matches.at(-1).id,siblings[0].id);assert.equal(duplicateLast.matches[0].id,siblings[1].id);
 const combined=new Map([...duplicateFirst.matches,...duplicateLast.matches].map(r=>[r.id,r]));
 assert.equal(combined.size,33);assert(!combined.has(staged)&&!combined.has(foreignDoc.id));
 assert.deepEqual(combined.get(siblings[0].id).duplicate,{number:1,total:2});
 assert.deepEqual(combined.get(siblings[1].id).duplicate,{number:2,total:2});
 assert.equal(combined.get(caseDoc.id).duplicate,null);assert.equal(combined.get(elsewhere.id).duplicate,null);
 assert([...combined.values()].filter(r=>r.type==="event").every(r=>r.duplicate===null));
 assert.doesNotMatch(JSON.stringify([...combined.values()]),/PRIVATE-NATIVE-HISTORY|PRIVATE-NATIVE-SERIAL|PRIVATE-NATIVE-ITEM|runtime synthetic data/);
 const originals=new Map([[firstDoc.id,original],[secondDoc.id,pdf2]]);
 for(const f of siblings){
   assert.deepEqual(new Uint8Array(await(await owner("GET",groupPath+"/attachments/"+f.id,undefined,200,true)).arrayBuffer()),originals.get(f.id));
   assert.equal(combined.get(f.id).item.updated_at,groupDetail.updated_at);
 }
 await other("GET",groupPath+"/attachments/"+firstDoc.id,undefined,404,true);
 await owner("DELETE",groupPath+"/attachments/"+siblings[0].id,undefined,200);
 const changedGroup=(await owner("GET",groupPath)).item;
 assert.notEqual(changedGroup.updated_at,groupDetail.updated_at);
 const unnumbered=(await search("dupe-q-042",{type:"attachment"})).matches;
 assert(!unnumbered.some(r=>r.id===siblings[0].id));
 const remaining=unnumbered.find(r=>r.id===siblings[1].id);
 assert.equal(remaining.duplicate,null);assert.equal(remaining.item.updated_at,changedGroup.updated_at);
 assert.deepEqual(new Uint8Array(await(await owner("GET",groupPath+"/attachments/"+remaining.id,undefined,200,true)).arrayBuffer()),originals.get(remaining.id));
 assert.deepEqual((await other("POST",endpoint,{query:"dupe-q-042"},200,false,en)).matches.map(r=>[r.id,r.duplicate]),[[foreignDoc.id,null]]);
 console.log("Passed native same-name originals: equal-length different bytes, exact sibling numbering across pages, ready-only scope, updated revision and original bytes.");
 const list=await owner("GET","/api/items");assert.equal(list.capabilities.material_lookup,true);
 assert(list.items.every(i=>!["events","attachments","notes","serial"].some(k=>Object.hasOwn(i,k))));
}
console.log("Passed native private material lookup: owner-first scope, Unicode/literal terms, ready original bytes, archived data, bounded pagination and unchanged lean collection.");
// Long-history restores request a compact receipt explicitly; the normal API,
// revisions, byte integrity, duplicate rejection and deleted receipts are unchanged.
const compactItem=(await localeOwner("POST","/api/items",{name:"长期档案"},201)).item,compactPath="/api/items/"+compactItem.id;
const capability=await localeOwner("GET","/api/items");
assert.equal(capability.capabilities.compact_restore_receipts,true);
const compactMode={"X-Foliorill-Response":"receipt"},compactEventKey={"Idempotency-Key":"7d".repeat(16)};
const compactEvent={kind:"维修",title:"检查镜头",date:"2026-12-29",notes:"原始说明".repeat(200)};
const compactHeads={...compactMode,...compactEventKey};
await localeGuest("POST",compactPath+"/events",compactEvent,401,true,compactHeads);
await localeOther("POST",compactPath+"/events",compactEvent,404,true,compactHeads);
await localeOwner("POST",compactPath+"/events",compactEvent,409,true,{...compactHeads,"X-Foliorill-Account-ID":otherUid});
await localeOwner("POST",compactPath+"/events",compactEvent,422,true,{...compactMode,"Idempotency-Key":"invalid"});
const legacyOne=await localeOwner("POST",compactPath+"/events",compactEvent,201,false,compactMode);
assert.deepEqual(Object.keys(legacyOne),["item"]);
for(let offset=0;offset<498;offset+=50){
 const group=Array.from({length:Math.min(50,498-offset)},(_,n)=>
   db.prepare("INSERT INTO item_events(id,item_id,kind,title,date,notes,created_at) VALUES(?,?,?,?,?,?,?)")
    .bind(crypto.randomUUID().replaceAll("-",""),compactItem.id,"维修","原历史 "+(offset+n),"2026-12-20","证".repeat(3999),"2026-12-20T00:00:00.000Z"));
 await db.batch(group);
}
const compactFirst=await localeOwner("POST",compactPath+"/events",compactEvent,201,true,compactHeads);
const compactBytes=new Uint8Array(await compactFirst.arrayBuffer()),compactAck=JSON.parse(new TextDecoder().decode(compactBytes));
assert(compactBytes.length<160);
assert.deepEqual(compactAck,{accepted:true,item_id:compactItem.id,updated_at:compactAck.updated_at,replayed:false});
const fullReplay=await localeOwner("POST",compactPath+"/events",compactEvent,201,true,compactEventKey);
const fullBytes=new Uint8Array(await fullReplay.arrayBuffer()),fullAck=JSON.parse(new TextDecoder().decode(fullBytes));
assert(fullBytes.length>5*1024*1024);assert.equal(fullAck.replayed,true);assert.equal(fullAck.item.events.length,500);
assert.equal(fullAck.item.updated_at,compactAck.updated_at);
const compactRevision=(await localeOwner("PATCH",compactPath,{model:"另一窗口校对"})).item.updated_at;
assert.deepEqual(await localeOwner("POST",compactPath+"/events",compactEvent,201,false,compactHeads),
 {accepted:true,item_id:compactItem.id,updated_at:compactRevision,replayed:true});
await localeOwner("POST",compactPath+"/events",{...compactEvent,title:"不同记录"},409,true,compactHeads);
const newID=fullAck.item.events.find(e=>e.date==="2026-12-29"&&e.id!==legacyOne.item.events[0].id).id;
await localeOwner("DELETE",compactPath+"/events/"+newID);
await localeOwner("POST",compactPath+"/events",compactEvent,410,true,compactHeads);
const compactPDF=new TextEncoder().encode("%PDF-1.4\n% original recovery receipt\n%%EOF\n");
function compactForm(name="原始凭证.pdf"){const f=new FormData();f.set("file",new Blob([compactPDF],{type:"application/pdf"}),name);return f;}
const compactFileKey={"Idempotency-Key":"8d".repeat(16)},compactFileHeads={...compactMode,...compactFileKey};
await localeGuest("POST",compactPath+"/attachments",compactForm(),401,true,compactFileHeads);
await localeOther("POST",compactPath+"/attachments",compactForm(),404,true,compactFileHeads);
await localeOwner("POST",compactPath+"/attachments",compactForm(),409,true,{...compactFileHeads,"X-Foliorill-Account-ID":otherUid});
await localeOwner("POST",compactPath+"/attachments",compactForm(),422,true,{...compactMode,"Idempotency-Key":"invalid"});
const fileAck=await localeOwner("POST",compactPath+"/attachments",compactForm(),201,false,compactFileHeads);
const afterFile=(await localeOwner("GET",compactPath)).item;
assert.deepEqual(fileAck,{accepted:true,item_id:compactItem.id,updated_at:afterFile.updated_at,replayed:false});
assert.equal(afterFile.attachments.length,1);
assert.deepEqual(await localeOwner("POST",compactPath+"/attachments",compactForm(),201,false,compactFileHeads),{...fileAck,replayed:true});
const oldFileAck=await localeOwner("POST",compactPath+"/attachments",compactForm(),201,false,compactFileKey);
assert.deepEqual(oldFileAck,{item:afterFile,replayed:true});
await localeOwner("POST",compactPath+"/attachments",compactForm("其他.pdf"),409,true,compactFileHeads);
const original=await localeOwner("GET",compactPath+"/attachments/"+afterFile.attachments[0].id,undefined,200,true);
assert.deepEqual(new Uint8Array(await original.arrayBuffer()),compactPDF);
await localeOwner("DELETE",compactPath+"/attachments/"+afterFile.attachments[0].id);
await localeOwner("POST",compactPath+"/attachments",compactForm(),410,true,compactFileHeads);
console.log("Passed compact recovery receipt and legacy responses for a 500-record history, current revisions, scoped access, conflicts, deletion and exact original bytes.");
console.log("Passed scoped missing resources with stable error codes; bilingual known record labels and exact custom values in offline documents, original data preserved.");
console.log("Passed bilingual native routes, error isolation, old API compatibility, original ZIP and versioned CSV, language-only calendar updates with stable event identities.");
await verifyRecordAttachments(client,db,await mf.getR2Bucket('BUCKET'));
await verifyRelationshipCapacity(client,db,await mf.getR2Bucket('BUCKET'));
await verifyRelationshipExports(localeOwner,localeOther);
// Exercise the actual workerd HTTP boundary as well as D1 summary revisions.
{
 const path="/api/items?include=actions",empty=await localeOther("GET",path,undefined,200,true),tag=empty.headers.get("ETag");
 assert.match(tag,/^"fc1-edge-[0-9a-f]{64}"$/);const condition={"If-None-Match":tag};
 const same=await localeOther("GET",path,undefined,304,true,condition);assert.equal(await same.text(),"");assert.equal(same.headers.get("ETag"),tag);
 await localeOwner("GET",path,undefined,200,true,condition);await localeGuest("GET",path,undefined,401,true,condition);
 const before=(await empty.json()).items.length;
 await localeOther("POST","/api/items",{name:"New camera"},201);
 const fresh=await localeOther("GET",path,undefined,200,true,condition);assert.equal((await fresh.json()).items.length,before+1);assert.notEqual(fresh.headers.get("ETag"),tag);
}
await verifyItemActions(client,db,await mf.getR2Bucket('BUCKET'));
await verifyActionCapacity(client,db);
await verifyArchiveValues(client,db,await mf.getR2Bucket('BUCKET'));
await verifyActionExportPrivacy(client);
await verifyPortableOutputCSV(client);
console.log('Passed native Workerd + D1 + R2: own signup, sessions, protected pages, inventory, event, file roundtrip, account separation, revocable pass, transfer, calendar, ZIP, selective service packet, non-destructive archive/restore, pre-upgrade original, repeatable receipt migration and retried private upload, atomic empty-target restore guard, idempotent batch import.');
}finally{await mf.dispose();}
