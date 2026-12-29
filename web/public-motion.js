import {play, enter, cancel, cancelAll, cancelWithin, reduced, stagger} from './motion-runtime.js';

/* Public flows share the same local motion engine as the workspace. */
const canAnimate=()=>!reduced()&&!document.hidden;
export {play, enter, cancel, cancelAll, cancelWithin, reduced, stagger};

export function indicator(box,selected){
  if(!box||!selected)return;
  const place=()=>{
    const from=box.getBoundingClientRect(),to=selected.getBoundingClientRect();
    if(!to.width)return;
    box.style.setProperty("--active-left",to.left-from.left+box.scrollLeft+"px");
    box.style.setProperty("--active-width",to.width+"px");
    box.classList.add("has-indicator");
  };
  place();
  if(typeof ResizeObserver==="function"){
    if(!box.folioResize)box.folioResize=new ResizeObserver(()=>box.folioPlace?.());
    box.folioPlace=place;
    box.folioResize.observe(box);
  }
}
export function reveal(nodes){
  if(!canAnimate()||typeof IntersectionObserver!=="function")return;
  const observer=new IntersectionObserver(entries=>{
    entries.forEach(entry=>{
      if(!entry.isIntersecting)return;
      observer.unobserve(entry.target);
      // A section is already readable before this embellishment starts.
      play(entry.target,[{transform:'translateY(8px)',opacity:.94},{transform:'translateY(0)',opacity:1}],{duration:380});
    });
  },{threshold:.16});
  nodes.forEach(el=>observer.observe(el));
}
window.folioMotion={play,enter,cancel,cancelAll,cancelWithin,indicator,reduced,reveal,stagger};
function mount(){
  reveal([...document.querySelectorAll(".overview-heading,.proof-media,.guide-hero,.demo-end")]);
  for(const item of document.querySelectorAll('.start-faq details,.guide-section details'))item.addEventListener('toggle',()=>{
    if(!item.open){cancelWithin(item);return;}
    const content=[...item.children].filter(el=>el.tagName!=='SUMMARY'),delay=stagger(22);
    content.forEach((node,i)=>play(node,[{opacity:.95,transform:'translateY(3px)'},{opacity:1,transform:'translateY(0)'}],{duration:240,delay:delay(i,content.length)}));
  });
  const hero=document.querySelector(".hero");
  if(hero){
    const parts=[...hero.querySelectorAll(".hero-copy>.kicker,.hero-copy>h1,.hero-copy>.intro,.hero-actions,.hero-promises")],delay=stagger(38);
    parts.forEach((el,i)=>play(el,[{transform:'translateY(9px)',opacity:.96},{transform:'translateY(0)',opacity:1}],{duration:460,delay:delay(i,parts.length)}));
    play(hero.querySelector('.object-hero'),[{transform:'translateY(13px) scale(.99)',opacity:.97},{transform:'translateY(0) scale(1)',opacity:1}],{duration:590,delay:40,easing:'spring',spring:{visualDuration:.46,bounce:0}});
  }
}
if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",mount,{once:true});else mount();
