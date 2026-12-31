import {onAccountChange} from "./account-sync.js";
import {t,locale,region,localeHeaders,formatCivilDate,timestampParts,onLocaleChange,guardLocaleChange} from "./locale.js";
const FIELDS=["category","brand","model","purchased_on","warranty_until"];
const $=id=>document.getElementById(id);
const timeout=ms=>globalThis.AbortSignal?.timeout?.(ms);
const card=$("pass-card"),receive=$("receive"),nav=$("nav-account"),save=$("save");
const safeRoute=/^\/p\/[A-Za-z0-9_-]{32}$/.test(location.pathname)?location.pathname:null;
const token=safeRoute?.slice(3);
let opening=false,accountId=null,accountLocked=false,identityTask=null;
let documentState={kind:"loading"},saveNotice=null;
// Updating the view does not alter the published snapshot or the recipient's account.
function text(id,key,args={}) {
  const node=$(id);node.removeAttribute("data-l10n");node.textContent=t(key,args);
}
if(safeRoute){nav.href="/register?next="+encodeURIComponent(safeRoute);$("nav-login").href="/login?next="+encodeURIComponent(safeRoute);}
function renderAccount(){
  if(accountLocked){
    text("nav-account","pass.register");nav.href="/register"+(safeRoute?"?next="+encodeURIComponent(safeRoute):"");
    $("nav-login").hidden=false;
    text("receive-title","pass.pleaseReopen");text("save","pass.reopen");
    $("saved").textContent=t("pass.accountChangedConfirm");
    return;
  }
  if(accountId){nav.href="/app";text("nav-account","pass.workspace");$("nav-login").hidden=true;}
  else{nav.href="/register"+(safeRoute?"?next="+encodeURIComponent(safeRoute):"");text("nav-account","pass.register");$("nav-login").hidden=false;}
  text("save",accountId?"pass.save":"pass.signinSave");
  text("receive-title",receive.dataset.save==="saved"?"pass.saved":"pass.saveHeading");
  $("saved").textContent=typeof saveNotice==="string"?t(saveNotice):saveNotice?(saveNotice.language===locale()?saveNotice.detail:t("pass.saveFailed")):"";
}
function markChanged(){
  accountLocked=true;save.disabled=false;save.hidden=false;
  $("my-item").hidden=true;$("my-item").href="/app";receive.dataset.save="error";
  saveNotice=null;renderAccount();
}
async function identify(){
  if(accountLocked)throw Error("pass.accountChanged");
  if(identityTask)return identityTask;
  identityTask=(async()=>{
    const headers={...localeHeaders(),...(accountId?{"X-Foliorill-Account-ID":accountId}:{})};
    const response=await fetch("/api/auth/me",{credentials:"same-origin",cache:"no-store",headers,signal:timeout(12000)});
    if(response.status===409){const j=await response.json().catch(()=>({}));if(j.code==="ACCOUNT_CHANGED"){markChanged();throw Error("pass.accountChanged");}}
    if(response.status===401){if(accountId){markChanged();throw Error("pass.sessionChanged");}return null;}
    if(!response.ok)throw Error("pass.accountUnavailable");
    const id=(await response.json()).user?.id;
    if(typeof id!=="string"||!(/^[A-Za-z0-9_-]{12,80}$/.test(id)))throw Error("pass.accountUnavailable");
    if(accountId&&accountId!==id){markChanged();throw Error("pass.accountChanged");}
    accountId=id;renderAccount();return id;
  })();
  try{return await identityTask;}finally{identityTask=null;}
}
identify().then(id=>{if(!id&&!accountLocked&&receive.dataset.save==="idle")renderAccount();}).catch(()=>{});
document.addEventListener("visibilitychange",()=>{if(!document.hidden&&accountId&&!accountLocked)identify().catch(()=>{});});
window.addEventListener("pageshow",e=>{if(e.persisted&&accountId&&!accountLocked)identify().catch(()=>{});});
onAccountChange(operation=>{
  if(accountLocked)return;
  if(accountId&&["logout","account","recover","login","register","session-logout"].includes(operation)){markChanged();return;}
  if(!accountId)identify().catch(()=>{});
});
function badge(state,key){card.dataset.state=state;text("badge-text",key);}
function timeField(id,value){
  const field=$(id),parts=timestampParts(value);
  if(!parts){field.removeAttribute("datetime");field.textContent=t("pass.dateMissing");return null;}
  field.dateTime=parts.iso;
  const day=document.createElement("span"),clock=document.createElement("span");
  day.textContent=parts.day;clock.textContent=parts.zonedClock;
  field.replaceChildren(day,document.createTextNode(" "),clock);
  return parts;
}
function displaySnapshot(item){
  const specs=$("specs"),dates=$("item-dates");
  specs.replaceChildren();dates.replaceChildren();
  for(const key of FIELDS){
    const value=item[key];
    if(typeof value!=="string"||!value)continue;
    const isDate=key==="purchased_on"||key==="warranty_until";
    const row=document.createElement("div"),dt=document.createElement("dt"),dd=document.createElement("dd");
    dt.textContent=t("pass.field."+key);
    // Civil purchase/warranty dates are not local-time instants and never move to another day.
    if(isDate&&/^\d{4}-\d{2}-\d{2}$/.test(value)){
      const date=document.createElement("time");date.dateTime=value;
      // Keep the familiar ISO form in the Chinese region; regional English formats remain readable.
      date.textContent=region()==="zh-CN"?value:formatCivilDate(value,value);
      dd.append(date);
    }else dd.textContent=value;
    row.append(dt,dd);(isDate?dates:specs).append(row);
  }
  const count=specs.childElementCount+dates.childElementCount;
  $("specs-block").hidden=!specs.childElementCount;$("calendar-block").hidden=!dates.childElementCount;
  $("fields").hidden=!count;$("name-only").hidden=Boolean(count);
  text("field-count",count?count===1?"pass.fieldCount.one":"pass.fieldCount":"pass.nameOnly",{count});
}
function renderDocument(){
  const state=documentState,valid=state.kind==="valid",loading=state.kind==="loading",expired=state.kind==="expired";
  $("loading-art").hidden=!loading;$("error-actions").hidden=valid||loading;
  $("details-block").hidden=!valid;$("bottom").hidden=!valid;$("retry").hidden=expired;
  document.title=t("pass.titlePage");delete card.dataset.nameDensity;
  if(valid){
    const {item,created_at,expires_at}=state.snapshot;
    $("name").removeAttribute("data-l10n");$("name").textContent=item.name;
    if(Array.from(item.name).length>50)card.dataset.nameDensity="long";
    document.title=t("pass.itemTitle",{item:item.name});displaySnapshot(item);
    timeField("issued-at",created_at);
    const end=timeField("expires-at",expires_at);
    $("status").removeAttribute("data-l10n");
    if(end){
      const when=document.createElement("time");when.dateTime=end.iso;when.textContent=end.day+" "+end.clock;when.title=end.full;
      $("status").replaceChildren(document.createTextNode(t("pass.validUntil")),when);
    }else text("status","pass.sharedSnapshot");
    badge("valid","pass.valid");
  }else{
    badge(loading?"loading":expired?"expired":"error",loading?"pass.loading":expired?"pass.expired":"pass.unavailable");
    text("name",loading?"pass.title":expired?"pass.expiredHeading":"pass.openFailed");
    text("status",loading?"pass.reading":state.message);
    $("specs").replaceChildren();$("item-dates").replaceChildren();
  }
}
function showError(expired,message){
  documentState={kind:expired?"expired":"error",message};
  renderDocument();
}
async function open(){
  if(opening)return;opening=true;documentState={kind:"loading"};renderDocument();
  try{
    if(!token){showError(true,"pass.newLink");return;}
    const r=await fetch("/api/public/"+encodeURIComponent(token),{credentials:"omit",cache:"no-store",headers:localeHeaders(),signal:timeout(15000)});
    if(!r.ok){showError(r.status===404,r.status===404?"pass.newLink":"pass.retryNetwork");return;}
    const {item,created_at,expires_at}=await r.json();
    if(!item||typeof item.name!=="string")throw Error("pass.invalid");
    documentState={kind:"valid",snapshot:{item,created_at,expires_at}};renderDocument();
  }catch{showError(false,"pass.networkError");}
  finally{opening=false;}
}
$("print").addEventListener("click",()=>window.print());$("retry").addEventListener("click",open);
open();
const errorKeys=new Set(["pass.accountChanged","pass.sessionChanged","pass.accountUnavailable","pass.missingAcknowledgment","pass.saveFailed"]);
guardLocaleChange(()=>receive.dataset.save==="saving"?t("pass.language.blocked"):true);
onLocaleChange(()=>{renderDocument();renderAccount();});

save.addEventListener("click",async()=>{
  if(accountLocked){location.reload();return;}
  if(!token||save.disabled)return;
  save.disabled=true;receive.dataset.save="saving";receive.setAttribute("aria-busy","true");
  saveNotice="pass.saving";renderAccount();
  try{
    const bound=await identify();
    if(!bound){location.assign("/login?next="+encodeURIComponent(location.pathname));return;}
    const r=await fetch("/api/public/"+encodeURIComponent(token)+"/save",{method:"POST",credentials:"same-origin",headers:{...localeHeaders(),"Content-Type":"application/json","X-Foliorill-Account-ID":bound},body:"{}",signal:timeout(20000)});
    if(r.status===401){location.assign("/login?next="+encodeURIComponent(location.pathname));return;}
    if(r.status===404){showError(true,"pass.linkExpired");return;}
    const data=await r.json();if(r.status===409&&data.code==="ACCOUNT_CHANGED"){markChanged();return;}if(!r.ok){
      const error=Error("pass.saveFailed");
      if(typeof data.detail==="string"&&data.detail.trim())error.detail=data.detail;
      throw error;
    }
    if(accountLocked)return;
    if(typeof data.item_id!=="string"||!(/^[a-f0-9]{32}$/.test(data.item_id)))throw Error("pass.missingAcknowledgment");
    saveNotice=data.created?"pass.savedNew":"pass.savedExisting";
    receive.dataset.save="saved";renderAccount();
    $("my-item").href="/app#item/"+encodeURIComponent(data.item_id);$("my-item").hidden=false;save.hidden=true;$("my-item").focus();
  }catch(e){if(!accountLocked){receive.dataset.save="error";saveNotice=e.detail?{detail:e.detail,language:locale()}:errorKeys.has(e.message)?e.message:"pass.saveNetworkError";renderAccount();save.disabled=false;}}
  finally{receive.removeAttribute("aria-busy");if(receive.dataset.save==="saving"){receive.dataset.save="idle";save.disabled=false;}}
});
