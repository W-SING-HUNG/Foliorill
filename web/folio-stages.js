// An archive index is fully readable with ordinary links before enhancement.
import { play, cancelWithin, reduced } from './motion-runtime.js';
const svgNS='http://www.w3.org/2000/svg';
const shapes={
  record:'M8 3 L312 3 L312 185 L302 180 L291 186 L280 180 L269 186 L258 180 L247 186 L236 180 L225 186 L214 180 L203 186 L192 180 L181 186 L170 180 L159 186 L148 180 L137 186 L126 180 L115 186 L104 180 L93 186 L82 180 L71 186 L60 180 L49 186 L38 180 L27 186 L16 180 L8 185 Z',
  dates:'M9 9 L66 9 L70 3 L103 3 L106 9 L218 9 L222 3 L255 3 L258 9 L311 9 Q316 9 316 15 L316 180 Q316 186 308 186 L12 186 Q4 186 4 179 L4 16 Q4 9 9 9 Z',
  service:'M8 3 L281 3 L313 31 L313 184 L8 184 Z',
  handoff:'M15 7 L305 7 Q313 7 313 15 L313 82 Q295 94 313 106 L313 175 Q313 183 305 183 L15 183 Q7 183 7 175 L7 106 Q25 94 7 82 L7 15 Q7 7 15 7 Z'
};
function mount(book){
  const links=[...book.querySelectorAll('[data-folio-tab]')],panels=[...book.querySelectorAll('[data-folio-scene]')],index=book.querySelector('.folio-switches');
  if(links.length!==4||panels.length!==links.length||!index)return;
  const media=matchMedia('(prefers-reduced-motion: reduce)');
  let interpolate=null,loading=null,run=0,raf=0,paper=null,current=0,visibleShape=shapes.record;
  const load=()=>{
    if(!loading&&!reduced()) loading=import('./vendor/d3-interpolate-path-2.3.0.js')
      .then(m=>{interpolate=m.interpolatePath},()=>{});
  };
  // Delay this visual dependency until the document index is approached.
  if('IntersectionObserver' in window){const observer=new IntersectionObserver(entries=>{
    if(entries.some(e=>e.isIntersecting)){load();observer.disconnect();}
  },{rootMargin:'220px'});observer.observe(book);}else load();
  function finalShape(){
    ++run;cancelAnimationFrame(raf);raf=0;
    const end=shapes[links[current].dataset.folioTab];
    visibleShape=end;paper?.setAttribute('d',end);
  }
  function shapeTo(key,animate){
    ++run;cancelAnimationFrame(raf);raf=0;
    const token=run,target=shapes[key],previous=visibleShape;
    if(!animate||!interpolate||reduced()||document.hidden){finalShape();return;}
    const origin=interpolate(previous,target);
    const start=performance.now(),duration=365;
    const update=now=>{
      if(token!==run)return;
      if(media.matches||document.hidden){finalShape();return;}
      const t=Math.min(1,Math.max(0,(now-start)/duration));
      // Ease into the exact target rather than bouncing a document edge.
      const phase=1-(1-t)**3;
      visibleShape=t===1?target:origin(phase);
      paper.setAttribute('d',visibleShape);
      if(t<1)raf=requestAnimationFrame(update);else raf=0;
    };
    update(start);
  }
  function change(n,animate,focus=false){
    if(n<0||n>=links.length)return;
    const previous=current;current=n;const key=links[n].dataset.folioTab;
    cancelWithin(book);book.dataset.state=key;
    links.forEach((link,i)=>{link.setAttribute('aria-selected',String(i===n));link.tabIndex=i===n?0:-1;});
    panels.forEach((panel,i)=>{panel.hidden=i!==n;});
    const panel=panels[n],specimen=panel.querySelector('.folio-specimen');
    if(!paper){
      const svg=document.createElementNS(svgNS,'svg');svg.setAttribute('viewBox','0 0 320 190');svg.setAttribute('preserveAspectRatio','none');svg.setAttribute('aria-hidden','true');svg.setAttribute('class','folio-sheet-shape');svg.setAttribute('focusable','false');
      paper=document.createElementNS(svgNS,'path');svg.append(paper);
    }
    specimen.prepend(paper.parentNode);
    const direction=n>previous?1:-1,changed=animate&&n!==previous;
    shapeTo(key,changed);
    if(changed){
      play(panel.querySelector('.folio-story'),[{opacity:.84,transform:'translateY(5px)'},{opacity:1,transform:'translateY(0)'}],{duration:225});
      play(specimen,[{transform:'translateX('+direction*6+'px) rotate('+direction*.8+'deg)'},{transform:'translateX(0) rotate(0)'}],{duration:330,easing:'spring',spring:{visualDuration:.27,bounce:.03}});
      play(panel.querySelector('.folio-paper-main'),[{opacity:.75,transform:'translateY(3px)'},{opacity:1,transform:'translateY(0)'}],{duration:230,delay:40});
    }
    if(focus)links[n].focus({preventScroll:true});
  }
  index.setAttribute('role','tablist');
  links.forEach((link,i)=>{
    const panel=panels[i];link.setAttribute('role','tab');link.setAttribute('aria-controls',panel.id);
    panel.setAttribute('role','tabpanel');panel.setAttribute('aria-labelledby',link.id);panel.tabIndex=0;
    link.addEventListener('click',e=>{
      if(e.metaKey||e.ctrlKey||e.altKey||e.shiftKey)return;
      e.preventDefault();load();if(i!==current)change(i,true);
    });
    link.addEventListener('keydown',e=>{
      const next=e.key==='ArrowRight'?(i+1)%links.length:e.key==='ArrowLeft'?(i+links.length-1)%links.length:e.key==='Home'?0:e.key==='End'?links.length-1:e.key===' '?i:-1;
      if(next!==-1){e.preventDefault();load();change(next,next!==current,true);}
    });
  });
  const hashIndex=()=>panels.findIndex(panel=>'#'+panel.id===location.hash);
  change(Math.max(hashIndex(),0),false);book.dataset.ready='true';
  media.addEventListener('change',e=>{if(e.matches){finalShape();cancelWithin(book);}else load();});
  document.addEventListener('visibilitychange',()=>{if(document.hidden)finalShape();});window.addEventListener('pagehide',finalShape);
  window.addEventListener('hashchange',()=>{const n=hashIndex();if(n!==-1)change(n,false);});
}
for(const book of document.querySelectorAll('[data-folio-book]'))mount(book);
