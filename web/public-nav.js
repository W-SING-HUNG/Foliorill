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

const productNavigation = document.querySelector(".overview-menu");
if (productNavigation) {
  import("./disclosure-nav.js")
    .then(({mountNavigation}) => mountNavigation(productNavigation, "产品导航"))
    .catch(() => {}); // Native disclosure and links remain usable without enhancement.
}
