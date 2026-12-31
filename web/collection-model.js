/** Pure collection decisions. Rendering and account I/O stay in the workbench. */
const dayMs=86400000;
export function localDay(now=new Date()) {
  return [now.getFullYear(),String(now.getMonth()+1).padStart(2,"0"),String(now.getDate()).padStart(2,"0")].join("-");
}
function civilMs(value) {
  if (typeof value!=="string" || !/^\d{4}-\d\d-\d\d$/.test(value)) return null;
  const n=Date.parse(value+"T00:00:00Z");
  return Number.isFinite(n)&&new Date(n).toISOString().slice(0,10)===value?n:null;
}
export function days(value,today=localDay()) {
  const a=civilMs(value),b=civilMs(today);
  return a===null||b===null?null:Math.round((a-b)/dayMs);
}
export function limits(item,today=localDay()) {
  return [["return","退货",item.return_until],["warranty","保修",item.warranty_until]].flatMap(([key,label,date])=>{
    const d=days(date,today);return d===null?[]:[{key,label,date,d,item}];
  });
}
const byDate=(a,b)=>a.date.localeCompare(b.date)||String(a.item.name).localeCompare(String(b.item.name),"zh");
export function compareDeadlines(a,b) {
  if(!a||!b)return a?-1:b?1:0;
  if((a.d<0)!==(b.d<0))return a.d<0?1:-1;
  return a.d<0?byDate(b,a):byDate(a,b);
}
function firstDeadline(entries) {
  return entries.sort(compareDeadlines)[0];
}
export const best=(item,today=localDay())=>firstDeadline(limits(item,today));
export const attachmentN=item=>Number.isInteger(item.attachment_count)?item.attachment_count:(item.attachments||[]).length;
export const eventN=item=>Number.isInteger(item.event_count)?item.event_count:(item.events||[]).length;
export function scopeItems(items,scope="active") {
  return items.filter(item=>Boolean(item.archived_at)===(scope==="archived"));
}
export function categoryOptions(items,scope,language="zh-CN") {
  return [...new Set(scopeItems(items,scope).map(i=>i.category).filter(Boolean))].sort((a,b)=>String(a).localeCompare(String(b),language));
}
export const withinThirty=entry=>entry.d>=0&&entry.d<=30;
const searchKey=value=>String(value||"").normalize("NFKC").toLocaleLowerCase();
export const collectionQueryTerms=value=>searchKey(value).trim().split(/\s+/).filter(Boolean);
export function selectItems(items,{scope="active",filter="all",category="",query="",sort="recent"}={},today=localDay(),language="zh-CN") {
  const terms=collectionQueryTerms(query);
  const records=[];
  for(const item of scopeItems(items,scope)){
    if(category&&item.category!==category)continue;
    if(terms.length){
      const values=[item.name,item.brand,item.model,item.category,item.merchant].map(searchKey);
      if(!terms.every(term=>values.some(value=>value.includes(term))))continue;
    }
    const entries=filter==="soon"||filter==="none"||sort==="date"?limits(item,today):[];
    if(filter==="soon"&&!entries.some(withinThirty)||filter==="none"&&entries.length||
       filter==="files"&&attachmentN(item)===0||filter==="missing-files"&&attachmentN(item)>0)continue;
    records.push({item,deadline:sort==="date"?firstDeadline(entries):null});
  }
  if(sort==="name")records.sort((a,b)=>String(a.item.name).localeCompare(String(b.item.name),language));
  else if(sort==="date"&&scope==="active")records.sort((a,b)=>compareDeadlines(a.deadline,b.deadline));
  else records.sort((a,b)=>String(b.item.updated_at||"").localeCompare(String(a.item.updated_at||"")));
  return records.map(x=>x.item);
}
export function deadlineEntries(items,filter="all",today=localDay()) {
  return items.flatMap(i=>limits(i,today)).filter(x=>filter!=="soon"||withinThirty(x)).sort(compareDeadlines);
}
export function summary(items,today=localDay()) {
  const active=scopeItems(items);let near=0,files=0,missing=0,upcoming=null;
  for(const item of active){
    const n=attachmentN(item);files+=n;if(!n)missing++;
    const entries=limits(item,today);if(entries.some(withinThirty))near++;
    const first=entries.filter(x=>x.d>=0).sort(compareDeadlines)[0];
    if(first&&(!upcoming||compareDeadlines(first,upcoming)<0))upcoming=first;
  }
  return {active,archived:items.length-active.length,near,files,missing,upcoming};
}
const summaryFields=["id","name","category","brand","model","purchased_on","return_until","warranty_until","merchant","currency","price","created_at","updated_at","archived_at"];
// Detail responses omit counts but include the full related lists. Compare only
// the public shape of the owner's collection, not private note/serial bodies or
// property ordering; returning from a record alone must not trigger repaint.
export function collectionFingerprint(items) {
  return JSON.stringify([...items].sort((a,b)=>String(a.id).localeCompare(String(b.id))).map(i=>[
    ...summaryFields.map(key=>i[key]??null),attachmentN(i),eventN(i)
  ]));
}
