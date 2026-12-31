import {t,tn,locale,currencyName} from "./locale.js";
import currencyCodes from "./currencies.json" with {type:"json"};
import {play, cancelWithin} from "./motion-runtime.js";

const commonCurrencies = ["CNY","USD","EUR","GBP","HKD","JPY","SGD","CAD","AUD"];
const dateFields = ()=> [["return_until",t("itemEditor.return-deadline")],["warranty_until",t("itemEditor.warranty-deadline")]];

export function editorCategories(defaults, known, current) {
  const used=[...new Set([...known,current].filter(Boolean))].sort((a,b)=>a.localeCompare(b,locale()));
  const suggested=defaults.filter(value=>!used.includes(value));
  // Reserve a selector value that cannot collide with a user's existing category.
  let create="__new_category__";
  while(used.includes(create)||suggested.includes(create))create+="_";
  return {used,suggested,create};
}

function currencyOptions(current, esc) {
  let names;
  try {names=new Intl.DisplayNames([locale()],{type:"currency",fallback:"code"});}
  catch {}
  const all=[...new Set([...currencyCodes,current].filter(Boolean))];
  const promoted=commonCurrencies.filter(code=>all.includes(code));
  const rest=all.filter(code=>!promoted.includes(code)).sort();
  const option=code=>{
    let name=code;
    try {name=names?.of(code)||code;}catch {}
    return '<option value="'+esc(code)+'"'+(code===current?' selected':'')+'>'+esc(code+(name===code?"":" · "+name))+'</option>';
  };
  return ("<optgroup label=\""+t("itemEditor.common-currencies")+"\">")+promoted.map(option).join("")+'</optgroup>'+
    ("<optgroup label=\""+t("itemEditor.other-currencies-by-code")+"\">")+rest.map(option).join("")+'</optgroup>';
}

const searchIcon='<svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true"><circle cx="10.5" cy="10.5" r="5.5"/><path d="m15 15 4.5 4.5"/></svg>';
function searchablePicker(name,title,options,create="") {
  const id="item-"+name,search="item-"+name+"-search",query=search+"-query";
  return '<div class="editor-searchable" data-editor-picker="'+name+'"><div class="field editor-picker-field"><label for="'+id+'">'+title+'</label>'+
    '<div class="editor-picker-row"><select id="'+id+'" name="'+name+'"'+(create?' data-new-value="'+create+'"':'')+'>'+options+'</select>'+
    '<button type="button" class="btn editor-picker-toggle" aria-label="'+t("itemEditor.find",{field:title})+'" aria-controls="'+search+'" aria-expanded="false">'+searchIcon+'</button></div></div>'+
    '<div id="'+search+'" class="field editor-picker-panel" hidden>'+
    '<label for="'+query+'">'+(name==="currency"?t("itemEditor.find-a-currency-by-code-or-name"):t("itemEditor.find-a-category-by-name"))+'</label>'+
    '<input type="search" id="'+query+'" data-picker-query placeholder="'+(name==="currency"?t("itemEditor.e-g-chf-swiss-franc"):t("itemEditor.e-g-photography-equipment"))+'" autocomplete="off">'+
    '<div class="editor-picker-results" data-picker-results role="group" aria-label="'+t("itemEditor.results",{field:title})+'"></div>'+
    '<p class="hint" data-picker-note role="status" aria-live="polite"></p></div></div>';
}

export function findPickerChoices(choices, text) {
  const normal=s=>String(s).normalize("NFKC").toLocaleLowerCase().trim();
  const q=normal(text);
  if(!q)return [];
  return choices.map((choice,index)=>{
    const code=normal(choice.value),label=normal(choice.label),aliases=(choice.aliases||[]).map(normal);
    const rank=code===q||label===q?0:code.startsWith(q)||label.startsWith(q)?1:label.includes(q)||code.includes(q)||aliases.some(a=>a.includes(q))?2:3;
    return {choice,rank,index};
  }).filter(result=>result.rank<3).sort((a,b)=>a.rank-b.rank||a.index-b.index).map(result=>result.choice);
}

function mountPicker(root, onCreate) {
  const select=root.querySelector("select"), toggle=root.querySelector(".editor-picker-toggle"),
    panel=root.querySelector(".editor-picker-panel"), query=panel.querySelector("[data-picker-query]"),
    results=panel.querySelector("[data-picker-results]"), note=panel.querySelector("[data-picker-note]");
  const create=select.dataset.newValue;
  const choices=[...select.options].filter(option=>option.value&&option.value!==create).map(option=>({value:option.value,label:option.textContent,aliases:select.name==="currency"?[currencyName(option.value,"zh-CN"),currencyName(option.value,"en")]:[]}));
  function close(focus=false) {
    panel.hidden=true;toggle.setAttribute("aria-expanded","false");cancelWithin(panel);
    query.value="";results.replaceChildren();note.textContent="";
    if(focus)toggle.focus();
  }
  function pick(value) {
    if(select.disabled)return;
    close();select.value=value;select.dispatchEvent(new Event("change",{bubbles:true}));select.focus();
  }
  function render() {
    const text=query.value.trim(),matches=findPickerChoices(choices,text);
    results.replaceChildren();
    for(const choice of matches.slice(0,6)){
      const button=document.createElement("button");button.type="button";button.className="editor-picker-result";
      button.textContent=choice.label;button.addEventListener("click",()=>pick(choice.value));results.append(button);
    }
    if(onCreate&&text.length>0&&text.length<=48&&!choices.some(option=>option.value===text)) {
      const button=document.createElement("button");button.type="button";button.className="editor-picker-result editor-picker-create";
      button.textContent=t("itemEditor.create",{name:text});button.addEventListener("click",()=>{if(select.disabled)return;close();onCreate(text);});results.append(button);
    }
    note.textContent=!text?t("itemEditor.enter-a-code-or-name-to-find-a-match"):
      matches.length>6?tn("itemEditor.matchesMore",matches.length):
      matches.length?tn("itemEditor.matches",matches.length):t("itemEditor.no-matching-results");
  }
  toggle.addEventListener("click",()=>{
    if(select.disabled)return;
    if(!panel.hidden){close(true);return;}
    panel.hidden=false;toggle.setAttribute("aria-expanded","true");render();
    play(panel,[{transform:"translateY(4px)",opacity:.95},{transform:"translateY(0)",opacity:1}],{duration:220,easing:"spring",spring:{visualDuration:.2,bounce:0}});
    query.focus();
  });
  query.addEventListener("input",render);
  let imeEnter=false;
  root.addEventListener("keydown",event=>{
    if(panel.hidden)return;
    if(event.target===query&&(event.isComposing||event.keyCode===229)){
      // Preserve the IME's own candidate selection and composition confirmation.
      if(event.key==="Enter"||event.code==="Enter"){
        imeEnter=true;setTimeout(()=>{imeEnter=false;},0);
      }
      return;
    }
    if(event.target===query&&event.key==="Enter"){
      // A search key never implicitly submits the parent record. Let the
      // user explicitly confirm the first result (or continue typing).
      event.preventDefault();event.stopPropagation();
      results.querySelector("button")?.focus();
      return;
    }
    if(event.key==="Escape"){event.preventDefault();event.stopPropagation();close(true);return;}
    if(event.key!=="ArrowDown"&&event.key!=="ArrowUp")return;
    const buttons=[...results.querySelectorAll("button")],index=buttons.indexOf(event.target);
    if(event.target===query&&event.key==="ArrowDown"&&buttons.length){event.preventDefault();buttons[0].focus();}
    else if(index>=0){event.preventDefault();(event.key==="ArrowUp"?(buttons[index-1]||query):(buttons[index+1]||buttons[index])).focus();}
  });
  root.closest("form").addEventListener("submit",event=>{
    // Some input methods dispatch a form action while committing a candidate.
    if(imeEnter&&!panel.hidden&&document.activeElement===query){
      event.preventDefault();event.stopPropagation();
    }
  },true);
  select.addEventListener("change",()=>{if(!panel.hidden)close();});
  const observer=new MutationObserver(()=>{toggle.disabled=select.disabled;if(select.disabled&&!panel.hidden)close();});
  observer.observe(select,{attributes:true,attributeFilter:["disabled"]});
}

export function itemEditorFields(item, {defaults, known, label, fi, opts, esc}) {
  const category=item.category||"", currency=item.currency||"CNY";
  const {used,suggested,create}=editorCategories(defaults,known,category);
  const groups=(name,values)=>values.length?'<optgroup label="'+name+'">'+opts(values,category)+'</optgroup>':"";
  const name=label((t("itemEditor.item-name")+" <span aria-hidden=\"true\">*</span>"),
    fi("name",item.name,("required maxlength=\"160\" autofocus placeholder=\""+t("itemEditor.e-g-noise-cancelling-headphones")+"\"")));
  const chooseCategory=searchablePicker("category",t("itemEditor.category"),("<option value=\"\">"+t("itemEditor.uncategorized")+"</option>")+
    '<option value="'+esc(create)+("\">"+t("itemEditor.create-category")+"</option>")+groups(t("itemEditor.your-categories"),used)+groups(t("itemEditor.suggested-categories"),suggested),create);
  const custom='<div class="editor-custom-category" hidden>'+label(t("itemEditor.new-category-name"),
    fi("category_draft","",("disabled maxlength=\"48\" placeholder=\""+t("itemEditor.e-g-photography-equipment")+"\" aria-describedby=\"new-category-hint\"")))+
    ("<small id=\"new-category-hint\" class=\"hint\">"+t("itemEditor.after-saving-you-can-use-this-category-for-other-items")+"</small></div>");
  const dateInput=(key)=>fi(key,item[key],'type="date" aria-describedby="item-date-hint item-date-error"');
  return '<fieldset class="editor-group editor-identity" data-entry-mode="'+(item.id?"edit":"new")+("\"><legend>"+t("itemEditor.basic-details")+"</legend><div class=\"editor-name-row\">")+name+chooseCategory+custom+'</div>'+
    '<div class="editor-pair">'+label(t("itemEditor.brand"),fi("brand",item.brand,("maxlength=\"120\" placeholder=\""+t("itemEditor.optional")+"\"")))+
    label(t("itemEditor.model"),fi("model",item.model,("maxlength=\"160\" placeholder=\""+t("itemEditor.optional")+"\"")))+'</div></fieldset>'+
    ("<fieldset class=\"editor-group editor-dates\"><legend><span class=\"editor-legend-line\">"+t("itemEditor.purchase-deadlines")+" <small>"+t("itemEditor.optional")+"</small></span></legend>")+
    '<div class="editor-date-grid">'+label(t("itemEditor.purchase-date"),dateInput("purchased_on"))+
    dateFields().map(([key,title])=>label(title,dateInput(key))).join("")+'</div>'+
    ("<p id=\"item-date-hint\" class=\"hint\">"+t("itemEditor.use-the-dates-provided-by-the-seller-leave-unknown-dates-blank")+"</p>")+
    '<p id="item-date-error" class="editor-date-error" role="status" aria-live="polite" hidden></p></fieldset>'+
    '<details class="dmore editor-more"'+(item.id?' open':'')+("><summary><span><strong>"+t("itemEditor.more-details")+"</strong><small>"+t("itemEditor.seller-serial-amount-and-notes")+"</small></span><span class=\"editor-more-status\"><span class=\"editor-filled-count\" hidden></span><span class=\"editor-chevron\" aria-hidden=\"true\"></span></span></summary>")+
    '<div class="editor-more-content"><div class="editor-pair">'+label(t("itemEditor.seller"),fi("merchant",item.merchant,'maxlength="200"'))+
    label(t("itemEditor.serial-number"),fi("serial",item.serial,'maxlength="180"'))+'</div><div class="editor-price-row">'+
    label(t("itemEditor.amount-paid"),fi("price",item.price,'type="number" min="0" max="999999999999.9999" step="0.0001" inputmode="decimal"'))+
    searchablePicker("currency",t("itemEditor.currency"),currencyOptions(currency,esc))+'</div>'+
    label(t("itemEditor.notes"),'<textarea name="notes" rows="3" maxlength="8000">'+esc(item.notes)+'</textarea>')+'</div></details>';
}

export function readItemEditor(form) {
  const data=Object.fromEntries(new FormData(form));
  data.name=data.name.trim();
  if(!data.name)throw Error(t("itemEditor.enter-an-item-name"));
  const select=form.elements.category;
  if(data.category===select.dataset.newValue) {
    data.category=(data.category_draft||"").trim();
    if(!data.category)throw Error(t("itemEditor.enter-a-new-category-name"));
  }
  delete data.category_draft;
  for(const key of ["purchased_on","warranty_until","return_until","price"])
    if(data[key]==="")data[key]=null;
  return data;
}

export function mountItemEditor(form) {
  if(!form)return;
  const category=form.elements.category, custom=form.querySelector(".editor-custom-category"), draft=form.elements.category_draft;
  const dates=form.querySelector(".editor-dates"), warning=form.querySelector("#item-date-error");
  const more=form.querySelector(".editor-more"), details=more.querySelector(".editor-more-content");
  function updateCategory(focus=false) {
    const creating=category.value===category.dataset.newValue;
    custom.hidden=!creating;draft.disabled=!creating;draft.required=creating;
    if(creating&&focus){
      play(custom,[{transform:"translateY(4px)",opacity:.95},{transform:"translateY(0)",opacity:1}],{duration:240,easing:"spring",spring:{visualDuration:.22,bounce:0}});
      draft.focus();
    }else if(!creating)cancelWithin(custom);
  }
  function updateDates() {
    const purchased=form.elements.purchased_on.value, bad=[];
    for(const [key,title] of dateFields()){
      const input=form.elements[key],invalid=Boolean(purchased&&input.value&&input.value<purchased);
      if(invalid){input.setAttribute("aria-invalid","true");bad.push(title);}
      else input.removeAttribute("aria-invalid");
    }
    const message=bad.length===2?t("itemEditor.return-and-warranty-deadlines-cannot-precede-the-purchase-date"):bad.length?t("itemEditor.invalidDeadline",{field:bad[0]}):"";
    // The existing server-side check remains authoritative and covers imports too.
    if(warning.textContent!==message)warning.textContent=message;
    warning.hidden=!message;
  }
  const count=more.querySelector(".editor-filled-count");
  let filled=-1;
  function updateMoreCount(animate=false) {
    const value=["merchant","serial","price","notes"].filter(key=>form.elements[key].value.trim()!=="").length;
    if(value===filled)return;
    filled=value;count.hidden=!filled;
    count.textContent=filled?tn("itemEditor.filled",filled):"";
    if(filled&&animate)play(count,[{transform:"translateY(3px)",opacity:.92},{transform:"translateY(0)",opacity:1}],{duration:240,easing:"spring",spring:{visualDuration:.22,bounce:0}});
  }
  category.addEventListener("change",()=>updateCategory(true));
  mountPicker(form.querySelector('[data-editor-picker="category"]'),value=>{
    draft.value=value;category.value=category.dataset.newValue;
    category.dispatchEvent(new Event("change",{bubbles:true}));
    draft.dispatchEvent(new Event("input",{bubbles:true}));
  });
  mountPicker(form.querySelector('[data-editor-picker="currency"]'));
  dates.addEventListener("input",updateDates);
  dates.addEventListener("change",updateDates);
  more.addEventListener("input",()=>updateMoreCount(true));
  more.addEventListener("change",()=>updateMoreCount(true));
  more.addEventListener("toggle",()=>{
    if(more.open)play(details,[{transform:"translateY(5px)",opacity:.95},{transform:"translateY(0)",opacity:1}],{duration:230,easing:"spring",spring:{visualDuration:.21,bounce:0}});
    else cancelWithin(details);
  });
  // Native validation can find an edited invalid field inside a collapsed section.
  form.addEventListener("invalid",event=>{
    const section=event.target.closest("details");
    if(section)section.open=true;
  },true);
  updateCategory();updateDates();updateMoreCount();
}
