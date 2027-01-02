// A service sheet is assembled in this tab; its contents are chosen by the owner.
import { play, enter, cancelWithin, reduced } from "./motion-runtime.js";
import { mountReceiptReader } from "./receipt-reader.js";
import {selectedRelationships, linkedFiles, normalizedLinks} from "./relationship-view.js";
import { mountRecordSearch, recordSearchState, recordKindLabel } from "./event-search.js";
import { t, locale, region, formatCivilDate, formatAmount, onLocaleChange, guardLocaleChange } from "./locale.js";
const html = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (ch) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        ch
      ],
  );
// These are stable protocol values; only the visible labels are localized.
const purposes = ["repair","return","exchange","other"];
const fields = ["brand","model","category","purchased_on","warranty_until","return_until","merchant","serial","price"];
const purposeLabel=(key,language=locale())=>t("service.purpose."+key,{},language);
const fieldLabel=(key,language=locale())=>t("service.field."+key,{},language);
const outputLanguage=state=>state.outputLanguage==="auto"||!state.outputLanguage?locale():state.outputLanguage;
const h=(key,args={},language=locale())=>html(t(key,args,language));
const quantity=(key,count)=>t(key+(count===1?".one":""),{count});
const included = (value) => value != null && String(value).trim() !== "";
const date = (value) => String(value || "").slice(0, 10);
const dateFields = new Set(["purchased_on", "warranty_until", "return_until"]);
const sheetDate = (value) => /^\d{4}-\d{2}-\d{2}$/.test(value)
  ? '<time class="case-civil-date" datetime="'+html(value)+'">'+html(value)+'</time>'
  : html(value);
const sheetDateLine = (value, language) =>
  h("service.document.date", {date:"{date}"}, language).replace("{date}", () => sheetDate(value));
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
  if (dateFields.has(key))
    return date(item[key]);
  if (key === "price") {
    return String(item.price) + " " + (item.currency || "CNY");
  }
  return String(item[key]);
};
// Regional formatting is presentation-only. The packet contract intentionally uses
// unambiguous ISO civil dates and exact decimal currency codes in both languages.
const editorDate=value=>region()==="zh-CN"?date(value):formatCivilDate(date(value),date(value));
const editorLabelFor=(item,key)=>{
  if(!included(item[key]))return "";
  if(dateFields.has(key))return editorDate(item[key]);
  if(key==="price"&&region()!=="zh-CN")return formatAmount(item.price,item.currency||"CNY",{currencyDisplay:"code"});
  return labelFor(item,key);
};
const bytes = (n) =>
  n >= 1048576
    ? (n / 1048576).toFixed(1) + " MB"
    : Math.ceil((n || 0) / 1024) + " KB";
const idHash = (id) => "#item/" + encodeURIComponent(id);
const safeFile = (value,language=locale()) =>
  String(value)
    .replace(/[\\/:*?"<>|\u0000-\u001f\u007f]/g, "-")
    .slice(0, 72)
    .trim() || t("case.itemFallback",{},language);
const initial = (item) => ({
  purpose: "repair",
  outputLanguage:"auto",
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
const notes = (s,language=outputLanguage(s)) =>
  [
    prose(s.description) && [t("service.document.description",{},language), prose(s.description)],
    prose(s.request) && [t("service.document.request",{},language), prose(s.request)],
  ].filter(Boolean);
function selection(item, state, language=outputLanguage(state)) {
  const keys = fields.filter(
    (k) => state.fields.has(k) && included(item[k]),
  );
  const facts = keys.map((k) => [fieldLabel(k,language), labelFor(item, k)]);
  const events = (item.events || [])
    .filter((e) => state.event_ids.has(e.id))
    .slice()
    .sort((a, b) => String(a.date).localeCompare(String(b.date)));
  const files = (item.attachments || []).filter((f) =>
    state.attachment_ids.has(f.id),
  );
  const relations=state.relationships?selectedRelationships(events,files):null;
  // Numbers identify files inside this packet only, in the same order as its ZIP members.
  const numbered=files.length>1||Boolean(relations?.has);
  const references=new Map(files.map((file,index)=>[file.id,numbered?
    t("documents.report.file_ref",{number:String(index+1).padStart(2,"0"),name:file.name},language):file.name]));
  return {keys,facts,events,files,relations,references,numbered};
}
function asText(item, state) {
  const language=outputLanguage(state);
  const { facts, events, files, relations, references } = selection(item, state,language);
  const reference=file=>references.get(file.id);
  return (
    [
      t("service.document.titlePurpose",{purpose:purposeLabel(state.purpose,language)},language),
      item.name,
      t("service.document.date",{date:today()},language),
      ...notes(state,language).map(([k, v]) => "\n" + k + "\n" + v),
      ...(facts.length
        ? ["\n"+t("service.document.facts",{},language), ...facts.map(([label,value]) => t("service.document.fact",{label,value},language))]
        : []),
      ...(events.length
        ? [
            "\n"+t("service.document.records",{},language),
            ...events.flatMap(e => {
              const row=[date(e.date),recordKindLabel(e.kind,language),e.title].join(" · ");
              const linked=relations?.byEvent.get(e.id)||[];
              return linked.length?[row,"  "+t("documents.report.linked",{},language),...linked.map(file=>"    "+reference(file))]:[row];
            }),
          ]
        : []),
      ...(files.length ? ["\n"+t("service.document.files",{},language), ...files.map(reference)] : []),
    ].join("\n") + "\n"
  );
}
function sheet(item, state) {
  const language=outputLanguage(state);
  const { keys, facts, events, files, relations, references, numbered } = selection(item, state,language);
  const reference=file=>references.get(file.id);
  return (
    '<div class="case-paper-cap"><span class="case-logotype"><img src="/assets/mark.svg" alt="" width="21" height="21">'+h("service.document.brand",{},language)+'</span><span lang="en">SERVICE PACKET</span></div>' +
    '<div class="case-document-title"><span>'+h("service.document.title",{},language)+'</span><strong data-sheet-key="purpose">' +
    html(purposeLabel(state.purpose,language)) +
    '</strong></div><h2 class="case-doc-item">' +
    html(item.name) +
    "</h2>" +
    notes(state,language)
      .map(
        ([k, v], n) =>
          '<div class="case-doc-section" data-sheet-key="note:' + n + '"><h3>' +
          html(k) +
          "</h3><p>" +
          html(v) +
          "</p></div>",
      )
      .join("") +
    (facts.length
      ? '<div class="case-doc-section"><h3 data-sheet-key="heading:facts">'+h("service.document.facts",{},language)+'</h3><dl class="case-facts">' +
        facts
          .map(
            ([k, v], n) => '<div data-sheet-key="fields:'+ html(keys[n]) +'"><dt>' + html(k) + "</dt><dd>" + (dateFields.has(keys[n]) ? sheetDate(v) : html(v)) + "</dd></div>",
          )
          .join("") +
        "</dl></div>"
      : "") +
    (events.length
      ? '<div class="case-doc-section"><h3 data-sheet-key="heading:events">'+h("service.document.records",{},language)+' <span>' +
        events.length +
        "</span></h3><ol>" +
        events
          .map(
            (e) =>
              '<li data-sheet-key="event_ids:' + html(e.id) + '"><small>' +
              [sheetDate(date(e.date)), html(recordKindLabel(e.kind,language))].filter(Boolean).join(" · ") +
              "</small><span>" +
              html(e.title) +
              "</span>"+(relations?.byEvent.get(e.id)?.length?
                '<div class="case-doc-linked"><strong>'+h("documents.report.linked",{},language)+'</strong>'+
                relations.byEvent.get(e.id).map(file=>'<span>'+html(reference(file))+'</span>').join("")+'</div>':"")+"</li>",
          )
          .join("") +
        "</ol></div>"
      : "") +
    (files.length
      ? '<div class="case-doc-section"><h3 data-sheet-key="heading:files">'+h("service.document.files",{},language)+' <span>' +
        files.length +
        "</span></h3><ul>" +
        files
          .map(
            (f) =>
              '<li class="case-doc-file'+(numbered?' case-doc-referenced':'')+'" data-sheet-key="attachment_ids:' + html(f.id) + '">' +
              icon("clip") +
              "<span>" +
              html(reference(f)) +
              "</span></li>",
          )
          .join("") +
        "</ul></div>"
      : "") +
    '<div class="case-paper-foot" data-sheet-key="footer"><span lang="en">Foliorill</span><span>' +
    sheetDateLine(today(), language) +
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
  const values=[fields&&quantity("case.removed.fields",fields),events&&quantity("case.removed.events",events),
    files&&quantity("case.removed.files",files)].filter(Boolean);
  return values.join(locale()==="en"?", ":"、");
}
function revisionChanges(before,after,state) {
  const changes=[];
  if(before.name!==after.name)changes.push({key:"case.change.name",args:{before:before.name,after:after.name}});
  for(const key of state.fields){
    const old=labelFor(before,key),next=labelFor(after,key);
    if(old!==next)changes.push({field:key,before:old,after:next});
  }
  for(const id of state.event_ids){
    const old=(before.events||[]).find(record=>record.id===id),next=(after.events||[]).find(record=>record.id===id);
    if(!old)continue;
    if(!next)changes.push({removedRecord:{title:old.title,date:date(old.date),kind:old.kind}});
    else {
      if(old.title!==next.title||old.date!==next.date||old.kind!==next.kind){
        changes.push({record:{before:old.title,after:next.title,
          date:old.date!==next.date?{before:date(old.date),after:date(next.date)}:null,
          kind:old.kind!==next.kind?{before:old.kind,after:next.kind}:null}});
      }
      if(state.relationships){
        const selected=record=>Array.isArray(record.attachment_ids)?record.attachment_ids.filter(id=>state.attachment_ids.has(id)):[];
        if(normalizedLinks(selected(old))!==normalizedLinks(selected(next)))
          changes.push({key:"relationships.caseChanged",args:{title:next.title}});
      }
    }
  }
  for(const id of state.attachment_ids){
    const old=(before.attachments||[]).find(file=>file.id===id),next=(after.attachments||[]).find(file=>file.id===id);
    if(!old)continue;
    const same=(before.attachments||[]).filter(file=>file.name===old.name);
    const details={before:old.name,number:same.findIndex(file=>file.id===id)+1,total:same.length};
    if(!next)changes.push({fileRemoved:details});
    else if(next.name!==old.name||next.size!==old.size||next.mime!==old.mime)changes.push({file:{...details,after:next.name}});
  }
  return changes;
}
function changeText(change){
  if(change.key)return t(change.key,change.args);
  if(change.field)return t("case.change.field",{label:fieldLabel(change.field),
    before:change.before||t("case.change.empty"),after:change.after||t("case.change.removed")});
  if(change.removedRecord){const r=change.removedRecord;
    return t("case.change.recordRemoved",{record:t("case.change.recordDescription",{title:r.title,details:[r.date,recordKindLabel(r.kind)].filter(Boolean).join(" · ")})});
  }
  if(change.record){const r=change.record,parts=[r.before===r.after?r.before:r.before+" → "+r.after];
    if(r.date)parts.push(t("case.change.date",r.date));
    if(r.kind)parts.push(t("case.change.kind",{before:recordKindLabel(r.kind.before),after:recordKindLabel(r.kind.after)}));
    return t("case.change.record",{changes:parts.join(locale()==="en"?"; ":"；")});
  }
  const f=change.fileRemoved||change.file;
  const name=f.before+(f.total>1?(locale()==="en"?" (":"（")+t("case.duplicate",f)+(locale()==="en"?")":"）"):"");
  return change.fileRemoved?t("case.change.fileRemoved",{name}):t("case.change.file",{before:name,after:f.after});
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
    outputReview:!!active?.closest(".case-revision-output"),diffExpanded:root.querySelector(".case-revision-diff")?.open};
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
  relationships=false,
}) {
  if (!draft || draft.id !== item.id || draft.account !== account)
    draft = { id: item.id, account, state: initial(item), browse: recordSearchState() };
  const state = draft.state;
  state.relationships=relationships;
  const reconcile = () => {
    for (const [set, vals] of [
      ["fields", fields.filter((k) => included(item[k]))],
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
    html(title) +
    "</h2>";
  let view = "edit",
    busy = false,
    reviewRequired = false,
    staged = null,
    missing = false,
    unavailable = false,
    appliedNotice = null,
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
    if(!same){staged=fresh;appliedNotice=null;appliedChanges=[];}
    if(!same||wasUnavailable)updateNotice();
    if(firstUpdate)announceRevision(t("case.notify.update"));
    return !same;
  }
  function markMissing(){
    if(!alive())return;
    const firstMissing=!missing;
    missing=true;staged=null;unavailable=false;appliedNotice=null;appliedChanges=[];
    updateNotice();
    if(firstMissing)announceRevision(t("case.notify.missing"));
  }
  function markUnavailable(){
    if(!alive()||missing)return;
    const firstUnavailable=!unavailable&&!staged;
    unavailable=true;updateNotice();
    if(firstUnavailable)announceRevision(t("case.notify.unavailable"));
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
    const removed=unavailableSelections(fresh,state);
    appliedChanges=revisionChanges(item,fresh,state);
    item=fresh;staged=null;unavailable=false;
    refresh(fresh);
    reconcile();
    appliedNotice=removed;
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
    const fs = fields.filter(k => included(item[k])).map(k=>[k,fieldLabel(k)]);
    const events = (item.events || [])
      .slice()
      .sort((a, b) => String(b.date).localeCompare(String(a.date)));
    const files = item.attachments || [];
    const fieldsBody = fs.length
      ? '<div class="case-field-options">' +
        fs
          .map(([k, name]) =>
            choice("fields", k, name, editorLabelFor(item, k), state),
          )
          .join("") +
        "</div>"
      : '<p class="case-note">'+h("case.noFields")+'</p>';
    const fileNames = new Map();
    for (const file of files) {
      if (!fileNames.has(file.name)) fileNames.set(file.name, []);
      fileNames.get(file.name).push(file.id);
    }
    const checkNames = (f) => {
      const ids = fileNames.get(f.name), order = ids.indexOf(f.id) + 1;
      return ids.length === 1
        ? { tag: "", downloadName: f.name }
        : { tag: t("case.duplicate",{number:order,total:ids.length}), downloadName: order + "-" + f.name };
    };
    const fileChoice = (f) => {
      const { tag: duplicate } = checkNames(f);
      const meta = [duplicate, bytes(f.size)].filter(Boolean).join(" · ");
      const action = f.mime === "application/pdf" ? t("case.file.downloadCheck") : t("case.file.view");
      const label = [t("case.file.accessName",{action,name:f.name}), duplicate].filter(Boolean).join(locale()==="en"?", ":"，");
      return '<div class="case-file-choice">' +
        choice("attachment_ids", f.id, f.name, meta, state) +
        '<button type="button" class="case-peek" data-file="' + html(f.id) +
        '" aria-label="' + html(label) + '">' + icon(f.mime === "application/pdf" ? "download" : "eye") +
        "<span>" + html(action) + "</span></button></div>";
    };
    main.innerHTML =
      '<div class="case-work" data-view="' +
      view +
      '"><a class="back" href="' +
      idHash(item.id) +
      '">' +
      icon("back") +
      h("case.back") + "</a>" +
      '<header class="case-heading"><div><span class="eyebrow">FOLIORILL / AFTERCARE</span><h1>'+h("case.heading")+'</h1><p>'+h("case.intro")+'</p></div><span class="case-item-tag">' +
      icon("paper") +
      "<span>" +
      html(item.name) +
      "</span></span></header>" +
      '<section id="case-update" class="case-revision" hidden aria-label="'+h("case.revision.label")+'"><div class="case-revision-copy"><div role="status" aria-live="polite" aria-atomic="true"><strong class="case-revision-title" tabindex="-1"></strong><p></p></div><details class="case-revision-diff" hidden><summary></summary><ul></ul></details></div><button type="button" class="btn btn-primary" data-case="review-update" hidden>'+h("case.revision.review")+'</button><button type="button" class="btn" data-case="retry-update" hidden>'+h("case.revision.retry")+'</button><a class="btn" href="#items" hidden>'+h("case.backLibrary")+'</a></section>' +
      '<nav class="case-small-nav" aria-label="'+h("case.view.label")+'"><button type="button" data-view-to="edit">'+h("case.view.edit")+'</button><button type="button" data-view-to="proof">'+h("case.view.proof")+'</button></nav>' +
      '<div class="case-spread"><div class="case-editor" id="case-editor">' +
      '<section class="case-section">' +
      numberTitle("01", t("case.section.purpose")) +
      '<fieldset class="case-purpose"><legend>'+h("case.section.purposeLabel")+'</legend><div>' +
      purposes
        .map(
          (key) =>
            '<label><input type="radio" name="purpose" value="' +
            key +
            '"' +
            (state.purpose === key ? " checked" : "") +
            "><span>" +
            html(purposeLabel(key)) +
            "</span></label>",
        )
        .join("") +
      "</div></fieldset>" +
      '<label class="case-text-label" for="case-description">'+h("case.description")+' <span>'+h("case.optional")+'</span></label><textarea id="case-description" class="case-write" rows="3" maxlength="2000" placeholder="'+h("case.description.placeholder")+'">' +
      html(state.description) +
      "</textarea>" +
      '<label class="case-text-label" for="case-request">'+h("case.request")+' <span>'+h("case.optional")+'</span></label><textarea id="case-request" class="case-write" rows="2" maxlength="1000" placeholder="'+h("case.request.placeholder")+'">' +
      html(state.request) +
      "</textarea></section>" +
      '<section class="case-section">' +
      numberTitle("02", t("case.section.materials")) +
      '<p class="case-note">'+h("case.material.note")+'</p>' +
      fieldsBody +
      "</section>" +
      '<section class="case-section">' +
      numberTitle("03", t("case.section.documents")) +
      '<h3 class="case-sub">'+h("case.originals")+' <span>' +
      files.length +
      "</span></h3>" +
      (files.length
        ? '<div class="case-files">' +
          files.map(fileChoice).join("") +
          '</div><p class="case-note">' +
          (files.some(f => f.mime === "application/pdf") ? h("case.pdfHelp")+(locale()==="en"?" ":"") : '') +
          h("case.fileHelp")+'</p><p class="case-file-message" role="status" aria-live="polite" aria-atomic="true"></p>'
        : '<p class="case-note">'+h("case.noFiles")+'</p>') +
      '<h3 class="case-sub">'+h("service.document.records")+' <span>' +
      events.length +
      "</span></h3>" +
      (events.length
        ? '<div data-record-search></div><p class="case-note">'+h("case.recordHelp")+'</p>'
        : '<p class="case-note">'+h("case.noRecords")+'</p>') +
      '<button type="button" class="btn btn-primary case-mobile-next" data-view-to="proof">'+h("case.view.proof")+' ' +
      icon("arrow") +
      "</button></section></div>" +
      '<section class="case-preview" id="case-proof" aria-label="'+h("case.preview.label")+'"><div class="case-preview-title"><span class="case-preview-live"><i></i>'+h("case.preview.live")+'</span><button type="button" class="case-revision-jump" data-case="show-revision" aria-controls="case-update" hidden></button><small id="case-count"></small></div>' +
      '<div class="case-language"><label for="case-output-language">'+h("case.language.label")+'</label><select id="case-output-language" aria-describedby="case-language-hint">'+
      ['auto','zh-CN','en'].map(value=>'<option value="'+value+'"'+(value==='auto'?'':' lang="'+value+'"')+((state.outputLanguage||'auto')===value?' selected':'')+'>'+ (value==='auto'?h("case.language.auto"):value==='zh-CN'?'简体中文':'English')+'</option>').join('')+
      '</select><small id="case-language-hint">'+h("case.language.hint")+'</small></div>'+
      '<div class="case-print-hold"><h1>'+h("case.print.holdTitle")+'</h1><p>'+h("case.print.holdBody")+'</p></div>' +
      '<article class="case-paper" id="case-paper" tabindex="0" aria-label="'+h("case.paper.label")+'"></article>' +
      '<div class="case-output"><p class="case-output-note">'+h("case.output.note")+'</p><div class="case-revision-output" hidden><p></p><button type="button" class="btn" data-case="review-update">'+h("case.revision.review")+'</button><a class="btn" href="#items" hidden>'+h("case.backLibrary")+'</a></div><div class="case-tools"><button type="button" data-case="download" class="btn btn-primary">' +
      icon("download") +
      h("case.output.download")+'</button><button type="button" data-case="copy" class="btn">' +
      icon("copy") +
      h("case.output.copy")+'</button><button type="button" data-case="print" class="btn">' +
      icon("print") +
      h("case.output.print")+'</button></div><p class="case-message" role="status" id="case-message" hidden></p></div></section></div>' +
      '<dialog class="case-lightbox" id="case-lightbox" aria-labelledby="case-lightbox-title"><header><h2 id="case-lightbox-title"></h2><button type="button" class="btn" data-case="close-image">'+h("case.close")+'</button></header><div class="case-image-frame reader-host"></div></dialog></div>';
    const work = main.querySelector(".case-work"),
      paper = work.querySelector("#case-paper");
    const recordPicker=mountRecordSearch(work.querySelector(".case-editor [data-record-search]"),{
      records:events,state:draft.browse,selected:()=>state.event_ids,
      renderRows:records=>'<div class="case-records">'+records.map(ev=>{
        const entry=choice("event_ids",ev.id,ev.title,[editorDate(ev.date),recordKindLabel(ev.kind)].filter(Boolean).join(" · "),state);
        const linked=relationships?linkedFiles(item,ev):[];
        if(!linked.length)return entry;
        return '<div>'+entry+'<aside class="rel-case-note" data-case-rel-note="'+html(ev.id)+'"'+(state.event_ids.has(ev.id)?"":" hidden")+'>'+
          '<p aria-live="polite">'+h("relationships.caseHint",{count:linked.length,selected:linked.filter(f=>state.attachment_ids.has(f.id)).length})+'</p>'+
          '<button type="button" class="btn rel-btn" data-case-rel-review="'+html(ev.id)+'">'+h("relationships.caseReview")+'</button></aside></div>';
      }).join("")+'</div>',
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
      const navLabel=mode==="missing"?t("case.revision.missing"):mode==="unavailable"?t("case.revision.syncPending"):t("case.revision.pending");
      proofNav.textContent=needsAttention?navLabel:t("case.view.proof");
      proofNav.toggleAttribute("data-revision-attention",needsAttention);
      if(needsAttention)proofNav.setAttribute("aria-controls","case-update case-proof");
      else proofNav.removeAttribute("aria-controls");
      marker.hidden=!needsAttention;previewLive.hidden=needsAttention;
      marker.textContent=needsAttention?navLabel+" ↑":"";
      marker.setAttribute("aria-label",needsAttention?t("case.revision.jump",{label:navLabel}):t("case.revision.jumpDefault"));
      const title=missing?t("case.revision.missing"):staged?t("case.revision.updated"):unavailable?t("case.revision.unavailable"):appliedNotice?t("case.revision.applied"):"";
      const removed=staged?removalText(unavailableSelections(staged,state)):"";
      const text=missing?t("case.revision.missingBody"):
        staged?t("case.revision.pendingBody")+(removed?(locale()==="en"?" ":"")+t("case.revision.removedBody",{removed}):""):
        unavailable?t("case.revision.unavailableBody"):appliedNotice?(removalText(appliedNotice)?t("case.applied.removed",{removed:removalText(appliedNotice)}):t("case.applied.current")):"";
      box.querySelector(".case-revision-title").textContent=title;
      box.querySelector("p").textContent=text;
      const diff=box.querySelector(".case-revision-diff"),changes=(staged?revisionChanges(item,staged,state):appliedChanges).map(changeText);
      const signature=JSON.stringify(changes);
      if(signature!==renderedChanges){
        renderedChanges=signature;
        diff.open=changes.length<=3;
        diff.hidden=!changes.length;
        diff.querySelector("summary").textContent=quantity("case.revision.changeCount",changes.length);
        diff.querySelector("ul").replaceChildren(...changes.map(line=>{
          const entry=document.createElement("li");entry.textContent=line;return entry;
        }));
      }
      const review=box.querySelector('[data-case="review-update"]'),retry=box.querySelector('[data-case="retry-update"]');
      review.hidden=!staged;review.disabled=busy;
      retry.hidden=mode!=="unavailable";retry.disabled=retrying||busy;
      retry.textContent=retrying?t("case.revision.loading"):t("case.revision.retry");
      box.querySelector("a").hidden=!missing;
      output.hidden=!blocked;
      output.querySelector("p").textContent=missing?t("case.output.missing"):t("case.output.pending");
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
      paper.lang=outputLanguage(state);
      paper.innerHTML = sheet(item, state);
      recordPicker.updateSelection();
      for(const note of work.querySelectorAll("[data-case-rel-note]")){
        const id=note.dataset.caseRelNote,record=(item.events||[]).find(ev=>ev.id===id),linked=linkedFiles(item,record);
        note.hidden=!state.event_ids.has(id)||!linked.length;
        const status=note.querySelector("p"),text=t("relationships.caseHint",{count:linked.length,selected:linked.filter(f=>state.attachment_ids.has(f.id)).length});
        if(status.textContent!==text)status.textContent=text;
      }
      const count=work.querySelector("#case-count");
      count.textContent=[quantity("case.preview.fields",state.fields.size+1),quantity("case.preview.events",state.event_ids.size),quantity("case.preview.files",state.attachment_ids.size)].join(" · ");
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
        if(t.id==="case-output-language"){
          if(!busy&&['auto','zh-CN','en'].includes(t.value)){
            state.outputLanguage=t.value;paint();message("");
          }
          return;
        }
        if (t.name === "purpose" && purposes.includes(t.value))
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
    work.addEventListener("click",event=>{
      const button=event.target.closest("[data-case-rel-review]");
      if(!button||busy||!stillCurrent())return;
      const record=(item.events||[]).find(ev=>ev.id===button.dataset.caseRelReview);
      if(!record||!state.event_ids.has(record.id))return;
      const ids=new Set(linkedFiles(item,record).map(file=>file.id));
      const controls=[...work.querySelectorAll('input[name="attachment_ids"]')].filter(control=>ids.has(control.value));
      const next=controls.find(control=>!control.checked)||controls[0];
      for(const control of controls){
        const row=control.closest(".case-file-choice");
        if(row)play(row,[{boxShadow:"inset 0 0 0 2px #719763"},{boxShadow:"inset 0 0 0 2px transparent"}],{duration:700});
      }
      if(next){
        next.closest(".case-file-choice")?.scrollIntoView({block:"center",behavior:"instant"});
        next.focus({preventScroll:true});
      }
    },{signal});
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
            if(note)note.textContent=t("case.file.removed");
            return;
          }
          if (file.mime === "application/pdf") {
            if (b.getAttribute("aria-busy") === "true") return;
            const messageNode = work.querySelector(".case-file-message");
            const { downloadName: filename } = checkNames(file);
            b.setAttribute("aria-busy", "true");
            messageNode.textContent = t("case.file.reading",{name:filename});
            try {
              const blob = await api("/api/items/" + encodeURIComponent(item.id) +
                "/attachments/" + encodeURIComponent(file.id),
                { download: "pdf", headers: { Accept: "application/pdf" } });
              if (!stillCurrent() || signal.aborted) return;
              if(!fileAvailable(file.id)){messageNode.textContent=t("case.file.removed");return;}
              const url = URL.createObjectURL(blob), link = document.createElement("a");
              link.href = url;
              link.download = filename;
              document.body.append(link);
              link.click();
              link.remove();
              setTimeout(() => URL.revokeObjectURL(url), 60000);
              messageNode.textContent = t("case.file.downloadStarted",{name:filename});
            } catch (err) {
              if (stillCurrent() && !signal.aborted)
                messageNode.textContent = err.message || t("case.file.downloadFailed");
            } finally {
              b.removeAttribute("aria-busy");
            }
            return;
          }
          const seq = ++previewSequence;
          const duplicate=checkNames(file).tag;
          const name=duplicate?[file.name,duplicate].join(locale()==="en"?", ":"，"):file.name;
          const title=light.querySelector("h2");
          title.textContent=file.name;
          light.classList.toggle("same-name-preview",Boolean(duplicate));
          if(duplicate){
            const badge=document.createElement("span");badge.className="file-duplicate";badge.textContent=duplicate;
            title.prepend(badge);
            title.setAttribute("aria-label",name);
          }else title.removeAttribute("aria-label");
          const frame = light.querySelector(".case-image-frame");
          abandonPreview();
          previewFile=file.id;
          light.showModal();
          // Start each newly opened original at its own title. Keep the
          // native initial close focus in view if a long title needs room.
          light.scrollTop=0;
          light.scrollLeft=0;
          const close=light.querySelector('[data-case="close-image"]');
          if(document.activeElement===close){
            const view=light.getBoundingClientRect(),control=close.getBoundingClientRect();
            if(control.top<view.top+light.clientTop || control.bottom>view.top+light.clientTop+light.clientHeight ||
               control.left<view.left+light.clientLeft || control.right>view.left+light.clientLeft+light.clientWidth)
              close.scrollIntoView({block:"nearest",inline:"nearest",behavior:"instant"});
          }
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
            reader.show(previewURL,name);
          } catch (err) {
            if (light.open && seq === previewSequence)
              reader.fail(err.message || t("case.file.openFailed"));
          }
          return;
        }
        const act = b.dataset.case;
        if (!["download", "print", "copy"].includes(act) || busy) return;
        if(changedSinceReviewed()){message(t("case.output.requireReview"),true);return;}
        work.querySelector(".case-copy-manual")?.remove();
        cancelWithin(paper);
        const projection = selection(item, state);
        const params = {
          purpose: state.purpose,
          lang: outputLanguage(state),
          tz_offset: -new Date().getTimezoneOffset(),
          description: prose(state.description),
          request: prose(state.request),
          fields: projection.keys,
          event_ids: projection.events.map((e) => e.id),
          attachment_ids: projection.files.map((f) => f.id),
          expected_updated_at: item.updated_at,
          ...(projection.relations?.has?{include_relationships:true}:{}),
        };
        const currentText = asText(item, state);
        message("");
        busy = true;
        b.setAttribute("aria-busy", "true");
        const controls = work.querySelectorAll(
          ".case-editor input,.case-editor textarea,.case-editor select,.case-editor button,.case-output button,#case-output-language",
        );
        const lockedControls = [...controls].filter(n=>!n.disabled);
        lockedControls.forEach((n) => (n.disabled = true));
        renderRevision();
        if (act === "download") message(t("case.output.preparing"));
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
            if(changedSinceReviewed()){message(t("case.output.changedRetry"),true);return;}
            if(unavailable){unavailable=false;updateNotice();}
            const a = document.createElement("a"),
              url = URL.createObjectURL(file);
            a.href = url;
            a.download = safeFile(item.name,params.lang) + t("case.output.filename",{},params.lang);
            document.body.append(a);
            a.click();
            a.remove();
            setTimeout(() => URL.revokeObjectURL(url), 60000);
            message(t("case.output.generated"));
            notify(t("case.output.notification"));
          } else {
            const latest = (
              await api("/api/items/" + encodeURIComponent(item.id))
            ).item;
            if (!stillCurrent() || signal.aborted) return;
            if(changedSinceReviewed()){message(t("case.output.changed"),true);return;}
            if (latest.updated_at !== item.updated_at)
              throw Object.assign(new Error(t("case.output.conflict")), {
                status: 409,
              });
            if(unavailable){unavailable=false;updateNotice();}
            if (act === "print") window.print();
            if (act === "copy") {
              try {
                await navigator.clipboard.writeText(currentText);
                message(t("case.output.copied"));
              } catch {
                if (!stillCurrent() || signal.aborted) return;
                const area = document.createElement("textarea");
                area.value = currentText;
                area.readOnly = true;
                area.className = "case-copy-manual";
                area.setAttribute("aria-label", t("case.output.manualLabel"));
                work.querySelector(".case-copy-manual")?.remove();
                work.querySelector(".case-output").append(area);
                area.focus();
                area.select();
                message(t("case.output.selected"));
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
              if(staged){stageFresh(fresh);message(t("case.output.changed"),true);}
              else applyFresh(fresh,{conflict:true});
            } catch (error) {
              if(error.status===404)markMissing();
              else {markUnavailable();message(t("case.output.refreshFailed"), true);}
            }
          } else if(err.status===404){markMissing();message(t("case.revision.missing"),true);}
          else message(err.message || t("case.output.failed"), true);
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
        t("case.output.reviewAgain"),
        true,
      );
      reviewRequired = false;
    }
  };
  const unregisterGuard=guardLocaleChange(()=>{
    if(!alive())return true;
    if(busy||retrying||previewFile||live?.root?.querySelector('[data-file][aria-busy="true"]'))
      return t("case.language.blocked");
    return true;
  });
  const unregisterLocale=onLocaleChange(()=>{
    if(!alive()||!live?.root)return;
    const mark=captureCasePosition(live.root);
    const manual=live.root.querySelector(".case-copy-manual");
    const oldManual=manual?{value:manual.value,start:manual.selectionStart,end:manual.selectionEnd}:null;
    draw();
    if(live?.root){
      if(oldManual){
        const area=document.createElement("textarea"),text=asText(item,state);
        area.value=text;area.readOnly=true;area.className="case-copy-manual";
        area.setAttribute("aria-label",t("case.output.manualLabel"));
        live.root.querySelector(".case-output").append(area);
        if(text===oldManual.value)area.setSelectionRange(oldManual.start,oldManual.end);
      }
      const details=live.root.querySelector(".case-revision-diff");
      if(details)details.open=Boolean(mark.diffExpanded);
      preserveCaseAnchor(live.root,mark,true);
    }
  });
  draw();
  const dispose=()=>{
    unregisterGuard();unregisterLocale();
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
