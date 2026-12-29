import * as motion from './public-motion.js';
(() => {
  const phases = [
    {view:"/demo?view=record",type:"购买与保修",focus:"购买记录",date:"09.12",desc:"2026 · 收据已保存",listTitle:"档案里的资料",listStatus:"3 项信息",rows:[["购买商家","山间器物店"],["保修截止","2028.09.11"],["购买凭证","收据.png"]],caption:"收齐资料，有需要时直接查",link:"体验购买档案",symbol:"M22 19h20v26H22zM26 26h12M26 32h12M26 38h8"},
    {view:"/demo#service-kit",type:"售后资料",focus:"本次问题",date:"维修",desc:"快门异常 · 两项资料已选",listTitle:"本次售后资料单",listStatus:"2 项已选",rows:[["型号","F35-S"],["购买日期","2026.09.12"],["原始凭证","自行选择是否附上"]],caption:"把这次需要的材料交给客服",link:"体验售后资料单",symbol:"M20 24h24v21H20zM26 17h12v10H26zM25 33l3 3 6-7M25 40h14"},
    {view:"/demo?view=handoff",type:"物品交接",focus:"交接范围",date:"03 项",desc:"示例 · 可选择要分享的字段",listTitle:"接收人能看见的资料",listStatus:"名称始终显示",rows:[["分类","数码电子"],["品牌","拾光"],["型号","F35-S"]],caption:"转手时只给对方用得上的信息",link:"体验物品交接",symbol:"M24 37l-4 4a6 6 0 0 1-8-8l9-9a6 6 0 0 1 8 0m11 3 4-4a6 6 0 0 1 8 8l-9 9a6 6 0 0 1-8 0M25 38l14-14"}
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
    const state=phases[index];if(!state)return;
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
  const menu=document.querySelector(".overview-menu");
  menu?.addEventListener("click",e=>{if(e.target.closest("a"))menu.open=false});
  document.addEventListener("click",e=>{if(menu?.open&&!menu.contains(e.target))menu.open=false});
  document.addEventListener("keydown",e=>{if(e.key==="Escape"&&menu?.open){menu.open=false;menu.querySelector("summary").focus()}});

})();
