import {mountNavigation} from "./disclosure-nav.js";
import {t, locale, region, localizeDocument, onLocaleChange} from "./locale.js";
// The shared signed-in navigation uses only static, same-origin destinations.
const paths = [
  ["app", "/app", "nav.items", "M3 4h18v16H3zM3 9h18M14 12h4M14 16h4"],
  [
    "import",
    "/import",
    "workspace.import",
    "M7 3h8l4 4v14H5V3h2Zm8 0v5h4M9 14h6M12 11v6",
  ],
  [
    "backup",
    "/backup",
    "workspace.backup",
    "M4 4h16v16H4zM8 9h8M12 10v7m-4-4 4 4 4-4",
  ],
  [
    "account",
    "/account",
    "workspace.account",
    "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM4 21v-2a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v2",
  ],
  ["guide", "/guide", "nav.guide", "M5 4h14v17H5zM8 8h8m-8 4h8m-8 4h5"],
];
const icon = (path) =>
  '<svg viewBox="0 0 24 24" class="workspace-icon" aria-hidden="true"><path d="' +
  path +
  '"/></svg>';
const shortLabels = {
  app: "workspace.short.items",
  import: "workspace.short.import",
  backup: "workspace.short.backup",
  account: "nav.account",
  guide: "workspace.short.guide",
};
const link = (active, [key, href, label, path]) =>
  '<a href="' + href + '" aria-label="' + t(label) + '" data-l10n-attr="aria-label:'+label+'" ' +
  (key === active ? 'aria-current="page" class="rail-active"' : "") +
  ">" + icon(path) + '<span class="rail-label" data-l10n="'+label+'">' + t(label) +
  '</span><span class="rail-compact-label" aria-hidden="true" data-l10n="'+shortLabels[key]+'">' +
  t(shortLabels[key]) + "</span></a>";
const languageChooser=()=>'<label class="locale-chooser workspace-locale"><span class="workspace-locale-caption" data-l10n="common.language">语言</span><select data-locale-select data-l10n-attr="aria-label:common.language,title:common.language"><option value="zh-CN" lang="zh-CN">简体中文</option><option value="en" lang="en">English</option></select></label>';
const regionChooser=()=>'<label class="locale-chooser workspace-locale workspace-region"><span class="workspace-locale-caption" data-l10n="common.region">地区格式</span><select data-region-select data-l10n-attr="aria-label:common.region,title:common.region"><option value="zh-CN" data-l10n="workspace.regionChina">中国</option><option value="en-US" data-l10n="workspace.regionUS">美国</option><option value="en-GB" data-l10n="workspace.regionUK">英国</option></select></label>';
const preferences=()=>languageChooser()+regionChooser();


// Keep an active text control visible when a touch interface changes its viewport.
export function mountTouchInputVisibility() {
  // Keep focused inputs in view when a touch viewport is resized (including browser keyboard space).
  // No viewport or user agent assumptions change the editor's contents.
  const events = new AbortController();
  let viewportFrame = 0;
  const onViewportResize = () => {
    cancelAnimationFrame(viewportFrame);
    viewportFrame = requestAnimationFrame(() => {
      if (!matchMedia("(any-pointer: coarse)").matches) return;
      const node = document.activeElement;
      if (
        !(node instanceof HTMLElement) ||
        !node.matches(
          "textarea,input:not([type=checkbox]):not([type=radio]):not([type=file]):not([type=button]):not([type=submit]):not([type=hidden])",
        )
      )
        return;
      const viewport = window.visualViewport,
        top = viewport?.offsetTop || 0,
        height = viewport?.height || innerHeight;
      const rect = node.getBoundingClientRect();
      if (rect.top < top + 6 || rect.bottom > top + height - 12) {
        node.scrollIntoView({
          block: rect.height > height - 24 ? "start" : "nearest",
          inline: "nearest",
          behavior: "auto",
        });
      }
    });
  };
  window.addEventListener("resize", onViewportResize, {
    signal: events.signal,
  });
  window.visualViewport?.addEventListener("resize", onViewportResize, {
    signal: events.signal,
  });
  return () => {
    events.abort();
    cancelAnimationFrame(viewportFrame);
  };
}

let disposeRail = null;
export function unmountWorkspaceRail() {
  disposeRail?.();
  disposeRail = null;
}
export function mountWorkspaceRail(active) {
  if (!paths.some((p) => p[0] === active) || disposeRail !== null)
    return unmountWorkspaceRail;
  const events = new AbortController();
  let menu = null,
    crumb = null,
    accountLink = null;
  document.body.classList.add("workspace-shell");
  const rail = document.createElement("aside");
  rail.className = "workspace-rail";
  rail.setAttribute("data-l10n-attr", "aria-label:workspace.title");
  rail.innerHTML =
    '<a href="/" class="rail-brand" data-l10n-attr="aria-label:public.brandHome"><img src="/assets/mark.svg" width="35" height="35" alt=""/><span><strong data-l10n="public.brand">物续笺</strong><small lang="en">Foliorill</small></span></a>' +
    '<div class="rail-content"><div class="rail-caption" data-l10n="workspace.area">工作区</div><nav data-l10n-attr="aria-label:workspace.records">' +
    paths
      .slice(0, 3)
      .map((p) => link(active, p))
      .join("") +
    '</nav><div class="rail-caption rail-settings-title" data-l10n="workspace.settings">设置</div><nav data-l10n-attr="aria-label:workspace.help">' +
    paths
      .slice(3,4)
      .map((p) => link(active, p))
      .join("") +
    preferences() + link(active,paths[4]) + "</nav></div>" +
    '<div class="rail-bottom"><div class="rail-note"><span lang="en">FOLIORILL</span><small data-l10n="workspace.tagline">我的物品档案</small></div></div>';
  const skip = document.querySelector(".skip-link");
  if (skip) skip.after(rail);
  else document.body.prepend(rail);
  const header =
    document.querySelector(".top-inner,.mast,.head-inner,.backup-top nav") ||
    document.querySelector("header");
  if (header) {
    if (!header.querySelector(".workspace-location,.workspace-crumb")) {
      crumb = document.createElement("span");
      crumb.className = "workspace-crumb";
      crumb.innerHTML = '<span aria-hidden="true">▦</span><span data-l10n="workspace.title">工作台</span><span aria-hidden="true">/</span><strong></strong>';
      crumb.querySelector("strong").dataset.l10n=paths.find((p) => p[0] === active)[2];
      header.prepend(crumb);
    }
    if (!header.querySelector(".account-link")) {
      accountLink = document.createElement("a");
      accountLink.className = "workspace-account-link";
      accountLink.href = "/account";
      accountLink.setAttribute("data-l10n-attr", "aria-label:workspace.account");
      accountLink.innerHTML = '<span class="workspace-account-avatar" aria-hidden="true">' + icon(paths[3][3]) + '</span><span data-l10n="nav.account">账户</span>';
      if (active === "account") accountLink.setAttribute("aria-current", "page");
      header.append(accountLink);
    }
    menu = document.createElement("details");
    menu.className = "workspace-menu";
    menu.innerHTML =
      '<summary aria-label="打开工作区导航">' +
      icon("M4 6h16M4 12h16M4 18h16") +
      '</summary><div class="workspace-menu-links" role="navigation" data-l10n-attr="aria-label:nav.workspace">' +
      paths.slice(0,4).map((p) => link(active, p)).join("") + preferences() + link(active,paths[4]) +
      "</div>";
    header.append(menu);
    events.signal.addEventListener("abort", mountNavigation(menu, "nav.workspace"), {once:true});
  }
  localizeDocument(rail);if(header)localizeDocument(header);
  for(const scope of [rail,menu]){for(const select of scope?.querySelectorAll("[data-locale-select]")||[])select.value=locale();for(const select of scope?.querySelectorAll("[data-region-select]")||[])select.value=region();}
  // Only a successful preference change reaches this callback. A rejected
  // change retains the native control and the shared feedback; no route leaves
  // the user's current work. Restore focus to the original disclosure button.
  const disposePreferences=onLocaleChange(()=>{
    if(menu?.isConnected&&menu.open&&menu.getClientRects().length){
      menu.open=false;menu.querySelector("summary")?.focus({preventScroll:true});
    }
  });
  const disposeViewport = mountTouchInputVisibility();
  disposeRail = () => {
    events.abort();
    disposeViewport();
    disposePreferences();
    rail.remove();
    menu?.remove();
    crumb?.remove();
    accountLink?.remove();
    document.body.classList.remove("workspace-shell");
  };
  return unmountWorkspaceRail;
}
