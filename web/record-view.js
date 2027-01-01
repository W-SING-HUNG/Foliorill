/** Restore the reader's place when a private record changes in another window. */
const rows='[data-record-entry][data-record-entry-type]';
const blocks='.record-topline,.detail-hero,.detail-layout .panel-heading,#record-lifecycle,.data-destructive';
const controls='button,input,select,textarea,a[href],summary,[tabindex]';
const byId=(root,id)=>Array.from(root.querySelectorAll('[id]')).find(n=>n.id===id);
const sectionOf=node=>node.closest('.record-topline,.detail-hero,.record-nav,.panel,#record-lifecycle,.data-destructive');
const sectionKey=section=>section?.id?{id:section.id}:section?{selector:blocks.split(',').concat('.record-nav').find(s=>section.matches(s))}:null;
function sectionNode(root,key){return key?.id?byId(root,key.id):key?.selector?root.querySelector(key.selector):null;}
function elementKey(node){
  if(!node)return null;
  const row=node.closest(rows), section=sectionOf(node);
  const rowMark=row?{id:row.dataset.recordEntry,type:row.dataset.recordEntryType}:null;
  const scope=row||section||node.ownerDocument.querySelector('#main');
  const key={section:sectionKey(section),row:rowMark};
  if(node===row)return {...key,entry:true};
  if(node===section)return {...key,sectionItself:true};
  if(node.matches('.panel-heading'))return {...key,heading:true};
  if(node.id)return {...key,id:node.id};
  if(node.hasAttribute("data-rel-edit"))return {...key,relationEdit:true};
  if(node.dataset.act)return {...key,act:node.dataset.act,actId:node.dataset.id||''};
  if(node.dataset.recordPage)return {...key,page:node.dataset.recordPage};
  if(node.matches('.record-search-clear'))return {...key,clear:true};
  if(node.matches('.record-search-status'))return {...key,status:true};
  if(node.hasAttribute('data-event-note-close'))return {...key,noteClose:true};
  if(node.hasAttribute("data-rel-filter"))return {...key,relationFilter:true};
  if(node.hasAttribute("data-action-view-event"))return {...key,actionEvent:node.dataset.actionViewEvent,actionRole:node.dataset.actionSourceRole};
  if(node.hasAttribute("data-rel-jump-event"))return {...key,relationTarget:node.dataset.relJumpEvent};
  if(node.tagName==='SUMMARY'&&node.parentElement?.matches("[data-rel-reverse],[data-rel-event]"))return {...key,relationSummary:true};
  if(node.tagName==='SUMMARY')return {...key,summary:true};
  if(node.matches('input,select,textarea'))return {...key,field:node.tagName,label:node.getAttribute('aria-label')||node.name};
  if(node.hasAttribute('href'))return {...key,href:node.getAttribute('href')};
  if(scope?.contains(node))return {...key,index:Array.from(scope.querySelectorAll(controls)).indexOf(node)};
  return null;
}
function entry(root,key){return key?.row&&Array.from(root.querySelectorAll(rows)).find(n=>n.dataset.recordEntry===key.row.id&&n.dataset.recordEntryType===key.row.type);}
function resolve(root,key,{replacement}={}){
  if(!key)return null;
  const section=sectionNode(root,key.section), row=replacement||entry(root,key);
  if(key.row&&!row)return null;
  const scope=row||section||root;
  if(key.entry)return row;
  if(key.sectionItself)return section;
  if(key.heading)return scope.querySelector('.panel-heading');
  if(key.id)return byId(scope,key.id);
  const match=predicate=>Array.from(scope.querySelectorAll(controls)).find(predicate);
  if(key.act)return match(n=>n.dataset.act===key.act&&(!replacement?(n.dataset.id||'')===key.actId:true));
  if(key.page)return match(n=>n.dataset.recordPage===key.page&&!n.disabled);
  if(key.clear)return scope.querySelector('.record-search-clear:not([hidden])');
  if(key.status)return scope.querySelector('.record-search-status');
  if(key.noteClose)return scope.querySelector('[data-event-note-close]')||scope.querySelector('details summary')||scope.querySelector('[data-act=edit-event]');
  if(key.relationFilter)return scope.querySelector("[data-rel-filter]");
  if(key.actionEvent)return match(n=>n.dataset.actionViewEvent===key.actionEvent&&n.dataset.actionSourceRole===key.actionRole)||scope.querySelector("summary");
  if(key.relationTarget)return match(n=>n.dataset.relJumpEvent===key.relationTarget)||scope.querySelector(".rel-disclosure summary");
  if(key.relationEdit)return scope.querySelector("[data-rel-edit]")||scope.querySelector("[data-act=edit-event]");
  if(key.relationSummary)return scope.querySelector(".rel-disclosure summary")||scope.querySelector("[data-act=edit-event],a");
  if(key.summary)return scope.querySelector('details summary')||scope.querySelector('[data-act=edit-event]');
  if(key.field)return match(n=>n.tagName===key.field&&(n.getAttribute('aria-label')||n.name)===key.label);
  if(key.href)return match(n=>n.getAttribute('href')===key.href)||(replacement&&replacement.querySelector('a[href]'));
  if(key.index>=0)return Array.from(scope.querySelectorAll(controls))[key.index];
  return null;
}
function topEdge(root){
  const navigation=root.querySelector('.record-nav')?.getBoundingClientRect(),shell=document.querySelector('.top')?.getBoundingClientRect();
  return Math.max(0,shell?.bottom||0,navigation&&navigation.top<(shell?.bottom||0)+4?navigation.bottom:0);
}
function visible(node,edge){if(!node)return false;const r=node.getBoundingClientRect();return r.bottom>edge&&r.top<innerHeight;}
export function captureRecordView(root){
  const active=document.activeElement, focused=root.contains(active)&&active!==root?active:null;
  const key=elementKey(focused), row=focused?.closest(rows), edge=topEdge(root);
  const anchors=Array.from(root.querySelectorAll(rows+','+blocks)).filter(n=>visible(n,edge));
  // On wide screens the left-side facts and the right-side timeline may
  // both be visible. The active reading section, not DOM column order,
  // determines which entry should remain positioned under the sticky rail.
  const reading=root.querySelector('.record-nav [aria-current="location"]')?.dataset.id;
  const current=reading?byId(root,reading):null;
  const pool=current?anchors.filter(n=>current===n||current.contains(n)):[];
  const line=edge+Math.min(64,Math.max(0,(innerHeight-edge)/4));
  const distance=node=>{const r=node.getBoundingClientRect();return Math.max(r.top-line,line-r.bottom,0);};
  const closest=(nodes)=>nodes.slice().sort((a,b)=>distance(a)-distance(b)||a.getBoundingClientRect().top-b.getBoundingClientRect().top)[0];
  const activeRows=pool.filter(n=>n.matches(rows)), allRows=anchors.filter(n=>n.matches(rows));
  const readingFocus=focused&&!focused.closest('.record-nav')&&visible(focused,edge);
  const anchor=row&&visible(row,edge)?row:readingFocus?focused:
    closest(activeRows)||closest(allRows)||closest(pool)||closest(anchors)||(visible(current,edge)?current:null);
  const anchorPeers=anchor?.matches(rows)?Array.from(root.querySelectorAll(rows)).filter(n=>n.dataset.recordEntryType===anchor.dataset.recordEntryType):[];
  const range=focused?.matches('input,textarea')&&focused.selectionStart!==null?
    [focused.selectionStart,focused.selectionEnd,focused.selectionDirection]:null;
  const peers=row?Array.from(root.querySelectorAll(rows)).filter(n=>n.dataset.recordEntryType===row.dataset.recordEntryType):[];
  return {focused,key,range,focusVisible:visible(focused,edge),anchor,anchorKey:elementKey(anchor),anchorTop:anchor?.getBoundingClientRect().top,
    y:scrollY,anchorIndex:anchorPeers.indexOf(anchor),rowIndex:peers.indexOf(row),rowTop:row?.getBoundingClientRect().top};
}
export function restoreRecordView(root,mark){
  let anchor=mark.anchor?.isConnected?mark.anchor:resolve(root,mark.anchorKey);
  if(!anchor&&mark.anchorKey?.row&&mark.anchorIndex>=0){
    const peers=Array.from(root.querySelectorAll(rows)).filter(n=>n.dataset.recordEntryType===mark.anchorKey.row.type);
    anchor=peers[Math.min(mark.anchorIndex,peers.length-1)]||sectionNode(root,mark.anchorKey.section);
  }
  if(anchor&&Number.isFinite(mark.anchorTop))window.scrollBy({top:anchor.getBoundingClientRect().top-mark.anchorTop,behavior:'instant'});
  else window.scrollTo({top:mark.y,behavior:'instant'});
  if(!mark.focused)return;
  let node=mark.focused.isConnected?mark.focused:resolve(root,mark.key);
  if(node?.disabled||node?.hidden)node=null;
  if(!node&&mark.key?.row&&mark.rowIndex>=0){
    const peers=Array.from(root.querySelectorAll(rows)).filter(n=>n.dataset.recordEntryType===mark.key.row.type);
    const replacement=peers[Math.min(mark.rowIndex,peers.length-1)];
    if(replacement&&Number.isFinite(mark.rowTop))window.scrollBy({top:replacement.getBoundingClientRect().top-mark.rowTop,behavior:'instant'});
    if(replacement)node=resolve(root,mark.key,{replacement})||replacement.querySelector(controls);
  }
  if(!node){
    const section=sectionNode(root,mark.key?.section);
    node=section?.querySelector('.record-search-controls input')||section?.querySelector('.panel-heading button')||section||root.querySelector('.record-topline a')||root;
  }
  if(!node.matches(controls))node.tabIndex=-1;
  if(document.activeElement!==node)node.focus({preventScroll:true});
  if(mark.range&&node.matches('input,textarea')&&node!==mark.focused){try{node.setSelectionRange(...mark.range);}catch{}}
  const r=node.getBoundingClientRect(),edge=topEdge(root);
  if((mark.focusVisible||node!==mark.focused)&&(r.bottom<=edge||r.top>=innerHeight))node.scrollIntoView({block:'center',behavior:'instant'});
}
export function recordFingerprint(value){
  // Property ordering is immaterial; array ordering controls the visible timeline.
  return JSON.stringify(value,(_key,item)=>item&&typeof item==='object'&&!Array.isArray(item)?
    Object.fromEntries(Object.keys(item).sort().map(k=>[k,item[k]])):item);
}
