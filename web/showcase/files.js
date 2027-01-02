import {t, locale} from "../locale.js";
const utf8=new TextEncoder();
const table=Uint32Array.from({length:256},(_,n)=>{let c=n;for(let j=0;j<8;j++)c=(c&1)?(0xedb88320^(c>>>1)):(c>>>1);return c>>>0;});
function crc(bytes){let c=0xffffffff;for(const b of bytes)c=table[(c^b)&255]^(c>>>8);return (c^0xffffffff)>>>0;}
const header=(length)=>{const bytes=new Uint8Array(length);return [bytes,new DataView(bytes.buffer)];};
const w16=(view,offset,value)=>view.setUint16(offset,value,true);
const w32=(view,offset,value)=>view.setUint32(offset,value,true);
/** Uncompressed, UTF-8 ZIP for a small, fixed set of generated documents. */
export function makeZip(entries){
 const body=[],directory=[];let offset=0,cdSize=0;
 const d=new Date(),time=(d.getHours()<<11)|(d.getMinutes()<<5)|(d.getSeconds()>>1),date=((Math.min(2107,Math.max(1980,d.getFullYear()))-1980)<<9)|((d.getMonth()+1)<<5)|d.getDate();
 for(const [filename,source] of entries){
  const name=utf8.encode(filename),data=source instanceof Uint8Array?source:utf8.encode(source),checksum=crc(data),[local,lv]=header(30),[central,cv]=header(46);
  w32(lv,0,0x04034b50);w16(lv,4,20);w16(lv,6,0x800);w16(lv,10,time);w16(lv,12,date);w32(lv,14,checksum);w32(lv,18,data.length);w32(lv,22,data.length);w16(lv,26,name.length);
  w32(cv,0,0x02014b50);w16(cv,4,20);w16(cv,6,20);w16(cv,8,0x800);w16(cv,12,time);w16(cv,14,date);w32(cv,16,checksum);w32(cv,20,data.length);w32(cv,24,data.length);w16(cv,28,name.length);w32(cv,42,offset);
  body.push(local,name,data);directory.push(central,name);offset+=30+name.length+data.length;cdSize+=46+name.length;
 }
 const [end,ev]=header(22);w32(ev,0,0x06054b50);w16(ev,8,entries.length);w16(ev,10,entries.length);w32(ev,12,cdSize);w32(ev,16,offset);
 return new Blob([...body,...directory,end],{type:"application/zip"});
}
export function csvCell(value){let s=String(value??"");if(/^\s*[=+@-]/u.test(s)||/^[\t\r\n]/u.test(s))s="'"+s;return '"'+s.replaceAll('"','""')+'"';}
export function esc(s){return String(s??"").replace(/[&<>"']/gu,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));}
export function simpleDoc(title,body){return '<!doctype html><html lang="'+locale()+'"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex"><title>'+esc(title)+'</title><style>html{color-scheme:light}body{margin:auto;max-width:720px;padding:32px 18px;background:#f5f7ef;color:#253e2d;font:16px/1.65 system-ui,sans-serif}main{background:#fffefa;padding:24px;border:1px solid #c9d4bc;border-radius:9px}h1{line-height:1.2}dt{font-size:13px;color:#5a705c}dd{margin:0 0 8px}p,dd,h2,li,td{overflow-wrap:anywhere;white-space:pre-wrap}li{margin:8px 0}a{display:block;align-content:center;min-height:44px;color:#28543d;text-underline-offset:.2em}a:focus-visible{outline:2px solid currentColor;outline-offset:2px}@media screen and (pointer:coarse){a{min-height:48px}}footer{font-size:12px;margin-top:26px;color:#536953}@media print{body{background:white;padding:0}main{border:0}a{min-height:0}}</style><main><small>'+esc(t('public.doc.eyebrow'))+'</small><h1>'+esc(title)+'</h1>'+body+'<footer>'+esc(t('public.doc.footer'))+'</footer></main></html>';}
