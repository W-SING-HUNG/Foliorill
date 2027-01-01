/** Private action outputs through the real Worker and its existing native bindings. */
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {fileURLToPath} from "node:url";

const detailSuffix="?include=relationships,actions";
const summaryKeys="id name category brand model purchased_on return_until warranty_until merchant currency price created_at updated_at archived_at event_count attachment_count".split(" ").sort();
const detailKeys=[...summaryKeys.filter(k=>!["event_count","attachment_count"].includes(k)),"notes","serial","events","attachments"].sort();
const keys=value=>Object.keys(value).sort();
const without=(value,key)=>Object.fromEntries(Object.entries(value).filter(([k])=>k!==key));
function absent(s,markers){
  for(const marker of markers)if(marker)assert(!s.includes(marker),"Private action marker disclosed: "+marker);
}
function noStorage(response,index=false){
  const directives=(response.headers.get("cache-control")||"").toLowerCase().split(",").map(s=>s.trim());
  assert(directives.includes("no-store")&&!directives.includes("public"),"Private response must never be stored");
  if(index){
    const robots=(response.headers.get("x-robots-tag")||"").toLowerCase().split(",").map(s=>s.trim());
    assert(["noindex","nofollow","noarchive"].every(v=>robots.includes(v)));
  }
}
function checkReceipt(ack){
  assert.deepEqual(keys(ack),["action_id","committed_revision","item","replayed","result_event_id"]);
  assert.equal(ack.replayed,false);assert.equal(ack.committed_revision,ack.item.updated_at);
  assert(ack.item.actions.some(x=>x.id===ack.action_id));
}
function calendarProjection(bytes,markers){
  const text=Buffer.from(bytes).toString("utf8").replace(/\r\n[ \t]/g,"");
  absent(text,markers);
  return text.split("BEGIN:VEVENT\r\n").slice(1).map(x=>x.split("END:VEVENT",1)[0].split("\r\n").filter(
    line=>line&&!line.startsWith("DTSTAMP:")&&!line.startsWith("LAST-MODIFIED:")));
}

export async function verifyActionExportPrivacy(client){
  const a=client(),b=client(),guest=client();
  for(const [c,n] of [[a,"action-export-owner"],[b,"action-export-reader"]])
    await c("POST","/api/auth/register",{name:n,email:n+"@example.test",password:"Private action boundary 2027+"},201);
  let key=0;
  const today=new Date().toISOString().slice(0,10),finished=new Date(Date.now()-2*86400000).toISOString().slice(0,10);
  const markers=["PRIVATE-ACTION-","2098-08-20","2098-08-22","2098-08-23","2001-02-03","2098-08-24","2098-08-25"];
  markers.push(...markers.filter(v=>/^\d/.test(v)).map(v=>v.replaceAll("-","")));
  const create=async(c,data)=>(await c("POST","/api/items",data,201)).item;
  const main=await create(a,{name:"Privacy camera",brand:"Field",notes:"Original owner note",serial:"LOCAL-SERIAL",return_until:"2098-09-21",warranty_until:"2098-10-21"});
  const path="/api/items/"+main.id,detail=async(base,actions=true)=>{
    const r=await a("GET",base+(actions?detailSuffix:""),undefined,200,true);
    noStorage(r);return (await r.json()).item;
  };
  const version=async(base,keyed=false)=>{
    const headers={"If-Match":'"'+(await detail(base)).updated_at+'"'};
    if(keyed)headers["Idempotency-Key"]=(++key).toString(16).padStart(32,"0");
    return headers;
  };
  const originals={};
  for(let n=0;n<2;n++){
    const pdf="%PDF-1.4\n% original sample "+n+"\n%%EOF\n",form=new FormData();form.set("file",new Blob([pdf],{type:"application/pdf"}),"same.pdf");
    await a("POST",path+"/attachments",form,201);
    const file=(await detail(path)).attachments.find(f=>!Object.hasOwn(originals,f.id));originals[file.id]=pdf;
  }
  const fids=Object.keys(originals),srcInput={date:"2026-12-01",kind:"维修",title:"Existing repaired part",notes:"Original record note",attachment_ids:[fids[0]]};
  await a("POST",path+"/events",srcInput,201,false,await version(path));
  const source=(await detail(path)).events[0].id;
  const action=async(base,title,due_on,source_event_id)=>{
    const response=await a("POST",base+"/actions"+detailSuffix,{title,due_on,...(source_event_id?{source_event_id}:{})},201,true,await version(base,true));
    noStorage(response);const ack=await response.json();checkReceipt(ack);assert.equal(ack.result_event_id,null);
    const act=(await detail(base)).actions.find(v=>v.id===ack.action_id);
    assert.deepEqual([act.title,act.due_on,act.status,act.source_event_id],[title,due_on,"open",source_event_id??null]);
    markers.push(act.id);return act;
  };
  const transition=async(act,op,data)=>{
    const response=await a("POST",path+"/actions/"+act.id+"/"+op+detailSuffix,data,200,true,await version(path,true));
    noStorage(response);const ack=await response.json();checkReceipt(ack);assert.equal(ack.action_id,act.id);
    const outcome=(await detail(path)).actions.find(v=>v.id===act.id);
    assert.equal(ack.result_event_id,op==="complete"?outcome.completion_event_id:null);return outcome;
  };
  const archived=await create(a,{name:"Archived private object",return_until:"2098-09-21"}),archivePath="/api/items/"+archived.id;
  const archivedAction=await action(archivePath,"PRIVATE-ACTION-ARCHIVE","2098-08-25");
  await a("POST",archivePath+"/archive",{archived:true,expected_updated_at:(await detail(archivePath)).updated_at});
  await create(a,{name:"Expired private object",return_until:"2000-01-01"});
  const foreign=await create(b,{name:"OTHER-OWNER",return_until:"2098-09-21"}),foreignPath="/api/items/"+foreign.id;
  const foreignAck=await b("POST",foreignPath+"/actions",{title:"PRIVATE-ACTION-FOREIGN",due_on:"2098-08-25"},201,false,
    {"If-Match":'"'+foreign.updated_at+'"',"Idempotency-Key":"f".repeat(32)});
  checkReceipt(foreignAck);const foreignAction=foreignAck.item.actions.find(x=>x.id===foreignAck.action_id);markers.push(foreignAction.id);
  const initial=await detail(path,false),privateKeys=detailKeys,eventKeys=["id","kind","title","date","notes"].sort(),relatedEventKeys=[...eventKeys,"attachment_ids"].sort();
  assert.deepEqual(keys(initial),privateKeys);assert.deepEqual(keys(initial.events[0]),eventKeys);
  const calendars={},inventory={},fingerprints=new Map();
  for(const lang of ["en","zh-CN"]){
    calendars[lang]=calendarProjection(await(await a("GET","/api/calendar.ics?tz_offset=0&lang="+lang,undefined,200,true)).arrayBuffer(),markers);
    inventory[lang]=Buffer.from(await(await a("GET","/api/items/export.csv?lang="+lang,undefined,200,true)).arrayBuffer());
  }
  assert.equal(calendars.en.length,2);
  const token="/calendar/"+(await a("POST","/api/calendar/subscription",{lang:"en",tz_name:"Etc/UTC",tz_offset:0},201)).url.split("/").at(-1);
  const shareBody={fields:["brand","warranty_until"],expires_days:7};
  const oldPublic=(await a("POST",path+"/passes",shareBody,201)).pass.url.replace("/p/","/api/public/");
  const oldSnapshot=await guest("GET",oldPublic);
  assert.deepEqual(keys(oldSnapshot),["created_at","expires_at","item"]);
  assert.deepEqual(oldSnapshot.item,{name:"Privacy camera",brand:"Field",warranty_until:"2098-10-21"});absent(JSON.stringify(oldSnapshot),markers);
  async function selection(event_ids,attachment_ids,lang="en",include_relationships=true){
    return {purpose:"repair",description:"",request:"",fields:[],event_ids,attachment_ids,
      expected_updated_at:(await detail(path)).updated_at,lang,...(include_relationships?{include_relationships}:{})};
  }
  async function checkBundle(response,item,graph_item,lang,privateReport,event_ids,file_ids,include_relationships=true){
    const args={item,graph_item,originals,forbidden:markers,lang,private:privateReport,event_ids,file_ids,include_relationships};
    const actual=JSON.parse(execFileSync("python",[fileURLToPath(new URL("./action_export_privacy_checks.py",import.meta.url)),JSON.stringify(args)],
      {input:Buffer.from(await response.arrayBuffer())}).toString());
    const key=JSON.stringify(privateReport?[lang,"private",item.events.map(e=>e.id)]:[lang,"service",event_ids,file_ids,include_relationships]);
    if(fingerprints.has(key))assert.deepEqual(actual,fingerprints.get(key),"Private actions changed old output content");
    else fingerprints.set(key,actual);
  }
  async function capture(es,fs,expected){
    const ordinary=await detail(path,false),related=(await a("GET",path+"?include=relationships")).item,privateItem=await detail(path);
    assert.deepEqual(keys(ordinary),privateKeys);assert.deepEqual(keys(related),privateKeys);
    assert.deepEqual(keys(without(privateItem,"actions")),privateKeys);
    for(const r of ordinary.events)assert.deepEqual(keys(r),eventKeys);
    for(const r of related.events)assert.deepEqual(keys(r),relatedEventKeys);
    assert.deepEqual(new Set(ordinary.events.map(e=>e.id)),new Set(expected));
    for(const data of [ordinary,related])absent(JSON.stringify(data),markers);
    const summary=(await a("GET","/api/items")).items;
    for(const row of summary)assert.deepEqual(keys(row),summaryKeys);
    absent(JSON.stringify(summary),markers);
    const opted=await a("GET","/api/items?include=actions",undefined,200,true);noStorage(opted);
    absent(JSON.stringify((await opted.json()).items),markers.filter(m=>!/^\d/.test(m)||m.length===32));
    for(const lang of ["en","zh-CN"]){
      const calendar=await a("GET","/api/calendar.ics?tz_offset=0&lang="+lang,undefined,200,true);noStorage(calendar,true);
      assert.deepEqual(calendarProjection(await calendar.arrayBuffer(),markers),calendars[lang]);
      const csv=Buffer.from(await(await a("GET","/api/items/export.csv?lang="+lang,undefined,200,true)).arrayBuffer());assert.deepEqual(csv,inventory[lang]);absent(csv.toString("utf8"),markers);
      await checkBundle(await a("GET",path+"/export.zip?lang="+lang,undefined,200,true),ordinary,related,lang,true);
      for(const linked of [false,true])
        await checkBundle(await a("POST",path+"/service-kit.zip",await selection(es,fs,lang,linked),200,true),ordinary,related,lang,false,es,fs,linked);
    }
    const feed=await guest("GET",token+"?include=actions",undefined,200,true);
    assert.deepEqual(calendarProjection(await feed.arrayBuffer(),markers),calendars.en);noStorage(feed,true);
    const oldResponse=await guest("GET",oldPublic,undefined,200,true);noStorage(oldResponse,true);
    assert.deepEqual(await oldResponse.json(),oldSnapshot);
  }
  await capture([source],[fids[0]],[source]);
  const longTitle=("PRIVATE-ACTION-LONG "+"维修复查".repeat(40)).slice(0,160);
  const overdue=await action(path,longTitle,"2001-02-03",source),noHistory=await action(path,"PRIVATE-ACTION-NO-RESULT","2098-08-20"),
    explicit=await action(path,"PRIVATE-ACTION-RESULT","2098-08-22",source),cancelled=await action(path,"PRIVATE-ACTION-CANCEL","2098-08-23"),
    dueToday=await action(path,"PRIVATE-ACTION-TODAY",today);
  assert.equal(new Set([overdue,noHistory,explicit,cancelled,dueToday].map(a=>a.id)).size,5);
  await capture([source],[fids[0]],[source]);
  noStorage(await a("PATCH",path+"/actions/"+overdue.id+detailSuffix,{due_on:"2098-08-24"},200,true,await version(path)));
  assert.equal((await detail(path)).actions.find(x=>x.id===overdue.id).due_on,"2098-08-24");
  const closed=await transition(noHistory,"complete",{completed_on:finished});
  assert.equal(closed.status,"completed");assert.equal(closed.completion_event_id,null);
  const canceled=await transition(cancelled,"cancel",{cancelled_on:finished});assert.equal(canceled.status,"cancelled");
  await capture([source],[fids[0]],[source]);
  const resultInput={date:finished,kind:"维修",title:"Recorded repair result",notes:"Owner reviewed the actual repair",attachment_ids:[fids[1]]};
  const done=await transition(explicit,"complete",{completed_on:finished,result_event:resultInput});
  assert.equal(done.status,"completed");assert(done.completion_event_id);
  const resultId=done.completion_event_id,result=(await detail(path)).events.find(e=>e.id===resultId);
  assert.deepEqual(Object.fromEntries(Object.keys(resultInput).map(k=>[k,result[k]])),resultInput);
  await capture([resultId],[fids[1]],[source,resultId]);
  await capture([source],[fids[0]],[source,resultId]);
  assert.equal((await detail(path)).actions.length,5);assert.equal((await detail(archivePath)).actions[0].id,archivedAction.id);
  const actionable=await a("GET","/api/items/next-actions?today="+today+"&window=all&offset=0&limit=50",undefined,200,true);
  noStorage(actionable);const activeActions=JSON.stringify(await actionable.json());
  assert(activeActions.includes(overdue.id)&&activeActions.includes(dueToday.id));
  absent(activeActions,[closed.id,canceled.id,done.id,archivedAction.id,foreignAction.id]);
  for(const response of [await b("GET",path+detailSuffix,undefined,404,true),await guest("GET",path+detailSuffix,undefined,401,true)]){
    noStorage(response);absent(await response.text(),markers);
  }
  await b("GET",path+"/export.zip",undefined,404,true);await guest("GET","/api/calendar.ics",undefined,401,true);
  await a("PATCH","/api/calendar/subscription",{lang:"en",include_actions:true},422,true);
  await a("POST","/api/calendar/subscription",{lang:"en",include_actions:true},422,true);
  assert.deepEqual(calendarProjection(await(await guest("GET",token,undefined,200,true)).arrayBuffer(),markers),calendars.en);
  await a("POST",path+"/service-kit.zip",{...await selection([resultId],[fids[1]]),action_ids:[explicit.id]},422,true);
  await a("POST",path+"/passes",{fields:["actions"],expires_days:7},422,true);
  const publicPath=(await a("POST",path+"/passes",shareBody,201)).pass.url.replace("/p/","/api/public/");
  const snapshot=await guest("GET",publicPath);assert.deepEqual(keys(snapshot),keys(oldSnapshot));assert.deepEqual(snapshot.item,oldSnapshot.item);absent(JSON.stringify(snapshot),markers);
  const copied=(await b("POST",publicPath+"/save")).item_id,copy=(await b("GET","/api/items/"+copied+detailSuffix)).item;
  assert.deepEqual([copy.events,copy.attachments,copy.actions],[[],[],[]]);assert(!copy.notes&&!copy.serial);
  await a("DELETE","/api/calendar/subscription",undefined,204);await guest("GET",token,undefined,404,true);
  console.log("Passed native private action disclosure: actual private plans and explicit completed history, unchanged authenticated/old token calendars, exact CSV and bilingual ZIPs, unchanged public cards and recipient data.");
}
