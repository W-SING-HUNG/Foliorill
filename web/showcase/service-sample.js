import {esc,makeZip,simpleDoc} from "./files.js";
import {play, cancel, cancelWithin, reduced} from "../public-motion.js";

const fields={model:["型号","F35-S"],purchased_on:["购买日期","2026-09-12"],
  warranty_until:["保修截止","2028-09-11"],serial:["序列号","FIELD-SAMPLE-035"]};
const itemName="Field 35 便携相机";
const proofName="Field 35 购买收据.png";

export function mountSampleKit({getEvents,receiptUrl,alertMsg,download,onChange}){
  const $=id=>document.getElementById(id);
  const form=$("sample-kit-form"), paper=$("sample-kit-content"), eventList=$("sample-kit-events");
  const checkedEvents=new Set(), liveGroups=new Map(), liveRows=new Map();
  const sheet=$("sample-sheet-preview"), grid=sheet.closest(".sample-kit-grid"), summary=$("sample-preview-summary");
  let token=null;
  function stopRoute(){if(token){const old=token;token=null;cancelWithin(old);old.remove();}}
  window.addEventListener('resize',stopRoute);
  function read(){
    const picked=[...form.querySelectorAll("input[name=kit-field]:checked")].map(e=>e.value);
    const selectedEvents=getEvents().filter(e=>checkedEvents.has(e.i));
    const rows=picked.map(k=>fields[k]),events=selectedEvents.map(e=>[e.date,e.kind,e.title]);
    return {rows,events,rowKeys:picked,eventKeys:selectedEvents.map(e=>e.i),note:$("sample-kit-note").value.trim(),receipt:$("sample-kit-receipt").checked};
  }
  function sections({rows,events,note,receipt},archive=false){
    let s=note?"<h4>问题描述</h4><p>"+esc(note)+"</p>":"";
    if(rows.length)s+="<h4>物品资料</h4><dl>"+rows.map(([k,v])=>"<div><dt>"+esc(k)+"</dt><dd>"+esc(v)+"</dd></div>").join("")+"</dl>";
    if(events.length)s+="<h4>相关记录</h4><ul>"+events.map(e=>"<li>"+esc(e.join(" · "))+"</li>").join("")+"</ul>";
    if(receipt)s+="<h4>随附原件</h4><p>"+(archive?'<a href="files/field35-receipt.png">'+esc(proofName)+"</a>":esc(proofName))+"</p>";
    return s;
  }
  function plain(snap){
    const lines=["售后资料单 · 虚构示例","用途：维修","物品："+itemName];
    if(snap.note)lines.push("问题描述："+snap.note);
    for(const [k,v] of snap.rows)lines.push(k+"："+v);
    for(const row of snap.events)lines.push("相关记录："+row.join(" · "));
    if(snap.receipt)lines.push("随附原件："+proofName);
    return lines.join("\n")+"\n";
  }
  function hideManualCopy(){const copy=$("sample-copy-text");copy.value="";copy.hidden=true;}
  const make=(tag,text='')=>{const el=document.createElement(tag);if(text)el.textContent=text;return el;};
  const put=(parent,child,index)=>{if(parent.children[index]!==child)parent.insertBefore(child,parent.children[index]||null);};
  function describe(snap){
    const items=[];
    if(snap.note)items.push({key:'note',title:'问题描述',list:null,rows:[{key:'note',tag:'p',text:snap.note}]});
    if(snap.rows.length)items.push({key:'fields',title:'物品资料',list:'dl',rows:snap.rows.map(([name,value],i)=>({key:'field:'+snap.rowKeys[i],tag:'div',name,value}))});
    if(snap.events.length)items.push({key:'events',title:'相关记录',list:'ul',rows:snap.events.map((event,i)=>({key:'event:'+snap.eventKeys[i],tag:'li',text:event.join(' · ')}))});
    if(snap.receipt)items.push({key:'receipt',title:'随附原件',list:null,rows:[{key:'receipt',tag:'p',text:proofName}]});
    if(!items.length)items.push({key:'empty',title:'',list:null,rows:[{key:'empty',tag:'p',text:'本次仅附物品名称。'}]});
    return items;
  }
  function render(snap){
    const groups=describe(snap),keepGroups=new Set(groups.map(g=>g.key)),keepRows=new Set(groups.flatMap(g=>g.rows.map(r=>r.key)));
    // Keep unchanged parts of the paper in the same DOM. Only actual edits
    // change content, so a selected item never makes the entire sheet blink.
    for(const [key,node] of liveRows)if(!keepRows.has(key)){cancel(node);node.remove();liveRows.delete(key);}
    for(const [key,group] of liveGroups)if(!keepGroups.has(key)){group.root.remove();liveGroups.delete(key);}
    groups.forEach((spec,n)=>{
      let group=liveGroups.get(spec.key);
      if(!group){
        const root=make('section');root.dataset.materialSection=spec.key;
        if(spec.title)root.append(make('h4',spec.title));
        const body=spec.list?make(spec.list):root;
        if(spec.list)root.append(body);
        group={root,body,offset:!spec.list&&spec.title?1:0};liveGroups.set(spec.key,group);
      }
      put(paper,group.root,n);
      spec.rows.forEach((row,i)=>{
        let node=liveRows.get(row.key);
        if(!node){
          node=make(row.tag);node.dataset.materialRow=row.key;
          if(row.tag==='div')node.append(make('dt'),make('dd'));
          liveRows.set(row.key,node);
        }
        if(row.tag==='div'){
          if(node.firstElementChild.textContent!==row.name)node.firstElementChild.textContent=row.name;
          if(node.lastElementChild.textContent!==row.value)node.lastElementChild.textContent=row.value;
        }else if(node.textContent!==row.text)node.textContent=row.text;
        put(group.body,node,i+group.offset);
      });
    });
  }
  function route(source,destination,removed=false){
    stopRoute();
    if(reduced()||!source||!destination||document.hidden)return false;
    const f=form.getBoundingClientRect(),p=sheet.getBoundingClientRect(),g=grid.getBoundingClientRect(),gap=p.left-f.right;
    // The material token follows a measured path through the empty gutter;
    // stacked views get local feedback, never an animation across their text.
    if(gap<18||Math.abs(p.top-f.top)>20||source.bottom<0||source.top>innerHeight||destination.bottom<0||destination.top>innerHeight)return false;
    const fromY=(source.top+source.bottom)/2-g.top,toY=(destination.top+destination.bottom)/2-g.top;
    const top=Math.min(fromY,toY)-7,width=gap-2,height=Math.abs(toY-fromY)+14;
    const x1=removed?width-6:6,x2=removed?6:width-6,y1=(removed?toY:fromY)-top,y2=(removed?fromY:toY)-top;
    const overlay=make('span');overlay.className='material-transfer';overlay.setAttribute('aria-hidden','true');overlay.style.left=f.right-g.left+1+'px';overlay.style.top=top+'px';overlay.style.width=width+'px';overlay.style.height=height+'px';
    const ns='http://www.w3.org/2000/svg',line=document.createElementNS(ns,'svg'),ink=document.createElementNS(ns,'path');
    line.setAttribute('width',String(width));line.setAttribute('height',String(height));line.setAttribute('viewBox',`0 0 ${width} ${height}`);line.classList.add('material-route');
    ink.setAttribute('d',`M${x1} ${y1} C${width/2} ${y1}, ${width/2} ${y2}, ${x2} ${y2}`);ink.setAttribute('fill','none');ink.setAttribute('stroke-width','1.4');ink.setAttribute('stroke-linecap','round');line.append(ink);
    const packet=make('i');packet.className='material-token';packet.style.left=x1-5.5+'px';packet.style.top=y1-5.5+'px';overlay.append(line,packet);grid.append(overlay);token=overlay;
    const distance=ink.getTotalLength();
    const frames=Array.from({length:13},(_,i)=>{
      const t=i/12,point=ink.getPointAtLength(distance*t);
      return {offset:t,transform:`translate(${point.x-x1}px,${point.y-y1}px) scale(${t<.16?.85+t*.9:t>.82?1-(t-.82)*1.3:1})`,opacity:t<.82?1:Math.max(0,1-(t-.82)/.18)};
    });
    play(ink,[{strokeDasharray:`${distance} ${distance}`,strokeDashoffset:distance,opacity:.9},{strokeDasharray:`${distance} ${distance}`,strokeDashoffset:0,opacity:.9,offset:.78},{strokeDasharray:`${distance} ${distance}`,strokeDashoffset:0,opacity:0}],{duration:520,easing:'cubic-bezier(.3,.72,.24,1)'});
    const travel=play(packet,frames,{duration:520,easing:'cubic-bezier(.3,.72,.24,1)'});
    if(!travel){stopRoute();return false;}
    Promise.resolve(travel.finished).catch(()=>{}).finally(()=>{overlay.remove();if(token===overlay)token=null;});return true;
  }
  function paint(change=null){
    hideManualCopy();
    const before=change?.key?liveRows.get(change.key)?.getBoundingClientRect():null;
    const snap=read();render(snap);
    const count=snap.rows.length+snap.events.length;
    if(summary)summary.textContent=`已选 ${count} 项${snap.receipt?' · 含原件':''}`;
    $("sample-kit-count").textContent=snap.receipt?"说明单 + 1 份原件":"说明单";
    if(change){
      const target=liveRows.get(change.key),source=change.element.closest('label');
      const rect=target?.getBoundingClientRect()||before;
      const travelled=route(source?.getBoundingClientRect(),rect,!change.added);
      // Real selection and preview are immediate; this short feedback is
      // isolated to the exact row and never fades the whole document.
      if(source)play(source,[{backgroundColor:'#e2eccf'},{backgroundColor:'rgba(226,236,207,0)'}],{duration:390});
      if(target)play(target,[{backgroundColor:'#e2eccf'},{backgroundColor:'rgba(226,236,207,0)'}],{duration:560,delay:travelled?130:0});
      const status=$("sample-kit-count");
      if(change.key==='receipt')play(status,[{transform:'scale(.96)'},{transform:'scale(1)'}],{duration:340,easing:'spring',spring:{visualDuration:.27,bounce:.12}});
      if(summary&&summary.getClientRects().length)play(summary,[{transform:'translateX(2px)'},{transform:'translateX(0)'}],{duration:300,easing:'spring',spring:{visualDuration:.24,bounce:.07}});
    }
  }
  function refresh(){
    eventList.replaceChildren();
    for(const {i,title,date} of getEvents()){
      const label=document.createElement("label"),c=document.createElement("input");
      c.type="checkbox";c.dataset.event=String(i);c.checked=checkedEvents.has(i);
      label.append(c,document.createTextNode(date+" · "+title));eventList.append(label);
    }
    paint();
  }
  form.addEventListener("submit",e=>e.preventDefault());
  form.addEventListener("input",e=>{
    if(e.target.dataset.event!==undefined){
      const i=Number(e.target.dataset.event);
      if(e.target.checked)checkedEvents.add(i);else checkedEvents.delete(i);
    }
    const input=e.target;
    const key=input.type!=='checkbox'?null:input.id==='sample-kit-receipt'?'receipt':input.dataset.event!==undefined?'event:'+input.dataset.event:'field:'+input.value;
    onChange();paint(key?{key,element:input,added:input.checked}:null);
  });
  $("copy-sample-kit").addEventListener("click",async()=>{
    const note=plain(read());
    try{await navigator.clipboard.writeText(note);alertMsg("已复制示例说明。");}
    catch{
      const area=$("sample-copy-text");area.value=plain(read());area.hidden=false;area.focus();area.select();
      alertMsg("文字已选中，可以手动复制。");
    }
  });
  $("print-sample-kit").addEventListener("click",()=>window.print());
  const trigger=$("download-sample-kit");
  trigger.addEventListener("click",async()=>{
    const snap=read();trigger.disabled=true;
    try{
      const entries=[["index.html",simpleDoc("维修 · 售后资料单","<h2>"+itemName+"</h2>"+sections(snap,true))],["request.txt",plain(snap)]];
      if(snap.receipt){
        const r=await fetch(receiptUrl,{credentials:"same-origin"});
        if(!r.ok||!r.headers.get("Content-Type")?.startsWith("image/png"))throw new Error("Receipt unavailable");
        entries.push(["files/field35-receipt.png",new Uint8Array(await r.arrayBuffer())]);
      }
      download("Field35-示例售后资料单.zip",makeZip(entries));
      alertMsg(snap.receipt?"已生成资料单，附 1 份原件。":"已生成资料单，未附原件。");
    }catch{alertMsg("未能生成资料单，请重试。");}
    finally{trigger.disabled=false;}
  });
  return {refresh,reset(){stopRoute();checkedEvents.clear();form.reset();hideManualCopy();}};
}
