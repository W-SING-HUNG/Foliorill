// Serial numbers stay in the lookup field and the owner's detail view.
export function serialDialog({ib}) {
  return '<section data-serial-lookup><div class="dhead"><div><span class="eyebrow">物品库</span>'+
    '<h2 id="dialog-title">按序列号查找</h2></div>'+ib("close","","关闭","x")+'</div>'+
    '<div class="dbody serial-body"><form autocomplete="off">'+
    '<label class="field" for="serial-query"><span>序列号</span></label><div class="serial-input">'+
    '<input id="serial-query" type="text" role="searchbox" enterkeyhint="search" maxlength="180" required autofocus autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false" aria-describedby="serial-guide">'+
    '<button class="btn btn-primary" type="submit">查找</button></div>'+
    '<p id="serial-guide" class="hint">输入完整序列号或末四位，可查在用和已归档的物品。</p>'+
    '</form><p role="status" aria-live="polite" data-serial-status></p><div data-serial-list></div></div></section>';
}
export function bindSerialLookup(root,{initial,isCurrent,lookup,itemUrl,esc,safeError,icon}){
  const form=root.querySelector("form"),field=form.querySelector("input"),button=form.querySelector("button");
  const list=root.querySelector("[data-serial-list]"),status=root.querySelector("[data-serial-status]");
  let tick=0,items=[],shown=0;
  function clear(){
    tick++;items=[];shown=0;list.replaceChildren();status.textContent="";
    button.disabled=false;form.removeAttribute("aria-busy");
  }
  function more(){
    const start=shown;shown=Math.min(items.length,shown+20);
    list.querySelector("button")?.remove();
    const section=document.createElement("div");
    section.innerHTML=items.slice(start,shown).map(i=>{
      const identity=[i.brand,i.model,i.merchant,i.purchased_on].filter(Boolean).join(" · ");
      return '<a class="serial-match" href="'+esc(itemUrl(i.id))+'"><span><strong>'+esc(i.name)+'</strong>'+
        (identity?'<small>'+esc(identity)+'</small>':'')+'</span><span class="serial-state">'+
        (i.archived_at?'已归档':'在用')+'</span>'+icon("go")+'</a>';
    }).join("");
    list.append(section);
    if(start) section.querySelector("a")?.focus();
    if(items.length>shown){
      const next=document.createElement("button");
      next.type="button";next.className="btn";next.textContent="显示更多（"+shown+" / "+items.length+"）";
      next.addEventListener("click",more);list.append(next);
    }
  }
  async function submit(event){
    event?.preventDefault();
    const query=field.value.trim();
    clear();
    if(!query){field.focus();return;}
    const mark=tick;
    const current=()=>mark===tick && root.isConnected && isCurrent();
    button.disabled=true;form.setAttribute("aria-busy","true");status.textContent="正在查找…";
    try {
      const out=await lookup(query);
      if(!current())return;
      items=out.items;
      status.textContent=items.length?'找到 '+items.length+' 件物品':'没有匹配的物品，请核对序列号或末四位。';
      if(items.length)more();
    } catch(e) {
      if(current())status.textContent=safeError(e);
    } finally {
      if(current()){button.disabled=false;form.removeAttribute("aria-busy");}
    }
  }
  form.addEventListener("submit",submit);
  field.addEventListener("input",clear);
  if(initial){field.value=initial;void submit();}
}
