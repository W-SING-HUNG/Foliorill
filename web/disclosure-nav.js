import {play, cancel} from "./motion-runtime.js";

// Native disclosure links retain their usual Tab and Enter behavior.
export function mountNavigation(menu, title) {
  const events = new AbortController(), options = {signal:events.signal};
  const trigger = menu.querySelector("summary"), panel = trigger?.nextElementSibling;
  if (!panel) return () => events.abort();
  menu.classList.add("nav-disclosure"); panel.classList.add("nav-sheet");
  const caption = document.createElement("span");
  caption.className = "nav-sheet-caption"; caption.textContent = title;
  caption.setAttribute("aria-hidden","true");
  panel.prepend(caption);
  const opened = () => trigger.setAttribute("aria-label",(menu.open ? "关闭" : "打开")+title);
  let frame = 0;
  function place() {
    if (!menu.open) return;
    if (getComputedStyle(menu).display === "none") { menu.open = false; return; }
    panel.style.setProperty("--nav-sheet-offset","0px");
    const rect = panel.getBoundingClientRect(), edge = document.documentElement.clientWidth - 12;
    const offset = rect.left < 12 ? rect.left-12 : Math.max(0,rect.right-edge);
    panel.style.setProperty("--nav-sheet-offset",offset+"px");
    panel.style.setProperty("--nav-sheet-space",Math.max(96,innerHeight-rect.top-12)+"px");
  }
  opened();
  menu.addEventListener("toggle",() => {
    opened(); cancel(panel);
    if (!menu.open) return;
    place();
    if (menu.open) play(panel, [
      {opacity:.88,transform:"translateY(-5px)"}, {opacity:1,transform:"translateY(0)"}
    ], {duration:230,easing:"spring",spring:{visualDuration:.21,bounce:0}});
  }, options);
  menu.addEventListener("focusout", e => {
    if (e.relatedTarget && !menu.contains(e.relatedTarget)) menu.open = false;
  }, options);
  document.addEventListener("keydown", e => {
    if (e.key !== "Escape" || !menu.open) return;
    menu.open=false;trigger.focus({preventScroll:true});e.preventDefault();
  }, options);
  document.addEventListener("pointerdown", e => {
    if (!menu.contains(e.target)) menu.open = false;
  }, options);
  menu.addEventListener("click", e => {
    if (e.target.closest("a[href]")) menu.open = false;
  }, options);
  window.addEventListener("resize",() => {
    if (!menu.open) return;
    cancelAnimationFrame(frame);frame=requestAnimationFrame(place);
  }, options);
  window.addEventListener("pagehide", () => {menu.open=false;}, options);
  return () => { events.abort();cancelAnimationFrame(frame);cancel(panel); };
}
