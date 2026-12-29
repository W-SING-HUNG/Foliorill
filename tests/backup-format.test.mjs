import assert from "node:assert/strict";
import test from "node:test";
import {execFileSync} from "node:child_process";
import {ArchiveWriter,ArchiveReader,sha256} from "../web/backup-zip.js";
import {inspectArchive,restoreAccount} from "../web/backup-core.js";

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
