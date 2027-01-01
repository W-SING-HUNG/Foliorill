/** References to originals inside one offline ZIP. File numbers are local to that ZIP. */
import {message} from "./i18n.mjs";
const esc=s=>String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));

export function documentRefs(files,lang){
  return files.map((f,i)=>({...f,href:f.path.split("/").map(encodeURIComponent).join("/"),
    label:message("documents.report.file_ref",lang,{number:String(i+1).padStart(2,"0"),name:f.name})}));
}
export function selectedLinks(rows,files){
  const byEvent=new Map();
  for(const {event_id,attachment_id} of rows){
    if(!byEvent.has(event_id))byEvent.set(event_id,new Set());
    byEvent.get(event_id).add(attachment_id);
  }
  return new Map(Array.from(byEvent,([eid,ids])=>[eid,files.filter(f=>ids.has(f.id))]));
}
export const documentLink=(f,numbered)=>'<a href="'+esc(f.href)+'">'+esc(numbered?f.label:f.name)+'</a>';
export function linkedBlock(files,lang){
  if(!files?.length)return "";
  return '<div class="linked-files"><span>'+esc(message("documents.report.linked",lang))+'</span><ul>'+
    files.map(f=>"<li>"+documentLink(f,true)+"</li>").join("")+"</ul></div>";
}
export function relationshipIndex(links,files){
  const referenced=new Set(Array.from(links.values()).flatMap(docs=>docs.map(f=>f.id)));
  return {format:"foliorill.item-relationships.v1",
    events:Array.from(links,([id,docs])=>({id,attachment_ids:docs.map(f=>f.id)})).filter(e=>e.attachment_ids.length),
    attachments:files.filter(f=>referenced.has(f.id)).map(f=>({id:f.id,entry:f.path}))};
}
