import { t, region, formatCivilDate, timestampParts } from "./locale.js";
import { recordKindLabel } from "./event-search-core.js";
import { play, cancelWithin } from "./motion-runtime.js";
import { esc } from "./showcase/files.js";

const h = (key, args) => esc(t("materials."+key,args));
const fields = ["name","title","kind","notes"];
const types = ["all","attachment","event"];
const scopes = ["all","active","archived"];
const pageSize=30;

// The backend gives the group among all ready files of the same item. Detail
// already presents files in creation order, so its visible numbers match the
// same-name labels used when assembling a service packet.
const validDuplicate=value=>value===null||(
  typeof value==="object"&&Number.isSafeInteger(value.number)&&Number.isSafeInteger(value.total)&&
  value.total>1&&value.number>=1&&value.number<=value.total
);
export const attachmentDuplicateLabel=value=>value&&validDuplicate(value)?t("case.duplicate",value):"";
export function attachmentDuplicates(files){
  const total=new Map(),seen=new Map(),groups=new Map();
  for(const file of files)total.set(file.name,(total.get(file.name)||0)+1);
  for(const file of files){
    const count=total.get(file.name),number=(seen.get(file.name)||0)+1;
    seen.set(file.name,number);
    if(count>1)groups.set(file.id,{number,total:count});
  }
  return groups;
}

function modeButton(mode, label, active, cls="") {
  return '<button type="button" class="btn material-mode '+cls+'" data-material-mode="'+mode+'" aria-pressed="'+active+'">'+h(label)+'</button>';
}
export function materialScope(active) {
  return '<div class="material-scope" role="group" aria-label="'+h("searchScope")+'">'+
    modeButton("collection","collection",!active)+modeButton("materials","archive",active)+'</div>';
}
export function localMaterialScope(available) {
  return available ? '<div id="material-scope" class="material-scope"><button type="button" class="btn material-find" data-material-mode="materials">'+h("find")+'</button></div>' : "";
}
export function materialEntry(available) {
  return available ? '<button type="button" class="btn material-empty-link" data-material-mode="materials">'+h("searchArchive")+'</button>' : "";
}
const option=(value,label,chosen)=>'<option value="'+value+'"'+(chosen===value?" selected":"")+'>'+h(label)+'</option>';
const stableMatch = match => ({
  type:match.type,id:match.id,item:match.item,label:match.label,
  date:match.date,kind:match.kind,mime:match.mime,size:match.size,created_at:match.created_at,
  duplicate:match.duplicate?{number:match.duplicate.number,total:match.duplicate.total}:null,
  matched_fields:fields.filter(field=>match.matched_fields?.includes(field)),
});
const validMatch = match => Boolean(match && types.slice(1).includes(match.type) &&
  typeof match.id==="string" && typeof match.label==="string" &&
  match.item && typeof match.item.id==="string" && typeof match.item.name==="string" &&
  validDuplicate(match.duplicate) && (match.type==="attachment"||match.duplicate===null));

export function createMaterialLookup({request,current,notifyView,icon,versionFor=()=>null}) {
  let active=false,draft="",submitted="",type="all",scope="all",offset=0,next=null,matches=[],
    state="idle",controller=null,invalidated=false;
  function retire() {
    controller?.abort();
    controller=null;
    if(state==="loading")state="idle";
  }
  function reset() {
    retire(); matches=[]; submitted="";offset=0;next=null;invalidated=false;
    state="idle";type="all";scope="all";draft="";active=false;
  }
  function edit(value) {
    if(draft===value)return;
    retire();draft=value;submitted="";matches=[];offset=0;next=null;state="idle";invalidated=false;
    notifyView(false);
  }
  function choose(value,kind) {
    if(kind==="type"&&types.includes(value))type=value;
    else if(kind==="scope"&&scopes.includes(value))scope=value;
    else return;
    if(submitted&&submitted===draft.trim())void search(0);
    else notifyView(false);
  }
  async function search(page=0) {
    if(!active)return;
    retire();
    const query=draft.trim();
    submitted=query;offset=page;next=null;matches=[];invalidated=false;
    if(!query){state="idle";notifyView(false);return;}
    if([...query].length>180||query.split(/\s+/u).length>6||/[\x00-\x1f\x7f]/.test(query)){
      state="invalid";notifyView(false);return;
    }
    const ticket=new AbortController();controller=ticket;
    const stillCurrent=current();
    const valid=()=>controller===ticket&&!ticket.signal.aborted&&active&&stillCurrent();
    state="loading";notifyView(false);
    try {
      const reply=await request({query,type,scope,offset:page},ticket.signal);
      if(!valid())return;
      if(!Array.isArray(reply.matches)||reply.matches.length>pageSize||!reply.matches.every(validMatch)||
        !(reply.next_offset===null||Number.isInteger(reply.next_offset)&&reply.next_offset===page+pageSize))throw Error("Invalid material response");
      matches=reply.matches.map(row=>({...stableMatch(row),observedVersion:row.item.updated_at||versionFor(row.item.id)}));
      next=reply.next_offset;
      state="ready";notifyView(true);
    } catch {
      if(!valid())return;
      state="error";notifyView(false);
    } finally {
      if(controller===ticket)controller=null;
    }
  }
  function enter(value) {
    reset();active=true;draft=value;
  }
  function page(direction) {
    if(state!=="ready"||invalidated)return;
    const target=direction==="next"?next:offset-pageSize;
    if(target===null||target<0)return;
    return search(target);
  }
  function invalidateItem(id) {
    matches=matches.filter(row=>row.item.id!==id);
    invalidated=true;
  }
  function resultMarkup(row) {
    const item=row.item;
    const meta=[item.brand,item.model,item.merchant,formatCivilDate(item.purchased_on,"")].filter(Boolean).map(esc).join(" · ");
    const duplicate=attachmentDuplicateLabel(row.duplicate);
    const stamp=timestampParts(row.created_at,region(),duplicate?"short":"long");
    const added=stamp?'<span class="material-uploaded">'+h("addedToLibrary")+' <time datetime="'+esc(stamp.iso)+'">'+esc(duplicate?stamp.full:stamp.day)+'</time></span>':"";
    const recordMeta=row.type==="event"?[recordKindLabel(row.kind),formatCivilDate(row.date,"")].filter(Boolean).map(esc).join(" · "):
      [added,Number.isFinite(row.size)?esc(row.size>=1048576?(row.size/1048576).toFixed(1)+" MB":Math.ceil(row.size/1024)+" KB"):""].filter(Boolean).join(" · ");
    const typeLabel=row.type==="event"?"history":"file";
    const kicker=duplicate?
      '<span class="material-result-kicker material-duplicate-kicker"><span>'+h(typeLabel)+'</span><span class="material-duplicate">'+esc(duplicate)+'</span></span>'+
      (recordMeta?'<span class="material-record-meta">'+recordMeta+'</span>':""):
      '<span class="material-result-kicker">'+h(typeLabel)+(recordMeta?' <span class="material-record-meta"> · '+recordMeta+'</span>':"")+'</span>';
    const reason=row.matched_fields.map(field=>h("match."+field)).join(" · ");
    return '<li><button type="button" class="material-result" data-material-result="'+esc(row.id)+'" data-material-type="'+row.type+'">'+
      '<span class="material-result-symbol '+row.type+'">'+icon(row.type==="event"?"history":"doc")+'</span>'+
      '<span class="material-result-copy">'+kicker+
      '<strong class="material-result-title">'+esc(row.label)+'</strong><span class="material-owner"><span>'+icon("box")+esc(item.name)+'</span>'+
      (item.archived_at?'<span class="material-archived">'+h("archived")+'</span>':"")+'</span>'+
      (meta?'<span class="material-owner-meta">'+meta+'</span>':"")+
      (reason?'<span class="material-match">'+h("matchedBy",{fields:reason})+'</span>':"")+'</span><span class="material-result-arrow">'+icon("go")+'</span></button></li>';
  }
  function statusText() {
    if(state==="loading")return h("loading");
    if(state==="error")return h("error");
    if(state==="idle")return h("prompt");
    if(state==="invalid")return h("invalid");
    if(invalidated)return h("resultsOutdated",{count:matches.length});
    if(!matches.length)return invalidated?h("resultChanged"):h("empty");
    return h("shown",{start:offset+1,end:offset+matches.length})+(next!==null?" · "+h("moreAvailable"):"");
  }
  function resultsMarkup() {
    return '<div class="material-result-head"><h2>'+h("results")+'</h2><p id="material-status" role="status" aria-live="polite" tabindex="-1">'+statusText()+'</p></div>'+
      (invalidated?'<p class="material-notice" role="status">'+h("resultChanged")+'</p>':"")+
      (state==="ready"&&matches.length?'<ol class="material-result-list">'+matches.map(resultMarkup).join("")+'</ol>':"")+
      (state==="loading"?'<div class="material-state" aria-hidden="true"><span class="busy-dot"></span>'+h("checking")+'</div>':"")+
      (state==="idle"?'<div class="material-state">'+icon("search")+'<p>'+h("examples")+'</p></div>':"")+
      (state==="ready"&&!matches.length?'<div class="material-state">'+icon("search")+'<p>'+h("tryOther")+'</p></div>':"")+
      (state==="error"||invalidated?'<button type="button" class="btn" data-material-retry>'+h("retry")+'</button>':"")+
      (state==="ready"&&!invalidated&&(offset>0||next!==null)?'<div class="material-pagination">'+
        '<button type="button" class="btn" data-material-page="prev"'+(offset===0?" disabled":"")+'>'+h("previous")+'</button>'+
        '<span>'+h("page",{page:Math.floor(offset/pageSize)+1})+'</span>'+
        '<button type="button" class="btn" data-material-page="next"'+(next===null?" disabled":"")+'>'+h("next")+'</button></div>':"");
  }
  function markup() {
    return '<div class="material-lookup" aria-label="'+h("archive")+'">'+materialScope(true)+
      '<form id="material-form" role="search" aria-label="'+h("archive")+'" autocomplete="off">'+
      '<label for="q" class="material-query-label">'+h("queryLabel")+'</label><div class="material-query-row"><label class="searchbox">'+icon("search")+
      '<input type="search" id="q" name="query" value="'+esc(draft)+'" maxlength="180" aria-label="'+h("queryLabel")+'" placeholder="'+h("placeholder")+'" autocomplete="off"></label>'+
      '<button type="submit" class="btn btn-primary" data-material-submit>'+icon("search")+'<span>'+h("submit")+'</span></button></div>'+
      '<p class="material-help">'+h("description")+'</p>'+
      '<div class="material-selects"><label><span>'+h("typeLabel")+'</span><select id="material-type">'+types.map(v=>option(v,"type."+v,type)).join("")+'</select></label>'+
      '<label><span>'+h("statusLabel")+'</span><select id="material-archive">'+scopes.map(v=>option(v,"scope."+v,scope)).join("")+'</select></label></div></form>'+
      '<section id="material-results" aria-busy="'+(state==="loading")+'">'+resultsMarkup()+'</section></div>';
  }
  function redraw(root,animate=false) {
    if(!root)return;
    const previous=document.activeElement;
    const activeResult=previous?.closest("[data-material-result]");
    const activePage=previous?.closest("[data-material-page]");
    cancelWithin(root);
    root.innerHTML=resultsMarkup();
    root.setAttribute("aria-busy",String(state==="loading"));
    if(activeResult||activePage||previous?.id==="material-status")root.querySelector("#material-status")?.focus({preventScroll:true});
    if(animate)for(const [index,row] of [...root.querySelectorAll(".material-result-symbol")].slice(0,7).entries())
      play(row,[{opacity:.6,transform:"translateY(3px)"},{opacity:1,transform:"translateY(0)"}],{duration:210,delay:index*18,easing:"spring",spring:{visualDuration:.2,bounce:0}});
  }
  return {get active(){return active},get draft(){return draft},get submitted(){return submitted},
    enter,reset,retire,edit,choose,search,page,invalidateItem,markup,redraw,
    retry:()=>search(invalidated?0:offset),result:(type,id)=>matches.find(row=>row.type===type&&row.id===id)};
}
