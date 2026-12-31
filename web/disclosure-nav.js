import {play, cancel} from "./motion-runtime.js";
import {t, onLocaleChange} from "./locale.js";

// Native disclosure links retain their usual Tab and Enter behavior.
export function mountNavigation(menu, title) {
  const events = new AbortController(), options = {signal:events.signal};
  const trigger = menu.querySelector("summary"), panel = trigger?.nextElementSibling;
  if (!panel) return () => events.abort();
  menu.classList.add("nav-disclosure"); panel.classList.add("nav-sheet");
  const caption = document.createElement("span");
  caption.className = "nav-sheet-caption"; caption.textContent = t(title+".caption");
  caption.setAttribute("aria-hidden","true");
  panel.prepend(caption);
  const opened = () => trigger.setAttribute("aria-label",t(menu.open?"nav.close":"nav.open",{title:t(title)}));
  // These queries mirror the disclosure breakpoints in the two header styles.
  const compact = matchMedia(menu.matches(".overview-menu") ? "(max-width:760px)" : "(max-width:1000px)");
  let frame = 0, watcher = 0, measured = "", measuredCompact = null;
  const stopWatch = () => {clearTimeout(watcher);watcher=0;};
  function dismiss() {
    stopWatch();cancelAnimationFrame(frame);cancel(panel);
    menu.open=false;opened();
  }
  function unavailable() {
    // CSS layout, not a potentially stale media-query notification, is authoritative.
    return !menu.getClientRects().length;
  }
  function place() {
    if (!menu.open) return;
    if (unavailable()) { dismiss(); return; }
    // Horizontal positioning belongs to the shared CSS grid even before
    // this enhancement arrives. Only refine available height on small screens.
    const rect = panel.getBoundingClientRect();
    panel.style.setProperty("--nav-sheet-space",Math.max(96,innerHeight-rect.top-12)+"px");
    measured=innerWidth+"/"+innerHeight;measuredCompact=compact.matches;
  }
  // Some mobile viewports update responsive CSS without firing any geometry
  // notification. Check the actual visible state only while the menu is open;
  // never keep a polling timer running after the menu is dismissed.
  function watch() {
    stopWatch();
    if (!menu.open) return;
    if (!menu.isConnected || document.hidden) { dismiss(); return; }
    // The viewport dimensions and media-query result are cheap signals.
    // Inspect actual CSS geometry only when a signal changes. A stable open
    // menu performs no repeated layout reads, even if an event was missed.
    if (measured!==innerWidth+"/"+innerHeight || measuredCompact!==compact.matches) place();
    if (menu.open) watcher=setTimeout(watch,120);
  }
  const observer=typeof ResizeObserver==="function" ? new ResizeObserver(()=>{
    if(menu.open&&unavailable())dismiss();
  }) : null;
  observer?.observe(menu);
  compact.addEventListener("change",()=>{if(menu.open)place();},options);
  const unbindLocale=onLocaleChange(()=>{caption.textContent=t(title+".caption");opened();if(menu.open)place();});
  opened();
  if (menu.open) { place();watch(); } // The native menu may already have opened.
  menu.addEventListener("toggle",() => {
    opened(); cancel(panel);stopWatch();
    if (!menu.open) return;
    place();watch();
    if (menu.open) play(panel, [
      {opacity:.88,transform:"translateY(-5px)"}, {opacity:1,transform:"translateY(0)"}
    ], {duration:230,easing:"spring",spring:{visualDuration:.21,bounce:0}});
  }, options);
  menu.addEventListener("focusout", e => {
    if (menu.open&&e.relatedTarget&&!menu.contains(e.relatedTarget)) dismiss();
  }, options);
  document.addEventListener("keydown", e => {
    if (e.key !== "Escape" || !menu.open) return;
    dismiss();trigger.focus({preventScroll:true});e.preventDefault();
  }, options);
  document.addEventListener("pointerdown", e => {
    if (menu.open&&!menu.contains(e.target)) dismiss();
  }, options);
  menu.addEventListener("click", e => {
    if (menu.open&&e.target.closest("a[href]")) {const language=e.target.closest("[data-locale-choice]");dismiss();if(language)trigger.focus({preventScroll:true});}
  }, options);
  window.addEventListener("resize",() => {
    if (!menu.open) return;
    if (unavailable()) { dismiss(); return; }
    cancelAnimationFrame(frame);frame=requestAnimationFrame(place);
  }, options);
  document.addEventListener("visibilitychange",()=>{if(document.hidden&&menu.open)dismiss();},options);
  window.addEventListener("pagehide", dismiss, options);
  return () => { events.abort();unbindLocale();observer?.disconnect();dismiss();cancelAnimationFrame(frame); };
}
