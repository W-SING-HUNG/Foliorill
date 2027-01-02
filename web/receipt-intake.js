import {cancel, cancelWithin, enter, play, stagger} from './motion-runtime.js';
import {t,locale} from './locale.js';
import {stagedFilename} from './portable-values.js';
import {esc} from './showcase/files.js';

const MAX_FILES = 12;
const MAX_BYTES = 12 * 1024 * 1024;
const accepted = '.pdf,.jpg,.jpeg,.png,.webp,application/pdf,image/jpeg,image/png,image/webp';
const media = new Map([['pdf','PDF'],['jpg','JPG'],['jpeg','JPG'],['png','PNG'],['webp','WebP']]);
const svg = (body) => '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+body+'</svg>';
const addIcon = svg('<path d="M3.5 8.5h6l2-2h7A1.5 1.5 0 0 1 20 8v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h4l2 2"/><path d="M11.5 11v5m-2.5-2.5h5"/>');
const check = svg('<path d="m5 12 4 4 10-10"/>');
const removeIcon = svg('<path d="m7 7 10 10m0-10L7 17"/>');
const documentIcon = svg('<path d="M14 3H6a1.5 1.5 0 0 0-1.5 1.5v15A1.5 1.5 0 0 0 6 21h12a1.5 1.5 0 0 0 1.5-1.5V8.5L14 3Z"/><path d="M14 3v6h5M8.5 13h7M8.5 16.5h4.5"/>');

export function intakeContent() {
  return '<div class="receipt-intake"><p class="intake-intro">'+esc(t("intake.intro"))+'</p>' +
    '<label class="intake-drop"><span class="intake-folder">'+addIcon+'</span><span class="intake-drop-copy"><strong>'+esc(t("intake.choose"))+'</strong><small><span class="intake-pointer">'+esc(t("intake.drag"))+'</span>'+esc(t("intake.multi"))+'</small></span><input type="file" name="file" aria-label="'+esc(t("intake.choose"))+'" aria-describedby="intake-hint" accept="'+accepted+'" multiple autofocus></label>' +
    '<p class="intake-hint" id="intake-hint">'+esc(t("intake.allowed"))+'</p>' +
    '<section class="intake-ledger" aria-label="'+esc(t("intake.selected"))+'"><div class="intake-legend"><strong>'+esc(t("intake.batch"))+'</strong><span data-intake-cap></span></div><div class="intake-progress" hidden><span data-intake-progress-label></span><div class="intake-progress-track" role="progressbar" aria-label="'+esc(t("intake.confirmed"))+'" aria-valuemin="0" aria-valuemax="1" aria-valuenow="0"><span class="intake-progress-fill" aria-hidden="true"></span></div></div><div class="intake-match" hidden><div class="intake-match-copy"><strong>'+esc(t("intake.sameName"))+'</strong><small>'+esc(t("intake.matchHelp"))+'</small></div><button type="button" class="intake-match-pick">'+esc(t("intake.matchChoose"))+'</button><span class="intake-match-feedback" role="status" aria-live="polite" aria-atomic="true"></span></div><ol class="intake-list"></ol><p data-intake-empty>'+esc(t("intake.empty"))+'</p></section>' +
    '<p class="intake-message" role="status" aria-live="polite" aria-atomic="true"></p></div>';
}

function compactSize(n) {
  return n < 1024 ? n+' B' : n < 1024*1024 ? Math.ceil(n/1024)+' KB' : +(n/(1024*1024)).toFixed(1)+' MiB';
}
function validate(file, savedName) {
  if (!file.size) return t("intake.emptyFile");
  if (file.size > MAX_BYTES) return t("intake.tooLarge");
  if (!savedName) return t("intake.unsupported");
  return '';
}
// Files from different folders may have identical names, dates, and lengths.
async function digest(file) {
  if (!globalThis.crypto?.subtle) return null;
  try {
    const checksum = new Uint8Array(await crypto.subtle.digest('SHA-256',await file.arrayBuffer()));
    return Array.from(checksum,b=>b.toString(16).padStart(2,'0')).join('');
  } catch { return null; }
}
async function equalBytes(left, right, current) {
  if (left.size !== right.size || !current()) return false;
  if (left === right) return true;
  // Cheap edge checks reject many different documents without loading the
  // entire file. A match still requires checking every byte, including the
  // middle. Bounded reads also yield to closing or switching accounts.
  const block=1024*1024, edge=8192;
  async function sameBlock(start,end) {
    if (!current()) return false;
    const [a,b]=await Promise.all([left,right].map(f=>f.slice(start,end).arrayBuffer()));
    if (!current()) return false;
    if (a.byteLength!==end-start || b.byteLength!==end-start) throw new Error('Incomplete file read');
    const count=Math.floor(a.byteLength/4), aw=new Uint32Array(a,0,count), bw=new Uint32Array(b,0,count);
    for(let i=0;i<count;i++) if(aw[i]!==bw[i]) return false;
    const at=new Uint8Array(a,count*4), bt=new Uint8Array(b,count*4);
    for(let i=0;i<at.length;i++) if(at[i]!==bt[i]) return false;
    return true;
  }
  let first=0,last=left.size;
  if(last>=block/2){
    if(!await sameBlock(0,edge) || !await sameBlock(last-edge,last))return false;
    first=edge; last-=edge;
  }
  for(let start=first;start<last;start+=block){
    if(!await sameBlock(start,Math.min(last,start+block)))return false;
  }
  return true;
}
function key() {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, b => b.toString(16).padStart(2,'0')).join('');
}

export function mountReceiptIntake(form, {savedCount, sendFile, active, onDirty, idempotent}) {
  const root = form.querySelector('.receipt-intake'), input = form.elements.file,
    submit = form.querySelector('[type=submit]'), footerClose=form.querySelector('.dfoot [data-act="close"]'),
    list = root.querySelector('.intake-list'), note = root.querySelector('.intake-message'),
    drop = root.querySelector('.intake-drop'), capacity = root.querySelector('[data-intake-cap]'),
    empty = root.querySelector('[data-intake-empty]'),
    matcher=root.querySelector('.intake-match'), matchPick=matcher.querySelector('button'), matchFeedback=matcher.querySelector('.intake-match-feedback'),
    progress=root.querySelector('.intake-progress'),track=root.querySelector('.intake-progress-track'),
    fill=root.querySelector('.intake-progress-fill'),progressLabel=root.querySelector('[data-intake-progress-label]'),rows=[];
  let sequence = 0, localPicker = null, highlighted = new Set();
  let stored = savedCount, busy = false, selecting = false, alive = true, drags = 0;
  let pausing = false, paused = false, transferIndex = 0, transferCount = 0, shownRatio=0;
  const current = () => alive && active();
  const unfinished = r => r.state !== 'saved' && r.state !== 'gone';
  const dirtyNow = () => rows.some(unfinished);
  const pendingRows = () => rows.filter(r=>r.state === 'queued' || r.state === 'error');
  const setNote = (message, tone='') => {
    note.textContent = message;
    note.dataset.tone = tone;
  };
  function confirmedProgress() {
    const total=rows.length, confirmed=rows.filter(r=>r.state==='saved').length;
    progress.hidden=!total;
    const next=total?confirmed/total:0;
    progressLabel.textContent=t("intake.progress",{confirmed,total});
    track.setAttribute('aria-valuemax',String(Math.max(1,total)));
    track.setAttribute('aria-valuenow',String(confirmed));
    track.setAttribute('aria-valuetext',t("intake.progressValue",{confirmed,total}));
    progress.dataset.tone=rows.some(r=>['error','uncertain','gone'].includes(r.state))?'issue':'normal';
    if(next===shownRatio)return;
    // A real acknowledged original, not elapsed time, drives the amount.
    // Pick up the painted value if another confirmation arrives mid-motion.
    let from=shownRatio;
    try{from=new DOMMatrixReadOnly(getComputedStyle(fill).transform).a;}catch{}
    shownRatio=next;
    fill.style.transform='scaleX('+next+')';
    if(total)play(fill,[{transform:'scaleX('+Math.max(0,Math.min(1,from))+')'},{transform:'scaleX('+next+')'}],{duration:280,easing:'spring',spring:{visualDuration:.25,bounce:0}});
    else cancel(fill);
  }
  function status(row, message='') {
    row.node.dataset.state = row.state;
    row.label.textContent = ({queued:t("intake.queued"), saving:t("intake.saving"), saved:t("intake.saved"), error:t("intake.failed"), uncertain:t("intake.review"), gone:t("intake.removed")})[row.state];
    row.reason.textContent = message;
    row.reason.hidden = !message;
    row.remove.hidden = row.state === 'saved' || row.state === 'saving';
    row.remove.disabled = busy || selecting;
    row.mark.innerHTML = row.state === 'saved' ? check : documentIcon;
    if(row.state === 'saved') play(row.mark,[{transform:'scale(.82)'},{transform:'scale(1)'}],
      {duration:230,easing:'spring',spring:{visualDuration:.22,bounce:.06}});
    confirmedProgress();
  }
  function showMatches(){
    const matched=Array.from(highlighted);
    if(!matched.length){matchFeedback.textContent='';return;}
    const numbers=matched.map(r=>'#'+r.number).join(locale()==='zh-CN'?'、':', ');
    matchFeedback.textContent=matched.length===1?t("intake.matchFound",{number:matched[0].number}):t("intake.matchFoundMultiple",{numbers});
  }
  function identifyRows() {
    const counts = new Map();
    for (const r of rows) {
      if (r.file && unfinished(r) && r.savedName) counts.set(r.savedName,(counts.get(r.savedName)||0)+1);
    }
    const haveGroup=Array.from(counts.values()).some(n=>n>1);
    matcher.hidden=!haveGroup;
    matchPick.disabled=busy || selecting;
    if (!haveGroup) matchFeedback.textContent='';
    for (const r of rows) {
      if (counts.get(r.savedName)>1) r.numbered=true;
      r.identity.textContent=r.numbered?t("intake.selectionNumber",{number:r.number}):'';
      r.identity.hidden=!r.numbered;
      const alias=r.numbered && r.savedName && r.savedName!==r.name.normalize('NFC');
      r.savedAlias.hidden=!alias;
      r.savedAlias.textContent=alias?t("intake.savedFilename",{name:r.savedName}):'';
      r.remove.setAttribute('aria-label',r.numbered?t("intake.removeNumbered",{name:r.name,number:r.number}):t("intake.removeLabel",{name:r.name}));
      r.match.hidden=!highlighted.has(r);
      r.node.classList.toggle('is-matched',highlighted.has(r));
    }
  }
  // Select a locally known original to locate its exact queued copy. Matching
  // never changes the upload selection and never sends a file to the server.
  async function matchLocal(file) {
    if (!file || !alive || !active() || busy || selecting) return;
    selecting=true; highlighted.clear(); matchFeedback.textContent=''; refresh();
    const found=[];
    let completed=false;
    try {
      const projection=stagedFilename(file.name);
      const namesakes=projection?rows.filter(r=>unfinished(r) && r.file && r.savedName===projection):[];
      const candidates=namesakes.length>1?namesakes.filter(r=>r.size===file.size):[];
      for (const r of candidates) {
        if(!current())return;
        if(await equalBytes(file,r.file,current))found.push(r);
      }
      if(!alive || !active())return;
      found.forEach(r=>highlighted.add(r));completed=true;
      if(found.length)showMatches();else matchFeedback.textContent=t("intake.matchNone");
    } catch {
      if(alive && active()) matchFeedback.textContent=t("intake.matchUnreadable");
    } finally {
      selecting=false;
      if(alive && active()){
        refresh();
        // Identifying a file should not jump the surrounding workspace or
        // pretend it has already been saved. Focus only the matching row.
        if(completed && found.length){
          found[0].node.focus({preventScroll:true});
          found[0].node.scrollIntoView({block:'nearest',inline:'nearest'});
          found.forEach(r=>play(r.node,[{backgroundColor:'#dbeadf'},{backgroundColor:'#edf5ed'}],{duration:240}));
        }
        else if(!matcher.hidden) matchPick.focus({preventScroll:true});
      }
    }
  }
  matchPick.addEventListener('click',()=>{
    if(!alive || !active() || busy || selecting || matcher.hidden)return;
    localPicker?.remove();
    const picker=document.createElement('input');
    picker.type='file';picker.accept=accepted;picker.hidden=true;picker.tabIndex=-1;
    localPicker=picker;matcher.append(picker);
    const done=()=>{picker.remove();if(localPicker===picker)localPicker=null;};
    picker.addEventListener('change',()=>{const file=picker.files?.[0];done();void matchLocal(file);},{once:true});
    picker.addEventListener('cancel',()=>{done();if(current() && !matcher.hidden)matchPick.focus({preventScroll:true});},{once:true});
    picker.click();
  });
  function refresh() {
    const count = pendingRows().length, waiting=rows.filter(unfinished).length;
    input.disabled=busy || selecting || stored+waiting>=MAX_FILES;
    drop.dataset.full=String(stored+waiting>=MAX_FILES);
    capacity.textContent=t("intake.capacity",{stored,max:MAX_FILES});
    empty.hidden=!!rows.length;
    if (!rows.length && stored>=MAX_FILES) empty.textContent=t("intake.fullHelp");
    submit.textContent=busy ? t("intake.transfer",{index:transferIndex,total:transferCount}) : count ? t(paused?"intake.resumeCount":"intake.saveCount",{count}) : stored>=MAX_FILES?t("intake.full"):t("intake.save");
    submit.dataset.inactive=String(!count || busy || selecting);
    submit.disabled=submit.dataset.inactive==='true';
    footerClose.textContent=busy ? (pausing?t("intake.pausing"):t("intake.pause")) :
      rows.some(r=>r.state === 'saved' || r.state === 'gone')?t('common.close'):t('common.cancel');
    footerClose.disabled=busy && (pausing || transferIndex>=transferCount);
    const headerClose=form.querySelector('.dhead [data-act="close"]');
    if(headerClose) headerClose.disabled=busy;
    for(const r of rows) r.remove.disabled=busy || selecting;
    confirmedProgress();
    identifyRows();
    onDirty(dirtyNow());
  }
  function makeRow(file,savedName) {
    const node=document.createElement('li'); node.className='intake-row';node.tabIndex=-1;
    node.innerHTML='<span class="intake-mark"></span><div class="intake-file"><strong dir="auto"></strong><div class="intake-file-meta"><span class="intake-identity" hidden></span><small></small><span class="intake-file-match" hidden>'+esc(t("intake.matchBadge"))+'</span></div><span class="intake-saved-alias" dir="auto" hidden></span><span class="intake-reason" hidden></span></div><span class="intake-status"></span><button type="button" class="intake-remove">'+removeIcon+'</button>';
    const row={file, number:++sequence, numbered:false, identity:node.querySelector('.intake-identity'),match:node.querySelector('.intake-file-match'),name:file.name,savedName,savedAlias:node.querySelector('.intake-saved-alias'), size:file.size, token:key(), state:'queued', node, mark:node.querySelector('.intake-mark'), reason:node.querySelector('.intake-reason'), label:node.querySelector('.intake-status'), remove:node.querySelector('button')};
    node.querySelector('strong').textContent=file.name;
    const suffix=savedName.slice(savedName.lastIndexOf('.')+1);
    node.querySelector('small').textContent=(media.get(suffix)||t("intake.file"))+' · '+compactSize(file.size);
    row.remove.addEventListener('click',()=>{
      if(busy || selecting || row.state==='saved') return;
      const index=rows.indexOf(row);
      if(index===-1) return;
      rows.splice(index,1); node.remove(); row.file=null;
      if(highlighted.delete(row))showMatches();
      refresh(); setNote(t("intake.removedSelection"));
      const next=rows.slice(index).find(r=>!r.remove.hidden) || rows.slice(0,index).reverse().find(r=>!r.remove.hidden);
      (next?.remove || (input.disabled? footerClose : input)).focus({preventScroll:true});
    });
    list.append(node); rows.push(row); status(row); return row;
  }
  async function add(files) {
    if(!alive || busy || selecting || !active() || !files.length) return;
    selecting=true; refresh();
    const added=[], issues=[];
    let repeated=0, overflow=0;
    try {
      for (const file of files) {
        if (!alive || !active()) return;
        const savedName=stagedFilename(file.name),issue=validate(file,savedName);
        if(issue){if(issues.length<3) issues.push(t("intake.issue",{name:file.name,reason:issue})); continue;}
        if(stored + rows.filter(unfinished).length >=MAX_FILES){ overflow++; continue; }
        let duplicate=false;
        let fingerprint;
        for(const other of rows.filter(r=>r.name===file.name && r.size===file.size)){
          if (other.file ? await equalBytes(other.file,file,current) : other.fingerprint && other.fingerprint === (fingerprint ??= await digest(file))) {
            duplicate=true; break;
          }
        }
        if(!alive || !active()) return;
        if(duplicate){repeated++;continue;}
        for (const old of rows.filter(r=>r.state==='gone' && r.name===file.name && r.size===file.size)){
          rows.splice(rows.indexOf(old),1);old.node.remove();if(highlighted.delete(old))showMatches();
        }
        added.push(makeRow(file,savedName));
      }
      const delay=stagger(18);
      added.forEach((r,n)=>enter(r.node,{distance:4,duration:200,delay:delay(n,added.length),spring:{visualDuration:.19,bounce:.03}}));
      const messages=[added.length?t("intake.added",{count:added.length}):'',repeated?t("intake.duplicate",{count:repeated}):'',overflow?t("intake.overflow",{count:overflow}):'',...issues].filter(Boolean);
      setNote(messages.join(' '),overflow||issues.length?'issue':'');
    } catch { if(alive) setNote(t("intake.readFailed"),'issue'); }
    finally {selecting=false; if(alive){input.value=''; refresh();}}
  }
  input.addEventListener('change',()=>{void add(Array.from(input.files));});
  for(const type of ['dragenter','dragover','dragleave','drop'])drop.addEventListener(type,e=>{
    if(!Array.from(e.dataTransfer?.types||[]).includes('Files')) return;
    e.preventDefault();
    if(type==='dragenter') drags++;
    if(type==='dragleave') drags=Math.max(0,drags-1);
    if(type==='drop'){drags=0; void add(Array.from(e.dataTransfer.files));}
    drop.classList.toggle('is-over',drags>0 && !input.disabled);
  });
  footerClose.addEventListener('click',event=>{
    if(!busy) return;
    event.preventDefault();event.stopPropagation();
    if(transferIndex>=transferCount || pausing)return;
    pausing=true;
    setNote(t("intake.pauseAfter"));
    refresh();
  });
  async function save() {
    if(busy || selecting || !alive || !active()) return false;
    const targets=pendingRows();
    if(!targets.length) return false;
    busy=true; pausing=false; paused=false; transferIndex=1; transferCount=targets.length; refresh();
    setNote(t("intake.savingEach"));
    try {
      for (const [index,r] of targets.entries()) {
        if (pausing) {
          paused=true;
          const saved=rows.filter(row=>row.state==='saved').length;
          setNote(saved?t("intake.pausedCount",{count:saved}):t("intake.paused"));
          return false;
        }
        transferIndex=index+1;refresh();
        if(!active() || !alive) return false;
        r.state='saving';status(r);
        try {
          // Retain only a content fingerprint for matching a repeated selection once saved.
          const fingerprint = await digest(r.file);
          if(!active() || !alive) return false;
          const count=await sendFile(r.file,r.token);
          if(!active() || !alive) return false;
          stored=count; r.state='saved'; r.fingerprint=fingerprint; if(fingerprint) r.file=null; status(r);
          capacity.textContent=t("intake.capacity",{stored,max:MAX_FILES});
        } catch(e) {
          if(!active() || !alive) return false;
          if (e.status===410) {
            // A deletion from another tab is authoritative. A new selection is a new action.
            r.state='gone'; r.file=null; r.fingerprint=null;
            status(r,t("intake.deletedElsewhere"));
            continue;
          }
          const unknown=!e.status || e.status>=500;
          r.state=unknown&&!idempotent ? 'uncertain' : 'error';
          const msg=r.state==='uncertain'?t("intake.uncertain"):unknown?t("intake.connection"):e.message;
          status(r,msg);
          if(unknown || [401,403,404,409,429].includes(e.status)) break;
        }
      }
      const saved = rows.filter(r=>r.state==='saved').length;
      if (rows.every(r=>r.state==='saved')) return saved;
      setNote([saved?t("intake.savedCount",{count:saved}):'',t("intake.reviewList")].filter(Boolean).join(' '),'issue');
      return false;
    } finally { busy=false; if(alive) refresh(); }
  }
  refresh();
  return {save, dirty:dirtyNow, destroy(){alive=false;localPicker?.remove();localPicker=null;highlighted.clear();cancelWithin(root);for(const row of rows)row.file=null;rows.length=0;}};
}
