import {play,stagger,cancelWithin} from "./public-motion.js";
const search=document.querySelector("#guide-search"),clear=document.querySelector("#clear-search"),state=document.querySelector("#search-state"),sections=[...document.querySelectorAll(".guide-section")],links=[...document.querySelectorAll(".guide-index nav a")];
const clean=s=>s.trim().toLocaleLowerCase().replace(/\s+/gu," ");
function filter(){const q=clean(search.value),terms=q.split(" ").filter(Boolean);let seen=0;
 const newly=[];
 for(const node of sections){const corpus=clean(node.textContent+" "+node.dataset.terms);const visible=terms.every(term=>corpus.includes(term));if(visible&&node.hidden)newly.push(node);if(!visible&&!node.hidden)cancelWithin(node);node.hidden=!visible;if(visible)seen++;}
 const delay=stagger(22);newly.forEach((node,i)=>{
  const heading=node.querySelector('h2');play(heading,[{opacity:.9,transform:'translateY(3px)'},{opacity:1,transform:'translateY(0)'}],{duration:260,delay:delay(i,newly.length)});
 });
 links.forEach(link=>{const section=document.getElementById(link.hash.slice(1));link.hidden=section?.hidden===true;});
 clear.hidden=!q;state.textContent=q?"找到 "+seen+" 个章节":"";document.querySelector("#no-results").hidden=seen!==0;
}
function activate(){links.forEach(link=>link.hash===location.hash?link.setAttribute("aria-current","location"):link.removeAttribute("aria-current"));}
clear.addEventListener("click",()=>{search.value="";filter();search.focus();});
search.addEventListener("input",filter);window.addEventListener("hashchange",()=>{if(location.hash){search.value="";filter();}activate();});filter();activate();
