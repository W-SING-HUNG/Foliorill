// Private relationships always identify an original and a record by stored IDs.
import {t,tn,locale,formatCivilDate} from "./locale.js";
import {esc} from "./showcase/files.js";
import {recordKindLabel,matchingRecords} from "./event-search-core.js";
import {attachmentDuplicates,attachmentDuplicateLabel} from "./material-lookup.js";
import {mountReceiptReader} from "./receipt-reader.js";
const h=(key,args={})=>esc(t("relationships."+key,args));
const count=(key,n)=>esc(tn("relationships."+key,n));
const PAGE=4;
const filesOf=item=>item?.attachments||[];
const eventsOf=item=>item?.events||[];
const idsOf=event=>Array.isArray(event?.attachment_ids)?event.attachment_ids:[];
export const normalizedLinks=ids=>JSON.stringify([...new Set(Array.isArray(ids)?ids:[])].sort());
export function relationshipResponse(item){
  // Match the private item protocol's bounded record and original sets.
  if(!Array.isArray(item?.attachments)||item.attachments.length>12||!Array.isArray(item?.events)||item.events.length>500)return false;
  const validId=id=>typeof id==="string"&&/^[0-9a-f]{32}$/.test(id);
  const files=new Set(item.attachments.map(file=>file?.id)),events=new Set(item.events.map(event=>event?.id));
  return files.size===item.attachments.length&&events.size===item.events.length&&[...files,...events].every(validId)&&
    item.events.every(event=>Array.isArray(event?.attachment_ids)&&event.attachment_ids.length<=12&&
      new Set(event.attachment_ids).size===event.attachment_ids.length&&event.attachment_ids.every(id=>files.has(id)));
}
export const linkedFiles=(item,event)=>{
  const ids=new Set(idsOf(event));
  return filesOf(item).filter(file=>ids.has(file.id));
};
export const linkedRecords=(item,id)=>eventsOf(item).filter(event=>idsOf(event).includes(id)).slice().sort((a,b)=>String(b.date).localeCompare(String(a.date)));
const filePath=(item,id)=>"/api/items/"+encodeURIComponent(item.id)+"/attachments/"+encodeURIComponent(id);
const image=file=>["image/png","image/jpeg","image/webp"].includes(file.mime);
const bytes=n=>n<1024?n+" B":n<1024*1024?(n/1024).toFixed(1)+" KB":(n/(1024*1024)).toFixed(1)+" MB";
const identity=(file,groups)=>[file.name,attachmentDuplicateLabel(groups.get(file.id))].filter(Boolean).join(locale()==="en"?", ":"，");
function fileInfo(file,groups){
  const tag=attachmentDuplicateLabel(groups.get(file.id));
  return '<span class="rel-item-copy"><strong>'+esc(file.name)+'</strong><span class="rel-badge-line">'+
    (tag?'<span class="file-duplicate">'+esc(tag)+'</span>':'')+'<small>'+esc(bytes(file.size))+'</small></span></span>';
}
function fileAction(item,file,groups,event){
  const label=t(image(file)?"relationships.view":"relationships.checkPdf"),access=[label,identity(file,groups)].join(locale()==="en"?", ":"，");
  return image(file)?'<button type="button" class="btn rel-btn" data-act="preview-linked-file" data-rel-owner="'+esc(event.id)+'" data-id="'+esc(file.id)+'" aria-label="'+esc(access)+'">'+esc(label)+'</button>':
    '<button type="button" class="btn rel-btn" data-rel-download="'+esc(file.id)+'" data-rel-owner="'+esc(event.id)+'" aria-label="'+esc(access)+'">'+esc(label)+'</button>';
}
export function eventRelationships(item,event){
  const files=linkedFiles(item,event);
  if(!files.length)return "";
  const groups=attachmentDuplicates(filesOf(item));
  return '<details class="rel-disclosure" data-rel-event="'+esc(event.id)+'"><summary>'+count("files",files.length)+'</summary><div class="rel-content"><ul class="rel-list">'+
    files.map(file=>'<li class="rel-line">'+fileInfo(file,groups)+fileAction(item,file,groups,event)+'</li>').join("")+
    '</ul><button type="button" class="btn rel-btn rel-edit" data-act="edit-event-links" data-id="'+esc(event.id)+'" data-rel-edit>'+h("edit")+'</button></div></details>';
}
function recordLine(record,jump){
  return '<li class="rel-line"><span class="rel-item-copy"><small>'+esc(formatCivilDate(record.date,record.date)+" · "+recordKindLabel(record.kind))+'</small><strong>'+esc(record.title)+'</strong></span>'+
    (jump?'<button type="button" class="btn rel-btn" data-rel-jump-event="'+esc(record.id)+'">'+h("recordView")+'</button>':"")+'</li>';
}
function pageResult(item,id,page,jump,query){
  const all=linkedRecords(item,id),records=matchingRecords(all,{query}),pages=Math.max(1,Math.ceil(records.length/PAGE));
  page=Math.max(0,Math.min(pages-1,Math.trunc(Number(page)||0)));
  const start=page*PAGE,end=Math.min(records.length,start+PAGE),showRange=all.length>PAGE||Boolean(query);
  return {page,html:(records.length?'<ul class="rel-list">'+records.slice(start,end).map(r=>recordLine(r,jump)).join("")+'</ul>':showRange?"":'<p class="rel-help">'+h("noMatches")+'</p>')+
    (showRange?'<p class="rel-range" aria-live="polite">'+(records.length?h("range",{start:start+1,end,total:records.length}):h("noMatches"))+
      (records.length!==all.length?' · '+h("allRecords",{total:all.length}):"")+'</p>':"")+
    (pages>1?'<div class="rel-pager"><button type="button" class="btn rel-btn" data-rel-page="'+(page-1)+'"'+(!page?" disabled":"")+'>'+h("previous")+'</button>'+
      '<button type="button" class="btn rel-btn" data-rel-page="'+(page+1)+'"'+(page===pages-1?" disabled":"")+'>'+h("next")+'</button></div>':'')};
}
export function recordPage(item,id,page=0,jump=true,query=""){
  const result=pageResult(item,id,page,jump,query),searchable=linkedRecords(item,id).length>PAGE||Boolean(query);
  return '<div class="rel-record-page" data-rel-records="'+esc(id)+'" data-rel-current="'+result.page+'" data-rel-jump="'+String(jump)+'">'+
    (searchable?'<label class="rel-search"><span>'+h("search")+'</span><input type="search" form="relation-lookup-only" data-rel-filter maxlength="180" value="'+esc(query)+'" placeholder="'+h("searchPlaceholder")+'"></label>':"")+
    '<div data-rel-results>'+result.html+'</div></div>';
}
export function fileRelationships(item,file){
  const records=linkedRecords(item,file.id);
  return records.length?'<details class="rel-disclosure" data-rel-reverse="'+esc(file.id)+'"><summary>'+count("records",records.length)+'</summary><div class="rel-content">'+recordPage(item,file.id)+'</div></details>':"";
}
export function deleteRelationshipImpact(item,id,file){
  const records=file?linkedRecords(item,id):[],event=file?null:eventsOf(item).find(e=>e.id===id),links=file?records.length:linkedFiles(item,event).length;
  if(!links)return "";
  return '<aside class="rel-deletion" data-rel-delete-impact><strong>'+h(file?"deleteFileTitle":"deleteEventTitle")+'</strong><p>'+
    count(file?"deleteFileBody":"deleteEventBody",links)+'</p>'+(file?recordPage(item,id,0,false):"")+'</aside>';
}
export function bindRelationshipPaging(root,getItem,onLayout=()=>{}){
  function render(current,page){
    const item=getItem();
    if(!current||!item)return;
    const query=current.querySelector("[data-rel-filter]")?.value||"";
    const result=pageResult(item,current.dataset.relRecords,page,current.dataset.relJump==="true",query);
    current.dataset.relCurrent=String(result.page);
    current.querySelector("[data-rel-results]").innerHTML=result.html;
    onLayout();
  }
  root.addEventListener("input",event=>{
    if(event.target.matches?.("[data-rel-filter]")&&!event.isComposing)render(event.target.closest("[data-rel-records]"),0);
  });
  root.addEventListener("compositionend",event=>{
    if(event.target.matches?.("[data-rel-filter]"))render(event.target.closest("[data-rel-records]"),0);
  });
  root.addEventListener("keydown",event=>{
    if(event.target.matches?.("[data-rel-filter]")&&event.key==="Enter"&&!event.isComposing&&event.keyCode!==229)event.preventDefault();
  });
  root.addEventListener("click",event=>{
    const button=event.target.closest("[data-rel-page]");
    if(!button||button.disabled)return;
    const current=button.closest("[data-rel-records]");
    if(!current||!getItem())return;
    const requested=Number(button.dataset.relPage),direction=requested>Number(current.dataset.relCurrent);
    render(current,requested);
    const focus=current.querySelector(direction?'[data-rel-page]:last-child:not(:disabled)':'[data-rel-page]:first-child:not(:disabled)')||
      current.querySelector("[data-rel-page]:not(:disabled)")||current;
    if(focus===current)focus.tabIndex=-1;
    focus.focus({preventScroll:true});
    const box=focus.getBoundingClientRect();
    if(box.top<0||box.bottom>innerHeight)focus.scrollIntoView({block:"nearest",behavior:"instant"});
  });
}
const selectionCount=(selected,total)=>h("selected",{count:selected.length,total});
function choiceRow(item,file,groups,selected,missing=false){
  const label=identity(file,groups),check=h("checkPdf"),view=h("view");
  return '<div class="rel-choice-row" data-rel-choice="'+esc(file.id)+'"'+(missing?' data-rel-missing':'')+'><label class="rel-choice"><input type="checkbox" name="attachment_ids" value="'+esc(file.id)+'"'+(selected.has(file.id)?" checked":"")+'>'+
    fileInfo(file,groups)+(missing?'<small class="rel-missing-text">'+h("missingOriginal")+'</small>':'')+'</label>'+
    (!missing?(image(file)?
    '<button type="button" class="btn rel-btn" data-rel-inline-view="'+esc(file.id)+'" aria-expanded="false" aria-controls="rel-preview-'+esc(file.id)+'" aria-label="'+esc(t("relationships.view")+", "+label)+'">'+view+'</button><div class="rel-inline-preview reader-host" id="rel-preview-'+esc(file.id)+'" hidden></div>':
    '<button type="button" class="btn rel-btn" data-rel-check="'+esc(file.id)+'" aria-label="'+esc(t("relationships.checkPdf")+", "+label)+'">'+check+'</button>'):"")+'</div>';
}
function pickerRows(item,selected,known){
  const files=filesOf(item),groups=attachmentDuplicates(files),available=new Set(files.map(f=>f.id));
  const gone=[...selected].filter(id=>!available.has(id)).map(id=>known.get(id)||{id,name:t("relationships.missingOriginal"),size:0});
  return files.map(f=>choiceRow(item,f,groups,selected)).join("")+gone.map(f=>choiceRow(item,f,attachmentDuplicates([...known.values()]),selected,true)).join("")+
    (!files.length&&!gone.length?'<p class="rel-help">'+h("noFiles")+'</p>':"");
}
export function relationshipPicker(item,event){
  const selected=new Set(idsOf(event)),known=new Map(filesOf(item).map(f=>[f.id,f]));
  return '<fieldset class="rel-picker"><legend>'+h("label")+' <span>'+h("optional")+'</span></legend><details class="rel-disclosure" id="relation-picker"><summary><span data-rel-count aria-live="polite">'+selectionCount([...selected],filesOf(item).length)+'</span></summary><div class="rel-content"><p class="rel-help">'+h("help")+'</p><p class="rel-warning" data-rel-warning role="status" hidden></p><div data-rel-options>'+
    pickerRows(item,selected,known)+'</div><p data-rel-feedback class="rel-help" role="status" hidden></p></div></details></fieldset>';
}
export function mountRelationshipPicker(form,{item,api,active,safeError}){
  const root=form.querySelector("#relation-picker");
  if(!root)return null;
  const control=new AbortController(),{signal}=control;
  const known=new Map(filesOf(item).map(f=>[f.id,f]));
  let busy=new Map(),preview=null;
  const selected=()=>[...root.querySelectorAll('input[name="attachment_ids"]:checked')].map(n=>n.value);
  const feedback=(text,error=false)=>{const n=root.querySelector("[data-rel-feedback]");n.textContent=text;n.hidden=!text;n.classList.toggle("rel-error",error);};
  const missing=()=>selected().filter(id=>!filesOf(item).some(f=>f.id===id));
  function sync(){
    root.querySelector("[data-rel-count]").textContent=t("relationships.selected",{count:selected().filter(id=>!missing().includes(id)).length,total:filesOf(item).length});
    const warning=root.querySelector("[data-rel-warning]"),gone=missing();
    warning.hidden=!gone.length;warning.textContent=gone.length?t("relationships.reviewMissing"):"";
  }
  function closePreview(){
    if(!preview)return;
    preview.abort.abort();preview.reader.destroy();
    if(preview.url)URL.revokeObjectURL(preview.url);
    preview.host.hidden=true;preview.host.replaceChildren();
    preview.button.setAttribute("aria-expanded","false");
    preview.button.textContent=t("relationships.view");preview.button.setAttribute("aria-label",preview.openLabel);
    preview=null;
  }
  function stopRequests(){
    closePreview();
    for(const entry of busy.values())entry.abort();
    busy.clear();feedback("");
  }
  root.addEventListener("change",event=>{
    if(!event.target.matches('input[name="attachment_ids"]'))return;
    sync();
  },{signal});
  let expandIntent=false;
  root.querySelector("summary").addEventListener("click",()=>{expandIntent=!root.open;},{signal});
  root.addEventListener("toggle",event=>{
    if(event.target!==root)return;
    if(!root.open){closePreview();expandIntent=false;return;}
    if(expandIntent){
      const body=root.closest(".dbody"),first=root.querySelector(".rel-choice-row"),summary=root.querySelector("summary");
      if(body&&first&&summary&&first.getBoundingClientRect().top+44>body.getBoundingClientRect().bottom){
        body.scrollTop+=summary.getBoundingClientRect().top-body.getBoundingClientRect().top-8;
      }
    }
    expandIntent=false;
  },{signal});
  root.addEventListener("click",async event=>{
    const b=event.target.closest("[data-rel-inline-view],[data-rel-check]");
    if(!b||!active())return;
    const id=b.dataset.relInlineView||b.dataset.relCheck,file=filesOf(item).find(f=>f.id===id);
    if(!file)return;
    if(b.hasAttribute("data-rel-inline-view")){
      if(preview?.button===b){closePreview();return;}
      closePreview();
      const host=document.getElementById(b.getAttribute("aria-controls"));
      if(!host)return;
      const openLabel=b.getAttribute("aria-label");
      host.hidden=false;b.setAttribute("aria-expanded","true");b.textContent=t("relationships.closePreview");
      b.setAttribute("aria-label",t("relationships.closePreview")+", "+identity(file,attachmentDuplicates(filesOf(item))));
      const reader=mountReceiptReader(host),abort=new AbortController(),entry={button:b,host,reader,abort,url:null,openLabel};
      preview=entry;
      try{
        const blob=await api(filePath(item,id),{download:"image",headers:{Accept:file.mime},signal:abort.signal});
        if(preview!==entry||!active())return;
        entry.url=URL.createObjectURL(blob);reader.show(entry.url,identity(file,attachmentDuplicates(filesOf(item))));
      }catch(error){if(preview===entry&&active())reader.fail(safeError(error));}
      return;
    }
    if(busy.has(id))return;
    const abort=new AbortController();busy.set(id,abort);b.setAttribute("aria-busy","true");feedback(t("relationships.openingPdf"));
    try{
      const blob=await api(filePath(item,id),{download:"pdf",headers:{Accept:file.mime},signal:abort.signal});
      if(!active()||busy.get(id)!==abort)return;
      const groups=attachmentDuplicates(filesOf(item)),group=groups.get(id),url=URL.createObjectURL(blob),a=document.createElement("a");
      a.href=url;a.download=(group?group.number+"-":"")+file.name;form.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1500);
      feedback(t("relationships.pdfReady"));
    }catch(error){if(active()&&busy.get(id)===abort)feedback(safeError(error),true);}
    finally{if(busy.get(id)===abort)busy.delete(id);b.removeAttribute("aria-busy");}
  },{signal});
  return {selected,missing,refresh(fresh){
    const chosen=new Set(selected()),focused=document.activeElement,focusId=focused?.closest("[data-rel-choice]")?.dataset.relChoice;
    stopRequests();item=fresh;for(const file of filesOf(item))known.set(file.id,file);
    root.querySelector("[data-rel-options]").innerHTML=pickerRows(item,chosen,known);sync();
    if(missing().length){root.open=true;const w=root.querySelector("[data-rel-warning]");w.tabIndex=-1;w.focus({preventScroll:true});w.scrollIntoView({block:"nearest"});}
    else if(focusId){[...root.querySelectorAll("input")].find(n=>n.value===focusId)?.focus({preventScroll:true});}
    return !missing().length;
  },describe(ids,latest){
    const docs=filesOf(latest),groups=attachmentDuplicates(docs),oldGroups=attachmentDuplicates([...known.values()]);
    return (Array.isArray(ids)?ids:[]).map(id=>{const f=docs.find(file=>file.id===id);return f?identity(f,groups):known.has(id)?identity(known.get(id),oldGroups)+" ("+t("relationships.missingOriginal")+")":t("relationships.missingOriginal");}).join("\n");
  },dispose(){control.abort();stopRequests();}};
}
export async function checkLinkedPdf(item,id,api,active,signal){
  const file=filesOf(item).find(f=>f.id===id&&f.mime==="application/pdf");
  if(!file)return;
  const blob=await api(filePath(item,id),{download:"pdf",headers:{Accept:file.mime},signal});
  if(!active())return;
  const group=attachmentDuplicates(filesOf(item)).get(id),url=URL.createObjectURL(blob),a=document.createElement("a");
  a.href=url;a.download=(group?group.number+"-":"")+file.name;document.body.append(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(url),1500);
}
export function selectedRelationships(events,files){
  const numbers=new Map(files.map((f,index)=>[f.id,String(index+1).padStart(2,"0")]));
  const byEvent=new Map(events.map(event=>[event.id,files.filter(file=>idsOf(event).includes(file.id))]));
  return {numbers,byEvent,has:[...byEvent.values()].some(list=>list.length)};
}
