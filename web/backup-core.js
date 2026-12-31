/** Complete account archive, checked migration and resumable recovery. */
import {ArchiveReader,ArchiveWriter,sha256} from "./backup-zip.js";

const VERSION="foliorill.personal/2",LEGACY="foliorill.personal/1";
const MiB=1048576,MAX_ITEMS=1000,MAX_EVENTS=500,MAX_ACCOUNT_EVENTS=5000,MAX_DOCS=12,MAX_FILE=12*MiB,MAX_BYTES=128*MiB;
const TEXT={name:160,category:48,brand:120,model:160,merchant:200,notes:8000,serial:180};
const DATES=["purchased_on","return_until","warranty_until"];
const META=[...Object.keys(TEXT),...DATES,"currency","price"];
const EVENT=["date","kind","title","notes"];
const CURRENCIES=new Set(('AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND\nBOB BOV BRL BSD BTN BWP BYN BZD CAD CDF CHE CHF CHW CLF CLP CNY COP COU CRC CUP CVE CZK DJF\nDKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS\nINR IQD IRR ISK JMD JOD JPY KES KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD\nMDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MXV MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK\nPHP PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL\nTHB TJS TMT TND TOP TRY TTD TWD TZS UAH UGX USD USN UYI UYU UYW UZS VED VES VND VUV WST XAF\nXCD XCG XDR XOF XPF YER ZAR ZMW ZWG').split(/\s+/));
const MIME={".jpg":"image/jpeg",".jpeg":"image/jpeg",".png":"image/png",".webp":"image/webp",".pdf":"application/pdf"};
const enc=new TextEncoder(),dec=new TextDecoder("utf-8",{fatal:true});
const ID=x=>typeof x==="string"&&/^[a-f0-9]{32}$/.test(x);
const HASH=x=>typeof x==="string"&&/^[a-f0-9]{64}$/.test(x);
const obj=x=>x!==null&&typeof x==="object"&&!Array.isArray(x);
const keys=(o,ks)=>obj(o)&&Object.keys(o).length===ks.length&&ks.every(k=>Object.hasOwn(o,k));
const need=(value,message="个人归档资料格式不正确。")=>{if(!value)throw Error(message);};
const project=(o,names)=>Object.fromEntries(names.map(k=>[k,o[k]]));
function sorted(o){
  if(Array.isArray(o))return o.map(sorted);
  if(obj(o))return Object.fromEntries(Object.keys(o).sort().map(k=>[k,sorted(o[k])]));
  return o;
}
const encode=x=>enc.encode(JSON.stringify(sorted(x)));
const keyOf=x=>JSON.stringify(sorted(x));
const pause=()=>new Promise(resolve=>setTimeout(resolve,0));

// Validate duplicate JSON keys and nesting before parsing the data.
function parse(bytes){
  const s=dec.decode(bytes);let i=0;
  const ws=()=>{while(i<s.length&&/[\t\r\n ]/.test(s[i]))i++;};
  function string(){
    need(s[i++]==='"');const begin=i-1;
    while(i<s.length){const c=s[i++];if(c==='"')return JSON.parse(s.slice(begin,i));if(c==="\\"){need(i<s.length);i++;}else need(c.charCodeAt(0)>=32);}
    need(false);
  }
  function walk(depth){
    need(depth<=24);ws();const c=s[i];
    if(c==="{"){
      i++;ws();if(s[i]==="}"){i++;return;}
      const seen=new Set();
      for(;;){ws();const k=string();need(!seen.has(k),"归档 JSON 含有重复字段。");seen.add(k);ws();need(s[i++]===":");walk(depth+1);ws();const next=s[i++];if(next==="}")return;need(next===",");}
    }
    if(c==="["){
      i++;ws();if(s[i]==="]"){i++;return;}
      for(;;){walk(depth+1);ws();const next=s[i++];if(next==="]")return;need(next===",");}
    }
    if(c==='"'){string();return;}
    const num=/(?:true|false|null|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?)/y;num.lastIndex=i;
    need(num.test(s));i=num.lastIndex;
  }
  try{walk(0);ws();need(i===s.length);return JSON.parse(s);}
  catch(e){throw Error(e?.message?.includes("重复字段")?e.message:"归档 JSON 格式不正确。");}
}
function dateValid(v,optional=true){
  if(v===null)return optional;
  if(typeof v!=="string"||!/^\d{4}-\d{2}-\d{2}$/.test(v))return false;
  const d=new Date(v+"T00:00:00.000Z");
  return Number.isFinite(d.getTime())&&d.getUTCFullYear()>=1900&&d.getUTCFullYear()<=9998&&d.toISOString().slice(0,10)===v;
}
function archiveDate(v){if(v===null)return true;
  if(typeof v!=="string"||!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/.test(v))return false;
  const d=new Date(v);return Number.isFinite(d.getTime())&&d.getUTCFullYear()>=1900&&d.getUTCFullYear()<=9998&&d.toISOString()===v;}
function boundedText(v,n,multi=false,required=false){
  return typeof v==="string"&&[...v].length<=n&&(!required||v.trim().length>0)&&v===v.normalize("NFC").trim()&&
    !/[\x00-\x08\x0b-\x1f\x7f\p{Cs}]/u.test(v)&&(multi||!/[\n\t]/.test(v));
}
function validateMeta(m,format=VERSION){
  need(keys(m,format===LEGACY?META:[...META,"archived_at"]),"物品字段与归档版本不符。");
  if(format!==LEGACY)need(archiveDate(m.archived_at),"归档时间无效。");
  for(const [k,n] of Object.entries(TEXT))need(boundedText(m[k],n,k==="notes",k==="name"),"物品文字长度或格式无效。");
  need(DATES.every(k=>dateValid(m[k]))&&(!m.purchased_on||[m.return_until,m.warranty_until].every(x=>x===null||x>=m.purchased_on)),"物品日期无效。");
  need(typeof m.currency==="string"&&CURRENCIES.has(m.currency),"物品币种无效。");
  need(m.price===null||typeof m.price==="string"&&/^(?:0|[1-9]\d{0,11})(?:\.\d{1,4})?$/.test(m.price),"物品金额无效。");
}
function validateEvent(e){need(keys(e,EVENT)&&dateValid(e.date,false)&&boundedText(e.kind,40,false,true)&&boundedText(e.title,160,false,true)&&boundedText(e.notes,4000,true),"相关记录格式无效。");}
function validateDoc(d,n,id){
  need(keys(d,["name","mime","size","sha256","entry"]),"凭证清单格式无效。");
  const name=d.name;
  need(typeof name==="string"&&enc.encode(name).length>=1&&enc.encode(name).length<=200&&name===name.normalize("NFC").replace(/^[ .]+|[ .]+$/g,"")&&!/[<>:"/\\|?*\p{C}]/u.test(name),"凭证名称无效。");
  const dot=name.lastIndexOf("."),ext=name.slice(dot),stem=name.slice(0,dot);
  need(dot>0&&Object.hasOwn(MIME,ext)&&MIME[ext]===d.mime&&!/^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])$/i.test(stem),"凭证格式无效。");
  need(Number.isInteger(d.size)&&d.size>0&&d.size<=MAX_FILE&&HASH(d.sha256)&&d.entry===`documents/${id}/${String(n).padStart(2,"0")}.bin`,"凭证大小或校验信息无效。");
}
function validateOriginalBytes(bytes,mime){
  const u=bytes,d=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength),n=u.length;
  const text=(o,l)=>new TextDecoder("latin1").decode(u.subarray(o,o+l));
  const dimension=(w,h)=>Number.isInteger(w)&&Number.isInteger(h)&&w>0&&h>0&&w*h<=32000000;
  let ok=false;
  if(mime==="application/pdf")ok=/^%PDF-[12]\.\d\b/.test(text(0,24))&&text(Math.max(0,n-2048),2048).includes("%%EOF");
  else if(mime==="image/png"){
    if(n>=45&&u[0]===137&&text(1,3)==="PNG"&&u[4]===13&&u[5]===10&&u[6]===26&&u[7]===10&&d.getUint32(8)===13&&text(12,4)==="IHDR"&&dimension(d.getUint32(16),d.getUint32(20))){
      let found=false,o=8;
      while(o+12<=n){const l=d.getUint32(o),t=text(o+4,4);if(l>n-o-12)break;if(t==="IDAT"&&l)found=true;
        o+=l+12;if(t==="IEND"){ok=found&&l===0&&o===n;break;}}
    }
  }else if(mime==="image/webp"){
    if(n>=26&&text(0,4)==="RIFF"&&text(8,4)==="WEBP"&&d.getUint32(4,true)+8===n){
      const t=text(12,4),x=20,l=d.getUint32(16,true);
      if(l<=n-x){
        if(t==="VP8X"&&l>=10){const v24=o=>u[o]+(u[o+1]<<8)+(u[o+2]<<16);ok=dimension(v24(x+4)+1,v24(x+7)+1);}
        if(t==="VP8L"&&l>=5&&u[x]===47){const v=d.getUint32(x+1,true);ok=dimension((v&16383)+1,((v>>>14)&16383)+1);}
        if(t==="VP8 "&&l>=10&&u[x+3]===157&&u[x+4]===1&&u[x+5]===42)ok=dimension(d.getUint16(x+6,true)&16383,d.getUint16(x+8,true)&16383);
      }
    }
  }else if(mime==="image/jpeg"&&n>10&&u[0]===255&&u[1]===216&&u[n-2]===255&&u[n-1]===217){
    let o=2;while(o+4<=n){if(u[o++]!==255)break;while(u[o]===255)o++;const marker=u[o++];if(marker===217||marker===218||o+2>n)break;
      const len=d.getUint16(o);if(len<2||o+len>n)break;
      if([192,193,194,195,197,198,199,201,202,203,205,206,207].includes(marker)&&len>=8){ok=dimension(d.getUint16(o+5),d.getUint16(o+3));break;}o+=len;
    }
  }
  need(ok,"归档中的原件内容与文件格式不符。");
}

function recordCheck(r,id,format){
  need(keys(r,["id","item","events","attachments"])&&r.id===id&&ID(id),"物品记录格式无效。");
  validateMeta(r.item,format);
  need(Array.isArray(r.events)&&r.events.length<=MAX_EVENTS&&Array.isArray(r.attachments)&&r.attachments.length<=MAX_DOCS,"记录或凭证数量超出范围。");
  r.events.forEach(validateEvent);r.attachments.forEach((d,i)=>validateDoc(d,i+1,id));return r;
}
function stamp(list){return keyOf(Object.fromEntries(list.map(x=>[x.id,[x.updated_at,x.attachment_count,x.event_count,x.archived_at??null]])));}
async function list(api){
  const result=await api("GET","/api/items");
  need(Array.isArray(result.items)&&result.items.length<=MAX_ITEMS&&result.items.every(x=>obj(x)&&ID(x.id)&&typeof x.updated_at==="string")&&
    new Set(result.items.map(x=>x.id)).size===result.items.length,"物品清单无法完整读取。");
  return result;
}
function counts(){return {items:0,archived:0,events:0,attachments:0,attachment_bytes:0};}
function addCounts(s,r){
  s.items++;s.archived+=r.item.archived_at!=null?1:0;s.events+=r.events.length;s.attachments+=r.attachments.length;
  for(const d of r.attachments)s.attachment_bytes+=d.size;
  need(s.items<=MAX_ITEMS&&s.events<=MAX_ACCOUNT_EVENTS&&s.attachment_bytes<=MAX_BYTES,"资料总量超出账户容量。");
}
async function detail(api,id){
  const o=(await api("GET","/api/items/"+id)).item;
  need(obj(o)&&o.id===id&&Array.isArray(o.events)&&Array.isArray(o.attachments)&&o.events.length<=MAX_EVENTS&&o.attachments.length<=MAX_DOCS,"无法完整读取物品档案。");return o;
}
function metadata(item){
  const m={...project(item,META),archived_at:item.archived_at??null};validateMeta(m);if(m.archived_at===null)delete m.archived_at;return m;
}
async function original(api,id,file){
  need(ID(file.id)&&Number.isInteger(file.size)&&file.size>0&&file.size<=MAX_FILE);
  const bytes=await api("GET","/api/items/"+id+"/attachments/"+file.id,undefined,{binary:true,limit:MAX_FILE});
  need(bytes.length===file.size,"原件长度与记录不符，未生成归档。");return bytes;
}
export async function exportAccount(api,onProgress=()=>{}){
  const before=(await list(api)).items,s=counts(),writer=new ArchiveWriter(),items=[];
  for(const row of before){
    const item=await detail(api,row.id);
    need(item.updated_at===row.updated_at&&item.archived_at===row.archived_at,"导出时档案发生变化，请暂停编辑后重试。");
    const record={id:item.id,item:{...project(item,META),archived_at:item.archived_at??null},events:item.events.map(e=>project(e,EVENT)),attachments:[]};
    for(const [j,file] of item.attachments.entries()){
      const bytes=await original(api,item.id,file),info={name:file.name,mime:file.mime,size:bytes.length,sha256:await sha256(bytes),entry:`documents/${item.id}/${String(j+1).padStart(2,"0")}.bin`};
      validateDoc(info,j+1,item.id);record.attachments.push(info);writer.add(info.entry,bytes);
      onProgress(s.items,before.length,"读取凭证原件");
    }
    recordCheck(record,item.id,VERSION);addCounts(s,record);
    const bytes=encode(record),entry="records/"+item.id+".json";need(bytes.length<=MAX_FILE,"单件物品记录过大。");
    writer.add(entry,bytes);items.push({id:item.id,entry,size:bytes.length,sha256:await sha256(bytes)});
    onProgress(s.items,before.length,"整理物品档案");await pause();
  }
  need(stamp((await list(api)).items)===stamp(before),"导出时物品清单发生变化，请暂停编辑后重试。");
  const manifest={format:VERSION,created_at:new Date().toISOString(),items,events:s.events,attachments:s.attachments,attachment_bytes:s.attachment_bytes};
  writer.add("manifest.json",encode(manifest));
  return {blob:writer.finish(),summary:s};
}

export async function inspectArchive(blob,onProgress=()=>{}){
  const zip=await ArchiveReader.open(blob),source=await zip.read("manifest.json"),m=parse(source);
  need(keys(m,["format","created_at","items","events","attachments","attachment_bytes"])&&[VERSION,LEGACY].includes(m.format)&&typeof m.created_at==="string"&&m.created_at.length<=80&&Array.isArray(m.items)&&m.items.length<=MAX_ITEMS,"请选择物续笺个人归档 ZIP（不是单件资料包）。");
  const names=new Set(["manifest.json"]),ids=new Set(),s=counts(),records=[];
  for(const entry of m.items){
    need(keys(entry,["id","entry","size","sha256"])&&ID(entry.id)&&!ids.has(entry.id)&&entry.entry==="records/"+entry.id+".json"&&Number.isInteger(entry.size)&&entry.size>0&&entry.size<=MAX_FILE&&HASH(entry.sha256),"清单中的资料索引无效。");
    ids.add(entry.id);names.add(entry.entry);
    const bytes=await zip.read(entry.entry);need(bytes.length===entry.size&&await sha256(bytes)===entry.sha256,"物品记录校验失败。");
    const r=recordCheck(parse(bytes),entry.id,m.format);
    addCounts(s,r);
    for(const doc of r.attachments){
      need(!names.has(doc.entry));names.add(doc.entry);
      const data=await zip.read(doc.entry);
      need(data.length===doc.size&&await sha256(data)===doc.sha256,"原件内容校验失败。");
      validateOriginalBytes(data,doc.mime);
    }
    if(m.format===LEGACY)r.item.archived_at=null;
    records.push(r);onProgress(s.items,m.items.length,"校验记录和原件");await pause();
  }
  need(names.size===zip.entries.size&&[...zip.entries.keys()].every(k=>names.has(k)),"归档含有未列出的文件。");
  for(const k of ["events","attachments","attachment_bytes"])need(Number.isInteger(m[k])&&m[k]===s[k],"归档统计与实际内容不匹配。");
  return {zip,records,summary:{...s,created_at:m.created_at,fingerprint:await sha256(source)}};
}

const idSet=rows=>new Set(rows.map(x=>x.id));
const setEqual=(a,b)=>a.size===b.size&&[...a].every(v=>b.has(v));
const multi=rows=>{const m=new Map();for(const x of rows)m.set(x,(m.get(x)||0)+1);return m;};
const subset=(a,b)=>[...a].every(([k,v])=>v<=(b.get(k)||0));
const sameMulti=(a,b)=>subset(a,b)&&subset(b,a);
const eventKey=e=>keyOf(project(e,EVENT));
const docKey=d=>keyOf([d.name,d.mime,d.size,d.sha256]);
async function contents(api,id){
  const item=await detail(api,id),docs=[];
  for(const f of item.attachments)docs.push(docKey({...f,sha256:await sha256(await original(api,id,f))}));
  return {meta:metadata(item),events:multi(item.events.map(eventKey)),docs:multi(docs),
    revision:{id:item.id,updated_at:item.updated_at,event_count:item.events.length,attachment_count:item.attachments.length,archived_at:item.archived_at??null}};
}
function batches(records){
  const out=[];let group=[],size=128;
  for(const r of records){
    const meta=metadata(r.item),n=encode(meta).length+1;
    if(group.length&&(group.length>=100||size+n>125*1024)){out.push(group);group=[];size=128;}
    group.push({record:r,meta});size+=n;
  }
  if(group.length)out.push(group);return out;
}
async function batchId(fingerprint,restoreId,i){return (await sha256(enc.encode(`foliorill.browser-restore/1\n${fingerprint}\n${restoreId}\n${i}`))).slice(0,32);}
async function recoveryEntryKey(restoreId,id,kind,position){
  // Include the archive position so two identical source entries remain distinct.
  return (await sha256(enc.encode(`foliorill.recovery-entry/1\n${restoreId}\n${id}\n${kind}\n${position}`))).slice(0,32);
}
function stateCheck(state,groups,summary,owner){
  need(keys(state,["format","owner","fingerprint","restore_id","batches"])&&state.format==="foliorill.browser-restore/1"&&state.owner===owner&&
    state.fingerprint===summary.fingerprint&&ID(state.restore_id)&&Array.isArray(state.batches)&&state.batches.length<=groups.length,
    "此账户已有其他恢复任务。请选择上次的同一份归档继续。");
  const known=new Set();
  for(const [i,b] of state.batches.entries()){
    if(keys(b,["pending"])&&b.pending===true){need(i===state.batches.length-1);continue;}
    need(keys(b,["ids"])&&Array.isArray(b.ids)&&b.ids.length===groups[i].length&&b.ids.every(ID),"恢复进度记录不完整。");
    for(const id of b.ids){need(!known.has(id),"恢复进度出现重复物品。");known.add(id);}
  }
  return known;
}
function wanted(r){return {events:multi(r.events.map(eventKey)),docs:multi(r.attachments.map(docKey))};}
function checkContents(actual,group,complete=false){
  const w=wanted(group.record);
  need(keyOf(actual.meta)===keyOf(group.meta)&&subset(actual.events,w.events)&&subset(actual.docs,w.docs),"目标含有修改过或额外的资料，已停止，不会覆盖已有档案。");
  if(complete)need(sameMulti(actual.events,w.events)&&sameMulti(actual.docs,w.docs),"此次恢复还有资料未完成，请重新选择同一份归档继续。");
}
export function checkpoint(owner,storage=localStorage){
  const key="foliorill.backup.restore."+owner;
  return {
    read(){const raw=storage.getItem(key);if(!raw)return null;try{return JSON.parse(raw)}catch{throw Error("恢复进度无法读取。请勿清理已恢复的资料，使用其他空账户可重新导入。");}},
    write(s){storage.setItem(key,JSON.stringify(s));},
    clear(){storage.removeItem(key);}
  };
}
export async function restoreAccount(api,archive,owner,store,onProgress=()=>{}){
  const {zip,records,summary}=archive;
  need(records.length>0,"这份归档没有需要恢复的物品。");
  const groups=batches(records),first=await list(api);
  need(first.capabilities?.archive_status===true||summary.archived===0,"目标站点的版本无法保留归档状态，请先升级。");
  need(first.capabilities?.restore_empty===true,"目标站点需先更新到支持完整浏览器恢复的版本。");
  let state=store.read();
  if(state===null){
    need(first.items.length===0,"请登录一个没有物品的账户进行完整恢复。");
    state={format:"foliorill.browser-restore/1",owner,fingerprint:summary.fingerprint,restore_id:crypto.randomUUID().replaceAll("-",""),batches:[]};
  }
  const known=stateCheck(state,groups,summary,owner),actual=idSet(first.items);
  const extras=[...actual].filter(k=>!known.has(k)),pending=state.batches.at(-1)?.pending===true;
  need([...known].every(k=>actual.has(k)),"已恢复物品有缺失，不能继续覆盖。");
  if(extras.length){
    need(pending&&extras.length===groups[state.batches.length-1].length,"目标含本次恢复之外的物品，已停止。");
    const found=[];
    for(const id of extras){const item=await detail(api,id);need(item.events.length===0&&item.attachments.length===0,"未确认的恢复批次含附加内容。");found.push(keyOf(metadata(item)));}
    need(sameMulti(multi(found),multi(groups[state.batches.length-1].map(g=>keyOf(g.meta)))),"未确认批次与归档不一致。");
  }
  // Verify all acknowledged items before issuing a new write.
  for(const [i,b] of state.batches.entries()){
    if(!b.ids)break;
    for(const [j,id] of b.ids.entries())checkContents(await contents(api,id),groups[i][j]);
  }
  store.write(state); // The retry identity must survive before the first mutation.
  for(const [i,g] of groups.entries()){
    if(state.batches[i]?.ids)continue;
    if(!state.batches[i]){state.batches.push({pending:true});store.write(state);}
    const batch=await batchId(summary.fingerprint,state.restore_id,i),out=await api("POST","/api/items/import",{import_id:batch,rows:g.map(r=>r.meta),require_empty:i===0});
    need(obj(out)&&Array.isArray(out.ids)&&out.ids.length===g.length&&out.imported===g.length&&out.ids.every(ID)&&new Set(out.ids).size===g.length,"这批物品未收到完整确认，请使用同一归档继续。");
    state.batches[i]={ids:out.ids};store.write(state);
    const observed=idSet((await list(api)).items),ack=stateCheck(state,groups,summary,owner);
    need(setEqual(observed,ack),"目标出现本次恢复之外的物品，操作已停止。");
    onProgress(ack.size,summary.items,"建立物品档案");await pause();
  }
  let done=0;
  for(const [i,g] of groups.entries())for(const [j,pair] of g.entries()){
    const id=state.batches[i].ids[j],r=pair.record,actual=await contents(api,id);
    checkContents(actual,pair);
    for(const [position,e] of [...r.events].reverse().entries()){
      const k=eventKey(e),n=actual.events.get(k)||0;
      if(n){actual.events.set(k,n-1);continue;}
      await api("POST","/api/items/"+id+"/events",e,{retryKey:await recoveryEntryKey(state.restore_id,id,"event",position)});
      onProgress(done,summary.items,"恢复相关记录");
    }
    for(const [position,doc] of r.attachments.entries()){
      const k=docKey(doc),n=actual.docs.get(k)||0;
      if(n){actual.docs.set(k,n-1);continue;}
      const data=await zip.read(doc.entry);
      need(data.length===doc.size&&await sha256(data)===doc.sha256,"凭证校验失败，已停止恢复。");
      const form=new FormData();form.set("file",new Blob([data],{type:doc.mime}),doc.name);
      await api("POST","/api/items/"+id+"/attachments",form,{retryKey:await recoveryEntryKey(state.restore_id,id,"attachment",position)});
      onProgress(done,summary.items,"恢复凭证原件");
    }
    checkContents(await contents(api,id),pair,true);
    onProgress(++done,summary.items,"逐项核对恢复结果");await pause();
  }
  // Verify immutable originals, then compare all observed revisions against one
  // collection snapshot. Changes during those asynchronous reads keep the checkpoint.
  const verified=[];
  for(const [i,g] of groups.entries())for(const [j,pair] of g.entries()){
    const actual=await contents(api,state.batches[i].ids[j]);
    checkContents(actual,pair,true);verified.push(actual.revision);
  }
  const finalRows=(await list(api)).items;
  need(setEqual(idSet(finalRows),stateCheck(state,groups,summary,owner)),"目标清单已变化，请检查已恢复的资料。");
  need(stamp(finalRows)===stamp(verified),"核对期间有档案被修改。请核对最新内容，再继续恢复。");
  store.clear();
  return summary;
}
