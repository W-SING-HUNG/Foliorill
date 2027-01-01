import {problem} from "./i18n.mjs";
import {canonicalText} from "../web/portable-values.js";

/** Private, item-scoped one-time follow-up actions. */
const MAX_ACTIONS=500,MAX_ACCOUNT_ACTIONS=5000;
const fields=["id","title","due_on","status","source_event_id","completion_event_id","completed_on","cancelled_on"];
const valueFields=fields.slice(1),project=fields.join(",");
export const ACTION_SUMMARY_SQL=`, (SELECT count(*) FROM item_actions a WHERE a.item_id=i.id) AS action_count,
    (SELECT count(*) FROM item_actions a WHERE a.item_id=i.id AND a.status='open') AS open_action_count,
    (SELECT min(a.due_on) FROM item_actions a WHERE a.item_id=i.id AND a.status='open') AS next_action_due`;
export const ACTION_DETAIL_SQL=`SELECT ${fields.map(x=>"a."+x).join(",")} FROM items i CROSS JOIN item_actions a ON a.item_id=i.id
    WHERE i.id=? AND i.owner_id=? ORDER BY a.due_on,a.id`;
export const ACTION_QUERY_FROM=` FROM items i CROSS JOIN item_actions a INDEXED BY item_actions_by_item ON a.item_id=i.id
    WHERE i.owner_id=? AND i.archived_at IS NULL AND a.status='open'`;
export const ACTION_PAGE_SQL=`SELECT a.id,a.title,a.due_on,i.id AS item_id,i.name AS item_name,i.updated_at`+ACTION_QUERY_FROM+
    ` AND (?='all' OR ?='overdue' AND a.due_on<? OR ?='today' AND a.due_on=? OR ?='upcoming' AND a.due_on>?) ORDER BY a.due_on,a.id LIMIT ? OFFSET ?`;
const sql=(env,q,...args)=>env.DB.prepare(q).bind(...args),changed=r=>Number(r?.meta?.changes||0);
const id=()=>crypto.randomUUID().replaceAll("-",""),now=()=>new Date().toISOString();
const fail=(status,key,options)=>{throw problem(status,key,options)},validID=x=>typeof x==="string"&&/^[a-f0-9]{32}$/.test(x);
const json=(body,status=200)=>Response.json(body,{status,headers:{"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"}});
const isObject=v=>v!==null&&typeof v==="object"&&!Array.isArray(v);
const ownKeys=(value,allowed)=>isObject(value)&&Object.keys(value).every(k=>allowed.includes(k));
function actionText(value,field,max,required=false,multiline=false){
 if(value==null)value="";
 if(typeof value!=="string")fail(422,"TEXT_TYPE_INVALID",{field});
 value=canonicalText(value);
 if(required&&!value)fail(422,"TEXT_REQUIRED",{field});
 if([...value].length>max||/[\p{Cc}\p{Cs}]/u.test(value.replace(/[\t\n]/g,"")))fail(422,"TEXT_TOO_LONG_OR_INVALID",{field});
 if(!multiline&&/[\t\n\u2028\u2029]/u.test(value))fail(422,"TEXT_ONE_LINE_EDGE",{field});
 return value;
}
const ref=v=>{if(v!==null&&!validID(v))fail(422,"ACTION_LINK_INVALID");return v;};
const sameState=v=>v.status==="open"&&v.completed_on===null&&v.cancelled_on===null&&v.completion_event_id===null||
  v.status==="completed"&&v.completed_on!==null&&v.cancelled_on===null||
  v.status==="cancelled"&&v.completed_on===null&&v.cancelled_on!==null&&v.completion_event_id===null;
const civil=(ctx,v,optional=false)=>{
  if(v===null&&optional)return null;if(typeof v!=="string"||!v)fail(422,"ACTION_DATE_INVALID");
  let d;try{d=ctx.calendarDate(v)}catch(e){if(e instanceof Response)fail(422,"ACTION_DATE_INVALID");throw e;}
  if(!d)fail(422,"ACTION_DATE_INVALID");return d;
};
const version=(req,identity=false)=>{const v=req.headers.get("If-Match");if(v===null)fail(428,identity?"RESTORE_REVISION_REQUIRED":"ACTION_REVISION_REQUIRED");return v;};
const requestKey=req=>{const k=req.headers.get("Idempotency-Key");if(k===null)fail(422,"ACTION_KEY_REQUIRED");if(!validID(k))fail(422,"ACTION_KEY_INVALID");return k;};
const future=value=>value>new Date(Date.now()+14*3600000).toISOString().slice(0,10);
const quoted=v=>'"'+v+'"';
// Stable request identity; normalized object fields are independent of input key order.
function canonical(value){if(Array.isArray(value))return value.map(canonical);if(isObject(value))return Object.fromEntries(Object.keys(value).sort().map(k=>[k,canonical(value[k])]));return value;}
async function fingerprint(op,iid,aid,expected,value,identity){const data=new TextEncoder().encode(JSON.stringify(canonical([op,iid,aid,expected,value,identity])));return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",data)),x=>x.toString(16).padStart(2,"0")).join("");}
const parentLink=`(? IS NULL OR EXISTS(SELECT 1 FROM item_events e WHERE e.id=? AND e.item_id=i.id))`;
const eventLinks=`(SELECT count(*) FROM item_attachments f WHERE f.item_id=i.id AND f.state='ready' AND f.id IN(SELECT value FROM json_each(?)))=?`;
const accountCount=`(SELECT count(*) FROM items j CROSS JOIN item_actions a INDEXED BY item_actions_by_item ON a.item_id=j.id WHERE j.owner_id=?)`;
const eventCount=`(SELECT count(*) FROM item_events e WHERE e.item_id=i.id)`;
const accountEvents=`(SELECT count(*) FROM item_events e JOIN items j ON e.item_id=j.id WHERE j.owner_id=?)`;
function clearExpired(env,uid,iid){return sql(env,"DELETE FROM item_action_receipts WHERE item_id=? AND expires_at<=unixepoch() AND EXISTS(SELECT 1 FROM items WHERE id=? AND owner_id=?)",iid,iid,uid);}
function receipt(env,uid,iid,key,op,aid,digest,attempt,identity,admission,params,resultEventId=null){
 return sql(env,`INSERT OR IGNORE INTO item_action_receipts(item_id,request_key,operation,action_id,digest,attempt,identity,expires_at,result_event_id)
  SELECT i.id,?,?,?,?,?,?,CASE WHEN ?=1 THEN NULL ELSE unixepoch()+172800 END,? ${admission}`,key,op,aid,digest,attempt,identity?1:0,identity?1:0,resultEventId,...params);
}
const admitReceipt=`EXISTS(SELECT 1 FROM item_action_receipts r WHERE r.item_id=? AND r.request_key=? AND r.attempt=?)`;
function commitReceipt(env,ctx,uid,iid,key,attempt){return [
 sql(env,"UPDATE items SET updated_at="+ctx.bumpStamp+" WHERE id=? AND owner_id=? AND "+admitReceipt,now(),iid,uid,iid,key,attempt),
 sql(env,`UPDATE item_action_receipts SET committed_revision=(SELECT updated_at FROM items WHERE id=? AND owner_id=?) WHERE item_id=? AND request_key=? AND attempt=?`,iid,uid,iid,key,attempt)
];}
function readReceipt(env,uid,iid,key){return sql(env,`SELECT r.digest,r.attempt,r.action_id,r.committed_revision,r.result_event_id,EXISTS(SELECT 1 FROM item_actions a WHERE a.id=r.action_id AND a.item_id=r.item_id) AS alive
 FROM item_action_receipts r JOIN items i ON i.id=r.item_id WHERE i.id=? AND i.owner_id=? AND r.request_key=?`,iid,uid,key);}
const itemMissing=()=>fail(404,"ITEM_NOT_FOUND_RECORD");
async function response(ctx,env,uid,iid,relationships,replayed,status=200,confirmation={}){return json({item:await ctx.itemDetail(env,uid,iid,null,relationships,true),...(replayed===undefined?{}:{replayed}),...confirmation},status);}
async function acknowledge(ctx,env,uid,iid,prior,digest,attempt,identity,relationships,status){
 if(!prior.digest||!prior.alive)fail(410,"ACTION_REMOVED_INTENT");if(prior.digest!==digest)fail(409,"ACTION_INTENT_CONFLICT");
 if(!prior.committed_revision)fail(409,"RESTORE_IDENTITY_UNAVAILABLE");
 if(identity)return ctx.identityResult(iid,prior.action_id,prior.committed_revision,prior.attempt!==attempt);
 return response(ctx,env,uid,iid,relationships,prior.attempt!==attempt,status,{action_id:prior.action_id,committed_revision:prior.committed_revision,result_event_id:prior.result_event_id});
}
async function nextActions(req,env,uid,ctx){
 if(req.method!=="GET")fail(405,"METHOD_NOT_ALLOWED_AT_PATH");
 const params=new URL(req.url).searchParams,today=civil(ctx,params.get("today")),window=params.get("window")??"all",o=params.get("offset")??"0",l=params.get("limit")??"50";
 if(!["all","overdue","today","upcoming"].includes(window)||!/^\d{1,5}$/.test(o)||!/^\d{1,2}$/.test(l))fail(422,"ACTION_QUERY_INVALID");
 const offset=Number(o),limit=Number(l);if(offset>MAX_ACCOUNT_ACTIONS||limit<1||limit>50)fail(422,"ACTION_QUERY_INVALID");
 const [summary,page]=await env.DB.batch([
   sql(env,`SELECT count(*) AS total,coalesce(sum(a.due_on<?),0) AS overdue,coalesce(sum(a.due_on=?),0) AS today,coalesce(sum(a.due_on>?),0) AS upcoming`+ACTION_QUERY_FROM,today,today,today,uid),
   sql(env,ACTION_PAGE_SQL,uid,window,window,today,window,today,window,today,limit,offset)
 ]);
 const {total:all,...counts}=summary.results[0],total=window==="all"?Number(all):Number(counts[window]),actions=page.results.map(r=>({id:r.id,title:r.title,due_on:r.due_on,item:{id:r.item_id,name:r.item_name,updated_at:r.updated_at}}));
 return json({actions,total,counts,next_offset:actions.length&&offset+actions.length<total?offset+actions.length:null});
}

async function create(req,env,uid,iid,ctx,relationships){
 const identity=req.headers.get("X-Foliorill-Response")==="identity",key=requestKey(req),expected=version(req,identity),input=await ctx.jsonBody(req);
 const allowed=identity?valueFields:["title","due_on","source_event_id"];
 if(!ownKeys(input,allowed)||!Object.hasOwn(input,"title")||!Object.hasOwn(input,"due_on")||identity&&valueFields.some(k=>!Object.hasOwn(input,k)))fail(422,"ACTION_FIELDS_INVALID");
 const value={title:actionText(input.title,"title",160,true),due_on:civil(ctx,input.due_on),status:identity?input.status:"open",
   source_event_id:ref(input.source_event_id??null),completion_event_id:identity?ref(input.completion_event_id):null,
   completed_on:identity?civil(ctx,input.completed_on,true):null,cancelled_on:identity?civil(ctx,input.cancelled_on,true):null};
 if(!sameState(value))fail(422,"ACTION_STATE_INVALID");
 const digest=await fingerprint("create",iid,null,expected,value,identity),attempt=id(),aid=id(),stamp=now(),source=value.source_event_id,result=value.completion_event_id;
 const gate=`FROM items i WHERE i.id=? AND i.owner_id=? AND '"'||i.updated_at||'"'=? AND ${parentLink} AND ${parentLink}
   AND (SELECT count(*) FROM item_actions a WHERE a.item_id=i.id)<? AND ${accountCount}<?`;
 const params=[iid,uid,expected,source,source,result,result,MAX_ACTIONS,uid,MAX_ACCOUNT_ACTIONS];
 const statements=[clearExpired(env,uid,iid),receipt(env,uid,iid,key,"create",aid,digest,attempt,identity,gate,params),
  sql(env,`INSERT INTO item_actions(id,item_id,title,due_on,status,source_event_id,completion_event_id,completed_on,cancelled_on,created_at)
   SELECT ?,i.id,?,?,?,?,?,?,?,? FROM items i WHERE i.id=? AND i.owner_id=? AND ${admitReceipt}`,aid,...valueFields.map(k=>value[k]),stamp,iid,uid,iid,key,attempt),
  ...commitReceipt(env,ctx,uid,iid,key,attempt),readReceipt(env,uid,iid,key),
  sql(env,`SELECT i.updated_at,${parentLink} AS source_valid,${parentLink} AS result_valid,(SELECT count(*) FROM item_actions a WHERE a.item_id=i.id) AS count,${accountCount} AS total FROM items i WHERE i.id=? AND i.owner_id=?`,source,source,result,result,uid,iid,uid)];
 const out=await env.DB.batch(statements),prior=out.at(-2).results[0],current=out.at(-1).results[0];
 if(prior)return acknowledge(ctx,env,uid,iid,prior,digest,attempt,identity,relationships,201);
 if(!current)itemMissing();if(expected!==quoted(current.updated_at))fail(412,identity?"RESTORE_REVISION_CONFLICT":"ACTION_REVISION_CONFLICT");
 if(!current.source_valid||!current.result_valid)fail(422,"ACTION_LINK_INVALID");
 if(Number(current.count)>=MAX_ACTIONS)fail(409,"ACTION_CAPACITY",{limit:MAX_ACTIONS});
 if(Number(current.total)>=MAX_ACCOUNT_ACTIONS)fail(409,"ACCOUNT_ACTION_CAPACITY",{limit:MAX_ACCOUNT_ACTIONS});
 fail(409,"ACTION_INTENT_CONFLICT");
}

function readState(env,uid,iid,aid,source=null){return sql(env,`SELECT i.updated_at,a.status,${parentLink} AS source_valid FROM items i LEFT JOIN item_actions a ON a.item_id=i.id AND a.id=? WHERE i.id=? AND i.owner_id=?`,source,source,aid,iid,uid);}
function stateCheck(current,expected,open=true){
 if(!current)itemMissing();if(current.status===null)fail(404,"ACTION_NOT_FOUND");
 if(expected!==quoted(current.updated_at))fail(412,"ACTION_REVISION_CONFLICT");if(open&&current.status!=="open")fail(409,"ACTION_TRANSITION_INVALID");
 if(!current.source_valid)fail(422,"ACTION_LINK_INVALID");
}
async function edit(req,env,uid,iid,aid,ctx,relationships){
 const expected=version(req),input=await ctx.jsonBody(req);if(!ownKeys(input,["title","due_on","source_event_id"]))fail(422,"ACTION_FIELDS_INVALID");
 const value={};if(Object.hasOwn(input,"title"))value.title=actionText(input.title,"title",160,true);
 if(Object.hasOwn(input,"due_on"))value.due_on=civil(ctx,input.due_on);if(Object.hasOwn(input,"source_event_id"))value.source_event_id=ref(input.source_event_id);
 const keys=Object.keys(value),source=value.source_event_id??null,operations=[];
 if(keys.length){operations.push(sql(env,`UPDATE item_actions SET ${keys.map(k=>k+"=?").join(",")} WHERE id=? AND item_id=? AND status='open'
   AND EXISTS(SELECT 1 FROM items i WHERE i.id=? AND i.owner_id=? AND '"'||i.updated_at||'"'=? AND ${parentLink})
   AND (${keys.map(k=>k+" IS NOT ?").join(" OR ")})`,...keys.map(k=>value[k]),aid,iid,iid,uid,expected,source,source,...keys.map(k=>value[k])),
   sql(env,"UPDATE items SET updated_at="+ctx.bumpStamp+" WHERE changes()=1 AND id=? AND owner_id=?",now(),iid,uid));}
 operations.push(readState(env,uid,iid,aid,source));const out=await env.DB.batch(operations);
 if(!keys.length||!changed(out[0]))stateCheck(out.at(-1).results[0],expected);
 return response(ctx,env,uid,iid,relationships,undefined);
}

function eventInput(ctx,data){
 if(!ownKeys(data,["date","kind","title","notes","attachment_ids"])||!Object.hasOwn(data,"date")||!Object.hasOwn(data,"title"))fail(422,"EVENT_FIELDS_INVALID");
 const dt=ctx.calendarDate(data.date);if(!dt)fail(422,"EVENT_DATE_REQUIRED");
 return {date:dt,kind:actionText(data.kind,"kind",40)||"记录",title:actionText(data.title,"title",160,true),notes:actionText(data.notes,"event_notes",4000,false,true),
   attachment_ids:Object.hasOwn(data,"attachment_ids")?ctx.idSetInput(data.attachment_ids,ctx.MAX_DOCS,"EVENT_ATTACHMENTS_INVALID"):[]};
}
async function transition(req,env,uid,iid,aid,op,ctx,relationships){
 const key=requestKey(req),expected=version(req),input=await ctx.jsonBody(req);let value,selected=null,event=null,status,completed=null,cancelled=null;
 if(op==="complete"){
  if(!ownKeys(input,["completed_on","completion_event_id","result_event"])||!Object.hasOwn(input,"completed_on"))fail(422,"ACTION_FIELDS_INVALID");
  completed=civil(ctx,input.completed_on);selected=ref(input.completion_event_id??null);
  if(input.result_event!==undefined&&input.result_event!==null)event=eventInput(ctx,input.result_event);
  if(selected!==null&&event!==null)fail(422,"ACTION_RESULT_INVALID");status="completed";value={completed_on:completed,completion_event_id:selected,result_event:event};
 }else if(op==="cancel"){
  if(!ownKeys(input,["cancelled_on"])||!Object.hasOwn(input,"cancelled_on"))fail(422,"ACTION_FIELDS_INVALID");cancelled=civil(ctx,input.cancelled_on);status="cancelled";value={cancelled_on:cancelled};
 }else{
  if(!ownKeys(input,[]))fail(422,"ACTION_FIELDS_INVALID");status="open";value={};
 }
 const tooLate=op!=="reopen"&&future(completed??cancelled),links=JSON.stringify(event?.attachment_ids??[]),n=event?.attachment_ids.length??0,
   newEvent=event!==null,eid=newEvent?id():selected,attempt=id(),digest=await fingerprint(op,iid,aid,expected,value,false),stamp=now();
 const gate=`FROM items i JOIN item_actions a ON a.item_id=i.id WHERE i.id=? AND i.owner_id=? AND '"'||i.updated_at||'"'=? AND a.id=?
   AND (?=0 AND a.status='open' OR ?=1 AND a.status<>'open') AND ?=0 AND ${parentLink}
   AND (?=0 OR (${eventLinks} AND ${eventCount}<? AND ${accountEvents}<?))`;
 const params=[iid,uid,expected,aid,op==="reopen"?1:0,op==="reopen"?1:0,tooLate?1:0,selected,selected,newEvent?1:0,links,n,ctx.MAX_EVENTS,uid,ctx.MAX_ACCOUNT_EVENTS];
 const operations=[clearExpired(env,uid,iid),receipt(env,uid,iid,key,op,aid,digest,attempt,false,gate,params,op==="complete"?eid:null)];
 if(newEvent){operations.push(sql(env,`INSERT INTO item_events(id,item_id,kind,title,date,notes,created_at)
   SELECT ?,i.id,?,?,?,?,? FROM items i WHERE i.id=? AND i.owner_id=? AND ${admitReceipt}`,eid,event.kind,event.title,event.date,event.notes,stamp,iid,uid,iid,key,attempt),
   sql(env,`INSERT INTO item_event_attachments(item_id,event_id,attachment_id) SELECT ?,?,value FROM json_each(?) WHERE EXISTS(SELECT 1 FROM item_events WHERE id=? AND item_id=?)`,iid,eid,links,eid,iid));}
 operations.push(sql(env,`UPDATE item_actions SET status=?,completed_on=?,cancelled_on=?,completion_event_id=? WHERE id=? AND item_id=? AND ${admitReceipt}`,status,completed,cancelled,eid,aid,iid,iid,key,attempt),
  ...commitReceipt(env,ctx,uid,iid,key,attempt),readReceipt(env,uid,iid,key),
  sql(env,`SELECT i.updated_at,a.status,${parentLink} AS result_valid,${eventLinks} AS ready_links,${eventCount} AS event_count,${accountEvents} AS account_events
   FROM items i LEFT JOIN item_actions a ON a.item_id=i.id AND a.id=? WHERE i.id=? AND i.owner_id=?`,selected,selected,links,n,uid,aid,iid,uid));
 const out=await env.DB.batch(operations),prior=out.at(-2).results[0],current=out.at(-1).results[0];
 if(prior)return acknowledge(ctx,env,uid,iid,prior,digest,attempt,false,relationships,200);
 if(!current)itemMissing();if(current.status===null)fail(404,"ACTION_NOT_FOUND");if(expected!==quoted(current.updated_at))fail(412,"ACTION_REVISION_CONFLICT");
 if(op==="reopen"?current.status==="open":current.status!=="open")fail(409,"ACTION_TRANSITION_INVALID");
 if(tooLate)fail(422,"ACTION_RESOLVED_DATE_FUTURE");if(!current.result_valid)fail(422,"ACTION_LINK_INVALID");
 if(newEvent){if(!current.ready_links)fail(422,"EVENT_ATTACHMENTS_INVALID");if(Number(current.event_count)>=ctx.MAX_EVENTS)fail(409,"ITEM_EVENT_CAPACITY",{limit:ctx.MAX_EVENTS});if(Number(current.account_events)>=ctx.MAX_ACCOUNT_EVENTS)fail(409,"ACCOUNT_EVENT_CAPACITY",{limit:ctx.MAX_ACCOUNT_EVENTS});}
 fail(409,"ACTION_INTENT_CONFLICT");
}
async function remove(req,env,uid,iid,aid,ctx,relationships){
 const expected=version(req),results=await env.DB.batch([
  sql(env,`DELETE FROM item_actions WHERE id=? AND item_id IN(SELECT id FROM items WHERE id=? AND owner_id=? AND '"'||updated_at||'"'=?)`,aid,iid,uid,expected),
  sql(env,"UPDATE items SET updated_at="+ctx.bumpStamp+" WHERE changes()=1 AND id=? AND owner_id=?",now(),iid,uid),readState(env,uid,iid,aid)
 ]);
 if(!changed(results[0])){stateCheck(results[2].results[0],expected,false);fail(409,"ACTION_INTENT_CONFLICT");}
 return response(ctx,env,uid,iid,relationships,undefined);
}
export async function actionsRoute(req,env,path,user,ctx){
 if(path==="/api/items/next-actions"||path==="/api/items/next-actions/"){
  if(!user?.id)fail(401,"SIGN_IN_REQUIRED_SHORT");return nextActions(req,env,user.id,ctx);
 }
 const route=/^\/api\/items\/([^/]+)\/actions(?:\/([^/]+)(?:\/(complete|cancel|reopen))?)?\/?$/.exec(path);
 if(!route)return null;if(!user?.id)fail(401,"SIGN_IN_REQUIRED_SHORT");
 const [,iid,aid,op]=route,uid=user.id,include=new URL(req.url).searchParams.get("include"),relationships=["relationships","relationships,actions","actions,relationships"].includes(include);
 await ctx.own(env,uid,iid);if(aid&&!validID(aid))fail(404,"ACTION_NOT_FOUND");
 const method=req.method.toUpperCase();
 if(!aid&&method==="POST")return create(req,env,uid,iid,ctx,relationships);
 if(aid&&!op&&method==="PATCH")return edit(req,env,uid,iid,aid,ctx,relationships);
 if(aid&&!op&&method==="DELETE")return remove(req,env,uid,iid,aid,ctx,relationships);
 if(aid&&op&&method==="POST")return transition(req,env,uid,iid,aid,op,ctx,relationships);
 fail(405,"METHOD_NOT_ALLOWED_AT_PATH");
}
