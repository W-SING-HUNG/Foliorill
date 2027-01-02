import {t,tn,locale,region,localeHeaders,formatCivilDate,formatAmount,formatInstant,timestampParts,guardLocaleChange,onLocaleChange} from "./locale.js";
import { mountWorkspaceRail } from "./workspace-shell.js";
import { localDay, days, limits, best, attachmentN, scopeItems as scopedItems,
  categoryOptions as scopedCategories, selectItems, deadlineEntries as collectDeadlines,
  summary as inventorySummary, collectionFingerprint, collectionQueryTerms } from "./collection-model.js";
import { onAccountChange } from "./account-sync.js";
import { play, enter, cancelWithin, cancelAll, reduced, stagger } from "./motion-runtime.js";
import { bindSerialLookup, serialDialog } from "./serial-lookup.js";
import { mountReceiptReader } from "./receipt-reader.js";
import { intakeContent, mountReceiptIntake } from "./receipt-intake.js";
import { itemEditorFields, mountItemEditor, readItemEditor } from "./item-editor.js";
import { mountRecordSearch, recordSearchState, recordKindLabel } from "./event-search.js";
import { canonicalRecordKind, RECORD_PAGE_SIZE } from "./event-search-core.js";
import { createMaterialLookup, localMaterialScope, materialEntry, attachmentDuplicates, attachmentDuplicateLabel } from "./material-lookup.js";
import { captureRecordView, restoreRecordView, recordFingerprint } from "./record-view.js";
import {exactKeys,validActionRevision,normalizeActionText,actionDetailResponse,actionPageResponse,actionEndpoint,actionSummaryMarkup,actionModeTabs,actionBrowseMarkup,
  actionDetailState,actionDetailMarkup,actionDetailGroupMarkup,captureActionDisclosures,locateDetailAction,
  actionFormMarkup,mountActionForm} from "./followups.js";
import {relationshipResponse, normalizedLinks, eventRelationships, fileRelationships,
  relationshipPicker, mountRelationshipPicker, deleteRelationshipImpact, checkLinkedPdf,
  bindRelationshipPaging, recordPage as relationshipRecordPage} from "./relationship-view.js";
mountWorkspaceRail("app");
// Keep the collection usable independently of the service-packet editor.
// Loading both route resources alongside the item avoids a second round trip
// on a direct visit. Do not mount the sheet until its styles are available.
let serviceModule=null, serviceModuleRead=null, serviceStylesRead=null, serviceAttempts=0;
function serviceRouteAssets(){
  if(!serviceModuleRead){
    const attempt=serviceAttempts++;
    const url=new URL("./case-sheet.js", import.meta.url);
    // Browsers can retain a rejected module entry for the life of the page.
    // Give only an explicit retry after failure a fresh module URL.
    if(attempt)url.searchParams.set("retry",String(attempt));
    serviceModuleRead=import(url.href).then(module=>(serviceModule=module)).catch(error=>{
      serviceModuleRead=null;throw error;
    });
  }
  if(!serviceStylesRead){
    serviceStylesRead=new Promise((resolve,reject)=>{
      const link=document.createElement("link");
      link.rel="stylesheet";link.href=new URL("./case-sheet.css",import.meta.url).href;
      link.onload=()=>resolve();
      link.onerror=()=>{link.remove();reject(new TypeError("Stylesheet unavailable"));};
      document.head.append(link);
    }).catch(error=>{serviceStylesRead=null;throw error;});
  }
  return Promise.all([serviceModuleRead,serviceStylesRead]).then(([module])=>module);
}
let releaseServiceSheet = null;
let historyBrowse = null;
let relationshipVisit=null, relationshipEditor=null;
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
  eventAttachmentLinks: false,
  itemActions:false,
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
let listRevision=0, listRequest=null, inventoryStamp=null, refreshAfterDialog=false;
let privateVisitNeedsConfirmation=false;
let recordRequest=null, recordRefreshAfterDialog=false, historyControls=null;
const A={summary:null,summaryError:false,summaryPending:false,summaryRead:null,mode:false,window:"all",offset:0,snapshot:null,busy:false,error:false,
  pageRead:null,visit:null,detail:null,normalPlace:null,postFocus:null};
const actionsEnabled=item=>S.itemActions&&actionDetailResponse(item);
const actionVisitMatches=item=>A.visit?.item===item?.id;
function ensureActionDetail(item){
  if(!A.detail||A.detail.item!==item.id||A.detail.owner!==S.viewer)
    A.detail={item:item.id,owner:S.viewer,state:actionDetailState()};
  return A.detail.state;
}
function captureActionState(){
  const root=main.querySelector("#item-actions");
  if(root&&A.detail?.item===S.item?.id)captureActionDisclosures(root,A.detail.state);
}
function historyActionButtons(event){
  if(!actionsEnabled(S.item))return "";
  const count=S.item.actions.filter(a=>a.source_event_id===event.id||a.completion_event_id===event.id).length;
  return '<div class="fa-history-actions"><button type="button" class="btn btn-quiet fa-btn fa-source-plan" data-act="action-plan-source" data-id="'+esc(event.id)+'">'+esc(t("actions.planShort"))+'</button>'+
    (count?'<button type="button" class="btn btn-quiet fa-btn fa-source-plan" data-act="action-from-record" data-id="'+esc(event.id)+'">'+esc(t("actions.viewFromRecord",{count}))+'</button>':"")+'</div>';
}
function actionNoticeKey(item){
  if(!actionVisitMatches(item))return "";
  return !item.actions?.some(a=>a.id===A.visit.action.id)?"actions.missing":item.updated_at!==A.visit.action.item.updated_at?"actions.changed":"actions.located";
}
function actionTarget(id){
  return [...main.querySelectorAll("[data-action-entry]")].find(node=>node.dataset.actionEntry===id);
}
function refreshItemActions({capture=true}={}){
  const item=S.item;if(!actionsEnabled(item))return;
  if(capture)captureActionState();const mark=captureRecordView(main),state=ensureActionDetail(item);
  main.querySelector("#item-actions")?.remove();
  main.querySelector("#record-dates").insertAdjacentHTML("beforeend",actionDetailMarkup(item,state));
  queueRecordNavigation();restoreRecordView(main,mark);
}
function pointActionEntry(){
  const item=S.item;if(!actionVisitMatches(item)||A.visit.pointed)return false;
  A.visit.pointed=true;
  const state=ensureActionDetail(item);
  if(actionsEnabled(item)&&locateDetailAction(item,state,A.visit.action.id)){
    main.querySelector("#item-actions")?.remove();main.querySelector("#record-dates").insertAdjacentHTML("beforeend",actionDetailMarkup(item,state));
  }
  const target=actionTarget(A.visit.action.id)?.querySelector("summary")||main.querySelector("#record-dates");
  target?.scrollIntoView({block:"center",behavior:"instant"});target?.focus({preventScroll:true});
  queueRecordNavigation();return true;
}

const actionModeActive=()=>S.itemActions&&A.mode&&S.view==="dates"&&S.scope==="active"&&!material.active;
function retireActionReads(){
  A.summaryRead?.controller.abort();A.summaryRead=null;A.summaryPending=false;A.pageRead?.controller.abort();A.pageRead=null;A.busy=false;
}
function resetActions(){
  retireActionReads();Object.assign(A,{summary:null,summaryError:false,summaryPending:false,mode:false,window:"all",offset:0,snapshot:null,error:false,visit:null,detail:null,normalPlace:null,postFocus:null});
}
function leaveActionMode(){A.pageRead?.controller.abort();A.pageRead=null;A.busy=false;A.mode=false;}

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
const sourceLinks = ".item-card,.compact-row,.deadline-row,.priority,.fa-list-row";
const sourceType = link => link.matches(".fa-list-row")?"followup":link.matches(".priority") ? "priority" : resultKind(link);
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
  if(next==="materials"&&actionModeActive())leaveActionMode();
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
const detailRequest=(url,method="GET")=>{
  const direct=/^\/api\/items\/[^/?]+$/;
  const records=/^\/api\/items\/[^/?]+\/(events|attachments|actions)\/[^/?]+$/;
  return method==="GET"&&direct.test(url)&&!url.endsWith("/next-actions")||method==="POST"&&
    (/^\/api\/items\/[^/?]+\/(archive|events|attachments|actions)$/.test(url)||/^\/api\/items\/[^/?]+\/actions\/[^/?]+\/(complete|cancel|reopen)$/.test(url))||
    method==="PATCH"&&(direct.test(url)||records.test(url))||method==="DELETE"&&records.test(url);
};
const relationshipsEnabled=item=>S.eventAttachmentLinks&&relationshipResponse(item);
function closeRelationships(){
  relationshipEditor?.dispose();relationshipEditor=null;
}
const safeError = (err) =>
  err instanceof TypeError
    ? t("app.foliorill-is-temporarily-unreachable-check-your-connection-and-try-a")
    : err?.message || t("app.could-not-complete-the-action-try-again");
function stopOldAccount(message = t("app.the-signed-in-account-has-changed-reopen-this-page")) {
  if (S.stale) return;
  S.stale = true;
  stopHistoryReturnFocus();
  dialogOpener=null;
  listRevision++; listRequest=null; inventoryStamp=null; refreshAfterDialog=false; privateVisitNeedsConfirmation=false;
  retireRecordRead();
  historyControls=null;
  collectionPlace = null;
  leaveMaterial();resetActions();
  relationshipVisit=null;closeRelationships();retireLinkDownload();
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
  serviceModule?.forgetServiceDraft();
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
  const { download = false, readOnly = false, inventoryRead = false, signal: externalSignal, ...request } = opt;
  const detail=!download&&detailRequest(url,request.method||"GET"),relationships=detail&&S.eventAttachmentLinks,actions=detail&&S.itemActions;
  if(relationships||actions)url+="?include="+[...(relationships?["relationships"]:[]),...(actions?["actions"]:[])].join(",");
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
    if(inventoryRead&&res.status===304&&!controller.signal.aborted&&!S.stale)
      return {unchanged:true,tag:inventoryTag(res)};
    const result=await readApiResponse(res,download,controller.signal,progress);
    if(relationships&&result?.item&&!relationshipResponse(result.item))
      throw Error(t("app.the-record-response-was-incomplete-try-again"));
    if(actions&&result?.item&&!actionDetailResponse(result.item))throw Error(t("actions.invalid"));
    return inventoryRead?{value:result,tag:inventoryTag(res)}:result;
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
    "</section>"+(S.itemActions?actionSummaryMarkup(A.summary,A.summaryError,A.summaryPending):"")+"</div>" +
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
          ? (S.itemActions&&S.scope==="active"&&S.view==="dates"?actionModeTabs(actionModeActive()):"")+
            (actionModeActive()?actionBrowseMarkup(A):'<div class="workspace-toolbar">' +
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
            "</div>")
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
  creationIdempotency:"creation_idempotency",eventIdempotency:"event_idempotency",passIdempotency:"pass_idempotency",eventAttachmentLinks:"event_attachment_links",itemActions:"item_actions",
};
// Compression middleware may weaken a tag without changing the JSON value.
function inventoryTag(response){
  const tag=(response.headers.get("ETag")||"").replace(/^W\//,"");
  return /^"fc1-(native|edge)-[0-9a-f]{64}"$/.test(tag)?tag:null;
}
// Only the version of the complete, in-memory list can be revalidated.
async function readInventory(ticket,conditional=false){
  const key=conditional&&inventoryStamp&&ticket.owner&&inventoryStamp.owner===ticket.owner&&inventoryStamp.revision===ticket.revision?inventoryStamp.tag:null;
  const options={cache:"no-store",readOnly:true,inventoryRead:true};
  const first=await api("/api/items",key?{...options,headers:{"If-None-Match":key}}:options);
  if(!first.unchanged||(key&&first.tag===key))return first;
  // A proxy or older deployment may not return a usable validator. Never
  // mistake a bare 304 for proof about this account's current snapshot.
  if(S.stale||ticket.owner!==S.viewer||ticket.route!==S.route||ticket.revision!==listRevision)
    throw Error(t("app.the-collection-response-was-incomplete-try-again"));
  const full=await api("/api/items",options);
  if(full.unchanged)throw Error(t("app.the-collection-response-was-incomplete-try-again"));
  return full;
}
function applyInventory(reply,tag) {
  if(!Array.isArray(reply.items))throw Error(t("app.the-collection-response-was-incomplete-try-again"));
  const changed=collectionFingerprint(S.items)!==collectionFingerprint(reply.items)||
    Object.entries(capabilityKeys).some(([key,cap])=>S[key] !== (reply.capabilities?.[cap]===true));
  listRevision++;
  inventoryStamp=S.viewer&&tag?{owner:S.viewer,revision:listRevision,tag}:null;
  S.items=reply.items;
  for(const [key,cap] of Object.entries(capabilityKeys)) S[key]=reply.capabilities?.[cap]===true;
  if(!S.archiveAvailable) S.scope="active";
  if(!S.materialLookup&&material.active)leaveMaterial();
  if(!S.itemActions)resetActions();
  S.ready=true;
  return changed;
}
async function ensureList({summary=true}={}) {
  const ticket={route:S.route,revision:listRevision,owner:S.viewer};
  const reply=await readInventory(ticket);
  if(S.stale||S.route!==ticket.route||listRevision!==ticket.revision||S.viewer!==ticket.owner)return false;
  applyInventory(reply.value,reply.tag);
  if(summary&&S.itemActions&&!/^#(?:item|case)\//.test(location.hash))await refreshActionSummary(false);
  return !S.stale&&S.route===ticket.route&&S.viewer===ticket.owner;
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
  if(node.matches("[data-action-overview],[data-action-summary-retry]"))return {actionOverview:true};
  if(node.matches("[data-action-mode]"))return {actionMode:node.dataset.actionMode};
  if(node.matches("[data-action-window]"))return {actionWindow:node.dataset.actionWindow};
  if(node.matches("[data-action-page]"))return {actionPage:node.dataset.actionPage};
  if(node.matches("#action-results h2"))return {actionHeading:true};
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
  if(mark.actionOverview)return main.querySelector("[data-action-overview],[data-action-summary-retry]");
  if(mark.actionMode)return main.querySelector('[data-action-mode="'+mark.actionMode+'"]');
  if(mark.actionWindow)return main.querySelector('[data-action-window="'+mark.actionWindow+'"]');
  if(mark.actionPage)return main.querySelector('[data-action-page="'+mark.actionPage+'"]:not(:disabled)');
  if(mark.actionHeading)return main.querySelector("#action-results h2");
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
  node ||= main.querySelector("#material-status,#action-results h2,.group-heading h2")||main;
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
    const reply=await readInventory(ticket,true);
    if(listRequest!==ticket||ticket.route!==S.route||ticket.owner!==S.viewer||document.hidden||!isCollectionPage()||S.stale)return;
    if(dialog.open||dirty||pending){refreshAfterDialog=true;return;}
    if(ticket.revision!==listRevision)return;
    if(!reply.unchanged){
      const mark=captureCollectionView();
      if(applyInventory(reply.value,reply.tag)){
        home();restoreCollectionView(mark);
        notify(t("app.collection-updated"));
      }
    }
    if(S.itemActions){
      void refreshActionSummary(true);
      if(actionModeActive())void readActionPage(A.window,A.offset,{silent:true});
    }
  }catch(error){
    // Keep the last complete collection on a temporary connection failure.
    // Account changes are handled centrally by the response guard instead.
    if(listRequest===ticket&&ticket.route===S.route&&!document.hidden&&!S.stale&&isCollectionPage())
      notify(t("app.not-synced-yet-showing-the-last-loaded-collection"),true);
  }finally{if(listRequest===ticket)listRequest=null;}
}
function actionRequestValid(ticket,entry){
  return ticket===entry&&!ticket.controller.signal.aborted&&!S.stale&&S.itemActions&&ticket.route===S.route&&ticket.owner===S.viewer&&ticket.day===localDay();
}
async function fetchActions(parameters,controller){
  const reply=await api(actionEndpoint(parameters),{signal:controller.signal,readOnly:true,cache:"no-store"});
  const parsed=actionPageResponse(reply,parameters);
  if(!parsed)throw Error(t("actions.invalid"));
  return parsed;
}
function updateActionPart(selector,markup,parent){
  if(!isCollectionPage())return;
  if(dialog.open||dirty||pending){refreshAfterDialog=true;return;}
  const current=main.querySelector(selector),container=parent&&main.querySelector(parent);
  if(!current&&!container)return;
  const template=document.createElement("template");template.innerHTML=markup;
  const next=template.content.firstElementChild;
  if((current?.outerHTML||"")===(next?.outerHTML||""))return;
  const mark=captureCollectionView(),replacingFocus=current?.contains(document.activeElement);
  if(current){cancelWithin(current);if(next)current.replaceWith(next);else current.remove();}
  else if(next)container.append(next);
  // An independent summary or list refresh must not replace the active
  // collection query/input or interrupt an IME composition in another area.
  restoreCollectionView({...mark,within:mark.within&&Boolean(replacingFocus)});
}
function updateActionHome(){
  if(!isCollectionPage())return;
  if(dialog.open||dirty||pending){refreshAfterDialog=true;return;}
  const root=main.querySelector("#action-results");if(!root)return;
  const template=document.createElement("template");template.innerHTML=actionBrowseMarkup(A);
  const next=template.content.firstElementChild;
  if(root.outerHTML===next.outerHTML)return;
  const mark=captureCollectionView(),active=document.activeElement,focused=root.contains(active);
  root.setAttribute("aria-busy",next.getAttribute("aria-busy"));
  for(const button of root.querySelectorAll("[data-action-window]")){
    const value=[...next.querySelectorAll("[data-action-window]")].find(candidate=>candidate.dataset.actionWindow===button.dataset.actionWindow)?.getAttribute("aria-pressed");
    if(value!==undefined&&button.getAttribute("aria-pressed")!==value)button.setAttribute("aria-pressed",value);
  }
  for(const selector of ["[data-action-status]","[data-action-page-controls]"]){
    const old=root.querySelector(selector),fresh=next.querySelector(selector);
    if(old.innerHTML!==fresh.innerHTML){cancelWithin(old);old.replaceChildren(...fresh.childNodes);}
  }
  const oldBody=root.querySelector("[data-action-list-content]"),newBody=next.querySelector("[data-action-list-content]");
  const oldList=oldBody.querySelector(".fa-list"),newList=newBody.querySelector(".fa-list");
  if(oldList&&newList){
    // A background refresh or completed retry must not disconnect an
    // unchanged visible row between the user's pointer-down and click.
    const previous=new Map([...oldList.children].map(row=>[row.dataset.actionListRow,row]));
    let before=oldList.firstElementChild;
    for(const desired of [...newList.children]){
      const id=desired.dataset.actionListRow,existing=previous.get(id);previous.delete(id);
      let row=desired;
      if(existing){
        row=existing;
        if(existing.getAttribute("href")!==desired.getAttribute("href"))existing.setAttribute("href",desired.getAttribute("href"));
        if(existing.innerHTML!==desired.innerHTML){cancelWithin(existing);existing.replaceChildren(...desired.childNodes);}
      }
      if(row!==before)oldList.insertBefore(row,before);
      before=row.nextElementSibling;
    }
    for(const row of previous.values()){cancelWithin(row);row.remove();}
  }else if(oldBody.innerHTML!==newBody.innerHTML){cancelWithin(oldBody);oldBody.replaceChildren(...newBody.childNodes);}
  restoreCollectionView({...mark,within:mark.within&&focused&&document.activeElement!==active});
}
function updateActionSummaryView(){
  updateActionPart(".fa-summary",actionSummaryMarkup(A.summary,A.summaryError,A.summaryPending),".overview");
}
async function refreshActionSummary(render=true,confirmation=null){
  if(!S.itemActions||S.stale)return false;
  A.summaryRead?.controller.abort();
  const ticket={route:S.route,owner:S.viewer,day:localDay(),controller:new AbortController()};
  A.summaryRead=ticket;
  const timer=setTimeout(()=>ticket.controller.abort(),render?8000:1800);
  const before=JSON.stringify([A.summary?.counts||null,A.summaryError]);
  try{
    const next=await fetchActions({today:ticket.day,window:"all",offset:0,limit:3},ticket.controller);
    if(!actionRequestValid(ticket,A.summaryRead))return false;
    A.summary=next;A.summaryError=false;
    if(confirmation)confirmation.verified=true;
  }catch(error){
    if(A.summaryRead!==ticket||ticket.route!==S.route||ticket.owner!==S.viewer||S.stale||!S.itemActions)return false;
    A.summaryError=true;
  }finally{clearTimeout(timer);if(A.summaryRead===ticket){A.summaryRead=null;A.summaryPending=false;}}
  const changed=before!==JSON.stringify([A.summary?.counts||null,A.summaryError]);
  if(render)updateActionSummaryView();
  return changed;
}
async function readActionPage(window=A.window,offset=A.offset,{silent=false,draw=true}={}){
  if(!S.itemActions||S.stale)return false;
  A.pageRead?.controller.abort();
  const ticket={route:S.route,owner:S.viewer,day:localDay(),controller:new AbortController()};
  A.pageRead=ticket;A.window=window;A.offset=Math.max(0,offset);
  if(!silent){A.busy=true;A.error=false;if(draw&&actionModeActive())updateActionHome();}
  try{
    let next=await fetchActions({today:ticket.day,window,offset:A.offset,limit:50},ticket.controller);
    if(!actionRequestValid(ticket,A.pageRead))return false;
    if(next.total&&next.offset>=next.total){
      const corrected=Math.floor((next.total-1)/50)*50;
      next=await fetchActions({today:ticket.day,window,offset:corrected,limit:50},ticket.controller);
      if(!actionRequestValid(ticket,A.pageRead))return false;
    }
    if(!next.total)next.offset=0;
    A.offset=next.offset;A.snapshot=next;A.error=false;A.busy=false;
    if(draw&&actionModeActive())updateActionHome();
    return true;
  }catch(error){
    if(!actionRequestValid(ticket,A.pageRead))return false;
    A.error=true;A.busy=false;
    if(draw&&actionModeActive())updateActionHome();
    return false;
  }finally{if(A.pageRead===ticket)A.pageRead=null;}
}
function startFollowups(){
  if(!isCollectionPage()||!S.itemActions)return;
  if(material.active)leaveMaterial();
  if(!A.mode)A.normalPlace={view:S.view,scope:S.scope,place:captureCollectionView()};
  if(S.view!=="dates")S.previousView=S.view;
  S.scope="active";S.view="dates";A.mode=true;
  if(A.snapshot?.today!==localDay())A.snapshot=null;
  A.busy=true;A.error=false;home();
  const tab=main.querySelector('[data-action-mode="actions"]');tab?.focus({preventScroll:true});tab?.scrollIntoView({block:"nearest",behavior:"instant"});
  void readActionPage(A.window,A.offset);
}
function stopFollowups(){
  const prior=A.normalPlace;
  leaveActionMode();home();
  if(prior?.view==="dates"&&prior.scope===S.scope)restoreCollectionView({...prior.place,within:false});
  const tab=main.querySelector('[data-action-mode="deadlines"]');tab?.focus({preventScroll:true});tab?.scrollIntoView({block:"nearest",behavior:"instant"});
}
main.addEventListener("click",event=>{
  const button=event.target.closest("[data-action-overview],[data-action-summary-retry],[data-action-mode],[data-action-window],[data-action-page],[data-action-retry]");
  if(S.stale||!button||!S.itemActions)return;
  if(button.hasAttribute("data-action-summary-retry")){void refreshActionSummary(true);return;}
  if(button.hasAttribute("data-action-overview")||button.dataset.actionMode==="actions")startFollowups();
  else if(button.dataset.actionMode==="deadlines")stopFollowups();
  else if(actionModeActive()&&button.hasAttribute("data-action-window"))void readActionPage(button.dataset.actionWindow,0);
  else if(actionModeActive()&&button.hasAttribute("data-action-page")&&!button.disabled)void readActionPage(A.window,Number(button.dataset.actionPage));
  else if(actionModeActive()&&button.hasAttribute("data-action-retry"))void readActionPage(A.window,A.offset);
});
main.addEventListener("click",event=>{
  const row=event.target.closest("[data-action-list-row]");
  if(!row||!actionModeActive()||event.defaultPrevented||event.button!==0||event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;
  const action=A.snapshot?.actions.find(a=>a.id===row.dataset.actionListRow);
  if(!action)return;
  row.focus({preventScroll:true});
  A.visit={action,item:action.item.id,collection:Object.fromEntries(collectionKeys.map(key=>[key,S[key]])),place:captureCollectionView(),window:A.window,offset:A.offset,pointed:false};
  collectionPlace=null;
});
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
  captureActionState();
  const view=captureRecordView(main), before=document.createElement("template"), after=document.createElement("template");
  const reverseOpen=[...main.querySelectorAll("#files [data-rel-reverse][open]")].map(node=>({
    id:node.dataset.relReverse,page:Number(node.querySelector("[data-rel-current]")?.dataset.relCurrent||0),query:node.querySelector("[data-rel-filter]")?.value||""
  }));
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
  if(recordFingerprint(old.events||[])!==recordFingerprint(item.events||[])||
    relationshipsEnabled(item)&&recordFingerprint(old.attachments||[])!==recordFingerprint(item.attachments||[])||
    actionsEnabled(item)&&recordFingerprint(old.actions||[])!==recordFingerprint(item.actions||[]))
    historyControls?.updateRecords(orderedHistory(item));
  for(const mark of reverseOpen){
    const node=[...main.querySelectorAll("#files [data-rel-reverse]")].find(d=>d.dataset.relReverse===mark.id);
    if(node){node.open=true;const page=node.querySelector("[data-rel-records]");if(page&&(mark.page||mark.query))page.outerHTML=relationshipRecordPage(item,mark.id,mark.page,true,mark.query);}
  }
  if(visitMatchesRecord()){
    checkMaterialEntry(item);
    const warning=main.querySelector(".material-source-note");
    if(warning)warning.textContent=t(materialNoticeKey());
    if(materialVisit.missing)main.querySelector(".material-history-note")?.remove();
  }
  const actionNotice=main.querySelector(".fa-visit-notice");if(actionNotice&&actionVisitMatches(item))actionNotice.textContent=t(actionNoticeKey(item));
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
function privateExitPending(hash){
  clearTimeout(toastTimer);
  const toast=document.querySelector("#toast");toast.hidden=true;toast.textContent="";
  document.title=t("app.my-items-foliorill");
  document.querySelector("#workspace-location-text").textContent=t("app.my-items");
  const label=/^#(?:item|case)\/[^/?#]+$/.test(hash)?"app.loading-item":"app.openRecords";
  main.innerHTML='<div class="loading-state" role="status"><span class="busy-dot" aria-hidden="true"></span><span>'+t(label)+'</span></div>';
  main.focus({preventScroll:true});
}
async function route() {
  if (S.stale) return;
  stopHistoryReturnFocus();
  dialogOpener=null;
  retireRecordRead();
  material.retire();
  materialComposing=false;
  historyControls=null;
  const tick = ++S.route;
  relationshipVisit=null;closeRelationships();retireLinkDownload();retireActionReads();if(A.detail)A.detail.historyReturn=null;
  finishRecordTransition();
  cancelWithin(main);
  clearReceiptPreview();
  releaseIntake();
  setDirty(false);
  cleanForm = "";
  main.removeAttribute("aria-busy");
  const leavingService=Boolean(releaseServiceSheet);
  releaseServiceSheet?.();
  releaseServiceSheet = null;
  if (dialog.open) dialog.close();
  const hash = location.hash,
    match = hash.match(/^#(item|case)\/([^/?#]+)$/);
  const currentRoute=()=>tick===S.route&&location.hash===hash&&!S.stale;
  try {
    if (!match) {
      const guardedReturn=privateVisitNeedsConfirmation||Boolean(S.item||A.visit||materialVisit);
      if(leavingService||guardedReturn&&!main.querySelector(".loading-state")){
        // The unfinished packet stays in account-scoped memory, not in
        // its retired controls while the returning list verifies its owner.
        privateExitPending(hash);
      }
      let needsRead=!S.ready;
      if(needsRead&&!await ensureList())return;
      if (currentRoute()) {
        const fromRecord = Boolean(S.item),confirmation={verified:false};
        if(guardedReturn&&!needsRead){
          // Private record and service packet returns must verify the owner
          // before displaying a cached collection. A valid action summary
          // is that guarded round trip; an unavailable/failed/unsupported
          // summary requires a fresh collection read.
          if(S.itemActions)await refreshActionSummary(false,confirmation);
          if(!currentRoute())return;
          if(!confirmation.verified){
            S.ready=false;needsRead=true;
            if(!await ensureList({summary:false})||!currentRoute())return;
          }
        }
        privateVisitNeedsConfirmation=false;
        if(A.visit){
          const visit=A.visit,current=S.item;A.visit=null;
          Object.assign(S,visit.collection);A.mode=true;A.window=visit.window;A.offset=visit.offset;
          const unchanged=current?.id===visit.item&&current.updated_at===visit.action.item.updated_at;
          const cached=unchanged&&A.snapshot?.window===visit.window&&A.snapshot?.offset===visit.offset;
          // If the user just completed, cancelled or edited this item, its
          // previous result may no longer be open. Never show that stale row
          // as current while waiting for a new account-wide read.
          if(!cached)A.snapshot=null;
          if(!unchanged&&!confirmation.verified){A.summary=null;A.summaryError=false;A.summaryPending=true;}
          A.busy=true;A.error=false;home();
          if(cached)restoreCollectionView(visit.place);
          else{const heading=main.querySelector("#action-results h2");heading?.focus({preventScroll:true});heading?.scrollIntoView({block:"nearest",behavior:"instant"});}
          if(!main.contains(document.activeElement)||document.activeElement===main)main.querySelector("#action-results h2")?.focus({preventScroll:true});
          const guard=new AbortController(),stop=()=>guard.abort(),options={capture:true,signal:guard.signal};
          for(const event of ["pointerdown","keydown","wheel","touchstart"])document.addEventListener(event,stop,options);
          if(!confirmation.verified)void refreshActionSummary(true);
          void readActionPage(A.window,A.offset,{silent:true}).then(ok=>{
            if(tick!==S.route||S.stale){stop();return;}
            if(ok&&!cached&&!guard.signal.aborted&&actionModeActive())restoreCollectionView(visit.place);
            const refresh=ok&&!guard.signal.aborted&&!needsRead&&tick>1&&isCollectionPage();
            stop();
            if(refresh)void refreshCollection();
          });
          return;
        }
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
    privateVisitNeedsConfirmation=true;
    let id;
    try {
      id = decodeURIComponent(match[2]);
    } catch {
      throw Error(t("app.the-item-link-is-invalid"));
    }
    if(material.active&&(!materialVisit||materialVisit.row.item.id!==id))leaveMaterial();
    if(A.visit&&A.visit.item!==id)A.visit=null;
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
    const [j, p, service] = await Promise.all([
      api(path(id)),
      match[1] === "case"
        ? Promise.resolve({ passes: [] })
        : api(path(id) + "/passes"),
      match[1] === "case" ? serviceRouteAssets() : null,
    ]);
    if (!currentRoute()) return;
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
      releaseServiceSheet = service.mountServiceSheet({
        main,
        item: j.item,
        api,
        account: S.viewer,
        notify,
        refresh: upsert,
        stillCurrent: () => tick === S.route && !S.stale,
        relationships:relationshipsEnabled(j.item),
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
        if(committed||!currentRoute())return;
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
    if(pointActionEntry()||pointMaterialEntry())return;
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
    if (currentRoute()) main.removeAttribute("aria-busy");
    if(currentRoute()&&materialVisit&&e.status===404){
      material.invalidateItem(materialVisit.row.item.id);
      main.innerHTML='<section class="fail-state"><h2>'+esc(t("materials.missing"))+'</h2><a class="btn" href="#items">'+esc(t("materials.back"))+'</a></section>';
      main.focus({preventScroll:true});
    }else if (currentRoute())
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
              (relationshipsEnabled(S.item)?eventRelationships(S.item,e):"")+historyActionButtons(e)+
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
              (" "+t("app.private-file")+"</p>") +
              (relationshipsEnabled(i)?fileRelationships(i,f):"")+"</div>" +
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
  return '<div class="record-topline"><a class="back" href="#items"'+(actionVisitMatches(i)?' data-action-return':"")+'>' +
    icon("back") +
    (t(actionVisitMatches(i)?"actions.backToActions":visitMatchesRecord()?"materials.back":"app.my-items")+"</a>") +
    (S.archiveAvailable
      ? '<button type="button" class="record-life-link ' +
        (i.archived_at ? "is-archived" : "") +
        ("\" data-act=\"jump-record\" data-id=\"record-lifecycle\" aria-label=\""+t("app.manage-record-status")) +
        (i.archived_at ? t("app.archived") : t("app.active-record")) + '">' +
        '<span class="record-life-indicator" aria-hidden="true"></span><span>' +
        (i.archived_at ? t("app.archived") : t("app.active-record")) +
        ("</span><small>"+t("app.manage")+"</small>") + icon("arrow") + '</button>'
      : "") +
    "</div>"+materialNotice()+(actionVisitMatches(i)?'<p role="status" class="fa-return-banner fa-visit-notice">'+esc(t(actionNoticeKey(i)))+'</p>':"")+'<div class="detail-hero">' +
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
    ('<span class="record-panel-label">'+t("app.dates-2")+'</span></h2>')+
    (actionsEnabled(i)?'<button type="button" class="btn fa-btn" data-act="action-plan">'+esc(t("actions.planShort"))+'</button>':"")+
    '</div><div class="deadline-stack">' +
    dateTile(t("app.return-deadline"), i.return_until) +
    dateTile(t("app.warranty-deadline-2"), i.warranty_until) +
    "</div>"+(actionsEnabled(i)?actionDetailMarkup(i,ensureActionDetail(i)):"")+'</section><section class="panel record-facts" id="record-facts" tabindex="-1" aria-labelledby="record-facts-heading"><div class="panel-heading"><h2 id="record-facts-heading">' +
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
function detail({capture=true}={}) {
  const i = S.item;
  if (!i) return;
  if(capture)captureActionState();if(actionsEnabled(i))ensureActionDetail(i);
  checkMaterialEntry(i);
  document.title = i.name + (" "+t("app.foliorill"));
  document.querySelector("#workspace-location-text").textContent = t("app.item-record");
  const openedEvents=[...main.querySelectorAll("[data-rel-event][open]")].map(n=>n.dataset.relEvent);
  const openedFiles=[...main.querySelectorAll("[data-rel-reverse][open]")].map(n=>({id:n.dataset.relReverse,page:Number(n.querySelector("[data-rel-current]")?.dataset.relCurrent||0),query:n.querySelector("[data-rel-filter]")?.value||""}));
  main.innerHTML=detailMarkup(i,S.passes);
  if (!historyBrowse || historyBrowse.id!==i.id || historyBrowse.account!==S.viewer)
    historyBrowse={id:i.id,account:S.viewer,state:recordSearchState()};
  mountDetailHistory(i);
  for(const id of openedEvents){const details=[...main.querySelectorAll("[data-rel-event]")].find(n=>n.dataset.relEvent===id);if(details)details.open=true;}
  for(const mark of openedFiles){
    const details=[...main.querySelectorAll("[data-rel-reverse]")].find(n=>n.dataset.relReverse===mark.id);
    if(details){details.open=true;const page=details.querySelector("[data-rel-records]");if(page&&(mark.page||mark.query))page.outerHTML=relationshipRecordPage(i,mark.id,mark.page,true,mark.query);}
  }
  queueRecordNavigation();
}
function mountDetailHistory(i){
  const root=main.querySelector("#events [data-record-search]");
  if(!root)return;
  const temporary=relationshipVisit?.item===i.id;
  main.querySelector(".rel-return")?.remove();
  if(temporary){
    root.insertAdjacentHTML("beforebegin",'<div class="rel-return"><p>'+esc(t(relationshipVisit.action?"actions.fromAction":"relationships.temporaryHistory"))+'</p><button type="button" class="btn rel-btn" data-rel-return>'+esc(t(relationshipVisit.action?"actions.returnToAction":"relationships.restoreHistory"))+'</button></div>');
  }
  const state=temporary?relationshipVisit.state:visitMatchesRecord()&&materialVisit.historyState&&!materialVisit.historyReset?materialVisit.historyState:historyBrowse.state;
  historyControls=mountRecordSearch(root,{
    records:orderedHistory(i),state,renderRows:eventRows,onLayout:queueRecordNavigation,locked:()=>S.stale,
  });
}
function jumpRelationship(button){
  const item=S.item,fromAction=button.hasAttribute("data-action-view-event"),id=fromAction?button.dataset.actionViewEvent:button.dataset.relJumpEvent;
  if(fromAction?!actionsEnabled(item):!relationshipsEnabled(item))return;
  const index=orderedHistory(item).findIndex(event=>event.id===id);
  if(index<0){notify(t("relationships.recordMissing"),true);return;}
  // A temporary reading location never replaces the user's previous history
  // filters (including a lookup visit). Return restores the actual source row.
  button.focus({preventScroll:true});
  relationshipVisit={item:item.id,view:captureRecordView(main),file:button.closest("[data-record-entry]")?.dataset.recordEntry,event:id,state:recordSearchState(),
    action:fromAction?button.dataset.actionOwner:null,role:fromAction?button.dataset.actionSourceRole:null};
  relationshipVisit.state={...recordSearchState(),page:Math.floor(index/RECORD_PAGE_SIZE)};
  mountDetailHistory(item);
  const target=[...main.querySelectorAll('#events [data-record-entry]')].find(n=>n.dataset.recordEntry===id);
  if(!target){notify(t("relationships.recordMissing"),true);return;}
  target.tabIndex=-1;target.scrollIntoView({block:"center",behavior:"instant"});target.focus({preventScroll:true});
  play(target,[{boxShadow:"inset 0 0 0 2px #719763"},{boxShadow:"inset 0 0 0 2px transparent"}],{duration:680});
  queueRecordNavigation();
}
function returnRelationship(){
  const visit=relationshipVisit,item=S.item;
  if(!visit||visit.item!==item?.id)return;
  relationshipVisit=null;mountDetailHistory(item);
  restoreRecordView(main,visit.view);
  // A refresh can replace the source disclosure. Restore the exact original
  // rather than a similarly named attachment.
  if(visit.action){
    let source=actionTarget(visit.action);
    if(!source&&actionsEnabled(item)&&locateDetailAction(item,ensureActionDetail(item),visit.action)){
      main.querySelector("#item-actions")?.remove();main.querySelector("#record-dates").insertAdjacentHTML("beforeend",actionDetailMarkup(item,ensureActionDetail(item)));source=actionTarget(visit.action);
    }
    if(source)source.open=true;
    const control=[...(source?.querySelectorAll("[data-action-view-event]")||[])].find(n=>n.dataset.actionViewEvent===visit.event&&n.dataset.actionSourceRole===visit.role)||source?.querySelector("summary")||main.querySelector("#record-dates");
    if(control!==document.activeElement){control?.focus({preventScroll:true});control?.scrollIntoView({block:"nearest",behavior:"instant"});}
    queueRecordNavigation();return;
  }
  const source=[...main.querySelectorAll('#files [data-record-entry]')].find(n=>n.dataset.recordEntry===visit.file);
  if(source&&!source.contains(document.activeElement)){
    const details=source.querySelector("[data-rel-reverse]");
    if(details)details.open=true;
    const control=[...(details?.querySelectorAll("[data-rel-jump-event]")||[])].find(n=>n.dataset.relJumpEvent===visit.event)||details?.querySelector("summary")||source.querySelector("a");
    control?.focus({preventScroll:true});control?.scrollIntoView({block:"nearest",behavior:"instant"});
  }
  queueRecordNavigation();
}
bindRelationshipPaging(main,()=>S.item,queueRecordNavigation);
bindRelationshipPaging(dialog,()=>S.item);
main.addEventListener("click",event=>{
  const button=event.target.closest("[data-rel-jump-event],[data-rel-return],[data-action-view-event]");
  if(!button||S.stale)return;
  if(button.hasAttribute("data-rel-return"))returnRelationship();
  else jumpRelationship(button);
});
const linkDownloads=new Map();
function retireLinkDownload(){for(const request of linkDownloads.values())request.abort();linkDownloads.clear();}
main.addEventListener("click",async event=>{
  const button=event.target.closest("[data-rel-download]");
  if(!button||S.stale)return;
  const item=S.item,tick=S.route,key=button.dataset.relOwner+":"+button.dataset.relDownload;
  if(!relationshipsEnabled(item)||linkDownloads.has(key))return;
  const controller=new AbortController();linkDownloads.set(key,controller);
  button.setAttribute("aria-busy","true");
  const active=()=>!S.stale&&S.route===tick&&S.item?.id===item.id&&linkDownloads.get(key)===controller;
  try{await checkLinkedPdf(item,button.dataset.relDownload,api,active,controller.signal);}
  catch(error){if(active())notify(safeError(error),true);}
  finally{button.removeAttribute("aria-busy");if(linkDownloads.get(key)===controller)linkDownloads.delete(key);}
});
main.addEventListener("toggle",event=>{
  if(event.target.matches?.(".rel-disclosure"))queueRecordNavigation();
},true);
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
let historyReturnFocus=null;
function stopHistoryReturnFocus(){
  historyReturnFocus?.stop();
  historyReturnFocus=null;
}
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
let observedPosition=routePosition, observedHash=location.hash, retiredViewForHistory=false;
let handledURL=activeURL, handledPosition=routePosition;
const workspaceOrigin=location.origin,workspacePath=location.pathname;
const inWorkspaceDocument=()=>location.origin===workspaceOrigin&&location.pathname===workspacePath;
function rememberPosition(index) {
  history.replaceState({...history.state, folioRoute:index}, "");
}
rememberPosition(routePosition);
function observeRoutePosition(){
  let index=history.state?.folioRoute;
  // Native fragment pushes can produce a null (or copied) history state.
  // Observe each real position, even an intermediate URL whose delayed
  // hashchange will be superseded by another fragment.
  if(!Number.isSafeInteger(index)||(index===observedPosition&&location.hash!==observedHash)){
    index=observedPosition+1;
    rememberPosition(index);
  }
  observedPosition=index;observedHash=location.hash;
  return index;
}
function observeWorkspaceHistory(event){
  if(!event.isTrusted||!inWorkspaceDocument())return;
  const index=observeRoutePosition(),destination=location.hash,activeHash=new URL(activeURL).hash;
  if(destination===activeHash){
    // Different history entries can refer to the same visible fragment.
    // They need no new requests, but the dirty-form guard needs the real
    // current offset. A previously retired editor still needs remounting.
    if(!restoringRoute&&!retiredViewForHistory){activeURL=location.href;routePosition=index;}
    return;
  }
  const hasEditor=Boolean(releaseServiceSheet);
  const leavingDetail=Boolean(S.item&&main.querySelector(".detail-hero")&&!/^#(?:item|case)\/[^/?#]+$/.test(destination));
  if(S.stale||(!hasEditor&&!leavingDetail)||(dialog.open&&(dirty||pending)))return;
  // popstate may reach a render opportunity before hashchange. Retire
  // private controls synchronously without starting a route or fetch.
  // The service module retains its account-scoped draft in memory.
  retireRecordRead();finishRecordTransition();cancelWithin(main);
  releaseServiceSheet?.();releaseServiceSheet=null;
  retiredViewForHistory=true;
  privateExitPending(destination);
}
function navigateWorkspace(event) {
  if(!inWorkspaceDocument()||event.newURL!==location.href)return;
  const index=observeRoutePosition();
  // Deduplicate the actual delivered entry, including a refused movement
  // whose activeURL deliberately remains the original dirty-form location.
  if(location.href===handledURL&&index===handledPosition)return;
  handledURL=location.href;handledPosition=index;
  if (restoringRoute && location.href===activeURL&&index===routePosition) {
    restoringRoute=false;
    if (requestedMove && dirty && !pending) {
      dialog.querySelector("#discard-panel")?.remove();
      requestClose(true);
    } else requestedMove=null;
    return;
  }
  // A paired/obsolete hashchange cannot restart the same destination.
  // A rapid leave-and-return may instead need to remount the retired view.
  if(!restoringRoute&&location.href===activeURL&&index===routePosition&&!retiredViewForHistory)return;
  if (dialog.open && (dirty || pending) && location.href!==activeURL) {
    // Restore the existing history entry, rather than replacing its neighbour
    // or pushing duplicates. Keep the form and locally selected files alive.
    requestedMove=pending ? null : {delta:index-routePosition};
    restoringRoute=true;
    history.go(routePosition-index);
    return;
  }
  restoringRoute=false; requestedMove=null;
  activeURL=location.href; routePosition=index; retiredViewForHistory=false;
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
  stopHistoryReturnFocus();
  closeRelationships();
  clearReceiptPreview();
  releaseIntake();
  const before = document.activeElement;
  dialogOpener=null;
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
  normalizeField = (_key,value)=>fieldText(value),
  showField = (_key,value)=>fieldText(value),
  onLatest = ()=>true,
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
      const base = normalizeField(key,originalRecord[key]),
        mine = normalizeField(key,values[key]),
        latest = normalizeField(key,savedRecord[key]);
      if (mine === base || mine === latest) continue;
      if (base !== latest) {
        const prior = comparisons.get(key);
        const control = form.querySelector('[data-resolve="' + key + '"]');
        const choice =
          prior?.mine === mine && prior.latest === latest ? control?.value : "";
        next.set(key, { mine, latest, choice, mineLabel:showField(key,values[key],current), latestLabel:showField(key,savedRecord[key],current) });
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
            esc(v.latestLabel || t("app.empty")) +
            ("</dd><dt>"+t("app.your-value")+"</dt><dd>") +
            esc(v.mineLabel || t("app.empty")) +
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
        getRecord(latest);current=latest;
        if(!onLatest(form,latest))throw Error(t("relationships.changed"));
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
        if(!onLatest(form,current))throw Error(t("relationships.changed"));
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
function eventForm(id = null,linksFirst=false) {
  const i = S.item;
  if (!i) return;
  const event = id ? i.events?.find(record => record.id === id) : null;
  if (id && !event) return;
  const withLinks=relationshipsEnabled(i);
  let picker=null,revision=i.updated_at;
  const routeTick=S.route;
  const entry = manualEntry(S.eventIdempotency,{action:t("app.save-record"),noun:t("app.save-record"),destination:t("app.this-item-record")});
  const merge = event ? recordEditor(i,{
    labels: {title:t("app.record-title"),kind:t("app.type"),date:t("app.dates"),notes:t("app.details"),
      ...(withLinks?{attachment_ids:t("relationships.label")}:{})},
    normalizeField:(key,value)=>key==="attachment_ids"?normalizedLinks(value):fieldText(value),
    showField:(key,value,latest)=>key==="attachment_ids"?(picker?.describe(value,latest)||""):fieldText(value),
    onLatest:(_form,latest)=>!picker||picker.refresh(latest),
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
    label(t("app.details-optional"),("<textarea name=\"notes\" maxlength=\"4000\" rows=\"4\" placeholder=\""+t("app.service-provider-outcome-or-next-steps")+"\">")+esc(event?.notes || "")+"</textarea>")+
    (withLinks?relationshipPicker(i,event):"");
  openModal(
    dialogFrame(event ? t("app.edit-history-entry") : t("app.add-history-entry"),i.name,content,event ? t("app.save-changes") : t("app.save-record"),"btn-primary","event"),
    async (f) => {
      const prepare = () => {
        const b=Object.fromEntries(new FormData(f));
        if(!b.title.trim())throw Error(t("app.enter-a-record-title"));
        if(picker){
          if(picker.missing().length)throw Error(t("relationships.reviewMissing"));
          b.attachment_ids=picker.selected();
        }
        return b;
      };
      const item = event ? await merge(f,prepare()) : await entry.save(f,prepare,async(body,headers)=>{
        try{
          const {item}=await api(path(i.id)+"/events",{method:"POST",body,headers:{...headers,...(withLinks?{"If-Match":'"'+revision+'"'}:{})}});
          if(!item?.id)throw Error(t("app.the-save-response-was-incomplete"));
          return item;
        }catch(error){
          if(!withLinks||error.status!==412||S.stale)throw error;
          // The POST was definitively rejected. A later detail/read failure
          // must not turn it into an unconfirmed (potentially committed) write.
          let latest;
          try{latest=(await api(path(i.id),{readOnly:true,cache:"no-store"})).item;}
          catch(readError){
            if(S.stale)throw readError;
            throw Object.assign(Error(t("relationships.readFailed")),{status:error.status});
          }
          if(!dialog.open||!dialogBody.contains(f)||latest?.id!==i.id||routeTick!==S.route)throw error;
          revision=latest.updated_at;picker.refresh(latest);upsert(latest,{observed:true});
          throw Object.assign(Error(t("relationships.changed")),{status:error.status});
        }
      });
      upsert(item);
      detail();
      notify(event ? t("app.record-updated") : t("app.record-saved"));
    },
  );
  if(withLinks){
    const form=dialogBody.querySelector("#modal-form");
    picker=relationshipEditor=mountRelationshipPicker(form,{item:i,api,safeError,active:()=>!S.stale&&S.route===routeTick&&dialog.open&&form.isConnected&&dialogBody.contains(form)});
    if(linksFirst){
      const section=form.querySelector("#relation-picker"),summary=section?.querySelector("summary");
      if(section&&summary){section.open=true;summary.focus({preventScroll:true});summary.scrollIntoView({block:"start",behavior:"instant"});}
    }
  }
  // Pointer activation in some browsers does not focus the button first.
  if (event) dialogOpener={act:linksFirst?"edit-event-links":"edit-event",id:event.id,item:i.id};
}
function actionForm(mode,id=null,source=null,opener=null){
  const i=S.item;if(!actionsEnabled(i))return;
  const original=id?i.actions.find(a=>a.id===id):null;
  const allowed=a=>mode==="create"||!!a&&(["edit","complete","cancel"].includes(mode)?a.status==="open":mode==="reopen"?a.status!=="open":true);
  if(!allowed(original))return;
  if(source&&!i.events.some(e=>e.id===source))return;
  let latest=i,revision=i.updated_at,controller,picker=null,attemptRevision=null,priorBody=null;
  const withLinks=relationshipsEnabled(i),tick=S.route,keyed=mode!=="edit"&&mode!=="remove";
  const content=actionFormMarkup(mode,i,original,source||original?.source_event_id||null,withLinks);
  const entry=manualEntry(keyed,{action:content.submit,noun:content.title,destination:i.name});
  const active=f=>!S.stale&&S.route===tick&&S.item?.id===i.id&&dialog.open&&dialogBody.contains(f);
  const base=path(i.id)+"/actions"+(id?"/"+encodeURIComponent(id):"");
  const url=base+(["complete","cancel","reopen"].includes(mode)?"/"+mode:"");
  const current=()=>latest.actions.find(a=>a.id===id);
  const normalizeField=(value,limit,multiline=false)=>{
    const normalized=normalizeActionText(value,limit,multiline);
    if(normalized===null)throw Error(t(multiline?"actions.invalidMultiline":"actions.invalidSingleline",{count:limit}));
    return normalized;
  };
  const sameIds=(a,b)=>Array.isArray(a)&&JSON.stringify([...a].sort())===JSON.stringify([...(b||[])].sort());
  const receipt=(reply,body)=>{
    const keys=keyed?["item","replayed","action_id","committed_revision","result_event_id"]:["item"];
    const invalid=()=>{throw Error(t("actions.invalid"));};
    if(!exactKeys(reply,keys)||reply.item?.id!==i.id||!actionDetailResponse(reply.item))invalid();
    const saved=reply.item.actions.find(a=>a.id===(keyed?reply.action_id:id));
    const samePlan=a=>a&&a.status==="open"&&a.title===body.title&&a.due_on===body.due_on&&a.source_event_id===(body.source_event_id??null);
    if(!keyed){
      if(mode==="edit"&&!samePlan(saved)||mode==="remove"&&saved)invalid();
      return reply;
    }
    if(typeof reply.replayed!=="boolean"||!/^[0-9a-f]{32}$/.test(reply.action_id||"")||
      (id&&reply.action_id!==id)||!validActionRevision(reply.committed_revision))invalid();
    const result=reply.result_event_id;
    if(mode!=="complete"){if(result!==null)invalid();}
    else if(body.result_event){if(!/^[0-9a-f]{32}$/.test(result||""))invalid();}
    else if(result!==(body.completion_event_id??null))invalid();
    if(reply.item.updated_at===reply.committed_revision){
      const expected=({create:"open",complete:"completed",cancel:"cancelled",reopen:"open"})[mode];
      if(!saved||saved.status!==expected)invalid();
      if(mode==="create"&&!samePlan(saved)||mode==="cancel"&&saved.cancelled_on!==body.cancelled_on||
        mode==="complete"&&(saved.completed_on!==body.completed_on||saved.completion_event_id!==result))invalid();
      if(mode==="complete"&&body.result_event){
        const actual=reply.item.events.find(e=>e.id===result),want=body.result_event;
        if(!actual||actual.title!==want.title||actual.kind!==want.kind||
          actual.date!==want.date||actual.notes!==want.notes||
          (withLinks&&!sameIds(actual.attachment_ids,want.attachment_ids)))invalid();
      }
    }
    return reply;
  };
  openModal(dialogFrame(content.title,t("actions.title"),'<div class="fa-item-context" tabindex="-1"><span>'+esc(t("app.item-name"))+'</span><strong>'+esc(i.name)+'</strong></div>'+content.body+'<div class="fa-context" data-action-review role="status" hidden></div>',
    content.submit,content.danger?"btn-danger":"btn-primary","action"),async f=>{
    const prepare=()=>{
      if(!allowed(current()))throw Object.assign(Error(t("actions.notEditable")),{status:412});
      const data=Object.fromEntries(new FormData(f)),body={};
      const date=key=>{
        const value=data[key];if(days(value,"2000-01-01")===null||value<"1900-01-01"||value>"9998-12-31")throw Error(t("actions.invalidDate"));
        if(key!=="due_on"&&value>localDay())throw Error(t("actions.futureResolved"));
        return value;
      };
      if(mode==="create"||mode==="edit"){
        body.title=normalizeField(data.title,160);if(!body.title)throw Error(t("actions.missingTitle"));
        body.due_on=date("due_on");
        if(controller.missing("source"))throw Error(t("actions.missingSource"));
        body.source_event_id=controller.selected("source");
      }else if(mode==="complete"){
        body.completed_on=date("completed_on");
        if(controller.mode()==="existing"){
          if(controller.missing("completion")||!controller.selected("completion"))throw Error(t("actions.missingResult"));
          body.completion_event_id=controller.selected("completion");
        }else if(controller.mode()==="new"){
          const title=normalizeField(data.result_title,160);if(!title)throw Error(t("actions.missingActualTitle"));
          if(picker?.missing().length)throw Error(t("actions.reviewOriginals"));
          body.result_event={title,kind:normalizeField(data.result_kind,40),date:body.completed_on,notes:normalizeField(data.result_notes||"",4000,true),
            ...(withLinks?{attachment_ids:picker?.selected()||[]}:{})};
        }
      }else if(mode==="cancel")body.cancelled_on=date("cancelled_on");
      return body;
    };
    const reply=await entry.save(f,prepare,async(body,headers)=>{
      if(priorBody!==body){priorBody=body;attemptRevision=revision;}
      try{
        return receipt(await api(url,{method:mode==="edit"?"PATCH":mode==="remove"?"DELETE":"POST",
          ...(mode==="remove"?{}:{body}),headers:{...headers,"If-Match":'"'+attemptRevision+'"'}}),body);
      }catch(error){
        if(error.status!==412||!active(f))throw error;
        priorBody=null;
        let fresh;
        try{fresh=(await api(path(i.id),{readOnly:true,cache:"no-store"})).item;}
        catch(readError){
          if(S.stale)throw readError;
          throw Object.assign(Error(t("actions.readFailed")),{status:412});
        }
        if(!active(f)||fresh?.id!==i.id)throw error;
        latest=fresh;revision=fresh.updated_at;
        controller.refresh(fresh);picker?.refresh(fresh);refreshDetailView(fresh,S.passes);
        const review=f.querySelector("[data-action-review]"),a=current();
        review.hidden=false;review.textContent=a?t("actions.reviewCurrent")+": "+a.title+" · "+fmtDate(a.due_on)+(a.status==="open"?"":" · "+t("actions."+a.status)):t(mode==="create"?"actions.reviewChanged":"actions.missing");
        throw Object.assign(Error(t(allowed(a)?"actions.reviewChanged":"actions.notEditable")),{status:412});
      }
    });
    if(!active(f))throw Error(t("app.you-have-left-this-record"));
    const item=reply.item,aid=keyed?reply.action_id:id;
    upsert(item);captureActionState();
    const state=ensureActionDetail(item);
    if(mode!=="remove"&&locateDetailAction(item,state,aid)){}else state.expanded.delete(aid);
    detail({capture:false});
    A.postFocus={item:item.id,id:mode==="remove"?null:aid};
    const changed=keyed&&item.updated_at!==reply.committed_revision;
    notify(t(changed?"actions.confirmedChanged":({create:"actions.created",edit:"actions.updated",complete:"actions.done",cancel:"actions.cancelledNotice",reopen:"actions.reopened",remove:"actions.removed"}[mode])));
  });
  const form=dialogBody.querySelector("#modal-form");
  controller=mountActionForm(form,i,{locked:()=>pending||Boolean(form.dataset.createUnconfirmed)});
  if(mode==="complete"&&withLinks){
    picker=relationshipEditor=mountRelationshipPicker(form,{item:i,api,safeError,active:()=>active(form)&&controller.mode()==="new"});
    form.addEventListener("change",event=>{if(event.target.name==="result_mode"&&controller.mode()!=="new"){const section=form.querySelector("#relation-picker");if(section)section.open=false;}});
  }
  const body=form.querySelector(".dbody"),subject=form.querySelector(".fa-item-context");
  body.scrollTop=0;
  const focused=document.activeElement,frame=body.getBoundingClientRect(),target=focused?.getBoundingClientRect();
  if(body.contains(focused)&&target&&(target.top<frame.top||target.bottom>frame.bottom))subject.focus({preventScroll:true});
  cleanForm=comparableForm(form);
  dialogOpener={act:opener?.dataset.act||"action-plan",id:opener?.dataset.id||"",item:i.id,action:true,history:mode==="create"&&!!source};
}
function renderActionGroups(){
  const item=S.item;if(!actionsEnabled(item))return;
  const state=ensureActionDetail(item);captureActionState();
  for(const [selector,ended] of [["[data-action-detail-open]",false],["[data-action-detail-closed]",true]]){
    const group=main.querySelector(selector);if(group)group.innerHTML=actionDetailGroupMarkup(item,state,ended);
  }
  queueRecordNavigation();
}
main.addEventListener("input",event=>{
  if(event.target.id!=="action-detail-search"||event.isComposing||!actionsEnabled(S.item))return;
  const state=ensureActionDetail(S.item);state.query=event.target.value;state.openPage=state.closedPage=0;renderActionGroups();
});
main.addEventListener("compositionend",event=>{
  if(event.target.id==="action-detail-search"&&actionsEnabled(S.item)){
    const state=ensureActionDetail(S.item);state.query=event.target.value;state.openPage=state.closedPage=0;renderActionGroups();
  }
});
main.addEventListener("click",event=>{
  const button=event.target.closest("[data-action-detail-page],[data-action-detail-all],[data-action-return-history]");
  if(!button||button.disabled||!actionsEnabled(S.item))return;
  const state=ensureActionDetail(S.item);captureActionState();
  if(button.hasAttribute("data-action-return-history")){
    const visit=A.detail.historyReturn;A.detail.historyReturn=null;
    if(visit&&visit.item===S.item.id){
      A.detail.state=visit.state;
      refreshItemActions({capture:false});restoreRecordView(main,visit.view);
      const source=[...main.querySelectorAll("#events [data-act=action-from-record]")].find(n=>n.dataset.id===visit.event)||main.querySelector("#events");
      if(source!==document.activeElement){source?.focus({preventScroll:true});source?.scrollIntoView({block:"nearest",behavior:"instant"});}
    }else{state.source=null;refreshItemActions({capture:false});main.querySelector("#events")?.focus();}
    return;
  }
  if(button.hasAttribute("data-action-detail-all")){
    A.detail.historyReturn=null;state.source=null;state.openPage=state.closedPage=0;refreshItemActions();main.querySelector("#item-actions-heading")?.focus({preventScroll:true});return;
  }
  const group=button.dataset.actionDetailGroup;state[group]=Math.max(0,Number(button.dataset.actionDetailPage)||0);renderActionGroups();
  const container=main.querySelector(group==="openPage"?"[data-action-detail-open]":"[data-action-detail-closed]");
  const next=container?.querySelector("[data-action-detail-page]:not(:disabled)")||container?.querySelector("summary");
  next?.focus({preventScroll:true});next?.scrollIntoView({block:"nearest",behavior:"instant"});
});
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
function confirmAction(title, description, action, fn, editor="",details="") {
  openModal(
    dialogFrame(
      title,
      t("app.confirm-action"),
      "<p>" + esc(description) + "</p>"+details,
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
  const withLinks=relationshipsEnabled(i);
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
          method:"DELETE",...(!file||withLinks?{headers:{"If-Match":'"'+revision+'"'}}:{}),
        });
      }catch(error){
        if(file&&!withLinks||error.status!==412||S.stale)throw error;
        const latest=(await api(path(i.id))).item;
        if(!dialog.open||!dialogBody.contains(form)||latest?.id!==i.id||S.item?.id!==i.id)return false;
        refreshDetailView(latest,S.passes);
        const current=(latest[key]||[]).find(entry=>entry.id===id);
        if(!current){notify(t("app.this-entry-was-removed"),true);return;}
        revision=latest.updated_at;
        let review=form.querySelector('[data-delete-review]');
        if(!review){review=document.createElement('section');review.className='delete-review';review.dataset.deleteReview='';review.tabIndex=-1;
          form.querySelector('#form-error').before(review);}
        // A fresh explicit decision, not an automatic retry of a destructive action.
        review.innerHTML=file?
          '<h3>'+esc(t("relationships.deleteChanged"))+'</h3><dl><dt>'+esc(t("relationships.currentFile"))+'</dt><dd>'+esc(current.name)+
          (attachmentDuplicateLabel(attachmentDuplicates(latest.attachments||[]).get(id))?' · '+esc(attachmentDuplicateLabel(attachmentDuplicates(latest.attachments||[]).get(id))):"")+'</dd></dl>':
          ("<h3>"+t("app.the-record-has-changed-review-it-before-deleting")+"</h3><dl><dt>"+t("app.current-entry")+"</dt><dd>")+esc(current.title)+("</dd><dt>"+t("app.dates")+"</dt><dd>")+esc(fmtDate(current.date))+("</dd><dt>"+t("app.type")+"</dt><dd>")+esc(recordKindLabel(current.kind))+'</dd>'+
          (current.notes?("<dt>"+t("app.current-notes")+"</dt><dd>")+esc(current.notes)+'</dd>':'')+'</dl>';
        form.querySelector("[data-rel-delete-impact]")?.remove();
        if(withLinks)review.insertAdjacentHTML("afterend",deleteRelationshipImpact(latest,id,file));
        form.querySelector('.dbody > p').textContent=file?t("relationships.deleteChanged"):t("app.the-current-entry-below-will-be-removed-from-the-record");
        form.querySelector('[type=submit]').textContent=t("app.confirm-deletion-of-updated-entry");
        review.focus({preventScroll:true});review.scrollIntoView({block:'nearest'});
        return false;
      }
      const newItem = j.item || (await api(path(i.id))).item;
      upsert(newItem);
      detail();
      notify(file ? t("app.file-deleted") : t("app.entry-deleted"));
    },file?"delete-file":"delete-record",withLinks?deleteRelationshipImpact(i,id,file):"",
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
    if(material.active)leaveMaterial();if(actionModeActive())leaveActionMode();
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
    case "action-plan":
    case "action-plan-source":
      actionForm("create",null,a==="action-plan-source"?el.dataset.id:null,el);
      break;
    case "action-edit":case "action-complete":case "action-cancel":case "action-reopen":case "action-remove":
      actionForm(a.slice(7),el.dataset.id,null,el);
      break;
    case "action-from-record":{
      if(!actionsEnabled(S.item))break;
      const state=ensureActionDetail(S.item);captureActionState();
      el.focus({preventScroll:true});
      A.detail.historyReturn={item:S.item.id,event:el.dataset.id,view:captureRecordView(main),state:{...state,expanded:new Set(state.expanded)}};
      state.source=el.dataset.id;state.query="";state.openPage=state.closedPage=0;state.closedOpen=true;
      const related=S.item.actions.filter(row=>row.source_event_id===state.source||row.completion_event_id===state.source);
      const selected=related.find(row=>row.id===relationshipVisit?.action)|| (related.length===1?related[0]:null);
      if(selected)locateDetailAction(S.item,state,selected.id,{keepSource:true});
      refreshItemActions({capture:false});
      const target=(selected&&actionTarget(selected.id)?.querySelector("summary"))||main.querySelector("#item-actions-heading");
      target?.focus({preventScroll:true});target?.scrollIntoView({block:"center",behavior:"instant"});break;
    }
    case "event":
      eventForm();
      break;
    case "edit-event":
    case "edit-event-links":
      eventForm(el.dataset.id,a==="edit-event-links");
      break;
    case "share":
      shareForm();
      break;
    case "preview-linked-file":
      receiptPreview(el.dataset.id);
      dialogOpener={act:a,id:el.dataset.id,item:S.item?.id,relationEvent:el.dataset.relOwner};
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
      if(actionModeActive())leaveActionMode();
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
      if(actionModeActive()&&a==="toggle-view"){stopFollowups();break;}
      const leaving=actionModeActive(),prior=A.normalPlace;
      if(leaving)leaveActionMode();
      S.view =
        a === "view-cards" ? "cards" : a === "view-list" ? "list" : "dates";
      if (S.view !== "dates") S.previousView = S.view;
      if(!leaving)S.limit = 24;
      home();
      if(leaving&&prior?.view===S.view&&prior.scope===S.scope)restoreCollectionView({...prior.place,within:false});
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
      // A failed private record or optional editor does not invalidate the
      // loaded list. The common private-return gate verifies its owner
      // before showing it; a collection retry itself still forces a read.
      if(!/^#(?:item|case)\/[^/?#]+$/.test(location.hash))S.ready=false;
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
// Restore only the history control that opened the dialog (or the surviving
// search/add control when a write removed the opener). Native WebKit may keep
// activeElement inside a closed dialog until a later focusout.
function restoreHistoryDialogFocus(opener,route,{immediate=false}={}){
  if(dialog.open||S.stale||route!==S.route||!opener?.item||opener.item!==S.item?.id||location.hash!==itemUrl(opener.item)||
     !["edit-event","edit-event-links","delete-event","preview-linked-file"].includes(opener.act))return false;
  if(historyReturnFocus?.opener===opener&&historyReturnFocus.route===route){
    historyReturnFocus.restore();
    return true;
  }
  const recordSection=main.querySelector("#events");
  if(!recordSection)return false;
  stopHistoryReturnFocus();
  const guard=new AbortController();
  let frame=0;
  const stop=()=>{guard.abort();if(frame)cancelAnimationFrame(frame);frame=0;};
  const current=()=>!guard.signal.aborted&&!dialog.open&&!S.stale&&!document.hidden&&
    dialogOpener===opener&&S.route===route&&location.hash===itemUrl(opener.item)&&S.item?.id===opener.item&&recordSection.isConnected;
  const findOpener=()=>[...recordSection.querySelectorAll("[data-act]")].find(node=>
    node.getClientRects().length&&node.dataset.act===opener.act&&(!opener.id||node.dataset.id===opener.id)&&(!opener.relationEvent||node.dataset.relOwner===opener.relationEvent));
  const target=()=>findOpener()||(opener.act==="edit-event-links"?[...recordSection.querySelectorAll("[data-act=edit-event]")].find(n=>n.dataset.id===opener.id):null)||
    recordSection.querySelector(".record-search-controls input")||recordSection.querySelector('[data-act="event"]');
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

  const unsettled=active=>!active||!active.isConnected||active===document.body||active===main||dialog.contains(active);
  const restore=(force=false)=>{
    if(!current()){stop();return;}
    const next=target(),active=document.activeElement;
    if(!next)return;
    if(active===next)return;
    // Immediately after our own close() no further user interaction has
    // occurred. On later native settlement only replace an unowned focus.
    if(!force&&!unsettled(active)){stop();return;}
    next.focus({preventScroll:true});
    // Never scroll a failed/premature focus attempt, or shift a reachable
    // target under a pointer. Wait for the real focus settlement instead.
    if(document.activeElement===next&&!reachable(next)){
      next.scrollIntoView({block:"nearest",inline:"nearest",behavior:"instant"});
      if(!reachable(next))next.scrollIntoView({block:"center",inline:"nearest",behavior:"instant"});
    }
  };
  const schedule=()=>{
    if(frame||guard.signal.aborted)return;
    frame=requestAnimationFrame(()=>{frame=0;restore();});
  };
  const options={capture:true,signal:guard.signal};
  for(const event of ["pointerdown","keydown","wheel","touchstart"])document.addEventListener(event,stop,options);
  window.addEventListener("blur",stop,{signal:guard.signal});
  document.addEventListener("focusin",event=>{
    if(event.target===target())return;
    if(unsettled(event.target))schedule();else stop();
  },options);
  document.addEventListener("focusout",event=>{
    // A real native focus release may occur after the dialog's close event.
    // Recheck on the next render opportunity, after any competing focusin.
    if(dialog.contains(event.target)||event.target===target())schedule();
  },options);
  historyReturnFocus={opener,route,restore,stop};
  restore(immediate);schedule();
  return true;
}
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
      const opener=dialogOpener,route=S.route;
      dialog.close();
      restoreHistoryDialogFocus(opener,route,{immediate:true});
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
    closeRelationships();
    clearReceiptPreview();
    releaseIntake();
    if (dialogBody.querySelector(".receipt-image,.receipt-intake,[data-serial-lookup],#relation-picker,[data-editor=action]"))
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
  if(!dialog.open&&closedOpener?.action&&closedOpener.item===S.item?.id&&!S.stale){
    const result=A.postFocus;A.postFocus=null;
    const target=result?.item===S.item.id?(actionTarget(result.id)?.querySelector("summary")||main.querySelector("#record-dates [data-act=action-plan]")):
      [...main.querySelectorAll("[data-act]")].find(n=>n.dataset.act===closedOpener.act&&(!closedOpener.id||n.dataset.id===closedOpener.id))||
        main.querySelector(closedOpener.history?"#events [data-act=event]":"#record-dates [data-act=action-plan]");
    if(target){
      target.closest("[data-action-ended]")?.setAttribute("open","");
      target.closest("[data-action-entry]")?.setAttribute("open","");
      target.focus({preventScroll:true});
      const r=target.getBoundingClientRect(),nav=main.querySelector(".record-nav")?.getBoundingClientRect(),top=document.querySelector(".top")?.getBoundingClientRect()?.bottom||0;
      const edge=Math.max(top,nav&&nav.top<top+4?nav.bottom:0);
      if(r.top<edge||r.bottom>innerHeight)target.scrollIntoView({block:"center",behavior:"instant"});
      if(result&&motionOK())play(target,[{boxShadow:"inset 0 0 0 2px #719763"},{boxShadow:"inset 0 0 0 2px transparent"}],{duration:560});
    }
    return;
  }
  if(restoreHistoryDialogFocus(closedOpener,closedRoute))return;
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
window.addEventListener("popstate", observeWorkspaceHistory);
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
    if(S.itemActions){
      if(isCollectionPage()){void refreshActionSummary(true);if(actionModeActive())void readActionPage(A.window,A.offset,{silent:true});}
      else if(S.item&&recordPage()==="detail"&&!dialog.open)refreshItemActions();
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
window.addEventListener("pagehide", () => {clearTimeout(dayTimer);leaveMaterial();closeRelationships();retireLinkDownload();relationshipVisit=null;resetActions();});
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
