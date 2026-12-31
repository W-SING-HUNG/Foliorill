import * as motion from "./public-motion.js";
import {mountSampleKit} from "./showcase/service-sample.js";
import {makeZip,csvCell,esc,simpleDoc} from "./showcase/files.js";
import {t, tn, region, formatCivilDate, formatAmount, onLocaleChange, guardLocaleChange} from "./locale.js";
const $=(q)=>document.querySelector(q),$$=(q)=>[...document.querySelectorAll(q)];
const itemName=()=>t("public.sample.item");
const rawFields={category:["分类","数码电子"],brand:["品牌","拾光"],model:["型号","F35-S"],purchased_on:["购买日期","2026-09-12"],warranty_until:["保修截止","2028-09-11"]};
const fieldKeys={category:"public.field.category",brand:"public.field.brand",model:"public.field.model",purchased_on:"public.field.purchaseDate",warranty_until:"public.field.warranty"};
const sampleDate=value=>region()==="zh-CN"?value:formatCivilDate(value);
const fieldValue=k=>k==="category"?t("public.sample.category"):k==="brand"?t("public.sample.brand"):k.endsWith("_on")||k.endsWith("_until")?sampleDate(rawFields[k][1]):rawFields[k][1];
const fieldRow=k=>[t(fieldKeys[k]),fieldValue(k)];
const kindKeys={"维修":"public.kind.repair","保养":"public.kind.maintenance","联系商家":"public.kind.contact","退换":"public.kind.return","其他":"public.kind.other","购买":"public.kind.purchase"};
const initialEvents=[{date:"2026-10-03",kind:"保养",title:"清洁镜头，更换腕带",notes:"镜头和取景窗已清洁，原装腕带放回盒内。"},{date:"2026-09-12",kind:"购买",title:"购入相机",notes:"在山间器物店购买，收据已保存。"}];
const receiptUrl="/assets/showcase/field35-receipt.png";
let events=initialEvents.map(e=>({...e})),timer,changed=false;
const el=(tag,text,klass)=>{const e=document.createElement(tag);if(text!=null)e.textContent=text;if(klass)e.className=klass;return e;};
const localDate=()=>{const d=new Date();return d.getFullYear()+"-"+String(d.getMonth()+1).padStart(2,"0")+"-"+String(d.getDate()).padStart(2,"0");};
const selectable=()=>$$(".field-choice input:checked").map(c=>c.value).filter(k=>Object.hasOwn(rawFields,k));
const rawEventOrder=()=>events.map((e,i)=>({...e,i})).sort((a,b)=>a.date===b.date?b.i-a.i:b.date.localeCompare(a.date));
const orderEvents=()=>rawEventOrder().map(e=>e.i<2?{...e,kind:t(kindKeys[e.kind]),title:t(e.i===0?"public.sample.maintenanceTitle":"public.sample.purchaseTitle"),notes:t(e.i===0?"public.sample.maintenanceNotes":"public.sample.purchaseNotes")}:{...e,kind:t(kindKeys[e.kind])});
const eventCount=()=>tn("public.demo.eventCount",events.length);
const updateReceiptVerb=()=>{$("#receipt-verb").textContent=$("#receipt").hidden?t("public.receipt.show"):t("public.receipt.hide");};
const alertMsg=text=>{window.clearTimeout(timer);$("#toast").textContent=text;timer=window.setTimeout(()=>{$("#toast").textContent="";},3500);};
const dl=rows=>"<dl>"+rows.map(([field,val])=>"<dt>"+esc(field)+"</dt><dd>"+esc(val)+"</dd>").join("")+"</dl>";
function download(name,data,type){const blob=data instanceof Blob?data:new Blob([data],{type});const url=URL.createObjectURL(blob),link=el("a");link.href=url;link.download=name;document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),60000);}
function renderTimeline(added=null){
  const target=$("#timeline"),active=new Map([...target.children].map(row=>[Number(row.dataset.eventIndex),row])),keep=new Set();
  orderEvents().forEach((event,index)=>{
    let row=active.get(event.i);
    if(!row){row=el("li");row.dataset.eventIndex=String(event.i);row.append(el("time"),el("span","","kind"),el("h4"));}
    row.children[0].textContent=formatCivilDate(event.date);row.children[0].dateTime=event.date;
    row.children[1].textContent=event.kind;row.children[2].textContent=event.title;
    const note=row.querySelector('p');if(event.notes){if(note)note.textContent=event.notes;else row.append(el('p',event.notes));}else if(note)note.remove();
    if(target.children[index]!==row)target.insertBefore(row,target.children[index]||null);
    keep.add(event.i);
  });
  for(const [id,row] of active)if(!keep.has(id)){motion.cancel(row);row.remove();}
  $("#event-count").textContent=eventCount();
  if(added!==null){
    const inserted=[...target.children].find(row=>Number(row.dataset.eventIndex)===added);
    // Highlight precisely the saved row, including when another event shares its title.
    motion.play(inserted,[{backgroundColor:'#e2eccf'},{backgroundColor:'rgba(226,236,207,0)'}],{duration:580});
    motion.play(inserted?.querySelector('time'),[{transform:'scale(.96)'},{transform:'scale(1)'}],{duration:370,easing:'spring',spring:{visualDuration:.29,bounce:.11}});
  }
}
function renderPass(animate=false){
  const target=$("#pass-fields"),before=new Map([...target.children].map(node=>[node.dataset.field,node]));

  const next=selectable(),nodes=[];$("#selected-count").textContent=tn("public.demo.selectedCount",next.length);$("#preview-name-only").hidden=next.length!==0;
  for(const k of next){
    let row=before.get(k);
    if(!row){row=el("div");row.dataset.field=k;row.append(el("dt"),el("dd"));}
    const [name,value]=fieldRow(k);row.children[0].textContent=name;row.children[1].textContent=value;
    nodes.push(row);
    if(target.children[nodes.length-1]!==row)target.insertBefore(row,target.children[nodes.length-1]||null);
  }
  [...target.children].forEach(row=>{if(!next.includes(row.dataset.field)){motion.cancel(row);row.remove();}});
  if(animate){
    for(const row of nodes)if(!before.has(row.dataset.field)){
      motion.play(row,[{backgroundColor:'#e2eccf'},{backgroundColor:'rgba(226,236,207,0)'}],{duration:520});
      motion.play(row.querySelector('dd'),[{transform:'translateX(3px)'},{transform:'translateX(0)'}],{duration:360,easing:'spring',spring:{visualDuration:.27,bounce:.1}});
    }
    motion.play($('#selected-count'),[{transform:'scale(.95)'},{transform:'scale(1)'}],{duration:360,easing:'spring',spring:{visualDuration:.28,bounce:.1}});
    motion.play($('.preview-mark'),[{transform:'scale(.94)'},{transform:'scale(1)'}],{duration:400,easing:'spring',spring:{visualDuration:.3,bounce:.09}});
  }
}
$("#show-sample-preview").addEventListener("click",()=>{
  const preview=$("#sample-sheet-preview");
  preview.focus({preventScroll:true});
  preview.scrollIntoView({block:"start",behavior:motion.reduced()?"instant":"smooth"});
});
const sampleKit=mountSampleKit({getEvents:orderEvents,receiptUrl,alertMsg,download,onChange:()=>{changed=true;}});
const views=["record","history","service-kit","handoff"];
let shown=null;
function showView(id,focus=false,setUrl=true){
  if(!views.includes(id))id="record";
  const previous=shown,changed=shown!==id;shown=id;
  if(changed&&previous)motion.cancelWithin($("#panel-"+previous));
  if(changed){window.clearTimeout(timer);$("#toast").textContent="";}
  for(const v of views){const active=v===id,tab=$("#tab-"+v);tab.setAttribute("aria-selected",String(active));tab.tabIndex=active?0:-1;$("#panel-"+v).hidden=!active;}
  if(id==="service-kit")sampleKit.refresh();
  if(setUrl){const url=new URL(location.href);url.hash="";if(id==="record")url.searchParams.delete("view");else url.searchParams.set("view",id);history.replaceState(null,"",url);}
  motion.indicator($(".workspace-tabs"),$("#tab-"+id));
  if(changed&&previous){
    const panel=$("#panel-"+id),direction=views.indexOf(id)>views.indexOf(previous)?1:-1;
    const parts=[...panel.querySelectorAll(':scope>.panel-eyebrow,:scope>h2,:scope>.panel-desc')],delay=motion.stagger(25);
    parts.forEach((part,i)=>motion.play(part,[{transform:`translateX(${direction*4}px)`,opacity:.9},{transform:'translateX(0)',opacity:1}],{duration:300,delay:delay(i,parts.length),easing:'spring',spring:{visualDuration:.24,bounce:0}}));
  }
  if(focus)$("#tab-"+id).focus();
}
$$("[role=tab][data-view]").forEach((btn,i)=>{btn.addEventListener("click",()=>showView(btn.dataset.view));btn.addEventListener("keydown",e=>{const target=e.key==="ArrowRight"?(i+1)%views.length:e.key==="ArrowLeft"?(i+views.length-1)%views.length:e.key==="Home"?0:e.key==="End"?views.length-1:-1;if(target>=0){e.preventDefault();showView(views[target],true);}});});
$$("[data-open]").forEach(b=>b.addEventListener("click",()=>showView(b.dataset.open,true)));
$("#receipt-toggle").addEventListener("click",()=>{const box=$("#receipt");box.hidden=!box.hidden;$("#receipt-toggle").setAttribute("aria-expanded",String(!box.hidden));updateReceiptVerb();if(!box.hidden){motion.play(box.querySelector('img'),[{transform:'translateY(5px) scale(.985)',opacity:.95},{transform:'translateY(0) scale(1)',opacity:1}],{duration:400,easing:'spring',spring:{visualDuration:.31,bounce:0}});motion.play($('.receipt-icon'),[{transform:'scale(.92)'},{transform:'scale(1)'}],{duration:350,easing:'spring',spring:{visualDuration:.28,bounce:.12}});}else motion.cancelWithin(box);});
$("#save-receipt").addEventListener("click",()=>{const link=el("a");link.href=receiptUrl;link.download=t("public.receipt.file");document.body.append(link);link.click();link.remove();alertMsg(t("public.receipt.downloaded"));});
function formDisplay(on){$("#event-form").hidden=!on;$("#event-toggle").setAttribute("aria-expanded",String(on));if(on){if(!$("#event-date").value)$("#event-date").value=localDate();$("#event-title").focus();motion.play($("#event-form"),[{opacity:.94,transform:'translateY(3px)'},{opacity:1,transform:'translateY(0)'}],{duration:250});}else $("#event-toggle").focus();}
$("#event-toggle").addEventListener("click",()=>formDisplay($("#event-form").hidden));$("#cancel-event").addEventListener("click",()=>formDisplay(false));
$("#event-title").addEventListener("input",()=>$("#event-title").setCustomValidity(""));
$("#event-form").addEventListener("submit",e=>{e.preventDefault();const title=$("#event-title").value.trim();if(!title){$("#event-title").setCustomValidity(t("public.demo.titleRequired"));$("#event-title").reportValidity();return;}if(events.length>=102){alertMsg(t("public.demo.recordLimit"));return;}events.push({date:$("#event-date").value,kind:$("#event-kind").value,title,notes:$("#event-notes").value.trim()});changed=true;renderTimeline(events.length-1);$("#event-form").reset();formDisplay(false);alertMsg(t("public.demo.recordAdded"));});
$$(".field-choice input").forEach(c=>c.addEventListener("change",()=>{changed=true;renderPass(true);}));
$("#pass-download").addEventListener("click",()=>{const rows=selectable().map(fieldRow);download(t("public.demo.passFile"),simpleDoc(itemName(),"<h2>"+esc(t("public.pass.title"))+"</h2>"+dl(rows)),"text/html;charset=UTF-8");alertMsg(t("public.demo.passCreated"));});
$("#download-pack").addEventListener("click",async()=>{const trigger=$("#download-pack");trigger.disabled=true;try{const response=await fetch(receiptUrl,{credentials:"same-origin"});if(!response.ok||!response.headers.get("Content-Type")?.startsWith("image/png"))throw new Error();const receiptBytes=new Uint8Array(await response.arrayBuffer());const rawRows=[...Object.values(rawFields),["购买商家","山间器物店"],["实付","CNY 2680.00"],["退货截止","2026-09-26"],["序列号","FIELD-SAMPLE-035"],["备注","原盒和腕带一同收好。"]];
const rows=[...Object.keys(rawFields).map(fieldRow),[t("public.field.merchant"),t("public.sample.shop")],[t("public.field.amountPaid"),formatAmount(2680,"CNY")],[t("public.field.returnDate"),sampleDate("2026-09-26")],[t("public.field.serial"),"FIELD-SAMPLE-035"],[t("public.field.notes"),t("public.sample.note")]];
const historyRows=orderEvents().map(({i,...e})=>e),rawHistory=rawEventOrder().map(({i,...e})=>e);
const records=historyRows.map(e=>"<li><b>"+esc(formatCivilDate(e.date)+" · "+e.title)+"</b><br>"+esc(t("public.kit.fieldLine",{name:e.kind,value:e.notes}))+"</li>").join("");
const html=simpleDoc(itemName(),"<h2>"+esc(t("public.tab.record"))+"</h2>"+dl(rows)+"<h2>"+esc(t("public.history.title"))+"</h2><ol>"+records+'</ol><h2>'+esc(t("public.field.receipt"))+'</h2><p><a href="files/field35-receipt.png">'+esc(t("public.receipt.openOriginal"))+'</a></p>');
const csv="\ufeff"+[[t("public.demo.date"),t("public.field.entryType"),t("public.demo.title"),t("public.field.notes")],...historyRows.map(e=>[e.date,e.kind,e.title,e.notes])].map(r=>r.map(csvCell).join(",")).join("\r\n")+"\r\n";
const fieldsCsv="\ufeff"+[[t("public.field.entry"),t("public.field.content")],[t("public.field.item"),itemName()],...rows].map(r=>r.map(csvCell).join(",")).join("\r\n")+"\r\n";
const json=JSON.stringify({format:"foliorill-sample/1",name:t("public.sample.item",{},"zh-CN"),details:Object.fromEntries(rawRows),events:rawHistory},null,2);
download(t("public.demo.packFile"),makeZip([["index.html",html],["item.csv",fieldsCsv],["timeline.csv",csv],["inventory.json",json],["files/field35-receipt.png",receiptBytes]]));alertMsg(tn("public.demo.packReady",events.length));}catch{alertMsg(t("public.demo.packFailed"));}finally{trigger.disabled=false;}});
function reset(){motion.cancelWithin($(".workspace"));sampleKit.reset();events=initialEvents.map(e=>({...e}));$$(".field-choice input").forEach(c=>{c.checked=["category","brand","model"].includes(c.value);});$("#event-form").reset();$("#event-form").hidden=true;$("#event-toggle").setAttribute("aria-expanded","false");$("#receipt").hidden=true;$("#receipt-toggle").setAttribute("aria-expanded","false");updateReceiptVerb();renderPass();renderTimeline();$("#reset-dialog").close();showView("record");changed=false;alertMsg(t("public.demo.restored"));}
$("#reset").addEventListener("click",()=>{if(changed||$("#event-title").value||$("#event-notes").value){$("#reset-dialog").showModal();$("#cancel-reset").focus();}else{reset();}});
$("#cancel-reset").addEventListener("click",()=>$("#reset-dialog").close());$("#perform-reset").addEventListener("click",reset);
showView(location.hash==="#service-kit"?"service-kit":new URL(location.href).searchParams.get("view"),false,false);
function focusServiceTab(){
 if(location.hash!=="#service-kit")return;
 showView("service-kit",false,false);
 requestAnimationFrame(()=>{if(shown!=="service-kit")return;$("#service-kit").scrollIntoView({block:"start",behavior:"instant"});$("#tab-service-kit").focus({preventScroll:true});});
}
if(location.hash==="#service-kit")focusServiceTab();
guardLocaleChange(()=>!$("#download-pack").disabled&&!$("#download-sample-kit").disabled);
onLocaleChange(()=>{
  motion.cancelWithin($(".workspace"));
  renderTimeline();renderPass();updateReceiptVerb();
  if($("#event-title").validity.customError)$("#event-title").setCustomValidity(t("public.demo.titleRequired"));
  sampleKit.refresh({preserveCopy:true});
  motion.indicator($(".workspace-tabs"),$("#tab-"+shown));
  window.clearTimeout(timer);$("#toast").textContent="";
});
window.addEventListener("hashchange",focusServiceTab);renderTimeline();renderPass();document.addEventListener("DOMContentLoaded",()=>motion.indicator($(".workspace-tabs"),$("#tab-"+shown)),{once:true});
