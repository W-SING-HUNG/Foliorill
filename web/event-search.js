import { enter, cancelWithin } from "./motion-runtime.js";

import { RECORD_PAGE_SIZE, matchingRecords, eventKind } from "./event-search-core.js";
export { recordSearchState } from "./event-search-core.js";

export function mountRecordSearch(root,{records,state,renderRows,selected,onLayout=()=>{},locked=()=>false}) {
  if (!root) return {updateSelection:()=>{}};
  const kinds=[...new Set(records.map(eventKind))].sort((a,b)=>a.localeCompare(b,"zh"));
  if (!kinds.includes(state.kind)) state.kind="";
  const searchable=records.length>RECORD_PAGE_SIZE || Boolean(state.query || state.kind);
  const results=document.createElement("div");
  results.className="record-search-results";
  const total=records.length;
  if (!searchable) {
    state.page=0;
    results.innerHTML=renderRows(records);
    root.replaceChildren(results);
    return {updateSelection:()=>{}};
  }
  root.innerHTML='<div class="record-search-controls" role="search" aria-label="使用记录筛选">'+
    '<label><span>查找记录</span><input aria-label="查找记录" type="search" maxlength="180" placeholder="标题、维修编号、日期"></label>'+
    '<label><span>记录类型</span><select aria-label="记录类型"></select></label></div>'+
    '<div class="record-search-meta"><p class="record-search-status" role="status" aria-live="polite" tabindex="-1"></p>'+
    '<button type="button" class="btn btn-quiet record-search-clear" hidden>清除筛选</button></div>';
  root.append(results);
  const footer=document.createElement("div");
  footer.className="record-search-pages";
  footer.innerHTML='<button type="button" class="btn" data-record-page="-1">上一页</button><span></span><button type="button" class="btn" data-record-page="1">下一页</button>';
  root.append(footer);
  const status=root.querySelector(".record-search-status"), search=root.querySelector("input"),
    selector=root.querySelector("select"), clear=root.querySelector(".record-search-clear"),
    previous=footer.querySelector('[data-record-page="-1"]'), next=footer.querySelector('[data-record-page="1"]');
  selector.append(new Option("全部类型",""),...kinds.map(kind=>new Option(kind,kind)));
  search.value=state.query;selector.value=state.kind;
  let visible=[], matched=0;
  function updateSelection() {
    const start=state.page*RECORD_PAGE_SIZE;
    const count=label=>{
      const part=document.createElement("span");
      part.className="record-search-count";
      part.textContent=label;
      return part;
    };
    status.replaceChildren();
    if (matched) status.append(count("第 "+(start+1)+"–"+(start+visible.length)+" 条，"),count("共 "+matched+" 条"));
    else status.append(count("找到 0 条"));
    if(matched!==total)status.append(count("（全部 "+total+" 条）"));
    const chosen=selected?.();
    if (chosen) {
      const inside=visible.filter(record=>chosen.has(record.id)).length;
      const outside=chosen.size-inside;
      const selection=document.createElement("span");
      selection.className="record-search-selection";
      selection.append(count("已选 "+chosen.size+" 条"+(outside?"，":"")));
      if(outside)selection.append(count("另有 "+outside+" 条"),document.createTextNode("已选记录不在当前页"));
      status.append(selection);
    }
  }
  function render(animate=false) {
    const matches=matchingRecords(records,state);
    matched=matches.length;
    const pages=Math.max(1,Math.ceil(matched/RECORD_PAGE_SIZE));
    state.page=Math.max(0,Math.min(state.page,pages-1));
    visible=matches.slice(state.page*RECORD_PAGE_SIZE,(state.page+1)*RECORD_PAGE_SIZE);
    cancelWithin(results);
    results.innerHTML=visible.length ? renderRows(visible) :
      '<p class="muted-empty record-search-empty">没有符合条件的记录。</p>';
    clear.hidden=!(state.query || state.kind);
    footer.hidden=pages<2;
    footer.querySelector("span").textContent="第 "+(state.page+1)+" / "+pages+" 页";
    previous.disabled=state.page===0;
    next.disabled=state.page===pages-1;
    updateSelection();
    onLayout();
    if (animate && visible.length) enter(results,{distance:3,duration:185});
  }
  function update() {
    if (locked()) return;
    state.query=search.value;state.kind=selector.value;state.page=0;
    render();
  }
  search.addEventListener("input",update);
  selector.addEventListener("change",update);
  clear.addEventListener("click",()=>{
    if (locked()) return;
    search.value="";selector.value="";update();
    search.focus({preventScroll:true});
  });
  footer.addEventListener("click",event=>{
    const button=event.target.closest("[data-record-page]");
    if (!button || button.disabled || locked()) return;
    state.page+=Number(button.dataset.recordPage);
    render(true);
    status.focus({preventScroll:true});
    root.scrollIntoView({block:"start"});
  });
  render();
  return {updateSelection};
}
