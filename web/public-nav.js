"use strict";
(() => {
  // The same public pages work before and after login; sample data always stays local.
  const labels=document.querySelectorAll("[data-session-label]");
  if(!labels.length)return;
  const controller=new AbortController();
  const t=setTimeout(()=>controller.abort(),3500);
  fetch("/api/auth/me",{credentials:"same-origin",cache:"no-store",signal:controller.signal})
    .then(async response=>{
      if(!response.ok||!(await response.json()).user)return;
      for(const label of labels){
        const link=label.closest("a");
        if(link?.getAttribute("href")==="/register")link.href="/app";
        else if(link?.getAttribute("href")==="/login")link.href="/account";
        else continue;
        label.textContent=label.dataset.sessionLabel;
      }
    })
    .catch(()=>{})
    .finally(()=>clearTimeout(t));
})();

(() => {
  const menu=document.querySelector(".overview-menu");
  if(!menu)return;
  const summary=menu.querySelector("summary");
  menu.addEventListener("focusout",event=>{
    if(menu.open&&event.relatedTarget&&!menu.contains(event.relatedTarget))menu.open=false;
  });
  menu.addEventListener("toggle",()=>summary?.setAttribute("aria-label",menu.open?"关闭产品导航":"打开产品导航"));
  document.addEventListener("pointerdown",event=>{
    if(menu.open&&!menu.contains(event.target))menu.open=false;
  });
  document.addEventListener("keydown",event=>{
    if(event.key==="Escape"&&menu.open){
      menu.open=false;summary?.focus();event.preventDefault();
    }
  });
  menu.addEventListener("click",event=>{
    if(event.target.closest(".overview-menu-panel a"))menu.open=false;
  });
  const compact=matchMedia("(max-width:760px)");
  compact.addEventListener("change",()=>{menu.open=false});
})();
