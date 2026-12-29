import assert from 'node:assert/strict';
import { test } from 'node:test';
import { DatabaseSync } from 'node:sqlite';
import { readFileSync } from 'node:fs';
import { authRoute } from '../edge/auth.mjs';

function fixture(){
 const db=new DatabaseSync(':memory:');db.exec('PRAGMA foreign_keys=ON');
 for(const file of ['0001_auth.sql','0002_items.sql']){const source=readFileSync(new URL('../edge/migrations/'+file,import.meta.url),'utf8');for(const query of source.split('--> statement-breakpoint'))db.exec(query)}
 const env={DB:{prepare(sql){return {bind(...vals){
   const q=db.prepare(sql),all=()=>q.all(...vals),first=()=>q.get(...vals)??null;
   const apply=()=>{
     if(/\bRETURNING\b/i.test(sql))return {results:all(),meta:{changes:db.prepare('SELECT changes() AS n').get().n}};
     if(/^\s*(?:SELECT|WITH)/i.test(sql))return {results:all(),meta:{changes:0}};
     return {results:[],meta:{changes:Number(q.run(...vals).changes)}};
   };
   return {first,all:()=>({results:all()}),run:apply,apply};
 }}},async batch(ss){db.exec('BEGIN');try{const r=ss.map(s=>s.apply());db.exec('COMMIT');return r}catch(e){db.exec('ROLLBACK');throw e}}},BUCKET:{delete:async()=>{}}};
 const agent=()=>{let cookie;return {async call(m,p,body,extraHeaders={}){
   const path='/api/auth/'+p, r=new Request('https://foliorill.example'+path,{method:m,headers:{'Content-Type':'application/json','User-Agent':'Mozilla Chrome','CF-Connecting-IP':'192.0.2.1',...(cookie?{cookie}:{}),...extraHeaders},body:body?JSON.stringify(body):undefined});
   let resp;try{resp=await authRoute(r,env,path)}catch(e){if(e instanceof Response)resp=e;else throw e}
   if(resp.headers.has('set-cookie'))cookie=resp.headers.get('set-cookie').split(';')[0];
   return {status:resp.status,body:await resp.json(),headers:resp.headers};
 }}};
 return {env,db,agent};
}
const form={email:'test@example.test',name:'张同学',password:'Bamboo bookcase 337'};
const credentials={email:form.email,password:form.password};
test('account lifecycle uses persistent sessions, secure cookies and scoped device revocation',async()=>{
 const {db,agent}=fixture(),a=agent(),b=agent(),other=agent();
 assert.equal((await a.call('POST','register',{...form,password:'A word and tea'})).status,422);
 const reg=await a.call('POST','register',form);assert.equal(reg.status,201);assert.match(reg.headers.get('set-cookie'),/^__Host-foliorill_session=.+HttpOnly.*Secure/);assert.equal((await a.call('GET','me')).body.user.name,form.name);
 assert.equal((await b.call('POST','login',credentials)).status,200);
 const s=(await a.call('GET','sessions')).body.sessions;assert.equal(s.length,2);
 let extra=await other.call('POST','register',{...form,email:'other@example.test'});assert.equal(extra.status,201);
 assert.equal((await other.call('DELETE','sessions/'+s[0].id)).status,404);
 assert.equal((await a.call('DELETE','sessions/'+s.find(x=>!x.current).id)).status,200);assert.equal((await b.call('GET','me')).status,401);
 assert.equal((await a.call('PATCH','profile',{name:'新称呼'})).body.user.name,'新称呼');
 assert.equal((await a.call('POST','register',form)).status,409);assert.equal((await a.call('GET','me')).status,200);
 assert.equal((await a.call('POST','logout')).status,200);assert.equal((await a.call('GET','me')).status,401);db.close();
});
test('one-time recovery, account credential rotation and removal',async()=>{
 const {db,agent}=fixture(),a=agent(),b=agent();const created=await a.call('POST','register',form),old=created.body.recovery_code;
 await b.call('POST','login',credentials);
 const c=await a.call('POST','recovery-code',{password:form.password}),key=c.body.recovery_code;assert.equal(c.status,200);assert.notEqual(old,key);
 const newPw='Paper cabinet and plum 733',pending='Paper and willow 732';
 let r=await a.call('POST','password',{current_password:form.password,new_password:newPw});assert.equal(r.status,200);
 assert.equal((await a.call('GET','me')).status,200);assert.equal((await b.call('GET','me')).status,401);
 assert.equal((await b.call('POST','recover',{email:form.email,recovery_code:old,new_password:pending})).status,400);
 r=await b.call('POST','recover',{email:form.email,recovery_code:key,new_password:pending});assert.equal(r.status,200);assert.notEqual(r.body.recovery_code,key);assert(!r.headers.has('set-cookie'));
 assert.equal((await b.call('POST','recover',{email:form.email,recovery_code:key,new_password:pending})).status,400);
 assert.equal((await a.call('GET','me')).status,401);assert.equal((await b.call('POST','login',{email:form.email,password:pending})).status,200);
 assert.equal((await b.call('DELETE','account',{password:pending,confirm:false})).status,422);assert.equal((await b.call('DELETE','account',{password:pending,confirm:true})).status,200);
 assert.equal((await b.call('GET','me')).status,401);assert.equal(db.prepare('select count(*) as n from users').get().n,0);db.close();
});
test('throttling is durable, not tied to one browser cookie',async()=>{
 const {db,agent}=fixture(),a=agent(),b=agent();
 const key=Buffer.from(await crypto.subtle.digest('SHA-256',new TextEncoder().encode('login|identifier|'+form.email))).toString('hex');
 db.prepare('INSERT INTO auth_limits VALUES(?,?,?)').run(key,12,Math.floor(Date.now()/1000)+800);
 for(const client of [a,b]){const r=await client.call('POST','login',credentials);assert.equal(r.status,429);assert.ok(Number(r.headers.get('retry-after'))>0)}
 db.close();
});

test('sign-in forms respect a session opened in another tab',async()=>{
 const {db,agent}=fixture(),a=agent(),guest={'X-Foliorill-Account-ID':'signed-out'};
 try{
   assert.equal((await a.call('POST','register',form,guest)).status,201);
   const original=(await a.call('GET','me')).body.user.id;
   for(const [op,body] of [['login',credentials],['register',{...form,email:'different@example.test'}]]){
     const res=await a.call('POST',op,body,guest);
     assert.equal(res.status,409);assert.equal(res.body.code,'ACCOUNT_CHANGED');
     assert.equal((await a.call('GET','me')).body.user.id,original);
   }
   assert.equal((await a.call('POST','logout')).status,200);
   assert.equal((await a.call('POST','login',credentials,guest)).status,200);
 }finally{db.close();}
});

test('edge without a mail transport exposes only offline account recovery',async()=>{
 const {db,agent}=fixture(),visitor=agent();
 try{
   const config=await visitor.call('GET','config');
   assert.equal(config.body.registration_email_verification,false);
   assert.equal(config.body.email_password_recovery,false);
   assert.equal(config.body.recovery,'key');
   assert.equal((await visitor.call('POST','recover-email/start',{email:form.email})).status,404);
   assert.equal((await visitor.call('POST','recover-email/complete',{
     email:form.email,challenge_id:'example',email_code:'AAAAAAAAAA',new_password:form.password,
   })).status,404);
 }finally{db.close();}
});
