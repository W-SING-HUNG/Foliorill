import {problem} from "./i18n.mjs";
/** Accounts for the HTTPS edge runtime. Durable state is stored in the DB binding. */
import {drainDeletedAttachments,ownedAttachmentIDsStatement} from './items.mjs';
import {scrypt as scryptAsync, timingSafeEqual} from 'node:crypto';
const ABSOLUTE_AGE=30*86400,IDLE_AGE=14*86400, COOKIE='__Host-foliorill_session';
const encoder=new TextEncoder();
const json=(data,status=200,headers={})=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-store',...headers}});
const fail=(status,key,headers)=>{throw problem(status,key,{headers})};
const accountChanged=()=>{throw problem(409,"ACCOUNT_CHANGED")};
const expectedHeader='X-Foliorill-Account-ID';
const now=()=>Math.floor(Date.now()/1000);
const random=n=>crypto.getRandomValues(new Uint8Array(n));
const hex=b=>Array.from(new Uint8Array(b),x=>x.toString(16).padStart(2,'0')).join('');
const unhex=s=>new Uint8Array((s.match(/../g)||[]).map(x=>parseInt(x,16)));
const token=(n=24)=>btoa(Array.from(random(n),x=>String.fromCharCode(x)).join('')).replace(/\+/g,'-').replace(/\//g,'_').replace(/=/g,'');
const digest=async value=>hex(await crypto.subtle.digest('SHA-256',encoder.encode(value)));
const fingerprint=async key=>digest('recovery:'+key.toUpperCase().replace(/[-\s]/g,''));
const stmt=(env,sql,...args)=>env.DB.prepare(sql).bind(...args);
const userFields=({id,name,email})=>({id,name,email,email_verified:false});
function recovery(){
  const alphabet='ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
  // One independent 5-bit symbol per random byte, for a total of 160 random bits.
  return 'FR-'+Array.from(random(32),b=>alphabet[b&31]).join('').match(/.{4}/g).join('-');
}
function safeText(v,max){if(typeof v!=='string'||Array.from(v).length>max)fail(422,"VALIDATION_FAILED");return v}
function email(v){
  const s=safeText(v,254).trim(),parts=s.split('@');if(parts.length!==2)fail(422,"EMAIL_INVALID");
  const [local,d]=parts;let domain='';
  if(d&&/^[\p{L}\p{N}.-]+$/u.test(d)){try{domain=new URL('https://'+d+'/').hostname.toLowerCase()}catch{}}
  const labels=domain.split('.');
  if(!/^[A-Z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}$/i.test(local)||local.startsWith('.')||local.endsWith('.')||local.includes('..')||labels.length<2||
     !labels.every(l=>/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/i.test(l))||local.length+domain.length>=254)fail(422,"EMAIL_INVALID");
  return local.toLowerCase()+'@'+domain;
}
function displayName(input){const n=safeText(input,64).normalize('NFC').trim();if(!n||/[\p{Cc}\p{Cf}]/u.test(n))fail(422,"DISPLAY_NAME_INVALID");return n}
function password(input,fresh=false){
  const p=safeText(input,128).normalize('NFC');
  if(!p)fail(422,"PASSWORD_REQUIRED");
  if(fresh){
    if(Array.from(p).length<15||!p.trim())fail(422,"PASSWORD_LENGTH_INVALID");
    const common=['passwordpassword','password123456','123456789012','123456789012345','qwertyuiop123','12345678901234567890','iloveyouiloveyou'];
    if(new Set(Array.from(p)).size<2||common.includes(p.toLowerCase()))fail(422,"PASSWORD_WEAK");
  }return p;
}
const scryptProfile={N:32768,r:8,p:3,maxmem:64*1024*1024};
let hashesInFlight=0;
async function derivePassword(value,salt){
  if(hashesInFlight>=2)fail(503,"SERVER_BUSY",{'Retry-After':'3'});
  hashesInFlight++;
  try{
    return await new Promise((resolve,reject)=>scryptAsync(encoder.encode(value),salt,32,scryptProfile,(err,bytes)=>err?reject(err):resolve(bytes)));
  }finally{hashesInFlight--}
}
async function hashPw(value){
  const salt=random(16),key=await derivePassword(value,salt);
  return ['scrypt-v1',hex(salt),hex(key)].join(':');
}
async function matches(value,stored){
  const m=/^scrypt-v1:([a-f0-9]{32}):([a-f0-9]{64})$/.exec(stored||'');
  const salt=unhex(m?m[1]:'3d203e384d895339175dc53c952189c7'),expected=m?unhex(m[2]):new Uint8Array(32);
  return timingSafeEqual(await derivePassword(value,salt),expected)&&Boolean(m);
}
function device(req){const u=(req.headers.get('User-Agent')||'').slice(0,512).toLowerCase();
  const os=[['iphone','iPhone'],['ipad','iPad'],['android','Android'],['windows','Windows'],['macintosh','Mac'],['linux','Linux']].find(([s])=>u.includes(s))?.[1];
  const browser=[['edg','Edge'],['firefox','Firefox'],['fxios','Firefox'],['crios','Chrome'],['chrome','Chrome'],['safari','Safari']].find(([s])=>u.includes(s))?.[1]||'浏览器';
  return (os?os+' · ':'')+browser;
}
function readCookie(req){const raw=(req.headers.get('cookie')||'').split(';').map(s=>s.trim()).find(s=>s.startsWith(COOKIE+'='))?.slice(COOKIE.length+1);return raw&&/^[a-zA-Z0-9_-]{30,100}$/.test(raw)?raw:null}
const cookie=(v,age=ABSOLUTE_AGE)=>({'Set-Cookie':COOKIE+'='+v+'; Path=/; Max-Age='+age+'; HttpOnly; SameSite=Lax; Secure'});
async function assertSession(req,env){
  const raw=readCookie(req);if(!raw)fail(401,"SIGN_IN_REQUIRED");const t=now();
  const u=await stmt(env,'SELECT u.id,u.name,u.email,u.auth_epoch,s.id AS session_id,s.last_seen FROM users u JOIN auth_sessions s ON s.user_id=u.id AND s.epoch=u.auth_epoch WHERE s.token_hash=? AND s.expires_at>? AND s.last_seen>?',await digest(raw),t,t-IDLE_AGE).first();
  if(!u)fail(401,"SESSION_EXPIRED");
  const expected=req.headers.get(expectedHeader);if(expected!==null&&expected!==u.id)accountChanged();
  if(u.last_seen<t-300)await stmt(env,'UPDATE auth_sessions SET last_seen=? WHERE id=?',t,u.session_id).run();
  return u;
}
export async function requireUser(req,env){return userFields(await assertSession(req,env))}
async function limit(req,env,action,owner,ownerMax,hostMax,win=900){
  const t=now(),peer=req.headers.get('CF-Connecting-IP')||'edge';
  // Cloudflare supplies peer identity; do not use X-Forwarded-For.
  const k1=await digest(action+'|address|'+peer),k2=await digest(action+'|identifier|'+owner);
  const sql='INSERT INTO auth_limits (bucket,hits,expires_at) VALUES(?,1,?) ON CONFLICT(bucket) DO UPDATE SET hits=CASE WHEN expires_at<=? THEN 1 ELSE hits+1 END,expires_at=CASE WHEN expires_at<=? THEN excluded.expires_at ELSE expires_at END RETURNING hits,expires_at';
  const results=await env.DB.batch([stmt(env,'DELETE FROM auth_limits WHERE expires_at<=?',t),stmt(env,sql,k1,t+win,t,t),stmt(env,sql,k2,t+win,t,t)]);
  const a=results[1].results[0],b=results[2].results[0];
  if(a.hits>hostMax||b.hits>ownerMax)fail(429,"RATE_LIMITED",{'Retry-After':String(Math.max(a.expires_at,b.expires_at)-t)});
}
async function newSessionStatements(req,env,uid,passwordHash,epoch){
  const raw=token(32), sid=token(20), t=now(), prev=readCookie(req);
  const stmts=[stmt(env,'DELETE FROM auth_sessions WHERE expires_at<=? OR last_seen<=?',t,t-IDLE_AGE)];
  if(prev)stmts.push(stmt(env,'DELETE FROM auth_sessions WHERE token_hash=? AND EXISTS(SELECT 1 FROM users WHERE id=? AND password_hash=? AND auth_epoch=?)',await digest(prev),uid,passwordHash,epoch));
  // Password/epoch guard makes concurrent recovery invalidate the attempted sign-in.
  const index=stmts.length;
  stmts.push(stmt(env,'INSERT INTO auth_sessions(id,token_hash,user_id,epoch,created_at,last_seen,expires_at,device) SELECT ?,?,id,auth_epoch,?,?,?,? FROM users WHERE id=? AND password_hash=? AND auth_epoch=?',sid,await digest(raw),t,t,t+ABSOLUTE_AGE,device(req),uid,passwordHash,epoch));
  stmts.push(stmt(env,'DELETE FROM auth_sessions WHERE user_id=? AND id NOT IN(SELECT id FROM auth_sessions WHERE user_id=? ORDER BY created_at DESC,rowid DESC LIMIT 12)',uid,uid));
  return {raw,stmts,index};
}
async function reauth(req,env,pw){const u=await assertSession(req,env);await limit(req,env,'reauth',u.id,12,90);const row=await stmt(env,'SELECT password_hash FROM users WHERE id=? AND auth_epoch=?',u.id,u.auth_epoch).first();if(!await matches(password(pw),row?.password_hash))fail(401,"CURRENT_PASSWORD_INVALID");return [u,row.password_hash]}
async function body(req,allowed){
  if((req.headers.get('content-type')||'').split(';')[0].trim().toLowerCase()!=='application/json')fail(415,"JSON_REQUIRED_AUTH");
  let d;try{d=await req.json()}catch{fail(422,"VALIDATION_FAILED")}
  if(!d||typeof d!=='object'||Array.isArray(d)||Object.keys(d).some(k=>!allowed.includes(k))||allowed.some(k=>!(k in d)))fail(422,"VALIDATION_FAILED");return d;
}
export async function authRoute(req,env,path=new URL(req.url).pathname){
  if(!path.startsWith('/api/auth/'))return null;
  const action=path.slice('/api/auth/'.length),m=req.method;
  if(m==='POST'&&['login','register','recover','logout','email-code'].includes(action)&&req.headers.has(expectedHeader)){
    try{await assertSession(req,env)}catch(err){
      if(!(req.headers.get(expectedHeader)==='signed-out' && err instanceof Response && err.status===401))throw err;
    }
  }
  if(action==='config'&&m==='GET')return json({registration_email_verification:false,recovery:'key',email_password_recovery:false});
  if(action==='register'&&m==='POST'){
    const b=await body(req,['name','email','password']),n=displayName(b.name),e=email(b.email),p=password(b.password,true);
    await limit(req,env,'register',e,5,30,3600);
    const pw=await hashPw(p),key=recovery(),id=token(18),epoch=token(16),ss=await newSessionStatements(req,env,id,pw,epoch),k=await fingerprint(key);
    // A duplicate email leaves the insert-select session guard false; no account data are returned.
    const results=await env.DB.batch([stmt(env,'INSERT INTO users(id,email,name,password_hash,recovery_hash,auth_epoch,created_at) VALUES(?,?,?,?,?,?,?) ON CONFLICT(email) DO NOTHING',id,e,n,pw,k,epoch,now()),...ss.stmts]);
    if(!results[0].meta.changes)fail(409,"EMAIL_REGISTER_FAILED");
    return json({user:{id,name:n,email:e,email_verified:false},recovery_code:key},201,cookie(ss.raw));
  }
  if(action==='login'&&m==='POST'){
    const b=await body(req,['email','password']),e=email(b.email),v=password(b.password);
    await limit(req,env,'login',e,12,90);
    const u=await stmt(env,'SELECT * FROM users WHERE email=?',e).first();
    if(!await matches(v,u?.password_hash)||!u)fail(401,"LOGIN_INVALID");
    const ss=await newSessionStatements(req,env,u.id,u.password_hash,u.auth_epoch),rs=await env.DB.batch(ss.stmts);
    if(!rs[ss.index].meta.changes)fail(401,"ACCOUNT_REVISION_EXPIRED");return json({user:userFields(u)},200,cookie(ss.raw));
  }
  if(action==='me'&&m==='GET')return json({user:await requireUser(req,env)});
  if(action==='logout'&&m==='POST'){const raw=readCookie(req);if(raw)await stmt(env,'DELETE FROM auth_sessions WHERE token_hash=?',await digest(raw)).run();return json({ok:true},200,cookie('',0))}
  if(action==='sessions'&&m==='GET'){
    const u=await assertSession(req,env),t=now(),rs=await stmt(env,'SELECT id,device,created_at,last_seen,expires_at FROM auth_sessions WHERE user_id=? AND epoch=? AND expires_at>? AND last_seen>? ORDER BY last_seen DESC,rowid DESC',u.id,u.auth_epoch,t,t-IDLE_AGE).all();
    return json({sessions:rs.results.map(s=>({...s,current:s.id===u.session_id}))});
  }
  if(/^sessions\/[A-Za-z0-9_-]{15,70}$/.test(action)&&m==='DELETE'){
    const u=await assertSession(req,env),id=action.slice(9),r=await stmt(env,'DELETE FROM auth_sessions WHERE user_id=? AND id=?',u.id,id).run();
    if(!r.meta.changes)fail(404,"SESSION_NOT_FOUND");return json({ok:true},200,id===u.session_id?cookie('',0):{});
  }
  if(action==='profile'&&m==='PATCH'){
    const u=await assertSession(req,env),b=await body(req,['name']),n=displayName(b.name);
    const r=await stmt(env,'UPDATE users SET name=? WHERE id=? AND auth_epoch=?',n,u.id,u.auth_epoch).run();
    if(!r.meta.changes)fail(401,"ACCOUNT_REVISION_EXPIRED");return json({user:{...userFields(u),name:n}});
  }
  if(action==='password'&&m==='POST'){
    const b=await body(req,['current_password','new_password']),v=password(b.new_password,true),[u,old]=await reauth(req,env,b.current_password);
    if(v===password(b.current_password))fail(422,"PASSWORD_UNCHANGED");const pw=await hashPw(v),ep=token(16),ss=await newSessionStatements(req,env,u.id,pw,ep);
    const rs=await env.DB.batch([stmt(env,'UPDATE users SET password_hash=?,auth_epoch=? WHERE id=? AND password_hash=? AND auth_epoch=?',pw,ep,u.id,old,u.auth_epoch),
      stmt(env,'DELETE FROM auth_sessions WHERE user_id=? AND epoch=? AND EXISTS (SELECT 1 FROM users WHERE id=? AND auth_epoch=?)',u.id,u.auth_epoch,u.id,ep),...ss.stmts]);
    if(!rs[0].meta.changes||!rs[ss.index+2].meta.changes)fail(409,"ACCOUNT_REVISION_CONFLICT");return json({ok:true},200,cookie(ss.raw));
  }
  if(action==='recovery-code'&&m==='POST'){
    const b=await body(req,['password']),[u,old]=await reauth(req,env,b.password),key=recovery(),r=await stmt(env,'UPDATE users SET recovery_hash=? WHERE id=? AND password_hash=? AND auth_epoch=?',await fingerprint(key),u.id,old,u.auth_epoch).run();
    if(!r.meta.changes)fail(409,"ACCOUNT_REVISION_CONFLICT");return json({recovery_code:key});
  }
  if(action==='recover'&&m==='POST'){
    const b=await body(req,['email','recovery_code','new_password']),e=email(b.email),v=password(b.new_password,true),h=await fingerprint(safeText(b.recovery_code,100));
    if(readCookie(req)){
      let current=null;try{current=await assertSession(req,env)}catch(err){if(!(err instanceof Response)||err.status!==401)throw err;}
      if(current&&current.email!==e)accountChanged();
    }
    await limit(req,env,'recover',e,8,40,3600);const u=await stmt(env,'SELECT id,auth_epoch FROM users WHERE email=? AND recovery_hash=?',e,h).first();
    if(!u)fail(400,"RECOVERY_KEY_INVALID");
    const pw=await hashPw(v),key=recovery(),ep=token(16),r=await env.DB.batch([stmt(env,'UPDATE users SET password_hash=?,recovery_hash=?,auth_epoch=? WHERE id=? AND recovery_hash=?',pw,await fingerprint(key),ep,u.id,h),
      stmt(env,'DELETE FROM auth_sessions WHERE user_id=? AND epoch=? AND EXISTS (SELECT 1 FROM users WHERE id=? AND auth_epoch=?)',u.id,u.auth_epoch,u.id,ep)]);
    if(!r[0].meta.changes)fail(400,"RECOVERY_KEY_USED");return json({ok:true,recovery_code:key});
  }
  if(action==='account'&&m==='DELETE'){
    const b=await body(req,['password','confirm']);if(b.confirm!==true)fail(422,"ACCOUNT_DELETE_CONFIRM_REQUIRED");
    const [u,pw]=await reauth(req,env,b.password),[ids,r]=await env.DB.batch([ownedAttachmentIDsStatement(env,u.id), stmt(env,'DELETE FROM users WHERE id=? AND password_hash=? AND auth_epoch=?',u.id,pw,u.auth_epoch)]);
    if(!r.meta.changes)fail(409,"ACCOUNT_REVISION_CONFLICT");
    try{await drainDeletedAttachments(env,{preferred:ids.results.map(x=>x.id)})}catch{}
    return json({ok:true},200,cookie('',0));
  }
  fail(404,"ACCOUNT_ACTION_NOT_FOUND");
}
