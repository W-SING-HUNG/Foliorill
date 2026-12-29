// The shared signed-in navigation uses only static, same-origin destinations.
const paths = [
  ["app", "/app", "我的物品", "M3 4h18v16H3zM3 9h18M14 12h4M14 16h4"],
  [
    "import",
    "/import",
    "批量导入",
    "M7 3h8l4 4v14H5V3h2Zm8 0v5h4M9 14h6M12 11v6",
  ],
  [
    "backup",
    "/backup",
    "备份与迁移",
    "M4 4h16v16H4zM8 9h8M12 10v7m-4-4 4 4 4-4",
  ],
  [
    "account",
    "/account",
    "账户设置",
    "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM4 21v-2a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v2",
  ],
  ["guide", "/guide", "使用指南", "M5 4h14v17H5zM8 8h8m-8 4h8m-8 4h5"],
];
const icon = (path) =>
  '<svg viewBox="0 0 24 24" class="workspace-icon" aria-hidden="true"><path d="' +
  path +
  '"/></svg>';
const shortLabels = {
  app: "物品库",
  import: "导入",
  backup: "备份",
  account: "账户",
  guide: "指南",
};
const link = (active, [key, href, label, path]) =>
  '<a href="' +
  href +
  '" aria-label="' +
  label +
  '" ' +
  (key === active ? 'aria-current="page" class="rail-active"' : "") +
  ">" +
  icon(path) +
  '<span class="rail-label">' +
  label +
  '</span><span class="rail-compact-label" aria-hidden="true">' +
  shortLabels[key] +
  "</span></a>";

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
  rail.setAttribute("aria-label", "工作台");
  rail.innerHTML =
    '<a href="/" class="rail-brand" aria-label="物续笺 Foliorill 官网"><img src="/assets/mark.svg" width="35" height="35" alt=""/><span><strong>物续笺</strong><small lang="en">Foliorill</small></span></a>' +
    '<div class="rail-content"><div class="rail-caption">工作区</div><nav aria-label="档案管理">' +
    paths
      .slice(0, 3)
      .map((p) => link(active, p))
      .join("") +
    '</nav><div class="rail-caption rail-settings-title">设置</div><nav aria-label="账户与帮助">' +
    paths
      .slice(3)
      .map((p) => link(active, p))
      .join("") +
    "</nav></div>" +
    '<div class="rail-bottom"><div class="rail-note"><span lang="en">FOLIORILL</span><small>我的物品档案</small></div></div>';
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
      crumb.innerHTML = '<span aria-hidden="true">▦</span><span>工作台</span><span aria-hidden="true">/</span><strong></strong>';
      crumb.querySelector("strong").textContent = paths.find((p) => p[0] === active)[2];
      header.prepend(crumb);
    }
    if (!header.querySelector(".account-link")) {
      accountLink = document.createElement("a");
      accountLink.className = "workspace-account-link";
      accountLink.href = "/account";
      accountLink.setAttribute("aria-label", "账户设置");
      accountLink.innerHTML = '<span class="workspace-account-avatar" aria-hidden="true">' + icon(paths[3][3]) + '</span><span>账户</span>';
      if (active === "account") accountLink.setAttribute("aria-current", "page");
      header.append(accountLink);
    }
    menu = document.createElement("details");
    menu.className = "workspace-menu";
    menu.innerHTML =
      '<summary aria-label="打开工作区导航">' +
      icon("M4 6h16M4 12h16M4 18h16") +
      '</summary><div class="workspace-menu-links" role="navigation" aria-label="工作区导航">' +
      paths.map((p) => link(active, p)).join("") +
      "</div>";
    header.append(menu);
    menu.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        menu.open = false;
        menu.querySelector("summary")?.focus();
      }
    });
    document.addEventListener(
      "pointerdown",
      (event) => {
        if (menu.open && !menu.contains(event.target)) menu.open = false;
      },
      { signal: events.signal },
    );
  }
  const disposeViewport = mountTouchInputVisibility();
  disposeRail = () => {
    events.abort();
    disposeViewport();
    rail.remove();
    menu?.remove();
    crumb?.remove();
    accountLink?.remove();
    document.body.classList.remove("workspace-shell");
  };
  return unmountWorkspaceRail;
}
