import { mountWorkspaceRail } from "./workspace-shell.js";
import { localDay, days, limits, best, attachmentN, scopeItems as scopedItems,
  categoryOptions as scopedCategories, selectItems, deadlineEntries as collectDeadlines,
  summary as inventorySummary, collectionFingerprint } from "./collection-model.js";
import { onAccountChange } from "./account-sync.js";
import { mountServiceSheet, forgetServiceDraft } from "./case-sheet.js";
import { play, enter, cancelWithin, cancelAll, reduced, stagger } from "./motion-runtime.js";
import { bindSerialLookup, serialDialog } from "./serial-lookup.js";
import { mountReceiptReader } from "./receipt-reader.js";
import { intakeContent, mountReceiptIntake } from "./receipt-intake.js";
import { itemEditorFields, mountItemEditor, readItemEditor } from "./item-editor.js";
import { mountRecordSearch, recordSearchState } from "./event-search.js";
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
const btn = (id, label, sym = "plus", style = "") =>
  '<button type="button" class="btn ' +
  style +
  '" data-act="' +
  id +
  '">' +
  icon(sym) +
  esc(label) +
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
    esc(i.category || "物品") +
    "</span>" +
    obj(type) +
    "</div>"
  );
}
const fields = {
  category: "分类",
  brand: "品牌",
  model: "型号",
  purchased_on: "购买日期",
  warranty_until: "保修截止日",
};
const categories = [
  "数码电子",
  "家用电器",
  "家居生活",
  "运动户外",
  "工具设备",
  "服饰配件",
  "其他",
];
const eventKinds = ["购入", "保养", "维修", "售后", "转手", "其他"];
const fmtDate = (v) =>
  v ? String(v).slice(0, 10).replaceAll("-", ".") : "未填写";
function dueText(d) {
  return d == null
    ? "未设置"
    : d === 0
      ? "今天截止"
      : d < 0
        ? "已过 " + -d + " 天"
        : d + " 天后到期";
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
  if (i.archived_at) return '<span class="status archived">已归档</span>';
  const x = best(i);
  return x
    ? chip(
        x.d,
        x.d === 0
          ? x.label + "今天截止"
          : x.d < 0
            ? x.label + "期已过"
            : x.d <= 30
              ? x.label + "余 " + x.d + " 天"
              : x.label + "期内",
      )
    : chip(null, "未设截止日");
}
const itemUrl = (id) => "#item/" + encodeURIComponent(id);
const path = (id) => "/api/items/" + encodeURIComponent(id);
const safeError = (err) =>
  err instanceof TypeError
    ? "暂时连不上物续笺。请检查网络后重试。"
    : err?.message || "操作未完成，请重试。";
function stopOldAccount(message = "当前登录账户已更换，请重新打开此页面。") {
  if (S.stale) return;
  S.stale = true;
  listRevision++; listRequest=null; refreshAfterDialog=false;
  retireRecordRead();
  historyControls=null;
  collectionPlace = null;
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
  document.querySelector("#workspace-location-text").textContent = "我的物品";
  document.title = "我的物品 · 物续笺 Foliorill";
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
    '<section class="empty"><h2>请重新打开物品库</h2><p>' +
    esc(message) +
    '</p><div class="row-actions"><a class="btn btn-primary" href="/app">打开当前物品库</a></div></section>';
  main.focus({ preventScroll: true });
}
async function api(url, opt = {}) {
  if (S.stale) throw Error("请重新打开物品库。");
  const { download = false, readOnly = false, signal: externalSignal, ...request } = opt;
  const o = {
    credentials: "same-origin",
    ...request,
    headers: {
      Accept: download ? "text/calendar" : "application/json",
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
    if(S.stale) throw Error("请重新打开物品库。");
    if(externalSignal?.aborted)throw new DOMException("Read superseded","AbortError");
    if(controller.signal.aborted || error.name==="AbortError"){
      throw Error(download ? "连接超时，请重试。" : o.method && o.method!=="GET" && !readOnly
        ? "暂未收到保存结果。请刷新核对后再试。" : "连接超时，请重新加载。");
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
      if(S.stale)throw Error("请重新打开物品库。");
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
  if (S.stale) throw Error("请重新打开物品库。");
  if (res.status === 401) {
    if (S.viewer) stopOldAccount("当前登录已失效，请重新打开此页面。");
    else location.assign("/login");
    throw new Error("请重新登录。");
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
          ? "日历文件暂不可用，请重试。"
          : "文件暂不可用，请重试。",
      );
    const file = await readDownload(res,progress);
    if (S.stale) throw Error("请重新打开物品库。");
    if(!file.size)throw Error("未收到完整文件，请重试。");
    return file;
  }
  if (res.status === 204) return {};
  let j;
  try {
    j = await res.json();
  } catch(error) {
    if (signal.aborted) throw error;
    if (res.ok) throw Error("未收到完整结果，请重新核对。");
    j = {};
  }
  if(signal.aborted)throw new DOMException("Read superseded","AbortError");
  if (S.stale) throw Error("请重新打开物品库。");
  if (!res.ok) {
    if (res.status === 409 && j.code === "ACCOUNT_CHANGED") {
      stopOldAccount();
      throw Error("当前登录账户已更换。");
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
            404: "找不到这份记录，可能已被删除。",
            413: "文件太大，请选择较小的文件。",
            422: "有一项内容格式不正确，请检查后再试。",
            429: "操作较频繁，请稍后重试。",
          }[res.status] ||
          "操作未完成，请稍后再试。",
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
    '<section class="welcome"><div class="welcome-copy"><span class="eyebrow">第一份物品档案</span><h2>从手边的一件物品开始。</h2><p>比如常用的耳机。先记下名称，购买凭证、保修日期和维修记录都可以稍后补上。</p><div class="row-actions">' +
    btn("add", "添加第一件物品", "plus", "btn-primary") +
    '<a class="btn" href="/import">从表格导入</a><a class="btn btn-quiet" href="/demo">体验示例 ' +
    icon("arrow") +
    '</a></div></div><div class="welcome-art" aria-hidden="true"><div class="tag-sheet">' +
    obj("headphones") +
    "<span>FR / 001</span></div></div></section>"
  );
}
const archiveDay = (value) => {
  const d = new Date(value);
  return Number.isNaN(d.getTime())
    ? fmtDate(value)
    : [
        d.getFullYear(),
        String(d.getMonth() + 1).padStart(2, "0"),
        String(d.getDate()).padStart(2, "0"),
      ].join(".");
};
const scopeItems = () => scopedItems(S.items,S.scope);
const categoryOptions = () => scopedCategories(S.items,S.scope);
const filterRows = () => selectItems(S.items,S);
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
        "物品档案",
    ) +
    '</p><div class="card-bottom">' +
    itemChip(i) +
    (n
      ? '<span class="file-count" aria-label="' +
        n +
        '份附件">' +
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
        "物品档案",
    ) +
    "</small></div>" +
    '<span class="compact-category">' +
    esc(i.category || "未分类") +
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
      ? icon("clip") + '<span aria-label="' + n + ' 份附件">' + n + " 份</span>"
      : "<span>—</span>") +
    "</span>" +
    icon("go") +
    "</a>"
  );
}
function compactRows(rows) {
  return (
    '<div class="compact-list"><div class="compact-heading" aria-hidden="true"><span>物品</span><span>分类</span><span>' +
    (S.scope === "archived" ? "归档日期" : "截止日期") +
    "</span><span>凭证</span></div>" +
    rows.map(compact).join("") +
    "</div>"
  );
}
function viewButtons() {
  return (
    '<div class="view-picker" role="group" aria-label="物品视图">' +
    [
      ["cards", "卡片", "grid", "view-cards"],
      ["list", "清单", "rows", "view-list"],
      ...(S.scope === "active"
        ? [["dates", "日期", "calendar", "toggle-view"]]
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
    return '<section class="empty"><h3>没有符合条件的日期</h3><p>在物品档案中填写退货或保修截止日，这里便会显示。</p></section>';
  return (
    '<div class="list-deadlines">' +
    entries
      .slice(0, S.limit)
      .map(
        (x) =>
          '<a href="' +
          itemUrl(x.item.id) +
          '" class="deadline-row" data-term="' + x.label + '"><span class="date-tile"><small>' +
          Number(x.date.slice(5, 7)) +
          " 月</small><b>" +
          x.date.slice(-2) +
          '</b></span><span class="next-info"><strong class="next-name">' +
          esc(x.item.name) +
          "</strong><small>" +
          fmtDate(x.date) +
          " · " +
          x.label +
          "期截止</small></span>" +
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
      : '<section class="empty"><h3>这里没有匹配的物品</h3><p>' +
        (S.serialLookup && S.query.trim() ? '如果输入的是设备编号，可使用上方“查序列号”。' : S.filter==="missing-files"&&!S.category&&!S.query.trim() ? '当前清单的物品已配有凭证。' : '试试其他查询词，或清除筛选。') +
        '</p><div class="row-actions">' +
        btn("clear", "清除筛选", "x") +
        "</div></section>";
  return (
    '<div class="group-heading"><h2 aria-live="polite">' +
    (dates ? "日期清单" : S.scope === "archived" ? "已归档" : "在用物品") +
    " · " +
    n +
    (dates ? " 条" : " 件") +
    "</h2>" +
    (!S.archiveAvailable ? viewButtons() : "") +
    "</div>" +
    content +
    (hasMore
      ? '<div class="load-row">' +
        btn(
          "more",
          "显示更多" +
            (dates ? "日期" : "物品") +
            "（已显示 " +
            S.limit +
            " / " +
            n +
            "）",
          "plus",
        ) +
        "</div>"
      : "")
  );
}
const metric = (act, n, label, sym) =>
  (S.items.length
    ? '<button type="button" class="metric"'
    : '<div class="metric"') +
  ' data-metric="' +
  act +
  (S.items.length ? '" data-act="' : '" data-inactive="') +
  act +
  '" aria-label="' +
  esc(label) +
  "，" +
  n +
  '"><span class="metric-icon">' +
  icon(sym) +
  '</span><span class="metric-info"><span class="metric-name">' +
  label +
  '</span><strong class="metric-number">' +
  n +
  "</strong></span>" +
  (S.items.length ? "</button>" : "</div>");
function upcomingFocus(next) {
  if (!next) return "";
  const state = next.d === 0 ? "today" : next.d <= 30 ? "near" : "later";
  const figure =
    next.d === 0 ? "今天" : next.d >= 10000 ? next.date.slice(0, 4) : next.d;
  const unit = next.d === 0 ? "截止" : next.d >= 10000 ? "年到期" : "天后到期";
  return (
    '<a href="' +
    itemUrl(next.item.id) +
    '" class="priority priority-' +
    state +
    '"><span class="priority-copy"><span class="priority-kicker">' +
    icon("calendar") +
    '下一项到期</span><strong class="priority-name">' +
    esc(next.item.name) +
    '</strong><span class="priority-meta">' +
    esc(next.label) +
    "截止 · " +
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
  document.title = "我的物品 · 物续笺 Foliorill";
  document.querySelector("#workspace-location-text").textContent = "我的物品";
  const full = S.items, stats=inventorySummary(full),
    {active:all,archived,near,files}=stats;
  if (S.category && !categoryOptions().includes(S.category)) S.category = "";
  const focusBand = upcomingFocus(stats.upcoming);
  main.innerHTML =
    '<div class="intro"><div><h1>我的物品</h1><p class="description">管理购买凭证、使用记录与售后日期</p></div><div class="intro-tools"><div class="intro-actions">' +
    (full.length
      ? '<a class="btn btn-quiet intro-import" href="/import" aria-label="从表格导入">' +
        icon("doc") +
        '<span class="import-long">从表格导入</span><span class="import-short" aria-hidden="true">导入</span></a>'
      : "") +
    btn("calendar", "日历", "calendar") +
    btn("add", "添加物品", "plus", "btn-primary") +
    "</div>" +
    '</div></div><div class="overview ' +
    (focusBand ? "has-priority" : "") +
    '">' +
    focusBand +
    '<section class="summary" aria-label="物品库概览">' +
    metric("all", all.length, "在用物品", "box") +
    metric("soon", near, "30 天内到期", "calendar") +
    metric(
      "files",
      files,
      "在用物品凭证",
      "clip",
    ) +
    "</section></div>" +
    (full.length
      ? '<section class="collection" aria-label="查找物品">' +
        (S.archiveAvailable
          ? '<div class="scope-row"><div class="inventory-scope" role="group" aria-label="档案状态">' +
            '<button type="button" data-act="scope-active" aria-pressed="' +
            (S.scope === "active") +
            '">在用 <span>' +
            all.length +
            "</span></button>" +
            '<button type="button" data-act="scope-archived" aria-pressed="' +
            (S.scope === "archived") +
            '">' +
            icon("archive") +
            "已归档 <span>" +
            archived +
            "</span></button></div>" +
            (scopeItems().length ? viewButtons() : "") +
            (S.scope === "archived"
              ? '<p class="scope-note">历史档案、原件和交接卡保留；到期提醒已暂停。</p>'
              : "") +
            "</div>"
          : "") +
        (scopeItems().length
          ? '<div class="workspace-toolbar">' +
            '<div class="filters" role="group" aria-label="筛选物品">' +
            (S.scope === "active"
              ? [
                  ["all", "全部"],
                  ["soon", "即将到期"],
                  ["files", "有凭证"],
                  ["missing-files", "无凭证"],
                  ["none", "无截止日"],
                ]
              : [
                  ["all", "全部"],
                  ["files", "有凭证"],
                  ["missing-files", "无凭证"],
                ]
            )
              .map(
                ([v, l]) =>
                  '<button class="filter ' +
                  (v === S.filter ? "active" : "") +
                  '" aria-pressed="' +
                  (v === S.filter) +
                  '" data-filter="' +
                  v +
                  '">' +
                  l +
                  "</button>",
              )
              .join("") +
            '</div><div class="tools" data-options-open="' +
            S.optionsOpen +
            '"><div class="search-tools"><label class="searchbox">' +
            icon("search") +
            '<span class="sr-only">查找名称、品牌、型号、商家或分类</span><input type="search" id="q" value="' +
            esc(S.query) +
            '" placeholder="查找物品…" maxlength="160"></label>' +
            (S.serialLookup ? btn("find-serial","查序列号","tag","btn-quiet serial-tool") : "") +
            "</div>" +
            '<button type="button" class="btn btn-quiet filter-options" data-act="filter-options" aria-label="筛选与排序" aria-expanded="' +
            S.optionsOpen +
            '">' +
            icon("adjust") +
            '<span class="filter-options-label">筛选与排序</span><span aria-hidden="true" class="filter-options-compact">筛选</span></button>' +
            '<select id="cat-filter" class="sort" data-chosen="' +
            !!S.category +
            '" aria-label="物品分类"><option value="">所有分类</option>' +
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
            '" aria-label="排列方式" ' +
            (S.view === "dates" ? "hidden" : "") +
            ">" +
            [
              ["recent", "最近更新"],
              ["name", "按名称"],
              ...(S.scope === "active" ? [["date", "按截止日"]] : []),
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
              "<h2>还没有归档记录</h2><p>退货、转手或不再使用的物品可归档；原始凭证和历史依然能找到。</p>" +
              btn("scope-active", "返回在用物品", "arrow") +
              (S.serialLookup ? btn("find-serial","查序列号","search","btn-quiet") : "") +
              "</section>"
            : '<section class="empty"><h2>当前没有在用物品</h2><p>可以添加新物品，也可以恢复已归档的物品。</p><div class="row-actions">' +
              btn("add", "添加物品", "plus", "btn-primary") +
              btn("scope-archived", "查看已归档", "archive") +
              (S.serialLookup ? btn("find-serial","查序列号","search","btn-quiet") : "") +
              "</div></section>") +
        "</section>"
      : welcome());
}
const capabilityKeys = {
  serialLookup:"serial_lookup", archiveAvailable:"archive_status", attachmentIdempotency:"attachment_idempotency",
  creationIdempotency:"creation_idempotency",eventIdempotency:"event_idempotency",passIdempotency:"pass_idempotency",
};
function applyInventory(reply) {
  if(!Array.isArray(reply.items))throw Error("未收到完整物品清单，请重试。");
  const changed=collectionFingerprint(S.items)!==collectionFingerprint(reply.items)||
    Object.entries(capabilityKeys).some(([key,cap])=>S[key] !== (reply.capabilities?.[cap]===true));
  listRevision++;
  S.items=reply.items;
  for(const [key,cap] of Object.entries(capabilityKeys)) S[key]=reply.capabilities?.[cap]===true;
  if(!S.archiveAvailable) S.scope="active";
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
  if(node.id)return {id:node.id};
  if(node.dataset.filter)return {filter:node.dataset.filter};
  if(node.dataset.act)return {act:node.dataset.act};
  if(node.matches(".group-heading h2"))return {heading:true};
  return null;
}
function resolveIdentity(mark) {
  if(!mark)return null;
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
  const visible=focusedRecord&&inView(focusedRecord)?focusedRecord:[...main.querySelectorAll(sourceLinks)].find(inView);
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
  node ||= main.querySelector(".group-heading h2")||main;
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
      notify("物品清单已更新");
    }
  }catch(error){
    // Keep the last complete collection on a temporary connection failure.
    // Account changes are handled centrally by the response guard instead.
    if(listRequest===ticket&&ticket.route===S.route&&!document.hidden&&!S.stale&&isCollectionPage())
      notify("暂未同步，当前显示上次读取的清单。",true);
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
  document.title=item.name+" · 物续笺 Foliorill";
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
    if(reply.item?.id!==ticket.id||page==="detail"&&!Array.isArray(shared?.passes))throw Error("未收到完整档案，请重试。");
    if(page==="case")releaseServiceSheet?.refresh(reply.item);
    else if(refreshDetailView(reply.item,shared.passes))notify("物品档案已更新");
  }catch(error){
    if(!valid())return;
    if(dialog.open||dirty||pending){recordRefreshAfterDialog=true;return;}
    if(error.status===404){
      if(page==="case"){releaseServiceSheet?.missing?.();return;}
      listRevision++;S.items=S.items.filter(i=>i.id!==ticket.id);
      location.hash="items";
      notify("这件物品已不在当前档案中，已返回物品库。",true);
    }else if(page==="case")releaseServiceSheet?.unavailable?.();
    else notify("暂未同步，当前显示上次读取的档案。",true);
  }finally{
    ticket.controller.abort();
    if(recordRequest===ticket)recordRequest=null;
  }
}
async function route() {
  if (S.stale) return;
  retireRecordRead();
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
        home();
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
      throw Error("物品链接格式不正确。");
    }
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
        '<div class="loading-state" role="status">正在读取物品…</div>';
    const [j, p] = await Promise.all([
      api(path(id)),
      match[1] === "case"
        ? Promise.resolve({ passes: [] })
        : api(path(id) + "/passes"),
    ]);
    if (tick !== S.route) return;
    S.item = j.item;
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
      document.title = "制作售后资料单 · 物续笺 Foliorill";
      document.querySelector("#workspace-location-text").textContent =
        "售后资料单";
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
    if (tick === S.route)
      main.innerHTML =
        '<section class="fail-state"><h2>暂时无法打开</h2><p>' +
        esc(safeError(e)) +
        '</p><div class="row-actions" style="justify-content:center;margin-top:14px">' +
        btn("retry", "重试", "arrow") +
        '<a class="btn" href="/app">返回物品库</a></div></section>';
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
function price(i) {
  if (i.price === null || i.price === undefined || i.price === "") return "";
  try {
    return new Intl.NumberFormat("zh-CN", {
      style: "currency",
      currency: i.currency || "CNY",
      maximumFractionDigits: 4,
    }).format(i.price);
  } catch {
    return String(i.price) + " " + (i.currency || "");
  }
}
function facts(i) {
  const fs = [
    ["分类", i.category],
    ["品牌", i.brand],
    ["型号", i.model],
    ["序列号", i.serial],
    ["购买日期", i.purchased_on ? fmtDate(i.purchased_on) : ""],
    ["商家", i.merchant],
    ["购买价格", price(i)],
  ].filter(([, v]) => v);
  return (
    (fs.length
      ? '<dl class="facts">' +
        fs
          .map(
            ([l, v]) =>
              '<div class="fact' + (l === "序列号" ? ' fact-long' : '') + '"><dt>' +
              l +
              "</dt><dd>" +
              esc(v) +
              "</dd></div>",
          )
          .join("") +
        "</dl>"
      : '<p class="muted-empty">可在编辑中补充型号、购买日期和商家。</p>') +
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
    esc(preview)+'…</span><span class="event-note-command"><span class="event-note-expand">展开完整说明</span>'+
    '<span class="event-note-fold">收起说明</span><span class="event-note-chevron" aria-hidden="true"></span></span></summary>'+
    '<div class="event-note-body"><p class="event-note">'+esc(value)+'</p>'+
    '<button class="btn btn-quiet event-note-close" data-event-note-close type="button">收起完整说明<span class="event-note-chevron" aria-hidden="true"></span></button></div></details>';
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
              '<li class="event-row" data-record-entry="'+esc(e.id)+'" data-record-entry-type="event" data-event-tone="'+(eventTones.get(e.kind)||'neutral')+'"><span class="event-mark">' +
              icon("history") +
              '</span><div class="event-top"><time datetime="'+esc(e.date)+'">' +
              esc(fmtDate(e.date)) +
              '</time><span class="badge">' +
              esc(e.kind || "记录") +
              '</span></div><div class="event-info"><strong>' +
              esc(e.title) +
              "</strong>" +
              eventNotes(e) +
              '</div><span class="event-actions">' +
              ib("edit-event", e.id, "编辑记录：" + e.title, "edit") +
              ib("delete-event", e.id, "删除记录：" + e.title, "trash") +
              "</span></li>",
          )
          .join("") +
        "</ol>"
    : '<p class="muted-empty">把更换零件、维修进度或保养日期按时间记下来。</p>';
}
function fileList(i) {
  const a = i.attachments || [];
  return a.length
    ? '<ul class="files">' +
        a
          .map(
            (f) =>
              '<li class="file-row" data-record-entry-type="file" data-record-entry="'+esc(f.id)+'"><span class="file-mark">' +
              icon("doc") +
              '</span><div class="file-info"><strong class="file-name"><a href="' +
              path(i.id) +
              "/attachments/" +
              encodeURIComponent(f.id) +
              '" download>' +
              esc(f.name) +
              '</a></strong><p class="file-meta">' +
              esc(size(f.size)) +
              " · 私人文件</p></div>" +
              (["image/png", "image/jpeg", "image/webp"].includes(f.mime)
                ? '<button type="button" class="btn receipt-peek" data-act="preview-file" data-id="' +
                  esc(f.id) +
                  '" aria-label="查看凭证：' +
                  esc(f.name) +
                  '">' +
                  icon("eye") +
                  "查看</button>"
                : "") +
              ib("delete-file", f.id, "移除附件：" + f.name, "trash") +
              "</li>",
          )
          .join("") +
        "</ul>"
    : '<p class="muted-empty">在这里保存发票、收据和保修单。</p>';
}
function passList(a = S.passes) {
  return a.length
    ? '<ul class="passes">' +
        a
          .map((p) => {
            const u = shareURL(p.url),
              ended =
                p.expires_at && new Date(p.expires_at).getTime() <= Date.now();
            return (
              '<li class="pass-row" data-record-entry-type="pass" data-record-entry="'+esc(p.id)+'"><div class="pass-info"><strong>' +
              (ended ? "已到期的交接卡" : "交接卡") +
              '</strong><p class="pass-meta">有效至 ' +
              esc(fmtDate(p.expires_at)) +
              " · " +
              esc(
                [
                  "名称",
                  ...(p.fields || []).map((x) => fields[x]).filter(Boolean),
                ].join("、"),
              ) +
              "</p>" +
              (u && !ended
                ? '<a class="pass-url" href="' +
                  esc(u) +
                  '" target="_blank" rel="noopener noreferrer">查看交接卡 ↗</a>'
                : "") +
              "</div>" +
              (u && !ended ? ib("copy", p.id, "复制交接链接", "copy") : "") +
              ib("revoke", p.id, "撤销交接卡", "x") +
              "</li>"
            );
          })
          .join("") +
        "</ul>"
    : '<p class="muted-empty">尚未创建交接卡。你可以按需要选择展示的字段。</p>';
}
let recordNavFrame = 0;
function syncRecordNavigation() {
  const nav = main.querySelector(".record-nav");
  if (!nav) return;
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
    '我的物品</a>' +
    (S.archiveAvailable
      ? '<button type="button" class="record-life-link ' +
        (i.archived_at ? "is-archived" : "") +
        '" data-act="jump-record" data-id="record-lifecycle" aria-label="管理档案状态：' +
        (i.archived_at ? "已归档" : "在用档案") + '">' +
        '<span class="record-life-indicator" aria-hidden="true"></span><span>' +
        (i.archived_at ? "已归档" : "在用档案") +
        '</span><small>管理</small>' + icon("arrow") + '</button>'
      : "") +
    '</div><div class="detail-hero">' +
    art(i) +
    '<div class="detail-title"><span class="eyebrow">ITEM RECORD / 物品档案</span><h1>' +
    esc(i.name) +
    "</h1><p>" +
    esc(
      [i.brand, i.model].filter(Boolean).join(" · ") ||
        i.category ||
        "私人物品",
    ) +
    '</p></div><div class="row-actions">' +
    ((!i.archived_at && !attachmentN(i))
      ? btn("upload", "保存购买凭证", "clip", "btn-primary") + btn("edit", "编辑物品", "edit")
      : "") +
    '<a class="btn ' +
    (!i.archived_at && !attachmentN(i) ? "" : "btn-primary") +
    '" href="#case/' +
    encodeURIComponent(i.id) +
    '">' +
    icon("doc") +
    "制作售后资料单</a>" +
    ((i.archived_at || attachmentN(i)) ? btn("edit", "编辑物品", "edit") : "") +
    "</div></div>" +
    '<nav class="record-nav" aria-label="档案目录">' +
    [
      ["record-dates", "重要日期", "calendar", "日期"],
      ["files", "凭证与文件", "clip", "凭证"],
      ["events", "使用记录", "history", "记录"],
      ["record-facts", "基本资料", "tag", "资料"],
      ["passes", "交接卡", "share", "交接"],
      ["record-export", "导出档案", "down", "导出"],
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
    '重要日期</h2></div><div class="deadline-stack">' +
    dateTile("退货截止", i.return_until) +
    dateTile("保修截止", i.warranty_until) +
    '</div></section><section class="panel record-facts" id="record-facts" tabindex="-1" aria-labelledby="record-facts-heading"><div class="panel-heading"><h2 id="record-facts-heading">' +
    icon("tag") +
    "基本资料</h2></div>" +
    facts(i) +
    '</section></aside><div class="detail-main"><section class="panel" id="files" tabindex="-1" aria-labelledby="files-heading"><div class="panel-heading"><h2 id="files-heading">' +
    icon("clip") +
    "凭证与文件</h2>" +
    btn("upload", "添加文件", "plus") +
    "</div>" +
    fileList(i) +
    '</section><section class="panel" id="events" tabindex="-1" aria-labelledby="events-heading"><div class="panel-heading"><h2 id="events-heading">' +
    icon("history") +
    "使用记录</h2>" +
    btn("event", "记一笔", "plus") +
    "</div>" +
    '<div data-record-search></div>' +
    '</section><section class="panel" id="passes" tabindex="-1" aria-labelledby="passes-heading"><div class="panel-heading"><h2 id="passes-heading">' +
    icon("share") +
    "交接卡</h2>" +
    btn("share", "制作交接卡", "share") +
    '</div><p class="section-sub">向下一位使用者提供选定资料的独立快照；原始档案和附件仍保存在你的账户中。</p>' +
    passList(passes) +
    '</section><section class="panel quick-export" id="record-export" tabindex="-1" aria-labelledby="record-export-heading"><div class="panel-heading"><h2 id="record-export-heading">' +
    icon("down") +
    '导出档案</h2></div><p class="section-sub">将完整的物品资料、使用记录与原始凭证保存到本机。</p><div class="panel-actions"><a class="btn" href="' +
    path(i.id) +
    '/export.zip" download>' +
    icon("down") +
    '下载完整档案</a></div></section></div></div>' +
    (S.archiveAvailable
      ? '<section class="record-state ' +
        (i.archived_at ? "record-archived" : "") +
        '" id="record-lifecycle" tabindex="-1" aria-labelledby="record-lifecycle-heading"><div>' +
        icon(i.archived_at ? "archive" : "box") +
        '<span><strong id="record-lifecycle-heading">' +
        (i.archived_at ? "已归档" : "在用档案") +
        "</strong><small>" +
        (i.archived_at
          ? archiveDay(i.archived_at) + " 归档 · 不计入在用清单与到期提醒"
          : "退货、转手或不再使用后，可归档留存") +
        "</small></span></div>" +
        btn(
          i.archived_at ? "restore-item" : "archive-item",
          i.archived_at ? "恢复为在用" : "归档物品",
          i.archived_at ? "history" : "archive",
        ) +
        "</section>"
      : "") +
    '<div class="data-destructive"><button type="button" data-act="delete-item">永久删除这件物品</button></div>';
}
const orderedHistory=i=>(i.events||[]).slice().sort((a,b)=>String(b.date).localeCompare(String(a.date)));
function detail() {
  const i = S.item;
  if (!i) return;
  document.title = i.name + " · 物续笺 Foliorill";
  document.querySelector("#workspace-location-text").textContent = "物品档案";
  main.innerHTML=detailMarkup(i,S.passes);
  if (!historyBrowse || historyBrowse.id!==i.id || historyBrowse.account!==S.viewer)
    historyBrowse={id:i.id,account:S.viewer,state:recordSearchState()};
  historyControls=mountRecordSearch(main.querySelector("#events [data-record-search]"),{
    records:orderedHistory(i),state:historyBrowse.state,renderRows:eventRows,onLayout:queueRecordNavigation,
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
const opts = (a, v) =>
  a
    .map(
      (x) =>
        '<option value="' +
        esc(x) +
        '"' +
        (x === v ? " selected" : "") +
        ">" +
        esc(x) +
        "</option>",
    )
    .join("");
const dialogFrame = (heading, subject, body, action, style = "btn-primary", editor = "") =>
  '<form id="modal-form" autocomplete="off"'+(editor?' data-editor="'+esc(editor)+'"':'')+'><div class="dhead"><div><span class="eyebrow">' +
  esc(subject) +
  '</span><h2 id="dialog-title">' +
  esc(heading) +
  "</h2></div>" +
  ib("close", "", "关闭", "x") +
  '</div><div class="dbody">' +
  body +
  '<div class="alert alert-error" id="form-error" role="alert" hidden></div></div><div class="dfoot"><button type="button" class="btn" data-act="close">取消</button><button class="btn ' +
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
    ? '<strong>保存结果尚未确认。关闭后请先到'+esc(uncertain)+'查看。</strong><div class="row-actions"><button type="button" class="btn" data-act="keep">返回核对</button><button type="button" class="btn btn-quiet" data-act="discard">关闭表单</button></div>'
    : '<strong>'+(leaving?'有内容尚未保存，要离开当前页面吗？':'放弃未保存的修改？')+'</strong><div class="row-actions"><button type="button" class="btn" data-act="keep">继续填写</button><button type="button" class="btn btn-danger" data-act="discard">'+(leaving?'放弃并离开':'放弃修改')+'</button></div>';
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
  dialog.classList.remove("receipt-reader-dialog");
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
  openModal(
    '<div class="dhead"><div><span class="eyebrow">原始凭证</span><h2 id="dialog-title">' +
      esc(f.name) +
      "</h2></div>" +
      ib("close", "", "关闭", "x") +
      '</div><div class="dbody receipt-image reader-host"></div><div class="dfoot"><button type="button" class="btn" data-act="close">关闭</button><a class="btn btn-primary" href="' +
      path(i.id) +
      "/attachments/" +
      encodeURIComponent(id) +
      '" download>' +
      icon("down") +
      "下载原件</a></div>",
    null,
  );
  dialog.classList.add("receipt-reader-dialog");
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
    reader.show(receiptPreviewURL,f.name);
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
const recordLabels = {
  name: "物品名称",
  category: "分类",
  brand: "品牌",
  model: "型号",
  purchased_on: "购买日期",
  return_until: "退货截止日",
  warranty_until: "保修截止日",
  merchant: "商家",
  serial: "序列号",
  price: "购买价格",
  currency: "币种",
  notes: "备注",
};
const fieldText = (value) => String(value ?? "").trim();
function recordEditor(original, {
  labels = recordLabels,
  endpoint = path(original.id),
  project = item => item,
  missing = "这份档案已移除。",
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
        "<h3>另一处已修改这份档案</h3><p>其他字段会自动合并。请为下列字段选择要保留的值，再点“保存修改”。</p>" +
        Array.from(
          next,
          ([key, v]) =>
            '<div class="conflict-field"><h4>' +
            esc(labels[key]) +
            "</h4><dl><dt>已保存的值</dt><dd>" +
            esc(v.latest || "（空白）") +
            "</dd><dt>你填写的值</dt><dd>" +
            esc(v.mine || "（空白）") +
            "</dd></dl>" +
            label(
              labels[key] + "：保留哪个值？",
              '<select data-resolve="' +
                key +
                '"><option value="">请选择</option><option value="current" ' +
                (v.choice === "current" ? "selected" : "") +
                '>保留已保存的值</option><option value="mine" ' +
                (v.choice === "mine" ? "selected" : "") +
                ">保留我填写的值</option></select>",
            ) +
            "</div>",
        ).join("");
      panel.querySelector('[data-resolve="' + unresolved[0] + '"]').focus();
      throw Error("尚未提交。你的填写内容已保留，请核对有变化的字段。");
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
            "这份档案刚刚再次更新。你的填写内容已保留，请再点“保存修改”核对。",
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
      throw Error("这次操作已超过核对期限，请关闭表单并刷新"+destination+"查看。");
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
          scrollArea.setAttribute("aria-label","已填写内容");
        }
        form.querySelector("[type=submit]").textContent="确认保存结果";
        throw Error("暂未收到保存结果。请点“确认保存结果”，继续这一次"+noun+"。");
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
  const entry=manualEntry(!edit && S.creationIdempotency,{action:"创建档案",noun:"建档",destination:"物品库"});
  const content=itemEditorFields(i,{
    defaults:categories,known:S.items.map(item=>item.category),label,fi,opts,esc,
  });
  openModal(
    dialogFrame(
      edit ? "编辑物品" : "添加物品",
      edit ? "物品档案" : "物品档案 · 仅名称必填",
      content,
      edit ? "保存修改" : "创建档案",
      "btn-primary","item",
    ),
    async (form) => {
      const prepare=()=>readItemEditor(form);
      const item=edit ? await merge(form,prepare()) : await entry.save(form,prepare,async(body,headers)=>{
        const {item}=await api("/api/items",{method:"POST",body,headers});
        if(!item?.id)throw Error("暂未收到完整保存结果。");
        return item;
      });
      upsert(item);
      if (edit) {
        detail();
        notify("物品资料已更新");
      } else {
        S.ready = true;
        location.hash = itemUrl(item.id);
        notify("物品档案已创建");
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
  const entry = manualEntry(S.eventIdempotency,{action:"保存记录",noun:"保存记录",destination:"这份物品档案"});
  const merge = event ? recordEditor(i,{
    labels: {title:"记录名称",kind:"类型",date:"日期",notes:"详细说明"},
    endpoint: path(i.id)+"/events/"+encodeURIComponent(event.id),
    project: item => item?.events?.find(record => record.id === event.id),
    missing: "这条记录已移除，无法提交更正。你的填写内容仍保留在此处。",
    retryMessage: "暂未收到保存结果。再次点“保存修改”时，将核对已保存内容。",
  }) : null;
  const kind = event?.kind || "保养";
  const kinds = eventKinds.includes(kind) ? eventKinds : [...eventKinds,kind];
  const content =
    label(
      '记录名称 <span aria-hidden="true">*</span>',
      fi("title",event?.title || "",'required maxlength="160" autofocus placeholder="例如：完成第一次滤芯更换"'),
    ) +
    '<div class="field-grid">' +
    label("类型",'<select name="kind">'+opts(kinds,kind)+"</select>") +
    label('日期 <span aria-hidden="true">*</span>',fi("date",event?.date || localDay(),'type="date" required')) +
    "</div>" +
    label("详细说明（选填）",'<textarea name="notes" maxlength="4000" rows="4" placeholder="服务商、处理结果或后续安排">'+esc(event?.notes || "")+"</textarea>");
  openModal(
    dialogFrame(event ? "编辑使用记录" : "添加使用记录",i.name,content,event ? "保存修改" : "保存记录","btn-primary","event"),
    async (f) => {
      const prepare = () => {
        const b=Object.fromEntries(new FormData(f));
        if(!b.title.trim())throw Error("请填写记录名称。");
        return b;
      };
      const item = event ? await merge(f,prepare()) : await entry.save(f,prepare,async(body,headers)=>{
        const {item}=await api(path(i.id)+"/events",{method:"POST",body,headers});
        if(!item?.id)throw Error("暂未收到完整保存结果。");
        return item;
      });
      upsert(item);
      detail();
      notify(event ? "记录已更新" : "记录已保存");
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
    dialogFrame("添加凭证或文件", item.name, intakeContent(), "保存文件"),
    async () => {
      const count = await intake.save();
      if (count === false) return false;
      notify(count === 1 ? "文件已保存" : count + " 份文件已保存");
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
      if (!active()) throw Error("已离开这份档案。");
      upsert(result.item);
      detail();
      return attachmentN(result.item);
    },
  });
}
function shareChoices(i,selected=new Set()){
  const options=Object.keys(fields).filter(key=>i[key]);
  return options.length?options.map(key=>
    '<label class="choice share-choice"><input name="fields" value="'+key+'" type="checkbox"'+(selected.has(key)?' checked':'')+'>'+
    '<span><strong>'+esc(fields[key])+'</strong><small>'+esc(key.endsWith('_on')||key.endsWith('_until')?fmtDate(i[key]):i[key])+'</small></span></label>').join(""):
    '<p class="hint">这件物品暂时只有名称可供分享。</p>';
}
function shareForm() {
  let i = S.item;
  const entry=manualEntry(S.passIdempotency,{action:"生成交接卡",noun:"生成交接卡",destination:"这份物品档案的交接卡"});
  const content =
    '<p class="help">物品名称始终显示，其他资料由你选择。接收人可以把卡片存入自己的物续笺。</p>'+
    '<div class="share-visible-name"><span>始终显示的名称</span><strong data-share-name>'+esc(i.name)+'</strong></div>'+
    '<p id="share-review" class="share-review" role="status" tabindex="-1" hidden></p>'+
    '<div class="choices" data-share-choices>'+shareChoices(i)+'</div>' +
    label(
      "链接有效期",
      '<select name="days"><option value="7">7 天</option><option value="1">1 天</option><option value="30">30 天</option><option value="90">90 天</option></select>',
    ) +
    '<p class="hint">价格、序列号、商家、私人备注和文件保持私有。撤销链接不会收回接收人已保存的副本。</p>';
  openModal(
    dialogFrame("制作交接卡", i.name, content, "生成交接卡","btn-primary","share"),
    async (f) => {
      const prepare=()=>{const fd=new FormData(f);return {fields:fd.getAll("fields"),expires_days:Number(fd.get("days"))};};
      let pass,replayed=false;
      try{
        pass=await entry.save(f,prepare,async(body,headers)=>{
          const value=await api(path(i.id)+"/passes",{method:"POST",body,headers:{...headers,"If-Match":'"'+i.updated_at+'"'}});
          if(!value?.pass?.id || !shareURL(value.pass.url))throw Error("暂未收到完整交接卡链接。");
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
        review.textContent="档案已更新。请重新核对下方将公开的名称和资料，再生成交接卡。"+
          (removed.length?"已移除不再存在的资料："+removed.map(key=>fields[key]).join("、")+"。":"");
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
      else notify("交接卡已生成");
    },
  );
}
function displayLink(u) {
  openModal(
    '<div class="dhead"><div><span class="eyebrow">交接卡</span><h2 id="dialog-title">链接已生成</h2></div>' +
      ib("close", "", "关闭", "x") +
      '</div><div class="dbody"><p>将链接发给接收人即可查看。可随时撤销链接；接收人此前保存的副本会保留。</p>' +
      label(
        "交接链接",
        '<input readonly autofocus id="share-value" value="' + esc(u) + '">',
      ) +
      '<span id="copy-result" role="status" aria-live="polite" class="hint"></span></div><div class="dfoot"><a class="btn" href="' +
      esc(u) +
      '" target="_blank" rel="noopener noreferrer">查看交接卡</a>' +
      btn("copy-shown", "复制链接", "copy", "btn-primary") +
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
    if (feedback) feedback.textContent = "链接已复制。";
    else notify("链接已复制");
  } catch {
    if (dialog.open && dialog.querySelector("#share-value")) {
      const i = dialog.querySelector("#share-value");
      i.focus();
      i.select();
      const result = dialog.querySelector("#copy-result");
      if (result) result.textContent = "链接已选中，请使用系统复制操作。";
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
      const parts = new Intl.DateTimeFormat("zh-CN",{timeZone:zone,timeZoneName:"longGeneric"}).formatToParts();
      return parts.find((part) => part.type === "timeZoneName")?.value || zone;
    } catch { return zone; }
  }
  const minutes=Math.abs(offset || 0);
  return "固定 UTC" + (offset < 0 ? "−" : "+") + String(Math.floor(minutes/60)).padStart(2,"0") + ":" + String(minutes%60).padStart(2,"0");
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
    '<div class="cal-sub-title"><h3>订阅日历</h3><span class="cal-state' +
    (active && available ? " is-on" : "") +
    '">' +
    (active ? (available ? "已开启" : "已暂停") : "未开启") +
    "</span></div>";
  if (available) {
    html +=
      "<p>将专属链接添加到日历应用后，物品的退货和保修日期会随之更新。刷新时间由日历应用决定。</p>";
    html +=
      '<p class="cal-note">' +
      icon("lock") +
      "<span>持有链接的人可读取所有未到期的物品名称和截止日，不含价格、备注或凭证。</span></p>";
    if (active) {
      if (Number.isInteger(data.tz_offset)) {
        html += '<p class="cal-zone">订阅时区：<strong>' + esc(calendarZoneLabel(data.tz_name, data.tz_offset)) + '</strong></p>';
        const here = deviceCalendarSettings();
        if (here.tz_name && here.tz_name !== data.tz_name)
          html += btn("calendar-zone", "使用本设备时区", "calendar", "btn-quiet");
      }
      html += "<small>上次生成：" + esc(when) + "。链接仅在生成时显示。</small>";
    }
  } else
    html +=
      "<p>本站尚未开放外部日历订阅。你可以下载日历文件，导入自己的日历应用。</p>";
  if (available || active)
    html +=
      '<div class="row-actions">' +
      (available
        ? btn(
            active ? "calendar-rotate" : "calendar-create",
            active ? "更换链接" : "生成订阅链接",
            "link",
          )
        : "") +
      (active ? btn("calendar-revoke", "撤销订阅", "x", "btn-quiet") : "") +
      "</div>";
  return html;
}
function calendarSummary() {
  const count = S.items.reduce(
    (n, i) => n + (i.archived_at ? 0 : limits(i).filter((x) => x.d >= 0).length),
    0,
  );
  return count
    ? "包含今天起的 " + count + " 个截止日。文件不会自动更新，修改日期后请重新下载。"
    : "目前没有待到期的日期。保存日历文件，或先回到物品档案填写截止日。";
}
async function showCalendar() {
  openModal(
    '<div class="dhead"><div><span class="eyebrow">退货与保修</span><h2 id="dialog-title" tabindex="-1" autofocus>到期日历</h2></div>' +
      ib("close", "", "关闭", "x") +
      '</div><div class="dbody calendar-sections"><section class="calendar-option"><h3>下载当前日历</h3>' +
      '<p data-calendar-summary>' + calendarSummary() + '</p>' +
      '<div class="row-actions">' +
      btn("calendar-download", "下载 .ics 文件", "down") +
      '</div><p id="calendar-download-feedback" class="hint" role="status" hidden></p></section><section class="calendar-option" id="cal-status" aria-label="订阅日历" aria-busy="true"><p role="status">正在读取订阅状态…</p></section></div>',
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
        btn("calendar", "重新读取订阅状态", "history") +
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
    say("已请求下载日历文件。");
  } catch (error) {
    if (!S.stale) say(safeError(error));
  } finally {
    button.disabled = false;
    button.removeAttribute("aria-busy");
  }
}
function showCalendarLink(u) {
  openModal(
    '<div class="dhead"><div><span class="eyebrow">日历订阅</span><h2 id="dialog-title">保存订阅链接</h2></div>' +
      ib("close", "", "关闭", "x") +
      '</div><div class="dbody"><p>在日历应用中选择“通过网址订阅”，粘贴下方地址。关闭这个窗口后，不再显示这条链接。</p>' +
      label(
        "订阅链接",
        '<input readonly autofocus id="share-value" data-calendar-secret value="' +
          esc(u) +
          '">',
      ) +
      '<span id="copy-result" role="status" class="hint"></span></div><div class="dfoot">' +
      btn("close", "完成", "check") +
      btn("copy-shown", "复制链接", "copy", "btn-primary") +
      "</div>",
    null,
  );
  dialog.querySelector("#share-value").select();
}
function calendarChange(kind) {
  const device = deviceCalendarSettings();
  const text = {
    create: [
      "开启日历订阅？",
      "生成一条可读取物品名称和未到期日期的专属链接，用于日历应用。",
      "生成订阅链接",
    ],
    zone: [
      "使用本设备时区？",
      "按" + calendarZoneLabel(device.tz_name, device.tz_offset) + "判断截止日，原订阅链接保持不变。",
      "更新时区",
    ],
    rotate: [
      "更换订阅链接？",
      "旧链接将立即失效。请在日历应用中改用新链接，才能继续接收更新。",
      "更换链接",
    ],
    revoke: [
      "撤销日历订阅？",
      "链接将立即失效，日历应用不再收到更新。已经下载或缓存的日期不会从设备上自动清除。",
      "撤销订阅",
    ],
  }[kind];
  openModal(
    dialogFrame(
      text[0],
      "日历订阅",
      "<p>" + esc(text[1]) + "</p>",
      text[2],
      kind === "revoke" ? "btn-danger" : "btn-primary",
    ),
    async () => {
      if (kind === "revoke") {
        await api(calPath, { method: "DELETE" });
        notify("日历订阅已撤销");
      } else if (kind === "zone") {
        await api(calPath, {method:"PATCH",body:device});
        notify("订阅时区已更新，原链接继续有效。");
      } else {
        const data = await api(calPath, {
          method: "POST",
          body: device,
        });
        const u = calendarLink(data.url);
        if (u) {
          setTimeout(() => showCalendarLink(u), 0);
          return;
        }
        notify("链接已生成，但无法显示该地址。可在日历中更换链接。");
      }
      setTimeout(showCalendar, 0);
    },
  );
}
function confirmAction(title, description, action, fn, editor="") {
  openModal(
    dialogFrame(
      title,
      "确认操作",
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
      archived ? "归档这件物品？" : "恢复这件物品？",
      i.name,
      "<p>" +
        (archived
          ? "物品将移出在用清单，停止出现在到期提醒。已保存凭证、使用记录和交接卡都保留，可以随时恢复。"
          : "此物品将重新出现在在用清单中；尚未到期的日期会重新出现在提醒中。") +
        "</p>",
      archived ? "归档物品" : "恢复为在用",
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
        notify(archived ? "物品已归档" : "物品已恢复为在用");
      } catch (error) {
        if (error.status !== 409 || S.stale) throw error;
        const j = await api(path(i.id));
        upsert(j.item);
        detail();
        if (dialog.open) dialog.close();
        notify("档案已更新，请核对后再操作。", true);
      }
    },
  );
}
function destructive(act, id) {
  const i = S.item;
  if (!i) return;
  if (act === "delete-item")
    return confirmAction(
      "永久删除这件物品？",
      "将删除「" +
        i.name +
        "」及其 " +
        (i.events || []).length +
        " 条使用记录、" +
        attachmentN(i) +
        " 份原件，交接链接也将失效。删除后无法恢复；只是不再使用可以选择归档。",
      "永久删除",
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
          notify("档案已更新，确认最新内容后再删除。", true);
          return;
        }
        listRevision++;
        S.items = S.items.filter((x) => x.id !== i.id);
        S.item = null;
        location.hash = "items";
        notify("物品已删除");
      },
    );
  if (act === "revoke")
    return confirmAction(
      "撤销这张交接卡？",
      "链接将立即失效。接收人此前保存的副本会保留。",
      "撤销交接卡",
      async () => {
        await api(path(i.id) + "/passes/" + encodeURIComponent(id), {
          method: "DELETE",
        });
        listRevision++;recordChangedLocally(i.id);
        S.passes = S.passes.filter((p) => p.id !== id);
        detail();
        notify("交接卡已撤销");
      },
    );
  const file = act === "delete-file",
    key = file ? "attachments" : "events",
    record = (i[key] || []).find((x) => x.id === id);
  if (!record) return;
  let revision=i.updated_at;
  confirmAction(
    file ? "删除这份文件？" : "删除这条记录？",
    "「" + (file ? record.name : record.title) + "」"+
      (file?"":"（"+[fmtDate(record.date),record.kind||"记录"].join(" · ")+"）")+"将从这份物品档案移除。",
    file ? "删除文件" : "删除记录",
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
        if(!current){notify("这条记录已移除。",true);return;}
        revision=latest.updated_at;
        let review=form.querySelector('[data-delete-review]');
        if(!review){review=document.createElement('section');review.className='delete-review';review.dataset.deleteReview='';review.tabIndex=-1;
          form.querySelector('#form-error').before(review);}
        // A fresh explicit decision, not an automatic retry of a destructive action.
        review.innerHTML='<h3>档案已更新，请核对后再删除</h3><dl><dt>当前记录</dt><dd>'+esc(current.title)+'</dd><dt>日期</dt><dd>'+esc(fmtDate(current.date))+'</dd><dt>类型</dt><dd>'+esc(current.kind||'记录')+'</dd>'+
          (current.notes?'<dt>当前说明</dt><dd>'+esc(current.notes)+'</dd>':'')+'</dl>';
        form.querySelector('.dbody > p').textContent='将从档案中移除下方当前记录。';
        form.querySelector('[type=submit]').textContent='确认删除更新后的记录';
        review.focus({preventScroll:true});review.scrollIntoView({block:'nearest'});
        return false;
      }
      const newItem = j.item || (await api(path(i.id))).item;
      upsert(newItem);
      detail();
      notify(file ? "文件已删除" : "记录已删除");
    },file?"":"delete-record",
  );
  if (act==="delete-event") dialogOpener={act,id,item:i.id};
}
document.addEventListener("click", (e) => {
  const el = e.target.closest("[data-act],[data-filter]");
  if (!el) return;
  const a = el.dataset.act || el.dataset.filter;
  if (el.dataset.filter || ["all", "soon", "files"].includes(a)) {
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
document.addEventListener("input", (e) => {
  const form = e.target.closest("#modal-form");
  if (form && !receiptIntake) setDirty(comparableForm(form) !== cleanForm);
  if (e.target.id === "q") {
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
      const rect=next.getBoundingClientRect();
      const top=Math.max(0,document.querySelector(".top")?.getBoundingClientRect().bottom||0,
        main.querySelector(".record-nav")?.getBoundingClientRect().bottom||0);
      if(rect.top<top+4 || rect.bottom>innerHeight-4)
        next.scrollIntoView({block:"center",behavior:"instant"});
    };
    restore();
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
async function start() {
  try {
    const j = await api("/api/auth/me");
    S.viewer = j.user?.id;
    if (!S.viewer) throw Error("请重新登录。");
    if(await ensureList())await route();
  } catch (e) {
    if (S.stale) return;
    main.innerHTML =
      '<section class="empty"><h2>暂时无法加载物品库</h2><p>' +
      esc(safeError(e)) +
      '</p><div class="row-actions">' +
      btn("retry", "重新加载", "arrow") +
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
    stopOldAccount("当前登录已结束或已更换，请重新打开此页面。");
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
      metric.setAttribute("aria-label", "30 天内到期，" + near);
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
      tiles.innerHTML = dateTile("退货截止", S.item.return_until) + dateTile("保修截止", S.item.warranty_until);
    const summary = dialog.querySelector("[data-calendar-summary]");
    if (summary && dialog.open) summary.textContent = calendarSummary();
  }
  const now = new Date(), midnight = new Date(now);
  midnight.setHours(24, 0, 0, 0);
  dayTimer = setTimeout(refreshLocalDate, Math.max(1, Math.min(midnight - now, 3600000)));
}
document.addEventListener("visibilitychange", refreshLocalDate);
window.addEventListener("focus", refreshLocalDate);
window.addEventListener("pagehide", () => clearTimeout(dayTimer));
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
    document.title = "我的物品 · 物续笺 Foliorill";
  }
});
addEventListener("pageshow", (e) => {
  if (e.persisted) location.reload();
});
start();
