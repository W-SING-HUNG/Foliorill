/** Run against the Worker API and inspect its actual offline ZIP, not response labels. */
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {fileURLToPath} from "node:url";

export async function verifyRelationshipExports(owner,other){
  let item=(await owner("POST","/api/items",{name:"Camera",brand:"Field",notes:"PRIVATE-PASSPORT",serial:"PRIVATE-SERIAL"},201)).item;
  const path="/api/items/"+item.id,docs=[],events=[];
  const match=()=>({"If-Match":'"'+item.updated_at+'"'});
  for(const [index,name] of ["Invoice #2% & report.pdf","Invoice #2% & report.pdf","Personal file.pdf","Extra.pdf"].entries()){
    const form=new FormData();form.set("file",new Blob(["%PDF-1.4\n% Archive "+index+"\n%%EOF\n"],{type:"application/pdf"}),name);
    item=(await owner("POST",path+"/attachments",form,201)).item;
    docs.push(item.attachments.find(f=>!docs.some(v=>f.id===v.id)));
  }
  const d=docs.map(f=>f.id);
  for(const [title,list] of [["Service A",[0,1,2]],["Service B",[1]],["Private work",[0]]]){
    item=(await owner("POST",path+"/events",{date:"2026-12-01",kind:"维修",title,notes:"PRIVATE-NOTES",attachment_ids:list.map(i=>d[i])},201,false,match())).item;
    events.push(item.events.find(e=>e.title===title));
  }
  const e=events.map(r=>r.id), fixture={item,docs,events};
  const packet=(event_ids,attachment_ids,lang,changes={},want=200)=>owner("POST",path+"/service-kit.zip",{purpose:"repair",description:"",request:"",fields:[],event_ids,attachment_ids,lang,expected_updated_at:item.updated_at,...changes},want,true);
  const check=async(response,event_ids,file_ids,lang,extra={})=>{
    const bytes=Buffer.from(await response.arrayBuffer());
    execFileSync("python",[fileURLToPath(new URL("./relationship_export_checks.py",import.meta.url)),
      JSON.stringify({fixture,event_ids,file_ids,lang,...extra})],{input:bytes});
  };
  for(const lang of ["en","zh-CN"]){
    for(const [es,fs] of [[[e[1],e[0]],[d[1],d[3],d[0]]],[[e[0]],[d[3]]],[[e[1]],[d[2]]],[[],[d[1],d[0]]],[[],[d[1]]],[[e[0]],[]]]){
      await check(await packet(es,fs,lang,{include_relationships:true}),es,fs,lang);
      await check(await packet(es,fs,lang),es,fs,lang,{enabled:false});
    }
    await check(await owner("GET",path+"/export.zip?lang="+lang,undefined,200,true),item.events.map(x=>x.id),item.attachments.map(x=>x.id),lang,{private:true});
  }
  await packet([e[0]],[d[0]],"en",{include_relationships:"true"},422);
  await other("GET",path+"/export.zip",undefined,404,true);
  const selection={purpose:"repair",description:"",request:"",fields:[],event_ids:[e[0]],attachment_ids:[d[0]],include_relationships:true,expected_updated_at:item.updated_at};
  await other("POST",path+"/service-kit.zip",selection,404,true);
  const share=(await owner("POST",path+"/passes",{fields:["brand"],expires_days:7},201)).pass.url.replace("/p/","/api/public/");
  assert.deepEqual((await other("GET",share)).item,{name:"Camera",brand:"Field"});
  const saved=(await other("POST",share+"/save")).item_id;
  const record=(await other("GET","/api/items/"+saved+"?include=relationships")).item;
  assert.deepEqual([record.events,record.attachments],[[],[]]);
  const oldStamp=item.updated_at;
  item=(await owner("PATCH",path+"/events/"+e[0],{attachment_ids:[]},200,false,match())).item;
  assert.notEqual(item.updated_at,oldStamp);
  await owner("POST",path+"/service-kit.zip",selection,409,true);
  await check(await packet([e[0]],[d[1],d[0]],"en",{include_relationships:true}),[e[0]],[d[1],d[0]],"en",{graph:{}});
  for(const eid of [e[1],e[2]])
    item=(await owner("PATCH",path+"/events/"+eid,{attachment_ids:[]},200,false,match())).item;
  fixture.item=item;
  await check(await owner("GET",path+"/export.zip?lang=en",undefined,200,true),item.events.map(x=>x.id),item.attachments.map(x=>x.id),"en",{private:true,graph:{}});
  console.log("Passed linked originals in bilingual private reports and reviewed service packets; each link resolves to selected bytes, legacy and public disclosures unchanged.");
}


/** Reuse the capacity fixture after its query measurements; no duplicate record/edge inserts. */
export async function verifyMaximumRelationshipExports(owner,db,bucket,iid){
  const start=performance.now(),path="/api/items/"+iid,seed=(await owner("GET",path)).item;
  assert.equal(seed.events.length,500);assert.equal(seed.attachments.length,12);
  const originals={},name="A".repeat(185)+"#&%.pdf";
  for(const [index,file] of seed.attachments.entries()){
    // A deterministic original for each of the already-seeded ready IDs. Give
    // all twelve the same long name and size but distinct bytes, with true SHA-256.
    const text="%PDF-1.4\n% Original "+String(index+1).padStart(2,"0")+"\n%%EOF\n",bytes=new TextEncoder().encode(text);
    originals[file.id]=text;
    const digest=Buffer.from(await crypto.subtle.digest("SHA-256",bytes)).toString("hex");
    await bucket.put("receipts/"+file.id+".bin",bytes);
    const change=await db.prepare("UPDATE item_attachments SET name=?,size=?,content_sha256=? WHERE item_id=? AND id=? AND state='ready'")
      .bind(name,bytes.length,digest,iid,file.id).run();
    assert.equal(change.meta.changes,1);
  }
  assert.equal(new Set(Object.values(originals)).size,12);
  const item=(await owner("GET",path)).item;
  assert.deepEqual(item.attachments.map(f=>f.id),seed.attachments.map(f=>f.id));
  assert.equal(new Set(item.attachments.map(f=>f.size)).size,1);
  assert(item.attachments.every(f=>f.name===name&&f.size===new TextEncoder().encode(originals[f.id]).length));
  const selection={purpose:"repair",description:"",request:"",fields:[],lang:"en",include_relationships:true,
    event_ids:item.events.map(e=>e.id),attachment_ids:item.attachments.map(f=>f.id).reverse(),expected_updated_at:item.updated_at};
  const measurements=[];
  for(const privateReport of [false,true]){
    const at=performance.now();
    const r=privateReport?await owner("GET",path+"/export.zip?lang=en",undefined,200,true):await owner("POST",path+"/service-kit.zip",selection,200,true);
    const bytes=Buffer.from(await r.arrayBuffer());
    execFileSync("python",[fileURLToPath(new URL("./relationship_export_checks.py",import.meta.url)),
      JSON.stringify({maximum:true,item,originals,private:privateReport})],{input:bytes});
    measurements.push({type:privateReport?"private":"service",bytes:bytes.length,ms:Math.round(performance.now()-at)});
  }
  console.log("Passed native maximum relationship exports: 500 records, 12 distinct original bytes, all 6000 references per ZIP, no duplicated originals. "+JSON.stringify(measurements)+" Total "+Math.round(performance.now()-start)+"ms.");
}
