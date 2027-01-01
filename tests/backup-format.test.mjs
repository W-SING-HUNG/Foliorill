import assert from "node:assert/strict";
import test from "node:test";
import {execFileSync} from "node:child_process";
import {ArchiveWriter,ArchiveReader,sha256} from "../web/backup-zip.js";
import {archiveFormat,inspectArchive,restoreAccount,exportAccount,supportsExactValues} from "../web/backup-core.js";

const enc=new TextEncoder(),id="a".repeat(32),recordPath="records/"+id+".json",docPath="documents/"+id+"/01.bin";
const payload=enc.encode("%PDF-1.4\n% real\n%%EOF\n");
const meta={name:"相机",category:"摄影",brand:"",model:"",merchant:"",notes:"私密",serial:"",purchased_on:null,return_until:null,warranty_until:null,currency:"CNY",price:"50.00",archived_at:"2026-12-27T00:00:00.000Z"};
async function archive({legacy=false,badDigest=false,extra=false,badJSON=false,corruptRecord=false}={}){
  const w=new ArchiveWriter(),item={...meta};if(legacy)delete item.archived_at;
  const record={id,item,events:[{date:"2026-01-01",kind:"检查",title:"镜头",notes:""}],attachments:[{entry:docPath,name:"凭证.pdf",mime:"application/pdf",size:payload.length,sha256:badDigest?"0".repeat(64):await sha256(payload)}]};
  let body=JSON.stringify(record);if(corruptRecord)body=body.replace('"name":"相机"','"name":"相机","name":"其他"');
  const manifest={format:legacy?"foliorill.personal/1":"foliorill.personal/2",created_at:"2026-12-27T00:00:00Z",items:[{id,entry:recordPath,size:enc.encode(body).length,sha256:await sha256(enc.encode(body))}],events:1,attachments:1,attachment_bytes:payload.length};
  let manifestText=JSON.stringify(manifest);if(badJSON)manifestText=manifestText.replace('"events":1','"events":1,"events":1');
  w.add(docPath,payload);w.add(recordPath,body);w.add("manifest.json",manifestText);if(extra)w.add("records/"+"b".repeat(32)+".json","{}");
  return w.finish();
}
test("full browser ZIP matches canonical CLI personal archive format, including old archives",async()=>{
  for(const legacy of [false,true]){
    const data=await archive({legacy}),checked=await inspectArchive(data);
    assert.equal(checked.summary.items,1);assert.equal(checked.summary.archived,legacy?0:1);
    assert.deepEqual(await checked.zip.read(docPath),payload);
    assert.equal(checked.records[0].item.archived_at,legacy?null:meta.archived_at);
  }
});
test("reject unknown paths, duplicate keys, wrong hashes, extra records and invalid ZIP geometry",async()=>{
  for(const args of [{badDigest:true},{extra:true},{badJSON:true},{corruptRecord:true}])await assert.rejects(()=>archive(args).then(inspectArchive));
  const data=await archive(),bytes=new Uint8Array(await data.arrayBuffer());bytes[40]^=0x01;
  await assert.rejects(()=>inspectArchive(new Blob([bytes])));
  await assert.rejects(()=>ArchiveReader.open(data.slice(0,data.size-10)));
  const w=new ArchiveWriter();assert.throws(()=>w.add("../private.txt",new Uint8Array([1])));
  w.add("manifest.json","{}");assert.throws(()=>w.add("manifest.json","{}"));
});
test("zip reader supports normal deflate and refuses decompression beyond declared length",async()=>{
  const data=execFileSync("python",["-c",`import sys,zipfile,io
b=io.BytesIO()
with zipfile.ZipFile(b,'w',compression=zipfile.ZIP_DEFLATED) as z:z.writestr('manifest.json','{}')
sys.stdout.buffer.write(b.getvalue())`]);
  const zip=await ArchiveReader.open(new Blob([data]));assert.equal(new TextDecoder().decode(await zip.read("manifest.json")),"{}");
  const bomb=Uint8Array.from(data),view=new DataView(bomb.buffer),e=bomb.length-22,central=view.getUint32(e+16,true);
  view.setUint32(22,1,true);view.setUint32(central+24,1,true);
  const malicious=await ArchiveReader.open(new Blob([bomb]));await assert.rejects(()=>malicious.read("manifest.json"));
});
test("restore requires empty target and rejects non matching checkpoint before any writes",async()=>{
  const checked=await inspectArchive(await archive()),calls=[];
  const api=async(method,path)=>{calls.push([method,path]);return {capabilities:{archive_status:true,restore_empty:true},items:[{id:"e".repeat(32),updated_at:"old"}]};};
  const store={read:()=>null,write(){throw Error("must not write")},clear(){throw Error("must not clear")}};
  await assert.rejects(()=>restoreAccount(api,checked,"account",store),/没有物品/);
  assert.deepEqual(calls,[["GET","/api/items"]]);
  const unsupported=async()=>({items:[]});
  await assert.rejects(()=>restoreAccount(unsupported,checked,"account",store),/无法保留归档状态/);
});

const v3="foliorill.personal/3";
async function linkedArchive(edit=()=>{},manifestEdit=()=>{}){
  const w=new ArchiveWriter();
  const records=[{id,item:meta,events:[
    {ref:"e0001",date:"2026-01-01",kind:"检查",title:"镜头",notes:"",attachment_refs:["d01","d02"]},
    {ref:"e0002",date:"2026-01-01",kind:"检查",title:"镜头",notes:"",attachment_refs:["d02"]},
    {ref:"e0003",date:"2026-01-01",kind:"检查",title:"镜头",notes:"",attachment_refs:["d01","d02"]},
  ],attachments:[]}];
  for(let i=1;i<=2;i++){
    const entry=`documents/${id}/${String(i).padStart(2,"0")}.bin`;
    records[0].attachments.push({ref:"d0"+i,name:"凭证.pdf",mime:"application/pdf",size:payload.length,sha256:await sha256(payload),entry});
    w.add(entry,payload);
  }
  edit(records[0]);const body=JSON.stringify(records[0]);
  const manifest={format:v3,created_at:"2026-12-27T00:00:00Z",items:[{id,entry:recordPath,size:enc.encode(body).length,sha256:await sha256(enc.encode(body))}],
    events:3,attachments:2,attachment_bytes:2*payload.length,links:5};
  manifestEdit(manifest);w.add(recordPath,body);w.add("manifest.json",JSON.stringify(manifest));return w.finish();
}
test("V3 preserves separate graph identities for indistinguishable records and originals",async()=>{
  const checked=await inspectArchive(await linkedArchive());
  assert.equal(checked.summary.format,v3);assert.equal(checked.summary.links,5);
  assert.deepEqual(checked.records[0].events.map(e=>[e.ref,e.attachment_refs]),[["e0001",["d01","d02"]],["e0002",["d02"]],["e0003",["d01","d02"]]]);
  const files=checked.records[0].attachments;assert.notEqual(files[0].ref,files[1].ref);assert.equal(files[0].sha256,files[1].sha256);
  assert.deepEqual(await checked.zip.read(files[0].entry),await checked.zip.read(files[1].entry));
});
test("V3 rejects malformed links, duplicate identities and inconsistent counts before restore",async()=>{
  for(const change of [
    r=>{r.events[1].ref="e0001";},
    r=>{r.attachments[1].ref="d01";},
    r=>{r.events[0].attachment_refs=["d01","d01"];},
    r=>{r.events[0].attachment_refs=["d01","d03"];},
    r=>{r.events[0].attachment_refs=["d01",{}];},
    r=>{delete r.events[0].attachment_refs;},
    r=>{r.events[0].attachment_refs="d01";},
    r=>{r.attachments[1].entry=r.attachments[0].entry;},
  ])await assert.rejects(()=>linkedArchive(change).then(inspectArchive));
  await assert.rejects(()=>linkedArchive(()=>{},m=>{m.links=4;}).then(inspectArchive));
  await assert.rejects(()=>linkedArchive(()=>{},m=>{m.format="foliorill.personal/2";}).then(inspectArchive));
});
test("V3 restoration requires both relationship and identity capability before writing progress",async()=>{
  const checked=await inspectArchive(await linkedArchive());
  for(const capabilities of [{archive_status:true,restore_empty:true},{archive_status:true,restore_empty:true,event_attachment_links:true},
    {archive_status:true,restore_empty:true,restore_identity_receipts:true}]){
    const calls=[],api=async(method,path)=>{calls.push([method,path]);return {items:[],capabilities};};
    const store={read(){throw Error("do not read progress before capability check");},write(){throw Error("do not write");}};
    await assert.rejects(()=>restoreAccount(api,checked,"account",store),/目标站点不支持/);
    assert.deepEqual(calls,[["GET","/api/items"]]);
  }
});

const v4="foliorill.personal/4",capsV3={archive_status:true,restore_empty:true,event_attachment_links:true,restore_identity_receipts:true},
  capsV4={...capsV3,item_actions:true,restore_action_identities:true};
const openAction={title:"复查镜头",due_on:"2027-01-12",status:"open",completed_on:null,cancelled_on:null,
  source_event_ref:"e0001",completion_event_ref:null};
async function actionArchive(edit=()=>{},manifestEdit=()=>{}){
  return linkedArchive(r=>{
    r.actions=[{...openAction,ref:"a0001"},{...openAction,ref:"a0002"},
      {...openAction,ref:"a0003",source_event_ref:"e0002"},
      {...openAction,ref:"a0004",status:"completed",completed_on:"2027-01-10",completion_event_ref:"e0001"},
      {...openAction,ref:"a0005",status:"cancelled",cancelled_on:"2027-01-11",source_event_ref:null}];
    edit(r);
  },m=>{m.format=v4;m.actions=5;manifestEdit(m);});
}
test("V4 retains separate actions, same-history roles, terminal dates and V3 document links",async()=>{
  const checked=await inspectArchive(await actionArchive());
  assert.equal(checked.summary.format,v4);
  assert.deepEqual([checked.summary.actions,checked.summary.open_actions,checked.summary.completed_actions,checked.summary.cancelled_actions,checked.summary.links],[5,3,1,1,5]);
  assert.deepEqual(checked.records[0].actions.map(a=>[a.ref,a.source_event_ref,a.completion_event_ref]),[
    ["a0001","e0001",null],["a0002","e0001",null],["a0003","e0002",null],["a0004","e0001","e0001"],["a0005",null,null]]);
  const a=checked.records[0].actions;assert.deepEqual({...a[0],ref:a[1].ref},a[1]);
  assert.deepEqual(await checked.zip.read(checked.records[0].attachments[0].entry),payload);
});
test("V4 validates every state, local reference, count and distinct slot before restore",async()=>{
  for(const bad of [
    r=>r.actions[1].ref="a0001",r=>r.actions[0].source_event_ref="e9999",
    r=>r.actions[0].source_event_ref={},r=>r.actions[0].completion_event_ref="e0001",
    r=>r.actions[3].completed_on=null,r=>r.actions[4].completion_event_ref="e0001",
    r=>r.actions[4].completed_on="2027-01-11",r=>r.actions[0].due_on="2027-02-30",
    r=>r.actions[0].title="  whitespace",r=>r.actions[0].title="🧭".repeat(161),
    r=>r.actions[0].title="\ufeff复查",r=>r.actions[0].title="\u0085复查",
    r=>r.actions[0].title="复\u0085查",r=>r.actions[0].title="复\u2028查",
    r=>r.actions[0].title="复\u2029查",r=>r.actions[0].title="\ud800",
    r=>r.actions[0].status="finished",r=>delete r.actions[0].cancelled_on,
    r=>delete r.actions,r=>r.actions[0].private_id="never allowed"
  ])await assert.rejects(()=>actionArchive(bad).then(inspectArchive));
  await assert.rejects(()=>actionArchive(()=>{},m=>m.actions=4).then(inspectArchive));
  await assert.rejects(()=>actionArchive(()=>{},m=>{m.format=v3;delete m.actions;}).then(inspectArchive));
});
test("V4 capability selection never silently drops actions; earlier exact formats stay supported",async()=>{
  assert.equal(archiveFormat({archive_status:true,restore_empty:true}),"foliorill.personal/2");
  assert.equal(archiveFormat(capsV3),v3);
  assert.equal(archiveFormat(capsV4),v4);
  for(const capabilities of [{...capsV3,item_actions:true},{...capsV3,restore_action_identities:true},
    {...capsV4,restore_action_identities:false},{...capsV4,event_attachment_links:false}]){
    assert.throws(()=>archiveFormat(capabilities));
  }
  const checked=await inspectArchive(await actionArchive());
  for(const capabilities of [capsV3,{...capsV3,item_actions:true},{...capsV4,restore_action_identities:false}]){
    const calls=[],api=async(method,path)=>{calls.push([method,path]);return {items:[],capabilities};};
    const store={read(){throw Error("do not read progress before capability check");},write(){throw Error("do not write");}};
    await assert.rejects(()=>restoreAccount(api,checked,"account",store),/目标站点不支持/);
    assert.deepEqual(calls,[["GET","/api/items"]]);
  }
});

test("V4 full account capacity preserves 5,000 actions and rejects one over either limit",async()=>{
  async function capacity(counts){
    const w=new ArchiveWriter({actions:true}),items=[];
    let events=0,actions=0;
    for(const [j,count] of counts.entries()){
      const id=(j+1).toString(16).padStart(32,"0"),entry=`records/${id}.json`;
      const record={id,item:meta,events:[{...{date:"2026-03-03",kind:"保养",title:"复查",notes:""},ref:"e0001",attachment_refs:[]}],attachments:[],
        actions:Array.from({length:count},(_,n)=>({...openAction,ref:"a"+String(n+1).padStart(4,"0"),title:"🧭".repeat(160)}))};
      const bytes=enc.encode(JSON.stringify(record));w.add(entry,bytes);
      items.push({id,entry,size:bytes.length,sha256:await sha256(bytes)});events++;actions+=count;
    }
    w.add("manifest.json",JSON.stringify({format:v4,created_at:"2027-01-01T00:00:00Z",items,events,attachments:0,attachment_bytes:0,links:0,actions}));
    return w.finish();
  }
  const counts=Array(10).fill(500),valid=await inspectArchive(await capacity(counts));
  assert.equal(valid.summary.actions,5000);assert.equal(valid.records.length,10);
  await assert.rejects(()=>capacity([501]).then(inspectArchive));
  await assert.rejects(()=>capacity([...counts,1]).then(inspectArchive));
});


// Real encoded image bodies, followed by previously accepted opaque suffix bytes.
// Every archive format uses the same historical-value and complete-envelope rule.
const historicalFormats=["foliorill.personal/1","foliorill.personal/2",v3,v4];
const imageFormats=[["JPEG","image/jpeg","jpg"],["PNG","image/png","png"],["WEBP","image/webp","webp"]];
const encodedImages={
  JPEG:"/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAAFAAQDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDhKKKK9k8M/9k=",
  PNG:"iVBORw0KGgoAAAANSUhEUgAAAAQAAAAFCAIAAADtz9qMAAAAFElEQVR4nGOUCC5ngAEmBiRAJAcAOMUA7DdfBfQAAAAASUVORK5CYII=",
  WEBP:"UklGRjYAAABXRUJQVlA4ICoAAACwAQCdASoEAAUAAUAmJaACdLoABGaAAP71J1/1XiDM9r//kGO3nt53YAA="
};
const realImage=format=>new Uint8Array(Buffer.from(encodedImages[format],"base64"));
const suffix=enc.encode("historical trailer\x00");
function withSuffix(bytes){
  const joined=new Uint8Array(bytes.length+suffix.length);
  joined.set(bytes);joined.set(suffix,bytes.length);return joined;
}
async function portableArchive(format,image,mime,filename,{legacyValues=true,edit=()=>{}}={}){
  const linked=format===v3||format===v4,actions=format===v4;
  const item={...meta,archived_at:null};
  if(format===historicalFormats[0])delete item.archived_at;
  if(legacyValues){item.name="\ufeff旧物品";item.notes="旧档案\u0085";item.brand="旧\u0085品牌";}
  const event={date:"2026-01-01",kind:legacyValues?"\u0085检查":"检查",
    title:legacyValues?"\ufeff旧标题":"普通历史",notes:legacyValues?"旧\u2028备注":"正常备注"};
  if(linked)Object.assign(event,{ref:"e0001",attachment_refs:["d01"]});
  const doc={entry:docPath,name:filename,mime,size:image.length,sha256:await sha256(image)};
  if(linked)doc.ref="d01";
  const record={id,item,events:[event],attachments:[doc],...(actions?{actions:[{...openAction,ref:"a0001",source_event_ref:"e0001"}]}:{})};
  edit(record);
  const body=enc.encode(JSON.stringify(record)),manifest={format,created_at:new Date().toISOString(),
    items:[{id,entry:recordPath,size:body.length,sha256:await sha256(body)}],events:1,attachments:1,attachment_bytes:image.length,
    ...(linked?{links:1}:{}),...(actions?{actions:1}:{})};
  const w=new ArchiveWriter({actions});w.add(docPath,image);w.add(recordPath,body);w.add("manifest.json",JSON.stringify(manifest));return w.finish();
}
test("all four archive versions accept only historically valid exact text and preserve complete image suffix bytes",async()=>{
  for(const [format,mime,ext] of imageFormats){
    const plain=realImage(format),image=withSuffix(plain);
    for(const version of historicalFormats){
      const checked=await inspectArchive(await portableArchive(version,image,mime,"旧凭证."+ext));
      assert.equal(checked.summary.requires_exact_legacy,true);
      assert.equal(checked.records[0].item.name,"\ufeff旧物品");
      assert.equal(checked.records[0].item.notes,"旧档案\u0085");
      assert.equal(checked.records[0].events[0].title,"\ufeff旧标题");
      assert.equal(checked.records[0].events[0].kind,"\u0085检查");
      assert.deepEqual(await checked.zip.read(docPath),image);
      assert.equal(supportsExactValues(checked.summary,{}),false);
      assert.equal(supportsExactValues(checked.summary,{archive_value_preservation:true}),true);
      const calls=[],api=async(method,path)=>{calls.push([method,path]);return {items:[],capabilities:{...capsV4}};};
      const store={read(){throw Error("must not read progress")},write(){throw Error("must not write progress")}};
      await assert.rejects(()=>restoreAccount(api,checked,"account",store),/原样恢复/);
      assert.ok(calls.length>=1&&calls.every(([method])=>method==="GET"));
      const clean=await inspectArchive(await portableArchive(version,plain,mime,"普通凭证."+ext,{legacyValues:false}));
      assert.equal(clean.summary.requires_exact_legacy,false);
      assert.equal(supportsExactValues(clean.summary,{}),true);
      await assert.rejects(()=>portableArchive(version,image,mime,"坏凭证."+ext,{edit:r=>{r.events[0].notes="\u0085invalid\ufeff";}}).then(inspectArchive));
      await assert.rejects(()=>portableArchive(version,image,mime,"坏凭证."+ext,{edit:r=>{r.events[0].title="bad\ud800";}}).then(inspectArchive));
      await assert.rejects(()=>portableArchive(version,plain.slice(0,20),mime,"坏凭证."+ext).then(inspectArchive),/坏凭证/);
    }
  }
});
test("export reopens its own exact archive, and a bad original never reports success",async()=>{
  const image=withSuffix(realImage("PNG")),stamp="2027-01-01T00:00:00.000Z";
  const item={...meta,name:"\ufeff旧相机",archived_at:null,id,updated_at:stamp,
    events:[{id:"e".repeat(32),kind:"\u0085检查",title:"旧记录",date:"2026-01-01",notes:"",attachment_ids:["f".repeat(32)]}],
    attachments:[{id:"f".repeat(32),name:"原件.png",mime:"image/png",size:image.length}],
    actions:[]};
  let bytes=image,progress=[];
  const api=async(method,path)=>{
    assert.equal(method,"GET");
    if(path.endsWith("/attachments/"+"f".repeat(32)))return bytes;
    if(path.startsWith("/api/items/"+id))return {item};
    return {items:[{id,updated_at:stamp,archived_at:null,event_count:1,attachment_count:1,action_count:0}],capabilities:capsV4};
  };
  const output=await exportAccount(api,(...args)=>progress.push(args));
  const checked=await inspectArchive(output.blob);
  assert.deepEqual(output.summary,checked.summary);
  assert.equal(checked.summary.requires_exact_legacy,true);
  assert.equal(checked.records[0].item.name,item.name);
  assert.deepEqual(await checked.zip.read(docPath),image);
  assert.ok(progress.length>=3);
  bytes=image.slice(0,20);item.attachments[0].size=bytes.length;
  await assert.rejects(()=>exportAccount(api),err=>err.message.includes("原件.png")&&err.message.includes("旧相机"));
});


test("a single historical parent or event value requires exact preservation independently",async()=>{
  const clean=realImage("PNG");
  const variants=[
    r=>{r.item.name="\ufeff";},
    r=>{r.item.name="\u0085";},
    r=>{r.events[0].title="\ufeff";},
    r=>{r.events[0].kind="\u0085";},
    r=>{r.events[0].title="A\u2028B";},
    r=>{r.events[0].kind="A\u2029B";},
    r=>{r.events[0].notes="A\u0085B";},
  ];
  for(const edit of variants){
    const archive=await portableArchive(v4,clean,"image/png","original.png",{legacyValues:false,edit});
    const checked=await inspectArchive(archive);assert.equal(checked.summary.requires_exact_legacy,true);
    const calls=[],api=async(method,path)=>{calls.push([method,path]);return {items:[],capabilities:capsV4};};
    await assert.rejects(()=>restoreAccount(api,checked,"account",{read(){throw Error("must not read")} }),/原样恢复/);
    assert.ok(calls.length>=1&&calls.every(([method])=>method==="GET"));
  }
});

test("safe historical filenames trigger exact recovery independently of text and image suffixes",async()=>{
  const image=realImage("PNG");
  for(const name of ["Repair-🫩.png","a\u0301.png","旧\u2028文件.png","旧\u2029文件.png","\u00a0.png"]){
    const checked=await inspectArchive(await portableArchive(v4,image,"image/png",name,{legacyValues:false}));
    assert.equal(checked.summary.requires_exact_legacy,true);
    assert.equal(checked.records[0].attachments[0].name,name);
    assert.deepEqual(await checked.zip.read(docPath),image);
    assert.equal(supportsExactValues(checked.summary,capsV4),false);
  }
  for(const name of ["unsafe/原件.png","evil\u200d.png","private\ue000.png","future\u0378.png","CON.png"]){
    await assert.rejects(()=>portableArchive(v4,image,"image/png",name,{legacyValues:false}).then(inspectArchive));
  }
});

test("historical normalization across Unicode versions retains both actual old representations",async()=>{
  const image=realImage("PNG");
  for(const value of ["A\u0897\u0323","Ạ\u0897"]){
    // Both older runtimes produced different but historically valid NFC
    // sequences for this input. The shared stable rule keeps each as stored.
    for(const [scope,edit] of [
      ["item",r=>r.item.model=value],
      ["event",r=>r.events[0].title=value],
      ["action",r=>r.actions[0].title=value],
    ]){
      const checked=await inspectArchive(await portableArchive(v4,image,"image/png","original.png",{legacyValues:false,edit}));
      assert.equal(checked.summary.requires_exact_legacy,true);
      const record=checked.records[0];
      assert.equal(scope==="item"?record.item.model:scope==="event"?record.events[0].title:record.actions[0].title,value);
      assert.equal(supportsExactValues(checked.summary,capsV4),false);
      assert.equal(supportsExactValues(checked.summary,{...capsV4,archive_value_preservation:true}),true);
    }
  }
});
