"use strict";
import("./locale.js").then(({t,locale,region,formatCivilDate,formatAmount,onLocaleChange})=>{
  const labels=document.querySelectorAll("[data-session-label]");
  let signedIn=false;
  const syncSession=()=>{
    if(!signedIn)return;
    for(const label of labels){
      const link=label.closest("a");
      if(link?.getAttribute("href")==="/register")link.href="/app";
      else if(link?.getAttribute("href")==="/login")link.href="/account";
      label.textContent=t(label.dataset.sessionLabel);
    }
  };
  const localizeFormats=()=>{
    const language=locale()==="en"?"en":"zh";
    for(const node of document.querySelectorAll(".proof-media [data-en-src],.proof-media [data-en-srcset]")){
      for(const name of ["src","srcset","width","height"]){
        const value=node.getAttribute("data-"+language+"-"+name);
        if(!value)continue;
        if((name==="src"||name==="srcset")?!/^\/assets\/showcase\/[a-zA-Z0-9.-]+\.webp$/.test(value):!/^\d{1,4}$/.test(value)||Number(value)<1||Number(value)>8192)continue;
        if(node.getAttribute(name)!==value)node.setAttribute(name,value);
      }
    }
    for(const node of document.querySelectorAll("[data-civil-date]")){
      const date=node.dataset.civilDate;
      node.textContent=region()==="zh-CN"&&node.hasAttribute("data-civil-iso")?date:formatCivilDate(date);
    }
    for(const node of document.querySelectorAll("[data-civil-amount]")){
      const code=node.dataset.currency,amount=Number(node.dataset.civilAmount);
      node.textContent=region()==="zh-CN"?(node.hasAttribute("data-currency-code")?code+" ":"¥ ")+amount.toLocaleString("en-US",{minimumFractionDigits:2,maximumFractionDigits:2}):formatAmount(amount,code);
    }
    for(const link of document.querySelectorAll("a[data-locale-choice]")){
      const url=new URL(location.href);
      url.searchParams.set("lang",link.dataset.localeChoice);
      link.href=url.pathname+url.search+url.hash;
    }
  };
  syncSession();localizeFormats();
  onLocaleChange(()=>{syncSession();localizeFormats();});
  window.addEventListener("hashchange",localizeFormats);
  if(labels.length){
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),3500);
    fetch("/api/auth/me",{credentials:"same-origin",cache:"no-store",signal:controller.signal})
      .then(async response=>{if(response.ok&&(await response.json()).user){signedIn=true;syncSession();}})
      .catch(()=>{})
      .finally(()=>clearTimeout(timer));
  }
  // A compact native language disclosure works even before enhancement arrives.
  const switcher=document.querySelector(".locale-switch");
  if(switcher){
    const trigger=switcher.querySelector("summary");
    const dismiss=()=>{switcher.open=false;};
    switcher.addEventListener("focusout",event=>{if(event.relatedTarget&&!switcher.contains(event.relatedTarget))dismiss();});
    document.addEventListener("pointerdown",event=>{if(switcher.open&&!switcher.contains(event.target))dismiss();});
    switcher.addEventListener("click",event=>{if(event.target.closest("a[data-locale-choice]")){dismiss();trigger.focus({preventScroll:true});}});
    document.addEventListener("keydown",event=>{if(event.key==="Escape"&&switcher.open){dismiss();trigger.focus({preventScroll:true});event.preventDefault();}});
    matchMedia("(max-width:760px)").addEventListener("change",()=>{if(!switcher.getClientRects().length)dismiss();});
  }
}).catch(()=>{});

const productNavigation = document.querySelector(".overview-menu");
if (productNavigation) {
  import("./disclosure-nav.js")
    .then(({mountNavigation}) => mountNavigation(productNavigation, "nav.product"))
    .catch(() => {}); // Native disclosure and links remain usable without enhancement.
}
