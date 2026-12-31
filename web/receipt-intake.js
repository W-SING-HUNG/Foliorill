import {cancel, cancelWithin, enter, play, stagger} from './motion-runtime.js';

const MAX_FILES = 12;
const MAX_BYTES = 12 * 1024 * 1024;
const accepted = '.pdf,.jpg,.jpeg,.png,.webp,application/pdf,image/jpeg,image/png,image/webp';
const validName = /\.(?:pdf|jpe?g|png|webp)$/i;
const media = new Map([['application/pdf','PDF'],['image/jpeg','JPG'],['image/png','PNG'],['image/webp','WebP']]);
const svg = (body) => '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+body+'</svg>';
const addIcon = svg('<path d="M3.5 8.5h6l2-2h7A1.5 1.5 0 0 1 20 8v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h4l2 2"/><path d="M11.5 11v5m-2.5-2.5h5"/>');
const check = svg('<path d="m5 12 4 4 10-10"/>');
const removeIcon = svg('<path d="m7 7 10 10m0-10L7 17"/>');
const documentIcon = svg('<path d="M14 3H6a1.5 1.5 0 0 0-1.5 1.5v15A1.5 1.5 0 0 0 6 21h12a1.5 1.5 0 0 0 1.5-1.5V8.5L14 3Z"/><path d="M14 3v6h5M8.5 13h7M8.5 16.5h4.5"/>');

export function intakeContent() {
  return '<div class="receipt-intake"><p class="intake-intro">把发票、保修卡和维修单放进同一份档案。</p>' +
    '<label class="intake-drop"><span class="intake-folder">'+addIcon+'</span><span class="intake-drop-copy"><strong>选择原始文件</strong><small><span class="intake-pointer">也可将文件拖到这里 · </span>支持多选和追加</small></span><input type="file" name="file" aria-label="选择原始文件" aria-describedby="intake-hint" accept="'+accepted+'" multiple autofocus></label>' +
    '<p class="intake-hint" id="intake-hint">PDF、JPG、PNG、WebP，每份不超过 12&nbsp;MiB。</p>' +
    '<section class="intake-ledger" aria-label="所选文件"><div class="intake-legend"><strong>本次文件</strong><span data-intake-cap></span></div><div class="intake-progress" hidden><span data-intake-progress-label></span><div class="intake-progress-track" role="progressbar" aria-label="本次确认入档" aria-valuemin="0" aria-valuemax="1" aria-valuenow="0"><span class="intake-progress-fill" aria-hidden="true"></span></div></div><ol class="intake-list"></ol><p data-intake-empty>选好的文件会列在这里，确认后再保存。</p></section>' +
    '<p class="intake-message" role="status" aria-live="polite" aria-atomic="true"></p></div>';
}

function compactSize(n) {
  return n < 1024 ? n+' B' : n < 1024*1024 ? Math.ceil(n/1024)+' KB' : +(n/(1024*1024)).toFixed(1)+' MiB';
}
function validate(file) {
  if (!file.size) return '文件为空';
  if (file.size > MAX_BYTES) return '超过 12 MiB';
  if (!validName.test(file.name) && !media.has(file.type)) return '不支持这种格式';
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
async function equalBytes(left, right) {
  if (left === right) return true;
  const a = new Uint8Array(await left.arrayBuffer()), b = new Uint8Array(await right.arrayBuffer());
  return a.length === b.length && a.every((x,i) => x === b[i]);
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
    progress=root.querySelector('.intake-progress'),track=root.querySelector('.intake-progress-track'),
    fill=root.querySelector('.intake-progress-fill'),progressLabel=root.querySelector('[data-intake-progress-label]'),rows=[];
  let stored = savedCount, busy = false, selecting = false, alive = true, drags = 0;
  let pausing = false, paused = false, transferIndex = 0, transferCount = 0, shownRatio=0;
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
    progressLabel.textContent='本次确认入档 '+confirmed+' / '+total+' 份';
    track.setAttribute('aria-valuemax',String(Math.max(1,total)));
    track.setAttribute('aria-valuenow',String(confirmed));
    track.setAttribute('aria-valuetext',confirmed+' / '+total+' 份已确认入档');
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
    row.label.textContent = ({queued:'待保存', saving:'保存中', saved:'已保存', error:'未保存', uncertain:'待核对', gone:'已移除'})[row.state];
    row.reason.textContent = message;
    row.reason.hidden = !message;
    row.remove.hidden = row.state === 'saved' || row.state === 'saving';
    row.remove.disabled = busy || selecting;
    row.mark.innerHTML = row.state === 'saved' ? check : documentIcon;
    if(row.state === 'saved') play(row.mark,[{transform:'scale(.82)'},{transform:'scale(1)'}],
      {duration:230,easing:'spring',spring:{visualDuration:.22,bounce:.06}});
    confirmedProgress();
  }
  function refresh() {
    const count = pendingRows().length, waiting=rows.filter(unfinished).length;
    input.disabled=busy || selecting || stored+waiting>=MAX_FILES;
    drop.dataset.full=String(stored+waiting>=MAX_FILES);
    capacity.textContent=stored+' / '+MAX_FILES+' 份已入档';
    empty.hidden=!!rows.length;
    if (!rows.length && stored>=MAX_FILES) empty.textContent='此档案已存满，可先在「凭证与文件」移除不再需要的原件。';
    submit.textContent=busy ? '正在保存 '+transferIndex+' / '+transferCount : count ? (paused?'继续保存 ':'保存 ')+count+' 份文件' : stored>=MAX_FILES?'档案已存满':'保存文件';
    submit.dataset.inactive=String(!count || busy || selecting);
    submit.disabled=submit.dataset.inactive==='true';
    footerClose.textContent=busy ? (pausing?'正在暂停':'暂停后续') :
      rows.some(r=>r.state === 'saved' || r.state === 'gone')?'关闭':'取消';
    footerClose.disabled=busy && (pausing || transferIndex>=transferCount);
    const headerClose=form.querySelector('.dhead [data-act="close"]');
    if(headerClose) headerClose.disabled=busy;
    for(const r of rows) r.remove.disabled=busy || selecting;
    confirmedProgress();
    onDirty(dirtyNow());
  }
  function makeRow(file) {
    const node=document.createElement('li'); node.className='intake-row';
    node.innerHTML='<span class="intake-mark"></span><div class="intake-file"><strong dir="auto"></strong><small></small><span class="intake-reason" hidden></span></div><span class="intake-status"></span><button type="button" class="intake-remove">'+removeIcon+'</button>';
    const row={file, name:file.name, size:file.size, token:key(), state:'queued', node, mark:node.querySelector('.intake-mark'), reason:node.querySelector('.intake-reason'), label:node.querySelector('.intake-status'), remove:node.querySelector('button')};
    node.querySelector('strong').textContent=file.name;
    const suffix=(/\.([^.]+)$/.exec(file.name)||[])[1];
    node.querySelector('small').textContent=(media.get(file.type)||suffix?.slice(0,6).toUpperCase()||'文件')+' · '+compactSize(file.size);
    row.remove.setAttribute('aria-label','移除所选文件：'+file.name);
    row.remove.addEventListener('click',()=>{
      if(busy || selecting || row.state==='saved') return;
      const index=rows.indexOf(row);
      if(index===-1) return;
      rows.splice(index,1); node.remove(); row.file=null;
      refresh(); setNote('已移出本次选择。');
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
        const issue=validate(file);
        if(issue){if(issues.length<3) issues.push(file.name+'：'+issue); continue;}
        if(stored + rows.filter(unfinished).length >=MAX_FILES){ overflow++; continue; }
        let duplicate=false;
        let fingerprint;
        for(const other of rows.filter(r=>r.name===file.name && r.size===file.size)){
          if (other.file ? await equalBytes(other.file,file) : other.fingerprint && other.fingerprint === (fingerprint ??= await digest(file))) {
            duplicate=true; break;
          }
        }
        if(!alive || !active()) return;
        if(duplicate){repeated++;continue;}
        for (const old of rows.filter(r=>r.state==='gone' && r.name===file.name && r.size===file.size)){
          rows.splice(rows.indexOf(old),1);old.node.remove();
        }
        added.push(makeRow(file));
      }
      const delay=stagger(18);
      added.forEach((r,n)=>enter(r.node,{distance:4,duration:200,delay:delay(n,added.length),spring:{visualDuration:.19,bounce:.03}}));
      const messages=[added.length?'已选入 '+added.length+' 份。':'',repeated?'略过 '+repeated+' 份相同文件。':'',overflow?'另有 '+overflow+' 份超出档案容量。':'',...issues].filter(Boolean);
      setNote(messages.join(' '),overflow||issues.length?'issue':'');
    } catch { if(alive) setNote('部分文件无法读取，请重新选择。','issue'); }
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
    setNote('当前文件保存后暂停，余下的文件保留在列表中。');
    refresh();
  });
  async function save() {
    if(busy || selecting || !alive || !active()) return false;
    const targets=pendingRows();
    if(!targets.length) return false;
    busy=true; pausing=false; paused=false; transferIndex=1; transferCount=targets.length; refresh();
    setNote('正在逐份保存。');
    try {
      for (const [index,r] of targets.entries()) {
        if (pausing) {
          paused=true;
          const saved=rows.filter(row=>row.state==='saved').length;
          setNote('已暂停。'+(saved?'已入档 '+saved+' 份，':'')+'余下的文件可继续保存。');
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
          capacity.textContent=stored+' / '+MAX_FILES+' 份已入档';
        } catch(e) {
          if(!active() || !alive) return false;
          if (e.status===410) {
            // A deletion from another tab is authoritative. A new selection is a new action.
            r.state='gone'; r.file=null; r.fingerprint=null;
            status(r,'这份凭证已在其他页面移除。若要再次入档，请重新选择文件。');
            continue;
          }
          const unknown=!e.status || e.status>=500;
          r.state=unknown&&!idempotent ? 'uncertain' : 'error';
          const msg=r.state==='uncertain'?'请先关闭并核对档案，确认是否已保存。':unknown?'连接中断。恢复后可继续保存。':e.message;
          status(r,msg);
          if(unknown || [401,403,404,409,429].includes(e.status)) break;
        }
      }
      const saved = rows.filter(r=>r.state==='saved').length;
      if (rows.every(r=>r.state==='saved')) return saved;
      setNote((saved?'已保存 '+saved+' 份。':'')+'请核对列表中的文件；已保存的不会重复提交。','issue');
      return false;
    } finally { busy=false; if(alive) refresh(); }
  }
  refresh();
  return {save, dirty:dirtyNow, destroy(){alive=false;cancelWithin(root);for(const row of rows)row.file=null;rows.length=0;}};
}
