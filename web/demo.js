import * as motion from "./public-motion.js";
import {mountSampleKit} from "./showcase/service-sample.js";
import {makeZip,csvCell,esc,simpleDoc} from "./showcase/files.js";
const $=(q)=>document.querySelector(q),$$=(q)=>[...document.querySelectorAll(q)];
const itemName="Field 35 便携相机";
const safeFields={category:["分类","数码电子"],brand:["品牌","拾光"],model:["型号","F35-S"],purchased_on:["购买日期","2026-09-12"],warranty_until:["保修截止","2028-09-11"]};
const initialEvents=[{date:"2026-10-03",kind:"保养",title:"清洁镜头，更换腕带",notes:"镜头和取景窗已清洁，原装腕带放回盒内。"},{date:"2026-09-12",kind:"购买",title:"购入相机",notes:"在山间器物店购买，收据已保存。"}];
const receiptUrl="/assets/showcase/field35-receipt.png";
let events=initialEvents.map(e=>({...e})),timer,changed=false;
const el=(tag,text,klass)=>{const e=document.createElement(tag);if(text!=null)e.textContent=text;if(klass)e.className=klass;return e;};
const localDate=()=>{const d=new Date();return d.getFullYear()+"-"+String(d.getMonth()+1).padStart(2,"0")+"-"+String(d.getDate()).padStart(2,"0");};
const selectable=()=>$$(".field-choice input:checked").map(c=>c.value).filter(k=>Object.hasOwn(safeFields,k));
const orderEvents=()=>events.map((e,i)=>({...e,i})).sort((a,b)=>a.date===b.date?b.i-a.i:b.date.localeCompare(a.date));
const alertMsg=text=>{window.clearTimeout(timer);$("#toast").textContent=text;timer=window.setTimeout(()=>{$("#toast").textContent="";},3500);};
const dl=rows=>"<dl>"+rows.map(([field,val])=>"<dt>"+esc(field)+"</dt><dd>"+esc(val)+"</dd>").join("")+"</dl>";
function download(name,data,type){const blob=data instanceof Blob?data:new Blob([data],{type});const url=URL.createObjectURL(blob),link=el("a");link.href=url;link.download=name;document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),60000);}
function renderTimeline(added=null){
  const target=$("#timeline"),active=new Map([...target.children].map(row=>[Number(row.dataset.eventIndex),row])),keep=new Set();
  orderEvents().forEach((event,index)=>{
    let row=active.get(event.i);
    if(!row){row=el("li");row.dataset.eventIndex=String(event.i);row.append(el("time"),el("span","","kind"),el("h4"));}
    row.children[0].textContent=event.date.replaceAll("-",".");row.children[0].dateTime=event.date;
    row.children[1].textContent=event.kind;row.children[2].textContent=event.title;
    const note=row.querySelector('p');if(event.notes){if(note)note.textContent=event.notes;else row.append(el('p',event.notes));}else if(note)note.remove();
    if(target.children[index]!==row)target.insertBefore(row,target.children[index]||null);
    keep.add(event.i);
  });
  for(const [id,row] of active)if(!keep.has(id)){motion.cancel(row);row.remove();}
  $("#event-count").textContent=events.length+" 条";
  if(added!==null){
    const inserted=[...target.children].find(row=>Number(row.dataset.eventIndex)===added);
    // Highlight precisely the saved row, including when another event shares its title.
    motion.play(inserted,[{backgroundColor:'#e2eccf'},{backgroundColor:'rgba(226,236,207,0)'}],{duration:580});
    motion.play(inserted?.querySelector('time'),[{transform:'scale(.96)'},{transform:'scale(1)'}],{duration:370,easing:'spring',spring:{visualDuration:.29,bounce:.11}});
  }
}
function renderPass(animate=false){
  const target=$("#pass-fields"),before=new Map([...target.children].map(node=>[node.dataset.field,node]));

  const next=selectable(),nodes=[];$("#selected-count").textContent="已选择 "+next.length+" 项";$("#preview-name-only").hidden=next.length!==0;
  for(const k of next){
    let row=before.get(k);
    if(!row){row=el("div");row.dataset.field=k;row.append(el("dt",safeFields[k][0]),el("dd",safeFields[k][1]));}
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
$("#receipt-toggle").addEventListener("click",()=>{const box=$("#receipt");box.hidden=!box.hidden;$("#receipt-toggle").setAttribute("aria-expanded",String(!box.hidden));$("#receipt-verb").textContent=box.hidden?"查看 ↓":"收起 ↑";if(!box.hidden){motion.play(box.querySelector('img'),[{transform:'translateY(5px) scale(.985)',opacity:.95},{transform:'translateY(0) scale(1)',opacity:1}],{duration:400,easing:'spring',spring:{visualDuration:.31,bounce:0}});motion.play($('.receipt-icon'),[{transform:'scale(.92)'},{transform:'scale(1)'}],{duration:350,easing:'spring',spring:{visualDuration:.28,bounce:.12}});}else motion.cancelWithin(box);});
$("#save-receipt").addEventListener("click",()=>{const link=el("a");link.href=receiptUrl;link.download="示例购买收据.png";document.body.append(link);link.click();link.remove();alertMsg("已生成示例收据");});
function formDisplay(on){$("#event-form").hidden=!on;$("#event-toggle").setAttribute("aria-expanded",String(on));if(on){if(!$("#event-date").value)$("#event-date").value=localDate();$("#event-title").focus();motion.play($("#event-form"),[{opacity:.94,transform:'translateY(3px)'},{opacity:1,transform:'translateY(0)'}],{duration:250});}else $("#event-toggle").focus();}
$("#event-toggle").addEventListener("click",()=>formDisplay($("#event-form").hidden));$("#cancel-event").addEventListener("click",()=>formDisplay(false));
$("#event-title").addEventListener("input",()=>$("#event-title").setCustomValidity(""));
$("#event-form").addEventListener("submit",e=>{e.preventDefault();const title=$("#event-title").value.trim();if(!title){$("#event-title").setCustomValidity("请填写记录标题");$("#event-title").reportValidity();return;}if(events.length>=102){alertMsg("样例最多可添加 100 条记录");return;}events.push({date:$("#event-date").value,kind:$("#event-kind").value,title,notes:$("#event-notes").value.trim()});changed=true;renderTimeline(events.length-1);$("#event-form").reset();formDisplay(false);alertMsg("记录已添加到此样例");});
$$(".field-choice input").forEach(c=>c.addEventListener("change",()=>{changed=true;renderPass(true);}));
$("#pass-download").addEventListener("click",()=>{const rows=selectable().map(k=>safeFields[k]);download("Field35-示例交接卡.html",simpleDoc("Field 35 便携相机","<h2>物品交接卡</h2>"+dl(rows)),"text/html;charset=UTF-8");alertMsg("已按勾选字段生成交接卡");});
$("#download-pack").addEventListener("click",async()=>{const trigger=$("#download-pack");trigger.disabled=true;try{const response=await fetch(receiptUrl,{credentials:"same-origin"});if(!response.ok||!response.headers.get("Content-Type")?.startsWith("image/png"))throw new Error();const receiptBytes=new Uint8Array(await response.arrayBuffer());const rows=[...Object.values(safeFields),["购买商家","山间器物店"],["实付","CNY 2680.00"],["退货截止","2026-09-26"],["序列号","FIELD-SAMPLE-035"],["备注","原盒和腕带一同收好。"]];
const historyRows=orderEvents().map(({i,...e})=>e);
const records=historyRows.map(e=>"<li><b>"+esc(e.date+" · "+e.title)+"</b><br>"+esc(e.kind+"："+e.notes)+"</li>").join("");
const html=simpleDoc(itemName,"<h2>购买档案</h2>"+dl(rows)+"<h2>使用与维修记录</h2><ol>"+records+'</ol><h2>购买凭证</h2><p><a href="files/field35-receipt.png">打开原始收据（PNG）</a></p>');
const csv="\ufeff"+[["日期","类型","标题","备注"],...historyRows.map(e=>[e.date,e.kind,e.title,e.notes])].map(r=>r.map(csvCell).join(",")).join("\r\n")+"\r\n";
const fieldsCsv="\ufeff"+[["项目","内容"],["物品",itemName],...rows].map(r=>r.map(csvCell).join(",")).join("\r\n")+"\r\n";
const json=JSON.stringify({format:"foliorill-sample/1",name:itemName,details:Object.fromEntries(rows),events:historyRows},null,2);
download("Field35-示例资料包.zip",makeZip([["index.html",html],["item.csv",fieldsCsv],["timeline.csv",csv],["inventory.json",json],["files/field35-receipt.png",receiptBytes]]));alertMsg("已生成包含 "+events.length+" 条记录的资料包");}catch{alertMsg("资料包未生成，请检查网络后重试。");}finally{trigger.disabled=false;}});
function reset(){motion.cancelWithin($(".workspace"));sampleKit.reset();events=initialEvents.map(e=>({...e}));$$(".field-choice input").forEach(c=>{c.checked=["category","brand","model"].includes(c.value);});$("#event-form").reset();$("#event-form").hidden=true;$("#event-toggle").setAttribute("aria-expanded","false");$("#receipt").hidden=true;$("#receipt-toggle").setAttribute("aria-expanded","false");$("#receipt-verb").textContent="查看 ↓";renderPass();renderTimeline();$("#reset-dialog").close();showView("record");changed=false;alertMsg("样例已还原");}
$("#reset").addEventListener("click",()=>{if(changed||$("#event-title").value||$("#event-notes").value){$("#reset-dialog").showModal();$("#cancel-reset").focus();}else{reset();}});
$("#cancel-reset").addEventListener("click",()=>$("#reset-dialog").close());$("#perform-reset").addEventListener("click",reset);
showView(location.hash==="#service-kit"?"service-kit":new URL(location.href).searchParams.get("view"),false,false);
function focusServiceTab(){
 if(location.hash!=="#service-kit")return;
 showView("service-kit",false,false);
 requestAnimationFrame(()=>{if(shown!=="service-kit")return;$("#service-kit").scrollIntoView({block:"start",behavior:"instant"});$("#tab-service-kit").focus({preventScroll:true});});
}
if(location.hash==="#service-kit")focusServiceTab();
window.addEventListener("hashchange",focusServiceTab);renderTimeline();renderPass();document.addEventListener("DOMContentLoaded",()=>motion.indicator($(".workspace-tabs"),$("#tab-"+shown)),{once:true});
