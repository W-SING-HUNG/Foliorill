import assert from 'node:assert/strict';
import {verifyMaximumRelationshipExports} from "./relationship-exports.mjs";
import {EVENT_ATTACHMENT_LINKS_SQL} from '../edge/items.mjs';
const key=n=>n.toString(16).padStart(32,'0');
const hex=async bytes=>Buffer.from(await crypto.subtle.digest('SHA-256',bytes)).toString('hex');
const pdf=n=>new TextEncoder().encode(`%PDF-1.4\n% original ${String(n).padStart(2,'0')}\n%%EOF\n`);
const form=bytes=>{const f=new FormData();f.set('file',new Blob([bytes],{type:'application/pdf'}),'same.pdf');return f;};
const version=stamp=>({'If-Match':'"'+stamp+'"'});
const identity=(stamp,n)=>({...version(stamp),'Idempotency-Key':key(n),'X-Foliorill-Response':'identity','X-Foliorill-Locale':'en'});

/** Real Worker + D1 + R2 verification through the private product routes. */
export async function verifyRecordAttachments(client,db,bucket){
 const a=client(),b=client(),guest=client();
 const signup=async(c,email)=>(await c('POST','/api/auth/register',{name:'Synthetic',email,password:'Identity and relation runtime 2027!'},201)).user.id;
 const owner=await signup(a,'graph-owner@example.test'),other=await signup(b,'graph-other@example.test');
 const create=async(c,name)=>(await c('POST','/api/items?include=relationships',{name},201)).item;
 const one=await create(a,'Graph proof'),outside=await create(b,'Other account'),path='/api/items/'+one.id;
 const get=async()=> (await a('GET',path+'?include=relationships')).item;
 let rev=one.updated_at;
 const originals=[],events=[],kind={date:'2026-11-13',title:'Identical repair',kind:'维修',notes:'Same reviewed values'};
 for(let n=0;n<12;n++){
  const heads=identity(rev,1000+n),bytes=pdf(n),ack=await a('POST',path+'/attachments?include=relationships',form(bytes),201,false,heads);
  assert.deepEqual(Object.keys(ack).sort(),['accepted','entry_id','item_id','replayed','updated_at']);assert.equal(ack.replayed,false);assert.equal(ack.item_id,one.id);
  assert.deepEqual(await a('POST',path+'/attachments',form(bytes),201,false,heads),{...ack,replayed:true});
  const downloaded=await a('GET',path+'/attachments/'+ack.entry_id,undefined,200,true);assert.deepEqual(new Uint8Array(await downloaded.arrayBuffer()),bytes);
  originals.push({heads,bytes,ack});rev=ack.updated_at;
 }
 assert.equal(new Set(originals.map(o=>o.ack.entry_id)).size,12);assert.equal(new Set(originals.map(o=>o.bytes.length)).size,1);
 for(let n=0;n<12;n++){
  const body={...kind,attachment_ids:[originals[11-n].ack.entry_id]},heads=identity(rev,2000+n),ack=await a('POST',path+'/events?include=relationships',body,201,false,heads);
  assert.equal(ack.replayed,false);assert.equal(ack.item_id,one.id);events.push({ack,body,heads});rev=ack.updated_at;
 }
 let detail=await get();assert.equal(detail.updated_at,rev);assert.equal(detail.events.length,12);assert.equal(detail.attachments.length,12);
 const actual=Object.fromEntries(detail.events.map(e=>[e.id,e.attachment_ids]));assert.deepEqual(actual,Object.fromEntries(events.map(e=>[e.ack.entry_id,e.body.attachment_ids])));
 const legacy=(await a('GET',path)).item;assert(legacy.events.every(e=>!Object.hasOwn(e,'attachment_ids')));
 await b('GET',path+'?include=relationships',undefined,404);await guest('GET',path+'?include=relationships',undefined,401);
 const foreign=(await b('POST','/api/items/'+outside.id+'/attachments',form(pdf(0)),201)).item.attachments[0].id;
 for(const invalid of [null,[foreign],['bad'],[originals[0].ack.entry_id,originals[0].ack.entry_id]]){
  await a('POST',path+'/events',{...kind,attachment_ids:invalid},422,false,version(rev));
  await a('PATCH',path+'/events/'+events[0].ack.entry_id,{title:'Must not change',attachment_ids:invalid},422,false,version(rev));
 }
 assert.deepEqual(await get(),detail);
 // Two competing record changes use the same real parent revision. Neither is a partial write.
 const eventPath=path+'/events/'+events[0].ack.entry_id;
 const concurrent=await Promise.all([
  a('PATCH',eventPath+'?include=relationships',{title:'First edit',attachment_ids:[originals[0].ack.entry_id]},[200,412],true,version(rev)),
  a('PATCH',eventPath+'?include=relationships',{title:'Second edit',attachment_ids:[originals[1].ack.entry_id]},[200,412],true,version(rev))
 ]);assert.deepEqual(concurrent.map(x=>x.status).sort(),[200,412]);
 const winner=concurrent.find(x=>x.status===200);detail=(await winner.json()).item;
 const currentEvent=detail.events.find(e=>e.id===events[0].ack.entry_id);
 assert.deepEqual(currentEvent.attachment_ids,[originals[currentEvent.title==='First edit'?0:1].ack.entry_id]);
 // Durable identity receipts must survive the old two-day cleanup and preserve first commit revision.
 await db.prepare("UPDATE item_import_batches SET created_at='2000-01-01T00:00:00.000Z' WHERE owner_id=? AND batch_id>='event:' AND batch_id<'event;'").bind(owner).run();
 const old=events[0];assert.deepEqual(await a('POST',path+'/events',old.body,201,false,old.heads),{...old.ack,replayed:true});
 assert.equal((await a('POST',path+'/events',old.body,409,false,{...old.heads,...version(detail.updated_at)})).code,'EVENT_INTENT_CONFLICT');
 const oldDoc=originals[0];assert.deepEqual(await a('POST',path+'/attachments',form(oldDoc.bytes),201,false,oldDoc.heads),{...oldDoc.ack,replayed:true});
 assert.equal((await a('POST',path+'/attachments',form(oldDoc.bytes),409,false,{'Idempotency-Key':oldDoc.heads['Idempotency-Key'],'X-Foliorill-Locale':'en'})).code,'UPLOAD_INTENT_CONFLICT');
 const edited=await a('PATCH',eventPath+'?include=relationships',{notes:'Only text'},200,false,version(detail.updated_at));
 const event=edited.item.events.find(e=>e.id===old.ack.entry_id);assert.deepEqual(event.attachment_ids,currentEvent.attachment_ids);
 await a('DELETE',path+'/attachments/'+event.attachment_ids[0],undefined,412,false,version(rev));
 const unlinked=(await a('DELETE',path+'/attachments/'+event.attachment_ids[0]+'?include=relationships',undefined,200,false,version(edited.item.updated_at))).item;
 assert.deepEqual(unlinked.events.find(e=>e.id===event.id).attachment_ids,[]);assert.equal(unlinked.events.length,12);assert.equal(unlinked.attachments.length,11);
 const after=(await a('DELETE',eventPath+'?include=relationships',undefined,200,false,version(unlinked.updated_at))).item;assert.equal(after.events.length,11);assert.equal(after.attachments.length,11);
 assert.equal((await a('POST',path+'/events',old.body,412,false,old.heads)).code,'RESTORE_REVISION_CONFLICT');
 assert.equal((await db.prepare('SELECT count(*) AS n FROM item_event_attachments WHERE item_id=?').bind(one.id).first()).n,after.events.reduce((n,e)=>n+e.attachment_ids.length,0));

 // Real D1 staging and R2 object writes model a process stopped between reservation and readiness.
 const interrupted=await create(a,'Interrupted upload'),ip='/api/items/'+interrupted.id;
 async function stage(item,heads,bytes,age='2000-01-01T00:00:00.000Z'){
  const iid=item.id,aid=crypto.randomUUID().replaceAll('-',''),digest=await hex(bytes),token=await hex(new TextEncoder().encode(JSON.stringify([heads['If-Match'],'same.pdf','application/pdf',bytes.length,digest])));
  await db.batch([db.prepare("INSERT INTO item_attachments(id,item_id,name,mime,size,created_at,state,content_sha256) VALUES(?,?,?,?,?,?,'staging',?)").bind(aid,iid,'same.pdf','application/pdf',bytes.length,age,digest),db.prepare('INSERT INTO item_receipt_uploads(item_id,upload_key,attachment_id,upload_digest,identity_token) VALUES(?,?,?,?,?)').bind(iid,heads['Idempotency-Key'],aid,digest,token)]);
  return aid;
 }
 const ih=identity(interrupted.updated_at,3000),ib=pdf(30),staged=await stage(interrupted,ih,ib);
 await bucket.put('receipts/'+staged+'.bin',ib);
 const recovered=await a('POST',ip+'/attachments',form(ib),201,false,ih);assert.notEqual(recovered.entry_id,staged);assert.equal(recovered.replayed,false);
 assert.equal(await bucket.head('receipts/'+staged+'.bin'),null);
 assert.deepEqual(new Uint8Array(await (await a('GET',ip+'/attachments/'+recovered.entry_id,undefined,200,true)).arrayBuffer()),ib);
 const recovery2=identity(recovered.updated_at,3001),ib2=pdf(31),stage2=await stage(interrupted,recovery2,ib2,new Date().toISOString());
 await a('POST',ip+'/events',{...kind,attachment_ids:[stage2]},422,false,version(recovered.updated_at));
 assert.equal((await a('POST',ip+'/attachments',form(ib2),409,false,{'Idempotency-Key':recovery2['Idempotency-Key'],'X-Foliorill-Locale':'en'})).code,'UPLOAD_INTENT_CONFLICT');
 await a('PATCH',ip,{brand:'Competing edit'});
 assert.equal((await a('POST',ip+'/attachments',form(ib2),412,false,recovery2)).code,'RESTORE_REVISION_CONFLICT');
 assert.equal(await bucket.head('receipts/'+stage2+'.bin'),null);
 assert.equal((await a('GET',ip+'?include=relationships')).item.attachments.length,1);
 const later=(await a('GET',ip)).item.updated_at;
 assert.equal((await a('POST',ip+'/attachments',form(ib2),409,false,{...recovery2,...version(later)})).code,'UPLOAD_INTENT_CONFLICT');
 await a('DELETE',ip+'/attachments/'+recovered.entry_id,undefined,200,false,version(later));
 await a('POST',ip+'/attachments',form(ib),410,false,ih);
 await db.prepare('UPDATE item_receipt_uploads SET expires_at=unixepoch()-1 WHERE item_id=? AND upload_key=?').bind(interrupted.id,ih['Idempotency-Key']).run();
 assert.equal((await a('POST',ip+'/attachments',form(ib),412,false,ih)).code,'RESTORE_REVISION_CONFLICT');
 assert.deepEqual((await a('GET',ip)).item.attachments,[]);

 // Parent batch receipt is ordered and its original revisions do not follow subsequent edits.
 await a('DELETE',path);await a('DELETE',ip);assert.deepEqual((await a('GET','/api/items')).items,[]);
 const importPath='/api/items/import',batch={import_id:key(4000),require_empty:true,expected_ids:[],rows:[{name:'Same'},{name:'Same'}]},en={'X-Foliorill-Locale':'en'};
 assert.equal((await a('POST',importPath,{...batch,replay_only:true},409,false,en)).code,'RESTORE_BATCH_RECEIPT_MISSING');
 const ack=await a('POST',importPath,batch);assert.equal(ack.imported,2);assert.equal(ack.revisions.length,2);
 for(let j=0;j<2;j++)assert.equal((await a('GET','/api/items/'+ack.ids[j])).item.updated_at,ack.revisions[j]);
 await a('PATCH','/api/items/'+ack.ids[0],{brand:'Later'});
 assert.deepEqual(await a('POST',importPath,{...batch,replay_only:true}),{...ack,replayed:true});
 await b('POST',importPath,{...batch,replay_only:true},409);
 const proposals=[4001,4002].map(n=>({import_id:key(n),expected_ids:ack.ids.slice().reverse(),rows:[{name:'Same'}]}));
 const races=await Promise.all(proposals.map(x=>a('POST',importPath,x,[200,409],true)));assert.deepEqual(races.map(r=>r.status).sort(),[200,409]);
 assert.equal((await a('GET','/api/items')).items.length,3);
 console.log('Passed native relationship transactions: 12 equal-name equal-length distinct originals, exact child IDs and committed revisions, stale/cross-account guards, long-lived receipts, real interrupted D1/R2 staging, parent batch replay and competing writes.');
}

/** Physical bytes are tested above. This separate bounded load uses synthetic metadata only. */
export async function verifyRelationshipCapacity(client,db,bucket){
 const owners=[];
 for(let j=0;j<2;j++){
  const c=client(),o=(await c('POST','/api/auth/register',{name:'Capacity',email:`graph-capacity-${j}@example.test`,password:'Synthetic graph capacity 2027!'},201)).user.id;owners.push({c,o});
 }
 const stamp='2026-11-13T00:00:00.000Z',samples=[];
 for(let j=0;j<2;j++){
  const prefix=j*1000000+5000000,uid=owners[j].o,iid=i=>key(prefix+i),eid=(i,n)=>key(prefix+10000+i*500+n),aid=(i,n)=>key(prefix+100000+i*12+n);
  const itemids=Array.from({length:1000},(_,i)=>iid(i));
  await db.prepare("INSERT INTO items(id,owner_id,name,created_at,updated_at) SELECT value,?,'Synthetic maximum',?,? FROM json_each(?)").bind(uid,stamp,stamp,JSON.stringify(itemids)).run();
  for(let i=0;i<1000;i+=50){const docs=[];for(let k=i;k<Math.min(1000,i+50);k++)for(let n=0;n<12;n++)docs.push([aid(k,n),iid(k)]);
    await db.prepare("INSERT INTO item_attachments(id,item_id,name,mime,size,created_at,state) SELECT json_extract(value,'$[0]'),json_extract(value,'$[1]'),'same.pdf','application/pdf',36,?,'ready' FROM json_each(?)").bind(stamp,JSON.stringify(docs)).run();}
  for(let i=0;i<10;i++){const ev=Array.from({length:500},(_,n)=>[eid(i,n),iid(i)]);
    await db.prepare("INSERT INTO item_events(id,item_id,kind,title,date,notes,created_at) SELECT json_extract(value,'$[0]'),json_extract(value,'$[1]'),'维修','Same record','2026-11-13','',? FROM json_each(?)").bind(stamp,JSON.stringify(ev)).run();
    await db.prepare('INSERT INTO item_event_attachments(item_id,event_id,attachment_id) SELECT e.item_id,e.id,a.id FROM item_events e JOIN item_attachments a ON a.item_id=e.item_id WHERE e.item_id=?').bind(iid(i)).run();}
  assert.equal((await db.prepare('SELECT count(*) AS n FROM item_event_attachments r JOIN items i ON i.id=r.item_id WHERE i.owner_id=?').bind(uid).first()).n,60000);
  const firstItem=key(5000000),firstOwner=owners[0],n=await db.prepare(EVENT_ATTACHMENT_LINKS_SQL).bind(firstOwner.o,firstItem).all();assert.equal(n.results.length,6000);
  const plan=(await db.prepare('EXPLAIN QUERY PLAN '+EVENT_ATTACHMENT_LINKS_SQL).bind(firstOwner.o,firstItem).all()).results.map(x=>x.detail).join(' ');
  assert.match(plan,/SEARCH i .*\(id=\?\)/);assert.match(plan,/SEARCH r USING PRIMARY KEY \(item_id=\?\)/);assert.doesNotMatch(plan,/SCAN r/);
  const response=(await firstOwner.c('GET','/api/items/'+firstItem+'?include=relationships')).item;assert.equal(response.events.length,500);assert.equal(response.attachments.length,12);assert(response.events.every(e=>e.attachment_ids.length===12));
  samples.push({rowsRead:n.meta.rows_read,plan,length:JSON.stringify(response).length});
 }
 assert.equal(samples[0].length,samples[1].length);assert(samples[1].rowsRead<=samples[0].rowsRead+2,JSON.stringify(samples));
 await owners[1].c('GET','/api/items/'+key(5000000)+'?include=relationships',undefined,404);
 console.log('Passed native maximum synthetic relationship capacity: '+JSON.stringify(samples));
 await verifyMaximumRelationshipExports(owners[0].c,db,bucket,key(5000000));
}
