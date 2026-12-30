import {onAccountChange} from "./account-sync.js";
const FIELDS={category:"类别",brand:"品牌",model:"型号",purchased_on:"购入日期",warranty_until:"保修截止日"};
const $=id=>document.getElementById(id);
const timeout=ms=>globalThis.AbortSignal?.timeout?.(ms);
const card=$("pass-card"),receive=$("receive"),nav=$("nav-account"),save=$("save");
const safeRoute=/^\/p\/[A-Za-z0-9_-]{32}$/.test(location.pathname)?location.pathname:null;
const token=safeRoute?.slice(3);
let opening=false,accountId=null,accountLocked=false,identityTask=null;
if(safeRoute){nav.href="/register?next="+encodeURIComponent(safeRoute);$("nav-login").href="/login?next="+encodeURIComponent(safeRoute);}
function markChanged(){
  accountLocked=true;save.disabled=false;save.hidden=false;save.textContent="重新打开交接卡";$("my-item").hidden=true;$("my-item").href="/app";
  $("nav-login").hidden=false;nav.href="/register"+(safeRoute?"?next="+encodeURIComponent(safeRoute):"");nav.textContent="创建账户";
  $("receive-title").textContent="请重新打开交接卡";receive.dataset.save="error";
  $("saved").textContent="当前登录账户已更换，请重新打开本页后确认接收。";
}
async function identify(){
  if(accountLocked)throw Error("当前登录账户已更换，请重新打开此页面。");
  if(identityTask)return identityTask;
  identityTask=(async()=>{
    const headers=accountId?{"X-Foliorill-Account-ID":accountId}:{};
    const response=await fetch("/api/auth/me",{credentials:"same-origin",cache:"no-store",headers,signal:timeout(12000)});
    if(response.status===409){const j=await response.json().catch(()=>({}));if(j.code==="ACCOUNT_CHANGED"){markChanged();throw Error("当前登录账户已更换，请重新打开此页面。");}}
    if(response.status===401){if(accountId){markChanged();throw Error("登录状态已更换，请重新打开交接卡。");}return null;}
    if(!response.ok)throw Error("暂时无法确认账户，请稍后重试。");
    const id=(await response.json()).user?.id;
    if(typeof id!=="string"||!(/^[A-Za-z0-9_-]{12,80}$/.test(id)))throw Error("暂时无法确认账户，请稍后重试。");
    if(accountId&&accountId!==id){markChanged();throw Error("当前登录账户已更换，请重新打开此页面。");}
    accountId=id;nav.href="/app";nav.textContent="我的工作台";$("nav-login").hidden=true;
    if(receive.dataset.save==="idle")save.textContent="存入我的物续笺";
    return id;
  })();
  try{return await identityTask;}finally{identityTask=null;}
}
identify().then(id=>{if(!id&&!accountLocked&&receive.dataset.save==="idle")save.textContent="登录后存入我的档案";}).catch(()=>{});
document.addEventListener("visibilitychange",()=>{if(!document.hidden&&accountId&&!accountLocked)identify().catch(()=>{});});
window.addEventListener("pageshow",e=>{if(e.persisted&&accountId&&!accountLocked)identify().catch(()=>{});});
onAccountChange(operation=>{
  if(accountLocked)return;
  if(accountId&&["logout","account","recover","login","register","session-logout"].includes(operation)){markChanged();return;}
  if(!accountId)identify().catch(()=>{});
});
function badge(state,label){card.dataset.state=state;$("badge-text").textContent=label;}
const instantDay=new Intl.DateTimeFormat("zh-CN",{year:"numeric",month:"long",day:"numeric"});
const instantClock=new Intl.DateTimeFormat("zh-CN",{hour:"2-digit",minute:"2-digit",hourCycle:"h23"});
const instantZone=new Intl.DateTimeFormat("en",{timeZoneName:"shortOffset"});
function timeField(id,value){
  const field=$(id),parsed=new Date(typeof value==="string"?value:NaN);
  if(!Number.isFinite(parsed.getTime())){field.removeAttribute("datetime");field.textContent="日期未提供";return null;}
  field.dateTime=parsed.toISOString();
  const day=document.createElement("span"),clock=document.createElement("span");
  day.textContent=instantDay.format(parsed);
  const local=instantClock.format(parsed),offset=instantZone.formatToParts(parsed).find(part=>part.type==="timeZoneName")?.value;
  clock.textContent=offset?local+" ("+offset.replace(/^GMT/,"UTC")+")":local;
  field.replaceChildren(day,document.createTextNode(" "),clock);
  return {iso:field.dateTime,day:day.textContent,clock:local,full:field.textContent};
}
function displaySnapshot(item){
  const specs=$("specs"),dates=$("item-dates");
  specs.replaceChildren();dates.replaceChildren();
  for(const [key,label] of Object.entries(FIELDS)){
    const value=item[key];
    if(typeof value!=="string"||!value)continue;
    const isDate=key==="purchased_on"||key==="warranty_until";
    const row=document.createElement("div"),dt=document.createElement("dt"),dd=document.createElement("dd");
    dt.textContent=label;
    // A purchase or warranty date belongs to the item; it is not a local-time instant.
    if(isDate&&/^\d{4}-\d{2}-\d{2}$/.test(value)){
      const date=document.createElement("time");date.dateTime=value;date.textContent=value;dd.append(date);
    }else dd.textContent=value;
    row.append(dt,dd);(isDate?dates:specs).append(row);
  }
  const count=specs.childElementCount+dates.childElementCount;
  $("specs-block").hidden=!specs.childElementCount;$("calendar-block").hidden=!dates.childElementCount;
  $("fields").hidden=!count;$("name-only").hidden=Boolean(count);
  $("field-count").textContent=count?"另含 "+count+" 项资料":"仅含名称";
}
function showError(expired,message){
  badge(expired?"expired":"error",expired?"链接已失效":"暂时不可用");
  document.title="物品交接卡 · 物续笺 Foliorill";$("name").textContent=expired?"交接卡链接已失效":"暂时无法打开";
  $("status").textContent=message;$("loading-art").hidden=true;
  $("details-block").hidden=true;$("bottom").hidden=true;$("error-actions").hidden=false;
  $("retry").hidden=expired;
}
async function open(){
  if(opening)return;opening=true;
  delete card.dataset.nameDensity;badge("loading","读取中");$("name").textContent="物品交接卡";$("status").textContent="正在读取物品资料…";
  $("loading-art").hidden=false;$("error-actions").hidden=true;$("details-block").hidden=true;$("bottom").hidden=true;
  try{
    if(!token){showError(true,"请联系分享人获取新的链接。");return;}
    const r=await fetch("/api/public/"+encodeURIComponent(token),{credentials:"omit",cache:"no-store",signal:timeout(15000)});
    if(!r.ok){showError(r.status===404,r.status===404?"请联系分享人获取新的链接。":"请检查网络，稍后重新读取。");return;}
    const {item,created_at,expires_at}=await r.json();
    if(!item||typeof item.name!=="string")throw Error("无效物品资料");
    $("name").textContent=item.name;if(Array.from(item.name).length>50)card.dataset.nameDensity="long";document.title=item.name+" · 物品交接卡";
    displaySnapshot(item);
    timeField("issued-at",created_at);
    const end=timeField("expires-at",expires_at);
    if(end){
      const when=document.createElement("time");when.dateTime=end.iso;when.textContent=end.day+" "+end.clock;when.title=end.full;
      $("status").replaceChildren(document.createTextNode("链接有效至 "),when);
    }else $("status").textContent="分享时保存的物品资料";
    $("loading-art").hidden=true;$("details-block").hidden=false;$("bottom").hidden=false;badge("valid","有效链接");
  }catch{showError(false,"未能连接，请检查网络后重新读取。");}
  finally{opening=false;}
}
$("print").addEventListener("click",()=>window.print());$("retry").addEventListener("click",open);
open();

save.addEventListener("click",async()=>{
  if(accountLocked){location.reload();return;}
  if(!token||save.disabled)return;
  save.disabled=true;receive.dataset.save="saving";receive.setAttribute("aria-busy","true");
  $("saved").textContent="正在保存…";
  try{
    const bound=await identify();
    if(!bound){location.assign("/login?next="+encodeURIComponent(location.pathname));return;}
    const r=await fetch("/api/public/"+encodeURIComponent(token)+"/save",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Foliorill-Account-ID":bound},body:"{}",signal:timeout(20000)});
    if(r.status===401){location.assign("/login?next="+encodeURIComponent(location.pathname));return;}
    if(r.status===404){showError(true,"这个链接已失效。请联系分享人获取新的链接。");return;}
    const data=await r.json();if(r.status===409&&data.code==="ACCOUNT_CHANGED"){markChanged();return;}if(!r.ok)throw new Error(data.detail||"未能保存，请重试。");
    if(accountLocked)return;
    if(typeof data.item_id!=="string"||!(/^[a-f0-9]{32}$/.test(data.item_id)))throw Error("未收到完整确认，请重试。");
    $("receive-title").textContent="已存入你的物续笺";
    $("saved").textContent=data.created?"你现在可以在自己的档案中继续补充资料。":"你的物续笺已有这件物品。";
    receive.dataset.save="saved";
    $("my-item").href="/app#item/"+encodeURIComponent(data.item_id);$("my-item").hidden=false;save.hidden=true;$("my-item").focus();
  }catch(e){receive.dataset.save="error";$("saved").textContent=e.message||"未能保存，请检查网络后重试。";save.disabled=false;}
  finally{receive.removeAttribute("aria-busy");}
});
