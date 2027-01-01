import {t} from "./locale.js";
/** Bounded ZIP reader/writer for portable Foliorill archives; no path extraction. */
const utf=new TextEncoder(),decoder=new TextDecoder("utf-8",{fatal:true});
const MiB=1048576,MAX_ENTRIES=13001,MAX_TOTAL=2*MiB+1000*64*1024+5000*20*1024+128*MiB,MAX_ACTION_TOTAL=MAX_TOTAL+5000*1024;
const MAX_FILE=12*MiB;
const validPath=s=>s==="manifest.json"||/^records\/[a-f0-9]{32}\.json$/.test(s)||/^documents\/[a-f0-9]{32}\/(?:0[1-9]|1[0-2])\.bin$/.test(s);
const need=(ok,msg=t("backupZip.the-archive-zip-is-damaged-or-is-not-a-supported-foliorill-format"))=>{if(!ok)throw Error(msg)};
const table=Uint32Array.from({length:256},(_,n)=>{let c=n;for(let j=0;j<8;j++)c=(c&1)?0xedb88320^(c>>>1):c>>>1;return c>>>0});
export function crc32(bytes){let c=0xffffffff;for(const b of bytes)c=table[(c^b)&255]^(c>>>8);return(c^0xffffffff)>>>0;}
export async function sha256(bytes){
  need(globalThis.crypto?.subtle,t("backupZip.this-browser-requires-https-or-a-local-environment-to-verify-archive"));
  return [...new Uint8Array(await crypto.subtle.digest("SHA-256",bytes))].map(x=>x.toString(16).padStart(2,"0")).join("");
}
const header=n=>new DataView(new ArrayBuffer(n));
const u16=(v,j,n)=>v.setUint16(j,n,true),u32=(v,j,n)=>v.setUint32(j,n,true);
const asView=b=>new DataView(b.buffer,b.byteOffset,b.byteLength);
const limitFor=name=>name==="manifest.json"?2*MiB:MAX_FILE;
export class ArchiveWriter{
  constructor({actions=false}={}){this.maxTotal=actions?MAX_ACTION_TOTAL:MAX_TOTAL;this.parts=[];this.central=[];this.pos=0;this.centralSize=0;this.total=0;this.names=new Set();}
  add(name,data){
    need(validPath(name)&&!this.names.has(name)&&this.names.size<MAX_ENTRIES);
    const bytes=typeof data==="string"?utf.encode(data):data;
    need(bytes instanceof Uint8Array&&bytes.length<=limitFor(name));
    this.total+=bytes.length;need(this.total<=this.maxTotal,t("backupZip.the-archive-data-exceeds-the-available-capacity"));
    const n=utf.encode(name),crc=crc32(bytes),local=header(30),central=header(46),d=new Date();
    const time=(d.getHours()<<11)|(d.getMinutes()<<5)|(d.getSeconds()>>1),date=((Math.min(2107,Math.max(1980,d.getFullYear()))-1980)<<9)|((d.getMonth()+1)<<5)|d.getDate();
    u32(local,0,0x04034b50);u16(local,4,20);u16(local,6,0x800);u16(local,10,time);u16(local,12,date);u32(local,14,crc);u32(local,18,bytes.length);u32(local,22,bytes.length);u16(local,26,n.length);
    u32(central,0,0x02014b50);u16(central,4,20);u16(central,6,20);u16(central,8,0x800);u16(central,12,time);u16(central,14,date);u32(central,16,crc);u32(central,20,bytes.length);u32(central,24,bytes.length);u16(central,28,n.length);u32(central,42,this.pos);
    // A Blob keeps each immutable part separately instead of concatenating the entire archive.
    this.parts.push(new Blob([local.buffer,n,bytes]));this.central.push(central.buffer,n);this.pos+=30+n.length+bytes.length;this.centralSize+=46+n.length;this.names.add(name);
  }
  finish(){
    need(this.names.has("manifest.json"));
    const end=header(22);u32(end,0,0x06054b50);u16(end,8,this.names.size);u16(end,10,this.names.size);u32(end,12,this.centralSize);u32(end,16,this.pos);
    return new Blob([...this.parts,...this.central,end.buffer],{type:"application/zip"});
  }
}
async function blobBytes(blob,start=0,end=blob.size){
  need(Number.isInteger(start)&&Number.isInteger(end)&&start>=0&&end>=start&&end<=blob.size);
  return new Uint8Array(await blob.slice(start,end).arrayBuffer());
}
export class ArchiveReader {
  static async open(blob){
    need(blob instanceof Blob&&blob.size>=22&&blob.size<=MAX_ACTION_TOTAL+4*MiB,t("backupZip.the-archive-file-size-is-outside-the-supported-range"));
    const tail=asView(await blobBytes(blob,blob.size-22,blob.size)),r16=(j)=>tail.getUint16(j,true),r32=(j)=>tail.getUint32(j,true);
    need(r32(0)===0x06054b50&&r16(4)===0&&r16(6)===0&&r16(8)===r16(10)&&r16(20)===0);
    const count=r16(10),size=r32(12),offset=r32(16);
    need(count>0&&count<=MAX_ENTRIES&&size<=3*MiB&&offset+size===blob.size-22);
    const central=await blobBytes(blob,offset,offset+size),v=asView(central),entries=new Map();
    let pos=0,total=0;
    for(let j=0;j<count;j++){
      need(pos+46<=central.length&&v.getUint32(pos,true)===0x02014b50);
      const n=v.getUint16(pos+28,true),extra=v.getUint16(pos+30,true),comment=v.getUint16(pos+32,true);
      const flag=v.getUint16(pos+8,true),method=v.getUint16(pos+10,true),compressed=v.getUint32(pos+20,true),length=v.getUint32(pos+24,true);
      need(n>=1&&n<=80&&extra===0&&comment===0&&pos+46+n<=central.length&&v.getUint16(pos+34,true)===0);
      // Standard CLI exports use seekable ZIP32 records (store/deflate, no encryption).
      need((flag&~0x800)===0&&(method===0||method===8)&&!(method===0&&compressed!==length),t("backupZip.the-archive-zip-uses-an-unsupported-encryption-or-compression-format"));
      const kind=(v.getUint32(pos+38,true)>>>16)&0xf000;
      need(kind===0||kind===0x8000);
      const path=decoder.decode(central.subarray(pos+46,pos+46+n)),local=v.getUint32(pos+42,true);
      need(validPath(path)&&!entries.has(path)&&length<=limitFor(path)&&compressed<=limitFor(path)+65536);
      total+=length;need(total<=MAX_ACTION_TOTAL,t("backupZip.the-extracted-archive-size-exceeds-account-limits"));
      entries.set(path,{path,local,compressed,length,method,flag,crc:v.getUint32(pos+16,true)});
      pos+=46+n;
    }
    need(pos===size&&entries.has("manifest.json"));
    // Check a contiguous local header layout, including offsets and bounds. Reading a
    // manifest must never make a compressed member overlap other members.
    let next=0;
    for(const e of [...entries.values()].sort((a,b)=>a.local-b.local)){
      need(e.local===next&&e.local+30<=offset);
      const header=asView(await blobBytes(blob,e.local,e.local+30)),nameSize=header.getUint16(26,true),extra=header.getUint16(28,true);
      need(header.getUint32(0,true)===0x04034b50&&header.getUint16(6,true)===e.flag&&header.getUint16(8,true)===e.method&&
        header.getUint32(14,true)===e.crc&&header.getUint32(18,true)===e.compressed&&header.getUint32(22,true)===e.length&&extra===0&&nameSize===e.path.length);
      e.offset=e.local+30+nameSize;
      need(e.offset+e.compressed<=offset&&decoder.decode(await blobBytes(blob,e.local+30,e.offset))===e.path);
      next=e.offset+e.compressed;
    }
    need(next===offset);
    return new ArchiveReader(blob,entries,total);
  }
  constructor(blob,entries,total){this.blob=blob;this.entries=entries;this.total=total;}
  async read(name){
    const e=this.entries.get(name);need(e);
    let bytes;
    if(e.method===0)bytes=await blobBytes(this.blob,e.offset,e.offset+e.length);
    else{
      need(typeof DecompressionStream==="function",t("backupZip.this-browser-cannot-open-compressed-archives-use-a-current-browser-t"));
      let decompressor;try{decompressor=new DecompressionStream("deflate-raw");}catch{throw Error(t("backupZip.this-browser-does-not-support-the-archive-compression-format-update-"));}
      const reader=this.blob.slice(e.offset,e.offset+e.compressed).stream().pipeThrough(decompressor).getReader();
      // Preallocate only the declared single member size; cancel if expansion exceeds it.
      bytes=new Uint8Array(e.length);let used=0;
      try{
        for(;;){const {done,value}=await reader.read();if(done)break;
          need(value.length<=bytes.length-used,t("backupZip.the-extracted-archive-size-does-not-match-its-manifest"));bytes.set(value,used);used+=value.length;}
        need(used===bytes.length);
      }finally{await reader.cancel().catch(()=>{});reader.releaseLock();}
    }
    need(crc32(bytes)===e.crc,t("backupZip.archive-file-verification-failed"));
    return bytes;
  }
}
export const zipLimits={MAX_TOTAL,MAX_ACTION_TOTAL,MAX_FILE};
