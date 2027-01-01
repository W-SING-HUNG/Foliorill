import {exportAccount,inspectArchive,restoreAccount,checkpoint,supportsArchive,supportsExactValues} from "./backup-core.js";
import {mountWorkspaceRail} from "./workspace-shell.js";
import {onAccountChange} from "./account-sync.js";
import {t,tn,locale,localeHeaders,onLocaleChange,guardLocaleChange} from "./locale.js";

mountWorkspaceRail("backup");
const $=id=>document.getElementById(id),MiB=1048576,STATUS_TIMEOUT=8000;
let owner=null,store=null,archive=null,downloadURL=null,controller=null,busy=false,invalid=false,inventory=[];
let exportStatus=null,selectedName=null,messageState=null,gateMode=null;
const ui=(key,args={})=>t("backup."+key,args), count=(key,n)=>tn("backup."+key,n),
  notice=(key,args={})=>({key,args}), problem=(key,args={})=>Object.assign(new Error(ui(key,args)),{localizedNotice:notice(key,args)});
let inventoryState="unknown",inventoryCapabilities=null,inventoryController=null,inventoryRetry=0,inventoryRetryTimer=null,inventoryRetryEpoch=0;
const loginReturn="/login?next=%2Fbackup";
const isV4=s=>s.format==="foliorill.personal/4";
const actionArgs=s=>({actions:s.actions??0,open:s.open_actions??0,completed:s.completed_actions??0,cancelled:s.cancelled_actions??0});
const bytes=n=>n>=MiB?(n/MiB).toFixed(1)+" MB":Math.ceil(n/1024)+" KB";
function info(value,error=false,openLibrary=false){
  messageState=value?{value:typeof value==="object"?value:{plain:value,language:locale()},error,openLibrary}:null;
  renderInfo();
}
function renderInfo(){
  const node=$("backup-message"),state=messageState;
  node.textContent=!state?"":state.value.key?ui(state.value.key,Object.fromEntries(Object.entries(state.value.args||{}).map(([k,v])=>[k,typeof v==="object"&&v?.countKey?count(v.countKey,v.n):v]))):
    state.value.language===locale()?state.value.plain:ui("request.failed");
  node.classList.toggle("error",!!state?.error);
  if(state?.openLibrary){const a=document.createElement("a");a.href="/app";a.textContent=" "+ui("restore.open");node.appendChild(a);}
}
function renderSelectedFile(){
  const node=$("selected-file");node.removeAttribute("data-l10n");node.textContent=selectedName||ui("restore.support");
}
function renderExport(){
  if(!downloadURL||!exportStatus)return;
  const {summary,size,date}=exportStatus,anchor=$("save-backup");
  anchor.download=ui("export.filename",{date});
  $("export-summary").textContent=[count("export.items",summary.items),count("export.events",summary.events),
    count("export.docs",summary.attachments),bytes(size),isV4(summary)?ui("format.links",{count:summary.links}):
    summary.format==="foliorill.personal/3"?ui("format.linksLegacy",{count:summary.links}):ui("format.legacy"),
    ...(isV4(summary)?[ui("format.actions",actionArgs(summary))]:[]),
    ...(summary.requires_exact_legacy?[ui("format.exactValues")]:[])].join(" · ");
}
function renderGate(){
  if(!gateMode)return;
  $("loading").replaceChildren(document.createTextNode(ui(gateMode==="invalid"?"account.changed":"account.failed")));
  const a=document.createElement("a");a.href=gateMode==="invalid"?loginReturn:"/backup";a.textContent=ui("reopen");$("loading").append(a);
}
function clearDownload(){if(downloadURL)URL.revokeObjectURL(downloadURL);downloadURL=null;exportStatus=null;$("save-backup").removeAttribute("href");$("save-backup").hidden=true;$("export-result").hidden=true;}
function clearPreview(){archive=null;selectedName=null;$("restore-preview").hidden=true;$("confirm-restore").checked=false;renderSelectedFile();$("backup-file").value="";}
function cancelInventoryRetry(){
  inventoryRetryEpoch++;
  if(inventoryRetryTimer!==null)clearTimeout(inventoryRetryTimer);
  inventoryRetryTimer=null;inventoryRetry=0;
}
function abandonInventoryRead(){
  const previous=inventoryController;inventoryController=null;previous?.abort();
}
function invalidate(){
  if(invalid)return;invalid=true;controller?.abort();abandonInventoryRead();cancelInventoryRetry();clearDownload();clearPreview();
  $("backup-page").hidden=true;$("operation").hidden=true;$("loading").hidden=false;
  for(const id of ["owner-name","owner-email","target-info","active-count","archive-count","event-count","doc-count","preview-items","preview-archived","preview-events","preview-docs","export-summary","resume-note","inventory-note","operation-label","operation-count","backup-message"])$(id).replaceChildren();
  inventory=[];inventoryState="unknown";inventoryCapabilities=null;owner=null;store=null;
  gateMode="invalid";messageState=null;renderGate();
}
async function readBounded(response,limit){
  const declared=Number(response.headers.get("content-length")||0);
  if(declared>limit)throw problem("read.serverLimit");
  if(!response.body){const data=new Uint8Array(await response.arrayBuffer());if(data.length>limit)throw problem("read.limit");return data;}
  const reader=response.body.getReader(),chunks=[];let n=0;
  try{
    for(;;){const {done,value}=await reader.read();if(done)break;n+=value.length;if(n>limit)throw problem("read.limit");chunks.push(value);}
  }finally{await reader.cancel().catch(()=>{});reader.releaseLock();}
  const result=new Uint8Array(n);let off=0;for(const c of chunks){result.set(c,off);off+=c.length;}return result;
}
async function api(method,path,body,opts={}){
  if(invalid)throw problem("account.reopen");
  if(!path.startsWith("/api/")||path.startsWith("//"))throw problem("request.address");
  const headers={...localeHeaders(),Accept:opts.binary?"application/octet-stream":"application/json"};
  if(owner)headers["X-Foliorill-Account-ID"]=owner.id;
  if(opts.retryKey)headers["Idempotency-Key"]=opts.retryKey;
  if(opts.identity)headers["X-Foliorill-Response"]="identity";
  else if(opts.receipt)headers["X-Foliorill-Response"]="receipt";
  if(opts.ifMatch)headers["If-Match"]=opts.ifMatch;
  if(opts.exactValues){
    headers["X-Foliorill-Archive-Values"]="exact";
    // Native multipart filename serialization may normalize Unicode before
    // the request is sent (including WebKit). Transport the archived name
    // independently as ASCII; the original bytes remain the File payload.
    if(typeof opts.exactName==="string"){
      const raw=new TextEncoder().encode(opts.exactName);
      headers["X-Foliorill-Archive-Name"]=btoa(String.fromCharCode(...raw)).replace(/=+$/,"").replaceAll("+","-").replaceAll("/","_");
    }
  }
  let payload;if(body!==undefined){if(body instanceof FormData)payload=body;else{headers["Content-Type"]="application/json";payload=JSON.stringify(body);}}
  const parent=opts.signal??(opts.noSignal?undefined:controller?.signal);
  const limit=opts.timeout?new AbortController():null,signal=limit?.signal??parent;
  let timer,inherit;
  if(limit){
    inherit=()=>limit.abort(parent.reason);
    if(parent?.aborted)inherit();else parent?.addEventListener("abort",inherit,{once:true});
    timer=setTimeout(()=>limit.abort(new DOMException(ui("request.timeout"),"TimeoutError")),opts.timeout);
  }
  try{
    let response;
    try{response=await fetch(path,{method,body:payload,headers,credentials:"same-origin",cache:"no-store",redirect:"error",signal});}
    catch(error){
      if(signal?.aborted)throw signal.reason??error;
      if(error instanceof TypeError)throw problem("request.network");
      throw error;
    }
    if(signal?.aborted)throw signal.reason??new DOMException("Paused","AbortError");
    if(invalid)throw new DOMException("Paused","AbortError");
    if(!response.ok){
      let d;try{d=JSON.parse(new TextDecoder().decode(await readBounded(response,8192)));}catch{}
      if(signal?.aborted)throw signal.reason??new DOMException("Paused","AbortError");
      if(invalid)throw new DOMException("Paused","AbortError");
      if(response.status===401||response.status===409&&d?.code==="ACCOUNT_CHANGED"){invalidate();throw problem("account.changedShort");}
      const error=Error(typeof d?.detail==="string"?d.detail:ui("request.failed"));
      error.status=response.status;if(typeof d?.code==="string"&&d.code.length<=96)error.code=d.code;throw error;
    }
    if(opts.receipt||opts.identity){
      if(response.status!==201){await response.body?.cancel().catch(()=>{});throw problem("request.invalid");}
      if(Number(response.headers.get("content-length")||0)>1024){await response.body?.cancel().catch(()=>{});throw problem("read.serverLimit");}
    }
    const data=await readBounded(response,opts.receipt||opts.identity?1024:opts.limit??12*MiB);
    if(invalid)throw new DOMException("Paused","AbortError");
    if(signal?.aborted)throw signal.reason??new DOMException("Paused","AbortError");
    if(opts.binary)return data;
    try{return JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(data));}catch{throw problem("request.invalid");}
  }catch(error){
    if(signal?.aborted&&!invalid)throw signal.reason??error;
    if(error instanceof TypeError)throw problem("request.network");
    throw error;
  }
  finally{if(timer)clearTimeout(timer);if(inherit)parent?.removeEventListener("abort",inherit);}
}
function progress(done,total,label){
  if(invalid||controller?.signal.aborted)throw new DOMException("Paused","AbortError");
  $("operation-label").textContent=label;$("operation-count").textContent=ui("progress.count",{done,total});
  $("operation-progress").max=Math.max(1,total);$("operation-progress").value=total===0?1:done;$("operation").hidden=false;
}
function controls(){
  const fresh=inventoryState==="fresh",checking=inventoryState==="checking",blocked=busy||invalid||!fresh;
  $("export-button").disabled=blocked;$("backup-file").disabled=blocked;
  $("inventory-refresh").hidden=fresh||invalid;
  $("retry-inventory").disabled=busy||invalid||checking;
  $("retry-inventory").hidden=checking;
  $("inventory-note").textContent=checking?ui("inventory.checking"):ui("inventory.failed");
  let allowed=false;
  if(archive&&store){
    try{
      const state=store.read(),matches=state?.fingerprint===archive.summary.fingerprint;
      const supported=supportsArchive(archive.summary.format,inventoryCapabilities),archiveSupported=!archive.summary.archived||inventoryCapabilities?.archive_status===true;
      const exactSupported=supportsExactValues(archive.summary,inventoryCapabilities);
      allowed=fresh&&supported&&archiveSupported&&exactSupported&&archive.summary.items>0&&(inventory.length===0&&!state||matches)&&!!navigator.locks;
      $("target-info").textContent=ui("restore.target",{email:owner.email,status:(
        !fresh?ui("restore.targetUnknown"):!supported?ui(isV4(archive.summary)?"restore.targetActionUpgrade":"restore.targetUpgrade"):!archiveSupported?ui("restore.targetArchiveUpgrade"):!exactSupported?ui("restore.targetExactUpgrade"):matches?ui("restore.targetResume"):state?ui("restore.targetOther"):inventory.length?count("restore.targetNotEmpty",inventory.length):!navigator.locks?ui("restore.targetBrowser"):ui("restore.targetEmpty"))});
    }catch(err){$("target-info").textContent=err.message;}
  }
  $("discard-checkpoint").disabled=blocked;
  $("confirm-restore").disabled=blocked||!allowed;
  $("restore-button").disabled=blocked||!allowed||!$("confirm-restore").checked;
  $("cancel-operation").disabled=!busy;
}
function reportResume(){
  try{
    const state=store.read();$("resume-note").hidden=!state;
    const fresh=inventoryState==="fresh",canDiscard=!!state&&fresh&&inventory.length===0&&!!navigator.locks;
    $("discard-checkpoint").hidden=!canDiscard;
    if(state)$("resume-note").textContent=!fresh?ui("resume.unknown"):canDiscard?ui("resume.discard"):ui("resume.continue");
  }catch(err){$("resume-note").hidden=false;$("resume-note").textContent=err.message;$("discard-checkpoint").hidden=true;}
}
function unknownInventory(){
  inventory=[];inventoryCapabilities=null;inventoryState="unknown";
  for(const id of ["active-count","archive-count","event-count","doc-count"])$(id).textContent="—";
}
async function loadInventory(){
  if(!owner||invalid||busy||inventoryController)return;
  if(inventoryRetryTimer!==null){clearTimeout(inventoryRetryTimer);inventoryRetryTimer=null;}
  const account=owner.id,request=new AbortController();inventoryController=request;
  unknownInventory();inventoryState="checking";reportResume();controls();
  try{
    const data=await api("GET","/api/items",undefined,{signal:request.signal,timeout:STATUS_TIMEOUT});
    if(invalid||owner?.id!==account||inventoryController!==request||request.signal.aborted)return;
    if(!Array.isArray(data.items))throw problem("inventory.invalid");
    inventory=data.items;inventoryCapabilities=data.capabilities??null;inventoryState="fresh";
    const archived=inventory.filter(x=>x.archived_at!=null).length;
    $("active-count").textContent=String(inventory.length-archived);$("archive-count").textContent=String(archived);
    $("event-count").textContent=String(inventory.reduce((s,x)=>s+Number(x.event_count||0),0));$("doc-count").textContent=String(inventory.reduce((s,x)=>s+Number(x.attachment_count||0),0));
  }catch{if(!invalid&&owner?.id===account&&inventoryController===request)unknownInventory();}
  finally{
    if(inventoryController===request){
      inventoryController=null;
      if(!invalid&&owner?.id===account){
        if(inventoryState==="checking")unknownInventory();reportResume();controls();
        if(inventoryState==="fresh")cancelInventoryRetry();
        else if(inventoryRetry>0&&!busy){
          // The first read immediately after reconnecting may still encounter
          // a transient transport error. One additional read is safe and
          // bounded; it must never restart a backup or recovery mutation.
          inventoryRetry--;
          const epoch=inventoryRetryEpoch;
          const timer=setTimeout(()=>{
            if(inventoryRetryTimer!==timer||epoch!==inventoryRetryEpoch)return;
            inventoryRetryTimer=null;
            if(!invalid&&owner?.id===account&&!busy&&inventoryState==="unknown")loadInventory();
          },250);
          inventoryRetryTimer=timer;
        }
      }
    }
  }
}
async function action(fn){
  if(busy||invalid||inventoryState!=="fresh")return;
  busy=true;controller=new AbortController();info("");controls();
  try{await fn();}
  catch(err){if(!invalid)info(err.name==="AbortError"?notice("operation.paused"):err.localizedNotice||err.message||notice("request.failed"),err.name!=="AbortError");}
  finally{
    busy=false;controller=null;$("operation").hidden=true;
    if(!invalid)await loadInventory();
  }
}
async function sameAccount(duringAction=false){
  if(invalid||!owner)return false;
  const account=owner.id;
  const latest=await api("GET","/api/auth/me",undefined,{noSignal:!duringAction,timeout:STATUS_TIMEOUT});
  if(invalid||owner?.id!==account)return false;
  if(latest.user.id!==account){invalidate();return false;}return true;
}
$("cancel-operation").addEventListener("click",()=>controller?.abort());
$("retry-inventory").addEventListener("click",()=>loadInventory());
$("confirm-restore").addEventListener("change",controls);
$("export-button").addEventListener("click",()=>action(async()=>{
  clearDownload();progress(0,inventory.length,ui("export.start"));
  const {blob,summary}=await exportAccount(api,progress);
  if(!await sameAccount(true)||controller.signal.aborted)throw new DOMException("Paused","AbortError");
  downloadURL=URL.createObjectURL(blob);
  exportStatus={summary,size:blob.size,date:new Date().toISOString().slice(0,10)};
  const anchor=$("save-backup");anchor.href=downloadURL;anchor.hidden=false;renderExport();
  $("export-result").hidden=false;info(notice("export.complete"));
}));
$("backup-file").addEventListener("change",()=>{
  const file=$("backup-file").files?.[0];archive=null;$("restore-preview").hidden=true;$("confirm-restore").checked=false;
  if(!file){clearPreview();controls();return;}
  selectedName=file.name;renderSelectedFile();controls();
  action(async()=>{
    progress(0,0,ui("restore.readZip"));
    const checked=await inspectArchive(file,progress);
    if(!await sameAccount(true)||controller.signal.aborted)throw new DOMException("Paused","AbortError");
    archive=checked;const s=checked.summary;
    $("preview-items").textContent=String(s.items);$("preview-archived").textContent=String(s.archived);
    $("preview-events").textContent=String(s.events);$("preview-docs").textContent=String(s.attachments);
    $("restore-preview").hidden=false;info(notice(isV4(s)?"restore.integrityActions":s.format==="foliorill.personal/3"?"restore.integrityLinks":"restore.integrityLegacy",{docs:{countKey:"export.docs",n:s.attachments},size:bytes(s.attachment_bytes),count:s.links,...actionArgs(s)}));
  }).then(()=>{$("backup-file").value="";});
});
$("discard-checkpoint").addEventListener("click",()=>action(async()=>{
  if(!navigator.locks)return;
  await navigator.locks.request("foliorill-backup-restore:"+owner.id,{ifAvailable:true,mode:"exclusive"},async lock=>{
    if(!lock)throw problem("restore.lock");
    if(!await sameAccount(true))return;
    const fresh=await api("GET","/api/items",undefined,{timeout:STATUS_TIMEOUT});
    if(fresh.items.length!==0)throw problem("restore.existing");
    store.clear();clearPreview();
    info(notice("restore.discarded"));
  });
}));
$("restore-button").addEventListener("click",()=>{
  if(!archive||!$("confirm-restore").checked||!navigator.locks)return;
  const candidate=archive;
  action(async()=>{
    progress(0,candidate.summary.items,ui("restore.checkTarget"));
    // Same-origin, same-account tabs cannot concurrently restore the same records.
    await navigator.locks.request("foliorill-backup-restore:"+owner.id,{ifAvailable:true,mode:"exclusive"},async lock=>{
      if(!lock)throw problem("restore.accountLock");
      if(!await sameAccount(true)||controller.signal.aborted)throw new DOMException("Paused","AbortError");
      const summary=await restoreAccount(api,candidate,owner.id,store,progress);
      if(!await sameAccount())return;
      if(invalid)return;
      clearPreview();
      info(notice(isV4(summary)?"restore.completedActions":summary.format==="foliorill.personal/3"?"restore.completedLinks":"restore.completed",{items:{countKey:"export.items",n:summary.items},events:{countKey:"export.events",n:summary.events},docs:{countKey:"export.docs",n:summary.attachments},count:summary.links,...actionArgs(summary)}),false,true);
    });
  });
});
async function start(){
  try{
    const account=(await api("GET","/api/auth/me",undefined,{noSignal:true,timeout:STATUS_TIMEOUT})).user;
    if(invalid)return;
    if(!account?.id)throw problem("inventory.invalid");
    owner=account;store=checkpoint(owner.id);
    $("owner-name").textContent=owner.name;$("owner-email").textContent=owner.email;
    $("loading").hidden=true;$("backup-page").hidden=false;
    await loadInventory();
  }catch(error){
    if(!invalid){gateMode="failed";renderGate();}
  }
}
function recheck(){
  if(!owner||invalid)return;
  if(!busy&&inventoryState==="unknown")loadInventory();
  else sameAccount().catch(()=>{});
}
onAccountChange(operation=>{
  if(!owner||invalid)return;
  if(["login","register","logout","account","recover","session-logout"].includes(operation)){invalidate();return;}
  if(operation==="password")recheck();
});
document.addEventListener("visibilitychange",()=>{if(!document.hidden)recheck();});
window.addEventListener("focus",recheck);
window.addEventListener("online",()=>{
  if(!owner||invalid)return;
  cancelInventoryRetry();inventoryRetry=1;
  if(busy)return; // The current operation performs its own final status read.
  // A status read initiated during the outage may still be checking. Replace
  // it now rather than waiting for its response or losing the reconnect event.
  abandonInventoryRead();loadInventory();
});
window.addEventListener("offline",()=>{
  if(!owner||invalid)return;
  cancelInventoryRetry();
  if(busy)return;
  abandonInventoryRead();unknownInventory();reportResume();controls();
});
window.addEventListener("pageshow",async e=>{
  if(e.persisted&&!invalid){try{if(await sameAccount()){$("backup-page").style.visibility="";await loadInventory();}}catch{invalidate();}}
});
window.addEventListener("pagehide",()=>{
  $("backup-page").style.visibility="hidden";controller?.abort();abandonInventoryRead();cancelInventoryRetry();clearDownload();clearPreview();
});
guardLocaleChange(()=>busy?ui("language.blocked"):true);
onLocaleChange(()=>{
  // Archive, verified destination, confirmation, recovery checkpoint and object URL
  // all remain untouched. Only presentation changes after active work has paused.
  if(gateMode)renderGate();
  if(!owner||invalid)return;
  renderSelectedFile();renderExport();renderInfo();reportResume();controls();
});
start();
