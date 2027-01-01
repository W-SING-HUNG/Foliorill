import { enter, cancelWithin } from "./motion-runtime.js";
import {t,sortText} from "./locale.js";
import {esc} from "./showcase/files.js";

import { RECORD_PAGE_SIZE, matchingRecords, eventKind, recordKindLabel, canonicalRecordKind } from "./event-search-core.js";
export { recordSearchState, recordKindLabel } from "./event-search-core.js";

export function mountRecordSearch(root,config) {
  if(!root)return {updateSelection:()=>{},updateRecords:()=>{}};
  let current=buildRecordSearch(root,config);
  return {
    updateSelection:()=>current.updateSelection(),
    updateRecords(records){
      config={...config,records};
      if(!current.updateRecords(records))current=buildRecordSearch(root,config);
    },
  };
}
function buildRecordSearch(root,{records,state,renderRows,selected,onLayout=()=>{},locked=()=>false}) {
  const kinds=()=>[...new Set(records.map(eventKind))].sort((a,b)=>sortText(recordKindLabel(a),recordKindLabel(b)));
  const searchable=records.length>RECORD_PAGE_SIZE || Boolean(state.query || state.kind);
  const results=document.createElement("div");
  results.className="record-search-results";
  let total=records.length;
  if (!searchable) {
    state.page=0;
    results.innerHTML=renderRows(records);
    root.replaceChildren(results);
    return {updateSelection:()=>{},updateRecords(fresh){
      if(fresh.length>RECORD_PAGE_SIZE)return false;
      const expanded=expandedNotes(results);
      results.innerHTML=renderRows(fresh);restoreNotes(results,expanded);
      onLayout();return true;
    }};
  }
  root.innerHTML='<div class="record-search-controls" role="search" aria-label="'+esc(t("record.filters"))+'">'+
    '<label><span>'+esc(t("record.search"))+'</span><input aria-label="'+esc(t("record.search"))+'" type="search" maxlength="180" placeholder="'+esc(t("record.placeholder"))+'"></label>'+
    '<label><span>'+esc(t("record.type"))+'</span><select aria-label="'+esc(t("record.type"))+'"></select></label></div>'+
    '<div class="record-search-meta"><p class="record-search-status" role="status" aria-live="polite" tabindex="-1"></p>'+
    '<button type="button" class="btn btn-quiet record-search-clear" hidden>'+esc(t("record.clear"))+'</button></div>';
  root.append(results);
  const footer=document.createElement("div");
  footer.className="record-search-pages";
  footer.innerHTML='<button type="button" class="btn" data-record-page="-1">'+esc(t("record.previous"))+'</button><span></span><button type="button" class="btn" data-record-page="1">'+esc(t("record.next"))+'</button>';
  root.append(footer);
  const status=root.querySelector(".record-search-status"), search=root.querySelector("input"),
    selector=root.querySelector("select"), clear=root.querySelector(".record-search-clear"),
    previous=footer.querySelector('[data-record-page="-1"]'), next=footer.querySelector('[data-record-page="1"]');
  function fillKinds(){
    if(state.kind)state.kind=canonicalRecordKind(state.kind);
    const choices=kinds();
    // Keep the user's chosen type even if its last record was removed in
    // another session. An empty result is clearer than silently changing it.
    if(state.kind&&!choices.includes(state.kind))choices.push(state.kind);
    const values=Array.from(selector.options,o=>o.value);
    if(values.join('\u0000')!==['',...choices].join('\u0000'))selector.replaceChildren(new Option(t("record.all"),""),...choices.map(kind=>new Option(recordKindLabel(kind),kind)));
    for(const option of selector.options)option.textContent=option.value?recordKindLabel(option.value):t("record.all");
    selector.value=state.kind;
  }
  fillKinds();search.value=state.query;
  let visible=[], matched=0;
  function updateSelection() {
    const start=state.page*RECORD_PAGE_SIZE;
    const count=label=>{
      const part=document.createElement("span");
      part.className="record-search-count";
      part.textContent=label;
      return part;
    };
    status.replaceChildren();
    if (matched) status.append(count(t("record.range",{start:start+1,end:start+visible.length})),count(t("record.total",{count:matched})));
    else status.append(count(t("record.zero")));
    if(matched!==total)status.append(count(t("record.allCount",{count:total})));
    const chosen=selected?.();
    if (chosen) {
      const inside=visible.filter(record=>chosen.has(record.id)).length;
      const outside=chosen.size-inside;
      const selection=document.createElement("span");
      selection.className="record-search-selection";
      selection.append(count(t(outside?"record.selectedMore":"record.selected",{count:chosen.size})));
      if(outside)selection.append(count(t("record.outside",{count:outside})),document.createTextNode(t("record.outsidePage")));
      status.append(selection);
    }
  }
  function render(animate=false) {
    const matches=matchingRecords(records,state);
    matched=matches.length;
    const pages=Math.max(1,Math.ceil(matched/RECORD_PAGE_SIZE));
    state.page=Math.max(0,Math.min(state.page,pages-1));
    visible=matches.slice(state.page*RECORD_PAGE_SIZE,(state.page+1)*RECORD_PAGE_SIZE);
    const expanded=expandedNotes(results);
    cancelWithin(results);
    results.innerHTML=visible.length ? renderRows(visible) :
      '<p class="muted-empty record-search-empty">'+esc(t("record.empty"))+'</p>';
    restoreNotes(results,expanded);
    clear.hidden=!(state.query || state.kind);
    footer.hidden=pages<2;
    footer.querySelector("span").textContent=t("record.page",{page:state.page+1,pages});
    previous.disabled=state.page===0;
    next.disabled=state.page===pages-1;
    updateSelection();
    onLayout();
    if (animate && visible.length) enter(results,{distance:3,duration:185});
  }
  function update() {
    if (locked()) return;
    state.query=search.value;state.kind=selector.value;state.page=0;
    render();
  }
  search.addEventListener("input",update);
  selector.addEventListener("change",update);
  clear.addEventListener("click",()=>{
    if (locked()) return;
    search.value="";selector.value="";update();
    search.focus({preventScroll:true});
  });
  footer.addEventListener("click",event=>{
    const button=event.target.closest("[data-record-page]");
    if (!button || button.disabled || locked()) return;
    state.page+=Number(button.dataset.recordPage);
    render(true);
    status.focus({preventScroll:true});
    root.scrollIntoView({block:"start"});
  });
  render();
  return {updateSelection,updateRecords(fresh){
    records=fresh;total=fresh.length;fillKinds();render();return true;
  }};
}
function disclosureKey(node){
  const row=node.closest("[data-record-entry]");
  return row?JSON.stringify([row.dataset.recordEntry,node.matches("[data-rel-event]")?"relationships":"notes"]):"";
}
function expandedNotes(root){return new Set(Array.from(root.querySelectorAll('[data-record-entry] details[open]'),disclosureKey));}
function restoreNotes(root,expanded){
  for(const node of root.querySelectorAll('[data-record-entry] details'))if(expanded.has(disclosureKey(node)))node.open=true;
}
