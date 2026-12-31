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
  ? {name:'表格导入',icon:'M5 4h14v16H5zM5 10h14M10 10v10',next:'登录后返回导入页，选择表格并核对物品。'}
  : returnPath === '/backup'
  ? {name:'档案备份',icon:'M4 6h16v4H4zM6 10v10h12V10M10 14h4',next:'登录后返回备份页，导出档案或从备份恢复。'}
  : returnPath.startsWith('/p/')
  ? {name:'物品交接卡',icon:'M4 5h16v14H4zM8 10h5M8 14h3M15 13l2 2 3-3',next:'登录后返回交接卡，再由你决定是否存入自己的物品库。'}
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
  backLink.href='/';backLink.textContent='返回首页 ↗';
  gate(guestForm?'这个浏览器已登录':signedOut?'登录已结束':'登录账户已更换',guestForm?'你已在其他页面登录。如需换账号，请先在账户设置中退出。':signedOut?'登录后，即可继续管理你的账户。':'请重新打开当前账户，再继续操作。',guestForm?'<div class="form"><a class="btn btn-primary" href="'+returnPath+'">继续使用当前账户</a><a class="btn btn-quiet" href="/account">打开账户设置</a></div>':signedOut?'<div class="form"><a class="btn btn-primary" href="/login">重新登录</a><a class="btn btn-quiet" href="/">返回首页</a></div>':'<div class="form"><a class="btn btn-primary" href="/account">打开当前账户</a><a class="btn btn-quiet" href="/">返回首页</a></div>');
  q('h1').tabIndex=-1;q('h1').focus();
}
async function api(path,method='GET',data) {
  if(invalidAccount)throw Error('请重新打开当前账户。');
  let r;const owner=user?.id,headers=data?{'Content-Type':'application/json'}:{};
  const guestForm=!owner && !accountPath && ['login','register','email-code','recover-email/start','recover-email/complete'].includes(path);
  if(owner||guestForm)headers['X-Foliorill-Account-ID']=owner||'signed-out';
  try {r = await fetch('/api/auth/'+path,{method,credentials:'same-origin',cache:'no-store',headers,body:data?JSON.stringify(data):undefined});}
  catch {throw Error('无法连接到物续笺，请检查网络后重试。');}
  let obj={};try{obj=await r.json()}catch{}
  if(!r.ok){const err=Error(typeof obj.detail==='string'?obj.detail:'暂时无法完成，请重试。');err.status=r.status;err.code=obj.code;
    if(r.status===409&&obj.code==='ACCOUNT_CHANGED')accountChangedGate(guestForm);throw err;}
  if(invalidAccount)throw Error('请重新打开当前账户。');
  if(method!=='GET'&&['recover','recover-email/complete'].includes(path)){
    // A reset may finish after another tab signs in. Keep the later session and
    // let the one-time card verify that it still belongs to the signed-out flow.
    let signedOut=true;
    const check=new AbortController(),timer=setTimeout(()=>check.abort(),3000);
    try{signedOut=!(await fetch('/api/auth/me',{credentials:'same-origin',cache:'no-store',signal:check.signal})).ok;}catch{}finally{clearTimeout(timer)}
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
  return '<div class="field"><label for="'+id+'">'+label+'</label>'+(type==='password'?'<div class="pw-box">'+control+'<button type="button" class="pw-toggle" data-pw="'+id+'" aria-label="显示'+label+'" aria-pressed="false">显示</button></div>':control)+'</div>';
};
const pwd=(id,name,label,auto,newPw=false)=>field(id,name,label,'password',auto,newPw?'minlength="15" aria-describedby="'+id+'-hint"':'')+(newPw?'<small class="hint" id="'+id+'-hint">15 到 128 个字符，可使用一组易记的词。</small>':'');
const emailField=()=>field('email','email','邮箱','email','username','autocapitalize="off" spellcheck="false" inputmode="email"');
const editorial='<aside class="editorial" aria-label="物续笺产品介绍"><div class="editorial-copy"><div class="edition"><span></span>FOLIORILL / 物品档案</div><div class="editorial-title">物有所归。<br>用有所据。</div><p>从第一个购买记录，到最后一次交接。<br>让物品的使用与售后记录有处可寻。</p></div><div class="ledger-scene" aria-hidden="true"><div class="scene-coordinate">NO. 001 · 物品档案示例</div><div class="scene-rings"></div><div class="archive-sheet archive-back"><b>售后记录</b><span></span><span></span><span></span></div><div class="archive-sheet archive-receipt"><small>购入凭证</small><strong>原件保管</strong><i></i><i></i><span class="barcode"></span></div><div class="archive-sheet archive-front"><div class="plate-label"><span>01 / EQUIPMENT</span><span>物品档案</span></div><svg viewBox="0 0 128 100" focusable="false"><use href="/assets/objects.svg#camera"></use></svg><div class="plate-title"><b>胶片相机</b><span>FIELD 35</span></div><div class="plate-footer"><span>购买 · 保修 · 维修</span><i></i></div></div><div class="scene-index"><span>01</span><i></i><span>03</span></div></div><div class="editorial-foot"><span>购买记录</span><i></i><span>原始凭证</span><i></i><span>售后期限</span></div></aside>';
function steps(title){
  const context=page==='register'?['创建账户','保存恢复密钥']:page==='recover'?['验证身份','保管新密钥']:null;
  if(!context || !(['创建物续笺账户','找回账户','保存恢复密钥'].includes(title)))return '';
  const second=title==='保存恢复密钥';
  return '<ol class="gate-steps" aria-label="账户操作步骤"><li '+(!second?'aria-current="step"':'class="done"')+'><span aria-hidden="true">01</span>'+context[0]+'</li><li '+(second?'aria-current="step"':'')+'><span aria-hidden="true">02</span>'+context[1]+'</li></ol>';
}
function gate(title,desc,body,kicker='FOLIORILL  /  ACCOUNT'){
  document.title=title+' · 物续笺 Foliorill';
  root.innerHTML='<div class="gate'+(title==='保存恢复密钥'?' sensitive':'')+'">'+editorial+'<section class="gate-body"><div class="gate-inner">'+steps(title)+'<span class="eyebrow"></span><h1 class="heading"></h1><p class="description"></p><div data-body></div></div></section></div>';
  q('.eyebrow').textContent=kicker; q('h1').textContent=title; q('.description').textContent=desc;q('[data-body]').innerHTML=body;
  if(entryTask && ['欢迎回来','创建物续笺账户','找回账户'].includes(title)){
    const tag=q('.eyebrow');
    tag.classList.add('gate-context');
    tag.innerHTML='<svg aria-hidden="true" viewBox="0 0 24 24"><path fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" d="'+entryTask.icon+'"/></svg><span></span>';
    tag.querySelector('span').textContent=entryTask.name;
    if(title!=='找回账户')q('.description').textContent=title==='欢迎回来'?entryTask.next:'创建账户并保存恢复密钥后，即可返回'+entryTask.name+'。';
  }
  root.setAttribute('aria-busy','false');
}
function bindForm(form, callback) {
  form.addEventListener('submit',async e=>{
    e.preventDefault();if(busy||!form.reportValidity())return;
    const button=e.submitter||form.querySelector('[type=submit]');
    busy=true;form.setAttribute('aria-busy','true');if(button){button.disabled=true;button.setAttribute('aria-busy','true')}
    msg(form,'');
    try {await callback(Object.fromEntries(new FormData(form)),form)}
    catch(err){msg(form,err.message||'请稍后重试。',true);const notice=form.querySelector('[data-msg]');if(notice&&!notice.hidden){notice.tabIndex=-1;notice.focus();}}
    finally {busy=false;form.removeAttribute('aria-busy');if(button){button.disabled=false;button.removeAttribute('aria-busy')}}
  });
}
root.addEventListener('click',e=>{
  const toggle=e.target.closest('[data-pw]'); if(!toggle)return;
  const input=document.getElementById(toggle.dataset.pw), show=input.type==='password';
  input.type=show?'text':'password';toggle.textContent=show?'隐藏':'显示';toggle.setAttribute('aria-pressed',String(show));
  toggle.setAttribute('aria-label',(show?'隐藏':'显示')+(input.labels?.[0]?.textContent||'密码'));
});
function card(code,email,mode,expectedOwner=null) {
  railCleanup?.();railCleanup=null;
  const dest=mode==='recover'?gateLink('/login'):mode==='replace'?'/account':returnPath;
  const next=mode==='recover'?'重新登录':mode==='replace'?'返回账户':returnPath==='/app'?'进入我的物品':returnPath==='/import'?'返回表格导入':returnPath==='/backup'?'返回资料与迁移':'返回交接卡';
  gate('保存恢复密钥',mode==='recover'?'密码已更新，原有登录均已退出。这是你的新恢复密钥。':mode==='replace'?'旧密钥已失效。请把这份新密钥放在只有你能取到的位置。':'密码丢失时，用邮箱和这组密钥取回账户。密钥只在这里显示一次。','<output class="recovery-key" id="recovery-key" aria-label="账户恢复密钥"></output><div class="actions"><button type="button" class="btn" id="save-key">下载密钥</button><button type="button" class="btn btn-quiet" id="copy-key">复制密钥</button></div><form class="form" method="post" id="finish-key"><label class="check"><input name="saved" type="checkbox" required>我已将恢复密钥保存在安全的位置</label>'+box+'<button class="btn btn-primary" type="submit">'+next+'</button></form>','FOLIORILL  /  RECOVERY');
  const f=q('#finish-key'),out=q('#recovery-key'),save=q('#save-key'),copy=q('#copy-key');
  const retry=el('button','重新显示密钥','btn');retry.type='button';retry.hidden=true;f.before(retry);
  let version=0,disposed=false;
  function conceal(){
    version++;out.textContent='';out.style.visibility='hidden';save.disabled=true;copy.disabled=true;
  }
  function dispose(){disposed=true;conceal();code='';sensitiveCard=null;}
  function closed(replaced=false){
    dispose();gate('密钥页面已关闭',replaced?'账户恢复密钥已更新。请保管刚生成的新密钥。':'此浏览器的登录状态已改变。请回到当前账户继续。','<div class="form"><a class="btn btn-primary" href="/account">打开账户</a><a class="btn btn-quiet" href="/login">返回登录</a></div>');
    q('h1').tabIndex=-1;q('h1').focus();
  }
  async function refresh(){
    if(disposed)return false;
    conceal();const stamp=version;
    if(document.hidden)return false;
    try{
      const r=await fetch('/api/auth/me',{credentials:'same-origin',cache:'no-store',headers:expectedOwner?{'X-Foliorill-Account-ID':expectedOwner}:{}});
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
      if(stamp===version&&!disposed&&!document.hidden){msg(f,'暂时无法确认登录状态。网络恢复后可以重新显示密钥。',true);retry.hidden=false;}
      return false;
    }
  }
  sensitiveCard={refresh,conceal,dispose,close:closed};retry.onclick=refresh;refresh();
  save.onclick=async()=>{
    if(!await refresh())return;
    const blob=new Blob(['物续笺 Foliorill · 账户恢复密钥\n\n邮箱：'+email+'\n密钥：'+code+'\n\n在登录页选择「使用恢复密钥」。每次恢复账户后，均会生成新密钥。请单独妥善保管。\n'],{type:'text/plain;charset=utf-8'});
    const url=URL.createObjectURL(blob),link=el('a');link.href=url;link.download='Foliorill-账户恢复密钥.txt';document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),3000);
    msg(f,'已请求下载密钥文件，请检查浏览器下载记录。');
  };
  copy.onclick=async()=>{
    if(!await refresh())return;
    try{if(!navigator.clipboard)throw Error();await navigator.clipboard.writeText(code);msg(f,'密钥已复制。')}
    catch{const rng=document.createRange();rng.selectNodeContents(q('#recovery-key'));const sel=getSelection();sel.removeAllRanges();sel.addRange(rng);msg(f,'已选中密钥，请使用系统复制操作。')}
  };
  bindForm(f,async()=>{if(await refresh()){dispose();location.replace(dest)}});
  q('h1').tabIndex=-1;q('h1').focus({preventScroll:true});
  scrollTo({top:0,behavior:'instant'});
}
const mailControls = (id) => '<div class="verify-block"><label for="'+id+'">邮箱验证码</label><div class="verify-actions"><input class="input" id="'+id+'" name="email_code" type="text" autocomplete="one-time-code" minlength="10" maxlength="40" autocapitalize="characters" spellcheck="false" required aria-describedby="'+id+'-status"><button type="button" data-mail-start class="btn">发送验证码</button></div><p id="'+id+'-status" class="hint" data-mail-status role="status" aria-live="polite"></p><input type="hidden" name="challenge_id"></div>';
function bindEmailCheck(form,getEmail,recovery=false){
  const btn=form.querySelector('[data-mail-start]');if(!btn)return;
  const status=form.querySelector('[data-mail-status]'),code=form.elements.email_code,challenge=form.elements.challenge_id;
  const emailInput=form.elements.email;let generation=0;
  if(emailInput)emailInput.addEventListener('input',()=>{generation++;challenge.value='';code.value='';status.textContent='';btn.disabled=false;btn.removeAttribute('aria-busy');btn.textContent='发送验证码';});
  btn.addEventListener('click',async()=>{
    if(emailInput && !emailInput.reportValidity())return;
    const requested=getEmail(),expected=requested.trim().toLowerCase(),current=++generation;
    btn.disabled=true;btn.setAttribute('aria-busy','true');code.value='';challenge.value='';status.textContent='正在发送…';
    const active=()=>current===generation&&getEmail().trim().toLowerCase()===expected;
    try{const result=await api(recovery?'recover-email/start':'email-code','POST',{email:requested});
      if(!active())return;
      challenge.value=result.challenge_id;status.textContent=recovery?'验证码已请求。如该邮箱已验证，请查收邮件，10 分钟内有效。':'验证码 10 分钟内有效。请查看邮箱，或检查垃圾邮件。';
      code.focus();btn.textContent='重新发送';
    }catch(e){if(active()){status.textContent=e.message;challenge.value='';}}
    finally{if(active()){btn.disabled=false;btn.removeAttribute('aria-busy');}}
  });
}
function showForm(mode) {
  if(mode==='register'){
    gate('创建物续笺账户','用一个专属账户，保存你的物品、凭证和售后记录。','<form class="form" method="post" id="gate-form">'+field('name','name','怎么称呼你','text','nickname')+emailField()+(verifyEmail?mailControls('signup-email-code'):'')+pwd('password','password','密码','new-password',true)+box+'<button type="submit" class="btn btn-primary">创建账户</button></form><div class="under-form"><span>已有账户？ <a class="text-link" href="/login">登录</a></span></div>');
    if(verifyEmail)bindEmailCheck(q('#gate-form'),()=>q('#email').value);
    bindForm(q('#gate-form'),async d=>{const r=await api('register','POST',d);card(r.recovery_code,r.user.email,'register',r.user.id)});
  }else if(mode==='recover'){
    const useEmail=emailRecovery&&new URLSearchParams(location.search).get('method')!=='key';
    const methods=emailRecovery?'<nav class="recovery-methods" aria-label="找回方式"><a href="'+gateLink('/login?mode=recover&method=email')+'" '+(useEmail?'aria-current="page"':'')+'>邮箱验证码</a><a href="'+gateLink('/login?mode=recover&method=key')+'" '+(!useEmail?'aria-current="page"':'')+'>恢复密钥</a></nav>':'';
    const proof=useEmail?mailControls('recovery-email-code'):field('recovery-code','recovery_code','恢复密钥','text','off','autocapitalize="characters" spellcheck="false"');
    gate('找回账户',useEmail?'使用已验证的登录邮箱，设置新密码。':'输入注册邮箱与之前保存的恢复密钥。',methods+'<form class="form" method="post" id="gate-form">'+emailField()+proof+pwd('new-password','new_password','新密码','new-password',true)+box+'<button type="submit" class="btn btn-primary">重设密码</button></form><p class="under-form"><a class="text-link" href="/login">返回登录</a></p>','FOLIORILL  /  RECOVERY');
    if(useEmail)bindEmailCheck(q('#gate-form'),()=>q('#email').value,true);
    bindForm(q('#gate-form'),async d=>{const r=await api(useEmail?'recover-email/complete':'recover','POST',d);card(r.recovery_code,d.email,'recover')});
  }else{
    gate('欢迎回来','登录后，继续查看你的物品档案。','<form class="form" method="post" id="gate-form">'+emailField()+pwd('password','password','密码','current-password')+'<div class="password-help"><a class="text-link" href="/login?mode=recover">忘记密码？</a></div>'+box+'<button type="submit" class="btn btn-primary">登录</button></form><div class="under-form"><span>初次使用？ <a class="text-link" href="/register">创建账户</a></span></div>');
    bindForm(q('#gate-form'),async d=>{await api('login','POST',d);location.replace(returnPath)});
  }
}
function timestamp(s) {return new Intl.DateTimeFormat('zh-CN',{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false}).format(new Date(s*1000))}
async function sessions(){
  const scope=q('#sessions-card'),list=q('#sessions');msg(scope,'');
  try {
    const {sessions}=await api('sessions');list.replaceChildren();
    for(const s of sessions){
      const li=el('li'),meta=el('div'),glyph=el('span','', 'device-glyph');glyph.setAttribute('aria-hidden','true');meta.className='device-meta';meta.append(el('strong',s.device),el('small','最近使用 '+timestamp(s.last_seen)));li.append(glyph,meta);
      if(s.current)li.append(el('span','当前设备','current'));else{
        const btn=el('button','退出此设备','btn');btn.type='button';li.append(btn);
        btn.onclick=async()=>{btn.disabled=true;try{await api('sessions/'+encodeURIComponent(s.id),'DELETE');await globalsessions()}catch(err){msg(scope,err.message,true)}finally{btn.disabled=false}};
      }
      list.append(li);
    }
    const info=q('#session-info',scope),active=sessions.find(s=>s.current);
    if(info&&active){info.hidden=false;q('.session-total',info).textContent='共 '+sessions.length+' 个有效会话';q('.session-expiry',info).textContent='当前会话最长至 '+timestamp(active.expires_at)+'；连续 14 天未使用会提前结束。';}
  }catch(err){const info=q('#session-info',scope);if(info)info.hidden=true;msg(scope,err.message,true)}
}
const globalsessions=sessions;
function renderAccount() {
  backLink.href='/app';backLink.textContent='返回我的物品 ↗';document.title='账户设置 · 物续笺 Foliorill';
  railCleanup?.();railCleanup=mountWorkspaceRail('account');
  root.innerHTML=`<div class="settings">
    <header class="settings-head"><div><span class="eyebrow">我的账户</span><h1 class="heading">账户设置</h1><p class="description">个人资料、登录安全与档案管理。</p></div><button type="button" id="logout" class="btn">退出登录</button></header>
    <div id="account-notice">${box}</div>
    <nav class="setting-index" aria-label="账户设置分类"><a href="#identity-settings">个人资料</a><a href="#security-settings">登录与恢复</a><a href="#sessions-card">登录设备</a><a href="#data-settings">资料与迁移</a></nav>
    <div class="settings-grid">
      <section class="setting-section" id="identity-settings" aria-labelledby="profile-title">
        <div class="setting-intro"><span class="section-label">01 / PROFILE</span><h2 id="profile-title">个人资料</h2><p>管理你的称呼和登录邮箱。</p></div>
        <div class="setting-content"><div class="identity"><div class="monogram" aria-hidden="true"></div><div><strong id="owner-name"></strong><small id="owner-email"></small><small id="verification-status"></small></div></div>
        <form id="profile" class="form profile-form" method="post">${field('profile-name','name','称呼','text','nickname')}<button class="btn" type="submit">保存称呼</button>${box}</form></div>
      </section>
      <section class="setting-section" id="security-settings" aria-labelledby="security-title">
        <div class="setting-intro"><span class="section-label">02 / ACCESS</span><h2 id="security-title">登录与恢复</h2><p id="recovery-method-note"></p></div>
        <div class="setting-content settings-rows">
          <details><summary>修改密码</summary><p>修改后，其他登录设备将退出。</p><form method="post" id="change-password" class="form">${pwd('current-password','current_password','当前密码','current-password')}${pwd('change-new','new_password','新密码','new-password',true)}${box}<button class="btn btn-primary" type="submit">更新密码</button></form></details>
          <details><summary>更新恢复密钥</summary><p>生成新密钥后，旧密钥立即失效。请妥善保管新密钥。</p><form method="post" id="rotate-key" class="form">${pwd('rotate-password','password','当前密码','current-password')}${box}<button class="btn" type="submit">生成新密钥</button></form></details>
        </div>
      </section>
      <section class="setting-section" id="sessions-card" aria-labelledby="devices-title">
        <div class="setting-intro"><span class="section-label">03 / DEVICES</span><h2 id="devices-title">登录设备</h2><p>查看登录记录，退出不再使用的设备。</p></div>
        <div class="setting-content">${box}<ul class="sessions" id="sessions" aria-label="登录设备" aria-live="polite"><li>正在读取登录设备…</li></ul><div id="session-info" class="session-information" hidden><strong class="session-total"></strong><p class="session-expiry"></p></div></div>
      </section>
      <section class="setting-section" id="data-settings" aria-labelledby="data-title">
        <div class="setting-intro"><span class="section-label">04 / DATA</span><h2 id="data-title">资料与迁移</h2><p>管理个人档案、备份和账户生命周期。</p></div>
        <div class="setting-content settings-rows">
          <a class="backup-entry" href="/backup"><div><strong>完整档案备份</strong><small>导出物品、原件和售后记录，或从备份迁移。</small></div><span aria-hidden="true">↗</span></a>
          <details class="danger-section"><summary>删除账户</summary><p>永久删除此账户及本站档案。需要保留物品资料时，请先<a href="/backup">导出完整档案</a>。对方已下载或另存的副本不受影响。</p><form method="post" id="close-account" class="form">${pwd('delete-password','password','当前密码','current-password')}<label class="check"><input required type="checkbox" name="confirm">我确认永久删除此账户及其中的所有资料</label>${box}<div><button class="btn btn-danger" type="submit">永久删除账户</button></div></form></details>
        </div>
      </section>
    </div></div>`;
  root.setAttribute('aria-busy','false');
  const identity=()=>{q('.monogram').textContent=Array.from(user.name)[0]||'物';q('#owner-name').textContent=user.name;q('#owner-email').textContent=user.email;q('#verification-status').textContent=user.email_verified?'邮箱已验证':verifyEmail?'邮箱待验证':'登录邮箱';q('#profile-name').value=user.name;q('#recovery-method-note').textContent=emailRecovery&&user.email_verified?'可使用邮箱验证码或恢复密钥找回账户。':emailRecovery?'验证登录邮箱后，即可增加邮箱找回方式。':'使用恢复密钥找回账户。'};identity();
  q('#logout').onclick=async e=>{e.currentTarget.disabled=true;try{await api('logout','POST');location.replace('/login')}catch(err){q('#logout').disabled=false;msg(q('#account-notice'),err.message,true)}};
  bindForm(q('#profile'),async(d,f)=>{user=(await api('profile','PATCH',d)).user;identity();msg(f,'称呼已保存。')});
  bindForm(q('#change-password'),async(d,f)=>{await api('password','POST',d);f.reset();msg(f,'密码已更新，其他设备已退出。');await sessions()});
  bindForm(q('#rotate-key'),async(d,f)=>{const r=await api('recovery-code','POST',d);f.reset();card(r.recovery_code,user.email,'replace',user.id)});
  bindForm(q('#close-account'),async(d,f)=>{await api('account','DELETE',{password:d.password,confirm:d.confirm==='on'});f.reset();location.replace('/login?closed=1')});
  if(verifyEmail && !user.email_verified){
    const pane=el('details');pane.innerHTML='<summary>验证登录邮箱</summary><p>使用同一邮箱接收验证码，确认此地址由你使用。</p><form class="form" method="post">'+mailControls('existing-email-code')+box+'<button class="btn" type="submit">确认邮箱</button></form>';
    q('#security-settings .settings-rows').prepend(pane);
    const verifyForm=pane.querySelector('form');bindEmailCheck(verifyForm,()=>user.email);
    bindForm(verifyForm,async(body)=>{const r=await api('verify-email','POST',body);user=r.user;identity();pane.remove();msg(q('#account-notice'),'邮箱已验证。')});
  }
  sessions();
}
async function start(){
  if(page==='register'||page==='account'||page==='recover'){
    try{const config=await api('config');verifyEmail=config.registration_email_verification===true;emailRecovery=config.email_password_recovery===true;}
    catch(e){if(page==='register'){gate('账户服务暂不可用','请检查网络后再试。',box+'<button class="btn" type="button" id="retry-config">重新加载</button>');msg(q('.gate-body'),e.message,true);q('#retry-config').onclick=()=>location.reload();return;}}
  }
  if(page==='account'){
    try{user=(await api('me')).user;renderAccount()}
    catch(err){if(err.status===401){location.replace('/login');return}gate('账户暂未载入','请检查网络后重新打开。',box+'<a class="btn" href="/account">重新加载</a>');msg(q('.gate-body'),err.message,true)}
    return;
  }
  if(page!=='recover'){
    try{const {user}=await api('me');if(user){location.replace(returnPath);return}}catch{}
  }
  showForm(page);
  for (const link of root.querySelectorAll('a[href]')) { const href=link.getAttribute('href'); if(['/login','/register','/login?mode=recover'].includes(href))link.setAttribute('href',gateLink(href)); }
  if(page==='login'&&new URLSearchParams(location.search).get('closed')==='1')msg(q('#gate-form'),'账户已删除。');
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
