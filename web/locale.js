/** Local presentation language and regional formatting; never mutate stored records. */
import { messages } from "./locales/messages.js";
const LANGUAGES=new Set(["zh-CN","en"]), REGIONS=new Set(["zh-CN","en-US","en-GB"]);
const doc=typeof document!="undefined"?document:null;
const listeners=new Set(),guards=new Set();
export function normalizeLocale(value) {
  if(typeof value!=="string")return "zh-CN";
  const language=value.toLowerCase().trim();
  return language==="en"||language.startsWith("en-")?"en":"zh-CN";
}
const readCookie=name=>{
  if(!doc)return "";
  const entry=doc.cookie.split(";").map(s=>s.trim()).find(s=>s.startsWith(name+"="));
  if(!entry)return "";
  try{return decodeURIComponent(entry.slice(name.length+1));}catch{return "";}
};
function saveCookie(name,value){
  if(!doc)return;
  doc.cookie=name+"="+encodeURIComponent(value)+"; Path=/; Max-Age=31536000; SameSite=Lax"+(location.protocol==="https:"?"; Secure":"");
}
let language=normalizeLocale(doc?.documentElement.lang), explicitRegion=readCookie("foliorill_region");
if(!REGIONS.has(explicitRegion))explicitRegion="";
function defaultRegion(lang){
  if(lang==="zh-CN")return "zh-CN";
  const values=typeof navigator!=="undefined"?navigator.languages||[navigator.language]:[];
  return values.some(value=>String(value).toLowerCase()==="en-gb")?"en-GB":"en-US";
}
export const locale=()=>language;
export const region=()=>explicitRegion||defaultRegion(language);
export const localeHeaders=()=>({"X-Foliorill-Locale":locale()});
export function t(key,args={},useLanguage=locale()) {
  const pair=messages[key],text=pair?.[normalizeLocale(useLanguage)]??pair?.["zh-CN"]??key;
  return text.replace(/\{([A-Za-z0-9_]+)\}/g,(match,name)=>Object.hasOwn(args??{},name)?String(args[name]??""):match);
}
export function tn(key,count,args={},useLanguage=locale()) {
  const variant=new Intl.PluralRules(useLanguage).select(count);
  return t(messages[key+"."+variant]?key+"."+variant:messages[key+".other"]?key+".other":key,{...args,count},useLanguage);
}
export function formatCivilDate(value,fallback=t("common.notSet"),useRegion=region()) {
  const input=String(value??"");
  if(!/^\d{4}-\d\d-\d\d$/.test(input))return fallback;
  const date=new Date(input+"T00:00:00Z");
  if(!Number.isFinite(date.getTime())||date.toISOString().slice(0,10)!==input)return fallback;
  if(useRegion==="zh-CN")return input.replaceAll("-",".");
  return new Intl.DateTimeFormat(useRegion,{year:"numeric",month:"short",day:"numeric",calendar:"gregory",timeZone:"UTC"}).format(date);
}
export function formatAmount(value,currency="CNY",opts={},useRegion=region()) {
  if(value===null||value===undefined||value==="")return "";
  try{return new Intl.NumberFormat(useRegion,{style:"currency",currency,currencyDisplay:useRegion==="zh-CN"?"symbol":"code",maximumFractionDigits:4,...opts}).format(value);}
  catch{return String(value)+" "+currency;}
}
export function currencyName(code,useLanguage=locale()) {
  try{return new Intl.DisplayNames([normalizeLocale(useLanguage)],{type:"currency"}).of(code)||code;}catch{return code;}
}
export function formatInstant(value,opts={},useRegion=region()){
  const date=new Date(value);
  if(!Number.isFinite(date.getTime()))return "";
  return new Intl.DateTimeFormat(useRegion,{year:"numeric",month:"short",day:"numeric",hour:"numeric",minute:"2-digit",...opts}).format(date);
}
// Expiry and creation timestamps are absolute instants. Both ends of a
// handoff use one formatter with the viewer's local clock and explicit offset.
export function timestampParts(value,useRegion=region(),month="long"){
  const parsed=new Date(typeof value==="string"?value:NaN);
  if(!Number.isFinite(parsed.getTime()))return null;
  const day=new Intl.DateTimeFormat(useRegion,{year:"numeric",month,day:"numeric"}).format(parsed);
  const clock=new Intl.DateTimeFormat(useRegion,{hour:"2-digit",minute:"2-digit",...(useRegion==="zh-CN"?{hourCycle:"h23"}:{})}).format(parsed);
  const offset=new Intl.DateTimeFormat("en",{timeZoneName:"shortOffset"}).formatToParts(parsed).find(part=>part.type==="timeZoneName")?.value;
  const zone=offset?.replace(/^GMT/,"UTC");
  const zonedClock=zone?clock+" ("+zone+")":clock;
  return {iso:parsed.toISOString(),day,clock,zone,zonedClock,full:day+" "+zonedClock};
}
export const sortText=(a,b)=>String(a??"").localeCompare(String(b??""),language);
export function onLocaleChange(callback){listeners.add(callback);return()=>listeners.delete(callback);}
export function guardLocaleChange(callback){guards.add(callback);return()=>guards.delete(callback);}
const ATTRIBUTES=new Set(["title","aria-label","aria-description","placeholder","alt","content","aria-valuetext","data-session-label","data-short-label"]);
export function localizeDocument(root=doc){
  if(!root)return;
  const marked=[...(root.matches?.("[data-l10n],[data-l10n-attr]")?[root]:[]),...root.querySelectorAll("[data-l10n],[data-l10n-attr]")];
  for(const node of marked){
    if(node.dataset.l10n&&!node.children.length){const text=t(node.dataset.l10n);if(node.textContent!==text)node.textContent=text;}
    for(const pair of (node.dataset.l10nAttr||"").split(",")){
      const [name,key]=pair.trim().split(":");
      if(ATTRIBUTES.has(name)&&key)node.setAttribute(name,t(key));
    }
  }
}
function syncControls(){
  if(!doc)return;
  for(const node of doc.querySelectorAll("[data-locale-choice],[data-region-choice]")){
    const value=node.dataset.localeChoice,area=node.dataset.regionChoice;
    const active=value?normalizeLocale(value)===language:area===region();
    if(node.tagName==="A")node.setAttribute("aria-current",active?"true":"false");
    else node.setAttribute("aria-pressed",String(active));
  }
  for(const node of doc.querySelectorAll("[data-locale-select]"))node.value=language;
  for(const node of doc.querySelectorAll("[data-region-select]"))node.value=region();
}
let feedbackTimer;
function feedback(message){
  if(!doc?.body)return;
  let node=doc.querySelector("#locale-feedback");
  if(!node){node=doc.createElement("div");node.id="locale-feedback";node.className="locale-feedback";node.setAttribute("role","status");node.setAttribute("aria-live","polite");doc.body.append(node);}
  clearTimeout(feedbackTimer);node.textContent=message;node.hidden=false;
  feedbackTimer=setTimeout(()=>{node.hidden=true;},6000);
}
function change(nextLanguage,nextRegion,kind){
  const previousLocale=language,previousRegion=region();
  const resolvedRegion=nextRegion||defaultRegion(nextLanguage);
  if(nextLanguage===language&&resolvedRegion===previousRegion&&kind!=="region"){saveCookie("foliorill_locale",language);syncControls();return true;}
  const change={locale:nextLanguage,region:resolvedRegion,previousLocale,previousRegion,kind};
  for(const guard of guards){
    const result=guard(change);
    if(result===false||typeof result==="string"&&result){feedback(typeof result==="string"?result:t("common.changeBlocked"));syncControls();return false;}
  }
  language=nextLanguage;explicitRegion=nextRegion;
  saveCookie("foliorill_locale",language);
  if(kind==="region")saveCookie("foliorill_region",explicitRegion);
  if(doc)doc.documentElement.lang=language;
  localizeDocument();syncControls();
  if(doc&&kind==="language"&&(["/","/guide","/demo","/login","/register"].includes(location.pathname)||/^\/p\/[A-Za-z0-9_-]{32}$/.test(location.pathname)||doc.body?.dataset.pageKind==="not-found")){
    const url=new URL(location.href);url.searchParams.set("lang",language);history.replaceState(history.state,"",url);
  }
  for(const callback of listeners)callback(change);
  return true;
}
export function setLocale(value){return LANGUAGES.has(value)?change(value,explicitRegion,"language"):false;}
export function setRegion(value){return REGIONS.has(value)?change(language,value,"region"):false;}
if(doc){
  doc.addEventListener("click",event=>{
    const control=event.target.closest?.("[data-locale-choice],[data-region-choice]");
    if(!control||event.defaultPrevented||event.button!==0||event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;
    event.preventDefault();control.dataset.localeChoice?setLocale(control.dataset.localeChoice):setRegion(control.dataset.regionChoice);
  });
  doc.addEventListener("change",event=>{
    const node=event.target;
    if(node.matches?.("[data-locale-select]"))setLocale(node.value);
    else if(node.matches?.("[data-region-select]"))setRegion(node.value);
  });
  const start=()=>{localizeDocument();syncControls();};
  if(doc.readyState==="loading")doc.addEventListener("DOMContentLoaded",start,{once:true});else start();
}
