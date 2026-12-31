// A service sheet is assembled in this tab; its contents are chosen by the owner.
import { play, enter, cancelWithin, reduced } from "./motion-runtime.js";
import { mountReceiptReader } from "./receipt-reader.js";
import { mountRecordSearch, recordSearchState } from "./event-search.js";
const html = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (ch) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        ch
      ],
  );
const purposes = {
  repair: "维修",
  return: "退货",
  exchange: "换货",
  other: "其他售后",
};
const fields = {
  brand: "品牌",
  model: "型号",
  category: "分类",
  purchased_on: "购买日期",
  warranty_until: "保修截止日",
  return_until: "退货截止日",
  merchant: "商家",
  serial: "序列号",
  price: "购买价格",
};
const included = (value) => value != null && String(value).trim() !== "";
const date = (value) => String(value || "").slice(0, 10);
const today = () => {
  const when = new Date();
  return [
    when.getFullYear(),
    String(when.getMonth() + 1).padStart(2, "0"),
    String(when.getDate()).padStart(2, "0"),
  ].join("-");
};
const labelFor = (item, key) => {
  if (!included(item[key])) return "";
  if (["purchased_on", "warranty_until", "return_until"].includes(key))
    return date(item[key]);
  if (key === "price") {
    return String(item.price) + " " + (item.currency || "CNY");
  }
  return String(item[key]);
};
const bytes = (n) =>
  n >= 1048576
    ? (n / 1048576).toFixed(1) + " MB"
    : Math.ceil((n || 0) / 1024) + " KB";
const idHash = (id) => "#item/" + encodeURIComponent(id);
const safeFile = (value) =>
  String(value)
    .replace(/[\\/:*?"<>|\u0000-\u001f\u007f]/g, "-")
    .slice(0, 72)
    .trim() || "物品";
const initial = (item) => ({
  purpose: "repair",
  description: "",
  request: "",
  fields: new Set(
    ["brand", "model", "purchased_on", "warranty_until"].filter((k) =>
      included(item[k]),
    ),
  ),
  event_ids: new Set(),
  attachment_ids: new Set(),
});
const checked = (set, k) => (set.has(k) ? " checked" : "");
const keyIcons = {
  copy: "M8 7h12v14H8z M4 16V3h12",
  print: "M7 8V3h10v5 M6 17H3V9h18v8h-3 M7 14h10v7H7z M17 11h1",
  download: "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
  back: "m13 5-7 7 7 7",
  arrow: "M4 12h15m-6-6 6 6-6 6",
  clip: "M8 13l6-6a3 3 0 0 1 4 4l-8 8a5 5 0 0 1-7-7l8-8M7 15l7-7",
  check: "m4 12 5 5 11-11",
  paper: "M5 3h9l5 5v13H5z M14 3v6h5 M8 12h8 M8 16h6",
  eye: "M2 12s3.7-6 10-6 10 6 10 6-3.7 6-10 6S2 12 2 12z M14.5 12a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0",
};
const icon = (n) =>
  '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="' +
  keyIcons[n] +
  '"/></svg>';
function choice(type, key, title, meta, state) {
  return (
    '<label class="case-choice"><input type="checkbox" name="' +
    type +
    '" value="' +
    html(key) +
    '"' +
    checked(state[type], key) +
    "><span><b>" +
    html(title) +
    "</b>" +
    (meta ? "<small>" + html(meta) + "</small>" : "") +
    "</span></label>"
  );
}
const prose = (value) => value.replace(/\r\n?/g, "\n").normalize("NFC").trim();
const notes = (s) =>
  [
    prose(s.description) && ["情况说明", prose(s.description)],
    prose(s.request) && ["希望的处理方式", prose(s.request)],
  ].filter(Boolean);
function selection(item, state) {
  const keys = Object.keys(fields).filter(
    (k) => state.fields.has(k) && included(item[k]),
  );
  const facts = keys.map((k) => [fields[k], labelFor(item, k)]);
  const events = (item.events || [])
    .filter((e) => state.event_ids.has(e.id))
    .slice()
    .sort((a, b) => String(a.date).localeCompare(String(b.date)));
  const files = (item.attachments || []).filter((f) =>
    state.attachment_ids.has(f.id),
  );
  return { keys, facts, events, files };
}
function asText(item, state) {
  const { facts, events, files } = selection(item, state);
  return (
    [
      "售后资料单 · " + purposes[state.purpose],
      item.name,
      "整理日期：" + today(),
      ...notes(state).map(([k, v]) => "\n" + k + "\n" + v),
      ...(facts.length
        ? ["\n物品资料", ...facts.map(([k, v]) => k + "：" + v)]
        : []),
      ...(events.length
        ? [
            "\n相关记录",
            ...events.map((e) => [date(e.date), e.kind, e.title].join(" · ")),
          ]
        : []),
      ...(files.length ? ["\n随附原件", ...files.map((f) => f.name)] : []),
    ].join("\n") + "\n"
  );
}
function sheet(item, state) {
  const { keys, facts, events, files } = selection(item, state);
  return (
    '<div class="case-paper-cap"><span class="case-logotype"><img src="/assets/mark.svg" alt="" width="21" height="21">物续笺</span><span lang="en">SERVICE SHEET</span></div>' +
    '<div class="case-document-title"><span>售后资料单</span><strong data-sheet-key="purpose">' +
    html(purposes[state.purpose]) +
    '</strong></div><h2 class="case-doc-item">' +
    html(item.name) +
    "</h2>" +
    notes(state)
      .map(
        ([k, v], n) =>
          '<div class="case-doc-section" data-sheet-key="note:' + n + '"><h3>' +
          k +
          "</h3><p>" +
          html(v) +
          "</p></div>",
      )
      .join("") +
    (facts.length
      ? '<div class="case-doc-section"><h3 data-sheet-key="heading:facts">物品资料</h3><dl class="case-facts">' +
        facts
          .map(
            ([k, v], n) => '<div data-sheet-key="fields:'+ html(keys[n]) +'"><dt>' + k + "</dt><dd>" + html(v) + "</dd></div>",
          )
          .join("") +
        "</dl></div>"
      : "") +
    (events.length
      ? '<div class="case-doc-section"><h3 data-sheet-key="heading:events">相关记录 <span>' +
        events.length +
        "</span></h3><ol>" +
        events
          .map(
            (e) =>
              '<li data-sheet-key="event_ids:' + html(e.id) + '"><small>' +
              html([date(e.date), e.kind].filter(Boolean).join(" · ")) +
              "</small><span>" +
              html(e.title) +
              "</span></li>",
          )
          .join("") +
        "</ol></div>"
      : "") +
    (files.length
      ? '<div class="case-doc-section"><h3 data-sheet-key="heading:files">随附原件 <span>' +
        files.length +
        "</span></h3><ul>" +
        files
          .map(
            (f) =>
              '<li class="case-doc-file" data-sheet-key="attachment_ids:' + html(f.id) + '">' +
              icon("clip") +
              "<span>" +
              html(f.name) +
              "</span></li>",
          )
          .join("") +
        "</ul></div>"
      : "") +
    '<div class="case-paper-foot" data-sheet-key="footer"><span lang="en">Foliorill</span><span>整理日期：' +
    today() +
    "</span></div>"
  );
}
function unavailableSelections(item,state) {
  return {
    fields:[...state.fields].filter(key=>!included(item[key])).length,
    events:[...state.event_ids].filter(id=>!(item.events||[]).some(record=>record.id===id)).length,
    files:[...state.attachment_ids].filter(id=>!(item.attachments||[]).some(file=>file.id===id)).length,
  };
}
function removalText({fields,events,files}) {
  return [fields&&fields+" 项已选物品资料",events&&events+" 条已选记录",files&&files+" 份已选原件"].filter(Boolean).join("、");
}
function revisionChangeLines(before,after,state) {
  const lines=[];
  if(before.name!==after.name)lines.push("物品名称："+before.name+" → "+after.name);
  for(const key of state.fields){
    const old=labelFor(before,key),next=labelFor(after,key);
    if(old!==next)lines.push(fields[key]+"："+(old||"未填写")+" → "+(next||"已移除"));
  }
  for(const id of state.event_ids){
    const old=(before.events||[]).find(record=>record.id===id),next=(after.events||[]).find(record=>record.id===id);
    if(!old)continue;
    const describe=record=>record.title+"（"+[date(record.date),record.kind].filter(Boolean).join(" · ")+"）";
    if(!next)lines.push("已移除记录："+describe(old));
    else if(describe(old)!==describe(next)){
      const parts=[old.title===next.title?old.title:old.title+" → "+next.title];
      if(old.date!==next.date)parts.push("日期 "+date(old.date)+" → "+date(next.date));
      if(old.kind!==next.kind)parts.push("类型 "+old.kind+" → "+next.kind);
      lines.push("记录："+parts.join("；"));
    }
  }
  for(const id of state.attachment_ids){
    const old=(before.attachments||[]).find(file=>file.id===id),next=(after.attachments||[]).find(file=>file.id===id);
    if(!old)continue;
    const same=(before.attachments||[]).filter(file=>file.name===old.name);
    const label=old.name+(same.length>1?"（同名 "+(same.findIndex(file=>file.id===id)+1)+"/"+same.length+"）":"");
    if(!next)lines.push("已移除原件："+label);
    else if(next.name!==old.name||next.size!==old.size||next.mime!==old.mime)lines.push("原件："+label+" → "+next.name);
  }
  return lines;
}
function caseControlKey(node,root) {
  if (!node || !root.contains(node)) return null;
  if (node.closest(".record-search-controls")) return node.matches("input")?"record-query":node.matches("select")?"record-kind":null;
  if (node.id) return "id:"+node.id;
  if (node.dataset.case) return "case:"+node.dataset.case;
  if (node.dataset.viewTo) return "view:"+node.dataset.viewTo;
  if (node.dataset.file) return "file:"+node.dataset.file;
  if (node.name) return "named:"+node.name+":"+node.value;
  if(node.matches(".case-section-title"))return "section:"+[...root.querySelectorAll(".case-section-title")].indexOf(node);
  return null;
}
function caseControl(root,key) {
  if(!key)return null;
  return [...root.querySelectorAll("[id],input,select,textarea,button,.case-section-title")].find(node=>caseControlKey(node,root)===key)||null;
}
function captureCasePosition(root) {
  const active=document.activeElement;
  const visible=node=>{
    if(!node||!root.contains(node)||!node.getClientRects().length)return false;
    const r=node.getBoundingClientRect();return r.bottom>0&&r.top<innerHeight;
  };
  const anchor=visible(active)?active:scrollY>0?[...root.querySelectorAll(".case-section-title,#case-paper,#case-description,#case-request,.case-small-nav")].find(visible):null;
  const key=caseControlKey(active,root);
  const range=key&&typeof active.selectionStart==="number"?[active.selectionStart,active.selectionEnd,active.selectionDirection]:null;
  return {y:scrollY,anchor,anchorKey:caseControlKey(anchor,root),top:anchor?.getBoundingClientRect().top,
    focusKey:key,range,paperScroll:root.querySelector("#case-paper")?.scrollTop||0,
    outputReview:!!active?.closest(".case-revision-output")};
}
function preserveCaseAnchor(root,mark,replaced=false) {
  const anchor=replaced?caseControl(root,mark.anchorKey):mark.anchor;
  if(anchor?.isConnected&&anchor.getClientRects().length&&Number.isFinite(mark.top)) {
    const delta=anchor.getBoundingClientRect().top-mark.top;
    if(Math.abs(delta)>1)window.scrollBy({top:delta,behavior:"instant"});
  }else if(replaced)window.scrollTo({top:mark.y,behavior:"instant"});
  if(!replaced)return;
  const paper=root.querySelector("#case-paper");
  if(paper)paper.scrollTop=mark.paperScroll;
  if(!mark.focusKey)return;
  let target=caseControl(root,mark.focusKey);
  if(!target?.getClientRects().length||target.disabled)
    target=mark.outputReview?paper:root.querySelector(".case-revision-title");
  if(!target?.getClientRects().length)return;
  target.focus({preventScroll:true});
  if(mark.range&&caseControlKey(target,root)===mark.focusKey&&typeof target.setSelectionRange==="function")
    try{target.setSelectionRange(...mark.range);}catch{}
  const rect=target.getBoundingClientRect(),nav=root.querySelector(".case-small-nav");
  const top=Math.max(0,nav?.getClientRects().length?nav.getBoundingClientRect().bottom:0);
  if(rect.top<top+4||rect.bottom>innerHeight-4)target.scrollIntoView({block:"center",behavior:"instant"});
}

// Keep only a single in-memory draft; switching account or reloading clears it.
let draft = null;
export function forgetServiceDraft() {
  draft = null;
}
export function mountServiceSheet({
  main,
  item,
  api,
  account,
  notify,
  refresh,
  stillCurrent,
}) {
  if (!draft || draft.id !== item.id || draft.account !== account)
    draft = { id: item.id, account, state: initial(item), browse: recordSearchState() };
  const state = draft.state;
  const reconcile = () => {
    for (const [set, vals] of [
      ["fields", Object.keys(fields).filter((k) => included(item[k]))],
      ["event_ids", (item.events || []).map((x) => x.id)],
      ["attachment_ids", (item.attachments || []).map((x) => x.id)],
    ]) {
      const available = new Set(vals);
      for (const v of state[set]) if (!available.has(v)) state[set].delete(v);
    }
  };
  reconcile();
  const numberTitle = (n, title) =>
    '<h2 class="case-section-title"><span aria-hidden="true">' +
    n +
    "</span>" +
    title +
    "</h2>";
  let view = "edit",
    busy = false,
    reviewRequired = false,
    staged = null,
    missing = false,
    unavailable = false,
    appliedNotice = "",
    appliedChanges = [],
    retrying = false,
    disposed = false,
    live = null,
    oldSignal = null,
    previewURL = null,
    previewReader = null,
    previewFile = null,
    previewSequence = 0;
  const abandonPreview = () => {
    previewReader?.destroy();
    previewReader=null;
    if (previewURL) {
      URL.revokeObjectURL(previewURL);
      previewURL = null;
    }
  };
  const alive=()=>!disposed&&stillCurrent();
  const latestRevision=()=>staged?.updated_at||item.updated_at;
  const changedSinceReviewed=()=>missing||staged!==null;
  const fileAvailable=id=>!missing&&(!staged||(staged.attachments||[]).some(file=>file.id===id));
  const updateNotice=()=>{
    if(!alive()||!live?.root?.isConnected)return;
    const mark=captureCasePosition(live.root);
    live.renderRevision();
    live.closeUnavailablePreview();
    preserveCaseAnchor(live.root,mark);
  };
  // Only announce once when entering a pending state and neither the
  // full notice nor a persistent navigation marker is in the viewport.
  function announceRevision(text){
    if(!live?.root)return;
    const visible=[...live.root.querySelectorAll(".case-revision-title,.case-small-nav [data-revision-attention],.case-revision-jump")].some(node=>{
      if(!node.getClientRects().length)return false;
      const rect=node.getBoundingClientRect();
      return rect.top>=0&&rect.bottom<=innerHeight&&rect.width>0;
    });
    if(!visible)notify(text);
  }
  function stageFresh(fresh) {
    if(!alive()||missing||!fresh||fresh.id!==item.id||typeof fresh.updated_at!=="string")return false;
    if(fresh.updated_at<latestRevision())return false;
    const same=fresh.updated_at===latestRevision(),wasUnavailable=unavailable,firstUpdate=!staged&&!same;
    unavailable=false;
    if(!same){staged=fresh;appliedNotice="";appliedChanges=[];}
    if(!same||wasUnavailable)updateNotice();
    if(firstUpdate)announceRevision("档案有更新，核对后再输出。");
    return !same;
  }
  function markMissing(){
    if(!alive())return;
    const firstMissing=!missing;
    missing=true;staged=null;unavailable=false;appliedNotice="";appliedChanges=[];
    updateNotice();
    if(firstMissing)announceRevision("档案已移除，填写的资料仍保留。");
  }
  function markUnavailable(){
    if(!alive()||missing)return;
    const firstUnavailable=!unavailable&&!staged;
    unavailable=true;updateNotice();
    if(firstUnavailable)announceRevision("暂未同步档案，当前填写仍保留。");
  }
  async function retryRevision(){
    if(!alive()||retrying||missing)return;
    retrying=true;updateNotice();
    try{
      const fresh=(await api("/api/items/"+encodeURIComponent(item.id),{cache:"no-store",readOnly:true})).item;
      if(alive())stageFresh(fresh);
    }catch(error){
      if(alive()){if(error.status===404)markMissing();else markUnavailable();}
    }finally{retrying=false;if(alive())updateNotice();}
  }
  function applyFresh(fresh,{conflict=false}={}) {
    if(!alive()||missing||!fresh||fresh.id!==item.id||fresh.updated_at<latestRevision())return false;
    const mark=live?.root?captureCasePosition(live.root):null;
    const removed=removalText(unavailableSelections(fresh,state));
    appliedChanges=revisionChangeLines(item,fresh,state);
    item=fresh;staged=null;unavailable=false;
    refresh(fresh);
    reconcile();
    appliedNotice=removed?"已保留你的填写及仍可用的选择；"+removed+"已从资料单移除。":
      "已保留你的填写及所选资料。请核对最新内容。";
    reviewRequired=conflict;
    draw();
    if(mark&&live?.root)preserveCaseAnchor(live.root,mark,true);
    return true;
  }
  const draw = () => {
    cancelWithin(main);
    oldSignal?.abort();
    abandonPreview();
    previewFile=null;
    oldSignal = new AbortController();
    const { signal } = oldSignal;
    const fs = Object.entries(fields).filter(([k]) => included(item[k]));
    const events = (item.events || [])
      .slice()
      .sort((a, b) => String(b.date).localeCompare(String(a.date)));
    const files = item.attachments || [];
    const fieldsBody = fs.length
      ? '<div class="case-field-options">' +
        fs
          .map(([k, name]) =>
            choice("fields", k, name, labelFor(item, k), state),
          )
          .join("") +
        "</div>"
      : '<p class="case-note">物品名称已列入资料单。需要品牌或保修日期时，可先在物品档案中补充。</p>';
    const fileNames = new Map();
    for (const file of files) {
      if (!fileNames.has(file.name)) fileNames.set(file.name, []);
      fileNames.get(file.name).push(file.id);
    }
    const checkNames = (f) => {
      const ids = fileNames.get(f.name), order = ids.indexOf(f.id) + 1;
      return ids.length === 1
        ? { tag: "", downloadName: f.name }
        : { tag: "同名 " + order + "/" + ids.length, downloadName: order + "-" + f.name };
    };
    const fileChoice = (f) => {
      const { tag: duplicate } = checkNames(f);
      const meta = [duplicate, bytes(f.size)].filter(Boolean).join(" · ");
      const action = f.mime === "application/pdf" ? "下载核对" : "查看";
      const label = [action + "凭证：" + f.name, duplicate].filter(Boolean).join("，");
      return '<div class="case-file-choice">' +
        choice("attachment_ids", f.id, f.name, meta, state) +
        '<button type="button" class="case-peek" data-file="' + html(f.id) +
        '" aria-label="' + html(label) + '">' + icon(f.mime === "application/pdf" ? "download" : "eye") +
        "<span>" + action + "</span></button></div>";
    };
    main.innerHTML =
      '<div class="case-work" data-view="' +
      view +
      '"><a class="back" href="' +
      idHash(item.id) +
      '">' +
      icon("back") +
      "返回物品档案</a>" +
      '<header class="case-heading"><div><span class="eyebrow">FOLIORILL / AFTERCARE</span><h1>制作售后资料单</h1><p>把这次售后用到的资料整理好，交给商家或维修点。</p></div><span class="case-item-tag">' +
      icon("paper") +
      "<span>" +
      html(item.name) +
      "</span></span></header>" +
      '<section id="case-update" class="case-revision" hidden aria-label="档案更新"><div class="case-revision-copy"><div role="status" aria-live="polite" aria-atomic="true"><strong class="case-revision-title" tabindex="-1"></strong><p></p></div><details class="case-revision-diff" hidden><summary></summary><ul></ul></details></div><button type="button" class="btn btn-primary" data-case="review-update" hidden>核对更新</button><button type="button" class="btn" data-case="retry-update" hidden>重新读取</button><a class="btn" href="#items" hidden>返回物品库</a></section>' +
      '<nav class="case-small-nav" aria-label="资料单视图"><button type="button" data-view-to="edit">填写资料</button><button type="button" data-view-to="proof">核对资料单</button></nav>' +
      '<div class="case-spread"><div class="case-editor" id="case-editor">' +
      '<section class="case-section">' +
      numberTitle("01", "本次售后") +
      '<fieldset class="case-purpose"><legend>办理事项</legend><div>' +
      Object.entries(purposes)
        .map(
          ([key, title]) =>
            '<label><input type="radio" name="purpose" value="' +
            key +
            '"' +
            (state.purpose === key ? " checked" : "") +
            "><span>" +
            title +
            "</span></label>",
        )
        .join("") +
      "</div></fieldset>" +
      '<label class="case-text-label" for="case-description">问题描述 <span>选填</span></label><textarea id="case-description" class="case-write" rows="3" maxlength="2000" placeholder="例：右耳机充电后仍无法开机。">' +
      html(state.description) +
      "</textarea>" +
      '<label class="case-text-label" for="case-request">希望如何处理 <span>选填</span></label><textarea id="case-request" class="case-write" rows="2" maxlength="1000" placeholder="例：请检查充电触点，确认是否可以更换。">' +
      html(state.request) +
      "</textarea></section>" +
      '<section class="case-section">' +
      numberTitle("02", "随单资料") +
      '<p class="case-note">物品名称会随单附上。勾选还需要提供的资料。</p>' +
      fieldsBody +
      "</section>" +
      '<section class="case-section">' +
      numberTitle("03", "凭证与记录") +
      '<h3 class="case-sub">原始凭证 <span>' +
      files.length +
      "</span></h3>" +
      (files.length
        ? '<div class="case-files">' +
          files.map(fileChoice).join("") +
          '</div><p class="case-note">' +
          (files.some(f => f.mime === "application/pdf") ? 'PDF 可先下载打开核对。' : '') +
          '只有勾选的原文件会放入资料包。</p><p class="case-file-message" role="status" aria-live="polite" aria-atomic="true"></p>'
        : '<p class="case-note">这件物品还没有上传凭证。</p>') +
      '<h3 class="case-sub">相关记录 <span>' +
      events.length +
      "</span></h3>" +
      (events.length
        ? '<div data-record-search></div><p class="case-note">列出日期、类型和标题；记录备注留在物品库。</p>'
        : '<p class="case-note">这件物品还没有使用记录。</p>') +
      '<button type="button" class="btn btn-primary case-mobile-next" data-view-to="proof">核对资料单 ' +
      icon("arrow") +
      "</button></section></div>" +
      '<section class="case-preview" id="case-proof" aria-label="资料单预览"><div class="case-preview-title"><span class="case-preview-live"><i></i>实时预览</span><button type="button" class="case-revision-jump" data-case="show-revision" aria-controls="case-update" hidden></button><small id="case-count"></small></div>' +
      '<div class="case-print-hold"><h1>资料单尚未核对</h1><p>返回物续笺，重新读取并核对最新档案后再打印。</p></div>' +
      '<article class="case-paper" id="case-paper" tabindex="0" aria-label="将要交给商家的资料"></article>' +
      '<div class="case-output"><p class="case-output-note">资料包包含可打印的资料单、文字说明和勾选的原文件。</p><div class="case-revision-output" hidden><p></p><button type="button" class="btn" data-case="review-update">核对更新</button><a class="btn" href="#items" hidden>返回物品库</a></div><div class="case-tools"><button type="button" data-case="download" class="btn btn-primary">' +
      icon("download") +
      '下载售后资料包</button><button type="button" data-case="copy" class="btn">' +
      icon("copy") +
      '复制说明</button><button type="button" data-case="print" class="btn">' +
      icon("print") +
      '打印资料单</button></div><p class="case-message" role="status" id="case-message" hidden></p></div></section></div>' +
      '<dialog class="case-lightbox" id="case-lightbox" aria-labelledby="case-lightbox-title"><header><h2 id="case-lightbox-title"></h2><button type="button" class="btn" data-case="close-image">关闭</button></header><div class="case-image-frame reader-host"></div></dialog></div>';
    const work = main.querySelector(".case-work"),
      paper = work.querySelector("#case-paper");
    const recordPicker=mountRecordSearch(work.querySelector(".case-editor [data-record-search]"),{
      records:events,state:draft.browse,selected:()=>state.event_ids,
      renderRows:records=>'<div class="case-records">'+records.map(ev=>
        choice("event_ids",ev.id,ev.title,[date(ev.date),ev.kind].filter(Boolean).join(" · "),state)
      ).join("")+'</div>',
      locked:()=>!stillCurrent() || signal.aborted || busy,
    });
    let renderedChanges=null;
    function renderRevision(){
      const box=work.querySelector(".case-revision"),output=work.querySelector(".case-revision-output");
      const mode=missing?"missing":staged?"review":unavailable?"unavailable":appliedNotice?"applied":"current";
      const blocked=changedSinceReviewed();
      box.hidden=mode==="current";
      box.dataset.mode=mode;
      work.dataset.revisionMode=mode;
      const proofNav=work.querySelector('.case-small-nav [data-view-to="proof"]');
      const marker=work.querySelector(".case-revision-jump"),previewLive=work.querySelector(".case-preview-live");
      const needsAttention=mode==="review"||mode==="missing"||mode==="unavailable";
      const navLabel=mode==="missing"?"档案已移除":mode==="unavailable"?"待同步档案":"资料待核对";
      proofNav.textContent=needsAttention?navLabel:"核对资料单";
      proofNav.toggleAttribute("data-revision-attention",needsAttention);
      if(needsAttention)proofNav.setAttribute("aria-controls","case-update case-proof");
      else proofNav.removeAttribute("aria-controls");
      marker.hidden=!needsAttention;previewLive.hidden=needsAttention;
      marker.textContent=needsAttention?navLabel+" ↑":"";
      marker.setAttribute("aria-label",needsAttention?navLabel+"，查看档案更新":"查看档案更新");
      const title=missing?"档案已移除":staged?"档案有更新":unavailable?"暂未同步档案":appliedNotice?"档案已更新":"";
      const removed=staged?removalText(unavailableSelections(staged,state)):"";
      const text=missing?"本次填写仍保留。此档案已移除，无法生成售后资料。":
        staged?"本次填写和原选择仍保留。核对更新后再输出。"+(removed?removed+"已不可用。":""):
        unavailable?"保留上次读取的资料。可重新读取，生成资料时会再次核对。":appliedNotice;
      box.querySelector(".case-revision-title").textContent=title;
      box.querySelector("p").textContent=text;
      const diff=box.querySelector(".case-revision-diff"),changes=staged?revisionChangeLines(item,staged,state):appliedChanges;
      const signature=JSON.stringify(changes);
      if(signature!==renderedChanges){
        renderedChanges=signature;
        diff.open=changes.length<=3;
        diff.hidden=!changes.length;
        diff.querySelector("summary").textContent="查看 "+changes.length+" 项变化";
        diff.querySelector("ul").replaceChildren(...changes.map(line=>{
          const entry=document.createElement("li");entry.textContent=line;return entry;
        }));
      }
      const review=box.querySelector('[data-case="review-update"]'),retry=box.querySelector('[data-case="retry-update"]');
      review.hidden=!staged;review.disabled=busy;
      retry.hidden=mode!=="unavailable";retry.disabled=retrying||busy;
      retry.textContent=retrying?"正在读取…":"重新读取";
      box.querySelector("a").hidden=!missing;
      output.hidden=!blocked;
      output.querySelector("p").textContent=missing?"档案已移除，无法生成资料包。":"资料单等待核对更新。";
      const outputReview=output.querySelector("button");
      outputReview.hidden=!staged;outputReview.disabled=busy;
      output.querySelector("a").hidden=!missing;
      for(const control of work.querySelectorAll(".case-tools button"))control.disabled=busy||blocked;
    }
    live={root:work,renderRevision,closeUnavailablePreview(){
      const light=work.querySelector("#case-lightbox");
      if(light.open&&previewFile&&!fileAvailable(previewFile)){
        ++previewSequence;light.close();abandonPreview();previewFile=null;
      }
    }};
    const pendingHighlights=new Set();
    const rows=()=>[...paper.querySelectorAll("[data-sheet-key]")];
    const visiblePaper=()=>paper.getClientRects().length>0;
    const emphasis=(n,delay=0)=>play(n,[
      {opacity:.12,transform:"translateX(-4px)",clipPath:"inset(0 85% 0 0 round 3px)",backgroundColor:"#dcebd2",boxShadow:"inset 3px 0 #719763"},
      {opacity:1,transform:"translateX(0)",clipPath:"inset(0 0 0 0 round 3px)",backgroundColor:"transparent",boxShadow:"inset 0 0 #71976300"}
    ],{duration:360,delay,easing:"spring",spring:{visualDuration:.29,bounce:0}});
    function paint(animate = false, changedKey = "") {
      work.querySelector(".case-copy-manual")?.remove();
      // Measure only the current real rows; no old private values or clones
      // stay in the DOM. The new selected set is committed before any animation.
      const active=animate&&!reduced()&&visiblePaper(), old=active
        ? new Map(rows().map(n=>[n.dataset.sheetKey,n.getBoundingClientRect()])) : null;
      cancelWithin(paper);
      paper.innerHTML = sheet(item, state);
      recordPicker.updateSelection();
      const count=work.querySelector("#case-count");
      count.textContent=state.fields.size + 1 + " 项资料 · " + state.event_ids.size +
        " 条记录 · " + state.attachment_ids.size + " 份文件";
      if(animate&&!reduced()&&visiblePaper())play(count,[
        {color:"#23533f",backgroundColor:"#dcebd2"},
        {color:"#41584a",backgroundColor:"transparent"}
      ],{duration:300});
      if(animate && !visiblePaper() && changedKey)pendingHighlights.add(changedKey);
      if(!active)return;
      const bounds=paper.getBoundingClientRect();
      for(const n of rows()){
        const r=n.getBoundingClientRect(),prev=old.get(n.dataset.sheetKey);
        if(r.bottom<bounds.top||r.top>bounds.bottom+60)continue;
        if(!prev) {
          emphasis(n,80);
        } else if(n.dataset.sheetKey===changedKey) {
          emphasis(n);
        } else {
          const dy=prev.top-r.top;
          // The paper's final rows never travel across a neighboring row.
          // A short settling movement acknowledges the layout change.
          if(Math.abs(dy)>1)play(n,[
            {transform:"translateY("+Math.max(-2,Math.min(2,dy))+"px)"},
            {transform:"translateY(0)"}
          ],{duration:230,easing:"spring",spring:{visualDuration:.21,bounce:0}});
        }
      }
    }
    function message(text, bad = false) {
      const n = work.querySelector("#case-message");
      n.hidden = !text;
      n.textContent = text;
      n.classList.toggle("is-error", bad);
    }
    function switchTo(v, scroll) {
      view = v;
      work.dataset.view = v;
      work
        .querySelectorAll(".case-small-nav button")
        .forEach((b) =>
          b.setAttribute("aria-pressed", String(b.dataset.viewTo === v)),
        );
      if (scroll && matchMedia("(max-width: 799px)").matches) {
        if(v==="proof"&&visiblePaper()&&!reduced()){
          enter(paper,{distance:8,duration:320,scale:.99,spring:{visualDuration:.29,bounce:.03}});
          for(const n of rows())if(pendingHighlights.has(n.dataset.sheetKey))emphasis(n,120);
        }
        pendingHighlights.clear();
        work
          .querySelector(".case-small-nav")
          .scrollIntoView({ block: "start" });
        const target = work.querySelector(
          '.case-small-nav [data-view-to="' + v + '"]',
        );
        target?.focus({ preventScroll: true });
      }
    }
    function showRevision(){
      const title=work.querySelector(".case-revision-title");
      if(!title?.getClientRects().length)return;
      title.focus({preventScroll:true});
      work.querySelector(".case-revision").scrollIntoView({block:"start",behavior:"instant"});
    }
    paint();
    switchTo(view, false);
    renderRevision();
    work.addEventListener(
      "input",
      (e) => {
        const t = e.target;
        if (t.id !== "case-description" && t.id !== "case-request") return;
        state[t.id === "case-description" ? "description" : "request"] =
          t.value;
        paint();
        message("");
      },
      { signal },
    );
    work.addEventListener(
      "change",
      (e) => {
        const t = e.target;
        if (t.name === "purpose" && Object.hasOwn(purposes, t.value))
          state.purpose = t.value;
        else if (["fields", "event_ids", "attachment_ids"].includes(t.name))
          t.checked
            ? state[t.name].add(t.value)
            : state[t.name].delete(t.value);
        else return;
        paint(true,t.name==="purpose"?"purpose":t.name+":"+t.value);
        if(staged)updateNotice();
        message("");
      },
      { signal },
    );
    const light = work.querySelector("#case-lightbox");
    light.addEventListener(
      "close",
      () => {
        ++previewSequence;
        abandonPreview();
        previewFile=null;
        light.querySelector(".case-image-frame").replaceChildren();
      },
      { signal },
    );
    work.addEventListener(
      "click",
      async (e) => {
        const b = e.target.closest("button");
        if (!b || !alive()) return;
        if (b.dataset.case==="review-update") {
          if(staged&&!busy)applyFresh(staged);
          return;
        }
        if(b.dataset.case==="retry-update"){void retryRevision();return;}
        if(b.dataset.case==="show-revision"){showRevision();return;}
        if (b.dataset.viewTo) {
          if(b.dataset.revisionAttention!==undefined){
            switchTo(b.dataset.viewTo,false);showRevision();return;
          }
          switchTo(b.dataset.viewTo, true);
          return;
        }
        if (b.dataset.case === "close-image") {
          light.close();
          return;
        }
        if (b.dataset.file) {
          const file = files.find((f) => f.id === b.dataset.file);
          if (!file) return;
          if(!fileAvailable(file.id)){
            const note=work.querySelector(".case-file-message");
            if(note)note.textContent="这份原件已移除，请核对档案更新。";
            return;
          }
          if (file.mime === "application/pdf") {
            if (b.getAttribute("aria-busy") === "true") return;
            const messageNode = work.querySelector(".case-file-message");
            const { downloadName: filename } = checkNames(file);
            b.setAttribute("aria-busy", "true");
            messageNode.textContent = "正在读取 " + filename + "…";
            try {
              const blob = await api("/api/items/" + encodeURIComponent(item.id) +
                "/attachments/" + encodeURIComponent(file.id),
                { download: "pdf", headers: { Accept: "application/pdf" } });
              if (!stillCurrent() || signal.aborted) return;
              if(!fileAvailable(file.id)){messageNode.textContent="这份原件已移除，请核对档案更新。";return;}
              const url = URL.createObjectURL(blob), link = document.createElement("a");
              link.href = url;
              link.download = filename;
              document.body.append(link);
              link.click();
              link.remove();
              setTimeout(() => URL.revokeObjectURL(url), 60000);
              messageNode.textContent = "已发起下载：" + filename + "。";
            } catch (err) {
              if (stillCurrent() && !signal.aborted)
                messageNode.textContent = err.message || "暂时无法下载此原件，请重试。";
            } finally {
              b.removeAttribute("aria-busy");
            }
            return;
          }
          const seq = ++previewSequence;
          light.querySelector("h2").textContent = file.name;
          const frame = light.querySelector(".case-image-frame");
          abandonPreview();
          previewFile=file.id;
          light.showModal();
          const reader=mountReceiptReader(frame);
          previewReader=reader;
          try {
            const blob = await api(
              "/api/items/" +
                encodeURIComponent(item.id) +
                "/attachments/" +
                encodeURIComponent(file.id),
              { download: "image", headers: { Accept: file.mime } },
            );
            if (
              !light.open ||
              !stillCurrent() ||
              signal.aborted ||
              !fileAvailable(file.id) ||
              seq !== previewSequence
            )
              return;
            previewURL = URL.createObjectURL(blob);
            reader.show(previewURL,file.name);
          } catch (err) {
            if (light.open && seq === previewSequence)
              reader.fail(err.message || "暂时无法打开凭证。");
          }
          return;
        }
        const act = b.dataset.case;
        if (!["download", "print", "copy"].includes(act) || busy) return;
        if(changedSinceReviewed()){message("请先核对档案更新。",true);return;}
        work.querySelector(".case-copy-manual")?.remove();
        cancelWithin(paper);
        const projection = selection(item, state);
        const params = {
          purpose: state.purpose,
          tz_offset: -new Date().getTimezoneOffset(),
          description: prose(state.description),
          request: prose(state.request),
          fields: projection.keys,
          event_ids: projection.events.map((e) => e.id),
          attachment_ids: projection.files.map((f) => f.id),
          expected_updated_at: item.updated_at,
        };
        const currentText = asText(item, state);
        message("");
        busy = true;
        b.setAttribute("aria-busy", "true");
        const controls = work.querySelectorAll(
          ".case-editor input,.case-editor textarea,.case-editor select,.case-editor button,.case-output button",
        );
        const lockedControls = [...controls].filter(n=>!n.disabled);
        lockedControls.forEach((n) => (n.disabled = true));
        renderRevision();
        if (act === "download") message("正在整理资料包…");
        try {
          if (act === "download") {
            const file = await api(
              "/api/items/" + encodeURIComponent(item.id) + "/service-kit.zip",
              {
                method: "POST",
                body: params,
                download: "zip",
                headers: { Accept: "application/zip" },
              },
            );
            if (!stillCurrent() || signal.aborted) return;
            if(changedSinceReviewed()){message("档案已有更新，请核对后重新生成。",true);return;}
            if(unavailable){unavailable=false;updateNotice();}
            const a = document.createElement("a"),
              url = URL.createObjectURL(file);
            a.href = url;
            a.download = safeFile(item.name) + "-售后资料包.zip";
            document.body.append(a);
            a.click();
            a.remove();
            setTimeout(() => URL.revokeObjectURL(url), 60000);
            message("资料包已生成，可以发送给商家。");
            notify("售后资料包已生成");
          } else {
            const latest = (
              await api("/api/items/" + encodeURIComponent(item.id))
            ).item;
            if (!stillCurrent() || signal.aborted) return;
            if(changedSinceReviewed()){message("档案已有更新，请核对后继续。",true);return;}
            if (latest.updated_at !== item.updated_at)
              throw Object.assign(new Error("物品资料已更新。"), {
                status: 409,
              });
            if(unavailable){unavailable=false;updateNotice();}
            if (act === "print") window.print();
            if (act === "copy") {
              try {
                await navigator.clipboard.writeText(currentText);
                message("说明已复制，可以粘贴到售后对话。");
              } catch {
                if (!stillCurrent() || signal.aborted) return;
                const area = document.createElement("textarea");
                area.value = currentText;
                area.readOnly = true;
                area.className = "case-copy-manual";
                area.setAttribute("aria-label", "可复制的售后说明");
                work.querySelector(".case-copy-manual")?.remove();
                work.querySelector(".case-output").append(area);
                area.focus();
                area.select();
                message("文字已选中，可以手动复制。");
              }
            }
          }
        } catch (err) {
          if (!stillCurrent() || signal.aborted) return;
          if (err.status === 409) {
            try {
              const fresh = (
                await api("/api/items/" + encodeURIComponent(item.id))
              ).item;
              if (!stillCurrent() || signal.aborted) return;
              if(staged){stageFresh(fresh);message("档案已有更新，请核对后继续。",true);}
              else applyFresh(fresh,{conflict:true});
            } catch (error) {
              if(error.status===404)markMissing();
              else {markUnavailable();message("暂时无法刷新档案，请重试。", true);}
            }
          } else if(err.status===404){markMissing();message("档案已移除。",true);}
          else message(err.message || "没有生成资料包，请再试一次。", true);
        } finally {
          busy = false;
          lockedControls.forEach((n) => (n.disabled = false));
          b.removeAttribute("aria-busy");
          if(alive()&&live?.root?.isConnected)live.renderRevision();
        }
      },
      { signal },
    );
    if (reviewRequired) {
      message(
        "这件物品刚刚有更新，已保留你的填写。请核对最新资料后再继续。",
        true,
      );
      reviewRequired = false;
    }
  };
  draw();
  const dispose=()=>{
    disposed=true;
    cancelWithin(main);
    oldSignal?.abort();
    abandonPreview();
    live=null;staged=null;previewFile=null;appliedChanges=[];
  };
  dispose.refresh=stageFresh;
  dispose.missing=markMissing;
  dispose.unavailable=markUnavailable;
  dispose.revision=latestRevision;
  return dispose;
}
