// Streaming, UTF-8 uncompressed ZIP. No archive-sized allocation; entries are private owner downloads.
const enc = new TextEncoder();
const crcTable=Uint32Array.from({length:256},(_,i)=>{let n=i;for(let k=0;k<8;k++)n=n&1?(n>>>1)^0xedb88320:n>>>1;return n>>>0;});
function header(len,fields){const data=new Uint8Array(len),view=new DataView(data.buffer);for(const [off,size,num] of fields){if(size===2)view.setUint16(off,num,true);else view.setUint32(off,num,true)}return data;}
async function* zipParts(files) {
  const entries=[];let pos=0;
  const d=new Date(), year=Math.max(1980,Math.min(2107,d.getUTCFullYear()));
  const ftime=(d.getUTCHours()<<11)|(d.getUTCMinutes()<<5)|(d.getUTCSeconds()>>1),fdate=((year-1980)<<9)|((d.getUTCMonth()+1)<<5)|d.getUTCDate();
  for (const f of files) {
    const n=enc.encode(f.name),start=pos,flags=0x0808;
    const head=header(30,[[0,4,0x04034b50],[4,2,20],[6,2,flags],[10,2,ftime],[12,2,fdate],[26,2,n.length]]);
    yield head;yield n;pos+=head.length+n.length;
    const src=await f.read();let crc=0xffffffff,len=0;
    const stream=typeof src==="string"?new Blob([src]).stream():src;
    const reader=stream.getReader();
    try {for(;;){const {value,done}=await reader.read();if(done)break;for(const b of value)crc=(crc>>>8)^crcTable[(crc^b)&255];len+=value.length;pos+=value.length;yield value;}}
    finally{await reader.cancel().catch(()=>{});reader.releaseLock();}
    if(f.expectedSize!==undefined&&len!==f.expectedSize)throw Error("Incomplete document");
    crc=(crc^0xffffffff)>>>0;
    const desc=header(16,[[0,4,0x08074b50],[4,4,crc],[8,4,len],[12,4,len]]);
    yield desc;pos+=16;entries.push({n,start,len,crc,flags});
  }
  const central=pos;
  for(const {n,start,len,crc,flags} of entries){
    const h=header(46,[[0,4,0x02014b50],[4,2,20],[6,2,20],[8,2,flags],[12,2,ftime],[14,2,fdate],[16,4,crc],[20,4,len],[24,4,len],[28,2,n.length],[42,4,start]]);
    yield h;yield n;pos+=46+n.length;
  }
  yield header(22,[[0,4,0x06054b50],[8,2,entries.length],[10,2,entries.length],[12,4,pos-central],[16,4,central]]);
}
export function zipStream(files){
  const parts=zipParts(files);
  return new ReadableStream({
    async pull(c){try{const {value,done}=await parts.next();if(done)c.close();else c.enqueue(value);}catch(e){c.error(e)}},
    async cancel(){await parts.return();}
  });
}
