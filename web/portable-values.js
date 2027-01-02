/** Portable private archive values and bounded original-file envelopes. */
import filenameRanges from "./portable-filename-ranges.json" with {type:"json"};
const pythonEdge=/^[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+|[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+$/gu;
const jsEdge=/^[\u0009-\u000d\u0020\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]+|[\u0009-\u000d\u0020\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]+$/gu;
const commonEdge=/^[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]+|[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]+$/gu;
export const canonicalText=value=>normalizePortable(value.replace(/\r\n?/g,"\n")).replace(commonEdge,"");
export function spreadsheetFormulaRisk(value){
 return /^[\t\r\n]/u.test(value)||/^[=+\-@]/u.test(value.replace(commonEdge,""));
}
export function historicalText(v,limit,multi=false,required=false){
 return typeof v==="string"&&[...v].length<=limit&&(!required||v.length>0)&&v===normalizePortable(v)&&
  (v===v.replace(pythonEdge,"")||v===v.replace(jsEdge,""))&&!/[\x00-\x08\x0b-\x1f\x7f\p{Cs}]/u.test(v)&&(multi||!/[\t\n]/.test(v));
}
export function canonicalTextValid(v,limit,multi=false,required=false){
 return typeof v==="string"&&[...v].length<=limit&&(!required||v.length>0)&&v===canonicalText(v)&&
  !/[\p{Cc}\p{Cs}]/u.test(v.replace(/[\t\n]/g,""))&&(multi||!/[\t\n\u2028\u2029]/u.test(v));
}
export function exactTextRequired(v,multi=false){return legacyUnknownAny.test(v)||!canonicalTextValid(v,[...v].length,multi);}
function inRanges(code,ranges){
 let lo=0,hi=ranges.length;
 while(lo<hi){const mid=(lo+hi)>>>1,[start,end]=ranges[mid];if(code<start)hi=mid;else if(code>end)lo=mid+1;else return true;}
 return false;
}
export const filenameCharacterAllowed=ch=>inRanges(ch.codePointAt(0),filenameRanges.allowed);
const newFilenameCharacter=ch=>inRanges(ch.codePointAt(0),filenameRanges.assigned_after_legacy);
// Compile fixed unassigned ranges into Unicode scalar-aware expressions.
// Fast paths keep common ASCII and previously assigned text in native NFC.
const unknownClass="["+filenameRanges.legacy_unassigned.map(([a,b])=>"\\u{"+a.toString(16)+"}"+(a!==b?"-\\u{"+b.toString(16)+"}":"")).join("")+"]";
const legacyUnknownAny=new RegExp(unknownClass,"u"),legacyUnknownAll=new RegExp(unknownClass,"gu");
export function normalizePortable(value){
 if(/^[\x00-\x7f]*$/u.test(value))return value;
 if(!legacyUnknownAny.test(value))return value.normalize("NFC");
 let result="",start=0;
 for(const m of value.matchAll(legacyUnknownAll)){result+=value.slice(start,m.index).normalize("NFC")+m[0];start=m.index+m[0].length;}
 return result+value.slice(start).normalize("NFC");
}
export const normalizeFilename=normalizePortable;
// The ordinary upload's display name is shared with the Worker. The original
// File remains untouched; exact archive recovery has its own name contract.
export function ordinaryFilename(original){
 const raw=String(original||"").replaceAll("\\","/").split("/").pop();
 const name=normalizeFilename([...raw].filter(filenameCharacterAllowed).join("")).replace(/[<>:"|?*]/g,"_").replace(/^[ .]+|[ .]+$/g,""),dot=name.lastIndexOf(".");
 const suffix=name.slice(dot+1).toLowerCase(),base=name.slice(0,dot);
 if(dot<=0||!base.replace(/^[ .]+|[ .]+$/g,"")||!["jpg","jpeg","png","webp","pdf"].includes(suffix))return null;
 const enc=new TextEncoder(),max=200-enc.encode("."+suffix).length;
 let used=0,short="";
 for(const ch of base){const len=enc.encode(ch).length;if(used+len>max)break;short+=ch;used+=len;}
 if(/^(con|prn|aux|nul|com[1-9]|lpt[1-9])$/i.test(short))short="_"+short;
 return short+"."+suffix;
}
// The HTML multipart algorithm escapes filename CR, LF and quote bytes.
// Both supported upload parsers pass these escapes through as literal text.
export function stagedFilename(original){
 return ordinaryFilename(String(original||"").replace(/[\r\n"]/g,ch=>({"\r":"%0D","\n":"%0A",'"':"%22"})[ch]));
}
export function historicalFilename(name){
 if(typeof name!=="string"||!name||name!==name.replace(/^[ .]+|[ .]+$/g,"")||new TextEncoder().encode(name).length>200||
  [...name].some(ch=>!filenameCharacterAllowed(ch)||/[<>:"/\\|?*]/.test(ch)))return false;
 const dot=name.lastIndexOf("."),base=name.slice(0,dot),suffix=name.slice(dot);
 return dot>0&&[".jpg",".jpeg",".png",".webp",".pdf"].includes(suffix)&&base.replace(/^[ .]+|[ .]+$/g,"").length>0&&
  !/^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])$/i.test(base);
}
export function exactFilenameRequired(name){
 const stem=name.slice(0,name.lastIndexOf("."));
 return name!==normalizePortable(name)||[...stem].some(ch=>newFilenameCharacter(ch)||/[\u2028\u2029]/u.test(ch))||!stem.replace(jsEdge,"");
}
const dimension=(w,h)=>w>0&&h>0&&w*h<=32000000;
const tag=(u,p)=>String.fromCharCode(u[p],u[p+1],u[p+2],u[p+3]);
const reader=u=>new DataView(u.buffer,u.byteOffset,u.byteLength);
// Eight standard CRC-32 tables let large PNG chunks use eight bytes per
// iteration. The tail uses the same byte-at-a-time recurrence.
const crcTables=Array.from({length:8},()=>new Uint32Array(256));
for(let i=0;i<256;i++){
 let n=i;for(let j=0;j<8;j++)n=(n>>>1)^(n&1?0xedb88320:0);crcTables[0][i]=n>>>0;
}
for(let j=1;j<8;j++)for(let i=0;i<256;i++){
 const n=crcTables[j-1][i];crcTables[j][i]=((n>>>8)^crcTables[0][n&255])>>>0;
}
function crc(u,d,start,end){
 const [t0,t1,t2,t3,t4,t5,t6,t7]=crcTables;let n=0xffffffff,i=start;
 for(;i+8<=end;i+=8){
  const word=(n^d.getUint32(i,true))>>>0;
  n=(t7[word&255]^t6[(word>>>8)&255]^t5[(word>>>16)&255]^t4[word>>>24]^t3[u[i+4]]^t2[u[i+5]]^t1[u[i+6]]^t0[u[i+7]])>>>0;
 }
 for(;i<end;i++)n=(n>>>8)^t0[(n^u[i])&255];
 return (n^0xffffffff)>>>0;
}
function pngEnd(u){
 const n=u.length,d=reader(u);
 if(n<45||u[0]!==137||tag(u,1)!=="PNG\r"||u[5]!==10||u[6]!==26||u[7]!==10)return null;
 let p=8,header=false,palette=false,idat=false,idatFinished=false,payload=0,colour,depth;
 const depths={0:[1,2,4,8,16],2:[8,16],3:[1,2,4,8],4:[8,16],6:[8,16]};
 while(p+12<=n){
  const count=d.getUint32(p),t=tag(u,p+4),body=p+8,end=body+count,next=end+4;
  if(next>n||! /^[A-Za-z]{4}$/.test(t)||(u[p+6]&32)||crc(u,d,p+4,end)!==d.getUint32(end))return null;
  if(!header){
   if(t!=="IHDR"||count!==13)return null;
   const w=d.getUint32(body),h=d.getUint32(body+4);depth=u[body+8];colour=u[body+9];
   if(!dimension(w,h)||!Object.hasOwn(depths,colour)||!depths[colour].includes(depth)||u[body+10]!==0||u[body+11]!==0||u[body+12]>1)return null;
   header=true;
  }else if(t==="IHDR")return null;
  else if(t==="PLTE"){
   if(palette||idat||colour===0||colour===4||!count||count%3||count>768||colour===3&&count/3>2**depth)return null;
   palette=true;
  }else if(t==="IDAT"){
   if(idatFinished||colour===3&&!palette)return null;
   idat=true;payload+=count;
  }else if(t==="IEND")return count===0&&idat&&payload>0?next:null;
  else{if(!(u[p+4]&32))return null;if(idat)idatFinished=true;}
  p=next;
 }
 return null;
}
const jpegSof=new Set([192,193,194,195,197,198,199,201,202,203,205,206,207]);
function jpegEnd(u){
 const n=u.length,d=reader(u);
 if(n<12||u[0]!==255||u[1]!==216)return null;
 let p=2,frame=false,scan=false,entropy=false;
 while(p<n){
  if(scan){const at=u.indexOf(255,p);if(at<0)return null;if(at>p)entropy=true;p=at;}
  if(u[p]!==255)return null;
  while(p<n&&u[p]===255)p++;
  if(p>=n)return null;
  const marker=u[p++];
  if(scan&&marker===0){entropy=true;continue;}
  if(scan&&marker>=208&&marker<=215)continue;
  if(scan){if(!entropy)return null;scan=false;}
  if(marker===217)return frame&&entropy?p:null;
  if(marker===0||marker===216||marker>=208&&marker<=215)return null;
  if(marker===1)continue;
  if(p+2>n)return null;
  const count=d.getUint16(p),end=p+count;
  if(count<2||end>n)return null;
  if(jpegSof.has(marker)){
   if(count<11)return null;
   const h=d.getUint16(p+3),w=d.getUint16(p+5),components=u[p+7];
   if(!dimension(w,h)||!components||count!==8+3*components)return null;
   frame=true;
  }
  if(marker===218){
   if(!frame||count<8||!u[p+2]||count!==6+2*u[p+2])return null;
   scan=true;entropy=false;
  }
  p=end;
 }
 return null;
}
const u24=(u,p)=>u[p]+(u[p+1]<<8)+(u[p+2]<<16);
function webpDimensions(u,d,t,p,size){
 let w,h;
 if(t==="VP8L"&&size>=5&&u[p]===47){const bits=d.getUint32(p+1,true);if(bits>>>29)return null;w=(bits&16383)+1;h=((bits>>>14)&16383)+1;}
 else if(t==="VP8 "&&size>=10&&!(u[p]&1)&&u[p+3]===157&&u[p+4]===1&&u[p+5]===42){w=d.getUint16(p+6,true)&16383;h=d.getUint16(p+8,true)&16383;}
 else return null;
 return dimension(w,h)?[w,h]:null;
}
function* riffChunks(u,d,p,end){
 while(p<end){
  if(p+8>end)throw Error();
  const t=tag(u,p),size=d.getUint32(p+4,true),body=p+8,after=body+size;
  if(after+(size&1)>end||size&1&&u[after]!==0)throw Error();
  yield [t,body,size];p=after+(size&1);
 }
}
const dimsEqual=(a,b)=>a&&b&&a[0]===b[0]&&a[1]===b[1];
function webpEnd(u){
 const n=u.length,d=reader(u);
 if(n<26||tag(u,0)!=="RIFF"||tag(u,8)!=="WEBP")return null;
 const end=d.getUint32(4,true)+8;
 if(end<26||end>n)return null;
 let canvas=null,extended=false,animated=false,animationHeader=false,images=0,index=0,alpha=false;
 try{
  for(const [t,p,size] of riffChunks(u,d,12,end)){
   index++;
   if(t==="VP8X"){
    if(index!==1||size!==10||(u[p]&0xc1)||u[p+1]||u[p+2]||u[p+3])return null;
    canvas=[u24(u,p+4)+1,u24(u,p+7)+1];if(!dimension(...canvas))return null;
    extended=true;animated=Boolean(u[p]&2);
   }else if(t==="VP8 "||t==="VP8L"){
    const dims=webpDimensions(u,d,t,p,size);
    if(animated||images||!dims||canvas&&!dimsEqual(dims,canvas)||!extended&&index!==1||alpha&&t!=="VP8 ")return null;
    images++;
   }else if(t==="ALPH"){
    if(!extended||animated||images||alpha||size===0)return null;alpha=true;
   }else if(t==="ANIM"){
    if(!extended||!animated||animationHeader||images||size!==6)return null;animationHeader=true;
   }else if(t==="ANMF"){
    if(!animationHeader||size<16)return null;
    const x=2*u24(u,p),y=2*u24(u,p+3),dims=[u24(u,p+6)+1,u24(u,p+9)+1];
    if(!dimension(...dims)||x+dims[0]>canvas[0]||y+dims[1]>canvas[1]||(u[p+15]&0xfc))return null;
    let frameImage=false,frameAlpha=false;
    for(const [ft,fp,fs] of riffChunks(u,d,p+16,p+size)){
     if(ft==="ALPH"){if(frameAlpha||frameImage||fs===0)return null;frameAlpha=true;}
     else if(ft==="VP8 "||ft==="VP8L"){if(frameImage||frameAlpha&&ft!=="VP8 "||!dimsEqual(webpDimensions(u,d,ft,fp,fs),dims))return null;frameImage=true;}
    }
    if(!frameImage)return null;images++;
   }else if(!extended&&index===1)return null;
  }
 }catch{return null;}
 return images&&(!animated||animationHeader)?end:null;
}
/** Bound and validate a complete image envelope without decoding its pixels.
 * Any historical suffix is opaque: callers retain and hash every original byte. */
export function originalEnvelope(bytes,mime){
 if(!(bytes instanceof Uint8Array)||!bytes.length||bytes.length>12*1024*1024)return null;
 if(mime==="application/pdf"){
  const d=new TextDecoder("latin1");return /^%PDF-[12]\.\d\b/.test(d.decode(bytes.subarray(0,24)))&&d.decode(bytes.subarray(Math.max(0,bytes.length-2048))).includes("%%EOF")?bytes.length:null;
 }
 if(mime==="image/png")return pngEnd(bytes);
 if(mime==="image/jpeg")return jpegEnd(bytes);
 if(mime==="image/webp")return webpEnd(bytes);
 return null;
}
