import assert from 'node:assert/strict';
import {ACTION_PAGE_SQL,ACTION_QUERY_FROM} from '../edge/actions.mjs';
const key=n=>n.toString(16).padStart(32,'0');
const include='?include=relationships,actions',base='/api/items/';
const version=revision=>({'If-Match':'"'+revision+'"','X-Foliorill-Locale':'en'});
const signed=(revision,n,identity=false)=>({...version(revision),'Idempotency-Key':key(n),...(identity?{'X-Foliorill-Response':'identity'}:{})});
const original=new TextEncoder().encode('%PDF-1.4\n% private synthetic follow-up original\n%%EOF\n');
const file=()=>{const f=new FormData();f.set('file',new Blob([original],{type:'application/pdf'}),'same.pdf');return f;};
const event={date:'2026-11-13',kind:'维修',title:'Actual repair',notes:'Explicit reviewed outcome'};
const today=new Date(Date.now()-86400000).toISOString().slice(0,10);
const body={title:'Check the repaired item',due_on:'2027-01-02'};
const action=(item,id)=>item.actions.find(a=>a.id===id);
const register=async(c,tag)=>(await c('POST','/api/auth/register',{name:'Follow-up test',email:tag+'@example.test',password:'Synthetic follow-up test 2027!'},201)).user.id;
const newItem=async(c,name)=>(await c('POST','/api/items'+include,{name},201)).item;
const detail=async(c,id)=>(await c('GET',base+id+include)).item;
const record=async(c,item)=>(await c('POST',base+item.id+'/events'+include,event,201)).item;
const create=async(c,item,payload,n,identity=false)=>c('POST',base+item.id+'/actions'+include,payload,201,false,signed(item.updated_at,n,identity));
const transition=async(c,item,aid,op,payload,n)=>c('POST',base+item.id+'/actions/'+aid+'/'+op+include,payload,200,false,signed(item.updated_at,n));

async function verifyActionText(a){
 // The actual HTTP API accepts a common Unicode representation across runtimes.
 const edge="\t\n\v\f\r\x1c\x1d\x1e\x1f \x85\xa0\u1680"+Array.from({length:11},(_,n)=>String.fromCodePoint(0x2000+n)).join("")+"\u2028\u2029\u202f\u205f\u3000\ufeff";
 const raw=edge+"Cafe\u0301 👩\u200d🔧"+[...edge].reverse().join(""),canonical="Café 👩\u200d🔧";
 const item=await newItem(a,'Unicode follow-up'),iid=item.id,path=base+iid,actions=path+'/actions',value={title:raw,due_on:'2027-02-01'};
 const saved=await create(a,item,value,100),aid=saved.action_id,endpoint=actions+'/'+aid;let current=saved.item,n=101;
 assert.equal(action(current,aid).title,canonical);
 assert.deepEqual(await create(a,item,{...value,title:canonical},100),{...saved,replayed:true});
 const reject=async(method,url,body,code,field,identity=false)=>{
   const r=await a(method,url,body,422,false,signed(current.updated_at,n++,identity));
   assert.equal(r.code,code);assert.equal(r.field,field);assert.deepEqual(await detail(a,iid),current);
 };
 const invalids=[[edge,'TEXT_REQUIRED'],['a'.repeat(161),'TEXT_TOO_LONG_OR_INVALID'],
  ...["\0","\x1c","\x7f","\x85","\u009f","\ud800","\udc00"].map(ch=>["before"+ch+"after",'TEXT_TOO_LONG_OR_INVALID']),
  ...["\t","\r","\n","\u2028","\u2029"].map(ch=>["before"+ch+"after",'TEXT_ONE_LINE'])];
 for(const [title,code] of invalids){
   await reject('POST',actions,{...value,title},code,'title');
   await reject('PATCH',endpoint,{title},code,'title');
 }
 const exact="👩\u200d🔧".repeat(53)+"é";assert.equal([...exact].length,160);
 current=(await a('PATCH',endpoint+include,{title:"\ufeff"+exact+"\x85"},200,false,version(current.updated_at))).item;
 assert.equal(action(current,aid).title,exact);
 await reject('PATCH',endpoint,{title:exact+'é'},'TEXT_TOO_LONG_OR_INVALID','title');
 const v4={title:raw,due_on:'2026-01-01',status:'cancelled',source_event_id:null,completion_event_id:null,completed_on:null,cancelled_on:'2026-02-01'};
 await reject('POST',actions,{...v4,title:"x\ud800y"},'TEXT_TOO_LONG_OR_INVALID','title',true);
 const prior=current,identityNumber=n++,ack=await create(a,prior,v4,identityNumber,true);current=await detail(a,iid);
 assert.equal(action(current,ack.entry_id).title,canonical);assert.equal(ack.updated_at,current.updated_at);
 assert.deepEqual(await create(a,prior,{...v4,title:canonical},identityNumber,true),{...ack,replayed:true});
 const notes=edge+"Cafe\u0301\r\nsecond\rthird\tlabel\u2028fourth\u2029fifth 👨\u200d🔧"+edge;
 const expectedNotes="Café\nsecond\nthird\tlabel\u2028fourth\u2029fifth 👨\u200d🔧";
 const result={...event,kind:edge+"Syste\u0300me"+edge,title:raw,notes},expected={...result,kind:"Système",title:canonical,notes:expectedNotes};
 for(const [field,bad,code] of [['kind',"x\u2029y",'TEXT_ONE_LINE'],['title',"x\u0085y",'TEXT_TOO_LONG_OR_INVALID'],
  ['notes',"x\u0085y",'TEXT_TOO_LONG_OR_INVALID'],['notes',"x\ud800y",'TEXT_TOO_LONG_OR_INVALID'],['notes',"x\0y",'TEXT_TOO_LONG_OR_INVALID']]){
   await reject('POST',endpoint+'/complete',{completed_on:today,result_event:{...result,[field]:bad}},code,field);
 }
 const beforeClose=current,closeNumber=n++,completed=await transition(a,beforeClose,aid,'complete',{completed_on:today,result_event:result},closeNumber);
 current=completed.item;const outcome=current.events.find(x=>x.id===completed.result_event_id);
 assert.deepEqual(Object.fromEntries(Object.keys(expected).map(k=>[k,outcome[k]])),expected);
 assert.deepEqual(await transition(a,beforeClose,aid,'complete',{completed_on:today,result_event:expected},closeNumber),{...completed,replayed:true});
 assert.equal(action(current,aid).completion_event_id,outcome.id);
 const fresh=(await create(a,current,body,n++)).item,other=fresh.actions.find(x=>x.status==='open');
 const closed=await transition(a,fresh,other.id,'complete',{completed_on:today,result_event:{...event,kind:edge,notes:edge}},n++);
 const blank=closed.item.events.find(x=>x.id===closed.result_event_id);assert.equal(blank.kind,"记录");assert.equal(blank.notes,"");
 // New ordinary history is portable; explicit historical restoration keeps its original value.
 const legacy={...event,title:"\x85Legacy title\x85"};
 let old=(await a('POST',path+'/events'+include,legacy,201)).item;assert(old.events.some(ev=>ev.title==="Legacy title"));
 old=(await a('POST',path+'/events'+include,legacy,201,false,{...signed(old.updated_at,n++),"X-Foliorill-Archive-Values":"exact"})).item;
 const historical=old.events.find(ev=>ev.title===legacy.title);assert(historical);
 const edited=(await a('PATCH',path+'/events/'+historical.id+include,{title:historical.title,notes:"Edited notes"},200,false,version(old.updated_at))).item;
 assert.equal(edited.events.find(ev=>ev.id===historical.id).title,legacy.title);
 console.log('Passed native action and ordinary Unicode canonical titles, identity replays, atomic completion, controls, scalar limits and exact restored history.');
}

export async function verifyItemActions(client,db,bucket){
 const a=client(),b=client(),guest=client();const uid=await register(a,'actions-owner'),other=await register(b,'actions-other');
 const caps=(await a('GET','/api/items')).capabilities;assert(caps.item_actions&&caps.restore_action_identities);
 let item=await record(a,await newItem(a,'Synthetic item')),iid=item.id,path=base+iid;
 item=(await a('POST',path+'/attachments'+include,file(),201)).item;const source=item.events[0].id,doc=item.attachments[0].id;
 const outside=await record(b,await newItem(b,'Other household')),same=await record(a,await newItem(a,'Other own item'));
 for(const e of [outside.events[0].id,same.events[0].id,'a'.repeat(32)]){
  const r=await a('POST',path+'/actions',{...body,source_event_id:e},422,false,signed(item.updated_at,1));assert.equal(r.code,'ACTION_LINK_INVALID');
 }
 assert.deepEqual(await detail(a,iid),item);await b('POST',path+'/actions',body,404,false,signed(item.updated_at,1));await guest('GET',path+include,undefined,401);
 const intent={...body,source_event_id:source},created=await create(a,item,intent,2),aid=created.action_id,ap=path+'/actions/'+aid;
 assert.equal(created.result_event_id,null);assert.equal(created.committed_revision,created.item.updated_at);assert.equal(action(created.item,aid).source_event_id,source);
 assert.deepEqual(await create(a,item,intent,2),{...created,replayed:true});
 let current=created.item;assert(!Object.hasOwn((await a('GET',path)).item,'actions'));assert(!Object.hasOwn((await a('GET',path+'?include=relationships')).item,'actions'));
 await a('PATCH',ap,{due_on:'2027-02-01'},428);
 current=(await a('PATCH',ap+include,{due_on:'2027-02-01'},200,false,version(current.updated_at))).item;
 assert.equal(action(current,aid).source_event_id,source);
 await a('PATCH',ap,{source_event_id:null},412,false,version(created.item.updated_at));
 // A staging document cannot become a completion record's original.
 const stage=crypto.randomUUID().replaceAll('-','');await db.prepare("INSERT INTO item_attachments(id,item_id,name,mime,size,created_at,state) VALUES(?,?,?,?,?,?,'staging')").bind(stage,iid,'staging.pdf','application/pdf',12,new Date().toISOString()).run();
 const invalid={completed_on:today,result_event:{...event,attachment_ids:[stage]}};
 const rejected=await a('POST',ap+'/complete',invalid,422,false,signed(current.updated_at,3));assert.equal(rejected.code,'EVENT_ATTACHMENTS_INVALID');assert.deepEqual(await detail(a,iid),current);
 assert.equal((await db.prepare('SELECT count(*) n FROM item_action_receipts WHERE item_id=? AND request_key=?').bind(iid,key(3)).first()).n,0);
 const future=new Date(Date.now()+3*86400000).toISOString().slice(0,10);
 assert.equal((await a('POST',ap+'/cancel',{cancelled_on:future},422,false,signed(current.updated_at,4))).code,'ACTION_RESOLVED_DATE_FUTURE');
 const close={completed_on:today,result_event:{...event,attachment_ids:[doc]}},heads=signed(current.updated_at,5);
 // Same-key overlapping requests commit exactly one real history and one state change.
 const replies=await Promise.all([a('POST',ap+'/complete'+include,close,200,false,heads),a('POST',ap+'/complete'+include,close,200,false,heads)]);
 assert.equal(replies.filter(r=>r.replayed).length,1);assert.equal(replies[0].result_event_id,replies[1].result_event_id);assert.equal(replies[0].committed_revision,replies[1].committed_revision);
 const closed=replies.find(r=>!r.replayed),resultId=closed.result_event_id;current=await detail(a,iid);
 assert.equal(action(current,aid).status,'completed');assert.equal(action(current,aid).completion_event_id,resultId);assert.equal(current.events.length,2);assert.deepEqual(current.events.find(e=>e.id===resultId).attachment_ids,[doc]);
 await a('PATCH',ap,{title:'Cannot silently alter history'},409,false,version(current.updated_at));
 current=(await transition(a,current,aid,'reopen',{},6)).item;assert.equal(action(current,aid).status,'open');assert.equal(action(current,aid).completion_event_id,null);assert.equal(current.events.length,2);
 // Another session deletes the original outcome, then explicitly completes with an existing
 // record. A late response may identify the old confirmed result but never claims it is current.
 current=(await a('DELETE',path+'/events/'+resultId+include,undefined,200,false,version(current.updated_at))).item;
 current=(await transition(a,current,aid,'complete',{completed_on:today,completion_event_id:source},7)).item;
 const late=await a('POST',ap+'/complete'+include,close,200,false,heads);assert(late.replayed);assert.equal(late.action_id,aid);assert.equal(late.result_event_id,resultId);assert.equal(late.committed_revision,closed.committed_revision);
 assert.notEqual(late.item.updated_at,late.committed_revision);assert.deepEqual(late.item,current);assert.equal(action(late.item,aid).completion_event_id,source);assert.equal(late.item.events.length,1);
 // The pre-action deletion path still clears both FK columns when the explicitly selected
 // source and completion record are the same, preserving the action and resolved date.
 await a('DELETE',path+'/events/'+source,undefined,200,false,version(current.updated_at));current=await detail(a,iid);
 assert.equal(action(current,aid).source_event_id,null);assert.equal(action(current,aid).completion_event_id,null);assert.equal(action(current,aid).completed_on,today);assert.equal(action(current,aid).status,'completed');
 assert.deepEqual(new Uint8Array(await (await a('GET',path+'/attachments/'+doc,undefined,200,true)).arrayBuffer()),original);

 // V4 identity creation preserves a historical state and its exact first commit indefinitely.
 const existing=await record(a,current),existingId=existing.events[0].id,v4={title:'Historical follow-up',due_on:'2026-01-01',status:'cancelled',source_event_id:existingId,completion_event_id:null,completed_on:null,cancelled_on:'2077-01-01'};
 const ack=await create(a,existing,v4,8,true);assert.deepEqual(Object.keys(ack).sort(),['accepted','entry_id','item_id','replayed','updated_at']);assert(!ack.replayed);
 current=await detail(a,iid);assert.equal(action(current,ack.entry_id).cancelled_on,'2077-01-01');assert.equal(action(current,ack.entry_id).source_event_id,existingId);
 await db.prepare("UPDATE item_action_receipts SET expires_at=unixepoch()-1 WHERE item_id=? AND identity=0").bind(iid).run();
 assert.deepEqual(await create(a,existing,v4,8,true),{...ack,replayed:true});
 assert.equal((await a('POST',path+'/actions',v4,409,false,signed(current.updated_at,8,true))).code,'ACTION_INTENT_CONFLICT');
 // Two distinct new transition intents cannot both accept one reviewed revision.
 current=(await transition(a,current,aid,'reopen',{},9)).item;
 const races=await Promise.all([a('POST',ap+'/complete'+include,{completed_on:today,result_event:event},[200,412],true,signed(current.updated_at,10)),a('POST',ap+'/cancel'+include,{cancelled_on:today},[200,412],true,signed(current.updated_at,11))]);
 assert.deepEqual(races.map(r=>r.status).sort(),[200,412]);current=await detail(a,iid);assert.equal(current.events.length,action(current,aid).status==='completed'?2:1);
 await a('DELETE',path+'/actions/'+ack.entry_id,undefined,200,false,version(current.updated_at));
 assert.equal((await a('POST',path+'/actions',v4,410,false,signed(existing.updated_at,8,true))).code,'ACTION_REMOVED_INTENT');
 await db.prepare('UPDATE item_action_receipts SET expires_at=unixepoch()-1 WHERE item_id=? AND request_key=?').bind(iid,key(8)).run();
 assert.equal((await a('POST',path+'/actions',v4,412,false,signed(existing.updated_at,8,true))).code,'RESTORE_REVISION_CONFLICT');
 // A full service history still allows a completion without inventing another event.
 let capItem=await newItem(a,'Event ceiling');let plan=(await create(a,capItem,body,12)).item;const capAid=plan.actions[0].id;
 const rows=Array.from({length:500},(_,n)=>[key(70000000000+n),capItem.id]);
 await db.prepare("INSERT INTO item_events(id,item_id,kind,title,date,notes,created_at) SELECT json_extract(value,'$[0]'),json_extract(value,'$[1]'),'维修','Synthetic history','2026-11-13','',? FROM json_each(?)").bind(plan.updated_at,JSON.stringify(rows)).run();
 await a('POST',base+capItem.id+'/actions/'+capAid+'/complete',{completed_on:today,result_event:event},409,false,signed(plan.updated_at,13));
 assert.equal((await detail(a,capItem.id)).events.length,500);assert.equal((await detail(a,capItem.id)).actions[0].status,'open');
 assert.equal((await transition(a,plan,capAid,'complete',{completed_on:today},14)).item.actions[0].status,'completed');
 const paused=(await create(a,await newItem(a,'Paused item'),{title:'Paused title',due_on:'2026-12-30'},15)).item;
 const archived=(await a('POST',base+paused.id+'/archive'+include,{archived:true,expected_updated_at:paused.updated_at})).item;assert.equal(archived.actions[0].status,'open');
 const active=(await create(a,await newItem(a,'Active item'),{title:'Private title',due_on:'2027-01-01'},16)).item;
 const foreignAction=(await create(b,outside,{title:'Foreign title',due_on:'2026-12-30'},17)).item;
 let overview=await a('GET','/api/items/next-actions?today=2027-01-01&limit=3');assert.equal(overview.total,1);assert.equal(overview.counts.today,1);assert.equal(overview.actions[0].item.id,active.id);assert.equal(overview.actions[0].title,'Private title');
 const summaries=(await a('GET','/api/items?include=actions')).items;assert.equal(summaries.find(r=>r.id===archived.id).open_action_count,1);assert.doesNotMatch(JSON.stringify(summaries),/Paused title|Private title|Foreign title/);
 await guest('GET','/api/items/next-actions?today=2027-01-01',undefined,401);
 await verifyActionText(a);
 // Account removal cascades its actions/receipts, never another account's action.
 await a('DELETE','/api/auth/account',{password:'Synthetic follow-up test 2027!',confirm:true});
 assert.equal((await db.prepare('SELECT count(*) n FROM item_actions WHERE item_id=?').bind(active.id).first()).n,0);
 assert.equal((await db.prepare('SELECT count(*) n FROM item_action_receipts WHERE item_id=?').bind(iid).first()).n,0);
 assert.equal((await detail(b,foreignAction.id)).actions[0].title,'Foreign title');
 console.log('Passed native one-time item actions: explicit atomic results, exact ordinary and V4 identities, late acknowledgements, guarded reopen/cancel, same-parent links, foreign/staging denial, event limits, archive pause and account cascades.');
}

export async function verifyActionCapacity(client,db){
 const accounts=[];for(let j=0;j<2;j++){const c=client(),uid=await register(c,'actions-capacity-'+j);accounts.push({c,uid});}
 const stamp='2026-11-13T00:00:00.000Z',today='2027-01-01',sample=[];
 for(let j=0;j<2;j++){
  const prefix=8000000000+j*1000000,uid=accounts[j].uid,iid=i=>key(prefix+i),aid=(i,n)=>key(prefix+10000+i*500+n),ids=Array.from({length:1000},(_,i)=>iid(i));
  await db.prepare("INSERT INTO items(id,owner_id,name,created_at,updated_at) SELECT value,?,'Synthetic maximum',?,? FROM json_each(?)").bind(uid,stamp,stamp,JSON.stringify(ids)).run();
  for(let i=0;i<10;i++){const rows=Array.from({length:500},(_,n)=>[aid(i,n),iid(i),n%2?'2027-01-01':'2026-12-31']);
   await db.prepare("INSERT INTO item_actions(id,item_id,title,due_on,status,created_at) SELECT json_extract(value,'$[0]'),json_extract(value,'$[1]'),?,json_extract(value,'$[2]'),'open',? FROM json_each(?)").bind('🔧'.repeat(160),stamp,JSON.stringify(rows)).run();}
  const first=accounts[0],bind=[first.uid,'all','all',today,'all',today,'all',today,50,0];
  const plan=(await db.prepare('EXPLAIN QUERY PLAN '+ACTION_PAGE_SQL).bind(...bind).all()).results.map(r=>r.detail).join(' ');
  assert.match(plan,/SEARCH i USING INDEX items_owner_updated \(owner_id=\?\)/);assert.match(plan,/SEARCH a USING INDEX item_actions_by_item \(item_id=\? AND status=\?\)/);assert.doesNotMatch(plan,/SCAN a/);
  const exact=await db.prepare(ACTION_PAGE_SQL).bind(...bind).all();assert.equal(exact.results.length,50);
  const counts=await db.prepare('SELECT count(*) AS n'+ACTION_QUERY_FROM).bind(first.uid).all();assert.equal(counts.results[0].n,5000);
  const page=(await first.c('GET','/api/items/next-actions?today=2027-01-01')).actions;assert.equal(page.length,50);
  sample.push({rowsRead:exact.meta.rows_read,countRows:counts.meta.rows_read,bytes:Buffer.byteLength(JSON.stringify(page)),plan});
 }
 assert.equal(sample[0].bytes,sample[1].bytes);assert(sample[1].rowsRead<=sample[0].rowsRead+2,JSON.stringify(sample));assert(sample[1].countRows<=sample[0].countRows+2,JSON.stringify(sample));
 const c=accounts[0].c,path='/api/items/next-actions?today=2027-01-01';const last=await c('GET',path+'&offset=4950');assert.equal(last.total,5000);assert.equal(last.actions.length,50);assert.equal(last.next_offset,null);assert.deepEqual(last.counts,{overdue:2500,today:2500,upcoming:0});
 assert.equal((await c('GET',path+'&window=today&offset=2499')).actions.length,1);
 const first=await detail(c,key(8000000000)),other=await detail(c,key(8000000010));assert.equal(first.actions.length,500);assert.equal(other.actions.length,0);
 assert.equal((await c('POST',base+first.id+'/actions',body,409,false,signed(first.updated_at,18))).code,'ACTION_CAPACITY');
 assert.equal((await c('POST',base+other.id+'/actions',body,409,false,signed(other.updated_at,19))).code,'ACCOUNT_ACTION_CAPACITY');
 const lean=(await c('GET','/api/items?include=actions')).items;assert.equal(lean.length,1000);assert.equal(lean.reduce((n,x)=>n+x.action_count,0),5000);assert.doesNotMatch(JSON.stringify(lean),/🔧/);
 console.log('Passed native maximum action query and exact limits: '+JSON.stringify(sample));
}
