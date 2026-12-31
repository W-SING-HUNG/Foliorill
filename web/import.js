import {onAccountChange} from "./account-sync.js";
import {t,tn,locale,localeHeaders,onLocaleChange,guardLocaleChange,region,formatCivilDate,formatAmount} from "./locale.js";
import {mountWorkspaceRail} from "./workspace-shell.js";
mountWorkspaceRail("import");
import {fieldTitle,localizedFields,parseSheet,autoMap,prepareRows,normalizeRow,markDuplicates,template,splitBatches} from "./import-core.js";
const $=s=>document.getElementById(s), ui=(key,args={})=>t("import."+key,args),
  count=(key,n)=>tn("import."+key,n),
  notice=(key,args={})=>({key,args}),
  problem=(key,args={})=>Object.assign(new Error(ui(key,args)),{localizedNotice:notice(key,args)});
const asNotice=(value,fallback="save.tryAgain")=>value?.localizedNotice||value?.message||notice(fallback);

const els={};for(const k of ["input","review","done","notice","map","rows","summary","save","paste","edit","edit-fields","edit-title","edit-form","file","drop"])els[k]=$(k);
let page=0;const PAGE_SIZE=30;let reading=false;
let sheet=null,mapping=[],records=[],existing=[],editing=null,busy=false,rawReady=false;
let accountId=null,lockedAccount=false,suspendedAccount=false,accountVersion=0,inventoryTask=null,cancelWorker=null;
let currentStage="input",resumeEdit=false,lastNotice=null,doneStatus=null;
// Keep row selection and idempotency keys together while a write receipt is uncertain.
let pendingImport=null;
const readTimeout=8000,writeTimeout=20000;
const pendingMessage=()=>ui("pending");
const accountChanged=()=>ui("account.changed");
const accountPaused=()=>ui("account.paused");
function localizedNoticeArgs(args={}){
  return Object.fromEntries(Object.entries(args).map(([key,value])=>{
    if(!value?.serverReason)return [key,value];
    if(value.language===locale())return [key,value.serverReason];
    const code=String(value.code||""),field=String(value.field||"");
    const translated=/^[A-Z0-9_]+$/.test(code)?t("api.error."+code,{field:field?t("api.field."+field):""}):"";
    return [key,translated&&!translated.startsWith("api.error.")&&!/\{[A-Za-z_]+\}/.test(translated)?translated:ui("save.rowReasonGeneric")];
  }));
}
function say(value,scroll=true){
  lastNotice=value?typeof value==="object"?value:{plain:value,language:locale()}:null;
  const paused=suspendedAccount&&!lockedAccount;
  const message=lastNotice?.key?ui(lastNotice.key,localizedNoticeArgs(lastNotice.args)):
    lastNotice?.plain?(lastNotice.language===locale()?lastNotice.plain:ui("save.tryAgain")):
    paused?accountPaused():pendingImport?.uncertain?pendingMessage():"";
  els.notice.textContent=message;els.notice.hidden=!message;
  if(paused){
    const actions=el("div",null,"row-actions"),login=el("a",ui("account.login"),"btn btn-primary"),retry=el("button",ui("account.retry"),"btn");
    login.href="/login?next=%2Fimport";login.target="_blank";login.rel="noopener";
    retry.type="button";retry.onclick=()=>refreshAccount();actions.append(login,document.createTextNode(" "),retry);els.notice.append(actions);
  }
  if(scroll&&(message||paused))els.notice.scrollIntoView({block:"nearest",behavior:"instant"});
}
function el(tag,text,cls){const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n;}
function stage(which){
  currentStage=which;
  if(document.body)document.body.dataset.importStage=which;
  ["input","review","done"].forEach((k,n)=>{els[k].hidden=suspendedAccount||k!==which;
    if(k===which)$("s"+(n+1)).setAttribute("aria-current","step");else $("s"+(n+1)).removeAttribute("aria-current");});
  placeConfirmation();
}
function reset(){if(lockedAccount)return;page=0;sheet=null;mapping=[];records=[];editing=null;doneStatus=null;els.file.value="";els.paste.value="";say("");stage("input");els.paste.focus();}
function accountHeaders(add={}){
  return accountId?{...localeHeaders(),"X-Foliorill-Account-ID":accountId,...add}:{...localeHeaders(),...add};
}
function suspendAccount(message=notice("account.paused")){
  if(lockedAccount)return;
  suspendedAccount=true;
  if(els.edit.open){resumeEdit=true;els.edit.close();}
  stage(currentStage);say(message);
}
function resumeAccount(){
  if(lockedAccount||!suspendedAccount)return;
  suspendedAccount=false;stage(currentStage);refreshSummary();
  if(resumeEdit&&editing){resumeEdit=false;els.edit.showModal();}
  say("");
}
function lockAccount(){
  if(lockedAccount)return;
  lockedAccount=true;suspendedAccount=false;resumeEdit=false;pendingImport=null;accountVersion++;
  cancelWorker?.();rawReady=false;sheet=null;mapping=[];records=[];existing=[];editing=null;page=0;
  if(els.edit.open)els.edit.close();
  els.file.value="";els.paste.value="";els.paste.readOnly=true;els.map.replaceChildren();els.rows.replaceChildren();els["edit-fields"].replaceChildren();
  for(const id of ["preview","file","template","save","restart","again","clean","prev","next"])if($(id))$(id).disabled=true;
  $("export-inventory")?.setAttribute("aria-disabled","true");
  $("export-inventory")?.removeAttribute("href");
  stage("input");say(notice("account.changed"));
}
async function request(path,options={},type="json",timeout=readTimeout){
  const controller=new AbortController();
  let timer;
  const arm=()=>{clearTimeout(timer);timer=setTimeout(()=>controller.abort(),timeout);};
  arm();
  try{
    const r=await fetch(path,{credentials:"same-origin",cache:"no-store",...options,signal:controller.signal});
    let data;
    if(type==="blob"&&r.ok){
      // A large export can take longer than one timeout; only a stalled transfer should stop.
      if(!r.body)data=await r.blob();
      else{
        const reader=r.body.getReader(),parts=[];
        try{for(;;){const part=await reader.read();if(part.done)break;parts.push(part.value);arm();}}
        finally{reader.releaseLock();}
        data=new Blob(parts,{type:r.headers.get("Content-Type")||"text/csv"});
      }
    }else data=await r.json().catch(error=>{
      if(controller.signal.aborted)throw error;
      return null;
    });
    if(r.status===409&&data?.code==="ACCOUNT_CHANGED"){lockAccount();throw Error(accountChanged());}
    if(r.status===401&&accountId)suspendAccount();
    return {r,data};
  }catch(error){
    if(controller.signal.aborted)throw problem("request.timeout");
    if(error instanceof TypeError)throw problem("request.network");
    throw error;
  }finally{clearTimeout(timer);}
}
async function ensureAccount(){
  if(lockedAccount)throw Error(accountChanged());
  const version=accountVersion;
  const {r,data}=await request("/api/auth/me",{headers:accountHeaders()});
  if(lockedAccount||version!==accountVersion)throw problem("account.updated");
  if(r.status===401){
    if(!accountId)location.assign("/login?next=%2Fimport");
    throw Error(accountPaused());
  }
  if(!r.ok)throw problem("account.unavailable");
  const id=data?.user?.id;
  if(lockedAccount||version!==accountVersion)throw problem("account.updated");
  if(typeof id!=="string"||!(/^[A-Za-z0-9_-]{12,80}$/.test(id)))throw problem("account.unavailable");
  if(accountId&&accountId!==id){lockAccount();throw Error(accountChanged());}
  accountId=id;resumeAccount();return id;
}
async function inventory(){
  if(inventoryTask)return inventoryTask;
  inventoryTask=(async()=>{
    await ensureAccount();
    const {r,data:j}=await request("/api/items",{headers:accountHeaders()});
    if(r.status===401)throw problem("account.ended");
    if(!r.ok)throw problem("inventory.failed");
    if(!Array.isArray(j?.items))throw problem("inventory.failed");
    if(lockedAccount)throw Error(accountChanged());
    existing=j.items;rawReady=true;
  })();
  try{return await inventoryTask;}finally{inventoryTask=null;}
}
async function refreshAccount(){
  if(!accountId||lockedAccount)return;
  try{await ensureAccount();}
  catch(error){if(!lockedAccount&&suspendedAccount)say(error.message);}
}
onAccountChange(operation=>{
  if(operation==="recovery-code"||lockedAccount||!accountId)return;
  accountVersion++;
  suspendAccount(operation==="logout"?notice("account.paused"):notice("account.verifying"));
  void refreshAccount();
});
document.addEventListener("visibilitychange",()=>{if(!document.hidden)void refreshAccount();});
window.addEventListener("focus",refreshAccount);
window.addEventListener("pagehide",e=>{if(e.persisted&&accountId&&!lockedAccount){accountVersion++;suspendAccount(ui("account.verifying"));}});
window.addEventListener("pageshow",e=>{if(e.persisted)void refreshAccount();});
// Large spreadsheets are parsed and normalized off the UI thread. Older browsers
// keep the same validation and preview, with a synchronous local fallback.
function workerPreview(operation,payload,fallback){
  if(typeof Worker!=="function")return Promise.resolve().then(fallback);
  return new Promise((resolve,reject)=>{
    let worker,settled=false,timer,next=0,header=null,total=0,lastProgress=-1;
    const dataRows=[],recordRows=[],CHUNK=16;
    function progress(n,max){
      const step=Math.floor(n/Math.max(1,max)*10);
      if(step===lastProgress&&n!==max)return;lastProgress=step;
      const text=ui("worker.progress",{done:n,total:max});
      if(operation==="map")els.summary.textContent=text;
      else if($("read-status"))$("read-status").textContent=text;
    }
    const clear=()=>{clearTimeout(timer);worker?.terminate();if(cancelWorker===cancel)cancelWorker=null;};
    const finish=(complete,value)=>{if(settled)return;settled=true;clear();complete(value);};
    const cancel=()=>finish(reject,Error(accountChanged()));
    const local=()=>{if(settled)return;settled=true;clear();Promise.resolve().then(fallback).then(resolve,reject);};
    function sendMap(){
      if(settled)return;
      if(next===payload.data.length){finish(resolve,recordRows);return;}
      const offset=next,end=Math.min(next+CHUNK,payload.data.length);
      next=end;worker.postMessage({language:locale(),operation:"map",data:payload.data.slice(offset,end),mapping:payload.mapping,positions:payload.positions.slice(offset,end),offset});
    }
    try{
      worker=new Worker("/assets/import-worker.js",{type:"module"});cancelWorker=cancel;
      worker.onmessage=({data})=>{
        if(settled)return;
        if(!data?.ok){finish(reject,Error(data?.message||ui("worker.unreadable")));return;}
        if(data.kind==="header"){
          header={headers:data.headers,exported:data.exported,mapping:data.mapping};total=data.total;progress(0,total);
        }else if(data.kind==="rows"){
          if(data.offset!==recordRows.length||!Array.isArray(data.records)||!Array.isArray(data.data)){finish(reject,problem("worker.incomplete"));return;}
          dataRows.push(...data.data);recordRows.push(...data.records);progress(recordRows.length,total);
        }else if(data.kind==="done"){
          if(!header||recordRows.length!==total||dataRows.length!==total){finish(reject,problem("worker.incomplete"));return;}
          finish(resolve,{sheet:{headers:header.headers,data:dataRows,positions:recordRows.map(r=>r.num),exported:header.exported},mapping:header.mapping,records:recordRows});
        }else if(data.kind==="mapped"){
          if(data.offset!==recordRows.length||!Array.isArray(data.records)){finish(reject,problem("worker.mappingIncomplete"));return;}
          recordRows.push(...data.records);progress(recordRows.length,payload.data.length);
          // Yield between small messages instead of cloning the full archive at once.
          setTimeout(sendMap,0);
        }else finish(reject,problem("worker.incomplete"));
      };
      worker.onerror=local;
      timer=setTimeout(()=>finish(reject,problem("worker.timeout")),45000);
      if(operation==="map")sendMap();else worker.postMessage({language:locale(),operation,...payload});
    }catch{local();}
  });
}
function localPreview(raw){const sheet=parseSheet(raw,locale()),mapping=autoMap(sheet.headers);return {sheet,mapping,records:prepareRows(sheet.data,mapping,sheet.positions,locale())};}
async function decodeFile(file){
  try{return new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer());}
  catch{throw problem("file.utf8");}
}
function previewData(source){
  if(typeof source==="string"){
    if(source.length>40*1024*1024)throw problem("file.tooLarge");
    const fallback=()=>localPreview(source);
    return source.length>128*1024?workerPreview("parse",{raw:source},fallback):Promise.resolve().then(fallback);
  }
  const fallback=async()=>localPreview(await decodeFile(source));
  // The File itself is cloned by reference to local bytes. Decoding stays in the worker.
  return source.size>128*1024?workerPreview("parseFile",{file:source},fallback):fallback();
}
async function changeMapping(next,sel,c){
  if(reading||busy||lockedAccount)return;
  if(sheet.data.length<300){mapping=next;page=0;records=prepareRows(sheet.data,mapping,sheet.positions,locale());updateMappingStatus();say("");renderRows();return;}
  reading=true;els.review.setAttribute("aria-busy","true");els.map.querySelectorAll("select").forEach(n=>n.disabled=true);
  refreshSummary();els.summary.textContent=ui("mapping.working");
  try{
    const ready=await workerPreview("map",{data:sheet.data,mapping:next,positions:sheet.positions},()=>prepareRows(sheet.data,next,sheet.positions,locale()));
    if(lockedAccount)throw Error(accountChanged());mapping=next;records=ready;page=0;updateMappingStatus();say("");
  }catch(e){sel.value=mapping[c];say(asNotice(e,"mapping.failed"));}
  finally{
    reading=false;els.review.removeAttribute("aria-busy");if(!lockedAccount){els.map.querySelectorAll("select").forEach(n=>n.disabled=false);renderRows();}
  }
}
function updateMappingStatus(){
  const matched=mapping.filter(Boolean).length,skipped=mapping.length-matched;
  $("mapping-count").textContent=count("mapping.count",matched)+(skipped?" · "+count("mapping.skipped",skipped):"");
  if(!mapping.includes("name"))$("mapping-details").open=true;
}
function renderMap(){
  els.map.replaceChildren();updateMappingStatus();
  sheet.headers.forEach((h,c)=>{
    const lab=el("label"),span=el("span",h||ui("mapping.columnFallback",{column:c+1})), sel=el("select");
    sel.setAttribute("aria-label",ui("mapping.choice",{column:h||ui("mapping.columnFallback",{column:c+1})}));
    sel.add(new Option(ui("mapping.skip"),""));localizedFields().forEach(([k,title])=>sel.add(new Option(title,k)));
    sel.value=mapping[c];
    sel.addEventListener("change",()=>{
      if(busy||reading||lockedAccount||pendingImport)return;const key=sel.value;
      if(key&&mapping.some((v,i)=>v===key&&i!==c)){sel.value=mapping[c];say(notice("mapping.conflict",{field:fieldTitle(key)}));return;}
      if(records.some(r=>r.saved)){sel.value=mapping[c];say(notice("mapping.saved"));return;}
      if(records.some(r=>r.edited||r.manual)&&!window.confirm(ui("mapping.confirm"))){sel.value=mapping[c];return;}
      const next=mapping.slice();next[c]=key;changeMapping(next,sel,c);
    });
    lab.append(span,sel);els.map.append(lab);
  });
}
function refreshSummary(){
  const selected=records.filter(r=>r.selected),bad=selected.filter(r=>r.errors.length),dups=records.filter(r=>r.similar).length;
  const errors=records.filter(r=>r.errors.length&&!r.saved).length;
  const archived=selected.filter(r=>r.value.archived_at).length;
  els.summary.textContent=ui("summary",{total:records.length,selected:selected.length,similar:dups,errors})+(archived?" · "+ui("summary.archived",{count:archived}):"");
  for(const [key,value] of [["all",records.length],["selected",selected.length],["similar",dups],["errors",errors]]){
    const metric=$("metric-"+key);if(metric)metric.textContent=String(value);
  }
  els.save.removeAttribute("data-l10n");els.save.textContent=busy?ui("save.working"):pendingImport?ui("save.confirmOriginal"):count("save.count",selected.length);
  $("restart").disabled=$("clean").disabled=lockedAccount||busy||reading||!!pendingImport;
  els.map.querySelectorAll("select").forEach(n=>n.disabled=lockedAccount||busy||reading||!!pendingImport);
  els.save.disabled=lockedAccount||suspendedAccount||busy||reading||(!pendingImport&&(!selected.length||!!bad.length||!mapping.includes("name")||!rawReady));
  placeConfirmation();
}
function placeConfirmation(){
  // Keep the original action beside an outstanding receipt, not beneath a long locked table.
  const confirmation=$("confirm-area"),recover=currentStage==="review"&&!!pendingImport?.uncertain&&!lockedAccount&&!suspendedAccount;
  const target=recover?confirmation:document.querySelector(".review-actionbar");
  if(els.save.parentElement!==target)target.append(els.save);
  confirmation.hidden=!recover;
  if(recover)els.save.setAttribute("aria-describedby","notice");
  else els.save.removeAttribute("aria-describedby");
}
function renderRows({preserveSelections=false}={}){
  const selections=preserveSelections?new Map(records.map(record=>[record.num,record.selected])):null;
  if(!pendingImport)markDuplicates(records,existing,locale());
  if(selections)records.forEach(record=>{record.selected=selections.get(record.num);});
  els.rows.replaceChildren();
  const maxPage=Math.max(0,Math.ceil(records.length/PAGE_SIZE)-1);page=Math.min(page,maxPage);
  $("pages").hidden=maxPage===0;$("prev").disabled=page===0||busy;$("next").disabled=page===maxPage||busy;$("page-no").textContent=ui("pages.number",{current:page+1,total:maxPage+1});
  for(const r of records.slice(page*PAGE_SIZE,(page+1)*PAGE_SIZE)){
    const tr=el("tr"),check=el("input");tr.setAttribute("role","row");check.type="checkbox";check.checked=r.selected;
    check.disabled=lockedAccount||busy||reading||!!pendingImport||r.saved;check.setAttribute("aria-label",ui("row.select",{row:r.num}));
    check.addEventListener("change",()=>{r.manual=true;r.selected=check.checked;refreshSummary();});
    const td0=el("td"),hit=el("label",null,"check-hit");hit.append(check);td0.append(hit);tr.append(td0);
    const itemCell=el("td",r.value.name||ui("row.empty"));
    itemCell.id="import-item-"+r.num;itemCell.tabIndex=-1;
    if(r.showIdentity){
      const chars=Array.from(r.value.serial||"");
      const label=chars.length>4?ui("row.serialTail",{tail:chars.slice(-4).join("")}):chars.length?ui("row.serialSet"):ui("row.serialMissing");
      itemCell.append(el("small",ui("row.identity",{row:r.num,serial:label}),"row-identity"));
    }
    if(r.value.archived_at)itemCell.append(el("small",r.saved?ui("row.archived"):ui("row.archiveWill"),"history-label"));
    const dateCell=el("td",r.value.purchased_on?(region()==="zh-CN"?r.value.purchased_on:formatCivilDate(r.value.purchased_on,r.value.purchased_on)):"—"),
      priceCell=el("td",r.value.price?(region()==="zh-CN"?(r.value.currency||"CNY")+" "+r.value.price:formatAmount(r.value.price,r.value.currency||"CNY",{currencyDisplay:"code"})):"—");
    dateCell.dataset.label=ui("table.date");priceCell.dataset.label=ui("table.price");
    tr.append(itemCell,dateCell,priceCell);
    const st=el("td"),tag=el("span",r.saved?ui("row.imported"):r.errors.length?r.errors.join(locale()==="en"?"; ":"；"):(r.similar||ui("row.ready")),"state "+(r.errors.length?"warn":r.similar?"dup":"good"));if(r.similarRow&&!r.saved&&!r.errors.length){
      const link=el("button",tag.textContent,"state dup row-crosslink");link.type="button";link.disabled=!!(lockedAccount||suspendedAccount||busy||reading||pendingImport);
      link.setAttribute("aria-label",ui("row.similarLink",{row:r.similarRow}));
      link.onclick=()=>{
        const index=records.findIndex(other=>other.num===r.similarRow);
        if(index<0||lockedAccount||suspendedAccount||busy||reading||pendingImport)return;
        page=Math.floor(index/PAGE_SIZE);renderRows();
        const target=$("import-item-"+r.similarRow);
        target?.focus({preventScroll:true});target?.scrollIntoView({block:"center",behavior:"instant"});
      };
      st.append(link);
    }else st.append(tag);
    tr.append(st);
    const td=el("td"),button=el("button",ui("row.edit"),"btn btn-quiet");button.type="button";button.disabled=lockedAccount||busy||reading||!!pendingImport||r.saved;button.dataset.editRow=String(r.num);button.setAttribute("aria-label",ui("row.editLabel",{row:r.num}));button.addEventListener("click",()=>openRow(r));td.append(button);tr.append(td);
    for(const cell of tr.children)cell.setAttribute("role","cell");els.rows.append(tr);
  }
  if(!mapping.includes("name"))say(notice("mapping.required"));
  refreshSummary();
}
function renderDone(){
  if(!doneStatus)return;
  const {prior,count:n,archived,unselected}=doneStatus;
  const title=$("done-title");title.removeAttribute("data-l10n");
  title.textContent=count(prior?"done.confirmed":"done.imported",n);
  $("done-text").textContent=[ui(prior?"done.replayed":"done.saved"),
    archived?ui("done.archived",{count:archived}):"",
    unselected?ui("done.unselected",{count:unselected}):""].filter(Boolean).join(locale()==="en"?" ":"");
}
function openRow(r){
  if(lockedAccount||suspendedAccount||reading||busy||pendingImport)return;editing=r;els["edit-title"].textContent=ui("row.editLabel",{row:r.num});els["edit-fields"].replaceChildren();
  for(const [key,title] of localizedFields()){
    const lab=el("label",null,"field"),inp=el(key==="notes"?"textarea":"input");
    inp.name=key;inp.value=r.raw[key]??"";if(key==="name")inp.required=true;
    if(key==="notes")inp.rows=2;
    lab.append(el("span",title+(key==="name"?" *":"")),inp);
    if(key==="archived_at"){
      inp.placeholder="2026-12-01T08:00:00.000Z";
      const help=el("small",ui("edit.archiveHelp"),"archive-help");
      help.id="edit-archive-help";inp.setAttribute("aria-describedby",help.id);lab.append(help);
    }
    els["edit-fields"].append(lab);
  }
  els.edit.showModal();els.edit.querySelector('[name="name"]').focus();
}
els["edit-form"].addEventListener("submit",e=>{
  e.preventDefault();if(!editing)return;
  const raw=Object.fromEntries(new FormData(els["edit-form"]).entries());
  const n=normalizeRow(raw,locale());editing.raw=raw;Object.assign(editing,n,{edited:true,manual:false});
  const nrow=editing.num;els.edit.close();editing=null;say("");renderRows();
  els.rows.querySelector('button[data-edit-row="'+nrow+'"]')?.focus({preventScroll:true});
});
[$("close-edit"),$("cancel-edit")].forEach(b=>b.addEventListener("click",()=>els.edit.close()));
async function readSource(load){
  if(busy||reading||lockedAccount)return;
  reading=true;const preview=$("preview"),status=$("read-status");
  preview.disabled=true;els.file.disabled=true;els.paste.readOnly=true;
  els.input.setAttribute("aria-busy","true");
  if(status){status.hidden=false;status.textContent=ui("file.reading");}
  try{
    say("");await new Promise(resolve=>setTimeout(resolve,0));
    if(!rawReady)await inventory();else await ensureAccount();
    const raw=await load(),result=await previewData(raw);if(lockedAccount)throw Error(accountChanged());
    page=0;sheet=result.sheet;mapping=result.mapping;records=result.records;
    $("mapping-details").open=mapping.some(x=>!x)||!mapping.includes("name");
    renderMap();renderRows();stage("review");
    if($("mapping-details").open)els.map.querySelector("select")?.focus();
    else $("review-title").focus({preventScroll:true});
    window.scrollTo({top:0,behavior:"instant"});
  }catch(e){say(asNotice(e,"file.readFailed"));}
  finally{
    reading=false;preview.disabled=lockedAccount;els.file.disabled=lockedAccount;els.paste.readOnly=lockedAccount;
    els.input.removeAttribute("aria-busy");if(status){status.hidden=true;status.textContent="";}
    if(sheet&&!lockedAccount)renderRows();
  }
}
async function readRaw(raw){return readSource(()=>raw);}
async function readFile(file){
  if(!file||reading||busy||lockedAccount)return;
  if(file.size>40*1024*1024){say(notice("file.overLimit"));return;}
  await readSource(()=>file);
  els.file.value="";
}
els.file.addEventListener("change",()=>readFile(els.file.files[0]));
["dragenter","dragover"].forEach(ev=>els.drop.addEventListener(ev,e=>{e.preventDefault();els.drop.classList.add("over");}));
["drop","dragleave"].forEach(ev=>els.drop.addEventListener(ev,e=>{e.preventDefault();els.drop.classList.remove("over");if(ev==="drop")readFile(e.dataTransfer.files[0]);}));
$("prev").addEventListener("click",()=>{if(!busy&&!reading&&page>0){page--;renderRows();}});
$("next").addEventListener("click",()=>{if(!busy&&!reading&&page*PAGE_SIZE+PAGE_SIZE<records.length){page++;renderRows();}});
$("preview").addEventListener("click",()=>readRaw(els.paste.value));
$("template").addEventListener("click",()=>{
  const url=URL.createObjectURL(new Blob([template(locale())],{type:"text/csv;charset=utf-8"}));const a=el("a");
  a.href=url;a.download=ui("template.filename");a.click();setTimeout(()=>URL.revokeObjectURL(url),3000);
});
$("restart").addEventListener("click",()=>{if(!busy&&!reading&&!pendingImport&&(!records.some(r=>r.edited)||window.confirm(ui("restart.confirm"))))reset();});
$("again").addEventListener("click",reset);
$("clean").addEventListener("click",()=>{if(busy||reading||lockedAccount||pendingImport)return;records.forEach(r=>{r.manual=false;});say("");renderRows();});
const keyStore=new Map();
async function attemptToken(rows){
  const hash=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(JSON.stringify(rows)));
  const tag="foliorill-import-"+accountId+"-"+Array.from(new Uint8Array(hash),n=>n.toString(16).padStart(2,"0")).join("");
  let key=keyStore.get(tag);try{key=key||sessionStorage.getItem(tag);}catch{}
  if(!key||!/^[a-f0-9]{32}$/.test(key)){key=crypto.randomUUID().replaceAll("-","");try{sessionStorage.setItem(tag,key);}catch{}keyStore.set(tag,key);}
  return {key,tag};
}
async function commitGroups(selected){
  if(selected.length<=100)return splitBatches(selected,locale());
  const groups=[];let carry=[];
  for(let i=0;i<selected.length;i+=16){
    const parts=splitBatches([...carry,...selected.slice(i,i+16)],locale());
    carry=parts.pop()||[];groups.push(...parts);
    await new Promise(resolve=>setTimeout(resolve,0));
    if(lockedAccount)throw Error(accountChanged());
  }
  if(carry.length)groups.push(carry);
  return groups;
}
els.save.addEventListener("click",async()=>{
  if(busy||reading||lockedAccount||suspendedAccount||els.save.disabled)return;
  const selected=records.filter(r=>r.selected);
  busy=true;say("");renderRows();
  try{
    await ensureAccount();
    if(!pendingImport){
      if(existing.length+selected.length>1000)throw problem("save.capacity");
      const parts=await commitGroups(selected);
      const groups=parts.map(rows=>({rows,token:null}));
      pendingImport={groups,index:0,prior:false,uncertain:false};
    }
    const plan=pendingImport;
    while(plan.index<plan.groups.length){
      if(suspendedAccount||lockedAccount||plan!==pendingImport)throw Error(accountPaused());
      const group=plan.groups[plan.index],part=group.rows,values=part.map(r=>r.value);
      group.token??=await attemptToken(values);
      const {key,tag}=group.token,body=JSON.stringify({import_id:key,rows:values});
      if(suspendedAccount||lockedAccount||plan!==pendingImport)throw Error(accountPaused());
      els.save.textContent=plan.uncertain?ui("save.confirming"):plan.groups.length>1?ui("save.batch",{current:plan.index+1,total:plan.groups.length}):ui("save.working");
      plan.uncertain=true;
      const {r:resp,data:j}=await request("/api/items/import",{method:"POST",headers:accountHeaders({"Content-Type":"application/json"}),body},"json",writeTimeout);
      if(lockedAccount||plan!==pendingImport)throw Error(accountChanged());
      if(resp.status===401||suspendedAccount)throw Error(accountPaused());
      if(!resp.ok){
        const rawMsg=typeof j?.detail==="string"?j.detail:null;
        // Only an explicit application rejection establishes that this batch was not written.
        if(rawMsg&&[409,422].includes(resp.status)){
          pendingImport=null;
          const row=Number.isInteger(j?.row)?j.row:null;
          if(row&&part[row-1]&&typeof j.reason==="string")
            throw Object.assign(Error(ui("save.rowRejected",{row:part[row-1].num,reason:j.reason})),
              {localizedNotice:notice("save.rowRejected",{row:part[row-1].num,reason:{serverReason:j.reason,code:j.code,field:j.field,language:locale()}})});
          // Older servers returned only Chinese detail; retain their exact row mapping.
          const rm=/^第 (\d+) 条：(.*)$/.exec(rawMsg);
          if(rm&&part[Number(rm[1])-1])throw Object.assign(Error(ui("save.rowRejected",{row:part[Number(rm[1])-1].num,reason:rm[2]})),
            {localizedNotice:notice("save.rowRejected",{row:part[Number(rm[1])-1].num,reason:{serverReason:rm[2],language:locale()}})});
          throw Error(rawMsg);
        }
        throw Error(pendingMessage());
      }
      if(j?.imported!==values.length||!Array.isArray(j.ids)||j.ids.length!==values.length||
        !j.ids.every(id=>typeof id==="string"&&id.length>0)||new Set(j.ids).size!==j.ids.length)throw Error(pendingMessage());
      plan.prior||=!!j.replayed;
      part.forEach(r=>{r.saved=true;r.selected=false;r.manual=true;existing.push(r.value);});
      keyStore.delete(tag);try{sessionStorage.removeItem(tag);}catch{}
      plan.index++;plan.uncertain=false;
    }
    const prior=plan.prior;pendingImport=null;
    const savedCount=records.filter(r=>r.saved).length;
    doneStatus={prior,count:savedCount,archived:records.filter(r=>r.saved&&r.value.archived_at).length,unselected:records.length-savedCount};
    renderDone();
    stage("done");$("done-title").setAttribute("tabindex","-1");$("done-title").focus();rawReady=false;
  }catch(e){
    const saved=records.filter(r=>r.saved).length;
    if(pendingImport&&!pendingImport.uncertain)pendingImport=null;
    if(lockedAccount)say(notice("account.changed"));
    else if(suspendedAccount)say(notice("account.paused"));
    else if(pendingImport)say(saved?ui("save.partial",{count:saved})+pendingMessage():notice("pending"));
    else if(!saved)say(asNotice(e));
    else say(ui("save.partial",{count:saved})+(e.message||ui("save.tryAgain")));
  }
  finally{
    busy=false;
    if(!lockedAccount){
      els.map.querySelectorAll("select").forEach(n=>n.disabled=false);
      renderRows();
      if(pendingImport?.uncertain&&!suspendedAccount&&!els.save.disabled){
        $("import-feedback").scrollIntoView({block:"start",behavior:"instant"});
        if(document.activeElement===document.body)els.save.focus({preventScroll:true});
      }
    }
  }
});
$("export-inventory")?.addEventListener("click",async e=>{
  e.preventDefault();if(lockedAccount||suspendedAccount)return;
  const link=$("export-inventory");link.setAttribute("aria-busy","true");
  try{
    await ensureAccount();
    const {r,data:content}=await request("/api/items/export.csv",{headers:accountHeaders()},"blob",writeTimeout);
    if(!r.ok)throw problem("export.failed");
    if(lockedAccount||suspendedAccount)throw Error(accountChanged());
    const url=URL.createObjectURL(content),a=el("a");a.href=url;a.download=ui("export.filename");a.click();setTimeout(()=>URL.revokeObjectURL(url),5000);
  }catch(e){say(asNotice(e,"export.unavailable"));}finally{link.removeAttribute("aria-busy");}
});
guardLocaleChange(()=>{
  if(reading||busy||pendingImport||els.edit.open||resumeEdit&&editing||$("export-inventory")?.getAttribute("aria-busy")==="true")
    return ui("language.blocked");
  return true;
});
onLocaleChange(()=>{
  if(lockedAccount){say(notice("account.changed"),false);return;}
  const y=scrollY,oldNotice=lastNotice;
  if(sheet){
    // Re-localize validation messages without changing the normalized values,
    // user's row selection, mappings, edits or stable idempotency plan.
    records.forEach(record=>{if(!record.saved)record.errors=normalizeRow(record.raw,locale()).errors;});
    renderMap();renderRows({preserveSelections:true});
  }
  if(doneStatus)renderDone();
  say(oldNotice?.plain?oldNotice.language===locale()?oldNotice.plain:notice("save.tryAgain"):oldNotice,false);
  window.scrollTo({top:y,behavior:"instant"});
});
inventory().catch(e=>say(asNotice(e)));
