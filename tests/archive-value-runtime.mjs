import assert from 'node:assert/strict';
const images=[
  ['jpg','image/jpeg','/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAAVABIDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDk6KKK9Q8YKKKKACiiigAooooA/9k=']
,  ['png','image/png','iVBORw0KGgoAAAANSUhEUgAAABIAAAAVCAIAAADEqSm4AAAAHElEQVR4nGPUTahmIB0wkaFnVNuotlFto9rQAQAIRwEyaXJGCQAAAABJRU5ErkJggg==']
,  ['webp','image/webp','UklGRkYAAABXRUJQVlA4IDoAAABQAwCdASoSABUAPm0ylkekIqIhKAgAgA2JZQC+doAASKSLAAD+771X1Iwxdj/8WtbhaMFK3FSeAAAA']
].map(([ext,mime,b64])=>[ext,mime,new Uint8Array(Buffer.from(b64,'base64'))]);

const include='?include=relationships,actions',base='/api/items/',key=n=>n.toString(16).padStart(32,'0');
const exact={'X-Foliorill-Archive-Values':'exact','X-Foliorill-Locale':'en'};
const version=item=>({'If-Match':'"'+item.updated_at+'"','X-Foliorill-Locale':'en'});
const heads=(item,n,identity=false,restore=false)=>({...version(item),'Idempotency-Key':key(n),...(identity?{'X-Foliorill-Response':'identity'}:{}),...(restore?exact:{})});
const archiveName=name=>Buffer.from(name,'utf8').toString('base64url');
const named=(h,name)=>({...h,'X-Foliorill-Archive-Name':archiveName(name)});
const form=(name,mime,data)=>{const f=new FormData();f.set('file',new Blob([data],{type:mime}),name);return f;};
const get=async(a,id)=>(await a('GET',base+id+include)).item;

export async function verifyArchiveValues(client,db,bucket){
 const a=client(),b=client();
 for(const [c,name] of [[a,'portable-owner'],[b,'portable-other']])await c('POST','/api/auth/register',{name:'Synthetic portable',email:name+'@example.test',password:'Synthetic archive 2027!'},201);
 assert((await a('GET','/api/items')).capabilities.archive_value_preservation);
 const fields={name:"\x85",category:"Legacy\u2028category",brand:"\ufeff",notes:"First\x85second\tthird\u2029last"};
 const input={import_id:key(1),rows:[fields],require_empty:true,expected_ids:[]};
 await a('POST','/api/items/import',input,422);assert.deepEqual((await a('GET','/api/items')).items,[]);
 const ack=await a('POST','/api/items/import',input,200,false,exact),iid=ack.ids[0],path=base+iid;
 assert.deepEqual(Object.keys(ack).sort(),['ids','imported','replayed','revisions']);assert(!ack.replayed);
 let current=await get(a,iid);assert.equal(current.updated_at,ack.revisions[0]);for(const [k,v] of Object.entries(fields))assert.equal(current[k],v);
 assert.deepEqual(await a('POST','/api/items/import',{...input,replay_only:true},200,false,exact),{...ack,replayed:true});
 await a('POST','/api/items/import',{...input,rows:[{...fields,brand:'Changed'}]},409,false,exact);
 current=(await a('PATCH',path+include,{...fields,model:"\ufeff\x85Cafe\u0301\x85"},200,false,version(current))).item;
 for(const [k,v] of Object.entries(fields))assert.equal(current[k],v);assert.equal(current.model,"Café");
 await a('PATCH',path,{model:"Internal\x85control"},422,false,version(current));assert.deepEqual(await get(a,iid),current);
 const event={date:'2026-12-01',kind:"Repair\u2028result",title:"\ufeff",notes:"First\x85next\nnew\u2029line"};
 const eventHeads=heads(current,2,true,true),plainEventHeads=heads(current,2,true,false);
 await a('POST',path+'/events',event,422,false,plainEventHeads);assert.deepEqual(await get(a,iid),current);
 const receipt=await a('POST',path+'/events',event,201,false,eventHeads),eid=receipt.entry_id;current=await get(a,iid);
 for(const [k,v] of Object.entries(event))assert.equal(current.events[0][k],v);assert.equal(receipt.updated_at,current.updated_at);
 assert.deepEqual(await a('POST',path+'/events',event,201,false,eventHeads),{...receipt,replayed:true});
 current=(await a('PATCH',path+'/events/'+eid+include,{...event,date:'2026-12-02'},200,false,version(current))).item;
 for(const [k,v] of Object.entries({...event,date:'2026-12-02'}))assert.equal(current.events[0][k],v);
 await a('POST',path+'/events',event,422,false,exact);
 await a('POST',path+'/events',{...event,title:"x\ud800y"},422,false,heads(current,3,false,true));
 assert.deepEqual(await get(a,iid),current);await b('GET',path+include,undefined,404);
 for(const name of ["\ufeff","\x85"])await a('POST','/api/items',{name},422,false,heads(current,4));
 assert.equal((await a('GET','/api/items')).items.length,1);
 for(const [i,[ext,mime,plain]] of images.entries()){
  const raw=new Uint8Array(plain.length+12);raw.set(plain);raw.set([0,116,97,105,108,255,217,0,1,2,3,4],plain.length);
  const name="Repair\u2028scan\u2029page."+ext,at=path+'/attachments'+include,restore=named(heads(current,10+i,true,true),name),ordinary=heads(current,10+i,true);
  await a('POST',at,form(name,mime,raw),415,false,ordinary);assert.deepEqual(await get(a,iid),current);
  assert.equal((await db.prepare("SELECT count(*) n FROM item_receipt_uploads WHERE item_id=? AND upload_key=?").bind(iid,key(10+i)).first()).n,0);
  const accepted=await a('POST',at,form(name,mime,raw),201,false,restore),aid=accepted.entry_id;current=await get(a,iid);
  assert.equal(current.updated_at,accepted.updated_at);assert.equal(current.attachments.find(f=>f.id===aid).name,name);
  assert.deepEqual(new Uint8Array(await(await a('GET',path+'/attachments/'+aid,undefined,200,true)).arrayBuffer()),raw);
  assert.deepEqual(await a('POST',at,form(name,mime,raw),201,false,restore),{...accepted,replayed:true});
  assert.deepEqual(await a('POST',at,form(name,mime,raw),201,false,ordinary),{...accepted,replayed:true});
  await a('POST',at,form(name,mime,new Uint8Array([...raw,9])),409,false,restore);
  await b('POST',at,form(name,mime,raw),404,false,restore);
  await a('POST',at,form(name,mime,raw),422,false,named(exact,name));
  await a('POST',at,form(name,mime,plain.slice(0,-2)),415,false,named(heads(current,20+i,true,true),name));
  assert.deepEqual(await get(a,iid),current);
  assert.equal((await db.prepare("SELECT count(*) n FROM item_receipt_uploads WHERE item_id=? AND upload_key=?").bind(iid,key(20+i)).first()).n,0);
  current=(await a('POST',at,form('Standard.'+ext,mime,plain),201,false,heads(current,30+i))).item;
  current=(await a('DELETE',path+'/attachments/'+aid+include,undefined,200,false,version(current))).item;
  await a('POST',at,form(name,mime,raw),410,false,restore);
 }
 assert.equal(current.attachments.length,3);
 const png=images[1][2],at=path+'/attachments'+include;
 for(const [i,name] of ["Repair-🫩.png","Repair\u2028scan\u2029page.png","a\u0301.png","\xa0.png"].entries()){
  current=(await a('POST',at,form(name,'image/png',png),201,false,named(heads(current,40+i,false,true),name))).item;
  assert(current.attachments.some(f=>f.name===name));
 }
 for(const [i,name] of ["X\u202e.png","X\ue000.png","X\x01.png","X\u0378.png","../escape.png","CON.png","X\ufeff.png"].entries()){
  assert.equal((await a('POST',at,form(name,'image/png',png),422,false,named(heads(current,50+i,false,true),name))).code,'RESTORE_ARCHIVE_NAME_INVALID');assert.deepEqual(await get(a,iid),current);
 }
 for(const [i,[name,expected]] of [["Repair-🫩.png","Repair-🫩.png"],["a\u200d\u0301.png","á.png"],["a\u202e\ue000\x01\u0378b.png","ab.png"]].entries()){
  current=(await a('POST',at,form(name,'image/png',png),201,false,heads(current,70+i))).item;assert(current.attachments.some(f=>f.name===expected));
 }
 assert.equal(current.attachments.length,10);
 // FormData can rewrite the transport filename (notably Unicode NFC on WebKit).
 // Explicit base64url UTF-8 is the reviewed original name and remains the receipt identity.
 const name="a\u0301.png",transport=form("transport.webp","image/webp",png),h=heads(current,80,true,true);
 assert.equal((await a('POST',at,form("transport.webp","image/webp",png),422,false,h)).code,'RESTORE_ARCHIVE_NAME_REQUIRED');
 await a('POST',at,form("transport.webp","image/webp",png),422,false,named(heads(current,81),name));
 await a('POST',at,form("transport.webp","image/webp",png),422,false,named(exact,name));
 for(const bad of ["a","YS5wbmc=","YS5wbmd","!".repeat(20),"A".repeat(268),Buffer.from([255,46,112,110,103]).toString("base64url"),
  archiveName("../unsafe.png"),archiveName("unsafe\u202e.png"),archiveName("unknown\u0378.png")]){
  assert.equal((await a('POST',at,form("transport.webp","image/webp",png),422,false,{...h,"X-Foliorill-Archive-Name":bad})).code,'RESTORE_ARCHIVE_NAME_INVALID');
  assert.deepEqual(await get(a,iid),current);
 }
 await a('POST',at,form("transport.webp","image/webp",png),415,false,named(h,"safe.pdf"));assert.deepEqual(await get(a,iid),current);
 const preserved=await a('POST',at,transport,201,false,named(h,name)),committed=await get(a,iid);
 const original=committed.attachments.find(f=>f.id===preserved.entry_id);assert.equal(original.name,name);assert.equal(original.mime,"image/png");
 assert.deepEqual(new Uint8Array(await(await a('GET',path+'/attachments/'+original.id,undefined,200,true)).arrayBuffer()),png);
 assert.deepEqual(await a('POST',at,form("á.png","image/png",png),201,false,named(h,name)),{...preserved,replayed:true});
 await a('POST',at,form("transport.webp","image/webp",png),409,false,named(h,"different.png"));
 current=committed;assert.equal(current.attachments.length,11);
 // Fixed baseline normalization preserves valid old code-point sequences and
 // keeps ordinary item, history and new action writes identical on both runtimes.
 const raw="A\u0897\u0323",native="Ạ\u0897";
 let norm=(await a('POST','/api/items'+include,{name:raw,notes:native},201)).item,ni=norm.id,np=base+ni;
 assert.equal(norm.name,raw);assert.equal(norm.notes,native);
 const newEvent={kind:'Repair',title:raw,notes:native,date:'2026-12-01'};
 norm=(await a('POST',np+'/events'+include,newEvent,201)).item;assert.equal(norm.events[0].title,raw);assert.equal(norm.events[0].notes,native);
 const plan=await a('POST',np+'/actions'+include,{title:raw,due_on:'2027-01-01'},201,false,heads(norm,90));
 assert.equal(plan.item.actions[0].title,raw);
 const completed=await a('POST',np+'/actions/'+plan.action_id+'/complete'+include,{completed_on:'2026-12-02',result_event:newEvent},200,false,heads(plan.item,91));
 const outcome=completed.item.events.find(e=>e.id===completed.result_event_id);assert.equal(outcome.title,raw);assert.equal(outcome.notes,native);

 console.log('Passed native exact historical archive values: paired old text/filename rules, ordinary canonical writes, untouched fields, full JPEG/PNG/WebP original bytes and suffixes, precise replays, invalid no writes, owner boundaries and tombstones.');
}
