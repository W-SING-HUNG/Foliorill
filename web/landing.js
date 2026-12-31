import * as motion from './public-motion.js';
import {t, region, formatCivilDate, onLocaleChange} from './locale.js';
(() => {
  const phases = () => [
    {view:"/demo?view=record",type:t("public.home.purchase.warranty"),focus:t("public.home.purchase.record"),date:region()==="zh-CN"?"09.12":new Intl.DateTimeFormat(region(),{month:"short",day:"numeric",timeZone:"UTC"}).format(new Date("2026-09-12T00:00:00Z")),desc:t("public.home.2026.receipt.saved"),listTitle:t("public.home.record.details"),listStatus:t("public.home.3.details"),rows:[[t("public.field.merchant"),t("public.sample.shop")],[t("public.field.warranty"),formatCivilDate("2028-09-11")],[t("public.field.receipt"),t("public.home.receipt.png")]],caption:t("public.home.everything.ready.when.you.need.it"),link:t("public.home.try.an.item.record"),symbol:"M22 19h20v26H22zM26 26h12M26 32h12M26 38h8"},
    {view:"/demo#service-kit",type:t("public.tab.service"),focus:t("public.home.phaseProblem"),date:t("public.kind.repair"),desc:t("public.home.phaseProblemDetails"),listTitle:t("public.home.phaseServiceTitle"),listStatus:t("public.home.phaseSelected"),rows:[[t("public.field.model"),"F35-S"],[t("public.field.purchaseDate"),formatCivilDate("2026-09-12")],[t("public.home.phaseOriginal"),t("public.home.phaseOptional")]],caption:t("public.home.phaseServiceCaption"),link:t("public.home.try.a.service.packet.60a22b"),symbol:"M20 24h24v21H20zM26 17h12v10H26zM25 33l3 3 6-7M25 40h14"},
    {view:"/demo?view=handoff",type:t("public.tab.handoff"),focus:t("public.home.phaseHandoffScope"),date:t("public.home.phaseHandoffCount"),desc:t("public.home.phaseHandoffDetails"),listTitle:t("public.home.phaseRecipientDetails"),listStatus:t("public.home.phaseNameAlways"),rows:[[t("public.field.category"),t("public.sample.category")],[t("public.field.brand"),t("public.sample.brand")],[t("public.field.model"),"F35-S"]],caption:t("public.home.phaseHandoffCaption"),link:t("public.home.try.an.item.handoff"),symbol:"M24 37l-4 4a6 6 0 0 1-8-8l9-9a6 6 0 0 1 8 0m11 3 4-4a6 6 0 0 1 8 8l-9 9a6 6 0 0 1-8 0M25 38l14-14"}
  ];
  const controls=[...document.querySelectorAll("[data-phase]")],panel=document.querySelector("#scene-panel"),figure=document.querySelector(".object-hero");
  if(!controls.length||!panel)return;
  const strip=figure.querySelector('.hero-phases');
  const marker=document.createElement('span');marker.className='phase-travel';marker.setAttribute('aria-hidden','true');strip.prepend(marker);
  let current=0;
  function markerAt(tab,animate=false){
    const old=marker.getBoundingClientRect(),base=strip.getBoundingClientRect(),to=tab.getBoundingClientRect(),css=getComputedStyle(strip);
    // Normalize screen geometry into the strip's local coordinates. The
    // outer hero may still be settling from its entrance scale.
    const sx=base.width/parseFloat(css.width)||1,sy=base.height/parseFloat(css.height)||1;
    motion.cancel(marker);
    // DOM layout and focus do not wait for the tactile marker to travel.
    marker.style.width=to.width/sx+'px';marker.style.height=to.height/sy+'px';
    marker.style.left=(to.left-base.left)/sx-strip.clientLeft+'px';marker.style.top=(to.top-base.top)/sy-strip.clientTop+'px';
    strip.classList.add('has-phase-travel');
    const now=marker.getBoundingClientRect();
    if(animate&&!motion.reduced()&&old.width>0&&now.width>0){
      motion.play(marker,[{transform:`translate(${(old.left-now.left)/sx}px,${(old.top-now.top)/sy}px) scaleX(${old.width/now.width})`},{transform:'translate(0,0) scaleX(1)'}],{duration:400,easing:'spring',spring:{visualDuration:.33,bounce:.07}});
    }
  }
  if(typeof ResizeObserver==='function')new ResizeObserver(()=>markerAt(controls[current])).observe(strip);
  const set=(id,value)=>{document.getElementById(id).textContent=value};
  function choose(index,focus=false,initial=false){
    const state=phases()[index];if(!state)return;
    const previous=current,changed=index!==current;current=index;
    controls.forEach((tab,n)=>{tab.setAttribute("aria-selected",String(n===index));tab.tabIndex=n===index?0:-1});
    figure.dataset.phaseCurrent=String(index);panel.setAttribute("aria-labelledby",controls[index].id);markerAt(controls[index],changed&&!initial);
    for(const [id,key] of Object.entries({"hero-sheet-type":"type","scene-label":"focus","hero-sheet-date":"date","hero-sheet-desc":"desc","scene-title":"listTitle","hero-sheet-status":"listStatus","hero-caption":"caption","preview-link-label":"link"}))set(id,state[key]);
    set("hero-sheet-n",String(index+1).padStart(2,"0")+" / 03");
    const symbolPath=document.getElementById("preview-symbol-path");motion.cancel(symbolPath);symbolPath.setAttribute("d",state.symbol);
    document.getElementById("hero-open").href=state.view;
    document.getElementById("scene-data").replaceChildren(...state.rows.map(([name,value])=>{const div=document.createElement("div"),dt=document.createElement("dt"),dd=document.createElement("dd");dt.textContent=name;dd.textContent=value;div.append(dt,dd);return div}));
    if(changed&&!initial){
      const dir=index>previous?1:-1;
      // Related content moves as two coherent groups, rather than creating
      // many transient layers for each label and line.
      motion.play(panel.querySelector('.preview-focus-main'),[{opacity:.9,transform:`translateX(${dir*7}px)`},{opacity:1,transform:'translateX(0)'}],{duration:370,easing:'spring',spring:{visualDuration:.28,bounce:0}});
      motion.play(document.getElementById('scene-data'),[{transform:`translateX(${dir*4}px)`,opacity:.94},{transform:'translateX(0)',opacity:1}],{duration:320,delay:35,easing:'spring',spring:{visualDuration:.25,bounce:0}});
      // The same object remains in place; only its task-specific document and glyph change.
      const size=symbolPath.getTotalLength();
      if(size>0)motion.play(symbolPath,[{strokeDasharray:`${size} ${size}`,strokeDashoffset:size*.72,opacity:.82},{strokeDasharray:`${size} ${size}`,strokeDashoffset:0,opacity:1}],{duration:390});
      motion.play(panel.querySelector('.preview-symbol'),[{transform:'scale(.94)',opacity:.87},{transform:'scale(1)',opacity:1}],{duration:380,easing:'spring',spring:{visualDuration:.29,bounce:.09}});
    }
    if(focus)controls[index].focus();
  }
  controls.forEach((tab,i)=>{tab.addEventListener("click",()=>choose(i));tab.addEventListener("keydown",e=>{let n=null;if(e.key==="ArrowLeft")n=(i+2)%3;else if(e.key==="ArrowRight")n=(i+1)%3;else if(e.key==="Home")n=0;else if(e.key==="End")n=2;if(n!==null){e.preventDefault();choose(n,true)}})});
  choose(0,false,true);
  onLocaleChange(()=>{motion.cancelWithin(panel);choose(current,false,true);});
})();
