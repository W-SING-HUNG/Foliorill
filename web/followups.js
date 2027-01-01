// Planned, one-time follow-ups are separate from completed service history.
import {t,locale,region,formatCivilDate,tn} from "./locale.js";
import {localDay,days} from "./collection-model.js";
import {recordKindLabel,recordSearchState,mountRecordSearch} from "./event-search.js";
import {relationshipPicker} from "./relationship-view.js";
import {esc} from "./showcase/files.js";
import {canonicalText,canonicalTextValid} from "./portable-values.js";
const h=(key,args={})=>esc(t("actions."+key,args));
const validId=id=>typeof id==="string"&&/^[0-9a-f]{32}$/.test(id);
const civil=value=>typeof value==="string"&&value>="1900-01-01"&&value<="9998-12-31"&&days(value,"2000-01-01")!==null;
const text=(value,max)=>typeof value==="string"&&value.length>0&&Array.from(value).length<=max;
export function normalizeActionText(value,limit,multiline=false){
  if(typeof value!=="string")return null;
  const normalized=canonicalText(value);
  return canonicalTextValid(normalized,limit,multiline)?normalized:null;
}
const canonicalTitle=value=>text(value,160)&&normalizeActionText(value,160)===value;
const int=(value,max)=>Number.isSafeInteger(value)&&value>=0&&value<=max;
export const exactKeys=(value,keys)=>Boolean(value&&typeof value==="object"&&!Array.isArray(value)&&Object.keys(value).length===keys.length&&keys.every(k=>Object.hasOwn(value,k)));
export function validActionRevision(value){
  // Existing private archives have always accepted exact UTC RFC stamps
  // with optional microseconds and the equivalent +00:00 spelling.
  if(typeof value!=="string"||!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(value))return false;
  const stamp=new Date(value);return Number(value.slice(0,4))>=1&&Number.isFinite(stamp.getTime())&&stamp.toISOString().slice(0,19)===value.slice(0,19);
}
const actionFields=["id","title","due_on","status","source_event_id","completion_event_id","completed_on","cancelled_on"];
const byDue=(a,b)=>a.due_on.localeCompare(b.due_on)||a.id.localeCompare(b.id);
const ACTIVE_WINDOWS=["all","overdue","today","upcoming"];
const PAGE=50,DETAIL_PAGE=6,MAX=5000;
const tone=(action,today=localDay())=>action.status&&action.status!=="open"?"ended":days(action.due_on,today)<0?"overdue":days(action.due_on,today)===0?"today":"upcoming";
const eventAt=(item,id)=>item?.events?.find(event=>event.id===id);
export function actionDetailResponse(item){
  if(!validId(item?.id)||!validActionRevision(item?.updated_at)||!Array.isArray(item?.actions)||item.actions.length>500||!Array.isArray(item.events)||item.events.length>500)return false;
  const events=new Set(item.events.map(e=>e?.id)),ids=new Set();
  if(events.size!==item.events.length||![...events].every(validId))return false;
  const link=value=>value===null||validId(value)&&events.has(value);
  let prior=null;
  for(const a of item.actions){
    if(!exactKeys(a,actionFields)||!validId(a.id)||ids.has(a.id)||!canonicalTitle(a.title)||!civil(a.due_on)||
      !link(a.source_event_id)||!link(a.completion_event_id)||!["open","completed","cancelled"].includes(a.status))return false;
    if(a.status==="open"&&(a.completed_on!==null||a.cancelled_on!==null||a.completion_event_id!==null)||
      a.status==="completed"&&(!civil(a.completed_on)||a.cancelled_on!==null)||
      a.status==="cancelled"&&(!civil(a.cancelled_on)||a.completed_on!==null||a.completion_event_id!==null))return false;
    if(prior&&byDue(prior,a)>0)return false;
    prior=a;ids.add(a.id);
  }
  return true;
}
export function actionPageResponse(reply,{window="all",offset=0,limit=PAGE,today=localDay()}={}){
  if(!exactKeys(reply,["actions","total","counts","next_offset"])||!Array.isArray(reply.actions)||reply.actions.length>limit||!int(reply.total,MAX)||!exactKeys(reply.counts,["overdue","today","upcoming"])||
    !ACTIVE_WINDOWS.slice(1).every(key=>int(reply.counts[key],MAX)))return null;
  const total=Object.values(pickCounts(reply.counts)).reduce((a,b)=>a+b,0);
  if(total>MAX||reply.total!==(window==="all"?total:reply.counts[window])||
    reply.actions.length!==Math.max(0,Math.min(limit,reply.total-offset)))return null;
  const expected=offset+reply.actions.length<reply.total&&reply.actions.length?offset+reply.actions.length:null;
  if(reply.next_offset!==expected)return null;
  let prior=null;const seen=new Set();
  for(const a of reply.actions){
    if(!exactKeys(a,["id","title","due_on","item"])||!validId(a.id)||seen.has(a.id)||!canonicalTitle(a.title)||!civil(a.due_on)||
      !exactKeys(a.item,["id","name","updated_at"])||!validId(a.item.id)||!text(a.item.name,160)||!validActionRevision(a.item.updated_at)||
      window!=="all"&&tone(a,today)!==window||prior&&byDue(prior,a)>0)return null;
    seen.add(a.id);prior=a;
  }
  return {actions:reply.actions,total:reply.total,counts:pickCounts(reply.counts),next_offset:reply.next_offset,window,offset,today};
}
function pickCounts(value){return {overdue:value.overdue,today:value.today,upcoming:value.upcoming};}
export const actionEndpoint=({today=localDay(),window="all",offset=0,limit=PAGE}={})=>
  "/api/items/next-actions?"+new URLSearchParams({today,window,offset:String(offset),limit:String(limit)});
export function actionSummaryMarkup(snapshot,unavailable=false,pending=false){
  if(pending&&!snapshot)return '<div class="fa-summary fa-summary-loading" role="status"><span class="fa-summary-name">'+h("loading")+'</span><span class="fa-refresh-indicator" data-busy="true" aria-hidden="true"></span></div>';
  if(!snapshot||unavailable&&!Object.values(snapshot.counts).some(Boolean))return unavailable?'<button type="button" class="fa-summary fa-unavailable" data-action-summary-retry><span class="fa-summary-name">'+h("unavailable")+'</span><span>'+h("retry")+'</span></button>':"";
  const c=snapshot.counts,n=c.overdue+c.today+c.upcoming;
  if(!n&&!unavailable)return "";
  return '<button type="button" data-action-overview class="fa-summary"><span class="fa-summary-name">'+h("summary",{count:n})+'</span><span class="fa-summary-counts"><strong class="fa-urgent">'+h("countOverdue",{count:c.overdue})+'</strong><span>'+h("countToday",{count:c.today})+'</span><span>'+h("countUpcoming",{count:c.upcoming})+'</span></span>'+
    (unavailable?'<span class="fa-summary-stale">'+h("notSynced")+'</span>':"")+'<span class="fa-summary-arrow" aria-hidden="true"></span></button>';
}
export function actionModeTabs(active){
  return '<div class="fa-views" role="group" aria-label="'+h("dateContent")+'">'+["deadlines","actions"].map(key=>'<button type="button" class="fa-tab" data-action-mode="'+key+'" aria-pressed="'+String((key==="actions")===active)+'">'+h(key==="actions"?"title":"deadlines")+'</button>').join("")+'</div>';
}
function statusText(a,today=localDay()){
  if(a.status==="completed"||a.status==="cancelled")return t("actions."+a.status);
  const d=days(a.due_on,today);
  return d<0?tn("actions.overdueDays",-d):d===0?t("actions.today"):tn("actions.futureDays",d);
}
const badge=(a,today=localDay())=>'<span class="fa-state" data-tone="'+tone(a,today)+'">'+esc(statusText(a,today))+'</span>';
function dateTile(day){
  const d=new Date(day+"T00:00:00Z"),month=region()==="zh-CN"?t("app.month",{count:Number(day.slice(5,7))}):new Intl.DateTimeFormat(region(),{month:"short",timeZone:"UTC"}).format(d);
  return '<span class="date-tile"><small>'+esc(month)+'</small><b>'+esc(day.slice(-2))+'</b></span>';
}
function listRow(a,today){
  return '<a class="fa-list-row" data-action-list-row="'+esc(a.id)+'" data-term="'+esc(a.id)+'" href="#item/'+encodeURIComponent(a.item.id)+'">'+dateTile(a.due_on)+
    '<span class="fa-list-main"><strong>'+esc(a.title)+'</strong><small>'+esc(a.item.name)+" · "+esc(formatCivilDate(a.due_on,a.due_on))+'</small></span>'+badge(a,today)+'<span class="fa-list-go" aria-hidden="true"></span></a>';
}
export function actionBrowseMarkup(state){
  const s=state.snapshot,window=state.window||"all",busy=state.busy;
  const header='<header class="fa-list-heading"><h2 tabindex="-1">'+h("openTitle")+'</h2><span class="fa-list-context">'+h("allActive")+'</span></header><p class="fa-list-context">'+h("dateExplanation")+'</p>';
  const filters='<div class="fa-windows" role="group" aria-label="'+h("window")+'">'+ACTIVE_WINDOWS.map(key=>'<button type="button" class="fa-window" data-action-window="'+key+'" aria-pressed="'+String(key===window)+'">'+h(key)+'</button>').join("")+'</div>';
  const shown=s?.window===window;
  const body=shown?(s.actions.length?'<div class="fa-list">'+s.actions.map(a=>listRow(a,s.today)).join("")+'</div>':'<p class="fa-list-context">'+h("noOpen")+'</p>'):"";
  const range=shown?'<p role="status" class="fa-list-context fa-status-line"><span>'+h("range",{start:s.actions.length?s.offset+1:0,end:s.offset+s.actions.length,total:s.total})+'</span><span class="fa-refresh-indicator" data-busy="'+String(!!busy)+'"'+(busy?' role="img" aria-label="'+h("loading")+'"':' aria-hidden="true"')+'></span></p>':"";
  const status=range+(state.error?'<p role="status" class="fa-error">'+h(shown?"notSynced":"unavailable")+'</p><button type="button" class="btn fa-btn" data-action-retry>'+h("retry")+'</button>':busy&&!shown?'<p role="status" class="fa-list-context">'+h("loading")+'</p>':"");
  const pages=shown&&(s.offset>0||s.next_offset!==null)?'<div class="fa-controls fa-browse-pages"><button type="button" class="btn fa-btn" data-action-page="'+Math.max(0,s.offset-PAGE)+'"'+(!s.offset||busy?" disabled":"")+'>'+h("previous")+'</button><button type="button" class="btn fa-btn" data-action-page="'+(s.next_offset??s.offset)+'"'+(s.next_offset===null||busy?" disabled":"")+'>'+h("next")+'</button></div>':"";
  return '<section id="action-results" aria-busy="'+String(!!busy)+'">'+header+filters+'<div data-action-status>'+status+'</div><div data-action-list-content>'+body+'</div><div data-action-page-controls>'+pages+'</div></section>';
}
const b=(key,attrs,primary=false)=>'<button type="button" class="btn fa-btn'+(primary?' btn-primary':'')+'" '+attrs+'>'+h(key)+'</button>';
const srcButton=(event,aid,role)=>event?'<button type="button" class="fa-source" data-action-view-event="'+esc(event.id)+'" data-action-source-role="'+role+'" data-action-owner="'+esc(aid)+'"><span>'+h(role==="source"?"sourceRecord":"completionRecord")+' · '+esc(event.title)+'</span></button>':"";
function detailRow(item,a,state){
  const ended=a.status!=="open",open=state.expanded.has(a.id),resolved=a.completed_on||a.cancelled_on;
  return '<details class="fa-record" data-action-entry="'+esc(a.id)+'" data-record-entry="'+esc(a.id)+'" data-record-entry-type="action"'+(open?" open":"")+'><summary><span class="fa-record-copy"><strong>'+esc(a.title)+'</strong><small>'+esc(formatCivilDate(a.due_on,a.due_on))+
    (resolved?' · '+h(a.status==="completed"?"completedDate":"cancelledDate",{date:formatCivilDate(resolved,resolved)}):"")+'</small>'+badge(a)+'</span></summary><div class="fa-record-body">'+
    srcButton(eventAt(item,a.source_event_id),a.id,"source")+srcButton(eventAt(item,a.completion_event_id),a.id,"result")+
    '<div class="fa-controls">'+(ended?b("reopen",'data-act="action-reopen" data-id="'+esc(a.id)+'"')+b("remove",'data-act="action-remove" data-id="'+esc(a.id)+'"'):b("complete",'data-act="action-complete" data-id="'+esc(a.id)+'"',true)+b("edit",'data-act="action-edit" data-id="'+esc(a.id)+'"')+b("cancel",'data-act="action-cancel" data-id="'+esc(a.id)+'"'))+'</div></div></details>';
}
export const actionDetailState=()=>({query:"",source:null,openPage:0,closedPage:0,expanded:new Set(),closedOpen:false});
const norm=value=>String(value??"").normalize("NFKC").toLocaleLowerCase();
function actionDetailRows(item,state,ended){
  const terms=norm(state.query).trim().split(/\s+/).filter(Boolean);
  return (item.actions||[]).filter(a=>(a.status!=="open")===ended&&(!state.source||a.source_event_id===state.source||a.completion_event_id===state.source)&&
    terms.every(term=>[a.title,a.due_on,eventAt(item,a.source_event_id)?.title,eventAt(item,a.completion_event_id)?.title].some(value=>norm(value).includes(term))));
}
export function locateDetailAction(item,state,id,{keepSource=false}={}){
  const a=item.actions?.find(a=>a.id===id);
  if(!a)return false;
  state.query="";if(!keepSource)state.source=null;
  const ended=a.status!=="open",index=actionDetailRows(item,state,ended).findIndex(row=>row.id===id);
  if(index<0)return false;
  state[ended?"closedPage":"openPage"]=Math.floor(index/DETAIL_PAGE);
  if(ended)state.closedOpen=true;
  state.expanded.add(id);
  return true;
}
function detailGroup(item,state,ended){
  const list=actionDetailRows(item,state,ended),key=ended?"closedPage":"openPage",page=Math.max(0,Math.min(Math.max(0,Math.ceil(list.length/DETAIL_PAGE)-1),state[key]));
  const start=page*DETAIL_PAGE;
  return (list.length?list.slice(start,start+DETAIL_PAGE).map(a=>detailRow(item,a,state)).join(""):'<p class="fa-section-note">'+h("noMatching")+'</p>')+
    (list.length>DETAIL_PAGE?'<p class="fa-section-note" role="status">'+h("range",{start:start+1,end:Math.min(start+DETAIL_PAGE,list.length),total:list.length})+'</p><div class="fa-controls"><button type="button" class="btn fa-btn" data-action-detail-page="'+(page-1)+'" data-action-detail-group="'+key+'"'+(!page?" disabled":"")+'>'+h("previous")+'</button><button type="button" class="btn fa-btn" data-action-detail-page="'+(page+1)+'" data-action-detail-group="'+key+'"'+(start+DETAIL_PAGE>=list.length?" disabled":"")+'>'+h("next")+'</button></div>':"");
}
export function actionDetailMarkup(item,state){
  const all=item.actions||[],open=all.filter(a=>a.status==="open").length,closed=all.length-open;
  const ids=new Set(all.map(a=>a.id));for(const id of state.expanded)if(!ids.has(id))state.expanded.delete(id);
  if(!all.length)return "";
  if(state.source&&!eventAt(item,state.source))state.source=null;
  const source=eventAt(item,state.source),searchable=all.length>DETAIL_PAGE||!!state.query;
  return '<section class="fa-section" id="item-actions" aria-labelledby="item-actions-heading"><div class="fa-section-head"><h3 id="item-actions-heading" tabindex="-1">'+h("itemTitle",{count:open})+'</h3></div>'+
    (item.archived_at?'<p class="fa-section-note">'+h("archivedNote")+'</p>':"")+
    (source?'<div class="fa-return-banner"><p>'+h("sourceFilter",{title:source.title})+'</p>'+b("returnToRecord","data-action-return-history")+b("showAll","data-action-detail-all")+'</div>':"")+
    (searchable?'<label class="fa-detail-search"><span>'+h("find")+'</span><input type="search" id="action-detail-search" maxlength="180" value="'+esc(state.query)+'" placeholder="'+h("findHint")+'"></label>':"")+
    '<div class="fa-item-group" data-action-detail-open>'+detailGroup(item,state,false)+'</div>'+
    (closed?'<details class="fa-ended" data-action-ended'+(state.closedOpen?" open":"")+'><summary>'+h("resolved",{count:closed})+'</summary><div class="fa-item-group" data-action-detail-closed>'+detailGroup(item,state,true)+'</div></details>':"")+'</section>';
}
export function captureActionDisclosures(root,state){
  for(const node of root.querySelectorAll("[data-action-entry]")){if(node.open)state.expanded.add(node.dataset.actionEntry);else state.expanded.delete(node.dataset.actionEntry);}
  const closed=root.querySelector("[data-action-ended]");if(closed)state.closedOpen=closed.open;
}
export function actionDetailGroupMarkup(item,state,ended){return detailGroup(item,state,ended);}
const field=(label,html)=>'<label class="field"><span>'+label+'</span>'+html+'</label>';
const input=(name,value="",attrs="")=>'<input name="'+name+'" value="'+esc(value)+'" '+attrs+'>';
function actionRecordPicker(item,purpose,id){
  return '<fieldset class="fa-choice-field" data-action-record-choice="'+purpose+'"><legend>'+h(purpose==="source"?"sourceOptional":"chooseResult")+'</legend><input type="hidden" name="'+purpose+'_event_id" value="'+esc(id||"")+'">'+
    (purpose==="source"?b("noSource","data-action-clear-source"):"")+'<p class="fa-context" data-action-record-current role="status"></p><div data-action-record-search></div></fieldset>';
}
const resultOption=(value,title,help,checked=false)=>'<label class="fa-radio"><input type="radio" name="result_mode" value="'+value+'"'+(checked?" checked":"")+'><span><strong>'+h(title)+'</strong><small>'+h(help)+'</small></span></label>';
const kinds=()=>["购入","保养","维修","售后","转手","其他"].map(k=>'<option value="'+esc(k)+'"'+(k==="其他"?" selected":"")+'>'+esc(recordKindLabel(k))+'</option>').join("");
export function actionFormMarkup(mode,item,a,sourceId,withLinks){
  const plan=mode==="create"||mode==="edit",title=mode==="create"?"plan":mode==="edit"?"editTitle":mode==="complete"?"completeTitle":mode==="cancel"?"cancelTitle":mode==="reopen"?"reopenTitle":"removeTitle";
  let body="",submit=plan?"savePlan":mode==="complete"?"confirmComplete":mode==="cancel"?"confirmCancel":mode==="reopen"?"reopen":"remove";
  if(plan){
    body=field(h("titleField")+' <span aria-hidden="true">*</span>',input("title",a?.title||"",'required autofocus placeholder="'+h("titleHint")+'"'))+
      field(h("dueField")+' <span aria-hidden="true">*</span>',input("due_on",a?.due_on||"",'required type="date"'))+
      '<p class="fa-context" data-action-source-summary role="status"></p><details class="fa-record fa-form-source"><summary>'+h("sourceOptional")+'</summary><div class="fa-record-body">'+actionRecordPicker(item,"source",sourceId)+'</div></details><p class="hint">'+h("planHint")+'</p>';
  }else{
    body='<p class="fa-context"><strong>'+esc(a.title)+'</strong><br>'+h("plannedFor",{date:formatCivilDate(a.due_on,a.due_on)})+'</p>';
    if(mode==="complete"){
      body+=field(h("completedOn")+' <span aria-hidden="true">*</span>',input("completed_on",localDay(),'required type="date" max="'+localDay()+'"'))+
        '<fieldset class="fa-choice-field"><legend>'+h("resultOptional")+'</legend>'+resultOption("only","only","onlyHint",true)+resultOption("existing","existing","existingHint")+resultOption("new","newRecord","newHint")+
        '<div class="fa-result-fields" data-action-result="existing" hidden>'+actionRecordPicker(item,"completion",null)+'</div>'+
        '<div class="fa-result-fields" data-action-result="new" hidden>'+field(h("actualTitle")+' <span aria-hidden="true">*</span>',input("result_title",a.title))+
        field(h("kind"),'<select name="result_kind">'+kinds()+'</select>')+field(h("outcome"),'<textarea name="result_notes" rows="4"></textarea>')+
        (withLinks?relationshipPicker(item,null):"")+'</div></fieldset>';
    }else if(mode==="cancel")body+=field(h("cancelledOn")+' <span aria-hidden="true">*</span>',input("cancelled_on",localDay(),'required type="date" max="'+localDay()+'"'))+'<p class="hint">'+h("cancelHint")+'</p>';
    else body+='<p class="hint">'+h(mode==="reopen"?"reopenHint":"removeHint")+'</p>';
  }
  return {title:t("actions."+title),body,submit:t("actions."+submit),danger:mode==="remove"};
}
export function mountActionForm(form,item,{locked=()=>false}={}){
  const choices=[];
  for(const root of form.querySelectorAll("[data-action-record-choice]")){
    const purpose=root.dataset.actionRecordChoice,hidden=root.querySelector('input[type="hidden"]'),current=root.querySelector("[data-action-record-current]"),search=root.querySelector("[data-action-record-search]");
    let selected=hidden.value||"",known=new Map((item.events||[]).map(ev=>[ev.id,ev])),browse;
    const label=()=>selected?(eventAt(item,selected)?h("chosenRecord",{title:eventAt(item,selected).title}):h("missingRecord",{title:known.get(selected)?.title||t("actions.sourceRecord")})):h(purpose==="source"?"noSource":"selectResult");
    function sync(){
      hidden.value=selected;
      const missing=Boolean(selected&&!eventAt(item,selected));
      for(const node of [current,purpose==="source"?form.querySelector("[data-action-source-summary]"):null].filter(Boolean)){
        node.innerHTML=label();node.classList.toggle("fa-error",missing);
      }
      for(const input of search.querySelectorAll('input[type=search]'))input.setAttribute("form","action-lookup-only");
    }
    const records=()=>item.events||[];
    const renderRows=rows=>rows.length?rows.map(ev=>'<label class="fa-radio"><input type="radio" name="action_'+purpose+'_choice" value="'+esc(ev.id)+'"'+(selected===ev.id?" checked":"")+'><span><strong>'+esc(ev.title)+'</strong><small>'+esc(formatCivilDate(ev.date,ev.date)+" · "+recordKindLabel(ev.kind))+'</small></span></label>').join(""):'<p class="fa-section-note">'+h("noRecords")+'</p>';
    browse=mountRecordSearch(search,{records:records(),state:recordSearchState(),selected:()=>new Set(selected?[selected]:[]),renderRows,locked});
    root.addEventListener("change",event=>{
      if(event.target.name!=="action_"+purpose+"_choice")return;
      selected=event.target.value;sync();browse.updateSelection();
    });
    root.querySelector("[data-action-clear-source]")?.addEventListener("click",()=>{
      if(locked())return;
      selected="";sync();root.querySelectorAll("input[type=radio]").forEach(el=>el.checked=false);browse.updateSelection();hidden.dispatchEvent(new Event("change",{bubbles:true}));
    });
    search.addEventListener("keydown",event=>{if(event.target.matches('input[type=search]')&&event.key==="Enter"&&!event.isComposing)event.preventDefault();});
    sync();
    choices.push({purpose,refresh(fresh){item=fresh;for(const ev of item.events||[])known.set(ev.id,ev);browse.updateRecords(records());sync();},get value(){return selected;},get missing(){return Boolean(selected&&!eventAt(item,selected));}});
  }
  const modes=form.querySelectorAll("[data-action-result]");
  const updateModes=()=>{
    const choice=form.querySelector('input[name="result_mode"]:checked')?.value||"only";
    for(const section of modes){
      const visible=section.dataset.actionResult===choice;section.hidden=!visible;
      for(const input of section.querySelectorAll('input,textarea,select')){
        if(!visible){if(!input.disabled){input.dataset.actionHiddenDisabled="true";input.disabled=true;}}
        else if(input.dataset.actionHiddenDisabled){delete input.dataset.actionHiddenDisabled;input.disabled=false;}
      }
      const title=section.querySelector('[name="result_title"]');if(title)title.required=visible;
    }
    return choice;
  };
  if(modes.length){updateModes();form.addEventListener("change",event=>{if(event.target.name==="result_mode")updateModes();});}
  return {selected(purpose){return choices.find(x=>x.purpose===purpose)?.value||null;},missing(purpose){return choices.find(x=>x.purpose===purpose)?.missing||false;},
    mode(){return form.querySelector('input[name="result_mode"]:checked')?.value||"only";},
    refresh(fresh){item=fresh;for(const c of choices)c.refresh(fresh);if(modes.length)updateModes();}};
}
