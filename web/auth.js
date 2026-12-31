import {t,tn,locale,region,localeHeaders,formatInstant,onLocaleChange,guardLocaleChange} from "./locale.js";
import {onAccountChange, announceAccountChange} from "./account-sync.js";
import {mountWorkspaceRail, mountTouchInputVisibility} from "./workspace-shell.js";
const root = document.querySelector('#auth-app');
const backLink = document.querySelector('#back-link');
const accountPath = location.pathname === '/account';
if (!accountPath) mountTouchInputVisibility();
const requestedReturn = new URLSearchParams(location.search).get('next') || '';
const returnPath = ['/import','/backup'].includes(requestedReturn) || (requestedReturn.length === 35 && /^\/p\/[A-Za-z0-9_-]{32}$/.test(requestedReturn)) ? requestedReturn : '/app';
// A return destination is a task, not a label supplied by the incoming URL.
const entryTask = returnPath === '/import'
  ? {name:t("auth.spreadsheet-import"),icon:'M5 4h14v16H5zM5 10h14M10 10v10',next:t("auth.sign-in-to-return-to-the-import-page-select-a-spreadsheet-and-review")}
  : returnPath === '/backup'
  ? {name:t("auth.archive-backup"),icon:'M4 6h16v4H4zM6 10v10h12V10M10 14h4',next:t("auth.sign-in-to-return-to-backups-export-your-archive-or-restore-a-backup")}
  : returnPath.startsWith('/p/')
  ? {name:t("auth.item-handoff-card"),icon:'M4 5h16v14H4zM8 10h5M8 14h3M15 13l2 2 3-3',next:t("auth.sign-in-to-return-to-the-handoff-card-then-decide-whether-to-save-it")}
  : null;
function gateLink(path) {
  return returnPath === '/app' ? path : path+(path.includes('?')?'&':'?')+'next='+encodeURIComponent(returnPath);
}
const page = accountPath ? 'account' : location.pathname === '/register' ? 'register' : new URLSearchParams(location.search).get('mode') === 'recover' ? 'recover' : 'login';
const el = (tag, text, cls) => {const node=document.createElement(tag); if(text!==undefined)node.textContent=text; if(cls)node.className=cls; return node};
const q = (selector, scope=root) => scope.querySelector(selector);
let user = null;
let busy=false;
let verifyEmail=false, emailRecovery=false, railCleanup=null;
let invalidAccount=false;
let sensitiveCard=null;
const dirtyForms=new Set();
root.addEventListener('input',e=>{const form=e.target.closest('form');if(form)dirtyForms.add(form);});
root.addEventListener('change',e=>{const form=e.target.closest('form');if(form)dirtyForms.add(form);});
guardLocaleChange(()=>!busy&&!sensitiveCard&&![...dirtyForms].some(form=>form.isConnected)&&root.getAttribute('aria-busy')!=='true'&&!root.querySelector('[aria-busy="true"]')&&![...root.querySelectorAll('[name="challenge_id"]')].some(input=>input.value));
onLocaleChange(()=>location.reload());
// Same-origin tabs share a session, never a recovery key.
onAccountChange(operation=>{
  const leftAccount=['logout','account','recover','login','register'].includes(operation);
  if(sensitiveCard && (operation==='recovery-code'||operation==='recover'))sensitiveCard.close(true);
  else if(sensitiveCard&&leftAccount)sensitiveCard.close();
  else if(sensitiveCard)sensitiveCard.refresh();
  else if(accountPath&&user?.id&&leftAccount)accountChangedGate(false,['logout','account','recover'].includes(operation));
  else checkBoundAccount();
});
function msg(scope, text, isError=false) {
  const box=scope.querySelector('[data-msg]'); if(!box)return;
  box.hidden=!text;box.className='notice'+(isError?' error':'');box.setAttribute('role',isError?'alert':'status');box.textContent=text||'';
}
function accountChangedGate(guestForm=false,signedOut=false){
  if(invalidAccount)return;
  invalidAccount=true;user=null;busy=false;railCleanup?.();railCleanup=null;
  backLink.href='/';backLink.textContent=t("auth.back-to-home");
  gate(guestForm?t("auth.you-re-already-signed-in"):signedOut?t("auth.your-session-has-ended"):t("auth.your-signed-in-account-has-changed"),guestForm?t("auth.you-re-signed-in-on-another-page-to-switch-accounts-sign-out-in-acco"):signedOut?t("auth.sign-in-to-continue-managing-your-account"):t("auth.open-your-current-account-before-continuing"),guestForm?'<div class="form"><a class="btn btn-primary" href="'+returnPath+("\">"+t("auth.continue-with-this-account")+"</a><a class=\"btn btn-quiet\" href=\"/account\">"+t("auth.open-account-settings")+"</a></div>"):signedOut?("<div class=\"form\"><a class=\"btn btn-primary\" href=\"/login\">"+t("auth.sign-in-again")+"</a><a class=\"btn btn-quiet\" href=\"/\">"+t("auth.back-to-home-2")+"</a></div>"):("<div class=\"form\"><a class=\"btn btn-primary\" href=\"/account\">"+t("auth.open-current-account")+"</a><a class=\"btn btn-quiet\" href=\"/\">"+t("auth.back-to-home-2")+"</a></div>"));
  q('h1').tabIndex=-1;q('h1').focus();
}
async function api(path,method='GET',data) {
  if(invalidAccount)throw Error(t("auth.please-reopen-your-current-account"));
  let r;const owner=user?.id,headers={...localeHeaders(),...(data?{'Content-Type':'application/json'}:{})};
  const guestForm=!owner && !accountPath && ['login','register','email-code','recover-email/start','recover-email/complete'].includes(path);
  if(owner||guestForm)headers['X-Foliorill-Account-ID']=owner||'signed-out';
  try {r = await fetch('/api/auth/'+path,{method,credentials:'same-origin',cache:'no-store',headers,body:data?JSON.stringify(data):undefined});}
  catch {throw Error(t("auth.cannot-connect-to-foliorill-check-your-connection-and-try-again"));}
  let obj={};try{obj=await r.json()}catch{}
  if(!r.ok){const err=Error(typeof obj.detail==='string'?obj.detail:t("auth.couldn-t-complete-the-action-try-again"));err.status=r.status;err.code=obj.code;
    if(r.status===409&&obj.code==='ACCOUNT_CHANGED')accountChangedGate(guestForm);throw err;}
  if(invalidAccount)throw Error(t("auth.please-reopen-your-current-account"));
  if(method!=='GET'&&['recover','recover-email/complete'].includes(path)){
    // A reset may finish after another tab signs in. Keep the later session and
    // let the one-time card verify that it still belongs to the signed-out flow.
    let signedOut=true;
    const check=new AbortController(),timer=setTimeout(()=>check.abort(),3000);
    try{signedOut=!(await fetch('/api/auth/me',{credentials:'same-origin',cache:'no-store',signal:check.signal,headers:localeHeaders()})).ok;}catch{}finally{clearTimeout(timer)}
    if(signedOut)announceAccountChange('recover');
  }else if(method!=='GET' && ['login','register','logout','password','account','recovery-code'].includes(path)){
    announceAccountChange(path)
  }
  return obj;
}
const box = '<div data-msg hidden class="notice" role="status" aria-live="polite"></div>';
const field=(id,name,label,type,auto,opts='') => {
  const max = type==='password'?128:name==='email'?254:name==='name'?64:100;
  const control='<input id="'+id+'" name="'+name+'" type="'+type+'" autocomplete="'+auto+'" maxlength="'+max+'" required '+opts+'>';
  return '<div class="field"><label for="'+id+'">'+label+'</label>'+(type==='password'?'<div class="pw-box">'+control+'<button type="button" class="pw-toggle" data-pw="'+id+("\" aria-label=\""+t("auth.show-field",{field:label}))+("\" aria-pressed=\"false\">"+t("auth.show")+"</button></div>"):control)+'</div>';
};
const pwd=(id,name,label,auto,newPw=false)=>field(id,name,label,'password',auto,newPw?'minlength="15" aria-describedby="'+id+'-hint"':'')+(newPw?'<small class="hint" id="'+id+("-hint\">"+t("auth.15-to-128-characters-a-memorable-passphrase-works-well")+"</small>"):'');
const emailField=()=>field('email','email',t("auth.email"),'email','username','autocapitalize="off" spellcheck="false" inputmode="email"');
const editorial=("<aside class=\"editorial\" aria-label=\""+t("auth.about-foliorill")+"\"><div class=\"editorial-copy\"><div class=\"edition\"><span></span>"+t("auth.foliorill-item-records")+"</div><div class=\"editorial-title\">"+t("auth.a-place-for-every-item")+"<br>"+(locale()==="en"?" ":"")+t("auth.a-record-for-every-purchase")+"</div><p>"+t("auth.from-the-first-purchase-to-the-next-owner")+"<br>"+(locale()==="en"?" ":"")+t("auth.keep-the-history-and-service-details-of-your-belongings-within-reach")+"</p></div><div class=\"ledger-scene\" aria-hidden=\"true\"><div class=\"scene-coordinate\">"+t("auth.no-001-sample-item-record")+"</div><div class=\"scene-rings\"></div><div class=\"archive-sheet archive-back\"><b>"+t("auth.service-history")+"</b><span></span><span></span><span></span></div><div class=\"archive-sheet archive-receipt\"><small>"+t("auth.purchase-documents")+"</small><strong>"+t("auth.originals-on-file")+"</strong><i></i><i></i><span class=\"barcode\"></span></div><div class=\"archive-sheet archive-front\"><div class=\"plate-label\"><span>01 / EQUIPMENT</span><span>"+t("auth.item-record")+"</span></div><svg viewBox=\"0 0 128 100\" focusable=\"false\"><use href=\"/assets/objects.svg#camera\"></use></svg><div class=\"plate-title\"><b>"+t("auth.film-camera")+"</b><span>FIELD 35</span></div><div class=\"plate-footer\"><span>"+t("auth.purchase-warranty-repair")+"</span><i></i></div></div><div class=\"scene-index\"><span>01</span><i></i><span>03</span></div></div><div class=\"editorial-foot\"><span>"+t("auth.purchase-records")+"</span><i></i><span>"+t("auth.original-documents")+"</span><i></i><span>"+t("auth.service-deadlines")+"</span></div></aside>");
function steps(stage){
  const context=page==='register'?[t("auth.create-account"),t("auth.save-recovery-key")]:page==='recover'?[t("auth.verify-identity"),t("auth.keep-the-new-key-safe")]:null;
  if(!context || !(['register','recover','recovery-card'].includes(stage)))return '';
  const second=stage==='recovery-card';
  return ("<ol class=\"gate-steps\" aria-label=\""+t("auth.account-setup-steps")+"\"><li ")+(!second?'aria-current="step"':'class="done"')+'><span aria-hidden="true">01</span>'+context[0]+'</li><li '+(second?'aria-current="step"':'')+'><span aria-hidden="true">02</span>'+context[1]+'</li></ol>';
}
function gate(title,desc,body,kicker='FOLIORILL  /  ACCOUNT',stage=''){
  dirtyForms.clear();
  document.title=title+(" "+t("auth.foliorill"));
  root.innerHTML='<div class="gate'+(stage==='recovery-card'?' sensitive':'')+'">'+editorial+'<section class="gate-body"><div class="gate-inner">'+steps(stage)+'<span class="eyebrow"></span><h1 class="heading"></h1><p class="description"></p><div data-body></div></div></section></div>';
  q('.eyebrow').textContent=kicker; q('h1').textContent=title; q('.description').textContent=desc;q('[data-body]').innerHTML=body;
  if(entryTask && ['login','register','recover'].includes(stage)){
    const tag=q('.eyebrow');
    tag.classList.add('gate-context');
    tag.innerHTML='<svg aria-hidden="true" viewBox="0 0 24 24"><path fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" d="'+entryTask.icon+'"/></svg><span></span>';
    tag.querySelector('span').textContent=entryTask.name;
    if(stage!=='recover')q('.description').textContent=stage==='login'?entryTask.next:t("auth.back-to-task-after-signup",{task:entryTask.name});
  }
  root.setAttribute('aria-busy','false');
}
function bindForm(form, callback) {
  form.addEventListener('submit',async e=>{
    e.preventDefault();if(busy||!form.reportValidity())return;
    const button=e.submitter||form.querySelector('[type=submit]');
    busy=true;form.setAttribute('aria-busy','true');if(button){button.disabled=true;button.setAttribute('aria-busy','true')}
    msg(form,'');
    try {await callback(Object.fromEntries(new FormData(form)),form);dirtyForms.delete(form)}
    catch(err){msg(form,err.message||t("auth.please-try-again-later"),true);const notice=form.querySelector('[data-msg]');if(notice&&!notice.hidden){notice.tabIndex=-1;notice.focus();}}
    finally {busy=false;form.removeAttribute('aria-busy');if(button){button.disabled=false;button.removeAttribute('aria-busy')}}
  });
}
root.addEventListener('click',e=>{
  const toggle=e.target.closest('[data-pw]'); if(!toggle)return;
  const input=document.getElementById(toggle.dataset.pw), show=input.type==='password';
  input.type=show?'text':'password';toggle.textContent=show?t("auth.hide"):t("auth.show");toggle.setAttribute('aria-pressed',String(show));
  toggle.setAttribute('aria-label',t(show?"auth.hide-field":"auth.show-field",{field:input.labels?.[0]?.textContent||t("auth.password")}));
});
function card(code,email,mode,expectedOwner=null) {
  railCleanup?.();railCleanup=null;
  const dest=mode==='recover'?gateLink('/login'):mode==='replace'?'/account':returnPath;
  const next=mode==='recover'?t("auth.sign-in-again"):mode==='replace'?t("auth.back-to-account"):returnPath==='/app'?t("auth.open-my-inventory"):returnPath==='/import'?t("auth.back-to-spreadsheet-import"):returnPath==='/backup'?t("auth.back-to-backups-migration"):t("auth.back-to-handoff-card");
  gate(t("auth.save-recovery-key"),mode==='recover'?t("auth.your-password-has-been-updated-and-previous-sessions-have-ended-here"):mode==='replace'?t("auth.your-old-recovery-key-no-longer-works-keep-this-new-key-somewhere-on"):t("auth.if-you-forget-your-password-use-your-email-and-this-key-to-recover-y"),("<output class=\"recovery-key\" id=\"recovery-key\" aria-label=\""+t("auth.account-recovery-key")+"\"></output><div class=\"actions\"><button type=\"button\" class=\"btn\" id=\"save-key\">"+t("auth.download-key")+"</button><button type=\"button\" class=\"btn btn-quiet\" id=\"copy-key\">"+t("auth.copy-key")+"</button></div><form class=\"form\" method=\"post\" id=\"finish-key\"><label class=\"check\"><input name=\"saved\" type=\"checkbox\" required>"+t("auth.i-ve-saved-the-recovery-key-somewhere-safe")+"</label>")+box+'<button class="btn btn-primary" type="submit">'+next+'</button></form>','FOLIORILL  /  RECOVERY','recovery-card');
  const f=q('#finish-key'),out=q('#recovery-key'),save=q('#save-key'),copy=q('#copy-key');
  const retry=el('button',t("auth.show-key-again"),'btn');retry.type='button';retry.hidden=true;f.before(retry);
  let version=0,disposed=false;
  function conceal(){
    version++;out.textContent='';out.style.visibility='hidden';save.disabled=true;copy.disabled=true;
  }
  function dispose(){disposed=true;conceal();code='';sensitiveCard=null;}
  function closed(replaced=false){
    dispose();gate(t("auth.recovery-key-page-closed"),replaced?t("auth.your-recovery-key-has-changed-keep-the-newly-generated-key-safe"):t("auth.this-browser-s-sign-in-state-has-changed-return-to-your-current-acco"),("<div class=\"form\"><a class=\"btn btn-primary\" href=\"/account\">"+t("auth.open-account")+"</a><a class=\"btn btn-quiet\" href=\"/login\">"+t("auth.back-to-sign-in")+"</a></div>"));
    q('h1').tabIndex=-1;q('h1').focus();
  }
  async function refresh(){
    if(disposed)return false;
    conceal();const stamp=version;
    if(document.hidden)return false;
    try{
      const r=await fetch('/api/auth/me',{credentials:'same-origin',cache:'no-store',headers:{...localeHeaders(),...(expectedOwner?{'X-Foliorill-Account-ID':expectedOwner}:{})}});
      let valid=false;
      if(r.ok)valid=Boolean(expectedOwner)&&(await r.json()).user?.id===expectedOwner;
      else if(r.status===401)valid=!expectedOwner;
      else if(r.status!==409 || (await r.json()).code!=='ACCOUNT_CHANGED')throw Error();
      if(stamp!==version||disposed||document.hidden)return false;
      if(!valid){closed();return false;}
      out.textContent=code;out.style.visibility='visible';save.disabled=copy.disabled=false;
      if(!retry.hidden){retry.hidden=true;msg(f,'');}
      return true;
    }catch{
      if(stamp===version&&!disposed&&!document.hidden){msg(f,t("auth.we-couldn-t-verify-your-session-reconnect-to-show-the-key-again"),true);retry.hidden=false;}
      return false;
    }
  }
  sensitiveCard={refresh,conceal,dispose,close:closed};retry.onclick=refresh;refresh();
  save.onclick=async()=>{
    if(!await refresh())return;
    const blob=new Blob([t("auth.foliorill-account-recovery-key-email")+email+t("auth.key")+code+t("auth.choose-recovery-by-key-on-the-sign-in-page-a-new-key-is-generated-af")],{type:'text/plain;charset=utf-8'});
    const url=URL.createObjectURL(blob),link=el('a');link.href=url;link.download=t("auth.foliorill-recovery-key-txt");document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),3000);
    msg(f,t("auth.the-key-file-download-has-started-check-your-browser-s-downloads"));
  };
  copy.onclick=async()=>{
    if(!await refresh())return;
    try{if(!navigator.clipboard)throw Error();await navigator.clipboard.writeText(code);msg(f,t("auth.recovery-key-copied"))}
    catch{const rng=document.createRange();rng.selectNodeContents(q('#recovery-key'));const sel=getSelection();sel.removeAllRanges();sel.addRange(rng);msg(f,t("auth.the-key-is-selected-use-your-device-s-copy-command"))}
  };
  bindForm(f,async()=>{if(await refresh()){dispose();location.replace(dest)}});
  q('h1').tabIndex=-1;q('h1').focus({preventScroll:true});
  scrollTo({top:0,behavior:'instant'});
}
const mailControls = (id) => '<div class="verify-block"><label for="'+id+("\">"+t("auth.email-verification-code")+"</label><div class=\"verify-actions\"><input class=\"input\" id=\"")+id+'" name="email_code" type="text" autocomplete="one-time-code" minlength="10" maxlength="40" autocapitalize="characters" spellcheck="false" required aria-describedby="'+id+("-status\"><button type=\"button\" data-mail-start class=\"btn\">"+t("auth.send-code")+"</button></div><p id=\"")+id+'-status" class="hint" data-mail-status role="status" aria-live="polite"></p><input type="hidden" name="challenge_id"></div>';
function bindEmailCheck(form,getEmail,recovery=false){
  const btn=form.querySelector('[data-mail-start]');if(!btn)return;
  const status=form.querySelector('[data-mail-status]'),code=form.elements.email_code,challenge=form.elements.challenge_id;
  const emailInput=form.elements.email;let generation=0;
  if(emailInput)emailInput.addEventListener('input',()=>{generation++;challenge.value='';code.value='';status.textContent='';btn.disabled=false;btn.removeAttribute('aria-busy');btn.textContent=t("auth.send-code");});
  btn.addEventListener('click',async()=>{
    if(emailInput && !emailInput.reportValidity())return;
    const requested=getEmail(),expected=requested.trim().toLowerCase(),current=++generation;
    btn.disabled=true;btn.setAttribute('aria-busy','true');code.value='';challenge.value='';status.textContent=t("auth.sending");
    const active=()=>current===generation&&getEmail().trim().toLowerCase()===expected;
    try{const result=await api(recovery?'recover-email/start':'email-code','POST',{email:requested});
      if(!active())return;
      challenge.value=result.challenge_id;status.textContent=recovery?t("auth.code-requested-if-this-email-is-verified-check-your-email-the-code-e"):t("auth.the-code-expires-in-10-minutes-check-your-inbox-and-spam-folder");
      code.focus();btn.textContent=t("auth.resend");
    }catch(e){if(active()){status.textContent=e.message;challenge.value='';}}
    finally{if(active()){btn.disabled=false;btn.removeAttribute('aria-busy');}}
  });
}
function showForm(mode) {
  if(mode==='register'){
    gate(t("auth.create-your-foliorill-account"),t("auth.keep-your-belongings-originals-and-service-records-in-your-own-accou"),'<form class="form" method="post" id="gate-form">'+field('name','name',t("auth.your-name"),'text','nickname')+emailField()+(verifyEmail?mailControls('signup-email-code'):'')+pwd('password','password',t("auth.password"),'new-password',true)+box+("<button type=\"submit\" class=\"btn btn-primary\">"+t("auth.create-account")+"</button></form><div class=\"under-form\"><span>"+t("auth.already-have-an-account")+" <a class=\"text-link\" href=\"/login\">"+t("auth.sign-in")+"</a></span></div>"),undefined,'register');
    if(verifyEmail)bindEmailCheck(q('#gate-form'),()=>q('#email').value);
    bindForm(q('#gate-form'),async d=>{const r=await api('register','POST',d);card(r.recovery_code,r.user.email,'register',r.user.id)});
  }else if(mode==='recover'){
    const useEmail=emailRecovery&&new URLSearchParams(location.search).get('method')!=='key';
    const methods=emailRecovery?("<nav class=\"recovery-methods\" aria-label=\""+t("auth.recovery-method")+"\"><a href=\"")+gateLink('/login?mode=recover&method=email')+'" '+(useEmail?'aria-current="page"':'')+(">"+t("auth.email-verification-code")+"</a><a href=\"")+gateLink('/login?mode=recover&method=key')+'" '+(!useEmail?'aria-current="page"':'')+(">"+t("auth.recovery-key")+"</a></nav>"):'';
    const proof=useEmail?mailControls('recovery-email-code'):field('recovery-code','recovery_code',t("auth.recovery-key"),'text','off','autocapitalize="characters" spellcheck="false"');
    gate(t("auth.recover-your-account"),useEmail?t("auth.use-your-verified-email-to-set-a-new-password"):t("auth.enter-your-registered-email-and-saved-recovery-key"),methods+'<form class="form" method="post" id="gate-form">'+emailField()+proof+pwd('new-password','new_password',t("auth.new-password"),'new-password',true)+box+("<button type=\"submit\" class=\"btn btn-primary\">"+t("auth.reset-password")+"</button></form><p class=\"under-form\"><a class=\"text-link\" href=\"/login\">"+t("auth.back-to-sign-in")+"</a></p>"),'FOLIORILL  /  RECOVERY','recover');
    if(useEmail)bindEmailCheck(q('#gate-form'),()=>q('#email').value,true);
    bindForm(q('#gate-form'),async d=>{const r=await api(useEmail?'recover-email/complete':'recover','POST',d);card(r.recovery_code,d.email,'recover')});
  }else{
    gate(t("auth.welcome-back"),t("auth.sign-in-to-continue-reviewing-your-item-records"),'<form class="form" method="post" id="gate-form">'+emailField()+pwd('password','password',t("auth.password"),'current-password')+("<div class=\"password-help\"><a class=\"text-link\" href=\"/login?mode=recover\">"+t("auth.forgot-password")+"</a></div>")+box+("<button type=\"submit\" class=\"btn btn-primary\">"+t("auth.sign-in")+"</button></form><div class=\"under-form\"><span>"+t("auth.new-to-foliorill")+" <a class=\"text-link\" href=\"/register\">"+t("auth.create-account")+"</a></span></div>"),undefined,'login');
    bindForm(q('#gate-form'),async d=>{await api('login','POST',d);location.replace(returnPath)});
  }
}
function timestamp(s) {return formatInstant(s*1000,{year:undefined,month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false})}
async function sessions(){
  const scope=q('#sessions-card'),list=q('#sessions');msg(scope,'');
  try {
    const {sessions}=await api('sessions');list.replaceChildren();
    for(const s of sessions){
      const li=el('li'),meta=el('div'),glyph=el('span','', 'device-glyph');glyph.setAttribute('aria-hidden','true');meta.className='device-meta';meta.append(el('strong',s.device),el('small',(t("auth.last-used")+" ")+timestamp(s.last_seen)));li.append(glyph,meta);
      if(s.current)li.append(el('span',t("auth.current-device"),'current'));else{
        const btn=el('button',t("auth.sign-out-device"),'btn');btn.type='button';li.append(btn);
        btn.onclick=async()=>{btn.disabled=true;try{await api('sessions/'+encodeURIComponent(s.id),'DELETE');await globalsessions()}catch(err){msg(scope,err.message,true)}finally{btn.disabled=false}};
      }
      list.append(li);
    }
    const info=q('#session-info',scope),active=sessions.find(s=>s.current);
    if(info&&active){info.hidden=false;q('.session-total',info).textContent=tn("auth.sessions",sessions.length);q('.session-expiry',info).textContent=(t("auth.current-session-expires-by")+" ")+timestamp(active.expires_at)+t("auth.it-ends-earlier-after-14-days-of-inactivity");}
  }catch(err){const info=q('#session-info',scope);if(info)info.hidden=true;msg(scope,err.message,true)}
}
const globalsessions=sessions;
function renderAccount() {
  dirtyForms.clear();
  backLink.href='/app';backLink.textContent=t("auth.back-to-inventory");document.title=t("auth.account-settings-foliorill");
  railCleanup?.();railCleanup=mountWorkspaceRail('account');
  root.innerHTML=`<div class="settings">
    <header class="settings-head"><div><span class="eyebrow">${t("auth.my-account")}</span><h1 class="heading">${t("auth.account-settings")}</h1><p class="description">${t("auth.profile-sign-in-security-and-archive-management")}</p></div><button type="button" id="logout" class="btn">${t("auth.sign-out")}</button></header>
    <div id="account-notice">${box}</div>
    <nav class="setting-index" aria-label="${t("auth.account-settings-sections")}"><a href="#identity-settings">${t("auth.profile")}</a><a href="#security-settings">${t("auth.sign-in-recovery")}</a><a href="#sessions-card">${t("auth.signed-in-devices")}</a><a href="#data-settings">${t("auth.backups-migration")}</a><a href="#locale-settings">${t("common.languageRegion")}</a></nav>
    <div class="settings-grid">
      <section class="setting-section" id="identity-settings" aria-labelledby="profile-title">
        <div class="setting-intro"><span class="section-label">01 / PROFILE</span><h2 id="profile-title">${t("auth.profile")}</h2><p>${t("auth.manage-your-name-and-sign-in-email")}</p></div>
        <div class="setting-content"><div class="identity"><div class="monogram" aria-hidden="true"></div><div><strong id="owner-name"></strong><small id="owner-email"></small><small id="verification-status"></small></div></div>
        <form id="profile" class="form profile-form" method="post">${field('profile-name','name',t("auth.name"),'text','nickname')}<button class="btn" type="submit">${t("auth.save-name")}</button>${box}</form></div>
      </section>
      <section class="setting-section" id="security-settings" aria-labelledby="security-title">
        <div class="setting-intro"><span class="section-label">02 / ACCESS</span><h2 id="security-title">${t("auth.sign-in-recovery")}</h2><p id="recovery-method-note"></p></div>
        <div class="setting-content settings-rows">
          <details><summary>${t("auth.change-password")}</summary><p>${t("auth.changing-your-password-signs-out-your-other-devices")}</p><form method="post" id="change-password" class="form">${pwd('current-password','current_password',t("auth.current-password"),'current-password')}${pwd('change-new','new_password',t("auth.new-password"),'new-password',true)}${box}<button class="btn btn-primary" type="submit">${t("auth.update-password")}</button></form></details>
          <details><summary>${t("auth.update-recovery-key")}</summary><p>${t("auth.generating-a-new-key-invalidates-the-old-one-keep-the-new-key-safe")}</p><form method="post" id="rotate-key" class="form">${pwd('rotate-password','password',t("auth.current-password"),'current-password')}${box}<button class="btn" type="submit">${t("auth.generate-new-key")}</button></form></details>
        </div>
      </section>
      <section class="setting-section" id="sessions-card" aria-labelledby="devices-title">
        <div class="setting-intro"><span class="section-label">03 / DEVICES</span><h2 id="devices-title">${t("auth.signed-in-devices")}</h2><p>${t("auth.review-sign-ins-and-sign-out-devices-you-no-longer-use")}</p></div>
        <div class="setting-content">${box}<ul class="sessions" id="sessions" aria-label="${t("auth.signed-in-devices")}" aria-live="polite"><li>${t("auth.checking-signed-in-devices")}</li></ul><div id="session-info" class="session-information" hidden><strong class="session-total"></strong><p class="session-expiry"></p></div></div>
      </section>
      <section class="setting-section" id="data-settings" aria-labelledby="data-title">
        <div class="setting-intro"><span class="section-label">04 / DATA</span><h2 id="data-title">${t("auth.backups-migration")}</h2><p>${t("auth.manage-your-personal-archive-backups-and-account")}</p></div>
        <div class="setting-content settings-rows">
          <a class="backup-entry" href="/backup"><div><strong>${t("auth.full-archive-backup")}</strong><small>${t("auth.export-your-items-original-documents-and-service-records-or-restore-")}</small></div><span aria-hidden="true">↗</span></a>
          <details class="danger-section"><summary>${t("auth.delete-account")}</summary><p>${t("auth.permanently-delete-this-account-and-its-archive-to-keep-your-item-re")}<a href="/backup">${t("auth.export-full-archive")}</a>${t("auth.copies-others-have-downloaded-or-saved-are-not-affected")}</p><form method="post" id="close-account" class="form">${pwd('delete-password','password',t("auth.current-password"),'current-password')}<label class="check"><input required type="checkbox" name="confirm">${t("auth.i-confirm-permanent-deletion-of-this-account-and-all-its-records")}</label>${box}<div><button class="btn btn-danger" type="submit">${t("auth.permanently-delete-account")}</button></div></form></details>
        </div>
      </section>
      <section class="setting-section" id="locale-settings" aria-labelledby="locale-title">
        <div class="setting-intro"><span class="section-label">05 / LANGUAGE</span><h2 id="locale-title">${t("common.languageRegion")}</h2><p>${t("auth.locale-description")}</p></div>
        <div class="setting-content locale-settings-content"><div class="field"><label for="account-language">${t("common.language")}</label><select id="account-language" class="input" data-locale-select><option value="zh-CN" lang="zh-CN"${locale()==="zh-CN"?" selected":""}>简体中文</option><option value="en" lang="en"${locale()==="en"?" selected":""}>English</option></select></div><div class="field"><label for="account-region">${t("common.region")}</label><select id="account-region" class="input" data-region-select><option value="zh-CN"${region()==="zh-CN"?" selected":""}>${t("common.regionChina")}</option><option value="en-US"${region()==="en-US"?" selected":""}>${t("common.regionUS")}</option><option value="en-GB"${region()==="en-GB"?" selected":""}>${t("common.regionUK")}</option></select></div></div>
      </section>
    </div></div>`;
  root.setAttribute('aria-busy','false');
  const identity=()=>{q('.monogram').textContent=Array.from(user.name)[0]||t("auth.f");q('#owner-name').textContent=user.name;q('#owner-email').textContent=user.email;q('#verification-status').textContent=user.email_verified?t("auth.verified-email"):verifyEmail?t("auth.email-unverified"):t("auth.sign-in-email");q('#profile-name').value=user.name;q('#recovery-method-note').textContent=emailRecovery&&user.email_verified?t("auth.recover-your-account-with-an-email-code-or-recovery-key"):emailRecovery?t("auth.verify-your-email-to-enable-account-recovery-by-email"):t("auth.use-your-recovery-key-to-recover-the-account")};identity();
  q('#logout').onclick=async e=>{e.currentTarget.disabled=true;try{await api('logout','POST');location.replace('/login')}catch(err){q('#logout').disabled=false;msg(q('#account-notice'),err.message,true)}};
  bindForm(q('#profile'),async(d,f)=>{user=(await api('profile','PATCH',d)).user;identity();msg(f,t("auth.name-saved"))});
  bindForm(q('#change-password'),async(d,f)=>{await api('password','POST',d);f.reset();msg(f,t("auth.password-updated-other-devices-signed-out"));await sessions()});
  bindForm(q('#rotate-key'),async(d,f)=>{const r=await api('recovery-code','POST',d);f.reset();card(r.recovery_code,user.email,'replace',user.id)});
  bindForm(q('#close-account'),async(d,f)=>{await api('account','DELETE',{password:d.password,confirm:d.confirm==='on'});f.reset();location.replace('/login?closed=1')});
  if(verifyEmail && !user.email_verified){
    const pane=el('details');pane.innerHTML=("<summary>"+t("auth.verify-sign-in-email")+"</summary><p>"+t("auth.receive-a-code-at-this-email-to-confirm-that-it-belongs-to-you")+"</p><form class=\"form\" method=\"post\">")+mailControls('existing-email-code')+box+("<button class=\"btn\" type=\"submit\">"+t("auth.confirm-email")+"</button></form>");
    q('#security-settings .settings-rows').prepend(pane);
    const verifyForm=pane.querySelector('form');bindEmailCheck(verifyForm,()=>user.email);
    bindForm(verifyForm,async(body)=>{const r=await api('verify-email','POST',body);user=r.user;identity();pane.remove();msg(q('#account-notice'),t("auth.email-verified"))});
  }
  sessions();
}
async function start(){
  if(page==='register'||page==='account'||page==='recover'){
    try{const config=await api('config');verifyEmail=config.registration_email_verification===true;emailRecovery=config.email_password_recovery===true;}
    catch(e){if(page==='register'){gate(t("auth.account-service-temporarily-unavailable"),t("auth.check-your-connection-and-try-again"),box+("<button class=\"btn\" type=\"button\" id=\"retry-config\">"+t("auth.reload")+"</button>"));msg(q('.gate-body'),e.message,true);q('#retry-config').onclick=()=>location.reload();return;}}
  }
  if(page==='account'){
    try{user=(await api('me')).user;renderAccount()}
    catch(err){if(err.status===401){location.replace('/login');return}gate(t("auth.account-not-loaded"),t("auth.check-your-connection-and-reopen-the-page"),box+("<a class=\"btn\" href=\"/account\">"+t("auth.reload")+"</a>"));msg(q('.gate-body'),err.message,true)}
    return;
  }
  if(page!=='recover'){
    try{const {user}=await api('me');if(user){location.replace(returnPath);return}}catch{}
  }
  showForm(page);
  for (const link of root.querySelectorAll('a[href]')) { const href=link.getAttribute('href'); if(['/login','/register','/login?mode=recover'].includes(href))link.setAttribute('href',gateLink(href)); }
  if(page==='login'&&new URLSearchParams(location.search).get('closed')==='1')msg(q('#gate-form'),t("auth.account-deleted"));
}
start();
let checkingAccount=false;
async function checkBoundAccount(){
  if(sensitiveCard){if(document.hidden)sensitiveCard.conceal();else await sensitiveCard.refresh();return;}
  if(!accountPath||!user?.id||invalidAccount||checkingAccount||busy||document.hidden)return;
  checkingAccount=true;
  try{await api('me')}
  catch(err){if(err.status===401){user=null;location.replace('/login');}}
  finally{checkingAccount=false;}
}
addEventListener('focus',checkBoundAccount);
document.addEventListener('visibilitychange',checkBoundAccount);
// Discard one-time credentials if the browser restores a prior page from memory.
addEventListener('pagehide',()=>{sensitiveCard?.dispose();const key=document.getElementById('recovery-key');if(key)key.textContent='';for(const input of document.querySelectorAll('input[name=password],input[name=current_password],input[name=new_password],input[name=recovery_code],input[name=email_code],input[name=challenge_id]')){input.value='';if(input.name.includes('password'))input.type='password'}});
addEventListener('pageshow',e=>{if(e.persisted)location.reload()});
