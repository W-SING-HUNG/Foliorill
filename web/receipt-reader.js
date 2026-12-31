import { play, cancel, cancelWithin, reduced } from "./motion-runtime.js";
import {t} from "./locale.js";
import {esc} from "./showcase/files.js";

// A bounded image stage: the actual original remains the sole image element.
// Scrolling is native on touch, keyboard and wheels; a mouse can drag the
// already enlarged document. No canvas copy or persistent image cache.
export function mountReceiptReader(host) {
  let img = null, fit = 1, scale = 1, fitMode = true, widthMode = false, drag = null, destroyed = false;
  const ctl = new AbortController(), { signal } = ctl;
  host.innerHTML = `<div class="reader-toolbar" aria-label="${esc(t("reader.controls"))}">
      <span class="reader-meta"><span class="reader-dot" aria-hidden="true"></span><span data-reader-status role="status">${esc(t("reader.loading"))}</span></span>
      <div class="reader-controls">
        <button type="button" class="btn reader-step" data-reader="out" aria-label="${esc(t("reader.out"))}" disabled>−</button>
        <button type="button" class="btn reader-fit" data-reader="fit" disabled>${esc(t("reader.fit"))}</button>
        <button type="button" class="btn reader-step" data-reader="in" aria-label="${esc(t("reader.in"))}" disabled>＋</button>
        <output data-reader-scale aria-live="polite">—</output>
      </div>
    </div>
    <div class="reader-stage" tabindex="0" role="region" aria-label="${esc(t("reader.region"))}">
      <div class="reader-canvas"><p class="reader-placeholder" role="status">${esc(t("reader.opening"))}</p></div>
    </div>`;
  const stage=host.querySelector(".reader-stage"), canvas=host.querySelector(".reader-canvas"),
        note=host.querySelector("[data-reader-status]"), readout=host.querySelector("[data-reader-scale]"),
        minus=host.querySelector('[data-reader="out"]'), plus=host.querySelector('[data-reader="in"]'),
        reset=host.querySelector('[data-reader="fit"]');
  const PAD=18;
  const ready=()=>!destroyed && img?.naturalWidth>0 && img?.naturalHeight>0 && host.isConnected;
  const maximum=()=>Math.min(2,8192/img.naturalWidth,8192/img.naturalHeight);
  const clamp=(v,low,high)=>Math.max(low,Math.min(high,v));
  function anchor(){
    if(!ready())return {x:.5,y:.5};
    const a=img.getBoundingClientRect(),b=stage.getBoundingClientRect();
    return {x:clamp((b.left+stage.clientWidth/2-a.left)/a.width,0,1),
      y:clamp((b.top+stage.clientHeight/2-a.top)/a.height,0,1)};
  }
  function widthFit(){
    return Math.min(1,maximum(),Math.max(1,stage.clientWidth-PAD*2)/img.naturalWidth);
  }
  function refreshFit(){
    fit=Math.min(widthFit(),Math.max(1,stage.clientHeight-PAD*2)/img.naturalHeight);
  }
  function longDocument(){return img.naturalHeight/img.naturalWidth>2.2&&widthFit()>fit*1.25;}
  function size(next,point={x:.5,y:.5}){
    if(!ready())return;
    refreshFit();scale=clamp(next,fit,maximum());
    const w=Math.max(1,img.naturalWidth*scale),h=Math.max(1,img.naturalHeight*scale);
    img.style.inlineSize=w+"px";img.style.blockSize=h+"px";
    canvas.style.inlineSize=Math.max(stage.clientWidth,w+PAD*2)+"px";
    canvas.style.blockSize=Math.max(stage.clientHeight,h+PAD*2)+"px";
    stage.scrollLeft=img.offsetLeft+w*point.x-stage.clientWidth/2;
    stage.scrollTop=img.offsetTop+h*point.y-stage.clientHeight/2;
    readout.textContent=Math.round(scale*100)+"%";
    minus.disabled=scale<=fit+.002;plus.disabled=scale>=maximum()-.002;
    reset.disabled=minus.disabled&&!longDocument();
    reset.textContent=minus.disabled&&longDocument()?t("reader.width"):t("reader.fit");
    stage.classList.toggle("reader-magnified",!minus.disabled);
  }
  function resize(){
    if(!ready())return;
    const point=fitMode?{x:.5,y:.5}:anchor();
    refreshFit();size(fitMode?fit:widthMode?widthFit():scale,point);
  }
  const observer=typeof ResizeObserver==="function"?new ResizeObserver(resize):null;
  observer?.observe(stage);
  if(!observer)window.addEventListener("resize",resize,{signal});
  function zoomTo(next,point){
    const previous=scale;
    size(next,point);
    // The real image is laid out at its final readable size immediately.
    // Interpolate its visible scale around the actual reading anchor.
    if(!reduced()&&Math.abs(previous-scale)>.002){
      img.style.transformOrigin=(point.x*100)+"% "+(point.y*100)+"%";
      play(img,[{transform:"scale("+(previous/scale)+")"},{transform:"scale(1)"}],
        {duration:260,easing:"spring",spring:{visualDuration:.23,bounce:0}});
    }
  }
  function fitWindow(){
    if(!ready())return;
    cancel(img);fitMode=true;widthMode=false;refreshFit();zoomTo(fit,{x:.5,y:.5});
  }
  function fitWidth(){
    if(!ready())return;
    cancel(img);fitMode=false;widthMode=true;refreshFit();zoomTo(widthFit(),{x:.5,y:0});
  }
  function zoom(direction){
    if(!ready())return;
    cancel(img);const old=anchor();
    const next=direction>0?Math.max(scale*1.38,scale+.06):Math.min(scale/1.38,scale-.06);
    fitMode=next<=fit;widthMode=false;
    zoomTo(fitMode?fit:next,fitMode?{x:.5,y:.5}:old);
  }
  host.addEventListener("click",(e)=>{
    const b=e.target.closest("[data-reader]");if(!b||b.disabled||!ready())return;
    if(b.dataset.reader==="fit"){if(minus.disabled&&longDocument())fitWidth();else fitWindow();}
    else zoom(b.dataset.reader==="in"?1:-1);
  },{signal});
  stage.addEventListener("keydown",(e)=>{
    if(e.ctrlKey||e.metaKey||e.altKey||!ready())return;
    if(e.key==="+"||e.key==="="){e.preventDefault();zoom(1);}
    else if(e.key==="-"){e.preventDefault();zoom(-1);}
    else if(e.key==="0"){e.preventDefault();fitWindow();}
  },{signal});
  stage.addEventListener("pointerdown",(e)=>{
    if(e.pointerType!=="mouse"||e.button!==0||!ready()||scale<=fit+.002)return;
    drag={id:e.pointerId,x:e.clientX,y:e.clientY,left:stage.scrollLeft,top:stage.scrollTop};
    stage.setPointerCapture(e.pointerId);stage.classList.add("reader-dragging");e.preventDefault();
  },{signal});
  stage.addEventListener("pointermove",(e)=>{
    if(!drag||e.pointerId!==drag.id)return;
    stage.scrollLeft=drag.left+drag.x-e.clientX;stage.scrollTop=drag.top+drag.y-e.clientY;
  },{signal});
  function release(){
    if(drag){
      try {if(stage.hasPointerCapture(drag.id))stage.releasePointerCapture(drag.id);}catch{}
      drag=null;
    }
    stage.classList.remove("reader-dragging");
  }
  for(const type of ["pointerup","pointercancel","lostpointercapture"])stage.addEventListener(type,release,{signal});
  function fail(message){
    if(destroyed)return;
    if(img){img.removeAttribute("src");img=null;}
    canvas.replaceChildren();
    const p=document.createElement("p");p.className="reader-placeholder";p.setAttribute("role","status");p.textContent=message;
    canvas.append(p);note.textContent=t("reader.closed");readout.textContent="—";
    [minus,plus,reset].forEach(b=>b.disabled=true);
  }
  function show(url,filename){
    if(destroyed)return;
    img=new Image();img.alt=filename;img.draggable=false;
    img.addEventListener("error",()=>fail(t("reader.unavailable")),{signal,once:true});
    img.addEventListener("load",()=>{
      if(!ready())return;
      canvas.replaceChildren(img);refreshFit();
      // Long till receipts are more usable from the top at their reading
      // width. The full-page overview remains one click away.
      widthMode=longDocument();fitMode=!widthMode;
      size(widthMode?widthFit():fit,widthMode?{x:.5,y:0}:{x:.5,y:.5});
      note.textContent=img.naturalWidth+" × "+img.naturalHeight+" px";
      stage.classList.add("reader-loaded");
      // The document arrives as a single physical sheet: constrained lift,
      // followed by a short damped settle. Never mutate its final geometry.
      if(!reduced())play(img,[
        {opacity:.35,transform:"translateY(7px) scale(.97)"},
        {opacity:1,transform:"translateY(0) scale(1)"}
      ],{duration:320,easing:"spring",spring:{visualDuration:.28,bounce:.08}});
    },{signal,once:true});
    img.src=url;
  }
  function destroy(){
    if(destroyed)return;
    destroyed=true;release();observer?.disconnect();ctl.abort();cancelWithin(host);
    if(img)img.removeAttribute("src");img=null;host.replaceChildren();
  }
  return {show,fail,destroy};
}
