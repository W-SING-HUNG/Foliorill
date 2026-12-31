import {t,tn,locale,region,localeHeaders,formatCivilDate,formatAmount,formatInstant,timestampParts,guardLocaleChange,onLocaleChange} from "./locale.js";
import { mountWorkspaceRail } from "./workspace-shell.js";
import { localDay, days, limits, best, attachmentN, scopeItems as scopedItems,
  categoryOptions as scopedCategories, selectItems, deadlineEntries as collectDeadlines,
  summary as inventorySummary, collectionFingerprint, collectionQueryTerms } from "./collection-model.js";
import { onAccountChange } from "./account-sync.js";
import { mountServiceSheet, forgetServiceDraft } from "./case-sheet.js";
import { play, enter, cancelWithin, cancelAll, reduced, stagger } from "./motion-runtime.js";
import { bindSerialLookup, serialDialog } from "./serial-lookup.js";
import { mountReceiptReader } from "./receipt-reader.js";
import { intakeContent, mountReceiptIntake } from "./receipt-intake.js";
import { itemEditorFields, mountItemEditor, readItemEditor } from "./item-editor.js";
import { mountRecordSearch, recordSearchState, recordKindLabel } from "./event-search.js";
import { canonicalRecordKind, RECORD_PAGE_SIZE } from "./event-search-core.js";
import { createMaterialLookup, localMaterialScope, materialEntry, attachmentDuplicates, attachmentDuplicateLabel } from "./material-lookup.js";
import { captureRecordView, restoreRecordView, recordFingerprint } from "./record-view.js";
mountWorkspaceRail("app");
let releaseServiceSheet = null;
let historyBrowse = null;
let activeRecordTransition = null;
function finishRecordTransition() {
  if (activeRecordTransition) {
    try {
      activeRecordTransition.skipTransition();
    } catch {}
    activeRecordTransition = null;
  }
  document.documentElement.classList.remove("record-transitioning");
  for (const art of document.querySelectorAll(".item-art")) {
    if (art.style.viewTransitionName === "record-image")
      art.style.removeProperty("view-transition-name");
  }
}
const main = document.querySelector("#main"),
  dialog = document.querySelector("#dialog"),
  dialogBody = document.querySelector("#dialog-body");
const S = {
  items: [],
  item: null,
  passes: [],
  filter: "all",
  scope: "active",
  archiveAvailable: false,
  attachmentIdempotency: false,
  creationIdempotency: false,
  eventIdempotency: false,
  passIdempotency: false,
  serialLookup: false,
  materialLookup: false,
  category: "",
  previousView: "cards",
  optionsOpen: false,
  query: "",
  sort: "recent",
  view: "cards",
  route: 0,
  ready: false,
  limit: 24,
  viewer: null,
  stale: false,
};
let listRevision=0, listRequest=null, refreshAfterDialog=false;
let recordRequest=null, recordRefreshAfterDialog=false, historyControls=null;
function retireRecordRead(){
  recordRequest?.controller.abort();
  recordRequest=null;
  recordRefreshAfterDialog=false;
}
// Small, interruptible native animations. DOM remains the authority for content and focus.
const motionOK = () => !reduced() && typeof HTMLElement.prototype.animate === "function";
const motionCurve = "cubic-bezier(.2,.8,.2,1)";
function animateOne(node, frames, milliseconds = 300, delay = 0) {
  if (!node || !motionOK()) return;
  play(node, frames, {duration: milliseconds, delay, easing: motionCurve});
}
function arrival(selector, max = 7) {
  if (!motionOK()) return;
  [...main.querySelectorAll(selector)].slice(0, max).forEach((node, index) => {
    if(node.matches(".item-card,.compact-row,.deadline-row")){
      const object=node.querySelector(".item-art .object");
      if(object)enter(object,{distance:3,duration:280,delay:index*18,scale:.92,spring:{visualDuration:.25,bounce:.04}});
      return;
    }
    animateOne(node,[{opacity:.75},{opacity:1}],240,index*18);
  });
}
const resultNodes = () => [
  ...main.querySelectorAll(".item-card,.deadline-row,.compact-row"),
];
const resultKind=node=>node.classList.contains("deadline-row")?"date":
  node.classList.contains("compact-row")?"compact":"card";
const resultKey = (node) =>
  node.classList.contains("deadline-row")
    ? "date:"+node.getAttribute("href")+":"+node.querySelector(".next-info")?.textContent
    : "item:"+node.getAttribute("href");

// Keep the reader's place in this tab only. Date rows can represent different
// deadlines for the same object, so the record ID alone is not a row identity.
let collectionPlace = null;
const sourceLinks = ".item-card,.compact-row,.deadline-row,.priority";
const sourceType = link => link.matches(".priority") ? "priority" : resultKind(link);
function rememberCollectionLink(link) {
  const rect = link.getBoundingClientRect();
  collectionPlace = {
    href: link.getAttribute("href"), type: sourceType(link), term: link.dataset.term || "",
    index:[...main.querySelectorAll(sourceLinks)].filter(n=>sourceType(n)===sourceType(link)).indexOf(link),
    at: (rect.top + rect.height / 2) / Math.max(1, innerHeight), scope: S.scope,
  };
}
main.addEventListener("click", event => {
  if (S.stale || S.item || event.defaultPrevented || event.button !== 0 ||
      event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  const link = event.target.closest(sourceLinks);
  if (link && main.contains(link)) rememberCollectionLink(link);
});
function restoreCollectionLink() {
  const mark = collectionPlace;
  collectionPlace = null;
  if (!mark) return false;
  const peers = mark.scope===S.scope ? [...main.querySelectorAll(sourceLinks)].filter(el=>sourceType(el)===mark.type):[];
  let link = peers.find(el=>el.getAttribute("href") === mark.href && (el.dataset.term || "") === mark.term);
  // A record removed by another session still has a meaningful reading place.
  if(!link&&mark.index>=0)link=peers[Math.min(mark.index,peers.length-1)];
  if (!link) {
    // The item may have been archived, deleted or filtered out during the visit.
    main.focus({preventScroll:true});
    window.scrollTo({top:0,behavior:"instant"});
    return true;
  }
  const r = link.getBoundingClientRect(), half = Math.min(innerHeight / 2, r.height / 2 + 8);
  const center = Math.max(half, Math.min(innerHeight - half, mark.at * innerHeight));
  window.scrollBy({top:r.top+r.height/2-center,behavior:"instant"});
  link.focus({preventScroll:true});
  play(link, [
    {boxShadow:"inset 0 0 0 2px #46745f"},
    {boxShadow:"inset 0 0 0 2px transparent"}
  ], {duration:680});
  return true;
}

function rememberResults() {
  if (!motionOK()) return null;
  const map=new Map(resultNodes().slice(0,16).map(node=>[
    resultKey(node),{rect:node.getBoundingClientRect(),kind:resultKind(node)}
  ]));
  cancelWithin(main.querySelector("#results"));
  return map;
}
function arrangeResults(previous) {
  if (!previous || !motionOK()) return;
  const nodes=resultNodes().slice(0,16),delay=stagger(18,{from:"first"});
  nodes.forEach((node,index)=>{
    const current=node.getBoundingClientRect(),old=previous.get(resultKey(node));
    if(current.bottom<0||current.top>innerHeight+80)return;
    const changedLayout=old&&old.kind!==resultKind(node);
    const dx=old?old.rect.left-current.left:0,dy=old?old.rect.top-current.top:4;
    if(old&&!changedLayout&&Math.abs(dx)+Math.abs(dy)<1)return;
    // Keep the actual clickable anchor stationary after every filter or view
    // change. The genuine item illustration conveys direction and identity
    // inside its own art frame; it never obstructs the next touch target.
    const object=node.querySelector(".item-art .object");
    if(object){
      const x=Math.max(-3,Math.min(3,dx)),y=Math.max(-3,Math.min(3,dy));
      play(object,[
        {transform:"translate("+x+"px,"+y+"px) scale("+(changedLayout ? .86 : .93)+")"},
        {transform:"translate(0,0) scale(1)"}
      ],{duration:300,delay:delay(index,nodes.length),easing:"spring",spring:{visualDuration:.27,bounce:.06}});
    }
    if(changedLayout||!old||!object)play(node,[
      {boxShadow:"inset 0 0 0 2px #98b69c7a"},
      {boxShadow:"inset 0 0 0 0px #98b69c00"}
    ],{duration:280,delay:delay(index,nodes.length),easing:motionCurve});
  });
}
function refreshResults(withMotion = false) {
  const previous = withMotion ? rememberResults() : null;
  const results = main.querySelector("#results");
  if (!results) return;
  results.innerHTML = resultSection();
  arrangeResults(previous);
}
const esc = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const P = {
  back: "m13 5-7 7 7 7",
  go: "m9 5 7 7-7 7",
  plus: "M12 4v16M4 12h16",
  search: "M20 20l-5-5 M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0",
  eye: "M2 12s4-6 10-6 10 6 10 6-4 6-10 6-10-6-10-6z M14.5 12a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0",
  adjust: "M4 6h16M4 12h16M4 18h16 M8 3v6M16 9v6M10 15v6",
  box: "m12 3 9 5-9 5-9-5 9-5Zm9 5v9l-9 5-9-5V8m9 5v9",
  calendar: "M5 6h14a1 1 0 0 1 1 1v13H4V7a1 1 0 0 1 1-1Zm2-3v6m10-6v6M4 11h16",
  clip: "M8 13l6-6a3 3 0 0 1 4 4l-8 8a5 5 0 0 1-7-7l8-8M7 15l7-7",
  doc: "M7 3h8l4 4v14H5V3h2Zm8 0v5h4M9 12h6m-6 4h6",
  edit: "m4 16 11-11 4 4L8 20l-5 1 1-5Zm9-9 4 4",
  share:
    "m8 12 8-5m-8 6 8 5M7 9a3 3 0 1 1-.1 0m11-7a3 3 0 1 1-.1 0m0 14a3 3 0 1 1-.1 0",
  history: "M4 6v5h5M4 11a8 8 0 1 1 2 7m6-11v5l3 2",
  down: "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
  trash: "M3 7h18M8 7V4h8v3m-11 0 1 14h12l1-14m-9 4v6m4-6v6",
  x: "m6 6 12 12m0-12L6 18",
  link: "m10 14 4-4m-3-3 2-2a4 4 0 0 1 6 6l-3 3m-3 3-2 2a4 4 0 0 1-6-6l3-3",
  copy: "M8 8h12v13H8V8Zm8-3V3H4v14h1",
  tag: "m3 4 8 0 10 10-8 8L3 12V4Zm5 3a1 1 0 1 1-.1 0",
  lock: "M5 10h14v11H5V10Zm3 0V6a4 4 0 1 1 8 0v4",
  archive: "M4 4h16v5H4z M6 9v11h12V9 M10 13h4",
  rows: "M4 5h16M4 12h16M4 19h16 M4 9h3M4 16h3",
  grid: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  arrow: "M4 12h15m-6-6 6 6-6 6",
  check: "m4 12 5 5 11-11",
};
const icon = (n) =>
  '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="' +
  P[n] +
  '"/></svg>';
const material=createMaterialLookup({
  icon,
  versionFor:id=>S.items.find(item=>item.id===id)?.updated_at||null,
  request:(body,signal)=>api("/api/items/lookup-materials",{method:"POST",body,signal,readOnly:true,cache:"no-store"}),
  current:()=>{const route=S.route,owner=S.viewer;return ()=>!S.stale&&S.route===route&&S.viewer===owner&&isCollectionPage();},
  notifyView:animate=>{if(isCollectionPage()&&material.active)material.redraw(main.querySelector("#material-results"),animate);},
});
let materialVisit=null,materialComposing=false,materialCollectionPlace=null;
const collectionKeys=["scope","query","category","filter","sort","view","previousView","limit","optionsOpen"];
const materialReturnKeys=collectionKeys.filter(key=>key!=="query"&&key!=="limit");
const collectionQueryKey=value=>collectionQueryTerms(value).join(" ");
function rememberMaterialCollection(){
  materialCollectionPlace={
    query:collectionQueryKey(S.query),limit:S.limit,
    settings:Object.fromEntries(materialReturnKeys.map(key=>[key,S[key]])),
    viewer:S.viewer,language:locale(),regionalFormat:region(),day:localDay(),
    fingerprint:collectionFingerprint(S.items),place:captureCollectionView()
  };
}
function canRestoreMaterialCollection(mark,query){
  return !!mark&&mark.query===collectionQueryKey(query)&&mark.viewer===S.viewer&&
    mark.language===locale()&&mark.regionalFormat===region()&&mark.day===localDay()&&
    materialReturnKeys.every(key=>mark.settings[key]===S[key])&&
    mark.fingerprint===collectionFingerprint(S.items);
}
function leaveMaterial(){
  material.reset();materialVisit=null;materialComposing=false;materialCollectionPlace=null;
}
function focusCollectionSearch(){
  const target=main.querySelector("#q")||main.querySelector('[data-material-mode="materials"]');
  if(!target)return;
  target.focus({preventScroll:true});
  const headerBottom=()=>Math.max(0,document.querySelector(".top")?.getBoundingClientRect().bottom||0);
  const r=target.getBoundingClientRect();
  // Preserve the restored reading position whenever the search control already
  // fits. Keep the focus reachable if the viewport or text size has changed,
  // including the single entry available when the selected scope is empty.
  if(r.top<headerBottom()||r.bottom>innerHeight)target.scrollIntoView({block:"nearest",behavior:"instant"});
  const visible=target.getBoundingClientRect();
  if(visible.top+visible.height/2<headerBottom()||visible.top+visible.height/2>innerHeight)
    target.scrollIntoView({block:"center",behavior:"instant"});
}
function materialMode(next) {
  if(!isCollectionPage()||!S.materialLookup)return;
  if(next==="materials"&&!material.active){
    rememberMaterialCollection();
    const composing=materialComposing;materialComposing=false;
    material.enter(S.query);home();
    main.querySelector("#q")?.focus({preventScroll:true});
    if(material.draft.trim()&&!composing)void material.search();
  }else if(next==="collection"&&material.active){
    const mark=materialCollectionPlace,query=material.draft;
    const restore=canRestoreMaterialCollection(mark,query);
    S.query=query;S.limit=restore?mark.limit:24;leaveMaterial();home();
    if(restore)restoreCollectionView({...mark.place,within:false});
    focusCollectionSearch();
  }
}
function openMaterial(type,id,button){
  const row=material.result(type,id);
  if(!row||!isCollectionPage()||S.stale)return;
  materialVisit={row,collection:Object.fromEntries(collectionKeys.map(key=>[key,S[key]])),
    place:captureCollectionView(),historyState:null,pointed:false,missing:false};
  // Record the activated row even if the engine didn't assign focus on a tap.
  materialVisit.place.within=true;
  materialVisit.place.focus={material:id,type};
  materialVisit.place.anchor={material:id,type};
  materialVisit.place.top=button.getBoundingClientRect().top;
  collectionPlace=null;
  location.hash=itemUrl(row.item.id);
}
function visitMatchesRecord(){
  return !!materialVisit&&materialVisit.row.item.id===S.item?.id;
}
function prepareMaterialHistory(item){
  if(materialVisit?.row.item.id!==item.id||materialVisit.row.type!=="event"||materialVisit.historyState||materialVisit.historyReset)return;
  const index=orderedHistory(item).findIndex(record=>record.id===materialVisit.row.id);
  if(index>=0)materialVisit.historyState={...recordSearchState(),page:Math.floor(index/RECORD_PAGE_SIZE)};
}
function checkMaterialEntry(item){
  if(!materialVisit||materialVisit.row.item.id!==item?.id)return;
  const visit=materialVisit,{row}=visit;
  const entry=(row.type==="event"?item.events:item.attachments)?.find(candidate=>candidate.id===row.id);
  if(!entry){
    if(!visit.missing)material.invalidateItem(row.item.id);
    visit.missing=true;return;
  }
  const same=(a,b)=>String(a??"")===String(b??"");
  const parentChanged=["name","brand","model","merchant","purchased_on","archived_at"].some(key=>!same(item[key],row.item[key]));
  const entryChanged=row.type==="event"?
    !same(entry.title,row.label)||!same(entry.date,row.date)||!same(entry.kind,row.kind):
    !same(entry.name,row.label)||!same(entry.mime,row.mime)||!same(entry.size,row.size);
  // Search results omit private notes. A changed observed revision is also a
  // signal that the prior match may no longer be current, even with the same ID.
  const revisionChanged=row.observedVersion&&item.updated_at&&!same(row.observedVersion,item.updated_at);
  const currentGroup=row.type==="attachment"?attachmentDuplicates(item.attachments||[]).get(row.id):null;
  const groupChanged=row.type==="attachment"&&(!same(currentGroup?.number,row.duplicate?.number)||!same(currentGroup?.total,row.duplicate?.total));
  if(!visit.changed&&(parentChanged||entryChanged||revisionChanged||groupChanged)){
    visit.changed=true;material.invalidateItem(row.item.id);
  }
}
function materialNoticeKey(){
  return materialVisit?.missing?"materials.missing":materialVisit?.changed?"materials.changed":"materials.located";
}
function materialNotice(){
  if(!visitMatchesRecord())return "";
  return '<p class="material-notice material-source-note" role="status">'+esc(t(materialNoticeKey()))+'</p>';
}
function pointMaterialEntry(){
  if(!visitMatchesRecord()||materialVisit.pointed)return false;
  const visit=materialVisit;visit.pointed=true;
  const {row}=visit,type=row.type==="event"?"event":"file";
  const target=[...main.querySelectorAll("[data-record-entry]")].find(n=>n.dataset.recordEntry===row.id&&n.dataset.recordEntryType===type);
  const section=main.querySelector(row.type==="event"?"#events":"#files");
  if(!target){
    // The record was returned but no matching row was rendered: never focus
    // a similarly named row or accidentally offer the wrong download.
    notify(t("materials.missing"),true);
  }else if(visit.changed){
    notify(t("materials.changed"));
  }
  const node=target||section;
  if(!node)return false;
  const directory=main.querySelector(".record-nav");
  if(directory&&getComputedStyle(directory).position==="sticky")
    document.documentElement.style.setProperty("--record-navigation-offset",Math.ceil(directory.getBoundingClientRect().height)+12+"px");
  if(target){
    if(row.type==="event"&&row.matched_fields.includes("notes")){
      const notes=target.querySelector("details.event-note-details");
      if(notes)notes.open=true;
    }
    target.tabIndex=-1;target.classList.add("material-pointed");
    play(target,[{backgroundColor:"#e3efde"},{backgroundColor:"transparent"}],{duration:340});
  }
  node.focus({preventScroll:true});
  node.scrollIntoView({block:"start",behavior:"instant"});
  queueRecordNavigation();
  return true;
}
const btn = (id, label, sym = "plus", style = "", wrapLabel = false) =>
  '<button type="button" class="btn ' +
  style +
  '" data-act="' +
  id +
  '">' +
  icon(sym) +
  (wrapLabel ? '<span class="record-action-label">' + esc(label) + "</span>" : esc(label)) +
  "</button>";
const obj = (kind) =>
  '<svg class="object" viewBox="0 0 128 100" aria-hidden="true"><use href="/assets/objects.svg#' +
  kind +
  '"/></svg>';
function illustration(i) {
  const s = [i.name, i.category, i.model].join(" ");
  if (/耳机|headphone|耳麦/i.test(s))
    return ["headphones", "#e4e9df", "#38574b"];
  if (/相机|摄影|镜头|胶片|camera/i.test(s))
    return ["camera", "#f0e4d1", "#775a33"];
  if (/咖啡|厨|电器|冰箱|家电|烤箱|洗衣|电饭/i.test(s))
    return ["appliance", "#e6e9de", "#536344"];
  if (/灯|照明|家具|家居/i.test(s)) return ["lamp", "#ebdfd7", "#785646"];
  if (/工具|钻|螺丝|维修/i.test(s)) return ["tool", "#e5e9da", "#536140"];
  if (/户外|运动|单车|自行车/i.test(s)) return ["bike", "#e3eae3", "#48665a"];
  if (/数码|显示器|屏|笔记本|电脑|电子|平板|手机/i.test(s))
    return ["device", "#e1e8ed", "#425c71"];
  return ["package", "#e8e7d9", "#5e6247"];
}
function art(i) {
  const [type, bg, color] = illustration(i);
  return (
    '<div class="item-art" style="--art-bg:' +
    bg +
    ";--art-ink:" +
    color +
    '"><span class="art-index">FR / ' +
    esc(String(i.id).slice(0, 4).toUpperCase()) +
    '</span><span class="art-category">' +
    esc(i.category || t("app.item")) +
    "</span>" +
    obj(type) +
    "</div>"
  );
}
const fields = ()=>({
  category: t("app.category"),
  brand: t("app.brand"),
  model: t("app.model"),
  purchased_on: t("app.purchase-date"),
  warranty_until: t("app.warranty-deadline"),
});
const categories = ()=>[
  t("app.electronics"),
  t("app.appliances"),
  t("app.home-living"),
  t("app.sports-outdoors"),
  t("app.tools-equipment"),
  t("app.clothing-accessories"),
  t("app.other"),
];
const eventKinds = ()=>[t("app.purchase",{},"zh-CN"), t("app.maintenance",{},"zh-CN"), t("app.repair",{},"zh-CN"), t("app.service",{},"zh-CN"), t("app.handoff",{},"zh-CN"), t("app.other",{},"zh-CN")];
// Item and deadline dates are civil dates. Actual timestamps, such as expiration
// and subscription creation, identify instants and are shown in the viewer's day.
const fmtDate = v => {
  if(!v)return t("app.not-provided");
  if(/^\d{4}-\d\d-\d\d$/.test(v))return formatCivilDate(v);
  const instant=new Date(v);
  return Number.isNaN(instant.getTime())?t("app.not-provided"):formatCivilDate(localDay(instant));
};
const termLabel=x=>t(x.key==="return"?"app.return":"app.warranty");
function dueText(d) {
  return d == null
    ? t("app.not-set")
    : d === 0
      ? t("app.due-today")
      : d < 0
        ? tn("app.over",-d)
        : tn("app.dueIn",d);
}
function chip(d, t) {
  return (
    '<span class="status ' +
    (d == null ? "" : d < 0 ? "over" : d <= 30 ? "soon" : "future") +
    '">' +
    esc(t) +
    "</span>"
  );
}
function itemChip(i) {
  if (i.archived_at) return ("<span class=\"status archived\">"+t("app.archived")+"</span>");
  const x = best(i);
  return x
    ? chip(
        x.d,
        x.d === 0
          ? t("app.termToday",{term:termLabel(x)})
          : x.d < 0
            ? t("app.termPast",{term:termLabel(x)})
            : x.d <= 30
              ? tn("app.termRemaining",x.d,{term:termLabel(x)})
              : t("app.termCurrent",{term:termLabel(x)}),
      )
    : chip(null, t("app.no-deadline"));
}
const itemUrl = (id) => "#item/" + encodeURIComponent(id);
const path = (id) => "/api/items/" + encodeURIComponent(id);
const safeError = (err) =>
  err instanceof TypeError
    ? t("app.foliorill-is-temporarily-unreachable-check-your-connection-and-try-a")
    : err?.message || t("app.could-not-complete-the-action-try-again");
function stopOldAccount(message = t("app.the-signed-in-account-has-changed-reopen-this-page")) {
  if (S.stale) return;
  S.stale = true;
  listRevision++; listRequest=null; refreshAfterDialog=false;
  retireRecordRead();
  historyControls=null;
  collectionPlace = null;
  leaveMaterial();
  clearTimeout(toastTimer);
  const oldToast=document.querySelector("#toast");
  oldToast.hidden=true;oldToast.textContent="";
  finishRecordTransition();
  cancelAll();
  clearReceiptPreview();
  releaseIntake();
  setDirty(false);
  cleanForm = "";
  main.removeAttribute("aria-busy");
  document.querySelector("#workspace-location-text").textContent = t("app.my-items");
  document.title = t("app.my-items-foliorill");
  releaseServiceSheet?.();
  releaseServiceSheet = null;
  forgetServiceDraft();
  historyBrowse = null;
  S.route++;
  S.items = [];
  S.item = null;
  S.passes = [];
  S.query = "";
  S.category = "";
  S.scope = "active";
  S.viewer = null;
  if (dialog.open) dialog.close();
  dialogBody.replaceChildren();
  main.innerHTML =
    ("<section class=\"empty\"><h2>"+t("app.reopen-your-collection")+"</h2><p>") +
    esc(message) +
    ("</p><div class=\"row-actions\"><a class=\"btn btn-primary\" href=\"/app\">"+t("app.open-current-collection")+"</a></div></section>");
  main.focus({ preventScroll: true });
}
async function api(url, opt = {}) {
  if (S.stale) throw Error(t("app.reopen-your-collection-2"));
  const { download = false, readOnly = false, signal: externalSignal, ...request } = opt;
  const o = {
    credentials: "same-origin",
    ...request,
    headers: {
      Accept: download ? "text/calendar" : "application/json",
      ...localeHeaders(),
      ...(request.headers || {}),
    },
  };
  if (S.viewer) o.headers["X-Foliorill-Account-ID"] = S.viewer;
  if (o.body && !(o.body instanceof FormData)) {
    o.headers["Content-Type"] = "application/json";
    o.body = JSON.stringify(o.body);
  }
  const controller = new AbortController();
  const cancel=()=>controller.abort();
  if(externalSignal?.aborted)cancel();
  else externalSignal?.addEventListener("abort",cancel,{once:true});
  const timeout=o.body instanceof FormData || download==="zip" ? 120000 : 25000;
  let waiting;
  function progress(){
    clearTimeout(waiting);
    waiting=setTimeout(()=>controller.abort(),timeout);
  }
  progress();
  try {
    const res = await fetch(url, { ...o, signal: controller.signal });
    return await readApiResponse(res,download,controller.signal,progress);
  } catch(error) {
    if(S.stale) throw Error(t("app.reopen-your-collection-2"));
    if(externalSignal?.aborted)throw new DOMException("Read superseded","AbortError");
    if(controller.signal.aborted || error.name==="AbortError"){
      throw Error(download ? t("app.the-connection-timed-out-try-again") : o.method && o.method!=="GET" && !readOnly
        ? t("app.we-have-not-received-confirmation-refresh-to-check-before-trying-aga") : t("app.the-connection-timed-out-reload-the-page"));
    }
    throw error;
  } finally {
    clearTimeout(waiting);
    externalSignal?.removeEventListener("abort",cancel);
  }
}
async function readDownload(res,progress){
  // Downloads may be large. Bound idle time, not total time on a connection
  // that is steadily delivering bytes. Ordinary JSON responses keep their deadline.
  const type=res.headers.get("content-type")||"";
  progress();
  if(!res.body?.getReader) return await res.blob();
  const stream=res.body.getReader(),parts=[];
  let complete=false;
  try{
    for(;;){
      const {done,value}=await stream.read();
      // A private download opened under a previous account must never reach its caller.
      if(S.stale)throw Error(t("app.reopen-your-collection-2"));
      if(done){complete=true;return new Blob(parts,{type});}
      if(value.byteLength){parts.push(value);progress();}
    }
  }finally{
    if(!complete)void stream.cancel().catch(()=>{});
    stream.releaseLock();
  }
}
async function readApiResponse(res,download,signal,progress){
  if(signal.aborted)throw new DOMException("Read superseded","AbortError");
  if (S.stale) throw Error(t("app.reopen-your-collection-2"));
  if (res.status === 401) {
    if (S.viewer) stopOldAccount(t("app.your-session-has-expired-reopen-this-page"));
    else location.assign("/login");
    throw new Error(t("app.sign-in-again"));
  }
  if (res.ok && download) {
    const type = (res.headers.get("content-type") || "")
      .split(";")[0]
      .trim()
      .toLowerCase();
    if (
      download === "zip"
        ? type !== "application/zip"
        : download === "pdf" ? type !== "application/pdf"
        : download === "image"
          ? !["image/jpeg", "image/webp", "image/png"].includes(type)
          : type !== "text/calendar"
    )
      throw Error(
        download === true
          ? t("app.the-calendar-file-is-temporarily-unavailable-try-again")
          : t("app.the-file-is-temporarily-unavailable-try-again"),
      );
    const file = await readDownload(res,progress);
    if (S.stale) throw Error(t("app.reopen-your-collection-2"));
    if(!file.size)throw Error(t("app.the-file-was-incomplete-try-again"));
    return file;
  }
  if (res.status === 204) return {};
  let j;
  try {
    j = await res.json();
  } catch(error) {
    if (signal.aborted) throw error;
    if (res.ok) throw Error(t("app.the-response-was-incomplete-check-again"));
    j = {};
  }
  if(signal.aborted)throw new DOMException("Read superseded","AbortError");
  if (S.stale) throw Error(t("app.reopen-your-collection-2"));
  if (!res.ok) {
    if (res.status === 409 && j.code === "ACCOUNT_CHANGED") {
      stopOldAccount();
      throw Error(t("app.the-signed-in-account-has-changed"));
    }
    let msg =
      typeof j.detail === "string"
        ? j.detail
        : typeof j.error === "string"
          ? j.error
          : typeof j.message === "string"
            ? j.message
            : "";
    throw Object.assign(
      new Error(
        msg ||
          {
            404: t("app.this-record-could-not-be-found-it-may-have-been-deleted"),
            413: t("app.the-file-is-too-large-choose-a-smaller-one"),
            422: t("app.one-field-is-invalid-check-it-and-try-again"),
            429: t("app.too-many-requests-try-again-later"),
          }[res.status] ||
          t("app.could-not-complete-the-action-try-again-later"),
      ),
      { status: res.status },
    );
  }
  return j;
}
let toastTimer;
function notify(msg, bad = false) {
  if(S.stale)return;
  const t = document.querySelector("#toast");
  clearTimeout(toastTimer);
  t.textContent = msg;
  t.classList.toggle("bad", bad);
  t.hidden = false;
  toastTimer = setTimeout(() => (t.hidden = true), bad ? 6500 : 3300);
}
function recordChangedLocally(id){
  if(recordRequest?.id!==id)return;
  recordRequest.controller.abort();recordRequest=null;
  if(dialog.open||dirty||pending)recordRefreshAfterDialog=true;
  else queueMicrotask(refreshRecord);
}
const upsert = (i,{observed=false}={}) => {
  if (!i?.id) return;
  listRevision++;
  if(!observed)recordChangedLocally(i.id);
  const n = S.items.findIndex(x => x.id === i.id);
  if (n === -1) S.items = [i, ...S.items];
  else S.items[n] = i;
  if (S.item?.id === i.id) S.item = i;
};
function welcome() {
  return (
    ("<section class=\"welcome\"><div class=\"welcome-copy\"><span class=\"eyebrow\">"+t("app.your-first-item-record")+"</span><h2>"+t("app.start-with-something-you-own")+"</h2><p>"+t("app.for-example-your-everyday-headphones-start-with-the-name-add-origina")+"</p><div class=\"row-actions\">") +
    btn("add", t("app.add-your-first-item"), "plus", "btn-primary") +
    ("<a class=\"btn\" href=\"/import\">"+t("app.import-a-spreadsheet")+"</a><a class=\"btn btn-quiet\" href=\"/demo\">"+t("app.try-the-demo")+" ") +
    icon("arrow") +
    '</a></div></div><div class="welcome-art" aria-hidden="true"><div class="tag-sheet">' +
    obj("headphones") +
    "<span>FR / 001</span></div></div></section>"
  );
}
const archiveDay = value=>{const date=new Date(value);return Number.isNaN(date.getTime())?fmtDate(value):formatCivilDate(localDay(date));};
const scopeItems = () => scopedItems(S.items,S.scope);
const categoryOptions = () => scopedCategories(S.items,S.scope,locale());
const filterRows = () => selectItems(S.items,S,localDay(),locale());
function card(i) {
  const n = attachmentN(i);
  return (
    '<a class="item-card" href="' +
    itemUrl(i.id) +
    '">' +
    art(i) +
    '<div class="card-body"><h3>' +
    esc(i.name) +
    '</h3><p class="card-meta">' +
    esc(
      [i.brand, i.model].filter(Boolean).join(" · ") ||
        i.category ||
        t("app.item-record"),
    ) +
    '</p><div class="card-bottom">' +
    itemChip(i) +
    (n
      ? '<span class="file-count" aria-label="' +
        esc(tn("app.cardAttachmentCount",n)) +
        '">' +
        icon("clip") +
        n +
        "</span>"
      : "") +
    "</div></div></a>"
  );
}
function compact(i) {
  const n = attachmentN(i),
    next = best(i);
  return (
    '<a class="compact-row" href="' +
    itemUrl(i.id) +
    '">' +
    art(i) +
    '<div class="compact-identity"><strong>' +
    esc(i.name) +
    "</strong><small>" +
    esc(
      [i.brand, i.model].filter(Boolean).join(" · ") ||
        i.category ||
        t("app.item-record"),
    ) +
    "</small></div>" +
    '<span class="compact-category">' +
    esc(i.category || t("app.uncategorized")) +
    "</span>" +
    '<span class="compact-status">' +
    itemChip(i) +
    (i.archived_at
      ? "<small>" + archiveDay(i.archived_at) + "</small>"
      : next
        ? "<small>" + fmtDate(next.date) + "</small>"
        : "") +
    "</span>" +
    '<span class="compact-files">' +
    (n
      ? icon("clip") + '<span aria-label="' + esc(tn("app.attachmentCount",n)) + '">' + esc(tn("app.fileCount",n)) + "</span>"
      : "<span>—</span>") +
    "</span>" +
    icon("go") +
    "</a>"
  );
}
function compactRows(rows) {
  return (
    ("<div class=\"compact-list\"><div class=\"compact-heading\" aria-hidden=\"true\"><span>"+t("app.item")+"</span><span>"+t("app.category")+"</span><span>") +
    (S.scope === "archived" ? t("app.archived-on") : t("app.deadline")) +
    ("</span><span>"+t("app.documents")+"</span></div>") +
    rows.map(compact).join("") +
    "</div>"
  );
}
function viewButtons() {
  return (
    ("<div class=\"view-picker\" role=\"group\" aria-label=\""+t("app.item-views")+"\">") +
    [
      ["cards", t("app.cards"), "grid", "view-cards"],
      ["list", t("app.list"), "rows", "view-list"],
      ...(S.scope === "active"
        ? [["dates", t("app.dates"), "calendar", "toggle-view"]]
        : []),
    ]
      .map(
        ([key, label, kind, act]) =>
          '<button type="button" class="view-btn" data-act="' +
          act +
          '" aria-pressed="' +
          (S.view === key) +
          '">' +
          icon(kind) +
          "<span>" +
          label +
          "</span></button>",
      )
      .join("") +
    "</div>"
  );
}
const deadlineEntries = arr => collectDeadlines(arr,S.filter);
function deadlineRows(entries) {
  if (!entries.length)
    return ("<section class=\"empty\"><h3>"+t("app.no-matching-dates")+"</h3><p>"+t("app.add-a-return-or-warranty-deadline-to-an-item-record-to-see-it-here")+"</p></section>");
  return (
    '<div class="list-deadlines">' +
    entries
      .slice(0, S.limit)
      .map(
        (x) =>
          '<a href="' +
          itemUrl(x.item.id) +
          '" class="deadline-row" data-term="' + x.key + '"><span class="date-tile"><small>' +
          (region()==="zh-CN"?t("app.month",{count:Number(x.date.slice(5,7))}):new Intl.DateTimeFormat(region(),{month:"short",timeZone:"UTC"}).format(new Date(x.date+"T00:00:00Z"))) +
          "</small><b>" +
          x.date.slice(-2) +
          '</b></span><span class="next-info"><strong class="next-name">' +
          esc(x.item.name) +
          "</strong><small>" +
          fmtDate(x.date) +
          " · " +
          t("app.termDeadline",{term:termLabel(x)}) +
          "</small></span>" +
          chip(x.d, dueText(x.d)) +
          icon("go") +
          "</a>",
      )
      .join("") +
    "</div>"
  );
}
function resultSection() {
  const arr = filterRows(),
    dates = S.view === "dates",
    entries = dates ? deadlineEntries(arr) : [];
  const n = dates ? entries.length : arr.length;
  const hasMore = n > S.limit;
  const content = dates
    ? deadlineRows(entries)
    : n
      ? S.view === "list"
        ? compactRows(arr.slice(0, S.limit))
        : '<div class="grid">' +
          arr.slice(0, S.limit).map(card).join("") +
          "</div>"
      : ("<section class=\"empty\"><h3>"+t("app.no-matching-items")+"</h3><p>") +
        (S.serialLookup && S.query.trim() ? t("app.if-you-entered-a-device-number-use-serial-lookup-above") : S.filter==="missing-files"&&!S.category&&!S.query.trim() ? t("app.all-items-in-this-collection-have-original-documents") : t("app.try-another-search-or-clear-the-filters")) +
        '</p><div class="row-actions">' +
        (S.query.trim()?materialEntry(S.materialLookup):"")+
        btn("clear", t("app.clear-filters"), "x") +
        "</div></section>";
  return (
    '<div class="group-heading"><h2 aria-live="polite">' +
    (dates ? t("app.date-list") : S.scope === "archived" ? t("app.archived") : t("app.active-items")) +
    " · " +
    tn(dates?"app.dateCount":"app.itemCount",n) +
    "</h2>" +
    (!S.archiveAvailable ? viewButtons() : "") +
    "</div>" +
    content +
    (hasMore
      ? '<div class="load-row">' +
        btn(
          "more",
          t(dates?"app.showMoreDates":"app.showMoreItems",{shown:S.limit,total:n}),
          "plus",
        ) +
        "</div>"
      : "")
  );
}
const metricDisplay={all:"app.metricShort.active",soon:"app.metricShort.due",files:"app.metricShort.files"};
const metric = (act, n, label, sym) =>
  (S.items.length
    ? '<button type="button" class="metric"'
    : '<div class="metric"') +
  ' data-metric="' +
  act +
  (S.items.length ? '" data-act="' : '" data-inactive="') +
  act +
  '" aria-label="' +
  esc(t("app.metricAccessible",{label,count:n})) +
  '"><span class="metric-icon">' +
  icon(sym) +
  '</span><span class="metric-info"><span class="metric-name">' +
  esc(locale()==="en"&&Object.hasOwn(metricDisplay,act)?t(metricDisplay[act]):label) +
  '</span><strong class="metric-number">' +
  n +
  "</strong></span>" +
  (S.items.length ? "</button>" : "</div>");
function upcomingFocus(next) {
  if (!next) return "";
  const state = next.d === 0 ? "today" : next.d <= 30 ? "near" : "later";
  const figure =
    next.d === 0 ? t("app.today") : next.d >= 10000 ? next.date.slice(0, 4) : next.d;
  const unit = next.d === 0 ? t("app.due") : next.d >= 10000 ? t("app.deadlineYear") : t("app.daysUnit");
  return (
    '<a href="' +
    itemUrl(next.item.id) +
    '" class="priority priority-' +
    state +
    '"><span class="priority-copy"><span class="priority-kicker">' +
    icon("calendar") +
    (t("app.next-deadline")+"</span><strong class=\"priority-name\">") +
    esc(next.item.name) +
    '</strong><span class="priority-meta">' +
    esc(t("app.priorityDue",{term:termLabel(next)})) +
    fmtDate(next.date) +
    '</span></span><span class="priority-count"><strong>' +
    figure +
    "</strong><span>" +
    unit +
    '</span></span><span class="priority-link" aria-hidden="true">' +
    icon("go") +
    "</span></a>"
  );
}
function home() {
  S.item = null;
  document.title = t("app.my-items-foliorill");
  document.querySelector("#workspace-location-text").textContent = t("app.my-items");
  const full = S.items, stats=inventorySummary(full),
    {active:all,archived,near,files}=stats;
  if (S.category && !categoryOptions().includes(S.category)) S.category = "";
  const focusBand = upcomingFocus(stats.upcoming);
  const materialsEntry=!material.active&&scopeItems().length?localMaterialScope(S.materialLookup):"";
  main.innerHTML =
    '<div class="intro"><div>'+(materialsEntry?'<div class="intro-heading">':"")+
    ("<h1>"+t("app.my-items")+"</h1>")+(materialsEntry?materialsEntry+'</div>':"")+
    ("<p class=\"description\">"+t("app.manage-original-documents-service-history-and-important-dates")+"</p></div><div class=\"intro-tools\"><div class=\"intro-actions\">") +
    (full.length
      ? ("<a class=\"btn btn-quiet intro-import\" href=\"/import\" aria-label=\""+t("app.import-a-spreadsheet")+"\">") +
        icon("doc") +
        ("<span class=\"import-long\">"+t("app.import-a-spreadsheet")+"</span><span class=\"import-short\" aria-hidden=\"true\">"+t("app.import")+"</span></a>")
      : "") +
    btn("calendar", t("app.calendar"), "calendar") +
    btn("add", t("app.add-item"), "plus", "btn-primary") +
    "</div>" +
    '</div></div><div class="overview ' +
    (focusBand ? "has-priority" : "") +
    '">' +
    focusBand +
    ("<section class=\"summary\" aria-label=\""+t("app.collection-overview")+"\">") +
    metric("all", all.length, t("app.active-items"), "box") +
    metric("soon", near, t("app.due-in-30-days"), "calendar") +
    metric(
      "files",
      files,
      t("app.documents-for-active-items"),
      "clip",
    ) +
    "</section></div>" +
    (full.length||material.active&&S.materialLookup
      ? ("<section class=\"collection\" aria-label=\""+t("app.find-items")+"\">") +
        (material.active&&S.materialLookup?material.markup():(S.archiveAvailable
          ? ("<div class=\"scope-row\"><div class=\"inventory-scope\" role=\"group\" aria-label=\""+t("app.record-status")+"\">") +
            '<button type="button" data-act="scope-active" aria-pressed="' +
            (S.scope === "active") +
            ("\">"+t("app.active")+" <span>") +
            all.length +
            "</span></button>" +
            '<button type="button" data-act="scope-archived" aria-pressed="' +
            (S.scope === "archived") +
            '">' +
            icon("archive") +
            (t("app.archived")+" <span>") +
            archived +
            "</span></button></div>" +
            (scopeItems().length ? viewButtons() : "") +
            (S.scope === "archived"
              ? ("<p class=\"scope-note\">"+t("app.records-original-documents-and-handoff-cards-are-preserved-deadline-")+"</p>")
              : "") +
            "</div>"
          : "") +
        (scopeItems().length
          ? '<div class="workspace-toolbar">' +
            ("<div class=\"filters\" role=\"group\" aria-label=\""+t("app.filter-items")+"\">") +
            (S.scope === "active"
              ? [
                  ["all", t("app.all"), "app.filterShort.all"],
                  ["soon", t("app.due-soon"), "app.filterShort.soon"],
                  ["files", t("app.with-files"), "app.filterShort.files"],
                  ["missing-files", t("app.no-files"), "app.filterShort.missingFiles"],
                  ["none", t("app.no-date"), "app.filterShort.none"],
                ]
              : [
                  ["all", t("app.all"), "app.filterShort.all"],
                  ["files", t("app.with-files"), "app.filterShort.files"],
                  ["missing-files", t("app.no-files"), "app.filterShort.missingFiles"],
                ]
            )
              .map(
                ([v, l, short]) =>
                  '<button class="filter ' +
                  (v === S.filter ? "active" : "") +
                  '" aria-pressed="' +
                  (v === S.filter) +
                  '" aria-label="' + esc(l) + '" data-filter="' +
                  v +
                  '">' +
                  esc(locale()==="en"?t(short):l) +
                  "</button>",
              )
              .join("") +
            '</div><div class="tools" data-options-open="' +
            S.optionsOpen +
            '"><div class="search-tools"><label class="searchbox">' +
            icon("search") +
            ("<span class=\"sr-only\">"+t("app.search-name-brand-model-seller-or-category")+"</span><input type=\"search\" id=\"q\" value=\"") +
            esc(S.query) +
            ("\" placeholder=\""+t("app.find-items-2")+"\" maxlength=\"160\"></label>") +
            (S.serialLookup ? btn("find-serial",t("app.serial-lookup"),"tag","btn-quiet serial-tool") : "") +
            "</div>" +
            ("<button type=\"button\" class=\"btn btn-quiet filter-options\" data-act=\"filter-options\" aria-label=\""+t("app.filter-sort")+"\" aria-expanded=\"") +
            S.optionsOpen +
            '">' +
            icon("adjust") +
            ("<span class=\"filter-options-label\">"+t("app.filter-sort")+"</span><span aria-hidden=\"true\" class=\"filter-options-compact\">"+t("app.filters")+"</span></button>") +
            '<select id="cat-filter" class="sort" data-chosen="' +
            !!S.category +
            ("\" aria-label=\""+t("app.item-category")+"\"><option value=\"\">"+t("app.all-categories")+"</option>") +
            categoryOptions()
              .map(
                (v) =>
                  '<option value="' +
                  esc(v) +
                  '" ' +
                  (S.category === v ? "selected" : "") +
                  ">" +
                  esc(v) +
                  "</option>",
              )
              .join("") +
            "</select>" +
            '<select id="sort" class="sort" data-chosen="' +
            (S.sort !== "recent") +
            ("\" aria-label=\""+t("app.sort-order")+"\" ") +
            (S.view === "dates" ? "hidden" : "") +
            ">" +
            [
              ["recent", t("app.recently-updated")],
              ["name", t("app.by-name")],
              ...(S.scope === "active" ? [["date", t("app.by-deadline")]] : []),
            ]
              .map(
                ([v, l]) =>
                  '<option value="' +
                  v +
                  '" ' +
                  (S.sort === v ? "selected" : "") +
                  ">" +
                  l +
                  "</option>",
              )
              .join("") +
            "</select></div></div>" +
            '<div id="results">' +
            resultSection() +
            "</div>"
          : S.scope === "archived"
            ? '<section class="empty archive-empty">' +
              icon("archive") +
              ("<h2>"+t("app.no-archived-items-yet")+"</h2><p>"+t("app.archive-returned-handed-off-or-unused-items-while-keeping-their-orig")+"</p>") +
              materialEntry(S.materialLookup)+
              btn("scope-active", t("app.back-to-active-items"), "arrow") +
              (S.serialLookup ? btn("find-serial",t("app.serial-lookup"),"search","btn-quiet") : "") +
              "</section>"
            : ("<section class=\"empty\"><h2>"+t("app.no-active-items")+"</h2><p>"+t("app.add-a-new-item-or-restore-one-from-the-archive")+"</p><div class=\"row-actions\">") +
              btn("add", t("app.add-item"), "plus", "btn-primary") +
              btn("scope-archived", t("app.view-archive"), "archive") +
              materialEntry(S.materialLookup)+
              (S.serialLookup ? btn("find-serial",t("app.serial-lookup"),"search","btn-quiet") : "") +
              "</div></section>")) +
        "</section>"
      : welcome());
}
const capabilityKeys = {
  serialLookup:"serial_lookup", materialLookup:"material_lookup",archiveAvailable:"archive_status", attachmentIdempotency:"attachment_idempotency",
  creationIdempotency:"creation_idempotency",eventIdempotency:"event_idempotency",passIdempotency:"pass_idempotency",
};
function applyInventory(reply) {
  if(!Array.isArray(reply.items))throw Error(t("app.the-collection-response-was-incomplete-try-again"));
  const changed=collectionFingerprint(S.items)!==collectionFingerprint(reply.items)||
    Object.entries(capabilityKeys).some(([key,cap])=>S[key] !== (reply.capabilities?.[cap]===true));
  listRevision++;
  S.items=reply.items;
  for(const [key,cap] of Object.entries(capabilityKeys)) S[key]=reply.capabilities?.[cap]===true;
  if(!S.archiveAvailable) S.scope="active";
  if(!S.materialLookup&&material.active)leaveMaterial();
  S.ready=true;
  return changed;
}
async function ensureList() {
  const ticket={route:S.route,revision:listRevision,owner:S.viewer};
  const reply=await api("/api/items",{cache:"no-store",readOnly:true});
  if(S.stale||S.route!==ticket.route||listRevision!==ticket.revision||S.viewer!==ticket.owner)return false;
  applyInventory(reply);return true;
}
function isCollectionPage() {
  return S.ready&&!S.stale&&!S.item&&!/^#(?:item|case)\//.test(location.hash)&&!!main.querySelector(".intro");
}
// A foreground refresh may rebuild summary metrics, cards and filters together.
// Save the actual reading position and focused control at commit time (not when
// the network request began), so typing and paging during a slow read survive.
function identity(node) {
  if(!node||node===main)return null;
  const link=node.closest(sourceLinks);
  if(link&&main.contains(link))return {link:link.getAttribute("href"),kind:sourceType(link),term:link.dataset.term||""};
  const materialRow=node.closest("[data-material-result]");
  if(materialRow)return {material:materialRow.dataset.materialResult,type:materialRow.dataset.materialType};
  if(node.matches("[data-material-mode]"))return {materialMode:node.dataset.materialMode};
  if(node.matches("[data-material-submit]"))return {materialSubmit:true};
  if(node.id)return {id:node.id};
  if(node.dataset.filter)return {filter:node.dataset.filter};
  if(node.dataset.act)return {act:node.dataset.act};
  if(node.matches(".group-heading h2"))return {heading:true};
  return null;
}
function resolveIdentity(mark) {
  if(!mark)return null;
  if(mark.material)return [...main.querySelectorAll("[data-material-result]")].find(n=>n.dataset.materialResult===mark.material&&n.dataset.materialType===mark.type);
  if(mark.materialMode)return [...main.querySelectorAll(".material-scope [data-material-mode]")].find(n=>n.dataset.materialMode===mark.materialMode);
  if(mark.materialSubmit)return main.querySelector("[data-material-submit]");
  if(mark.link)return [...main.querySelectorAll(sourceLinks)].find(n=>n.getAttribute("href")===mark.link&&sourceType(n)===mark.kind&&(n.dataset.term||"")===mark.term);
  if(mark.id){const node=document.getElementById(mark.id);return node&&main.contains(node)?node:null;}
  if(mark.filter)return [...main.querySelectorAll("[data-filter]")].find(n=>n.dataset.filter===mark.filter);
  if(mark.act)return [...main.querySelectorAll("[data-act]")].find(n=>n.dataset.act===mark.act);
  if(mark.heading)return main.querySelector(".group-heading h2");
  return null;
}
function captureCollectionView() {
  const focused=document.activeElement;
  const within=focused!==main&&main.contains(focused), focus=within?identity(focused):null;
  const range=focus?.id==="q"?[focused.selectionStart,focused.selectionEnd,focused.selectionDirection]:null;
  const headerBottom=document.querySelector(".top")?.getBoundingClientRect().bottom||0;
  const inView=n=>{const r=n.getBoundingClientRect();return r.bottom>Math.max(0,headerBottom)&&r.top<innerHeight;};
  const focusedRecord=within?focused.closest(sourceLinks):null;
  const materialRow=within?focused.closest("[data-material-result]"):null;
  const visible=material.active?(materialRow&&inView(materialRow)?materialRow:[...main.querySelectorAll("[data-material-result]")].find(inView)):
    focusedRecord&&inView(focusedRecord)?focusedRecord:[...main.querySelectorAll(sourceLinks)].find(inView);
  const peers=focusedRecord?[...main.querySelectorAll(sourceLinks)].filter(n=>sourceType(n)===focus.kind):[];
  return {within,focus,range,focusIndex:peers.indexOf(focusedRecord),focusTop:focusedRecord?.getBoundingClientRect().top,
    anchor:identity(visible),top:visible?.getBoundingClientRect().top,y:scrollY};
}
function restoreCollectionView(mark) {
  const anchor=resolveIdentity(mark.anchor);
  if(anchor&&Number.isFinite(mark.top))window.scrollBy({top:anchor.getBoundingClientRect().top-mark.top,behavior:"instant"});
  else window.scrollTo({top:mark.y,behavior:"instant"});
  if(!mark.within)return;
  const original=resolveIdentity(mark.focus);
  let node=original;
  // When another session removes the focused row, continue at its old index
  // in the current ordering. Never strand keyboard focus in an offscreen H2.
  if(!node&&mark.focus?.link&&mark.focusIndex>=0){
    const peers=[...main.querySelectorAll(sourceLinks)].filter(n=>sourceType(n)===mark.focus.kind);
    node=peers[Math.min(mark.focusIndex,peers.length-1)];
    if(node&&Number.isFinite(mark.focusTop))window.scrollBy({top:node.getBoundingClientRect().top-mark.focusTop,behavior:"instant"});
  }
  node ||= main.querySelector("#material-status,.group-heading h2")||main;
  if(node.matches("h2"))node.tabIndex=-1;
  if(!original){
    const r=node.getBoundingClientRect(),top=Math.max(0,document.querySelector(".top")?.getBoundingClientRect().bottom||0);
    if(r.bottom<=top||r.top>=innerHeight)node.scrollIntoView({block:"center",behavior:"instant"});
  }
  node.focus({preventScroll:true});
  if(mark.range&&node.id==="q"&&mark.range[0]!==null){try{node.setSelectionRange(...mark.range);}catch{}}
}
async function refreshCollection() {
  if(document.hidden||!isCollectionPage())return;
  if(dialog.open||dirty||pending){refreshAfterDialog=true;return;}
  if(listRequest?.route===S.route)return;
  refreshAfterDialog=false;
  const ticket={route:S.route,revision:listRevision,owner:S.viewer};listRequest=ticket;
  try{
    const reply=await api("/api/items",{cache:"no-store",readOnly:true});
    if(listRequest!==ticket||ticket.route!==S.route||ticket.owner!==S.viewer||document.hidden||!isCollectionPage()||S.stale)return;
    if(dialog.open||dirty||pending){refreshAfterDialog=true;return;}
    if(ticket.revision!==listRevision)return;
    const mark=captureCollectionView();
    if(applyInventory(reply)){
      home();restoreCollectionView(mark);
      notify(t("app.collection-updated"));
    }
  }catch(error){
    // Keep the last complete collection on a temporary connection failure.
    // Account changes are handled centrally by the response guard instead.
    if(listRequest===ticket&&ticket.route===S.route&&!document.hidden&&!S.stale&&isCollectionPage())
      notify(t("app.not-synced-yet-showing-the-last-loaded-collection"),true);
  }finally{if(listRequest===ticket)listRequest=null;}
}
function recordPage() {
  if(!S.ready||S.stale||!S.item?.id)return "";
  const encoded=encodeURIComponent(S.item.id);
  if(location.hash==="#item/"+encoded&&main.querySelector(".detail-hero"))return "detail";
  if(location.hash==="#case/"+encoded&&releaseServiceSheet?.refresh)return "case";
  return "";
}
function refreshDetailView(item,passes) {
  const old=S.item, previous=S.passes;
  if(recordFingerprint(old)===recordFingerprint(item)&&recordFingerprint(previous)===recordFingerprint(passes))return false;
  const view=captureRecordView(main), before=document.createElement("template"), after=document.createElement("template");
  before.innerHTML=detailMarkup(old,previous);
  after.innerHTML=detailMarkup(item,passes);
  upsert(item,{observed:true});S.passes=passes;
  // Preserve unchanged controls (especially search and its IME/caret) and
  // replace only sections changed by the retrieved record.
  for(const selector of [".record-topline",".detail-hero","#record-dates","#record-facts","#files","#passes","#record-lifecycle"]){
    const oldPart=before.content.querySelector(selector), nextPart=after.content.querySelector(selector);
    if(oldPart?.outerHTML===nextPart?.outerHTML)continue;
    const current=main.querySelector(selector);
    if(current&&nextPart){cancelWithin(current);current.replaceWith(nextPart);}
  }
  if(recordFingerprint(old.events||[])!==recordFingerprint(item.events||[]))historyControls?.updateRecords(orderedHistory(item));
  if(visitMatchesRecord()){
    checkMaterialEntry(item);
    const warning=main.querySelector(".material-source-note");
    if(warning)warning.textContent=t(materialNoticeKey());
    if(materialVisit.missing)main.querySelector(".material-history-note")?.remove();
  }
  document.title=item.name+(" "+t("app.foliorill"));
  queueRecordNavigation();restoreRecordView(main,view);
  return true;
}
async function refreshRecord() {
  const page=recordPage();
  if(document.hidden||!page)return;
  if(dialog.open||dirty||pending){recordRefreshAfterDialog=true;return;}
  if(recordRequest?.route===S.route)return;
  recordRefreshAfterDialog=false;
  const ticket={route:S.route,owner:S.viewer,id:S.item.id,page,revision:listRevision,
    caseRevision:page==="case"?releaseServiceSheet?.revision?.():null,controller:new AbortController()};
  recordRequest=ticket;
  const current=()=>recordRequest===ticket&&!ticket.controller.signal.aborted&&!S.stale&&!document.hidden&&
    S.route===ticket.route&&S.viewer===ticket.owner&&S.item?.id===ticket.id&&recordPage()===ticket.page;
  const valid=()=>current()&&listRevision===ticket.revision&&
    (page!=="case"||ticket.caseRevision===releaseServiceSheet?.revision?.());
  const options={cache:"no-store",readOnly:true,signal:ticket.controller.signal};
  try{
    const [reply,shared]=await Promise.all([api(path(ticket.id),options),page==="detail"?api(path(ticket.id)+"/passes",options):null]);
    if(!valid()){
      if(current()){
        if(dialog.open||dirty||pending)recordRefreshAfterDialog=true;
        else setTimeout(()=>{if(S.route===ticket.route)void refreshRecord();},0);
      }
      return;
    }
    if(dialog.open||dirty||pending){recordRefreshAfterDialog=true;return;}
    if(reply.item?.id!==ticket.id||page==="detail"&&!Array.isArray(shared?.passes))throw Error(t("app.the-record-response-was-incomplete-try-again"));
    if(page==="case")releaseServiceSheet?.refresh(reply.item);
    else if(refreshDetailView(reply.item,shared.passes))notify(t("app.item-record-updated"));
  }catch(error){
    if(!valid())return;
    if(dialog.open||dirty||pending){recordRefreshAfterDialog=true;return;}
    if(error.status===404){
      if(page==="case"){releaseServiceSheet?.missing?.();return;}
      listRevision++;S.items=S.items.filter(i=>i.id!==ticket.id);
      if(materialVisit?.row.item.id===ticket.id)material.invalidateItem(ticket.id);
      location.hash="items";
      notify(t("app.this-item-no-longer-exists-in-your-records-returned-to-the-collectio"),true);
    }else if(page==="case")releaseServiceSheet?.unavailable?.();
    else notify(t("app.not-synced-yet-showing-the-last-loaded-record"),true);
  }finally{
    ticket.controller.abort();
    if(recordRequest===ticket)recordRequest=null;
  }
}
async function route() {
  if (S.stale) return;
  retireRecordRead();
  material.retire();
  materialComposing=false;
  historyControls=null;
  const tick = ++S.route;
  finishRecordTransition();
  cancelWithin(main);
  clearReceiptPreview();
  releaseIntake();
  setDirty(false);
  cleanForm = "";
  main.removeAttribute("aria-busy");
  releaseServiceSheet?.();
  releaseServiceSheet = null;
  if (dialog.open) dialog.close();
  const hash = location.hash,
    match = hash.match(/^#(item|case)\/([^/?#]+)$/);
  try {
    if (!match) {
      const needsRead=!S.ready;
      if(needsRead&&!await ensureList())return;
      if (tick === S.route) {
        const fromRecord = Boolean(S.item);
        const materialPlace=materialVisit?.place;
        if(materialVisit){Object.assign(S,materialVisit.collection);materialVisit=null;}
        home();
        if(materialPlace&&material.active&&S.materialLookup){
          restoreCollectionView(materialPlace);
          if(!needsRead&&tick>1)void refreshCollection();
          return;
        }
        const restored=restoreCollectionLink();
        if(!needsRead&&tick>1)void refreshCollection();
        if(restored)return;
        if (fromRecord) {
          main.focus({preventScroll:true});
          window.scrollTo({top:0,behavior:"instant"});
        }
        arrival(
          ".intro,.overview,.workspace-toolbar,.item-card,.deadline-row,.compact-row,.welcome",
        );
      }
      return;
    }
    let id;
    try {
      id = decodeURIComponent(match[2]);
    } catch {
      throw Error(t("app.the-item-link-is-invalid"));
    }
    if(material.active&&(!materialVisit||materialVisit.row.item.id!==id))leaveMaterial();
    if (collectionPlace && collectionPlace.href !== itemUrl(id)) collectionPlace = null;
    const focusedLink = document.activeElement?.closest(sourceLinks);
    if (!collectionPlace && !S.item && focusedLink && main.contains(focusedLink) &&
        focusedLink.getAttribute("href") === hash) rememberCollectionLink(focusedLink);
    const source =
      motionOK() && match[1] === "item"
        ? [...main.querySelectorAll(".item-card,.compact-row")]
            .find((link) => link.getAttribute("href") === hash)
            ?.querySelector(".item-art")
        : null;
    if (source) main.setAttribute("aria-busy", "true");
    else
      main.innerHTML =
        ("<div class=\"loading-state\" role=\"status\">"+t("app.loading-item")+"</div>");
    const [j, p] = await Promise.all([
      api(path(id)),
      match[1] === "case"
        ? Promise.resolve({ passes: [] })
        : api(path(id) + "/passes"),
    ]);
    if (tick !== S.route) return;
    S.item = j.item;
    checkMaterialEntry(j.item);
    prepareMaterialHistory(j.item);
    if (Boolean(j.item.archived_at) !== (S.scope === "archived")) {
      S.scope = j.item.archived_at ? "archived" : "active";
      S.category = "";
      S.filter = "all";
      S.query = "";
      if (S.view === "dates") S.view = S.previousView;
      if (S.sort === "date") S.sort = "recent";
    }
    S.passes = p.passes || [];
    upsert(j.item);
    if (match[1] === "case") {
      document.title = t("app.create-service-packet-foliorill");
      document.querySelector("#workspace-location-text").textContent =
        t("app.service-packet");
      releaseServiceSheet = mountServiceSheet({
        main,
        item: j.item,
        api,
        account: S.viewer,
        notify,
        refresh: upsert,
        stillCurrent: () => tick === S.route && !S.stale,
      });
      main.focus({ preventScroll: true });
      window.scrollTo(0, 0);
      return;
    }
    main.removeAttribute("aria-busy");
    const nativeContinuity=source?.isConnected && motionOK() &&
      !!document.startViewTransition && !document.hidden &&
      matchMedia("(min-width:1000px) and (pointer:fine) and (not (any-pointer:coarse))").matches;
    if (nativeContinuity) {
      source.style.viewTransitionName = "record-image";
      document.documentElement.classList.add("record-transitioning");
      let vt=null, committed=false, shared=true, deadline;
      const commit=()=>{
        if(committed||tick!==S.route||S.stale)return;
        detail();
        committed=true;
        window.scrollTo(0,0);
        const target=main.querySelector(".detail-hero .item-art");
        if(shared&&motionOK()&&document.documentElement.classList.contains("record-transitioning")&&target)
          target.style.viewTransitionName="record-image";
        main.focus({preventScroll:true});
      };
      const fallback=()=>{
        shared=false;
        if(activeRecordTransition===vt)finishRecordTransition();
        source.style.removeProperty("view-transition-name");
        commit();
      };
      try {
        vt=document.startViewTransition(commit);
        activeRecordTransition=vt;
        vt.ready.catch(()=>{});
        vt.finished.catch(()=>{});
        // Native picture continuity is optional. If an engine never calls the
        // snapshot update, the already retrieved real record still opens
        // promptly. A delayed callback cannot render twice or restore stale data.
        const timely=await Promise.race([
          Promise.resolve(vt.updateCallbackDone).then(()=>true,()=>false),
          new Promise(resolve=>{deadline=setTimeout(()=>resolve(false),180);})
        ]);
        clearTimeout(deadline);
        if(!timely||!committed){fallback();return;}
        const endBound=setTimeout(()=>{
          if(activeRecordTransition===vt)finishRecordTransition();
        },500);
        vt.finished.catch(()=>{}).finally(()=>{
          clearTimeout(endBound);
          if(activeRecordTransition!==vt)return;
          activeRecordTransition=null;
          document.documentElement.classList.remove("record-transitioning");
          main.querySelector(".detail-hero .item-art")?.style.removeProperty("view-transition-name");
        });
        return;
      } catch {
        clearTimeout(deadline);
        fallback();
        return;
      }
    }
    detail();
    if(pointMaterialEntry())return;
    arrival(".detail-hero,.quick-dates,.quick-export,.detail-main>.panel");
    if(source&&motionOK()){
      const actual=main.querySelector(".detail-hero .item-art .object");
      if(actual)play(actual,[
        {opacity:.62,transform:"translateY(3px) scale(.82)"},
        {opacity:1,transform:"translateY(0) scale(1)"}
      ],{duration:330,easing:"spring",spring:{visualDuration:.29,bounce:.06}});
    }
    main.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  } catch (e) {
    if (tick === S.route) main.removeAttribute("aria-busy");
    if(tick===S.route&&materialVisit&&e.status===404){
      material.invalidateItem(materialVisit.row.item.id);
      main.innerHTML='<section class="fail-state"><h2>'+esc(t("materials.missing"))+'</h2><a class="btn" href="#items">'+esc(t("materials.back"))+'</a></section>';
      main.focus({preventScroll:true});
    }else if (tick === S.route)
      main.innerHTML =
        ("<section class=\"fail-state\"><h2>"+t("app.unable-to-open-right-now")+"</h2><p>") +
        esc(safeError(e)) +
        '</p><div class="row-actions" style="justify-content:center;margin-top:14px">' +
        btn("retry", t("app.try-again"), "arrow") +
        ('<a class="btn" href="'+(materialVisit?"#items":"/app")+'">'+t(materialVisit?"materials.back":"app.back-to-collection")+"</a></div></section>");
  }
}
const ib = (act, id, label, sym) =>
  '<button type="button" class="icon-btn" data-act="' +
  act +
  '" data-id="' +
  esc(id) +
  '" title="' +
  esc(label) +
  '" aria-label="' +
  esc(label) +
  '">' +
  icon(sym) +
  "</button>";
const size = (n) =>
  n >= 1048576
    ? (n / 1048576).toFixed(1) + " MB"
    : Math.ceil((n || 0) / 1024) + " KB";
function shareURL(s) {
  try {
    const u = new URL(s, location.origin);
    return u.origin === location.origin && u.pathname.startsWith("/p/")
      ? u.href
      : "";
  } catch {
    return "";
  }
}
function dateTile(label, date) {
  const d = days(date);
  return (
    '<div class="deadline-fact ' +
    (d == null
      ? "date-unset"
      : d < 0
        ? "date-over"
        : d <= 30
          ? "date-near"
          : "date-later") +
    '"><span class="date-label">' +
    label +
    "</span><strong>" +
    fmtDate(date) +
    "</strong>" +
    (d === null ? "" : chip(d, dueText(d))) +
    "</div>"
  );
}
function price(i) { return formatAmount(i.price,i.currency||"CNY"); }
function facts(i) {
  const fs = [
    [t("app.category"), i.category],
    [t("app.brand"), i.brand],
    [t("app.model"), i.model],
    [t("app.serial-number"), i.serial, "serial"],
    [t("app.purchase-date"), i.purchased_on ? fmtDate(i.purchased_on) : ""],
    [t("app.seller"), i.merchant],
    [t("app.amount-paid"), price(i)],
  ].filter(([, v]) => v);
  return (
    (fs.length
      ? '<dl class="facts">' +
        fs
          .map(
            ([l, v, key]) =>
              '<div class="fact' + (key === "serial" ? ' fact-long' : '') + '"><dt>' +
              l +
              "</dt><dd>" +
              esc(v) +
              "</dd></div>",
          )
          .join("") +
        "</dl>"
      : ("<p class=\"muted-empty\">"+t("app.edit-the-item-to-add-a-model-purchase-date-and-seller")+"</p>")) +
    (i.notes ? '<p class="note-content">' + esc(i.notes) + "</p>" : "")
  );
}
function eventNotes(record) {
  const value=String(record.notes || "");
  if (!value) return "";
  const chars=Array.from(value);
  if (chars.length<=120 && value.split("\n").length<=3)
    return '<p class="event-note">'+esc(value)+'</p>';
  const preview=Array.from(value.split("\n").slice(0,3).join("\n")).slice(0,120).join("").trimEnd();
  return '<details class="event-note-details"><summary><span class="event-note-snippet" aria-hidden="true">'+
    esc(preview)+("…</span><span class=\"event-note-command\"><span class=\"event-note-expand\">"+t("app.read-full-notes")+"</span>")+
    ("<span class=\"event-note-fold\">"+t("app.collapse-notes")+"</span><span class=\"event-note-chevron\" aria-hidden=\"true\"></span></span></summary>")+
    '<div class="event-note-body"><p class="event-note">'+esc(value)+'</p>'+
    ("<button class=\"btn btn-quiet event-note-close\" data-event-note-close type=\"button\">"+t("app.collapse-full-notes")+"<span class=\"event-note-chevron\" aria-hidden=\"true\"></span></button></div></details>");
}
const historyNoteIntent = new WeakSet();
main.addEventListener("click", event => {
  const summary=event.target.closest("#events .event-note-details > summary");
  if(summary){
    const details=summary.parentElement;
    if(!details.open)historyNoteIntent.add(details);
    else {historyNoteIntent.delete(details);cancelWithin(details);}
    return;
  }
  const close=event.target.closest("#events [data-event-note-close]");
  if(!close)return;
  const details=close.closest("details"), opener=details.querySelector("summary");
  historyNoteIntent.delete(details);
  cancelWithin(details);
  details.open=false;
  opener.focus({preventScroll:true});
  const rect=opener.getBoundingClientRect(), top=Math.max(0,
    document.querySelector(".top")?.getBoundingClientRect().bottom||0,
    main.querySelector(".record-nav")?.getBoundingClientRect().bottom||0);
  if(rect.top<top+5||rect.bottom>innerHeight-5)opener.scrollIntoView({block:"center"});
});
main.addEventListener("toggle", event => {
  const details=event.target;
  if(!details.matches?.("#events .event-note-details"))return;
  if(details.open && historyNoteIntent.has(details)){
    play(details.querySelector(".event-note-body"),[{opacity:.84,transform:"translateY(4px)"},{opacity:1,transform:"translateY(0)"}],
      {duration:230,easing:"spring",spring:{visualDuration:.21,bounce:0}});
  }else if(!details.open)cancelWithin(details);
  historyNoteIntent.delete(details);
  queueRecordNavigation();
},true);

const eventTones = new Map([["购入","purchase"],["保养","care"],["维修","repair"],["售后","service"],["转手","transfer"]]);
function eventRows(a) {
  return a.length
    ? '<ol class="events">' +
        a
          .map(
            (e) =>
              '<li class="event-row" data-record-entry="'+esc(e.id)+'" data-record-entry-type="event" data-event-tone="'+(eventTones.get(canonicalRecordKind(e.kind))||'neutral')+'"><span class="event-mark">' +
              icon("history") +
              '</span><div class="event-top"><time datetime="'+esc(e.date)+'">' +
              esc(fmtDate(e.date)) +
              '</time><span class="badge">' +
              esc(recordKindLabel(e.kind)) +
              '</span></div><div class="event-info"><strong>' +
              esc(e.title) +
              "</strong>" +
              eventNotes(e) +
              '</div><span class="event-actions">' +
              ib("edit-event", e.id, t("app.editRecordTitle",{title:e.title}), "edit") +
              ib("delete-event", e.id, t("app.deleteRecordTitle",{title:e.title}), "trash") +
              "</span></li>",
          )
          .join("") +
        "</ol>"
    : ("<p class=\"muted-empty\">"+t("app.keep-a-dated-record-of-replacement-parts-repairs-and-maintenance")+"</p>");
}
function fileList(i) {
  const a = i.attachments || [],groups=attachmentDuplicates(a);
  return a.length
    ? '<ul class="files">' +
        a.map(f=>{
          const duplicate=attachmentDuplicateLabel(groups.get(f.id));
          const access=label=>duplicate?[label,duplicate].join(locale()==="en"?", ":"，"):label;
          return '<li class="file-row'+(duplicate?' file-shared-name':'')+'" data-record-entry-type="file" data-record-entry="'+esc(f.id)+'"><span class="file-mark">' +
              icon("doc") +
              '</span><div class="file-info"><strong class="file-name"><a href="' +
              path(i.id) +
              "/attachments/" +
              encodeURIComponent(f.id) +
              '" download'+(duplicate?' aria-label="'+esc(access(t("materials.downloadNamed",{name:f.name})))+'"':'')+'>' +
              esc(f.name) +
              '</a></strong><p class="file-meta">'+
              (duplicate?'<span class="file-duplicate">'+esc(duplicate)+'</span>':"")+
              esc(size(f.size)) +
              (" "+t("app.private-file")+"</p></div>") +
              (["image/png", "image/jpeg", "image/webp"].includes(f.mime)
                ? '<button type="button" class="btn receipt-peek" data-act="preview-file" data-id="' +
                  esc(f.id) +
                  '" aria-label="'+esc(access(t("app.view-document")+(locale()==="en"?" ":"")+f.name))+'">' +
                  icon("eye") +
                  (t("app.view")+"</button>")
                : "") +
              ib("delete-file", f.id, access(t("app.removeAttachmentTitle",{title:f.name})), "trash") +
              "</li>";
        }).join("") +
        "</ul>"
    : ("<p class=\"muted-empty\">"+t("app.keep-invoices-receipts-and-warranty-documents-here")+"</p>");
}
function passList(a = S.passes) {
  return a.length
    ? '<ul class="passes">' +
        a
          .map((p) => {
            const u = shareURL(p.url),
              expiry=timestampParts(p.expires_at,region(),"short"),
              ended =
                p.expires_at && new Date(p.expires_at).getTime() <= Date.now();
            return (
              '<li class="pass-row" data-record-entry-type="pass" data-record-entry="'+esc(p.id)+'"><div class="pass-info"><strong>' +
              (ended ? t("app.expired-handoff-card") : t("app.handoff-card")) +
              ("</strong><p class=\"pass-meta\">"+t("app.expires")+" ") +
              (expiry?'<time datetime="'+esc(expiry.iso)+'">'+esc(expiry.full)+'</time>':esc(t("app.not-provided"))) +
              " · " +
              esc(
                [
                  t("app.name"),
                  ...(p.fields || []).map((x) => fields()[x]).filter(Boolean),
                ].join(locale()==="en"?", ":"、"),
              ) +
              "</p>" +
              (u && !ended
                ? '<a class="pass-url" href="' +
                  esc(u) +
                  ("\" target=\"_blank\" rel=\"noopener noreferrer\">"+t("app.view-card")+"</a>")
                : "") +
              "</div>" +
              (u && !ended ? ib("copy", p.id, t("app.copy-handoff-link"), "copy") : "") +
              ib("revoke", p.id, t("app.revoke-handoff-card"), "x") +
              "</li>"
            );
          })
          .join("") +
        "</ul>"
    : ("<p class=\"muted-empty\">"+t("app.no-handoff-cards-yet-choose-which-fields-to-share")+"</p>");
}
let recordNavFrame = 0;
function syncRecordNavigation() {
  const nav = main.querySelector(".record-nav");
  if (!nav) return;
  if(getComputedStyle(nav).position==="sticky"){
    const offset=Math.ceil(nav.getBoundingClientRect().height)+12+"px";
    if(document.documentElement.style.getPropertyValue("--record-navigation-offset")!==offset)document.documentElement.style.setProperty("--record-navigation-offset",offset);
  }
  const links = Array.from(nav.querySelectorAll("[data-id]"));
  const top = Math.max(0, nav.getBoundingClientRect().bottom) + 4,
    bottom = window.innerHeight;
  // In the two-column layout a single reading line crosses both columns;
  // prefer the closest heading, then the leading column at the same baseline.
  const visible = links.map(link => {
    const section = document.getElementById(link.dataset.id);
    return section && main.contains(section) ? {link, section, rect:section.getBoundingClientRect()} : null;
  }).filter(entry => {
    if (!entry) return false;
    const r = entry.rect;
    return Math.min(r.bottom, bottom) - Math.max(r.top, top) >= Math.min(44, r.height / 3);
  });
  const active = document.activeElement;
  let current = visible.find(entry => entry.section.contains(active));
  if(!current&&visible.length){
    // A large facts panel may extend alongside a scrolled file or history
    // list. Choose the real reading content rather than that panel's bounds
    // when its heading is no longer around the reading line.
    const line=top+12;
    const distance=r=>Math.max(r.top-line,line-r.bottom,0);
    const area=r=>Math.max(0,Math.min(r.bottom,bottom)-Math.max(r.top,top))*Math.max(0,Math.min(r.right,innerWidth)-Math.max(r.left,0));
    const side=main.querySelector('.detail-side')?.getBoundingClientRect(),stripe=main.querySelector('.detail-main')?.getBoundingClientRect();
    if(side&&stripe&&stripe.left>=side.right){
      const coverage=visible.map(entry=>({entry,rows:Array.from(entry.section.querySelectorAll('[data-record-entry]')).reduce((sum,node)=>sum+area(node.getBoundingClientRect()),0),area:area(entry.rect)})).sort((a,b)=>b.rows-a.rows);
      const primary=coverage[0],other=Math.max(0,...coverage.filter(entry=>entry!==primary).map(entry=>entry.area));
      // In parallel columns a clearly dominant timeline remains the current
      // section even if a short neighboring heading intersects the reading line.
      if(primary&&primary.rows>=primary.entry.rect.width*88&&primary.rows>other*2)current=primary.entry;
    }
    const headings=visible.flatMap(entry=>{
      const r=entry.section.querySelector('.panel-heading')?.getBoundingClientRect();
      return r&&r.bottom>top&&r.top<bottom?[{entry,d:distance(r)}]:[];
    }).sort((a,b)=>a.d-b.d);
    const rows=visible.flatMap(entry=>Array.from(entry.section.querySelectorAll('[data-record-entry]')).flatMap(node=>{
      const r=node.getBoundingClientRect();return r.bottom>top&&r.top<bottom?[{entry,d:distance(r)}]:[];
    })).sort((a,b)=>a.d-b.d);
    if(!current&&rows[0]?.d<=64&&(!headings[0]||headings[0].entry===rows[0].entry||headings[0].d>rows[0].d+16))current=rows[0].entry;
  }
  if (!current && visible.length) {
    const line = top + 12;
    const ahead = visible.filter(entry => entry.rect.top <= line + 1);
    const pool = ahead.length ? ahead : visible;
    pool.sort((a,b) => {
      const delta = ahead.length ? b.rect.top-a.rect.top : a.rect.top-b.rect.top;
      return Math.abs(delta) > 1 ? delta : a.rect.left-b.rect.left;
    });
    current = pool[0];
  }
  for (const link of links) {
    if (link === current?.link) {
      if (!link.hasAttribute("aria-current")) link.setAttribute("aria-current", "location");
    } else if (link.hasAttribute("aria-current")) link.removeAttribute("aria-current");
  }
}
function queueRecordNavigation() {
  if (recordNavFrame) return;
  recordNavFrame = requestAnimationFrame(() => {
    recordNavFrame = 0;
    syncRecordNavigation();
  });
}
window.addEventListener("scroll", queueRecordNavigation, {passive:true});
window.addEventListener("resize", queueRecordNavigation, {passive:true});
main.addEventListener("focusin", queueRecordNavigation);
main.addEventListener("focusout", queueRecordNavigation);
function detailMarkup(i,passes) {
  return '<div class="record-topline"><a class="back" href="#items">' +
    icon("back") +
    (t(visitMatchesRecord()?"materials.back":"app.my-items")+"</a>") +
    (S.archiveAvailable
      ? '<button type="button" class="record-life-link ' +
        (i.archived_at ? "is-archived" : "") +
        ("\" data-act=\"jump-record\" data-id=\"record-lifecycle\" aria-label=\""+t("app.manage-record-status")) +
        (i.archived_at ? t("app.archived") : t("app.active-record")) + '">' +
        '<span class="record-life-indicator" aria-hidden="true"></span><span>' +
        (i.archived_at ? t("app.archived") : t("app.active-record")) +
        ("</span><small>"+t("app.manage")+"</small>") + icon("arrow") + '</button>'
      : "") +
    "</div>"+materialNotice()+'<div class="detail-hero">' +
    art(i) +
    ("<div class=\"detail-title\"><span class=\"eyebrow\">"+t("app.item-record-2")+"</span><h1>") +
    esc(i.name) +
    "</h1><p>" +
    esc(
      [i.brand, i.model].filter(Boolean).join(" · ") ||
        i.category ||
        t("app.private-item"),
    ) +
    '</p></div><div class="row-actions">' +
    ((!i.archived_at && !attachmentN(i))
      ? btn("upload", t("app.save-original-documents"), "clip", "btn-primary", true) + btn("edit", t("app.edit-item"), "edit", "", true)
      : "") +
    '<a class="btn ' +
    (!i.archived_at && !attachmentN(i) ? "" : "btn-primary") +
    '" href="#case/' +
    encodeURIComponent(i.id) +
    '">' +
    icon("doc") +
    ('<span class="record-action-label">'+t("app.create-service-packet")+"</span></a>") +
    ((i.archived_at || attachmentN(i)) ? btn("edit", t("app.edit-item"), "edit", "", true) : "") +
    "</div></div>" +
    ("<nav class=\"record-nav\" aria-label=\""+t("app.record-navigation")+"\">") +
    [
      ["record-dates", t("app.dates-2"), "calendar", t("app.navShort.dates")],
      ["files", t("app.documents-files"), "clip", t("app.navShort.files")],
      ["events", t("app.history"), "history", t("app.navShort.history")],
      ["record-facts", t("app.item-details"), "tag", t("app.navShort.details")],
      ["passes", t("app.handoff-card"), "share", t("app.navShort.handoff")],
      ["record-export", t("app.export-record"), "down", t("app.navShort.export")],
    ]
      .map(
        ([target, label, symbol, short]) =>
          '<button type="button" data-act="jump-record" data-id="' +
          target +
          '" aria-label="' +
          label +
          '">' +
          icon(symbol) +
          '<span class="record-wide-label">' +
          label +
          '</span><span class="record-short-label" aria-hidden="true">' +
          short +
          "</span></button>",
      )
      .join("") +
    '</nav><div class="detail-layout"><aside class="detail-side"><section class="panel quick-dates" id="record-dates" tabindex="-1" aria-labelledby="record-dates-heading"><div class="panel-heading"><h2 id="record-dates-heading">' +
    icon("calendar") +
    ('<span class="record-panel-label">'+t("app.dates-2")+"</span></h2></div><div class=\"deadline-stack\">") +
    dateTile(t("app.return-deadline"), i.return_until) +
    dateTile(t("app.warranty-deadline-2"), i.warranty_until) +
    '</div></section><section class="panel record-facts" id="record-facts" tabindex="-1" aria-labelledby="record-facts-heading"><div class="panel-heading"><h2 id="record-facts-heading">' +
    icon("tag") +
    ('<span class="record-panel-label">'+t("app.item-details")+"</span></h2></div>") +
    facts(i) +
    '</section></aside><div class="detail-main"><section class="panel" id="files" tabindex="-1" aria-labelledby="files-heading"><div class="panel-heading"><h2 id="files-heading">' +
    icon("clip") +
    ('<span class="record-panel-label">'+t("app.documents-files")+"</span></h2>") +
    btn("upload", t("app.add-files"), "plus", "", true) +
    "</div>" +
    fileList(i) +
    '</section><section class="panel" id="events" tabindex="-1" aria-labelledby="events-heading"><div class="panel-heading"><h2 id="events-heading">' +
    icon("history") +
    ('<span class="record-panel-label">'+t("app.history")+"</span></h2>") +
    btn("event", t("app.add-record"), "plus", "", true) +
    "</div>" +
    (visitMatchesRecord()&&materialVisit.historyState&&!materialVisit.historyReset&&!materialVisit.missing?
      '<div class="material-notice material-history-note"><span>'+esc(t("materials.historyLocated"))+'</span><button type="button" class="btn" data-material-history-reset>'+esc(t("materials.restoreHistory"))+'</button></div>':"")+
    '<div data-record-search></div>' +
    '</section><section class="panel" id="passes" tabindex="-1" aria-labelledby="passes-heading"><div class="panel-heading"><h2 id="passes-heading">' +
    icon("share") +
    ('<span class="record-panel-label">'+t("app.handoff-card")+"</span></h2>") +
    btn("share", t("app.create-handoff-card"), "share", "", true) +
    ("</div><p class=\"section-sub\">"+t("app.give-the-next-owner-a-snapshot-of-selected-details-your-original-rec")+"</p>") +
    passList(passes) +
    '</section><section class="panel quick-export" id="record-export" tabindex="-1" aria-labelledby="record-export-heading"><div class="panel-heading"><h2 id="record-export-heading">' +
    icon("down") +
    ('<span class="record-panel-label">'+t("app.export-record")+"</span></h2></div><p class=\"section-sub\">"+t("app.save-the-complete-item-record-history-and-original-documents-to-your")+"</p><div class=\"panel-actions\"><a class=\"btn\" href=\"") +
    path(i.id) +
    '/export.zip'+(locale()==='en'?'?lang=en':'')+'" download>' +
    icon("down") +
    ('<span class="record-action-label">'+t("app.download-full-record")+"</span></a></div></section></div></div>") +
    (S.archiveAvailable
      ? '<section class="record-state ' +
        (i.archived_at ? "record-archived" : "") +
        '" id="record-lifecycle" tabindex="-1" aria-labelledby="record-lifecycle-heading"><div>' +
        icon(i.archived_at ? "archive" : "box") +
        '<span><strong id="record-lifecycle-heading">' +
        (i.archived_at ? t("app.archived") : t("app.active-record")) +
        "</strong><small>" +
        (i.archived_at
          ? archiveDay(i.archived_at) + (" "+t("app.archived-excluded-from-active-items-and-reminders"))
          : t("app.archive-an-item-after-returning-it-handing-it-off-or-retiring-it")) +
        "</small></span></div>" +
        btn(
          i.archived_at ? "restore-item" : "archive-item",
          i.archived_at ? t("app.restore-to-active") : t("app.archive-item"),
          i.archived_at ? "history" : "archive",
        ) +
        "</section>"
      : "") +
    ("<div class=\"data-destructive\"><button type=\"button\" data-act=\"delete-item\">"+t("app.permanently-delete-this-item")+"</button></div>");
}
const orderedHistory=i=>(i.events||[]).slice().sort((a,b)=>String(b.date).localeCompare(String(a.date)));
function detail() {
  const i = S.item;
  if (!i) return;
  checkMaterialEntry(i);
  document.title = i.name + (" "+t("app.foliorill"));
  document.querySelector("#workspace-location-text").textContent = t("app.item-record");
  main.innerHTML=detailMarkup(i,S.passes);
  if (!historyBrowse || historyBrowse.id!==i.id || historyBrowse.account!==S.viewer)
    historyBrowse={id:i.id,account:S.viewer,state:recordSearchState()};
  historyControls=mountRecordSearch(main.querySelector("#events [data-record-search]"),{
    records:orderedHistory(i),state:visitMatchesRecord()&&materialVisit.historyState&&!materialVisit.historyReset?materialVisit.historyState:historyBrowse.state,renderRows:eventRows,onLayout:queueRecordNavigation,
    locked:()=>S.stale,
  });
  queueRecordNavigation();
}
function label(l, child, cl = "") {
  return (
    '<label class="field ' +
    cl +
    '"><span>' +
    l +
    "</span>" +
    child +
    "</label>"
  );
}
const fi = (n, v = "", extra = "") =>
  '<input name="' + n + '" value="' + esc(v ?? "") + '" ' + extra + ">";
const opts = (a, v, display=x=>x) =>
  a
    .map(
      (x) =>
        '<option value="' +
        esc(x) +
        '"' +
        (x === v ? " selected" : "") +
        ">" +
        esc(display(x)) +
        "</option>",
    )
    .join("");
const dialogFrame = (heading, subject, body, action, style = "btn-primary", editor = "") =>
  '<form id="modal-form" autocomplete="off"'+(editor?' data-editor="'+esc(editor)+'"':'')+'><div class="dhead"><div><span class="eyebrow">' +
  esc(subject) +
  '</span><h2 id="dialog-title">' +
  esc(heading) +
  "</h2></div>" +
  ib("close", "", t("app.close"), "x") +
  '</div><div class="dbody">' +
  body +
  ("<div class=\"alert alert-error\" id=\"form-error\" role=\"alert\" hidden></div></div><div class=\"dfoot\"><button type=\"button\" class=\"btn\" data-act=\"close\">"+t("app.cancel")+"</button><button class=\"btn ") +
  style +
  '" type="submit">' +
  esc(action) +
  "</button></div></form>";
let handler = null,
  pending = false,
  dirty = false,
  cleanForm = "",
  dialogOpener = null;
function confirmUnfinished(event) {
  if (!dirty || !dialog.open) return;
  event.preventDefault();
  event.returnValue = "";
}
function setDirty(value) {
  const next = !!value;
  if (next === dirty) return;
  dirty = next;
  if (dirty) window.addEventListener("beforeunload", confirmUnfinished);
  else window.removeEventListener("beforeunload", confirmUnfinished);
}
function comparableForm(form) {
  if (!form || form.querySelector(".receipt-intake")) return "";
  return JSON.stringify(Array.from(new FormData(form), ([name, value]) => [name,
    typeof value === "string" ? value : [value.name, value.size, value.lastModified]]));
}
// Browsers do not fire beforeunload for Back and Forward between item fragments.
let routePosition = Number.isSafeInteger(history.state?.folioRoute) ? history.state.folioRoute : 0;
let activeURL = location.href, restoringRoute = false, requestedMove = null;
function rememberPosition(index) {
  history.replaceState({...history.state, folioRoute:index}, "");
}
rememberPosition(routePosition);
function navigateWorkspace(event) {
  if (event.newURL !== location.href) return;
  if (restoringRoute && location.href===activeURL) {
    restoringRoute=false;
    if (requestedMove && dirty && !pending) {
      dialog.querySelector("#discard-panel")?.remove();
      requestClose(true);
    } else requestedMove=null;
    return;
  }
  let index=history.state?.folioRoute;
  if (!Number.isSafeInteger(index) || (index===routePosition && location.href!==activeURL)) {
    index=routePosition+1;
    rememberPosition(index);
  }
  if (dialog.open && (dirty || pending) && location.href!==activeURL) {
    // Restore the existing history entry, rather than replacing its neighbour
    // or pushing duplicates. Keep the form and locally selected files alive.
    requestedMove=pending ? null : {delta:index-routePosition};
    restoringRoute=true;
    history.go(routePosition-index);
    return;
  }
  restoringRoute=false; requestedMove=null;
  activeURL=location.href; routePosition=index;
  route();
}
function requestClose(leaving=false) {
  if (pending) return;
  if (!dirty || !dialog.querySelector("#modal-form")) {
    dialog.close();
    return;
  }
  const existing = dialog.querySelector("#discard-panel");
  if (existing) {
    existing.querySelector("[data-act=keep]").focus();
    return;
  }
  const block = document.createElement("div");
  block.id = "discard-panel";
  block.setAttribute("role", "status");
  block.className = "discard-panel";
  const uncertain=dialog.querySelector("[data-create-unconfirmed]")?.dataset.createUnconfirmed;
  block.innerHTML = uncertain
    ? '<strong>'+esc(t("app.unconfirmedClose",{destination:uncertain})) + ("</strong><div class=\"row-actions\"><button type=\"button\" class=\"btn\" data-act=\"keep\">"+t("app.back-to-review")+"</button><button type=\"button\" class=\"btn btn-quiet\" data-act=\"discard\">"+t("app.close-form")+"</button></div>")
    : '<strong>'+(leaving?t("app.you-have-unsaved-changes-leave-this-page"):t("app.discard-unsaved-changes"))+("</strong><div class=\"row-actions\"><button type=\"button\" class=\"btn\" data-act=\"keep\">"+t("app.keep-editing")+"</button><button type=\"button\" class=\"btn btn-danger\" data-act=\"discard\">")+(leaving?t("app.discard-and-leave"):t("app.discard-changes"))+'</button></div>';
  dialog.querySelector(".dbody").append(block);
  block.querySelector("[data-act=keep]").focus();
}
let receiptPreviewURL = null, receiptReader = null, receiptIntake = null;
function releaseIntake() {
  receiptIntake?.destroy();
  receiptIntake = null;
  dialog.classList.remove("receipt-intake-dialog");
}
function clearReceiptPreview() {
  receiptReader?.destroy();
  receiptReader = null;
  dialog.classList.remove("receipt-reader-dialog","same-name-preview");
  if (receiptPreviewURL) {
    URL.revokeObjectURL(receiptPreviewURL);
    receiptPreviewURL = null;
  }
}
async function receiptPreview(id) {
  const i = S.item,
    f = i?.attachments?.find((x) => x.id === id);
  if (!f || !["image/png", "image/jpeg", "image/webp"].includes(f.mime)) return;
  const tick = S.route;
  const duplicate=attachmentDuplicateLabel(attachmentDuplicates(i.attachments||[]).get(id));
  const visibleName=duplicate?[f.name,duplicate].join(locale()==="en"?", ":"，"):f.name;
  const identity=duplicate?
    '<div class="file-preview-kicker"><span class="eyebrow">'+t("app.original-document")+'</span><span class="file-duplicate">'+esc(duplicate)+'</span></div>'+
    '<h2 id="dialog-title" aria-label="'+esc(visibleName)+'">'+esc(f.name)+'</h2>':
    '<span class="eyebrow">'+t("app.original-document")+'</span><h2 id="dialog-title">'+esc(f.name)+'</h2>';
  openModal(
    '<div class="dhead"><div>'+identity+"</div>" +
      ib("close", "", t("app.close"), "x") +
      ("</div><div class=\"dbody receipt-image reader-host\"></div><div class=\"dfoot\"><button type=\"button\" class=\"btn\" data-act=\"close\">"+t("app.close")+"</button><a class=\"btn btn-primary\" href=\"") +
      path(i.id) +
      "/attachments/" +
      encodeURIComponent(id) +
      '" download'+(duplicate?' aria-label="'+esc([t("materials.downloadNamed",{name:f.name}),duplicate].join(locale()==="en"?", ":"，"))+'"':"")+'>' +
      icon("down") +
      (t("app.download-original")+"</a></div>"),
    null,
  );
  dialog.classList.add("receipt-reader-dialog");
  dialog.classList.toggle("same-name-preview",Boolean(duplicate));
  // A different preview starts with its own original name and controls.
  dialogBody.scrollTop=0;
  dialogBody.scrollLeft=0;
  const frame = dialogBody.querySelector(".receipt-image"), reader=mountReceiptReader(frame);
  receiptReader=reader;
  const current = () =>
    receiptReader===reader && frame.isConnected && dialog.open && !S.stale && tick === S.route;
  try {
    const blob = await api(
      path(i.id) + "/attachments/" + encodeURIComponent(id),
      { download: "image", headers: { Accept: f.mime } },
    );
    if (!current()) return;
    receiptPreviewURL = URL.createObjectURL(blob);
    reader.show(receiptPreviewURL,visibleName);
  } catch (err) {
    if (current()) reader.fail(safeError(err));
  }
}
function openModal(html, fn) {
  clearReceiptPreview();
  releaseIntake();
  const before = document.activeElement;
  if (
    before instanceof HTMLElement &&
    before.matches("[data-act]") &&
    !dialog.contains(before)
  )
    dialogOpener = { act: before.dataset.act, id: before.dataset.id || "",
      item: before.closest("#events") ? S.item?.id : null };
  if (dialog.open) dialog.close();
  dialogBody.innerHTML = html;
  handler = fn;
  pending = false;
  setDirty(false);
  cleanForm = comparableForm(dialogBody.querySelector("#modal-form"));
  dialog.showModal();
  const target =
    dialog.querySelector("[autofocus]") ||
    dialog.querySelector("input:not([type=hidden]),select,textarea") ||
    dialog.querySelector("button[type=submit]");
  if (target) target.focus({ preventScroll: true });
}
function formError(message) {
  const e = dialogBody.querySelector("#form-error");
  if (e) {
    e.textContent = message;
    e.hidden = false;
    e.scrollIntoView({ block: "nearest" });
  }
}
const recordLabels = ()=>({
  name: t("app.item-name"),
  category: t("app.category"),
  brand: t("app.brand"),
  model: t("app.model"),
  purchased_on: t("app.purchase-date"),
  return_until: t("app.return-deadline-2"),
  warranty_until: t("app.warranty-deadline"),
  merchant: t("app.seller"),
  serial: t("app.serial-number"),
  price: t("app.amount-paid"),
  currency: t("app.currency"),
  notes: t("app.notes"),
});
const fieldText = (value) => String(value ?? "").trim();
function recordEditor(original, {
  labels = recordLabels(),
  endpoint = path(original.id),
  project = item => item,
  missing = t("app.this-item-record-was-removed"),
  retryMessage = "",
} = {}) {
  let current = original;
  const originalRecord = project(original);
  const getRecord = item => {
    const record = project(item);
    if (!record) throw Error(missing);
    return record;
  };
  let comparisons = new Map();
  function changes(form, values) {
    const diff = {},
      unresolved = [],
      next = new Map();
    const savedRecord = getRecord(current);
    for (const key of Object.keys(labels)) {
      const base = fieldText(originalRecord[key]),
        mine = fieldText(values[key]),
        latest = fieldText(savedRecord[key]);
      if (mine === base || mine === latest) continue;
      if (base !== latest) {
        const prior = comparisons.get(key);
        const control = form.querySelector('[data-resolve="' + key + '"]');
        const choice =
          prior?.mine === mine && prior.latest === latest ? control?.value : "";
        next.set(key, { mine, latest, choice });
        if (choice === "current") continue;
        if (choice !== "mine") unresolved.push(key);
      }
      diff[key] = values[key];
    }
    if (unresolved.length) {
      comparisons = next;
      let panel = form.querySelector("#edit-conflicts");
      if (!panel) {
        panel = document.createElement("section");
        panel.id = "edit-conflicts";
        panel.className = "edit-conflicts";
        form.querySelector("#form-error").before(panel);
      }
      panel.innerHTML =
        ("<h3>"+t("app.this-record-has-changed-elsewhere")+"</h3><p>"+t("app.other-fields-will-be-merged-automatically-choose-the-value-to-keep-f")+"</p>") +
        Array.from(
          next,
          ([key, v]) =>
            '<div class="conflict-field"><h4>' +
            esc(labels[key]) +
            ("</h4><dl><dt>"+t("app.saved-value")+"</dt><dd>") +
            esc(v.latest || t("app.empty")) +
            ("</dd><dt>"+t("app.your-value")+"</dt><dd>") +
            esc(v.mine || t("app.empty")) +
            "</dd></dl>" +
            label(
              labels[key] + t("app.which-value-should-be-kept"),
              '<select data-resolve="' +
                key +
                ("\"><option value=\"\">"+t("app.choose-an-option")+"</option><option value=\"current\" ") +
                (v.choice === "current" ? "selected" : "") +
                (">"+t("app.keep-saved-value")+"</option><option value=\"mine\" ") +
                (v.choice === "mine" ? "selected" : "") +
                (">"+t("app.keep-my-value")+"</option></select>"),
            ) +
            "</div>",
        ).join("");
      panel.querySelector('[data-resolve="' + unresolved[0] + '"]').focus();
      throw Error(t("app.not-submitted-yet-your-entries-are-preserved-review-the-changed-fiel"));
    }
    return diff;
  }
  return async (form, values) => {
    for (let attempt = 0; attempt < 2; attempt++) {
      const diff = changes(form, values);
      if (!Object.keys(diff).length) {
        const latest = (await api(path(original.id))).item;
        getRecord(latest);
        return latest;
      }
      try {
        return (
          await api(endpoint, {
            method: "PATCH",
            headers: { "If-Match": '"' + current.updated_at + '"' },
            body: diff,
          })
        ).item;
      } catch (e) {
        if (e.status === 404) throw Error(missing);
        if (retryMessage && (!e.status || e.status >= 500)) throw Error(retryMessage);
        if (e.status !== 412) throw e;
        current = (await api(path(original.id))).item;
        if (attempt)
          throw Error(
            t("app.this-record-has-changed-again-your-entries-are-preserved-select-save"),
          );
      }
    }
  };
}
// Independent forms represent separate intentions, including two deliberately identical records.
function manualEntry(enabled,{action,noun,destination}) {
  const key=enabled ? Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,"0")).join("") : null;
  let pendingBody=null,firstAttemptAt=0,locked=[];
  return {async save(form,prepare,post) {
    if(!key) return post(prepare(),{});
    if(pendingBody && Date.now()-firstAttemptAt>=24*60*60*1000)
      throw Error(t("app.expiredReview",{destination}));
    const body=pendingBody||prepare();
    if(!pendingBody){
      firstAttemptAt=Date.now();
      locked=[...form.querySelectorAll("input,select,textarea")].filter(el=>!el.disabled);
      for(const field of locked)field.disabled=true;
    }
    try{
      const result=await post(body,{"Idempotency-Key":key});
      delete form.dataset.createUnconfirmed;
      return result;
    }catch(error){
      if(S.stale)throw error;
      if(!error.status||error.status>=500){
        pendingBody=body;
        setDirty(true);
        form.dataset.createUnconfirmed=destination;
        const scrollArea=form.querySelector(".dbody");
        if(scrollArea){
          scrollArea.tabIndex=0;
          scrollArea.setAttribute("role","group");
          scrollArea.setAttribute("aria-label",t("app.your-entries"));
        }
        form.querySelector("[type=submit]").textContent=t("app.confirm-save-result");
        throw Error(t("app.unconfirmedSave",{noun}));
      }
      // Once an earlier success is possible, never silently recycle its key after a conflict or deletion.
      if(error.status!==401 && !(pendingBody && [404,409,410].includes(error.status))){
        pendingBody=null;
        delete form.dataset.createUnconfirmed;
        const scrollArea=form.querySelector(".dbody");
        if(scrollArea){
          scrollArea.removeAttribute("tabindex");
          scrollArea.removeAttribute("role");
          scrollArea.removeAttribute("aria-label");
        }
        for(const field of locked)field.disabled=false;
        form.querySelector("[type=submit]").textContent=action;
      }
      throw error;
    }
  }};
}
function itemForm(edit = false) {
  const i = edit ? S.item : {};
  if (!i) return;
  const merge = edit ? recordEditor(i) : null;
  const entry=manualEntry(!edit && S.creationIdempotency,{action:t("app.create-record"),noun:t("app.new-record"),destination:t("app.collection")});
  const content=itemEditorFields(i,{
    defaults:categories(),known:S.items.map(item=>item.category),label,fi,opts,esc,
  });
  openModal(
    dialogFrame(
      edit ? t("app.edit-item") : t("app.add-item"),
      edit ? t("app.item-record") : t("app.item-record-only-a-name-is-required"),
      content,
      edit ? t("app.save-changes") : t("app.create-record"),
      "btn-primary","item",
    ),
    async (form) => {
      const prepare=()=>readItemEditor(form);
      const item=edit ? await merge(form,prepare()) : await entry.save(form,prepare,async(body,headers)=>{
        const {item}=await api("/api/items",{method:"POST",body,headers});
        if(!item?.id)throw Error(t("app.the-save-response-was-incomplete"));
        return item;
      });
      upsert(item);
      if (edit) {
        detail();
        notify(t("app.item-details-updated"));
      } else {
        S.ready = true;
        location.hash = itemUrl(item.id);
        notify(t("app.item-record-created"));
      }
    },
  );
  mountItemEditor(dialogBody.querySelector("#modal-form"));
}
function eventForm(id = null) {
  const i = S.item;
  if (!i) return;
  const event = id ? i.events?.find(record => record.id === id) : null;
  if (id && !event) return;
  const entry = manualEntry(S.eventIdempotency,{action:t("app.save-record"),noun:t("app.save-record"),destination:t("app.this-item-record")});
  const merge = event ? recordEditor(i,{
    labels: {title:t("app.record-title"),kind:t("app.type"),date:t("app.dates"),notes:t("app.details")},
    endpoint: path(i.id)+"/events/"+encodeURIComponent(event.id),
    project: item => item?.events?.find(record => record.id === event.id),
    missing: t("app.this-entry-was-removed-and-cannot-be-edited-your-entries-are-still-h"),
    retryMessage: t("app.we-have-not-received-confirmation-select-save-changes-again-to-check"),
  }) : null;
  const kind = event?.kind || t("app.maintenance",{},"zh-CN");
  const kinds = eventKinds().includes(kind) ? eventKinds() : [...eventKinds(),kind];
  const content =
    label(
      (t("app.record-title")+" <span aria-hidden=\"true\">*</span>"),
      fi("title",event?.title || "",("required maxlength=\"160\" autofocus placeholder=\""+t("app.for-example-replaced-the-first-filter")+"\"")),
    ) +
    '<div class="field-grid">' +
    label(t("app.type"),'<select name="kind">'+opts(kinds,kind,recordKindLabel)+"</select>") +
    label((t("app.dates")+" <span aria-hidden=\"true\">*</span>"),fi("date",event?.date || localDay(),'type="date" required')) +
    "</div>" +
    label(t("app.details-optional"),("<textarea name=\"notes\" maxlength=\"4000\" rows=\"4\" placeholder=\""+t("app.service-provider-outcome-or-next-steps")+"\">")+esc(event?.notes || "")+"</textarea>");
  openModal(
    dialogFrame(event ? t("app.edit-history-entry") : t("app.add-history-entry"),i.name,content,event ? t("app.save-changes") : t("app.save-record"),"btn-primary","event"),
    async (f) => {
      const prepare = () => {
        const b=Object.fromEntries(new FormData(f));
        if(!b.title.trim())throw Error(t("app.enter-a-record-title"));
        return b;
      };
      const item = event ? await merge(f,prepare()) : await entry.save(f,prepare,async(body,headers)=>{
        const {item}=await api(path(i.id)+"/events",{method:"POST",body,headers});
        if(!item?.id)throw Error(t("app.the-save-response-was-incomplete"));
        return item;
      });
      upsert(item);
      detail();
      notify(event ? t("app.record-updated") : t("app.record-saved"));
    },
  );
  // Pointer activation in some browsers does not focus the button first.
  if (event) dialogOpener={act:"edit-event",id:event.id,item:i.id};
}
function uploadForm() {
  const item = S.item, tick = S.route;
  if (!item) return;
  let intake;
  openModal(
    dialogFrame(t("app.add-documents-or-files"), item.name, intakeContent(), t("app.save-files")),
    async () => {
      const count = await intake.save();
      if (count === false) return false;
      notify(count === 1 ? t("app.file-saved") : tn("app.filesSaved",count));
    },
  );
  const form = dialogBody.querySelector("form");
  const active = () => !S.stale && S.route === tick && S.item?.id === item.id &&
    form.isConnected && dialog.open && dialogBody.contains(form);
  dialog.classList.add("receipt-intake-dialog");
  receiptIntake = intake = mountReceiptIntake(form, {
    active, savedCount: attachmentN(item), idempotent: S.attachmentIdempotency,
    onDirty: (value) => { if (active()) setDirty(value); },
    sendFile: async (file, token) => {
      const data = new FormData();
      data.append("file", file);
      const result = await api(path(item.id) + "/attachments", {
        method: "POST", body: data,
        headers: S.attachmentIdempotency ? {"Idempotency-Key": token} : {},
      });
      if (!active()) throw Error(t("app.you-have-left-this-record"));
      upsert(result.item);
      detail();
      return attachmentN(result.item);
    },
  });
}
function shareChoices(i,selected=new Set()){
  const options=Object.keys(fields()).filter(key=>i[key]);
  return options.length?options.map(key=>
    '<label class="choice share-choice"><input name="fields" value="'+key+'" type="checkbox"'+(selected.has(key)?' checked':'')+'>'+
    '<span><strong>'+esc(fields()[key])+'</strong><small>'+esc(key.endsWith('_on')||key.endsWith('_until')?fmtDate(i[key]):i[key])+'</small></span></label>').join(""):
    ("<p class=\"hint\">"+t("app.only-the-item-name-is-available-to-share")+"</p>");
}
function shareForm() {
  let i = S.item;
  const entry=manualEntry(S.passIdempotency,{action:t("app.create-handoff-card-2"),noun:t("app.create-handoff-card-2"),destination:t("app.the-handoff-card-for-this-item")});
  const content =
    ("<p class=\"help\">"+t("app.the-name-is-always-shown-choose-any-other-details-to-share-the-recip")+"</p>")+
    ("<div class=\"share-visible-name\"><span>"+t("app.name-always-shown")+"</span><strong data-share-name>")+esc(i.name)+'</strong></div>'+
    '<p id="share-review" class="share-review" role="status" tabindex="-1" hidden></p>'+
    '<div class="choices" data-share-choices>'+shareChoices(i)+'</div>' +
    label(
      t("app.link-expires-in"),
      ("<select name=\"days\"><option value=\"7\">"+t("app.7-days")+"</option><option value=\"1\">"+t("app.1-day")+"</option><option value=\"30\">"+t("app.30-days")+"</option><option value=\"90\">"+t("app.90-days")+"</option></select>"),
    ) +
    ("<p class=\"hint\">"+t("app.price-serial-number-seller-private-notes-and-files-remain-private-re")+"</p>");
  openModal(
    dialogFrame(t("app.create-handoff-card"), i.name, content, t("app.create-handoff-card-2"),"btn-primary","share"),
    async (f) => {
      const prepare=()=>{const fd=new FormData(f);return {fields:fd.getAll("fields"),expires_days:Number(fd.get("days"))};};
      let pass,replayed=false;
      try{
        pass=await entry.save(f,prepare,async(body,headers)=>{
          const value=await api(path(i.id)+"/passes",{method:"POST",body,headers:{...headers,"If-Match":'"'+i.updated_at+'"'}});
          if(!value?.pass?.id || !shareURL(value.pass.url))throw Error(t("app.the-handoff-link-response-was-incomplete"));
          replayed=value.replayed===true;
          return value.pass;
        });
      }catch(error){
        if(error.status!==412||S.stale)throw error;
        const selected=new Set(prepare().fields), latest=(await api(path(i.id))).item;
        if(!dialog.open||!dialogBody.contains(f)||S.item?.id!==i.id||latest?.id!==i.id)return false;
        const removed=[...selected].filter(key=>!latest[key]);
        i=latest;refreshDetailView(i,S.passes);
        f.querySelector('.eyebrow').textContent=i.name;
        f.querySelector('[data-share-name]').textContent=i.name;
        f.querySelector('[data-share-choices]').innerHTML=shareChoices(i,selected);
        const review=f.querySelector('#share-review');
        review.textContent=t("app.the-item-has-changed-review-the-new-name-and-fields-below-before-cre")+
          (removed.length?t("app.removed-unavailable-fields")+removed.map(key=>fields()[key]).join(locale()==="en"?", ":"、")+(locale()==="en"?".":"。"):"");
        review.hidden=false;setDirty(true);review.focus({preventScroll:true});review.scrollIntoView({block:'nearest'});
        return false;
      }
      if(replayed){
        // The recovered link is the original confirmed snapshot. A subsequent
        // new card should nevertheless start with the current private record.
        // Never delay delivery of that valid link on an unavailable read.
        const read=new AbortController(), deadline=setTimeout(()=>read.abort(),1500);
        try{
          const latest=(await api(path(i.id),{readOnly:true,cache:"no-store",signal:read.signal})).item;
          if(!S.stale&&S.item?.id===i.id&&latest?.id===i.id)refreshDetailView(latest,S.passes);
        }catch{if(!S.stale)recordRefreshAfterDialog=true;}
        finally{clearTimeout(deadline);}
        if(S.stale||S.item?.id!==i.id||!dialogBody.contains(f))return false;
      }
      listRevision++;recordChangedLocally(i.id);
      S.passes = [pass, ...S.passes.filter(p=>p.id!==pass.id)];
      detail();
      const u = shareURL(pass.url);
      if (u) setTimeout(() => displayLink(u), 0);
      else notify(t("app.handoff-card-created"));
    },
  );
}
function displayLink(u) {
  openModal(
    ("<div class=\"dhead\"><div><span class=\"eyebrow\">"+t("app.handoff-card")+"</span><h2 id=\"dialog-title\">"+t("app.link-created")+"</h2></div>") +
      ib("close", "", t("app.close"), "x") +
      ("</div><div class=\"dbody\"><p>"+t("app.send-the-link-to-the-recipient-you-can-revoke-it-at-any-time-copies-")+"</p>") +
      label(
        t("app.handoff-link"),
        '<input readonly autofocus id="share-value" value="' + esc(u) + '">',
      ) +
      '<span id="copy-result" role="status" aria-live="polite" class="hint"></span></div><div class="dfoot handoff-link-actions"><a class="btn" href="' +
      esc(u) +
      ("\" target=\"_blank\" rel=\"noopener noreferrer\">"+t("app.view-handoff-card")+"</a>") +
      btn("copy-shown", t("app.copy-link"), "copy", "btn-primary") +
      "</div>",
    null,
  );
  dialog.querySelector("#share-value").select();
}
async function copy(u) {
  if (!u) return;
  try {
    await navigator.clipboard.writeText(u);
    const feedback = dialog.open && dialog.querySelector("#copy-result");
    if (feedback) feedback.textContent = t("app.link-copied");
    else notify(t("app.link-copied-2"));
  } catch {
    if (dialog.open && dialog.querySelector("#share-value")) {
      const i = dialog.querySelector("#share-value");
      i.focus();
      i.select();
      const result = dialog.querySelector("#copy-result");
      if (result) result.textContent = t("app.the-link-is-selected-use-your-device-s-copy-action");
    } else displayLink(u);
  }
}
const calPath = "/api/calendar/subscription";
const clockOffset = () => -new Date().getTimezoneOffset();
function deviceCalendarSettings() {
  const settings = {tz_offset: clockOffset()};
  try {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (zone && /^[A-Za-z][A-Za-z0-9_+\-]*(\/[A-Za-z0-9_+\-]+)*$/.test(zone)) settings.tz_name = zone;
  } catch {}
  return settings;
}
function calendarZoneLabel(zone, offset) {
  if (zone) {
    try {
      const parts = new Intl.DateTimeFormat(region(),{timeZone:zone,timeZoneName:"longGeneric"}).formatToParts();
      return parts.find((part) => part.type === "timeZoneName")?.value || zone;
    } catch { return zone; }
  }
  const minutes=Math.abs(offset || 0);
  return t("app.fixed-utc") + (offset < 0 ? "−" : "+") + String(Math.floor(minutes/60)).padStart(2,"0") + ":" + String(minutes%60).padStart(2,"0");
}
function calendarLink(value) {
  try {
    const u = new URL(value);
    return u.protocol === "https:" &&
      !u.username &&
      !u.password &&
      !u.search &&
      !u.hash &&
      /^\/calendar\/[A-Za-z0-9_-]{43}\.ics$/.test(u.pathname)
      ? u.href
      : "";
  } catch {
    return "";
  }
}
function calendarActions(data) {
  const active = data.active === true,
    available = data.available === true;
  const when = fmtDate(
    typeof data.created_at === "string" ? data.created_at : "",
  );
  let html =
    ("<div class=\"cal-sub-title\"><h3>"+t("app.calendar-subscription")+"</h3><span class=\"cal-state") +
    (active && available ? " is-on" : "") +
    '">' +
    (active ? (available ? t("app.enabled") : t("app.paused")) : t("app.not-enabled")) +
    "</span></div>";
  if (available) {
    html +=
      ("<p>"+t("app.add-your-private-link-to-a-calendar-app-to-receive-updated-return-an")+"</p>");
    html +=
      '<p class="cal-note">' +
      icon("lock") +
      ("<span>"+t("app.anyone-with-this-link-can-read-upcoming-item-names-and-deadlines-but")+"</span></p>");
    if (active) {
      if (Number.isInteger(data.tz_offset)) {
        html += ("<p class=\"cal-zone\">"+t("app.subscription-time-zone")+(locale()==="en"?" ":"")+"<strong>") + esc(calendarZoneLabel(data.tz_name, data.tz_offset)) + '</strong></p>';
        const here = deviceCalendarSettings();
        if (here.tz_name && here.tz_name !== data.tz_name)
          html += btn("calendar-zone", t("app.use-this-device-s-time-zone"), "calendar", "btn-quiet");
      }
      html += ("<small>"+t("app.last-created")+(locale()==="en"?" ":"")) + esc(when) + (t("app.the-link-is-only-shown-when-generated")+"</small>");
    }
  } else
    html +=
      ("<p>"+t("app.external-calendar-subscriptions-are-not-enabled-on-this-site-downloa")+"</p>");
  if(active&&available&&data.lang){
    html+='<label class="field"><span>'+esc(t("app.calendarLanguage"))+'</span><select id="calendar-language"><option value="zh-CN"'+(data.lang==="zh-CN"?" selected":"")+'>简体中文</option><option value="en"'+(data.lang==="en"?" selected":"")+'>English</option></select></label>';
  }
  if (available || active)
    html +=
      '<div class="row-actions">' +
      (available
        ? btn(
            active ? "calendar-rotate" : "calendar-create",
            active ? t("app.replace-link") : t("app.create-subscription-link"),
            "link",
          )
        : "") +
      (active ? btn("calendar-revoke", t("app.revoke-subscription"), "x", "btn-quiet") : "") +
      "</div>";
  return html;
}
function calendarSummary() {
  const count = S.items.reduce(
    (n, i) => n + (i.archived_at ? 0 : limits(i).filter((x) => x.d >= 0).length),
    0,
  );
  return count
    ? tn("app.calendarCount",count)
    : t("app.no-upcoming-deadlines-save-a-calendar-file-or-add-deadlines-to-your-");
}
async function showCalendar() {
  openModal(
    ("<div class=\"dhead\"><div><span class=\"eyebrow\">"+t("app.returns-warranties")+"</span><h2 id=\"dialog-title\" tabindex=\"-1\" autofocus>"+t("app.deadline-calendar")+"</h2></div>") +
      ib("close", "", t("app.close"), "x") +
      ("</div><div class=\"dbody calendar-sections\"><section class=\"calendar-option\"><h3>"+t("app.download-current-calendar")+"</h3>") +
      '<p data-calendar-summary>' + calendarSummary() + '</p>' +
      '<div class="row-actions">' +
      btn("calendar-download", t("app.download-ics-file"), "down") +
      ("</div><p id=\"calendar-download-feedback\" class=\"hint\" role=\"status\" hidden></p></section><section class=\"calendar-option\" id=\"cal-status\" aria-label=\""+t("app.calendar-subscription")+"\" aria-busy=\"true\"><p role=\"status\">"+t("app.loading-subscription-status")+"</p></section></div>"),
    null,
  );
  const slot = dialog.querySelector("#cal-status");
  try {
    const data = await api(calPath);
    if (slot.isConnected && dialog.open) slot.innerHTML = calendarActions(data);
  } catch (err) {
    if (slot.isConnected && dialog.open)
      slot.innerHTML =
        '<p role="alert">' +
        esc(safeError(err)) +
        '</p><div class="row-actions">' +
        btn("calendar", t("app.reload-subscription-status"), "history") +
        "</div>";
  } finally {
    slot.removeAttribute("aria-busy");
  }
}
async function downloadCalendar(button) {
  if (S.stale || button.disabled) return;
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  const feedback = dialog.querySelector("#calendar-download-feedback");
  const say = (text) => {
    if (feedback?.isConnected) {
      feedback.textContent = text;
      feedback.hidden = !text;
    } else if (!S.stale) notify(text);
  };
  try {
    const file = await api("/api/calendar.ics?tz_offset=" + clockOffset(), {
      download: true,
    });
    if (S.stale) return;
    const u = URL.createObjectURL(file),
      a = document.createElement("a");
    a.href = u;
    a.download = "foliorill-dates.ics";
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(u), 60000);
    say(t("app.calendar-download-requested"));
  } catch (error) {
    if (!S.stale) say(safeError(error));
  } finally {
    button.disabled = false;
    button.removeAttribute("aria-busy");
  }
}
function showCalendarLink(u) {
  openModal(
    ("<div class=\"dhead\"><div><span class=\"eyebrow\">"+t("app.calendar-subscription-2")+"</span><h2 id=\"dialog-title\">"+t("app.save-subscription-link")+"</h2></div>") +
      ib("close", "", t("app.close"), "x") +
      ("</div><div class=\"dbody\"><p>"+t("app.in-your-calendar-app-choose-subscribe-by-url-and-paste-the-address-b")+"</p>") +
      label(
        t("app.subscription-link"),
        '<input readonly autofocus id="share-value" data-calendar-secret value="' +
          esc(u) +
          '">',
      ) +
      '<span id="copy-result" role="status" class="hint"></span></div><div class="dfoot">' +
      btn("close", t("app.done"), "check") +
      btn("copy-shown", t("app.copy-link"), "copy", "btn-primary") +
      "</div>",
    null,
  );
  dialog.querySelector("#share-value").select();
}
function calendarChange(kind) {
  const device = deviceCalendarSettings();
  const text = {
    create: [
      t("app.enable-calendar-subscription"),
      t("app.create-a-private-calendar-link-that-includes-item-names-and-upcoming"),
      t("app.create-subscription-link"),
    ],
    zone: [
      t("app.use-this-device-s-time-zone-2"),
      t("app.zoneConfirm",{zone:calendarZoneLabel(device.tz_name,device.tz_offset)}),
      t("app.update-time-zone"),
    ],
    rotate: [
      t("app.replace-subscription-link"),
      t("app.the-old-link-will-stop-working-immediately-update-your-calendar-app-"),
      t("app.replace-link"),
    ],
    revoke: [
      t("app.revoke-calendar-subscription"),
      t("app.the-link-will-stop-working-immediately-and-calendar-apps-will-no-lon"),
      t("app.revoke-subscription"),
    ],
  }[kind];
  openModal(
    dialogFrame(
      text[0],
      t("app.calendar-subscription-2"),
      "<p>" + esc(text[1]) + "</p>",
      text[2],
      kind === "revoke" ? "btn-danger" : "btn-primary",
    ),
    async () => {
      if (kind === "revoke") {
        await api(calPath, { method: "DELETE" });
        notify(t("app.calendar-subscription-revoked"));
      } else if (kind === "zone") {
        await api(calPath, {method:"PATCH",body:device});
        notify(t("app.subscription-time-zone-updated-the-original-link-remains-valid"));
      } else {
        const data = await api(calPath, {
          method: "POST",
          body: kind==="create"?{...device,lang:locale()}:device,
        });
        const u = calendarLink(data.url);
        if (u) {
          setTimeout(() => showCalendarLink(u), 0);
          return;
        }
        notify(t("app.the-link-was-created-but-could-not-be-displayed-replace-the-link-in-"));
      }
      setTimeout(showCalendar, 0);
    },
  );
}
function confirmAction(title, description, action, fn, editor="") {
  openModal(
    dialogFrame(
      title,
      t("app.confirm-action"),
      "<p>" + esc(description) + "</p>",
      action,
      "btn-danger",editor,
    ),
    fn,
  );
}
function lifecycle(archived) {
  const i = S.item;
  if (!i) return;
  openModal(
    dialogFrame(
      archived ? t("app.archive-this-item") : t("app.restore-this-item"),
      i.name,
      "<p>" +
        (archived
          ? t("app.the-item-will-be-removed-from-active-items-and-deadline-reminders-do")
          : t("app.this-item-will-return-to-active-items-upcoming-deadlines-will-appear")) +
        "</p>",
      archived ? t("app.archive-item") : t("app.restore-to-active"),
    ),
    async () => {
      try {
        const j = await api(path(i.id) + "/archive", {
          method: "POST",
          body: { archived, expected_updated_at: i.updated_at },
        });
        upsert(j.item);
        S.scope = archived ? "archived" : "active";
        S.category = "";
        S.filter = "all";
        S.query = "";
        if (S.view === "dates") S.view = S.previousView;
        if (S.scope === "archived" && S.sort === "date") S.sort = "recent";
        detail();
        notify(archived ? t("app.item-archived") : t("app.item-restored-to-active"));
      } catch (error) {
        if (error.status !== 409 || S.stale) throw error;
        const j = await api(path(i.id));
        upsert(j.item);
        detail();
        if (dialog.open) dialog.close();
        notify(t("app.the-record-has-changed-review-its-latest-details-before-continuing"), true);
      }
    },
  );
}
function destructive(act, id) {
  const i = S.item;
  if (!i) return;
  if (act === "delete-item")
    return confirmAction(
      t("app.permanently-delete-this-item-2"),
      t("app.deleteItem",{name:i.name,events:(i.events||[]).length,files:attachmentN(i)}),
      t("app.delete-permanently"),
      async () => {
        try {
          await api(path(i.id), {
            method: "DELETE",
            headers: { "If-Match": '"' + i.updated_at + '"' },
          });
        } catch (error) {
          if (error.status !== 412 || S.stale) throw error;
          const latest = await api(path(i.id));
          upsert(latest.item);
          detail();
          if (dialog.open) dialog.close();
          notify(t("app.the-record-has-changed-review-the-latest-content-before-deleting"), true);
          return;
        }
        listRevision++;
        S.items = S.items.filter((x) => x.id !== i.id);
        S.item = null;
        location.hash = "items";
        notify(t("app.item-deleted"));
      },
    );
  if (act === "revoke")
    return confirmAction(
      t("app.revoke-this-handoff-card"),
      t("app.the-link-will-stop-working-immediately-copies-the-recipient-has-alre"),
      t("app.revoke-handoff-card"),
      async () => {
        await api(path(i.id) + "/passes/" + encodeURIComponent(id), {
          method: "DELETE",
        });
        listRevision++;recordChangedLocally(i.id);
        S.passes = S.passes.filter((p) => p.id !== id);
        detail();
        notify(t("app.handoff-card-revoked"));
      },
    );
  const file = act === "delete-file",
    key = file ? "attachments" : "events",
    record = (i[key] || []).find((x) => x.id === id);
  if (!record) return;
  let revision=i.updated_at;
  const duplicate=file?attachmentDuplicateLabel(attachmentDuplicates(i.attachments||[]).get(id)):"";
  const description=(duplicate?duplicate+" · ":"")+"「"+(file?record.name:record.title)+"」"+
      (file?(duplicate&&locale()==="en"?" ":""):"（"+[fmtDate(record.date),recordKindLabel(record.kind)].join(" · ")+"）")+t("app.will-be-removed-from-this-item-record");
  confirmAction(
    file ? t("app.delete-this-file") : t("app.delete-this-entry"),
    description,
    file ? t("app.delete-file") : t("app.delete-entry"),
    async (form) => {
      let j;
      try{
        j=await api(path(i.id)+"/"+key+"/"+encodeURIComponent(id),{
          method:"DELETE",...(!file?{headers:{"If-Match":'"'+revision+'"'}}:{}),
        });
      }catch(error){
        if(file||error.status!==412||S.stale)throw error;
        const latest=(await api(path(i.id))).item;
        if(!dialog.open||!dialogBody.contains(form)||latest?.id!==i.id||S.item?.id!==i.id)return false;
        refreshDetailView(latest,S.passes);
        const current=(latest.events||[]).find(event=>event.id===id);
        if(!current){notify(t("app.this-entry-was-removed"),true);return;}
        revision=latest.updated_at;
        let review=form.querySelector('[data-delete-review]');
        if(!review){review=document.createElement('section');review.className='delete-review';review.dataset.deleteReview='';review.tabIndex=-1;
          form.querySelector('#form-error').before(review);}
        // A fresh explicit decision, not an automatic retry of a destructive action.
        review.innerHTML=("<h3>"+t("app.the-record-has-changed-review-it-before-deleting")+"</h3><dl><dt>"+t("app.current-entry")+"</dt><dd>")+esc(current.title)+("</dd><dt>"+t("app.dates")+"</dt><dd>")+esc(fmtDate(current.date))+("</dd><dt>"+t("app.type")+"</dt><dd>")+esc(recordKindLabel(current.kind))+'</dd>'+
          (current.notes?("<dt>"+t("app.current-notes")+"</dt><dd>")+esc(current.notes)+'</dd>':'')+'</dl>';
        form.querySelector('.dbody > p').textContent=t("app.the-current-entry-below-will-be-removed-from-the-record");
        form.querySelector('[type=submit]').textContent=t("app.confirm-deletion-of-updated-entry");
        review.focus({preventScroll:true});review.scrollIntoView({block:'nearest'});
        return false;
      }
      const newItem = j.item || (await api(path(i.id))).item;
      upsert(newItem);
      detail();
      notify(file ? t("app.file-deleted") : t("app.entry-deleted"));
    },file?"delete-file":"delete-record",
  );
  if (act==="delete-event") dialogOpener={act,id,item:i.id};
}
main.addEventListener("click",event=>{
  const button=event.target.closest("[data-material-mode],[data-material-result],[data-material-page],[data-material-retry],[data-material-history-reset]");
  if(!button||S.stale)return;
  if(button.hasAttribute("data-material-mode"))materialMode(button.dataset.materialMode);
  else if(button.hasAttribute("data-material-result"))openMaterial(button.dataset.materialType,button.dataset.materialResult,button);
  else if(button.hasAttribute("data-material-page")&&!button.disabled)void material.page(button.dataset.materialPage);
  else if(button.hasAttribute("data-material-retry"))void material.retry();
  else if(button.hasAttribute("data-material-history-reset")&&visitMatchesRecord()){
    materialVisit.historyReset=true;
    detail();const target=main.querySelector("#events input")||main.querySelector("#events");
    target?.focus({preventScroll:true});target?.scrollIntoView({block:"start",behavior:"instant"});
  }
});
main.addEventListener("compositionstart",event=>{if(event.target.id==="q")materialComposing=true;});
main.addEventListener("compositionend",event=>{
  if(event.target.id==="q"){materialComposing=false;if(material.active)material.edit(event.target.value);}
});
main.addEventListener("keydown",event=>{
  if(event.target.id==="q"&&event.key==="Enter"&&(materialComposing||event.isComposing||event.keyCode===229))event.preventDefault();
});
main.addEventListener("submit",event=>{
  if(event.target.id!=="material-form")return;
  event.preventDefault();
  if(S.stale||materialComposing||!material.active)return;
  material.edit(event.target.querySelector("#q").value);
  void material.search();
});
main.addEventListener("change",event=>{
  if(S.stale||!material.active)return;
  if(event.target.id==="material-type")material.choose(event.target.value,"type");
  if(event.target.id==="material-archive")material.choose(event.target.value,"scope");
});
document.addEventListener("click", (e) => {
  const el = e.target.closest("[data-act],[data-filter]");
  if (!el) return;
  const a = el.dataset.act || el.dataset.filter;
  if (el.dataset.filter || ["all", "soon", "files"].includes(a)) {
    if(material.active)leaveMaterial();
    const previous = rememberResults();
    S.filter = a;
    S.limit = 24;
    if (!el.dataset.filter) {
      S.scope = "active";
      S.category = "";
      S.query = "";
    }
    if (S.view === "dates") S.view = S.previousView;
    home();
    arrangeResults(previous);
    const next = main.querySelector(
      el.dataset.filter
        ? '[data-filter="' + a + '"]'
        : '[data-metric="' + a + '"]',
    );
    next?.focus({ preventScroll: true });
    return;
  }
  switch (a) {
    case "more": {
      const shown = S.limit;
      S.limit += 24;
      document.querySelector("#results").innerHTML = resultSection();
      const next = document.querySelectorAll(
        S.view === "dates"
          ? ".deadline-row"
          : S.view === "list"
            ? ".compact-row"
            : ".item-card",
      )[shown];
      next?.focus({ preventScroll: true });
      break;
    }
    case "calendar":
      showCalendar();
      break;
    case "calendar-download":
      downloadCalendar(el);
      break;
    case "calendar-create":
    case "calendar-rotate":
    case "calendar-zone":
    case "calendar-revoke":
      calendarChange(a.slice(9));
      break;
    case "add":
      itemForm();
      break;
    case "jump-record": {
      const target = document.getElementById(el.dataset.id);
      if (target && main.contains(target)) {
        const directory=main.querySelector(".record-nav");
        if(directory&&getComputedStyle(directory).position==="sticky")document.documentElement.style.setProperty("--record-navigation-offset",Math.ceil(directory.getBoundingClientRect().height)+12+"px");
        target.focus({ preventScroll: true });
        target.scrollIntoView({
          block: "start",
          behavior: motionOK() ? "smooth" : "auto",
        });
      }
      break;
    }
    case "edit":
      itemForm(true);
      break;
    case "event":
      eventForm();
      break;
    case "edit-event":
      eventForm(el.dataset.id);
      break;
    case "share":
      shareForm();
      break;
    case "preview-file":
      receiptPreview(el.dataset.id);
      break;
    case "upload":
      uploadForm();
      break;
    case "close":
      requestClose();
      break;
    case "discard":
      if (!pending) {
        const move=requestedMove;
        requestedMove=null;
        setDirty(false);
        dialog.close();
        if (move) history.go(move.delta);
      }
      break;
    case "keep": {
      requestedMove=null;
      const b = dialog.querySelector("#discard-panel");
      if (b) b.remove();
      (dialog.querySelector("[data-create-unconfirmed] [type=submit]") ||
        dialog.querySelector("[autofocus], input, textarea, select"))?.focus();
      break;
    }
    case "find-serial": {
      const seed = S.query.trim();
      openModal(serialDialog({ib}),null);
      bindSerialLookup(dialogBody.querySelector("[data-serial-lookup]"),{
        initial:seed, isCurrent:()=>dialog.open&&!S.stale,
        lookup:query=>api("/api/items/lookup-serial",{method:"POST",body:{query},readOnly:true}),
        itemUrl, esc, safeError, icon,
      });
      break;
    }
    case "filter-options": {
      S.optionsOpen = !S.optionsOpen;
      el.parentElement.dataset.optionsOpen = String(S.optionsOpen);
      el.setAttribute("aria-expanded", String(S.optionsOpen));
      break;
    }
    case "scope-active":
    case "scope-archived": {
      S.scope = a === "scope-archived" ? "archived" : "active";
      S.filter = "all";
      S.category = "";
      S.query = "";
      S.limit = 24;
      if (S.scope === "archived") {
        if (S.view === "dates") S.view = S.previousView;
        if (S.sort === "date") S.sort = "recent";
      }
      home();
      arrival(".item-card,.compact-row,.archive-empty", 7);
      main
        .querySelector('[data-act="' + a + '"]')
        ?.focus({ preventScroll: true });
      break;
    }
    case "archive-item":
    case "restore-item":
      lifecycle(a === "archive-item");
      break;
    case "view-cards":
    case "view-list":
    case "toggle-view": {
      const previous = rememberResults();
      S.view =
        a === "view-cards" ? "cards" : a === "view-list" ? "list" : "dates";
      if (S.view !== "dates") S.previousView = S.view;
      S.limit = 24;
      home();
      arrangeResults(previous);
      main
        .querySelector('[data-act="' + a + '"]')
        ?.focus({ preventScroll: true });
      break;
    }
    case "clear":
      const previous = rememberResults();
      S.filter = "all";
      S.category = "";
      S.query = "";
      S.limit = 24;
      home();
      arrangeResults(previous);
      main.querySelector("#q")?.focus({ preventScroll: true });
      break;
    case "retry":
      S.ready = false;
      if (S.viewer) route();
      else start();
      break;
    case "copy-shown":
      copy(dialog.querySelector("#share-value")?.value);
      break;
    case "copy":
      copy(shareURL(S.passes.find((x) => x.id === el.dataset.id)?.url));
      break;
    case "delete-item":
    case "delete-file":
    case "delete-event":
    case "revoke":
      destructive(a, el.dataset.id);
      break;
  }
});
document.addEventListener("change",async event=>{
  if(event.target.id!=="calendar-language"||S.stale)return;
  const control=event.target;control.disabled=true;
  try{await api(calPath,{method:"PATCH",body:{lang:control.value}});notify(t("app.calendarLanguageChanged"));}
  catch(error){if(!S.stale){notify(safeError(error),true);try{const data=await api(calPath);if(control.isConnected)control.value=data.lang||"zh-CN";}catch{}}}
  finally{control.disabled=false;}
});
document.addEventListener("input", (e) => {
  const form = e.target.closest("#modal-form");
  if (form && !receiptIntake) setDirty(comparableForm(form) !== cleanForm);
  if (e.target.id === "q") {
    if(material.active){material.edit(e.target.value);return;}
    S.query = e.target.value;
    S.limit = 24;
    refreshResults(false);
  }
});
document.addEventListener("change", (e) => {
  const form = e.target.closest("#modal-form");
  if (form && !receiptIntake) setDirty(comparableForm(form) !== cleanForm);
  if (e.target.id === "cat-filter") {
    S.category = e.target.value;
    e.target.dataset.chosen = String(!!S.category);
    S.limit = 24;
    refreshResults(true);
  }
  if (e.target.id === "sort") {
    S.sort = e.target.value;
    e.target.dataset.chosen = String(S.sort !== "recent");
    S.limit = 24;
    refreshResults(true);
  }
});
dialog.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!handler || pending) return;
  pending = true;
  const f = e.target,
    submit = f.querySelector("[type=submit]");
  if (submit) {
    submit.disabled = true;
    submit.setAttribute("aria-busy", "true");
  }
  const err = f.querySelector("#form-error");
  if (err) err.hidden = true;
  try {
    const result = await handler(f);
    if (result !== false && dialog.open && dialogBody.contains(f)) {
      requestedMove=null;
      setDirty(false);
      dialog.close();
    }
  } catch (x) {
    if (dialog.open && dialogBody.contains(f)) formError(safeError(x));
  } finally {
    if (dialogBody.contains(f)) pending = false;
    if (submit) {
      submit.disabled = submit.dataset.inactive === "true";
      submit.removeAttribute("aria-busy");
      if(dialog.open && dialogBody.contains(f) && f.dataset.createUnconfirmed &&
        !submit.disabled && !f.contains(document.activeElement)){
        submit.focus({preventScroll:true});
      }
    }
  }
});
dialog.addEventListener("close", () => {
  if (!dialog.open) {
    if(!S.stale && dialogBody.querySelector("[data-create-unconfirmed]")){
      S.ready=false;
      void route();
    }
    setDirty(false);
    cleanForm = "";
    clearReceiptPreview();
    releaseIntake();
    if (dialogBody.querySelector(".receipt-image,.receipt-intake,[data-serial-lookup]"))
      dialogBody.replaceChildren();
  }
  if (!dialog.open && dialog.querySelector("[data-calendar-secret]"))
    dialogBody.replaceChildren();
  if(refreshAfterDialog&&!dialog.open){refreshAfterDialog=false;void refreshCollection();}
  if(recordRefreshAfterDialog&&!dialog.open){
    const route=S.route;
    recordRefreshAfterDialog=false;
    // First let the native modal restore focus. Capture its final control at
    // refresh commit time rather than interrupting the close sequence.
    setTimeout(()=>{if(S.route===route)void refreshRecord();},160);
  }
  const closedOpener=dialogOpener, closedRoute=S.route;
  const recordSection=!S.stale && closedOpener?.item && closedOpener.item===S.item?.id &&
    ["edit-event","delete-event"].includes(closedOpener.act) && main.querySelector("#events");
  const findOpener=scope=>[...scope.querySelectorAll("[data-act]")].find(node=>
    node.dataset.act===closedOpener?.act && (!closedOpener.id || node.dataset.id===closedOpener.id));
  if(recordSection){
    // Native modal focus settlement can occur after the close event. Retry
    // only this history's fallback for a short, bounded interval.
    const guard=new AbortController(), stop=()=>guard.abort();
    const current=()=>!guard.signal.aborted&&!dialog.open&&!S.stale&&
      dialogOpener===closedOpener&&S.route===closedRoute&&S.item?.id===closedOpener.item&&recordSection.isConnected;
    const target=()=>findOpener(recordSection)||recordSection.querySelector(".record-search-controls input")||
      recordSection.querySelector('[data-act="event"]');
    const reachable=next=>{
      const rect=next.getBoundingClientRect(),shell=document.querySelector(".top")?.getBoundingClientRect(),
        nav=main.querySelector(".record-nav")?.getBoundingClientRect();
      const edge=Math.max(0,shell?.bottom||0,nav&&nav.top<(shell?.bottom||0)+4?nav.bottom:0);
      let left=Math.max(0,rect.left),right=Math.min(innerWidth,rect.right),
        top=Math.max(edge,rect.top),bottom=Math.min(innerHeight,rect.bottom);
      for(let parent=next.parentElement;parent;parent=parent.parentElement){
        const style=getComputedStyle(parent),box=parent.getBoundingClientRect(),
          x=box.left+parent.clientLeft,y=box.top+parent.clientTop;
        if(/^(auto|scroll|hidden|clip)$/.test(style.overflowX)){
          left=Math.max(left,x);right=Math.min(right,x+parent.clientWidth);
        }
        if(/^(auto|scroll|hidden|clip)$/.test(style.overflowY)){
          top=Math.max(top,y);bottom=Math.min(bottom,y+parent.clientHeight);
        }
      }
      const minimum=matchMedia("(any-pointer:coarse)").matches?48:44;
      if(right-left<Math.min(rect.width,minimum)-.5||bottom-top<Math.min(rect.height,minimum)-.5||
        right<=left||bottom<=top)return false;
      const hit=document.elementFromPoint((left+right)/2,(top+bottom)/2);
      return hit===next||next.contains(hit);
    };
    const options={capture:true,signal:guard.signal};
    document.addEventListener("pointerdown",stop,options);
    document.addEventListener("keydown",stop,options);
    document.addEventListener("focusin",event=>{
      if(event.target!==document.body&&event.target!==main&&!dialog.contains(event.target)&&event.target!==target())stop();
    },options);
    const restore=()=>{
      if(!current()){stop();return;}
      const active=document.activeElement, next=target();
      if(active!==document.body&&active!==main){
        if(active!==next&&!dialog.contains(active))stop();
        return;
      }
      if(!next)return;
      next.focus({preventScroll:true});
      // A delayed native-dialog focus fallback must not move an already
      // reachable action under an approaching pointer. Scroll only when the
      // real visible hit area is insufficient or obstructed.
      if(!reachable(next)){
        next.scrollIntoView({block:"nearest",inline:"nearest",behavior:"instant"});
        if(!reachable(next))next.scrollIntoView({block:"center",inline:"nearest",behavior:"instant"});
      }
    };
    restore();
    // After the immediate focus attempt, deliberate reading gestures take
    // precedence over any late restoration.
    document.addEventListener("wheel",stop,{...options,passive:true});
    document.addEventListener("touchstart",stop,{...options,passive:true});
    requestAnimationFrame(restore);
    setTimeout(restore,64);
    setTimeout(()=>{restore();stop();},140);
    return;
  }
  requestAnimationFrame(() => {
    if (dialog.open || document.activeElement !== document.body || !dialogOpener) return;
    const opener=[...main.querySelectorAll("[data-act]")].find(node=>
      node.dataset.act===dialogOpener.act&&(!dialogOpener.id||node.dataset.id===dialogOpener.id));
    (opener||main).focus({preventScroll:true});
  });
});
document.querySelector(".skip-link").addEventListener("click", (e) => {
  e.preventDefault();
  main.focus();
  main.scrollIntoView({ block: "start" });
});
dialog.addEventListener("cancel", (e) => {
  e.preventDefault();
  requestClose();
});
dialog.addEventListener("click", (e) => {
  if (e.target === dialog && !pending) {
    const r = dialog.getBoundingClientRect();
    if (
      e.clientX < r.left ||
      e.clientX > r.right ||
      e.clientY < r.top ||
      e.clientY > r.bottom
    )
      requestClose();
  }
});
window.addEventListener("hashchange", navigateWorkspace);
guardLocaleChange(()=>!dialog.open&&!dirty&&!pending&&!receiptIntake&&!receiptReader&&S.ready);
onLocaleChange(()=>{
  if(S.stale)return;
  clearTimeout(toastTimer);
  const toast=document.querySelector("#toast");if(toast){toast.hidden=true;toast.textContent="";}
  if(recordPage()==="case"){
    document.title=t("app.create-service-packet-foliorill");
    document.querySelector("#workspace-location-text").textContent=t("app.service-packet");return;
  }
  if(recordPage()==="detail"){
    const mark=captureRecordView(main);
    detail();restoreRecordView(main,mark);return;
  }
  if(isCollectionPage()){
    const mark=captureCollectionView();home();restoreCollectionView(mark);
  }
});
async function start() {
  try {
    const j = await api("/api/auth/me");
    S.viewer = j.user?.id;
    if (!S.viewer) throw Error(t("app.sign-in-again"));
    if(await ensureList())await route();
  } catch (e) {
    if (S.stale) return;
    main.innerHTML =
      ("<section class=\"empty\"><h2>"+t("app.unable-to-load-the-collection")+"</h2><p>") +
      esc(safeError(e)) +
      '</p><div class="row-actions">' +
      btn("retry", t("app.reload"), "arrow") +
      "</div></section>";
  }
}
// Other visible windows share login state, too. Close the old workbench as
// soon as the local account is left or changed, without awaiting a user action.
let checkingAccount = false;
async function recheckAccount() {
  if (!S.viewer || S.stale || document.hidden || checkingAccount) return;
  checkingAccount = true;
  try {
    const j = await api("/api/auth/me");
    if (j.user?.id !== S.viewer) stopOldAccount();
  } catch {
  } finally {
    checkingAccount = false;
  }
}
onAccountChange((operation) => {
  if (S.stale) return;
  if (
    [
      "logout",
      "session-logout",
      "account",
      "recover",
      "login",
      "register",
    ].includes(operation)
  ) {
    stopOldAccount(t("app.your-session-has-ended-or-changed-reopen-this-page"));
  } else if (operation === "password") recheckAccount();
});
window.matchMedia("(prefers-reduced-motion: reduce)").addEventListener?.("change",e=>{
  if(e.matches){finishRecordTransition();cancelAll();}
});
// Use the civil date on this device. A local day may be 23 or 25 hours.
let shownDay = localDay(), dayTimer;
function refreshLocalDate() {
  clearTimeout(dayTimer);
  if (S.stale || document.hidden) return;
  const today = localDay();
  if (shownDay !== today) {
    shownDay = today;
    const overview = main.querySelector(".overview");
    if (S.ready && overview) {
      const {near,upcoming}=inventorySummary(S.items,today);
      const metric = overview.querySelector('[data-metric="soon"]');
      metric.querySelector(".metric-number").textContent = near;
      metric.setAttribute("aria-label", t("app.due-in-30-days")+" · "+near);
      const old = overview.querySelector(".priority");
      const hadFocus = old && old === document.activeElement;
      const focusBand = upcomingFocus(upcoming);
      old?.remove();
      if (focusBand) overview.insertAdjacentHTML("afterbegin", focusBand);
      overview.classList.toggle("has-priority", !!focusBand);
      if (hadFocus) (overview.querySelector(".priority") || metric).focus({preventScroll:true});
      const result = main.querySelector("#results"), selected = document.activeElement;
      const wasResult = result?.contains(selected);
      const href = selected?.getAttribute("href"), term = selected?.dataset.term, act = selected?.dataset.act;
      refreshResults();
      if (wasResult) {
        let next = [...result.querySelectorAll("a[href], button[data-act]")].find((node) =>
          href ? node.getAttribute("href") === href && node.dataset.term === term : act && node.dataset.act === act);
        if (!next) {
          next = result.querySelector("h2");
          if (next) next.tabIndex = -1;
        }
        next?.focus({preventScroll:true});
      }
    }
    const tiles = main.querySelector(".quick-dates .deadline-stack");
    if (tiles && S.item)
      tiles.innerHTML = dateTile(t("app.return-deadline"), S.item.return_until) + dateTile(t("app.warranty-deadline-2"), S.item.warranty_until);
    const summary = dialog.querySelector("[data-calendar-summary]");
    if (summary && dialog.open) summary.textContent = calendarSummary();
  }
  const now = new Date(), midnight = new Date(now);
  midnight.setHours(24, 0, 0, 0);
  dayTimer = setTimeout(refreshLocalDate, Math.max(1, Math.min(midnight - now, 3600000)));
}
document.addEventListener("visibilitychange", refreshLocalDate);
window.addEventListener("focus", refreshLocalDate);
window.addEventListener("pagehide", () => {clearTimeout(dayTimer);leaveMaterial();});
refreshLocalDate();
document.addEventListener("visibilitychange",()=>{
  if(document.hidden)finishRecordTransition();
});
function resumeWorkspace(){
  if(document.hidden){retireRecordRead();return;}
  void recheckAccount();
  void refreshCollection();
  void refreshRecord();
}
window.addEventListener("blur",()=>retireRecordRead());
document.addEventListener("visibilitychange", resumeWorkspace);
window.addEventListener("focus", resumeWorkspace);
window.addEventListener("pageshow", event=>{if(event.persisted)resumeWorkspace();});
addEventListener("pagehide", (e) => {
  if (e.persisted) {
    setDirty(false);
    cleanForm = "";
    releaseIntake();
    if (dialog.open) dialog.close();
    dialogBody.replaceChildren();
    finishRecordTransition();
    cancelAll();
    clearReceiptPreview();
    main.style.visibility = "hidden";
    dialog.style.visibility = "hidden";
    document.title = t("app.my-items-foliorill");
  }
});
addEventListener("pageshow", (e) => {
  if (e.persisted) location.reload();
});
start();
