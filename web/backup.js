import {exportAccount,inspectArchive,restoreAccount,checkpoint} from "./backup-core.js";
import {mountWorkspaceRail} from "./workspace-shell.js";
import {onAccountChange} from "./account-sync.js";

mountWorkspaceRail("backup");
const $=id=>document.getElementById(id),MiB=1048576,STATUS_TIMEOUT=8000;
let owner=null,store=null,archive=null,downloadURL=null,controller=null,busy=false,invalid=false,inventory=[];
let inventoryState="unknown",inventoryController=null,inventoryRetry=0,inventoryRetryTimer=null,inventoryRetryEpoch=0;
const loginReturn="/login?next=%2Fbackup";
const bytes=n=>n>=MiB?(n/MiB).toFixed(1)+" MB":Math.ceil(n/1024)+" KB";
const info=(msg,error=false)=>{$("backup-message").textContent=msg;$("backup-message").classList.toggle("error",error);};
function clearDownload(){if(downloadURL)URL.revokeObjectURL(downloadURL);downloadURL=null;$("save-backup").removeAttribute("href");$("save-backup").hidden=true;$("export-result").hidden=true;}
function clearPreview(){archive=null;$("restore-preview").hidden=true;$("confirm-restore").checked=false;$("selected-file").textContent="支持物续笺个人归档 v1 和 v2";$("backup-file").value="";}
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
  inventory=[];inventoryState="unknown";owner=null;store=null;
  $("loading").replaceChildren(document.createTextNode("登录状态已改变。请返回当前账户后继续。 "));
  const a=document.createElement("a");a.href=loginReturn;a.textContent="重新打开";$("loading").append(a);
}
async function readBounded(response,limit){
  const declared=Number(response.headers.get("content-length")||0);
  if(declared>limit)throw Error("服务器返回的数据超过支持范围。");
  if(!response.body){const data=new Uint8Array(await response.arrayBuffer());if(data.length>limit)throw Error("资料超过支持范围。");return data;}
  const reader=response.body.getReader(),chunks=[];let n=0;
  try{
    for(;;){const {done,value}=await reader.read();if(done)break;n+=value.length;if(n>limit)throw Error("资料超过支持范围。");chunks.push(value);}
  }finally{await reader.cancel().catch(()=>{});reader.releaseLock();}
  const result=new Uint8Array(n);let off=0;for(const c of chunks){result.set(c,off);off+=c.length;}return result;
}
async function api(method,path,body,opts={}){
  if(invalid)throw Error("请重新打开当前账户。");
  if(!path.startsWith("/api/")||path.startsWith("//"))throw Error("地址无效。");
  const headers={Accept:opts.binary?"application/octet-stream":"application/json"};
  if(owner)headers["X-Foliorill-Account-ID"]=owner.id;
  if(opts.retryKey)headers["Idempotency-Key"]=opts.retryKey;
  let payload;if(body!==undefined){if(body instanceof FormData)payload=body;else{headers["Content-Type"]="application/json";payload=JSON.stringify(body);}}
  const parent=opts.signal??(opts.noSignal?undefined:controller?.signal);
  const limit=opts.timeout?new AbortController():null,signal=limit?.signal??parent;
  let timer,inherit;
  if(limit){
    inherit=()=>limit.abort(parent.reason);
    if(parent?.aborted)inherit();else parent?.addEventListener("abort",inherit,{once:true});
    timer=setTimeout(()=>limit.abort(new DOMException("连接超时，请检查网络后重试。","TimeoutError")),opts.timeout);
  }
  try{
    let response;
    try{response=await fetch(path,{method,body:payload,headers,credentials:"same-origin",cache:"no-store",redirect:"error",signal});}
    catch(error){
      if(signal?.aborted)throw signal.reason??error;
      if(error instanceof TypeError)throw Error("网络连接中断，请检查网络后重试。");
      throw error;
    }
    if(signal?.aborted)throw signal.reason??new DOMException("Paused","AbortError");
    if(invalid)throw new DOMException("Paused","AbortError");
    if(!response.ok){
      let d;try{d=JSON.parse(new TextDecoder().decode(await readBounded(response,8192)));}catch{}
      if(signal?.aborted)throw signal.reason??new DOMException("Paused","AbortError");
      if(invalid)throw new DOMException("Paused","AbortError");
      if(response.status===401||response.status===409&&d?.code==="ACCOUNT_CHANGED"){invalidate();throw Error("登录状态已改变。");}
      throw Error(typeof d?.detail==="string"?d.detail:"操作暂未完成，请重试。");
    }
    const data=await readBounded(response,opts.limit??12*MiB);
    if(invalid)throw new DOMException("Paused","AbortError");
    if(signal?.aborted)throw signal.reason??new DOMException("Paused","AbortError");
    if(opts.binary)return data;
    try{return JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(data));}catch{throw Error("服务器返回的资料格式异常。");}
  }catch(error){
    if(signal?.aborted&&!invalid)throw signal.reason??error;
    if(error instanceof TypeError)throw Error("网络连接中断，请检查网络后重试。");
    throw error;
  }
  finally{if(timer)clearTimeout(timer);if(inherit)parent?.removeEventListener("abort",inherit);}
}
function progress(done,total,label){
  if(invalid||controller?.signal.aborted)throw new DOMException("Paused","AbortError");
  $("operation-label").textContent=label;$("operation-count").textContent=done+" / "+total+" 件";
  $("operation-progress").max=Math.max(1,total);$("operation-progress").value=total===0?1:done;$("operation").hidden=false;
}
function controls(){
  const fresh=inventoryState==="fresh",checking=inventoryState==="checking",blocked=busy||invalid||!fresh;
  $("export-button").disabled=blocked;$("backup-file").disabled=blocked;
  $("inventory-refresh").hidden=fresh||invalid;
  $("retry-inventory").disabled=busy||invalid||checking;
  $("retry-inventory").hidden=checking;
  $("inventory-note").textContent=checking?"正在核对账户资料…":"暂时无法核对账户资料。连接恢复后可重新核对。";
  let allowed=false;
  if(archive&&store){
    try{
      const state=store.read(),matches=state?.fingerprint===archive.summary.fingerprint;
      allowed=fresh&&archive.summary.items>0&&(inventory.length===0&&!state||matches)&&!!navigator.locks;
      $("target-info").textContent="目标："+owner.email+" · "+(
        !fresh?"账户资料尚未核对":matches?"继续上次恢复":state?"有未完成的其他恢复，请重新选取上次的文件":inventory.length?"当前账户已有 "+inventory.length+" 件物品，需使用空账户":!navigator.locks?"请使用支持安全文件操作的最新版浏览器，或使用命令行工具。":"空账户，已准备恢复");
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
    if(state)$("resume-note").textContent=!fresh?"恢复进度已保留。重新核对账户资料后，可继续原备份文件。":canDiscard?"上次恢复尚未建立任何档案。可以选回原文件继续，也可以放弃本机恢复进度。":"发现此账户上次的恢复进度。请选回同一份备份文件继续。";
  }catch(err){$("resume-note").hidden=false;$("resume-note").textContent=err.message;$("discard-checkpoint").hidden=true;}
}
function unknownInventory(){
  inventory=[];inventoryState="unknown";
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
    if(!Array.isArray(data.items))throw Error("账户资料格式不正确。");
    inventory=data.items;inventoryState="fresh";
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
  catch(err){if(!invalid)info(err.name==="AbortError"?"本次处理已暂停。可在同一账户选择原归档继续恢复。":err.message||"操作暂未完成，请重试。",err.name!=="AbortError");}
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
  clearDownload();progress(0,inventory.length,"开始读取资料");
  const {blob,summary}=await exportAccount(api,progress);
  if(!await sameAccount(true)||controller.signal.aborted)throw new DOMException("Paused","AbortError");
  downloadURL=URL.createObjectURL(blob);
  const anchor=$("save-backup");anchor.href=downloadURL;anchor.download="Foliorill-个人归档-"+new Date().toISOString().slice(0,10)+".zip";anchor.hidden=false;
  $("export-summary").textContent=summary.items+" 件物品 · "+summary.events+" 条记录 · "+summary.attachments+" 份原件 · "+bytes(blob.size);
  $("export-result").hidden=false;info("完整备份已生成，请点击「下载 ZIP」保存。");
}));
$("backup-file").addEventListener("change",()=>{
  const file=$("backup-file").files?.[0];archive=null;$("restore-preview").hidden=true;$("confirm-restore").checked=false;
  if(!file){clearPreview();controls();return;}
  $("selected-file").textContent=file.name;controls();
  action(async()=>{
    progress(0,0,"读取 ZIP 清单");
    const checked=await inspectArchive(file,progress);
    if(!await sameAccount(true)||controller.signal.aborted)throw new DOMException("Paused","AbortError");
    archive=checked;const s=checked.summary;
    $("preview-items").textContent=String(s.items);$("preview-archived").textContent=String(s.archived);
    $("preview-events").textContent=String(s.events);$("preview-docs").textContent=String(s.attachments);
    $("restore-preview").hidden=false;info("完整性检查通过 · "+s.attachments+" 份原件（"+bytes(s.attachment_bytes)+"）");
  }).then(()=>{$("backup-file").value="";});
});
$("discard-checkpoint").addEventListener("click",()=>action(async()=>{
  if(!navigator.locks)return;
  await navigator.locks.request("foliorill-backup-restore:"+owner.id,{ifAvailable:true,mode:"exclusive"},async lock=>{
    if(!lock)throw Error("另一个页面正在恢复档案，请结束后再试。");
    if(!await sameAccount(true))return;
    const fresh=await api("GET","/api/items",undefined,{timeout:STATUS_TIMEOUT});
    if(fresh.items.length!==0)throw Error("账户已有恢复资料，请继续原备份文件。");
    store.clear();clearPreview();
    info("已清除本机未开始的恢复进度，可以重新选择备份文件。");
  });
}));
$("restore-button").addEventListener("click",()=>{
  if(!archive||!$("confirm-restore").checked||!navigator.locks)return;
  const candidate=archive;
  action(async()=>{
    progress(0,candidate.summary.items,"核对恢复目标");
    // Same-origin, same-account tabs cannot concurrently restore the same records.
    await navigator.locks.request("foliorill-backup-restore:"+owner.id,{ifAvailable:true,mode:"exclusive"},async lock=>{
      if(!lock)throw Error("此账户已在另一页面恢复档案，请先结束该操作。");
      if(!await sameAccount(true)||controller.signal.aborted)throw new DOMException("Paused","AbortError");
      const summary=await restoreAccount(api,candidate,owner.id,store,progress);
      if(!await sameAccount())return;
      if(invalid)return;
      clearPreview();info("恢复完成：已逐项核对 "+summary.items+" 件物品、"+summary.events+" 条记录和 "+summary.attachments+" 份原件。");
      const a=document.createElement("a");a.href="/app";a.textContent=" 打开物品库 ↗";$("backup-message").appendChild(a);
    });
  });
});
async function start(){
  try{
    const account=(await api("GET","/api/auth/me",undefined,{noSignal:true,timeout:STATUS_TIMEOUT})).user;
    if(invalid)return;
    if(!account?.id)throw Error("账户资料格式不正确。");
    owner=account;store=checkpoint(owner.id);
    $("owner-name").textContent=owner.name;$("owner-email").textContent=owner.email;
    $("loading").hidden=true;$("backup-page").hidden=false;
    await loadInventory();
  }catch(error){
    if(!invalid){$("loading").replaceChildren(document.createTextNode("暂时无法连接账户服务。请检查网络后重试。 "));
      const a=document.createElement("a");a.href="/backup";a.textContent="重新打开";$("loading").append(a);}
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
start();
