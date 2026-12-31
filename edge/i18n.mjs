/** Locale preference and problem details. Every response owns its locale. */
import apiCatalogue from "../locales/api.json" with {type:"json"};
import caseCatalogue from "../locales/case.json" with {type:"json"};
import documentsCatalogue from "../locales/documents.json" with {type:"json"};
import componentCatalogue from "../locales/components.json" with {type:"json"};
import recordKinds from "../web/record-kinds.json" with {type:"json"};
const catalogue={...apiCatalogue,...caseCatalogue,...documentsCatalogue,...componentCatalogue};
import aliases from "../app/api_error_codes.json" with {type:"json"};
export const DEFAULT="zh-CN",HEADER="X-Foliorill-Locale";
export function locale(value){
  if(typeof value!=="string"||value.length>40)return null;
  const tag=value.trim().toLowerCase();
  if(["zh","zh-cn","zh-hans","zh-hans-cn","zh-sg"].includes(tag))return DEFAULT;
  if(/^en(?:-[a-z0-9]{1,8})*$/.test(tag))return "en";
  return null;
}
export function acceptLanguage(value){
  if(typeof value!=="string"||value.length>1024)return null;
  const choices=[];
  for(const [index,part] of value.split(",").slice(0,32).entries()){
    const [tag,...params]=part.trim().split(";"),selected=locale(tag);
    if(!selected)continue;
    let quality=1;
    for(const param of params){const q=param.trim();if(q.toLowerCase().startsWith("q=")){const raw=q.slice(2);quality=/^(?:0(?:\.\d{0,3})?|1(?:\.0{0,3})?)$/.test(raw)?Number(raw):0;}}
    if(quality>0)choices.push({quality,index,selected});
  }
  return choices.sort((a,b)=>b.quality-a.quality||a.index-b.index)[0]?.selected||null;
}
export function explicitPageLanguage(request){
  const url=new URL(request.url);
  if(["/app","/account","/import","/backup"].includes(url.pathname)||url.pathname.startsWith("/assets/"))return null;
  const values=url.searchParams.getAll("lang");return values.length===1?locale(values[0]):null;
}
export function pageLanguage(request){
  const cookie=request.headers.get("Cookie")||"";
  const stored=cookie.split(";").map(x=>x.trim()).find(x=>x.startsWith("foliorill_locale="))?.slice("foliorill_locale=".length);
  return explicitPageLanguage(request)||locale(stored)||acceptLanguage(request.headers.get("Accept-Language"))||DEFAULT;
}
export function apiLanguage(request){const explicit=request.headers.has(HEADER);return {lang:locale(request.headers.get(HEADER))||DEFAULT,explicit};}
export function exportLanguage(request){
  const selected=new URL(request.url).searchParams.getAll("lang");
  if(selected.length){if(selected.length!==1||!["zh-CN","en"].includes(selected[0]))throw problem(422,"EXPORT_LANGUAGE_INVALID");return selected[0];}
  return apiLanguage(request).lang;
}
export function message(key,lang=DEFAULT,values={}){
  const template=catalogue[key]?.[lang];
  if(typeof template!=="string")throw Error("Missing message key");
  return template.replace(/\{([a-z_]+)\}/g,(_m,k)=>{
    if(!Object.hasOwn(values,k))throw Error("Missing message placeholder");return String(values[k]);
  });
}
const {keys:kindKeys,aliases:kindAliases}=recordKinds;
export function recordKindLabel(kind,lang=DEFAULT){
  const canonical=Object.hasOwn(kindAliases,kind)?kindAliases[kind]:kind||"记录";
  return Object.hasOwn(kindKeys,canonical)?message(kindKeys[canonical],lang):canonical;
}
const meta=new WeakMap();
function body(problem,lang,explicit){
  const {key,field,row,values}=problem,params={...values};
  if(field)params.field=message("api.field."+field,lang);
  const reason=message("api.error."+key,lang,params);
  const result={detail:row==null?reason:message("api.error.IMPORT_ROW_ERROR",lang,{row,reason})};
  const code=aliases[key]||key;
  if(explicit||code==="ACCOUNT_CHANGED"){
    result.code=code;
    if(field)result.field=field==="event_notes"?"notes":field;
    if(row!=null){result.row=row;result.reason=reason;}
  }
  return result;
}
export function problem(status,key,{headers={},field=null,row=null,...values}={}){
  const data={key,field,row,values};
  const result=Response.json(body(data,DEFAULT,false),{status,headers:{"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff",...headers}});
  meta.set(result,data);
  return result;
}
export function rowProblem(error,row){
  const prior=meta.get(error);
  if(prior)return problem(422,prior.key,{field:prior.field,row,...prior.values});
  return problem(422,"IMPORT_ROW_VALIDATION",{row});
}
export function localize(response,request){
  const data=meta.get(response),{lang,explicit}=apiLanguage(request);
  if(!data||!explicit)return response;
  const headers=new Headers(response.headers);headers.set("Content-Language",lang);headers.delete("Content-Length");
  return Response.json(body(data,lang,true),{status:response.status,headers});
}
