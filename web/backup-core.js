import {t} from "./locale.js";
/** Complete account archive, checked migration and resumable recovery. */
import {ArchiveReader,ArchiveWriter,sha256,zipLimits} from "./backup-zip.js";
import {historicalText,exactTextRequired,canonicalTextValid,historicalFilename,exactFilenameRequired,originalEnvelope} from "./portable-values.js";

const VERSION="foliorill.personal/4",LINKED="foliorill.personal/3",PREVIOUS="foliorill.personal/2",LEGACY="foliorill.personal/1";
const IDENTITY_STATE="foliorill.browser-restore/2",ACTION_STATE="foliorill.browser-restore/3";
const hasLinks=format=>format===LINKED||format===VERSION,hasActions=format=>format===VERSION;
const actionState=state=>state.format===ACTION_STATE;
const MiB=1048576,MAX_ITEMS=1000,MAX_EVENTS=500,MAX_ACCOUNT_EVENTS=5000,MAX_DOCS=12,MAX_FILE=12*MiB,MAX_BYTES=128*MiB,MAX_ACTIONS=500,MAX_ACCOUNT_ACTIONS=5000;
const TEXT={name:160,category:48,brand:120,model:160,merchant:200,notes:8000,serial:180};
const DATES=["purchased_on","return_until","warranty_until"];
const META=[...Object.keys(TEXT),...DATES,"currency","price"];
const EVENT=["date","kind","title","notes"],ACTION=["title","due_on","status","completed_on","cancelled_on"];
const CURRENCIES=new Set(('AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND\nBOB BOV BRL BSD BTN BWP BYN BZD CAD CDF CHE CHF CHW CLF CLP CNY COP COU CRC CUP CVE CZK DJF\nDKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS\nINR IQD IRR ISK JMD JOD JPY KES KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD\nMDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MXV MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK\nPHP PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL\nTHB TJS TMT TND TOP TRY TTD TWD TZS UAH UGX USD USN UYI UYU UYW UZS VED VES VND VUV WST XAF\nXCD XCG XDR XOF XPF YER ZAR ZMW ZWG').split(/\s+/));
const MIME={".jpg":"image/jpeg",".jpeg":"image/jpeg",".png":"image/png",".webp":"image/webp",".pdf":"application/pdf"};
const enc=new TextEncoder(),dec=new TextDecoder("utf-8",{fatal:true});
const ID=x=>typeof x==="string"&&/^[a-f0-9]{32}$/.test(x);
const HASH=x=>typeof x==="string"&&/^[a-f0-9]{64}$/.test(x);
const obj=x=>x!==null&&typeof x==="object"&&!Array.isArray(x);
const keys=(o,ks)=>obj(o)&&Object.keys(o).length===ks.length&&ks.every(k=>Object.hasOwn(o,k));
const need=(value,message=t("backupCore.the-personal-archive-format-is-invalid"))=>{if(!value)throw Error(message);};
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
      for(;;){ws();const k=string();if(seen.has(k)){const error=Error(t("backupCore.the-archive-json-contains-duplicate-fields"));error.code="DUPLICATE_ARCHIVE_KEY";throw error;}seen.add(k);ws();need(s[i++]===":");walk(depth+1);ws();const next=s[i++];if(next==="}")return;need(next===",");}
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
  catch(e){if(e?.code==="DUPLICATE_ARCHIVE_KEY")throw e;throw Error(t("backupCore.the-archive-json-format-is-invalid"));}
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
// Old archives contain values already accepted by either earlier deployment.
// Do not normalize archived text; use the shared historical validity predicate.
const boundedText=historicalText;
function metaRequiresExact(meta){
  return Object.keys(TEXT).some(k=>exactTextRequired(meta[k],k==="notes"));
}
function eventRequiresExact(event){
  return exactTextRequired(event.kind)||exactTextRequired(event.title)||exactTextRequired(event.notes,true);
}
const recordRequiresExact=record=>metaRequiresExact(record.item)||record.events.some(eventRequiresExact)||(record.actions??[]).some(a=>exactTextRequired(a.title));
export const supportsExactValues=(summary,capabilities)=>!summary.requires_exact_legacy||capabilities?.archive_value_preservation===true;
const requireExactValues=(summary,capabilities)=>need(supportsExactValues(summary,capabilities),t("backupCore.exact-destination-upgrade"));
const exactOptions=(needed,name)=>needed?{exactValues:true,...(typeof name==="string"?{exactName:name}:{})}:{};

function validateMeta(m,format=VERSION){
  need(keys(m,format===LEGACY?META:[...META,"archived_at"]),t("backupCore.item-fields-do-not-match-the-archive-version"));
  if(format!==LEGACY)need(archiveDate(m.archived_at),t("backupCore.the-archive-timestamp-is-invalid"));
  for(const [k,n] of Object.entries(TEXT))need(boundedText(m[k],n,k==="notes",k==="name"),t("backupCore.item-text-has-an-invalid-length-or-format"));
  need(DATES.every(k=>dateValid(m[k]))&&(!m.purchased_on||[m.return_until,m.warranty_until].every(x=>x===null||x>=m.purchased_on)),t("backupCore.item-dates-are-invalid"));
  need(typeof m.currency==="string"&&CURRENCIES.has(m.currency),t("backupCore.the-item-currency-is-invalid"));
  need(m.price===null||typeof m.price==="string"&&/^(?:0|[1-9]\d{0,11})(?:\.\d{1,4})?$/.test(m.price),t("backupCore.the-item-amount-is-invalid"));
}
const eventRef=n=>"e"+String(n).padStart(4,"0"),docRef=n=>"d"+String(n).padStart(2,"0"),actionRef=n=>"a"+String(n).padStart(4,"0");
const unique=rows=>new Set(rows).size===rows.length;
export function archiveFormat(capabilities){
  const c=capabilities??{},links=c.event_attachment_links===true,identity=c.restore_identity_receipts===true;
  const declaredActions=Object.hasOwn(c,"item_actions")||Object.hasOwn(c,"restore_action_identities");
  if(declaredActions){
    need(c.item_actions===true&&c.restore_action_identities===true&&links&&identity&&c.restore_empty===true,t("backupCore.actions-version-incomplete"));
    return VERSION;
  }
  if(!links&&!identity&&!Object.hasOwn(c,"event_attachment_links")&&!Object.hasOwn(c,"restore_identity_receipts"))return PREVIOUS;
  need(links&&identity&&c.restore_empty===true,t("backupCore.relationship-version-incomplete"));
  return LINKED;
}
export function supportsArchive(format,capabilities){
  if(!hasLinks(format))return true;
  const c=capabilities??{};
  return c.event_attachment_links===true&&c.restore_identity_receipts===true&&c.restore_empty===true&&
    (!hasActions(format)||c.item_actions===true&&c.restore_action_identities===true);
}
// Follow-up values use the shared stable Unicode normalization contract.
// Archive validation never rewrites a title or its existing relationships.
const validActionTitle=value=>canonicalTextValid(value,160,false,true);
function actionFields(a){
  return validActionTitle(a.title)&&dateValid(a.due_on,false)&&
    (a.status==="open"&&a.completed_on===null&&a.cancelled_on===null||
     a.status==="completed"&&dateValid(a.completed_on,false)&&a.cancelled_on===null||
     a.status==="cancelled"&&a.completed_on===null&&dateValid(a.cancelled_on,false));
}
function validateAction(a,n,events){
  need(keys(a,[...ACTION,"ref","source_event_ref","completion_event_ref"])&&a.ref===actionRef(n)&&
    actionFields(a)&&(a.source_event_ref===null||events.has(a.source_event_ref))&&
    (a.completion_event_ref===null||a.status==="completed"&&events.has(a.completion_event_ref)),t("backupCore.actions-format-invalid"));
}
function validateEvent(e,format=PREVIOUS,n=0,docs=new Set()){
  need(keys(e,hasLinks(format)?[...EVENT,"ref","attachment_refs"]:EVENT)&&dateValid(e.date,false)&&boundedText(e.kind,40,false,true)&&boundedText(e.title,160,false,true)&&boundedText(e.notes,4000,true),t("backupCore.a-history-entry-has-an-invalid-format"));
  if(hasLinks(format))need(e.ref===eventRef(n)&&Array.isArray(e.attachment_refs)&&e.attachment_refs.length<=MAX_DOCS&&unique(e.attachment_refs)&&e.attachment_refs.every(ref=>docs.has(ref)),t("backupCore.relationship-format-invalid"));
}
function validateDoc(d,n,id,format=PREVIOUS){
  need(keys(d,hasLinks(format)?["name","mime","size","sha256","entry","ref"]:["name","mime","size","sha256","entry"]),t("backupCore.the-document-list-format-is-invalid"));
  if(hasLinks(format))need(d.ref===docRef(n),t("backupCore.relationship-format-invalid"));
  const name=d.name;
  need(historicalFilename(name),t("backupCore.a-document-filename-is-invalid"));
  const dot=name.lastIndexOf("."),ext=name.slice(dot),stem=name.slice(0,dot);
  need(dot>0&&Object.hasOwn(MIME,ext)&&MIME[ext]===d.mime&&!/^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])$/i.test(stem),t("backupCore.a-document-format-is-invalid"));
  need(Number.isInteger(d.size)&&d.size>0&&d.size<=MAX_FILE&&HASH(d.sha256)&&d.entry===`documents/${id}/${String(n).padStart(2,"0")}.bin`,t("backupCore.a-document-size-or-checksum-is-invalid"));
}
const contextName=value=>typeof value==="string"&&value.length?[...value.slice(0,400)].slice(0,200).join("").replace(/[\p{Cc}\p{Cs}\p{Cf}]/gu,"�"):t("backupCore.unnamed-entry");
function contextualDoc(d,n,id,format,itemName){
  try{validateDoc(d,n,id,format);}
  catch(error){throw Error(t("backupCore.document-context",{item:contextName(itemName),file:contextName(d?.name),reason:error.message}));}
}
function validateOriginalBytes(bytes,mime,itemName,fileName){
  const end=originalEnvelope(bytes,mime);
  need(Number.isInteger(end)&&end>0&&end<=bytes.length,
    t("backupCore.original-invalid-context",{item:contextName(itemName),file:contextName(fileName)}));
  // Keep the entire original, including a previously accepted suffix.
  return end<bytes.length||exactFilenameRequired(fileName);
}
async function archivedOriginal(zip,doc,itemName){
  let data;
  try{data=await zip.read(doc.entry);}
  catch(error){throw Error(t("backupCore.document-context",{item:contextName(itemName),file:contextName(doc.name),reason:error.message}));}
  need(data.length===doc.size&&await sha256(data)===doc.sha256,t("backupCore.original-checksum-context",{item:contextName(itemName),file:contextName(doc.name)}));
  return {data,requiresExact:validateOriginalBytes(data,doc.mime,itemName,doc.name)};
}

function recordCheck(r,id,format){
  need(keys(r,["id","item","events","attachments",...(hasActions(format)?["actions"]:[])])&&r.id===id&&ID(id),t("backupCore.the-item-record-format-is-invalid"));
  try{validateMeta(r.item,format);}catch(error){throw Error(t("backupCore.item-context",{item:contextName(r.item?.name),reason:error.message}));}
  need(Array.isArray(r.events)&&r.events.length<=MAX_EVENTS&&Array.isArray(r.attachments)&&r.attachments.length<=MAX_DOCS,t("backupCore.the-number-of-entries-or-documents-is-out-of-range"));
  r.attachments.forEach((d,i)=>contextualDoc(d,i+1,id,format,r.item.name));
  const refs=new Set(r.attachments.map(d=>d.ref));
  r.events.forEach((e,i)=>{try{validateEvent(e,format,i+1,refs);}catch(error){throw Error(t("backupCore.event-context",{item:contextName(r.item.name),event:contextName(e?.title),reason:error.message}));}});
  if(hasActions(format)){
    need(Array.isArray(r.actions)&&r.actions.length<=MAX_ACTIONS,t("backupCore.actions-format-invalid"));
    const events=new Set(r.events.map(e=>e.ref));
    r.actions.forEach((a,i)=>validateAction(a,i+1,events));
  }
  return r;
}
function stamp(list,actions=false){return keyOf(Object.fromEntries(list.map(x=>[x.id,[x.updated_at,x.attachment_count,x.event_count,x.archived_at??null,...(actions?[x.action_count]:[])]])));}
// Negotiate capabilities on the original list. Only V4 reads the explicit
// action count projection; old clients and in-progress V3 keys stay intact.
async function list(api,actions=false){
  const result=await api("GET","/api/items"+(actions?"?include=actions":""));
  need(Array.isArray(result.items)&&result.items.length<=MAX_ITEMS&&result.items.every(x=>obj(x)&&ID(x.id)&&typeof x.updated_at==="string")&&
    new Set(result.items.map(x=>x.id)).size===result.items.length,t("backupCore.could-not-read-the-complete-item-collection"));
  if(actions&&result.capabilities?.item_actions===true){
    need(result.items.every(x=>Number.isInteger(x.action_count)&&x.action_count>=0&&x.action_count<=MAX_ACTIONS)&&
      result.items.reduce((n,x)=>n+x.action_count,0)<=MAX_ACCOUNT_ACTIONS,t("backupCore.actions-format-invalid"));
  }
  return result;
}
function counts(format=PREVIOUS){return {format,items:0,archived:0,events:0,attachments:0,attachment_bytes:0,links:0,...(hasActions(format)?{actions:0,open_actions:0,completed_actions:0,cancelled_actions:0}:{})};}
function addCounts(s,r){
  s.items++;s.archived+=r.item.archived_at!=null?1:0;s.events+=r.events.length;s.attachments+=r.attachments.length;
  for(const d of r.attachments)s.attachment_bytes+=d.size;
  if(hasLinks(s.format))s.links+=r.events.reduce((sum,e)=>sum+e.attachment_refs.length,0);
  if(hasActions(s.format)){
    s.actions+=r.actions.length;
    for(const a of r.actions)s[a.status+"_actions"]++;
    need(s.actions<=MAX_ACCOUNT_ACTIONS,t("backupCore.the-total-data-exceeds-the-account-limit"));
  }
  need(s.items<=MAX_ITEMS&&s.events<=MAX_ACCOUNT_EVENTS&&s.attachment_bytes<=MAX_BYTES,t("backupCore.the-total-data-exceeds-the-account-limit"));
}
async function detail(api,id,relationships=false,actions=false){
  const o=(await api("GET","/api/items/"+id+(actions?"?include=relationships,actions":relationships?"?include=relationships":""))).item;
  need(obj(o)&&o.id===id&&Array.isArray(o.events)&&Array.isArray(o.attachments)&&o.events.length<=MAX_EVENTS&&o.attachments.length<=MAX_DOCS,t("backupCore.could-not-read-the-complete-item-record"));return o;
}
function relationshipDetail(item){
  const docs=new Set(item.attachments.map(f=>f.id)),events=new Set(item.events.map(e=>e.id));
  need(docs.size===item.attachments.length&&events.size===item.events.length&&[...docs,...events].every(ID)&&
    item.events.every(e=>Array.isArray(e.attachment_ids)&&e.attachment_ids.length<=MAX_DOCS&&unique(e.attachment_ids)&&e.attachment_ids.every(id=>docs.has(id))),
    t("backupCore.relationship-format-invalid"));
  return item;
}
function actionDetail(item){
  relationshipDetail(item);
  const events=new Set(item.events.map(e=>e.id)),actions=item.actions;
  need(Array.isArray(actions)&&actions.length<=MAX_ACTIONS&&unique(actions.map(a=>a?.id))&&actions.every(a=>
    keys(a,[...ACTION,"id","source_event_id","completion_event_id"])&&ID(a.id)&&actionFields(a)&&
    (a.source_event_id===null||events.has(a.source_event_id))&&
    (a.completion_event_id===null||a.status==="completed"&&events.has(a.completion_event_id))),t("backupCore.actions-format-invalid"));
  return item;
}
function metadata(item){
  const m={...project(item,META),archived_at:item.archived_at??null};validateMeta(m);if(m.archived_at===null)delete m.archived_at;return m;
}
async function original(api,id,file){
  need(ID(file.id)&&Number.isInteger(file.size)&&file.size>0&&file.size<=MAX_FILE);
  const bytes=await api("GET","/api/items/"+id+"/attachments/"+file.id,undefined,{binary:true,limit:MAX_FILE});
  need(bytes.length===file.size,t("backupCore.the-original-document-size-differs-from-its-record-no-archive-was-cr"));return bytes;
}
export async function exportAccount(api,onProgress=()=>{}){
  const probe=await list(api),format=archiveFormat(probe.capabilities),actions=hasActions(format);
  const inventory=actions?await list(api,true):probe;
  need(archiveFormat(inventory.capabilities)===format,t("backupCore.actions-version-incomplete"));
  const before=inventory.items,s=counts(format),writer=new ArchiveWriter({actions}),items=[];
  for(const row of before){
    const item=await detail(api,row.id,hasLinks(format),actions);
    if(actions)actionDetail(item);else if(hasLinks(format))relationshipDetail(item);
    need(item.updated_at===row.updated_at&&item.archived_at===row.archived_at&&(!actions||item.actions.length===row.action_count),t("backupCore.a-record-changed-during-export-pause-editing-and-try-again"));
    const refs=new Map(item.attachments.map((f,j)=>[f.id,docRef(j+1)]));
    const record={id:item.id,item:{...project(item,META),archived_at:item.archived_at??null},events:item.events.map((e,j)=>hasLinks(format)?
      {...project(e,EVENT),ref:eventRef(j+1),attachment_refs:e.attachment_ids.map(id=>refs.get(id)).sort()}:project(e,EVENT)),attachments:[]};
    if(actions){
      const eventRefs=new Map(item.events.map((e,j)=>[e.id,eventRef(j+1)]));
      record.actions=item.actions.map((a,j)=>({...project(a,ACTION),ref:actionRef(j+1),
        source_event_ref:a.source_event_id===null?null:eventRefs.get(a.source_event_id),
        completion_event_ref:a.completion_event_id===null?null:eventRefs.get(a.completion_event_id)}));
    }
    for(const [j,file] of item.attachments.entries()){
      let bytes;
      try{bytes=await original(api,item.id,file);}
      catch(error){
        if(error?.name==="AbortError")throw error;
        throw Error(t("backupCore.document-context",{item:contextName(item.name),file:contextName(file.name),reason:error.message}));
      }
      const info={name:file.name,mime:file.mime,size:bytes.length,sha256:await sha256(bytes),entry:`documents/${item.id}/${String(j+1).padStart(2,"0")}.bin`};
      if(hasLinks(format))info.ref=docRef(j+1);
      contextualDoc(info,j+1,item.id,format,item.name);validateOriginalBytes(bytes,file.mime,item.name,file.name);record.attachments.push(info);writer.add(info.entry,bytes);
      onProgress(s.items,before.length,t("backupCore.reading-original-documents"));
    }
    recordCheck(record,item.id,format);addCounts(s,record);
    const bytes=encode(record),entry="records/"+item.id+".json";need(bytes.length<=MAX_FILE,t("backupCore.an-individual-item-record-is-too-large"));
    writer.add(entry,bytes);items.push({id:item.id,entry,size:bytes.length,sha256:await sha256(bytes)});
    onProgress(s.items,before.length,t("backupCore.preparing-item-records"));await pause();
  }
  const final=await list(api,actions);
  need(archiveFormat(final.capabilities)===format&&stamp(final.items,actions)===stamp(before,actions),t("backupCore.the-collection-changed-during-export-pause-editing-and-try-again"));
  const manifest={format,created_at:new Date().toISOString(),items,events:s.events,attachments:s.attachments,attachment_bytes:s.attachment_bytes};
  if(hasLinks(format))manifest.links=s.links;
  if(actions)manifest.actions=s.actions;
  writer.add("manifest.json",encode(manifest));
  const blob=writer.finish(),checked=await inspectArchive(blob,onProgress);
  return {blob,summary:checked.summary};
}

export async function inspectArchive(blob,onProgress=()=>{}){
  const zip=await ArchiveReader.open(blob),source=await zip.read("manifest.json"),m=parse(source);
  need(obj(m)&&[VERSION,LINKED,PREVIOUS,LEGACY].includes(m.format)&&keys(m,["format","created_at","items","events","attachments","attachment_bytes",...(hasLinks(m.format)?["links"]:[]),...(hasActions(m.format)?["actions"]:[])])&&typeof m.created_at==="string"&&m.created_at.length<=80&&Array.isArray(m.items)&&m.items.length<=MAX_ITEMS,t("backupCore.choose-a-foliorill-personal-archive-zip-not-an-individual-item-packe"));
  if(!hasActions(m.format))need(zip.total<=zipLimits.MAX_TOTAL&&blob.size<=zipLimits.MAX_TOTAL+4*MiB,t("backupCore.the-total-data-exceeds-the-account-limit"));
  const names=new Set(["manifest.json"]),ids=new Set(),s=counts(m.format),records=[];let requiresExact=false;
  for(const entry of m.items){
    need(keys(entry,["id","entry","size","sha256"])&&ID(entry.id)&&!ids.has(entry.id)&&entry.entry==="records/"+entry.id+".json"&&Number.isInteger(entry.size)&&entry.size>0&&entry.size<=MAX_FILE&&HASH(entry.sha256),t("backupCore.a-record-index-in-the-archive-is-invalid"));
    ids.add(entry.id);names.add(entry.entry);
    const bytes=await zip.read(entry.entry);need(bytes.length===entry.size&&await sha256(bytes)===entry.sha256,t("backupCore.item-record-verification-failed"));
    const r=recordCheck(parse(bytes),entry.id,m.format);
    addCounts(s,r);if(recordRequiresExact(r))requiresExact=true;
    for(const doc of r.attachments){
      need(!names.has(doc.entry));names.add(doc.entry);
      const checked=await archivedOriginal(zip,doc,r.item.name);
      if(checked.requiresExact)requiresExact=true;
      onProgress(s.items-1,m.items.length,t("backupCore.verifying-records-and-original-documents"));
    }
    if(m.format===LEGACY)r.item.archived_at=null;
    records.push(r);onProgress(s.items,m.items.length,t("backupCore.verifying-records-and-original-documents"));await pause();
  }
  need(names.size===zip.entries.size&&[...zip.entries.keys()].every(k=>names.has(k)),t("backupCore.the-archive-contains-unlisted-files"));
  for(const k of ["events","attachments","attachment_bytes",...(hasLinks(m.format)?["links"]:[]),...(hasActions(m.format)?["actions"]:[])])need(Number.isInteger(m[k])&&m[k]===s[k],t("backupCore.archive-counts-do-not-match-its-actual-contents"));
  return {zip,records,summary:{...s,requires_exact_legacy:requiresExact,created_at:m.created_at,fingerprint:await sha256(source)}};
}

const idSet=rows=>new Set(rows.map(x=>x.id));
const setEqual=(a,b)=>a.size===b.size&&[...a].every(v=>b.has(v));
const multi=rows=>{const m=new Map();for(const x of rows)m.set(x,(m.get(x)||0)+1);return m;};
const subset=(a,b)=>[...a].every(([k,v])=>v<=(b.get(k)||0));
const sameMulti=(a,b)=>subset(a,b)&&subset(b,a);
const eventKey=e=>keyOf(project(e,EVENT));
const docKey=d=>keyOf([d.name,d.mime,d.size,d.sha256]);
async function legacyList(api,initial=null){
  const probe=initial??await list(api);
  if(probe.capabilities?.item_actions!==true)return probe;
  const current=await list(api,true);
  need(current.capabilities?.item_actions===true&&current.items.every(row=>row.action_count===0),t("backupCore.identity-destination-changed"));
  return current;
}
async function contents(api,id,actions=false){
  const item=await detail(api,id,actions,actions),docs=[];
  if(actions)need(actionDetail(item).actions.length===0,t("backupCore.identity-destination-changed"));
  for(const f of item.attachments)docs.push(docKey({...f,sha256:await sha256(await original(api,id,f))}));
  return {meta:metadata(item),events:multi(item.events.map(eventKey)),docs:multi(docs),
    revision:{id:item.id,updated_at:item.updated_at,event_count:item.events.length,attachment_count:item.attachments.length,archived_at:item.archived_at??null}};
}
function batches(records,guarded=false){
  const out=[];let group=[],size=128;
  for(const r of records){
    const meta=metadata(r.item),n=encode(meta).length+1;
    if(group.length&&(group.length>=100||size+n>(guarded?90:125)*1024)){out.push(group);group=[];size=128;}
    group.push({record:r,meta});size+=n;
  }
  if(group.length)out.push(group);return out;
}
async function batchId(fingerprint,restoreId,i){return (await sha256(enc.encode(`foliorill.browser-restore/1\n${fingerprint}\n${restoreId}\n${i}`))).slice(0,32);}
function validReceiptStamp(value){
  if(typeof value!=="string"||value.trim()!==value||
    !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(value))return false;
  const date=new Date(value);
  return Number(value.slice(0,4))>=1&&Number.isFinite(date.getTime())&&date.toISOString().slice(0,19)===value.slice(0,19);
}
function confirmReceipt(ack,id){
  need(keys(ack,["accepted","item_id","updated_at","replayed"])&&ack.accepted===true&&ack.item_id===id&&
    typeof ack.replayed==="boolean"&&validReceiptStamp(ack.updated_at),t("backupCore.restore-acknowledgement-incomplete"));
}
async function recoveryEntryKey(restoreId,id,kind,position){
  // Include the archive position so two identical source entries remain distinct.
  return (await sha256(enc.encode(`foliorill.recovery-entry/1\n${restoreId}\n${id}\n${kind}\n${position}`))).slice(0,32);
}
function stateCheck(state,groups,summary,owner){
  need(keys(state,["format","owner","fingerprint","restore_id","batches"])&&state.format==="foliorill.browser-restore/1"&&state.owner===owner&&
    state.fingerprint===summary.fingerprint&&ID(state.restore_id)&&Array.isArray(state.batches)&&state.batches.length<=groups.length,
    t("backupCore.this-account-already-has-another-restore-task-select-the-same-archiv"));
  const known=new Set();
  for(const [i,b] of state.batches.entries()){
    if(keys(b,["pending"])&&b.pending===true){need(i===state.batches.length-1);continue;}
    need(keys(b,["ids"])&&Array.isArray(b.ids)&&b.ids.length===groups[i].length&&b.ids.every(ID),t("backupCore.the-restore-progress-record-is-incomplete"));
    for(const id of b.ids){need(!known.has(id),t("backupCore.restore-progress-contains-duplicate-items"));known.add(id);}
  }
  return known;
}
function wanted(r){return {events:multi(r.events.map(eventKey)),docs:multi(r.attachments.map(docKey))};}
function checkContents(actual,group,complete=false){
  const w=wanted(group.record);
  need(keyOf(actual.meta)===keyOf(group.meta)&&subset(actual.events,w.events)&&subset(actual.docs,w.docs),t("backupCore.the-destination-contains-modified-or-additional-records-stopped-with"));
  if(complete)need(sameMulti(actual.events,w.events)&&sameMulti(actual.docs,w.docs),t("backupCore.some-data-remains-to-be-restored-select-the-same-archive-again-to-co"));
}
export function checkpoint(owner,storage=localStorage){
  const key="foliorill.backup.restore."+owner;
  const prefix=state=>key+(actionState(state)?".v4.":".v3.")+state.restore_id+".";
  function readAt(k,limit=Infinity){const raw=storage.getItem(k);if(raw===null)return null;need(raw.length<=limit,t("backupCore.identity-progress-invalid"));try{return JSON.parse(raw)}catch{throw Error(t("backupCore.could-not-read-restore-progress-do-not-clear-restored-data-you-can-i"));}}
  return {
    read(){return readAt(key);},
    write(s){storage.setItem(key,JSON.stringify(s));},
    readItem(state,id){return readAt(prefix(state)+id,64*1024);},
    writeItem(state,id,part){storage.setItem(prefix(state)+id,JSON.stringify(part));},
    clear(){
      let state;const names=[];try{state=readAt(key);}catch{/* A discarded malformed progress header carries no trusted shard identity. */}
      if([IDENTITY_STATE,ACTION_STATE].includes(state?.format)&&ID(state.restore_id))
        for(let i=0;i<storage.length;i++){const name=storage.key(i);if(name?.startsWith(prefix(state)))names.push(name);}
      storage.removeItem(key);for(const name of names)storage.removeItem(name);
    }
  };
}
export async function restoreAccount(api,archive,owner,store,onProgress=()=>{}){
  const {zip,records,summary}=archive;
  if(hasLinks(summary.format))return restoreIdentityAccount(api,archive,owner,store,onProgress);
  need(records.length>0,t("backupCore.this-archive-contains-no-items-to-restore"));
  const groups=batches(records),first=await legacyList(api),compact=first.capabilities?.compact_restore_receipts===true,actions=first.capabilities?.item_actions===true;
  requireExactValues(summary,first.capabilities);
  const exactOriginals=first.capabilities?.archive_value_preservation===true;
  const readLegacy=async()=>{const response=await legacyList(api);requireExactValues(summary,response.capabilities);return response;};
  need(first.capabilities?.archive_status===true||summary.archived===0,t("backupCore.the-destination-version-cannot-preserve-archived-status-upgrade-it-f"));
  need(first.capabilities?.restore_empty===true,t("backupCore.update-the-destination-to-a-version-that-supports-full-browser-resto"));
  let state=store.read();
  if(state===null){
    need(first.items.length===0,t("backupCore.sign-in-to-an-account-with-no-items-for-a-complete-restore"));
    state={format:"foliorill.browser-restore/1",owner,fingerprint:summary.fingerprint,restore_id:crypto.randomUUID().replaceAll("-",""),batches:[]};
  }
  const known=stateCheck(state,groups,summary,owner),actual=idSet(first.items);
  const extras=[...actual].filter(k=>!known.has(k)),pending=state.batches.at(-1)?.pending===true;
  need([...known].every(k=>actual.has(k)),t("backupCore.previously-restored-items-are-missing-cannot-continue-by-overwriting"));
  if(extras.length){
    need(pending&&extras.length===groups[state.batches.length-1].length,t("backupCore.the-destination-contains-items-outside-this-restore-stopped"));
    const found=[];
    for(const id of extras){const item=await detail(api,id,actions,actions);if(actions)need(actionDetail(item).actions.length===0,t("backupCore.identity-destination-changed"));need(item.events.length===0&&item.attachments.length===0,t("backupCore.the-unconfirmed-restore-batch-contains-additional-content"));found.push(keyOf(metadata(item)));}
    need(sameMulti(multi(found),multi(groups[state.batches.length-1].map(g=>keyOf(g.meta)))),t("backupCore.the-unconfirmed-batch-does-not-match-the-archive"));
  }
  // Verify all acknowledged items before issuing a new write.
  for(const [i,b] of state.batches.entries()){
    if(!b.ids)break;
    for(const [j,id] of b.ids.entries())checkContents(await contents(api,id,actions),groups[i][j]);
  }
  store.write(state); // The retry identity must survive before the first mutation.
  for(const [i,g] of groups.entries()){
    if(state.batches[i]?.ids)continue;
    if(!state.batches[i]){state.batches.push({pending:true});store.write(state);}
    const batch=await batchId(summary.fingerprint,state.restore_id,i),out=await api("POST","/api/items/import",{import_id:batch,rows:g.map(r=>r.meta),require_empty:i===0},exactOptions(g.some(pair=>metaRequiresExact(pair.meta))));
    need(obj(out)&&Array.isArray(out.ids)&&out.ids.length===g.length&&out.imported===g.length&&out.ids.every(ID)&&new Set(out.ids).size===g.length,t("backupCore.confirmation-for-this-batch-is-incomplete-use-the-same-archive-to-co"));
    state.batches[i]={ids:out.ids};store.write(state);
    const observed=idSet((await readLegacy()).items),ack=stateCheck(state,groups,summary,owner);
    need(setEqual(observed,ack),t("backupCore.items-outside-this-restore-appeared-at-the-destination-stopped"));
    onProgress(ack.size,summary.items,t("backupCore.creating-item-records"));await pause();
  }
  let done=0;
  for(const [i,g] of groups.entries())for(const [j,pair] of g.entries()){
    const id=state.batches[i].ids[j],r=pair.record,actual=await contents(api,id,actions);
    checkContents(actual,pair);
    for(const [position,e] of [...r.events].reverse().entries()){
      const k=eventKey(e),n=actual.events.get(k)||0;
      if(n){actual.events.set(k,n-1);continue;}
      const ack=await api("POST","/api/items/"+id+"/events",e,{retryKey:await recoveryEntryKey(state.restore_id,id,"event",position),receipt:compact,...exactOptions(eventRequiresExact(e))});
      if(compact)confirmReceipt(ack,id);
      onProgress(done,summary.items,t("backupCore.restoring-history-entries"));
    }
    for(const [position,doc] of r.attachments.entries()){
      const k=docKey(doc),n=actual.docs.get(k)||0;
      if(n){actual.docs.set(k,n-1);continue;}
      const {data,requiresExact}=await archivedOriginal(zip,doc,r.item.name);
      need(exactOriginals||!requiresExact,t("backupCore.exact-destination-upgrade"));
      const form=new FormData();form.set("file",new Blob([data],{type:doc.mime}),doc.name);
      const ack=await api("POST","/api/items/"+id+"/attachments",form,{retryKey:await recoveryEntryKey(state.restore_id,id,"attachment",position),receipt:compact,...exactOptions(exactOriginals,doc.name)});
      if(compact)confirmReceipt(ack,id);
      onProgress(done,summary.items,t("backupCore.restoring-original-documents"));
    }
    checkContents(await contents(api,id,actions),pair,true);
    onProgress(++done,summary.items,t("backupCore.verifying-restored-items"));await pause();
  }
  // Verify immutable originals, then compare all observed revisions against one
  // collection snapshot. Changes during those asynchronous reads keep the checkpoint.
  const verified=[];
  for(const [i,g] of groups.entries())for(const [j,pair] of g.entries()){
    const actual=await contents(api,state.batches[i].ids[j],actions);
    checkContents(actual,pair,true);verified.push(actual.revision);
  }
  const finalRows=(await readLegacy()).items;
  need(setEqual(idSet(finalRows),stateCheck(state,groups,summary,owner)),t("backupCore.the-destination-collection-has-changed-review-restored-data"));
  need(stamp(finalRows)===stamp(verified),t("backupCore.records-changed-during-verification-review-the-latest-data-before-co"));
  store.clear();
  return summary;
}

// V3 recovery keeps the precise identity of every source slot, even if two
// records or original files have byte-for-byte identical contents.
const identityError=()=>t("backupCore.identity-progress-invalid");
const changedIdentity=()=>t("backupCore.identity-destination-changed");
async function identityBatchKey(state,index){
  return (await sha256(enc.encode(`${state.format}\n${state.fingerprint}\n${state.restore_id}\n${index}`))).slice(0,32);
}
async function identityEntryKey(state,id,kind,ref){
  return (await sha256(enc.encode(`foliorill.recovery-entry/${actionState(state)?3:2}\n${state.restore_id}\n${id}\n${kind}\n${ref}`))).slice(0,32);
}
async function identityHeader(state,groups,summary,owner){
  need(keys(state,["format","owner","fingerprint","restore_id","batches","pending"])&&state.format===(hasActions(summary.format)?ACTION_STATE:IDENTITY_STATE)&&
    state.owner===owner&&state.fingerprint===summary.fingerprint&&ID(state.restore_id)&&Array.isArray(state.batches)&&
    state.batches.length<=groups.length&&encode(state).length<=256*1024,identityError());
  const known=new Set();
  for(const [i,b] of state.batches.entries()){
    need(keys(b,["ids","revisions"])&&Array.isArray(b.ids)&&Array.isArray(b.revisions)&&b.ids.length===groups[i].length&&
      b.revisions.length===b.ids.length&&b.ids.every(ID)&&b.revisions.every(validReceiptStamp),identityError());
    for(const id of b.ids){need(!known.has(id),identityError());known.add(id);}
  }
  if(state.pending!==null){
    const p=state.pending,index=state.batches.length;
    need(index<groups.length&&keys(p,["index","key","expected_ids","require_empty"])&&p.index===index&&
      p.require_empty===(index===0)&&keyOf(p.expected_ids)===keyOf([...known].sort())&&p.key===await identityBatchKey(state,index),identityError());
  }
  return known;
}
function childSlots(record){
  return {attachment:record.attachments,event:[...record.events].reverse(),...(record.actions?{action:record.actions}:{})};
}
function nextIdentity(part,slots){
  if(part.docs.length<slots.attachment.length)return {kind:"attachment",ref:slots.attachment[part.docs.length].ref};
  if(part.events.length<slots.event.length)return {kind:"event",ref:slots.event[part.events.length].ref};
  if(slots.action&&part.actions.length<slots.action.length)return {kind:"action",ref:slots.action[part.actions.length].ref};
  return null;
}
async function identityPart(state,id,initial,record,store){
  const actions=actionState(state),part=store.readItem(state,id)??{id,revision:initial,docs:[],events:[],...(actions?{actions:[]}:{}),pending:null};
  const slots=childSlots(record);
  need(keys(part,["id","revision","docs","events","pending",...(actions?["actions"]:[])])&&part.id===id&&validReceiptStamp(part.revision)&&
    Array.isArray(part.docs)&&Array.isArray(part.events)&&(!actions||Array.isArray(part.actions)),identityError());
  for(const [name,kind] of [["docs","attachment"],["events","event"],...(actions?[["actions","action"]]:[])]){
    const rows=part[name];
    need(rows.length<=slots[kind].length&&rows.every((pair,i)=>Array.isArray(pair)&&pair.length===2&&pair[0]===slots[kind][i].ref&&ID(pair[1]))&&
      unique(rows.map(pair=>pair[1])),identityError());
  }
  need(!part.events.length||part.docs.length===slots.attachment.length,identityError());
  if(actions&&part.actions.length)need(part.docs.length===slots.attachment.length&&part.events.length===slots.event.length,identityError());
  if(!part.docs.length&&!part.events.length&&!part.actions?.length)need(part.revision===initial,identityError());
  if(part.pending!==null){
    const p=part.pending,next=nextIdentity(part,slots);
    need(next&&keys(p,["kind","ref","key","revision"])&&p.kind===next.kind&&p.ref===next.ref&&p.revision===part.revision&&
      p.key===await identityEntryKey(state,id,p.kind,p.ref),identityError());
  }
  return part;
}
async function verifyIdentityPart(api,id,pair,part,complete=false){
  const record=pair.record,actions=Array.isArray(record.actions),item=(actions?actionDetail:relationshipDetail)(await detail(api,id,true,actions));
  need(keyOf(metadata(item))===keyOf(pair.meta),changedIdentity());
  const actualDocs=new Map(item.attachments.map(d=>[d.id,d])),actualEvents=new Map(item.events.map(e=>[e.id,e]));
  const sourceDocs=new Map(record.attachments.map(d=>[d.ref,d])),sourceEvents=new Map(record.events.map(e=>[e.ref,e]));
  const docIds=new Map(part.docs),eventIds=new Map(part.events);
  // Compare every acknowledged slot by its actual identifier, not its
  // position, title, filename or a count of equal values.
  for(const [ref,aid] of docIds){
    const trueDoc=actualDocs.get(aid),source=sourceDocs.get(ref);
    need(trueDoc&&source&&keyOf([trueDoc.name,trueDoc.mime,trueDoc.size])===keyOf([source.name,source.mime,source.size]),changedIdentity());
    need(await sha256(await original(api,id,trueDoc))===source.sha256,changedIdentity());
    actualDocs.delete(aid);
  }
  for(const [ref,eid] of eventIds){
    const trueEvent=actualEvents.get(eid),source=sourceEvents.get(ref),links=source?.attachment_refs.map(key=>docIds.get(key));
    need(trueEvent&&source&&links.every(ID)&&eventKey(trueEvent)===eventKey(source)&&
      keyOf([...trueEvent.attachment_ids].sort())===keyOf([...links].sort()),changedIdentity());
    actualEvents.delete(eid);
  }
  const actualActions=new Map((actions?item.actions:[]).map(a=>[a.id,a]));
  if(actions){
    const sourceActions=new Map(record.actions.map(a=>[a.ref,a]));
    const mapped=ref=>ref===null?null:eventIds.get(ref);
    for(const [ref,id] of part.actions){
      const actual=actualActions.get(id),source=sourceActions.get(ref);
      need(actual&&source&&keyOf(project(actual,ACTION))===keyOf(project(source,ACTION))&&
        actual.source_event_id===mapped(source.source_event_ref)&&actual.completion_event_id===mapped(source.completion_event_ref),changedIdentity());
      actualActions.delete(id);
    }
  }
  if(part.pending){
    // The sole unacknowledged request may have committed; never adopt an
    // unfamiliar identifier. Only its original identity request can do so.
    need(!complete&&actualDocs.size<=(part.pending.kind==="attachment"?1:0)&&
      actualEvents.size<=(part.pending.kind==="event"?1:0)&&actualActions.size<=(part.pending.kind==="action"?1:0),changedIdentity());
  }else need(actualDocs.size===0&&actualEvents.size===0&&actualActions.size===0&&item.updated_at===part.revision,changedIdentity());
  if(complete)need(part.docs.length===record.attachments.length&&part.events.length===record.events.length&&(!actions||part.actions.length===record.actions.length),t("backupCore.some-data-remains-to-be-restored-select-the-same-archive-again-to-co"));
  return {id:item.id,updated_at:item.updated_at,event_count:item.events.length,attachment_count:item.attachments.length,archived_at:item.archived_at??null,...(actions?{action_count:item.actions.length}:{})};
}
async function restoreIdentityAccount(api,{zip,records,summary},owner,store,onProgress){
  need(records.length>0,t("backupCore.this-archive-contains-no-items-to-restore"));
  const actions=hasActions(summary.format),groups=batches(records,true),first=await list(api);
  need(supportsArchive(summary.format,first.capabilities),t(actions?"backupCore.actions-destination-upgrade":"backupCore.relationship-destination-upgrade"));
  const initial=actions?await list(api,true):first;
  need(supportsArchive(summary.format,initial.capabilities),t(actions?"backupCore.actions-destination-upgrade":"backupCore.relationship-destination-upgrade"));
  requireExactValues(summary,first.capabilities);requireExactValues(summary,initial.capabilities);
  const exactOriginals=initial.capabilities?.archive_value_preservation===true;
  const readList=async()=>{
    const response=await list(api,actions);
    need(supportsArchive(summary.format,response.capabilities),t(actions?"backupCore.actions-destination-upgrade":"backupCore.relationship-destination-upgrade"));
    requireExactValues(summary,response.capabilities);
    return response;
  };
  need(initial.capabilities?.archive_status===true||summary.archived===0,t("backupCore.the-destination-version-cannot-preserve-archived-status-upgrade-it-f"));
  let state=store.read();
  if(state===null){
    need(initial.items.length===0,t("backupCore.sign-in-to-an-account-with-no-items-for-a-complete-restore"));
    state={format:actions?ACTION_STATE:IDENTITY_STATE,owner,fingerprint:summary.fingerprint,restore_id:crypto.randomUUID().replaceAll("-",""),batches:[],pending:null};
  }
  let known=await identityHeader(state,groups,summary,owner),actual=idSet(initial.items);
  need([...known].every(id=>actual.has(id))&&(state.pending!==null||setEqual(actual,known)),changedIdentity());
  let incomplete=false;
  for(const [i,b] of state.batches.entries())for(const [j,id] of b.ids.entries()){
    const pair=groups[i][j],part=await identityPart(state,id,b.revisions[j],pair.record,store);
    // Processing advances in archive order. No second uncertain child or
    // child on a later item can appear in legitimate recovery progress.
    const progress=part.docs.length||part.events.length||part.actions?.length||part.pending;
    need((!incomplete||!progress)&&(!(state.pending||state.batches.length!==groups.length)||!progress),identityError());
    if(nextIdentity(part,childSlots(pair.record)))incomplete=true;
    await verifyIdentityPart(api,id,pair,part);
  }
  store.write(state);
  for(const [i,g] of groups.entries()){
    if(state.batches[i])continue;
    const resuming=state.pending!==null;
    if(!resuming){
      state.pending={index:i,key:await identityBatchKey(state,i),expected_ids:[...known].sort(),require_empty:i===0};
      store.write(state);
    }
    const p=state.pending,body={import_id:p.key,rows:g.map(x=>x.meta),require_empty:p.require_empty,expected_ids:p.expected_ids},parentOptions=exactOptions(g.some(pair=>metaRequiresExact(pair.meta)));
    need(encode({...body,replay_only:true}).length<=128*1024,identityError());
    let ack,create=!resuming;
    if(resuming){
      try{ack=await api("POST","/api/items/import",{...body,replay_only:true},parentOptions);}
      catch(error){
        // Neither a network error nor unfamiliar data proves a receipt is
        // missing. Only the explicit read-only response permits creation.
        if(error?.status!==409||error?.code!=="RESTORE_BATCH_RECEIPT_MISSING")throw error;
        need(setEqual(idSet((await readList()).items),known),changedIdentity());create=true;
      }
    }
    if(create)ack=await api("POST","/api/items/import",body,parentOptions);
    need(keys(ack,["ids","revisions","imported","replayed"])&&ack.imported===g.length&&typeof ack.replayed==="boolean"&&
      Array.isArray(ack.ids)&&Array.isArray(ack.revisions)&&ack.ids.length===g.length&&ack.revisions.length===g.length&&
      unique(ack.ids)&&ack.ids.every(id=>ID(id)&&!known.has(id))&&ack.revisions.every(validReceiptStamp),
      t("backupCore.restore-acknowledgement-incomplete"));
    state.batches.push({ids:ack.ids,revisions:ack.revisions});state.pending=null;store.write(state);
    known=await identityHeader(state,groups,summary,owner);
    need(setEqual(idSet((await readList()).items),known),changedIdentity());
    for(const [j,id] of ack.ids.entries()){
      const part=await identityPart(state,id,ack.revisions[j],g[j].record,store);
      need(!part.docs.length&&!part.events.length&&!part.actions?.length&&!part.pending,identityError());
      await verifyIdentityPart(api,id,g[j],part);
    }
    onProgress(known.size,summary.items,t("backupCore.creating-item-records"));await pause();
  }
  let done=0;
  for(const [i,g] of groups.entries())for(const [j,pair] of g.entries()){
    const id=state.batches[i].ids[j],part=await identityPart(state,id,state.batches[i].revisions[j],pair.record,store),
      slots=childSlots(pair.record);
    await verifyIdentityPart(api,id,pair,part);
    for(let next;(next=nextIdentity(part,slots));){
      const retry=part.pending!==null;
      if(!retry&&(next.kind==="event"&&!part.events.length||next.kind==="action"&&!part.actions.length))await verifyIdentityPart(api,id,pair,part);
      if(!retry){
        part.pending={...next,key:await identityEntryKey(state,id,next.kind,next.ref),revision:part.revision};
        store.writeItem(state,id,part);
      }
      const p=part.pending,opts={retryKey:p.key,identity:true,ifMatch:'"'+p.revision+'"'};
      let ack;
      if(p.kind==="attachment"){
        const doc=slots.attachment[part.docs.length],{data,requiresExact}=await archivedOriginal(zip,doc,pair.record.item.name);
        need(exactOriginals||!requiresExact,t("backupCore.exact-destination-upgrade"));
        const form=new FormData();form.set("file",new Blob([data],{type:doc.mime}),doc.name);
        ack=await api("POST","/api/items/"+id+"/attachments",form,{...opts,...exactOptions(exactOriginals,doc.name)});
      }else if(p.kind==="event"){
        const event=slots.event[part.events.length],docs=new Map(part.docs),attachment_ids=event.attachment_refs.map(ref=>docs.get(ref));
        need(attachment_ids.every(ID),identityError());
        ack=await api("POST","/api/items/"+id+"/events",{...project(event,EVENT),attachment_ids},{...opts,...exactOptions(eventRequiresExact(event))});
      }else{
        const action=slots.action[part.actions.length],events=new Map(part.events);
        const mapped=ref=>ref===null?null:events.get(ref);
        const source_event_id=mapped(action.source_event_ref),completion_event_id=mapped(action.completion_event_ref);
        need((source_event_id===null||ID(source_event_id))&&(completion_event_id===null||ID(completion_event_id)),identityError());
        ack=await api("POST","/api/items/"+id+"/actions",{...project(action,ACTION),source_event_id,completion_event_id},opts);
      }
      const target=p.kind==="attachment"?part.docs:p.kind==="event"?part.events:part.actions;
      need(keys(ack,["accepted","item_id","entry_id","updated_at","replayed"])&&ack.accepted===true&&ack.item_id===id&&
        ID(ack.entry_id)&&!target.some(x=>x[1]===ack.entry_id)&&typeof ack.replayed==="boolean"&&validReceiptStamp(ack.updated_at)&&
        ack.updated_at!==p.revision,t("backupCore.restore-acknowledgement-incomplete"));
      target.push([p.ref,ack.entry_id]);part.revision=ack.updated_at;part.pending=null;store.writeItem(state,id,part);
      if(retry)await verifyIdentityPart(api,id,pair,part);
      onProgress(done,summary.items,t(p.kind==="attachment"?"backupCore.restoring-original-documents":p.kind==="event"?"backupCore.restoring-history-entries":"backupCore.restoring-actions"));
    }
    await verifyIdentityPart(api,id,pair,part,true);
    onProgress(++done,summary.items,t("backupCore.verifying-restored-items"));await pause();
  }
  const verified=[];
  for(const [i,g] of groups.entries())for(const [j,pair] of g.entries()){
    const id=state.batches[i].ids[j],part=await identityPart(state,id,state.batches[i].revisions[j],pair.record,store);
    verified.push(await verifyIdentityPart(api,id,pair,part,true));
  }
  const finalRows=(await readList()).items;
  need(setEqual(idSet(finalRows),known)&&stamp(finalRows,actions)===stamp(verified,actions),changedIdentity());
  store.clear();return summary;
}
