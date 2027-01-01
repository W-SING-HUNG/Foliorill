import {problem,rowProblem,apiLanguage,message,exportLanguage} from "./i18n.mjs";
import currencyCodes from "../web/currencies.json" with {type:"json"};
import {actionsRoute,ACTION_DETAIL_SQL,ACTION_SUMMARY_SQL} from "./actions.mjs";
import {canonicalText,historicalText,historicalFilename,originalEnvelope,filenameCharacterAllowed,normalizeFilename,spreadsheetFormulaRisk} from "../web/portable-values.js";
/** Item collection, service history and private original documents for D1 and R2. */
const itemKeys="name category brand model purchased_on return_until warranty_until merchant notes currency price serial archived_at".split(" ");
const attrs="id name category brand model purchased_on return_until warranty_until merchant notes currency price serial created_at updated_at archived_at".split(" ");
const txtMax={name:160,category:48,brand:120,model:160,merchant:200,notes:8000,serial:180};
const dates=new Set(["purchased_on","return_until","warranty_until"]);
const currencies=new Set(currencyCodes);
const extMime={jpg:"image/jpeg",jpeg:"image/jpeg",png:"image/png",webp:"image/webp",pdf:"application/pdf"};
const MAX_FILE=12*1024*1024, MAX_USER_BYTES=128*1024*1024, MAX_DOCS=12, MAX_ITEMS=1000, MAX_EVENTS=500, MAX_ACCOUNT_EVENTS=5000;
const id=()=>crypto.randomUUID().replaceAll("-","");
const now=()=>new Date().toISOString();
const bumpStamp="strftime('%Y-%m-%dT%H:%M:%fZ',MAX(julianday(?),julianday(updated_at)+1.0/86400000.0))";
const objectKey=x=>"receipts/"+x+".bin";
const json=(body,status=200)=>Response.json(body,{status,headers:{"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"}});
const fail=(status,key,options)=>{throw problem(status,key,options)};
const itemMissing=()=>fail(404,"ITEM_NOT_FOUND_RECORD");
const attachmentMissing=()=>fail(404,"ATTACHMENT_NOT_FOUND_RECORD");
const eventMissing=()=>fail(404,"EVENT_NOT_FOUND_RECORD");
const validID=x=>/^[a-f0-9]{32}$/.test(x);
const changed=r=>Number(r?.meta?.changes||0);
const sql=(env,q,...p)=>env.DB.prepare(q).bind(...p);
const placeholders=a=>a.map(()=>"?").join(",");
const rows=async s=>(await s.all()).results;
const jsonBody=async req=>{
  const t=(req.headers.get("content-type")||"").split(";")[0].trim().toLowerCase();
  if(t!=="application/json") fail(415,"JSON_REQUIRED");
  let value;try{value=await req.json()}catch{fail(400,"REQUEST_INVALID")}
  if(!value||typeof value!=="object"||Array.isArray(value))fail(422,"REQUEST_INVALID");
  return value;
};
function clean(value,field,max,required=false,multiline=false,mode="new",previous){
  if(typeof value==="string"&&value===previous)return value;
  if(mode==="exact"){
    required=required||field==="kind";
    if(typeof value!=="string")fail(422,"TEXT_TYPE_INVALID",{field});
    if(required&&!value)fail(422,"TEXT_REQUIRED",{field});
    if(!historicalText(value,max,multiline,required))fail(422,"TEXT_TOO_LONG_OR_INVALID",{field});
    return value;
  }
  if(value==null)value="";
  if(typeof value!=="string")fail(422,"TEXT_TYPE_INVALID",{field});
  value=mode==="legacy"?value.replace(/\r\n?/g,"\n").normalize("NFC").trim():canonicalText(value);
  if(required&&!value)fail(422,"TEXT_REQUIRED",{field});
  if([...value].length>max||(mode==="legacy"?/[\x00-\x08\x0b-\x1f\x7f]/.test(value):/[\p{Cc}\p{Cs}]/u.test(value.replace(/[\t\n]/g,""))))fail(422,"TEXT_TOO_LONG_OR_INVALID",{field});
  if(!multiline&&(mode==="legacy"?/[\n\t]/.test(value):/[\t\n\u2028\u2029]/u.test(value)))fail(422,"TEXT_ONE_LINE_EDGE",{field});
  return value;
}
function restoreExact(req,key){
 const mode=req.headers.get("X-Foliorill-Archive-Values");if(mode===null)return false;
 if(mode!=="exact")fail(422,"RESTORE_ARCHIVE_MODE_INVALID");
 if(key===null)fail(422,"RESTORE_IDENTITY_KEY_REQUIRED");
 return true;
}
function attemptParse(parse){try{return {value:parse(),error:null};}catch(error){if(!(error instanceof Response))throw error;return {value:null,error};}}
function calendarDate(v){
  if(v==null||v==="")return null;
  if(typeof v!=="string"||!/^\d{4}-\d\d-\d\d$/.test(v))fail(422,"DATE_FORMAT_INVALID");
  const [y,m,d]=v.split("-").map(Number), dt=new Date(Date.UTC(y,m-1,d));
  if(dt.getUTCFullYear()!==y||dt.getUTCMonth()!==m-1||dt.getUTCDate()!==d)fail(422,"DATE_INVALID_SHORT");
  if(y<1900||y>9998)fail(422,"DATE_OUT_OF_RANGE_EDGE");
  return v;
}
function archiveDate(v){
  if(v==null||v==="")return null;
  if(typeof v!=="string"||!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/.test(v))fail(422,"ARCHIVE_TIMESTAMP_INVALID");
  const d=new Date(v);
  if(!Number.isFinite(d.getTime())||d.getUTCFullYear()<1900||d.getUTCFullYear()>9998||d.toISOString()!==v)fail(422,"ARCHIVE_TIMESTAMP_INVALID");
  return v;
}
function itemInput(obj,mode="new",previous={}){
  const out={};
  for(const [k,v] of Object.entries(obj)){
    if(!itemKeys.includes(k))fail(422,"ITEM_FIELDS_INVALID");
    if(Object.hasOwn(txtMax,k))out[k]=clean(v,k,txtMax[k],k==="name",k==="notes",mode,previous[k]);
    else if(dates.has(k))out[k]=calendarDate(v);
    else if(k==="archived_at")out[k]=archiveDate(v);
    else if(k==="currency"){
      const c=typeof v==="string"?(v.trim().toUpperCase()||"CNY"):(v==null?"CNY":"");
      if(!currencies.has(c))fail(422,"CURRENCY_INVALID");out[k]=c;
    }else if(k==="price"){
      if(v==null||v===""){out[k]=null;continue;}
      if((typeof v!=="number"&&typeof v!=="string")||!/^\d{1,12}(\.\d{1,4})?$/.test(String(v).trim()))
        fail(422,"PRICE_RANGE_INVALID");
      out[k]=String(v).trim().replace(/^0+(?=\d)/,"");
    }
  }
  return out;
}
function checkDates(v){if(v.purchased_on&&[v.return_until,v.warranty_until].some(x=>x&&x<v.purchased_on))fail(422,"DATE_ORDER_INVALID");}
async function own(env,uid,iid){
  if(!validID(iid))itemMissing();
  const r=await sql(env,`SELECT ${attrs.join(",")} FROM items WHERE owner_id=? AND id=?`,uid,iid).first();
  if(!r)itemMissing();return r;
}
export const EVENT_ATTACHMENT_LINKS_SQL=`SELECT r.event_id,r.attachment_id FROM items i
    CROSS JOIN item_event_attachments r ON r.item_id=i.id WHERE i.owner_id=? AND i.id=? ORDER BY r.event_id,r.attachment_id`;
export async function itemDetail(env,uid,iid,originals=null,relationships=false,actions=false){
  if(!validID(iid))itemMissing();
  const statements=[
    sql(env,`SELECT ${attrs.join(",")} FROM items WHERE owner_id=? AND id=?`,uid,iid),
    sql(env,"SELECT id,kind,title,date,notes FROM item_events WHERE item_id IN (SELECT id FROM items WHERE owner_id=? AND id=?) ORDER BY date DESC,created_at DESC,id",uid,iid),
    sql(env,"SELECT id,name,mime,size"+(originals?",content_sha256":"")+" FROM item_attachments WHERE state='ready' AND item_id IN (SELECT id FROM items WHERE owner_id=? AND id=?) ORDER BY created_at,id",uid,iid)
  ];
  if(relationships)statements.push(sql(env,EVENT_ATTACHMENT_LINKS_SQL,uid,iid));
  if(actions)statements.push(sql(env,ACTION_DETAIL_SQL,iid,uid));
  const results=await env.DB.batch(statements),[item,events,files,links]=results;
  const base=item.results[0];if(!base)itemMissing();
  if(relationships){const byEvent=new Map(events.results.map(e=>[e.id,[]]));for(const r of links.results)byEvent.get(r.event_id).push(r.attachment_id);
    for(const e of events.results)e.attachment_ids=byEvent.get(e.id);}
  const attachments=originals?files.results.map(({content_sha256,...file})=>{
    originals.set(file.id,{...file,content_sha256});return file;
  }):files.results;
  return {...base,events:events.results,attachments,...(actions?{actions:results[relationships?4:3].results}:{})};
}
// Recovery clients can explicitly request a small receipt rather than the
// entire, increasingly large history. Retain the normal response by default.
async function creationResult(env,uid,iid,compact,replayed,relationships=false,actions=false){
  if(compact){
    const row=await sql(env,"SELECT id,updated_at FROM items WHERE owner_id=? AND id=?",uid,iid).first();
    if(!row)itemMissing();
    return json({accepted:true,item_id:row.id,updated_at:row.updated_at,replayed:replayed===true},201);
  }
  return json({item:await itemDetail(env,uid,iid,null,relationships,actions),...(replayed===undefined?{}:{replayed})},201);
}
function identityMode(req,key,expected){
  if(req.headers.get("X-Foliorill-Response")!=="identity")return false;
  if(key===null)fail(422,"RESTORE_IDENTITY_KEY_REQUIRED");
  if(expected===null)fail(428,"RESTORE_REVISION_REQUIRED");
  return true;
}
function identityResult(iid,eid,revision,replayed){
  if(typeof eid!=="string"||!validID(eid)||typeof revision!=="string"||!revision)fail(409,"RESTORE_IDENTITY_UNAVAILABLE");
  return json({accepted:true,item_id:iid,entry_id:eid,updated_at:revision,replayed},201);
}
function idSetInput(value,max,key){
  if(!Array.isArray(value)||value.length>max||value.some(v=>typeof v!=="string"||!validID(v))||new Set(value).size!==value.length)fail(422,key);
  return [...value].sort();
}
const unavailable="ORIGINAL_INTEGRITY_FAILED";
const checksumHex=b=>Array.from(new Uint8Array(b),x=>x.toString(16).padStart(2,"0")).join("");
class OriginalUnavailable extends Error {}
function inspectOriginal(object,meta){
  if(!object)throw new OriginalUnavailable("ORIGINAL_MISSING");
  if(object.size!==meta.size||meta.size>MAX_FILE||meta.size<=0)throw new OriginalUnavailable(unavailable);
  const checksum=object.checksums?.sha256;
  if(meta.content_sha256&&checksum&&checksumHex(checksum)!==meta.content_sha256)throw new OriginalUnavailable(unavailable);
  return !meta.content_sha256||!!checksum;
}
export async function checkOriginalHead(env,meta){
  try{inspectOriginal(await env.BUCKET.head(objectKey(meta.id)),meta);}
  catch(error){if(error instanceof OriginalUnavailable)fail(410,error.message);throw error;}
}
export async function readOriginal(env,meta){
  const object=await env.BUCKET.get(objectKey(meta.id));
  let trusted;
  try{trusted=inspectOriginal(object,meta);}
  catch(error){await object?.body?.cancel().catch(()=>{});throw error;}
  if(!object.body)throw new OriginalUnavailable("ORIGINAL_MISSING");
  if(trusted)return object.body;
  // Old R2 objects can have a trusted upload receipt but no native checksum.
  // Verify one bounded original at a time, without buffering a complete dossier.
  const bytes=new Uint8Array(meta.size),reader=object.body.getReader();let n=0;
  try{
    for(;;){const {done,value}=await reader.read();if(done)break;
      if(value.byteLength>bytes.length-n)throw new OriginalUnavailable(unavailable);
      bytes.set(value,n);n+=value.byteLength;}
  }finally{await reader.cancel().catch(()=>{});reader.releaseLock();}
  if(n!==meta.size||checksumHex(await crypto.subtle.digest("SHA-256",bytes))!==meta.content_sha256)throw new OriginalUnavailable(unavailable);
  return new Blob([bytes]).stream();
}
async function attachmentMeta(env,uid,iid,aid){
  if(!validID(iid)||!validID(aid))attachmentMissing();
  const meta=await sql(env,"SELECT a.id,a.name,a.mime,a.size,a.content_sha256 FROM item_attachments a JOIN items i ON i.id=a.item_id WHERE a.state='ready' AND i.owner_id=? AND a.item_id=? AND a.id=?",uid,iid,aid).first();
  if(!meta)attachmentMissing();
  return meta;
}
export async function getAttachment(env,uid,iid,aid){
  const meta=await attachmentMeta(env,uid,iid,aid);
  try{return {body:await readOriginal(env,meta),meta};}
  catch(error){if(error instanceof OriginalUnavailable)fail(410,error.message);throw error;}
}
/**
 * Capture an owner's document IDs inside the same D1 batch as a cascading deletion.
 * This makes the selected account's cleanup independent of an older site's queue.
 */
export function ownedAttachmentIDsStatement(env,uid,iid=null){
  const q="SELECT a.id FROM item_attachments a JOIN items i ON i.id=a.item_id WHERE i.owner_id=?";
  return iid===null?sql(env,q,uid):sql(env,q+" AND i.id=?",uid,iid);
}
/** Remove pending private objects, retrying interrupted storage operations durably. */
export async function drainDeletedAttachments(env,{preferred=[],globalBatches=1}={}){
  const cutoff=new Date(Date.now()-24*3600000).toISOString(),batchSize=1000;
  await sql(env,"DELETE FROM item_receipt_uploads WHERE expires_at<=unixepoch()").run();
  await sql(env,"DELETE FROM item_attachments WHERE id IN (SELECT id FROM item_attachments WHERE state='staging' AND created_at<? LIMIT 1000)",cutoff).run();
  async function remove(ids){
    if(!ids.length)return;
    await env.BUCKET.delete(ids.map(objectKey));
    // One JSON parameter keeps the statement below D1's 100 binding limit.
    await sql(env,"DELETE FROM item_discard_queue WHERE id IN (SELECT value FROM json_each(?))",JSON.stringify(ids)).run();
  }
  // These IDs came from rows captured in the same committed deletion transaction.
  const specific=[...new Set(preferred.filter(validID))];
  for(let n=0;n<specific.length;n+=batchSize)await remove(specific.slice(n,n+batchSize));
  for(let n=0;n<globalBatches;n++){
    const pending=await rows(sql(env,"SELECT id FROM item_discard_queue ORDER BY rowid LIMIT 1000"));
    if(!pending.length)break;
    await remove(pending.map(x=>x.id));
    if(pending.length<batchSize)break;
  }
  return Number((await sql(env,"SELECT count(*) AS n FROM item_discard_queue").first()).n);
}
async function drain(env,preferred=[]){try{await drainDeletedAttachments(env,{preferred})}catch{/* Unreachable objects remain durably queued for retry. */}}
function legacyFileName(original){
  const raw=String(original||"").replaceAll("\\","/").split("/").pop().normalize("NFC");
  const name=raw.replace(/\p{C}/gu,"").replace(/[<>:"|?*]/g,"_").replace(/^[ .]+|[ .]+$/g,""),match=/^(.*)\.([^.]+)$/.exec(name);
  if(!match||!match[1].trim()||!Object.hasOwn(extMime,match[2].toLowerCase()))fail(415,"ATTACHMENT_FORMAT_INVALID");
  let base=match[1],suffix=match[2].toLowerCase();
  if(/^(con|prn|aux|nul|com[1-9]|lpt[1-9])$/i.test(base))base="_"+base;
  const enc=new TextEncoder(),max=200-enc.encode("."+suffix).length;
  let used=0,short="";
  for(const ch of base){const len=enc.encode(ch).length;if(used+len>max)break;short+=ch;used+=len;}
  return {name:short+"."+suffix,mime:extMime[suffix]};
}
function fileName(original,exact=false){
 if(exact){
   if(original===null)fail(422,"RESTORE_ARCHIVE_NAME_REQUIRED");
   if(!/^[A-Za-z0-9_-]{2,267}$/.test(original)||original.length%4===1)fail(422,"RESTORE_ARCHIVE_NAME_INVALID");
   let bytes,name;
   try{
     const decoded=atob(original.replaceAll("-","+").replaceAll("_","/")+"=".repeat((4-original.length%4)%4));
     bytes=Uint8Array.from(decoded,ch=>ch.charCodeAt(0));name=new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(bytes);
     const encoded=btoa(decoded).replaceAll("+","-").replaceAll("/","_").replace(/=+$/,"");
     if(encoded!==original||!historicalFilename(name))fail(422,"RESTORE_ARCHIVE_NAME_INVALID");
   }catch(e){if(e instanceof Response)throw e;fail(422,"RESTORE_ARCHIVE_NAME_INVALID");}
   return {name,mime:extMime[name.slice(name.lastIndexOf(".")+1)]};
 }
 const raw=String(original||"").replaceAll("\\","/").split("/").pop();
 const name=normalizeFilename([...raw].filter(filenameCharacterAllowed).join("")).replace(/[<>:"|?*]/g,"_").replace(/^[ .]+|[ .]+$/g,""),dot=name.lastIndexOf(".");
 const suffix=name.slice(dot+1).toLowerCase(),base=name.slice(0,dot);
 if(dot<=0||!base.replace(/^[ .]+|[ .]+$/g,"")||!Object.hasOwn(extMime,suffix))fail(415,"ATTACHMENT_FORMAT_INVALID");
 const enc=new TextEncoder(),max=200-enc.encode("."+suffix).length;
 let used=0,short="";
 for(const ch of base){const len=enc.encode(ch).length;if(used+len>max)break;short+=ch;used+=len;}
 if(/^(con|prn|aux|nul|com[1-9]|lpt[1-9])$/i.test(short))short="_"+short;
 return {name:short+"."+suffix,mime:extMime[suffix]};
}
async function attachmentUpload(req,env,uid,iid,relationships=false,actions=false){
  await own(env,uid,iid); await drain(env);
  if(!/^multipart\/form-data(?:;|$)/i.test(req.headers.get("content-type")||""))fail(415,"ATTACHMENT_REQUIRED");
  const cl=Number(req.headers.get("Content-Length")||0);if(cl>MAX_FILE+1048576)fail(413,"ATTACHMENT_SIZE_LIMIT");
  const key=req.headers.get("Idempotency-Key"),expected=req.headers.get("If-Match");
  if(key!==null&&!validID(key))fail(422,"UPLOAD_KEY_INVALID");
  const exact=restoreExact(req,key),identity=identityMode(req,key,expected),compact=key!==null&&req.headers.get("X-Foliorill-Response")==="receipt";
  const archiveName=req.headers.get("X-Foliorill-Archive-Name");
  if(archiveName!==null&&!exact)fail(422,"RESTORE_ARCHIVE_MODE_INVALID");
  let form;try{form=await req.formData()}catch{fail(400,"UPLOAD_READ_FAILED")}
  const file=form.get("file");
  if(!file||typeof file.arrayBuffer!=="function"||form.getAll("file").length!==1)fail(422,"ATTACHMENT_SINGLE_REQUIRED");
  if(file.size>MAX_FILE)fail(413,"ATTACHMENT_SIZE_LIMIT");
  if(!file.size)fail(422,"EMPTY_ATTACHMENT");
  // Native multipart encoders need not preserve a Unicode filename's original
  // code points. Exact recovery must carry the independently encoded name.
  const currentFile=attemptParse(()=>fileName(exact?archiveName:file.name,exact)),legacyFile=key&&!exact?attemptParse(()=>legacyFileName(file.name)):{value:null};
  if(!currentFile.value&&!legacyFile.value)throw currentFile.error;
  const {name,mime}=currentFile.value||legacyFile.value,bytes=await file.arrayBuffer();
  const span=originalEnvelope(new Uint8Array(bytes),mime),admitted=Boolean(currentFile.value)&&span!==null&&(exact||span===bytes.byteLength);
  const checksum=await crypto.subtle.digest("SHA-256",bytes);
  const digest=checksumHex(checksum);
  const intentToken=async candidate=>identity&&candidate?digestString(JSON.stringify([expected,candidate.name,candidate.mime,file.size,digest])):null;
  const token=await intentToken({name,mime}),legacyToken=await intentToken(legacyFile.value);
  const matches=(saved,candidate,t)=>candidate&&saved.name===candidate.name&&saved.mime===candidate.mime&&saved.size===file.size&&saved.upload_digest===digest&&saved.identity_token===t;
  const matchesCurrent=saved=>matches(saved,{name,mime},token),matchesLegacy=saved=>matches(saved,legacyFile.value,legacyToken);
  const receiptQuery=()=>sql(env,`SELECT u.attachment_id AS id,a.name,a.mime,a.size,a.state,u.upload_digest,
    u.identity_token,u.identity_abandoned,u.identity_committed_revision,u.expires_at
    FROM item_receipt_uploads u JOIN items i ON i.id=u.item_id
    LEFT JOIN item_attachments a ON a.id=u.attachment_id AND a.item_id=u.item_id
    WHERE u.item_id=? AND u.upload_key=? AND i.owner_id=?`,iid,key,uid);
  const readyResult=saved=>identity?identityResult(iid,saved.id,saved.identity_committed_revision,true):creationResult(env,uid,iid,compact,true,relationships,actions);
  if(!admitted){
    // Never reserve or write an invalid new original. An exact committed legacy
    // receipt remains verifiable even if current admission is stricter.
    const saved=key===null?null:await receiptQuery().first();
    if(saved&&(saved.expires_at===null||Number(saved.expires_at)>Math.floor(Date.now()/1000))){
      if(saved.identity_abandoned===1){if(saved.identity_token!==token)fail(409,"UPLOAD_INTENT_CONFLICT");}
      else{
        if(saved.id===null)fail(410,"ATTACHMENT_REMOVED");
        if(saved.state==="ready"&&(matchesCurrent(saved)||matchesLegacy(saved)))return readyResult(saved);
        if(!matchesCurrent(saved))fail(409,"UPLOAD_INTENT_CONFLICT");
      }
    }
    if(currentFile.error)throw currentFile.error;
    fail(415,"ATTACHMENT_CONTENT_INVALID");
  }
  let aid=id();
  const reserve=sql(env,`INSERT INTO item_attachments(id,item_id,name,mime,size,created_at,state,content_sha256)
    SELECT ?,i.id,?,?,?,?,'staging',? FROM items i WHERE i.id=? AND i.owner_id=?
    AND (? IS NULL OR '"'||i.updated_at||'"'=?)
    AND NOT EXISTS(SELECT 1 FROM item_receipt_uploads u WHERE u.item_id=i.id AND u.upload_key=?
                   AND (u.expires_at IS NULL OR u.expires_at>unixepoch())
                   AND NOT(u.identity_abandoned=1 AND u.identity_token IS NOT NULL AND u.identity_token IS ?))
    AND (SELECT count(*) FROM item_attachments WHERE item_id=i.id)<?
    AND (SELECT COALESCE(SUM(a.size),0) FROM item_attachments a JOIN items j ON j.id=a.item_id WHERE j.owner_id=?) + ? <= ?`,
    aid,name,mime,file.size,now(),digest,iid,uid,token,expected,key,token,MAX_DOCS,uid,file.size,MAX_USER_BYTES);
  const reserved=key===null?await reserve.run():(await env.DB.batch([
    reserve,
    sql(env,`INSERT INTO item_receipt_uploads(item_id,upload_key,attachment_id,upload_digest,identity_token,identity_abandoned)
      SELECT item_id,?,id,?,?,0 FROM item_attachments WHERE id=?
      ON CONFLICT(item_id,upload_key) DO UPDATE SET attachment_id=excluded.attachment_id,
        upload_digest=excluded.upload_digest,expires_at=NULL,identity_token=excluded.identity_token,
        identity_abandoned=0,identity_committed_revision=NULL WHERE expires_at<=unixepoch()
        OR (identity_abandoned=1 AND identity_token IS NOT NULL AND identity_token IS excluded.identity_token)`,key,digest,token,aid)
  ]))[0];
  if(!changed(reserved)){
    const base=await own(env,uid,iid);
    const saved=key===null?null:await receiptQuery().first();
    if(!saved){if(identity&&expected!=='"'+base.updated_at+'"')fail(412,"RESTORE_REVISION_CONFLICT");fail(409,"ATTACHMENT_CAPACITY");}
    if(saved.identity_abandoned===1){
      if(saved.identity_token!==token)fail(409,"UPLOAD_INTENT_CONFLICT");
      if(identity&&expected!=='"'+base.updated_at+'"')fail(412,"RESTORE_REVISION_CONFLICT");
      fail(409,"ATTACHMENT_CAPACITY");
    }
    if(saved.id===null)fail(410,"ATTACHMENT_REMOVED");
    if(saved.state==="ready"&&(matchesCurrent(saved)||matchesLegacy(saved)))return readyResult(saved);
    if(!matchesCurrent(saved))fail(409,"UPLOAD_INTENT_CONFLICT");
    // A same-key retry may complete the original staging reservation only.
    aid=saved.id;
  }
  try{
    await env.BUCKET.put(objectKey(aid),bytes,{sha256:checksum,httpMetadata:{contentType:mime}});
  }catch{
    if(key===null){await sql(env,"DELETE FROM item_attachments WHERE id=? AND state='staging'",aid).run();await drain(env);}
    fail(503,"ATTACHMENT_SAVE_UNAVAILABLE");
  }
  const ops=[
    sql(env,`UPDATE item_attachments SET state='ready' WHERE id=? AND state='staging' AND item_id=?
      AND EXISTS(SELECT 1 FROM items WHERE id=? AND owner_id=? AND (? IS NULL OR '"'||updated_at||'"'=?))
      AND (? IS NULL OR EXISTS(SELECT 1 FROM item_receipt_uploads WHERE item_id=? AND upload_key=? AND attachment_id=? AND identity_token IS ?))`,
      aid,iid,iid,uid,token,expected,key,iid,key,aid,token),
    sql(env,"UPDATE items SET updated_at="+bumpStamp+" WHERE changes()=1 AND id=? AND owner_id=? AND EXISTS(SELECT 1 FROM item_attachments WHERE id=? AND state='ready')",now(),iid,uid,aid)
  ];
  if(identity){
    ops.push(sql(env,`UPDATE item_receipt_uploads SET identity_committed_revision=(SELECT updated_at FROM items WHERE id=? AND owner_id=?)
      WHERE changes()=1 AND item_id=? AND upload_key=? AND attachment_id=? AND identity_token IS ?`,iid,uid,iid,key,aid,token),
      sql(env,`DELETE FROM item_attachments WHERE id=? AND item_id=? AND state='staging'
        AND EXISTS(SELECT 1 FROM items WHERE id=? AND owner_id=? AND '"'||updated_at||'"'<>?)
        AND EXISTS(SELECT 1 FROM item_receipt_uploads WHERE item_id=? AND upload_key=? AND attachment_id=? AND identity_token IS ?)`,aid,iid,iid,uid,expected,iid,key,aid,token));
  }
  // A late R2 put for a discarded reservation must itself be queued, never a live original.
  ops.push(sql(env,"INSERT OR IGNORE INTO item_discard_queue(id) SELECT ? WHERE NOT EXISTS(SELECT 1 FROM item_attachments WHERE id=?)",aid,aid),receiptQuery());
  const settled=await env.DB.batch(ops),saved=settled.at(-1).results[0];
  if(!changed(settled[0])){
    if(key!==null&&saved?.state==="ready"&&saved.identity_token===token&&saved.upload_digest===digest&&saved.name===name&&saved.mime===mime&&saved.size===file.size){
      // Cleanup can replace an abandoned staging reservation with a new ID for the
      // same intent. The first commit is authoritative; discard only the old orphan.
      if(saved.id!==aid)await drain(env);
      return readyResult(saved);
    }
    await drain(env);const base=await own(env,uid,iid);
    if(saved&&!saved.identity_abandoned&&saved.id===null)fail(410,"ATTACHMENT_REMOVED");
    if(identity&&expected!=='"'+base.updated_at+'"')fail(412,"RESTORE_REVISION_CONFLICT");
    fail(503,"ATTACHMENT_SAVE_UNAVAILABLE");
  }
  return identity?identityResult(iid,aid,saved?.identity_committed_revision,false):creationResult(env,uid,iid,compact,undefined,relationships,actions);
}

// Private metadata lookup: the query never enters the URL; the owner-first
// query returns no serials, full notes, original contents or staging files.
// The numbered same-name group uses item detail order and only reads siblings
// of the bounded result page, not all of the owner's attachments a second time.
const MATERIAL_PAGE=30,MATERIAL_MAX_OFFSET=MAX_ITEMS*MAX_DOCS+MAX_ACCOUNT_EVENTS;
function materialTerms(query){
  if(typeof query!=="string"||[...query].length>180||/[\x00-\x08\x0b-\x1f\x7f]/.test(query)||/[\t\n\r]/.test(query))fail(422,"MATERIAL_SEARCH_INVALID");
  const trimmed=query.normalize("NFC").trim(),terms=trimmed?trimmed.split(/\s+/u):[];
  if(!terms.length||terms.length>6)fail(422,"MATERIAL_SEARCH_INVALID");
  return JSON.stringify([...new Set(terms)].map(term=>{
    const folded=term.normalize("NFKC"),wide=folded.replace(/[!-~]/g,c=>String.fromCharCode(c.charCodeAt(0)+0xfee0));
    return [...new Set([term,folded,wide].flatMap(v=>[v,v.toLowerCase(),v.toUpperCase()]).map(v=>v.replace(/[A-Z]/g,c=>c.toLowerCase())))];
  }));
}
export const MATERIAL_LOOKUP_SQL=`WITH terms AS (SELECT value AS spellings FROM json_each(?)),
    matches AS (
      SELECT 'attachment' AS type,a.id,a.name AS label,NULL AS date,NULL AS kind,
        a.mime,a.size,a.created_at,NULL AS sort_date,1 AS title_hit,0 AS kind_hit,0 AS notes_hit,
        i.id AS item_id,i.name AS item_name,i.brand,i.model,i.merchant,i.purchased_on,i.archived_at,i.updated_at
      FROM items i CROSS JOIN item_attachments a INDEXED BY item_attachments_by_item ON a.item_id=i.id
      WHERE i.owner_id=? AND a.state='ready' AND ? IN ('all','attachment')
        AND (?='all' OR (i.archived_at IS NULL AND ?='active') OR (i.archived_at IS NOT NULL AND ?='archived'))
        AND NOT EXISTS(SELECT 1 FROM terms t WHERE NOT EXISTS(
          SELECT 1 FROM json_each(t.spellings) v WHERE instr(lower(a.name),lower(v.value))>0))
      UNION ALL
      SELECT 'event',e.id,e.title,e.date,e.kind,NULL,NULL,e.created_at,e.date,
        EXISTS(SELECT 1 FROM terms t,json_each(t.spellings) v WHERE instr(lower(e.title),lower(v.value))>0),
        EXISTS(SELECT 1 FROM terms t,json_each(t.spellings) v WHERE instr(lower(e.kind),lower(v.value))>0),
        EXISTS(SELECT 1 FROM terms t,json_each(t.spellings) v WHERE instr(lower(e.notes),lower(v.value))>0),
        i.id,i.name,i.brand,i.model,i.merchant,i.purchased_on,i.archived_at,i.updated_at
      FROM items i CROSS JOIN item_events e INDEXED BY item_events_by_item ON e.item_id=i.id
      WHERE i.owner_id=? AND ? IN ('all','event')
        AND (?='all' OR (i.archived_at IS NULL AND ?='active') OR (i.archived_at IS NOT NULL AND ?='archived'))
        AND NOT EXISTS(SELECT 1 FROM terms t WHERE NOT EXISTS(
          SELECT 1 FROM json_each(t.spellings) v WHERE instr(lower(e.title),lower(v.value))>0
           OR instr(lower(e.kind),lower(v.value))>0 OR instr(lower(e.notes),lower(v.value))>0))
    ), page AS MATERIALIZED (
      SELECT * FROM matches ORDER BY title_hit DESC,coalesce(sort_date,substr(created_at,1,10)) DESC,
        created_at DESC,id,type LIMIT ? OFFSET ?
    )
    SELECT page.*,
      CASE WHEN page.type='attachment' THEN (
        SELECT CASE WHEN count(*)>1 THEN json_object(
          'number',sum(CASE WHEN d.created_at<page.created_at OR
            (d.created_at=page.created_at AND d.id<=page.id) THEN 1 ELSE 0 END),
          'total',count(*)) END
        FROM item_attachments d INDEXED BY item_attachments_by_item
        WHERE d.item_id=page.item_id AND d.state='ready' AND d.name=page.label COLLATE BINARY
      ) END AS duplicate
    FROM page ORDER BY title_hit DESC,coalesce(sort_date,substr(created_at,1,10)) DESC,
      created_at DESC,id,type`;
async function materialLookup(req,env,uid){
  const body=await jsonBody(req);
  if(Object.keys(body).some(k=>!["query","type","scope","offset"].includes(k)))fail(422,"SEARCH_FIELDS_INVALID");
  const type=Object.hasOwn(body,"type")?body.type:"all",scope=Object.hasOwn(body,"scope")?body.scope:"all",offset=Object.hasOwn(body,"offset")?body.offset:0;
  if(!["all","attachment","event"].includes(type)||!["all","active","archived"].includes(scope)||!Number.isInteger(offset)||offset<0||offset>MATERIAL_MAX_OFFSET)
    fail(422,"MATERIAL_SEARCH_INVALID");
  const terms=materialTerms(body.query);
  const found=await rows(sql(env,MATERIAL_LOOKUP_SQL,
      terms,uid,type,scope,scope,scope,uid,type,scope,scope,scope,MATERIAL_PAGE+1,offset));
  return json({matches:found.slice(0,MATERIAL_PAGE).map(r=>({
    type:r.type,id:r.id,label:r.label,date:r.date,kind:r.kind,mime:r.mime,size:r.size,created_at:r.created_at,
    item:{id:r.item_id,name:r.item_name,brand:r.brand,model:r.model,merchant:r.merchant,purchased_on:r.purchased_on,archived_at:r.archived_at,updated_at:r.updated_at},
    matched_fields:r.type==="attachment"?["name"]:["title","kind","notes"].filter(k=>r[k+"_hit"]),
    duplicate:r.duplicate===null?null:JSON.parse(r.duplicate)
  })),next_offset:found.length>MATERIAL_PAGE?offset+MATERIAL_PAGE:null});
}

export async function itemsRoute(req,env,path,user){
  const action=await actionsRoute(req,env,path,user,{own,itemDetail,clean,calendarDate,jsonBody,idSetInput,identityResult,bumpStamp,MAX_DOCS,MAX_EVENTS,MAX_ACCOUNT_EVENTS});
  if(action)return action;
  const m=/^\/api\/items(?:\/([^/]+)(?:\/(events|attachments|archive)(?:\/([^/]+))?)?)?\/?$/.exec(path);
  if(!m)return null; if(!user?.id)fail(401,"SIGN_IN_REQUIRED_SHORT");
  const uid=user.id,iid=m[1],bucket=m[2],child=m[3],method=req.method.toUpperCase(),include=new URL(req.url).searchParams.get("include"),
    relationships=["relationships","relationships,actions","actions,relationships"].includes(include),actions=["actions","relationships,actions","actions,relationships"].includes(include);
  if(iid==="lookup-serial"&&!bucket&&method==="POST"){
    const body=await jsonBody(req);
    if(Object.keys(body).some(key=>key!=="query"))fail(422,"SEARCH_FIELDS_INVALID");
    const serialKey=(v)=>v.normalize("NFKC").replace(/[ ‐‑‒–—-]/gu,"").toUpperCase();
    if(typeof body.query!=="string"||[...body.query].length>180)fail(422,"SERIAL_INVALID");
    const key=serialKey(clean(body.query,"serial",180,true,false,"legacy"));
    if(!key)fail(422,"SERIAL_SEARCH_REQUIRED");
    const suffix=[...key].length===4;
    const owned=await rows(sql(env,`SELECT id,name,brand,model,merchant,purchased_on,archived_at,serial
      FROM items WHERE owner_id=? AND serial<>'' ORDER BY updated_at DESC,id`,uid));
    return json({items:owned.flatMap(({serial,...summary})=>{
      const value=serialKey(serial);
      return value===key||(suffix&&value.endsWith(key))?[summary]:[];
    })});
  }
  if(iid==="lookup-materials"&&!bucket&&method==="POST")return materialLookup(req,env,uid);
  if(iid==="export.csv"&&!bucket&&method==="GET")return inventorySheet(env,uid,exportLanguage(req));
  if(iid==="import"&&!bucket&&method==="POST")return importBatch(req,env,uid);
  if(!iid){
    if(method==="GET"){
      const records=await rows(sql(env,`SELECT i.id,i.name,i.category,i.brand,i.model,i.purchased_on,i.return_until,
        i.warranty_until,i.merchant,i.currency,i.price,i.created_at,i.updated_at,i.archived_at,
        (SELECT count(*) FROM item_events e WHERE e.item_id=i.id) AS event_count,
        (SELECT count(*) FROM item_attachments a WHERE a.item_id=i.id AND a.state='ready') AS attachment_count${actions?ACTION_SUMMARY_SQL:""}
        FROM items i WHERE i.owner_id=? ORDER BY i.updated_at DESC,i.id`,uid));
      return json({items:records,capabilities:{archive_status:true,restore_empty:true,attachment_idempotency:true,creation_idempotency:true,event_idempotency:true,pass_idempotency:true,serial_lookup:true,material_lookup:true,compact_restore_receipts:true,event_attachment_links:true,restore_identity_receipts:true,item_actions:true,restore_action_identities:true,archive_value_preservation:true}});
    }
    if(method==="POST"){
      const raw=await jsonBody(req),key=req.headers.get("Idempotency-Key");
      const parse=mode=>{const data=itemInput(raw,mode);if(!data.name)fail(422,"ITEM_NAME_REQUIRED");checkDates(data);return data;};
      if(key!==null){
        if(!validID(key))fail(422,"ITEM_KEY_INVALID");
        const current=attemptParse(()=>parse("new")),prior=attemptParse(()=>parse("legacy"));
        const sorted=v=>v===null?null:[Object.fromEntries(Object.entries(v).sort(([a],[z])=>a<z?-1:a>z?1:0))];
        const saved=await saveRows(env,uid,sorted(current.value),"create:"+key,false,true,null,false,sorted(prior.value),current.error);
        let item;
        try{item=await itemDetail(env,uid,saved.ids[0],null,relationships,actions);}
        catch(err){if(err instanceof Response&&err.status===404)fail(410,"ITEM_REMOVED");throw err;}
        return json({item,replayed:saved.replayed},201);
      }
      const data=parse("new"),t=now(),newId=id(),v={...data,id:newId,owner_id:uid,created_at:t,updated_at:t},keys=Object.keys(v);
      const result=await sql(env,`INSERT INTO items(${keys.join(",")}) SELECT ${placeholders(keys)}
        WHERE (SELECT count(*) FROM items WHERE owner_id=?)<?`,...Object.values(v),uid,MAX_ITEMS).run();
      if(!changed(result))fail(409,"ITEM_CAPACITY_EDGE");
      return json({item:await itemDetail(env,uid,newId,null,relationships,actions)},201);
    }
  }else if(!bucket){
    if(method==="GET")return json({item:await itemDetail(env,uid,iid,null,relationships,actions)});
    if(method==="PATCH"){
      const base=await own(env,uid,iid),expected=req.headers.get("If-Match");
      if(expected!==null&&expected!=='"'+base.updated_at+'"')fail(412,"ITEM_REVISION_CONFLICT");
      const data=itemInput(await jsonBody(req),"new",base);if(Object.hasOwn(data,"archived_at"))fail(422,"ARCHIVE_OPERATION_REQUIRED");checkDates({...base,...data});
      if(Object.keys(data).length){
        data.updated_at=nextStamp(base.updated_at);
        const out=await sql(env,`UPDATE items SET ${Object.keys(data).map(k=>k+"=?").join(",")} WHERE id=? AND owner_id=? AND updated_at=?`,
          ...Object.values(data),iid,uid,base.updated_at).run();
        if(!changed(out))fail(expected!==null?412:409,"ITEM_REVISION_RACE");
      }
      return json({item:await itemDetail(env,uid,iid,null,relationships,actions)});
    }
    if(method==="DELETE"){
      const base=await own(env,uid,iid),expected=req.headers.get("If-Match");
      if(expected!==null&&expected!=='"'+base.updated_at+'"')fail(412,"ITEM_DELETE_REVISION_CONFLICT");
      const [documentIDs,result]=await env.DB.batch([ownedAttachmentIDsStatement(env,uid,iid),
        expected===null?sql(env,"DELETE FROM items WHERE id=? AND owner_id=?",iid,uid):
          sql(env,"DELETE FROM items WHERE id=? AND owner_id=? AND updated_at=?",iid,uid,base.updated_at),
        sql(env,`UPDATE item_import_batches SET digest='',result_json='{}' WHERE owner_id=?
          AND batch_id>='create:' AND batch_id<'create;' AND json_extract(result_json,'$.ids[0]')=?
          AND NOT EXISTS(SELECT 1 FROM items WHERE id=?)`,uid,iid,iid),
        sql(env,`UPDATE item_import_batches SET digest='',result_json='{}' WHERE owner_id=?
          AND batch_id>='event:' AND batch_id<'event;' AND json_extract(result_json,'$.item')=?
          AND NOT EXISTS(SELECT 1 FROM items WHERE id=?)`,uid,iid,iid),
        sql(env,`DELETE FROM item_import_batches WHERE owner_id=? AND batch_id>=? AND batch_id<?
          AND NOT EXISTS(SELECT 1 FROM items WHERE id=?)`,uid,"pass:"+iid+":","pass:"+iid+";",iid)]);
      if(!changed(result)){
        await own(env,uid,iid);
        fail(412,"ITEM_DELETE_REVISION_CONFLICT");
      }
      await drain(env,documentIDs.results.map(x=>x.id));return json({ok:true});
    }
  }else if(bucket==="archive"&&!child&&method==="POST"){
    const input=await jsonBody(req);
    if(Object.keys(input).some(k=>!["archived","expected_updated_at"].includes(k))||
      typeof input.archived!=="boolean"||typeof input.expected_updated_at!=="string"||
      !input.expected_updated_at||input.expected_updated_at.length>64)fail(422,"ARCHIVE_INPUT_INVALID");
    const base=await own(env,uid,iid);
    const expected=input.expected_updated_at;
    if(base.updated_at!==expected)fail(409,"ARCHIVE_REVISION_CONFLICT");
    if(input.archived!==(base.archived_at!==null)){
      const stamp=input.archived?now():null;
      const result=await sql(env,"UPDATE items SET archived_at=?,updated_at=? WHERE owner_id=? AND id=? AND updated_at=?",stamp,nextStamp(base.updated_at),uid,iid,expected).run();
      if(!changed(result))fail(409,"ARCHIVE_REVISION_CONFLICT");
    }
    const item=await itemDetail(env,uid,iid,null,relationships,actions);
    if(input.archived!==(item.archived_at!==null))fail(409,"ARCHIVE_REVISION_CONFLICT");
    return json({item});
  }else if(bucket==="events"){
    if(method==="POST"&&!child){
      await own(env,uid,iid);
      const data=await jsonBody(req);
      if(Object.keys(data).some(k=>!["date","kind","title","notes","attachment_ids"].includes(k)))fail(422,"EVENT_FIELDS_INVALID");
      const dt=calendarDate(data.date);if(!dt)fail(422,"EVENT_DATE_REQUIRED");
      const key=req.headers.get("Idempotency-Key"),expected=req.headers.get("If-Match"),linked=Object.hasOwn(data,"attachment_ids");
      if(key!==null&&!validID(key))fail(422,"EVENT_KEY_INVALID");
      const exact=restoreExact(req,key),identity=identityMode(req,key,expected),compact=key!==null&&req.headers.get("X-Foliorill-Response")==="receipt";
      if(linked&&expected===null)fail(428,"EVENT_REVISION_REQUIRED");
      const ids=linked?idSetInput(data.attachment_ids,MAX_DOCS,"EVENT_ATTACHMENTS_INVALID"):[],links=JSON.stringify(ids);
      const parse=mode=>({title:clean(data.title,"title",160,true,false,mode),kind:clean(Object.hasOwn(data,"kind")?data.kind:"记录","kind",40,false,false,mode)||"记录",
        notes:clean(Object.hasOwn(data,"notes")?data.notes:"","event_notes",4000,false,true,mode)});
      const current=attemptParse(()=>parse(exact?"exact":"new")),legacy=key&&!exact?attemptParse(()=>parse("legacy")):{value:null};
      const hashIntent=async value=>{
        if(value===null)return null;
        const intent=[iid,value.kind,value.title,dt,value.notes];if(linked)intent.push("attachment_ids",ids);if(identity)intent.push("identity",expected);
        return digestString(JSON.stringify(intent));
      };
      const attempt=key?id():null,receipt=key?"event:"+key:null,hash=key?await hashIntent(current.value):null,priorHash=key?await hashIntent(legacy.value):null;
      const cleanup=()=>sql(env,`DELETE FROM item_import_batches AS b WHERE owner_id=? AND batch_id>='event:' AND batch_id<'event;' AND created_at<?
        AND (json_extract(result_json,'$.identity') IS NOT 1 OR NOT EXISTS(SELECT 1 FROM item_events e WHERE e.id=json_extract(b.result_json,'$.event') AND e.item_id=json_extract(b.result_json,'$.item')))`,uid,new Date(Date.now()-2*86400000).toISOString());
      const priorQuery=()=>sql(env,`SELECT b.digest,b.attempt,b.result_json,EXISTS(SELECT 1 FROM item_events e WHERE e.id=json_extract(b.result_json,'$.event') AND e.item_id=?) AS alive
        FROM item_import_batches b WHERE owner_id=? AND batch_id=?`,iid,uid,receipt);
      const acknowledge=prior=>{
        if(!prior.digest)fail(410,"EVENT_REMOVED_INTENT");
        if(prior.digest!==hash&&prior.digest!==priorHash)fail(409,"EVENT_INTENT_CONFLICT");
        if(identity){if(!prior.alive)fail(410,"EVENT_REMOVED_INTENT");const saved=JSON.parse(prior.result_json);return identityResult(iid,saved.event,saved.committed_revision,prior.attempt!==attempt);}
        return creationResult(env,uid,iid,compact,prior.attempt!==attempt,relationships,actions);
      };
      if(current.error){
        if(receipt){const out=await env.DB.batch([cleanup(),priorQuery()]);const prior=out[1].results[0];if(prior)return acknowledge(prior);}
        throw current.error;
      }
      const {title,kind,notes}=current.value,eid=id(),t=now();
      const needsRevision=identity||linked;
      const admit=`FROM items i WHERE i.id=? AND i.owner_id=?
        AND (?=0 OR '"'||i.updated_at||'"'=?)
        AND (SELECT count(*) FROM item_attachments a WHERE a.item_id=i.id AND a.state='ready' AND a.id IN (SELECT value FROM json_each(?)))=?
        AND (SELECT count(*) FROM item_events WHERE item_id=i.id)<?
        AND (SELECT count(*) FROM item_events e JOIN items j ON e.item_id=j.id WHERE j.owner_id=?)<?`;
      const limits=[iid,uid,needsRevision?1:0,expected,links,ids.length,MAX_EVENTS,uid,MAX_ACCOUNT_EVENTS],whenReceipt=receipt?
        " AND EXISTS(SELECT 1 FROM item_import_batches WHERE owner_id=? AND batch_id=? AND attempt=?)":"";
      const ops=[];
      if(receipt){
        ops.push(cleanup());
        ops.push(sql(env,`INSERT OR IGNORE INTO item_import_batches(owner_id,batch_id,digest,result_json,attempt,created_at)
          SELECT ?,?,?,?,?,? ${admit}`,uid,receipt,hash,JSON.stringify({item:iid,event:eid,...(identity?{identity:true}:{})}),attempt,t,...limits));
      }
      const writeIndex=ops.length;
      ops.push(sql(env,`INSERT INTO item_events(id,item_id,kind,title,date,notes,created_at)
        SELECT ?,i.id,?,?,?,?,? ${admit}${whenReceipt}`,eid,kind,title,dt,notes,t,...limits,...(receipt?[uid,receipt,attempt]:[])));
      if(linked)ops.push(sql(env,`INSERT INTO item_event_attachments(item_id,event_id,attachment_id) SELECT ?,?,value FROM json_each(?)
        WHERE EXISTS(SELECT 1 FROM item_events WHERE id=? AND item_id=?)`,iid,eid,links,eid,iid));
      ops.push(sql(env,"UPDATE items SET updated_at="+bumpStamp+" WHERE id=? AND owner_id=? AND EXISTS(SELECT 1 FROM item_events WHERE id=? AND item_id=?)",t,iid,uid,eid,iid));
      if(identity)ops.push(sql(env,`UPDATE item_import_batches SET result_json=json_set(result_json,'$.committed_revision',(SELECT updated_at FROM items WHERE id=? AND owner_id=?))
        WHERE owner_id=? AND batch_id=? AND attempt=?`,iid,uid,uid,receipt,attempt));
      const priorIndex=ops.length;
      if(receipt)ops.push(priorQuery());
      ops.push(sql(env,`SELECT i.updated_at,(SELECT count(*) FROM item_attachments a WHERE a.item_id=i.id AND a.state='ready' AND a.id IN (SELECT value FROM json_each(?))) AS ready_count,
        (SELECT count(*) FROM item_events e JOIN items j ON e.item_id=j.id WHERE j.owner_id=?) AS total FROM items i WHERE i.id=? AND i.owner_id=?`,links,uid,iid,uid));
      const result=await env.DB.batch(ops),prior=receipt?result[priorIndex].results[0]:null;
      if(prior)return acknowledge(prior);
      if(!changed(result[writeIndex])){
        const current=result.at(-1).results[0];if(!current)itemMissing();
        if(needsRevision&&expected!=='"'+current.updated_at+'"')fail(412,identity?"RESTORE_REVISION_CONFLICT":"EVENT_REVISION_CONFLICT");
        if(Number(current.ready_count)!==ids.length)fail(422,"EVENT_ATTACHMENTS_INVALID");
        if(Number(current.total)>=MAX_ACCOUNT_EVENTS)fail(409,"ACCOUNT_EVENT_CAPACITY_EDGE");
        fail(409,"ITEM_EVENT_CAPACITY_EDGE");
      }
      return creationResult(env,uid,iid,compact,undefined,relationships,actions);
    }
    if(method==="PATCH"&&child){
      if(!validID(child))eventMissing();
      const base=await itemDetail(env,uid,iid,null,true), saved=base.events.find(e=>e.id===child);
      if(!saved)fail(404,"EVENT_REMOVED");
      const expected=req.headers.get("If-Match");
      if(expected===null)fail(428,"EVENT_REVISION_REQUIRED");
      if(expected!=='"'+base.updated_at+'"')fail(412,"EVENT_REVISION_CONFLICT");
      const input=await jsonBody(req), data={},linked=Object.hasOwn(input,"attachment_ids");
      const ids=linked?idSetInput(input.attachment_ids,MAX_DOCS,"EVENT_ATTACHMENTS_INVALID"):saved.attachment_ids,links=JSON.stringify(ids);
      for(const [key,value] of Object.entries(input)){
        switch(key){
          case "title": data.title=clean(value,"title",160,true,false,"new",saved.title); break;
          case "kind": data.kind=clean(value,"kind",40,false,false,"new",saved.kind)||"记录"; break;
          case "notes": data.notes=clean(value,"event_notes",4000,false,true,"new",saved.notes); break;
          case "date": data.date=calendarDate(value);if(!data.date)fail(422,"EVENT_DATE_REQUIRED");break;
          case "attachment_ids":break;
          default: fail(422,"EVENT_FIELDS_INVALID");
        }
      }
      const changedFields=Object.keys(data).filter(k=>data[k]!==saved[k]),linkChanged=linked&&links!==JSON.stringify(saved.attachment_ids);
      if(linked&&ids.some(aid=>!base.attachments.some(f=>f.id===aid)))fail(422,"EVENT_ATTACHMENTS_INVALID");
      if(changedFields.length||linkChanged){
        const gate=`EXISTS(SELECT 1 FROM items i WHERE i.id=? AND i.owner_id=? AND i.updated_at=?
          AND (SELECT count(*) FROM item_attachments a WHERE a.item_id=i.id AND a.state='ready' AND a.id IN (SELECT value FROM json_each(?)))=?)`,
          params=[iid,uid,base.updated_at,links,ids.length];
        const operations=[sql(env,"UPDATE item_events SET "+(changedFields.length?changedFields.map(k=>k+"=?").join(","):"id=id")+" WHERE id=? AND item_id=? AND "+gate,
          ...changedFields.map(k=>data[k]),child,iid,...params)];
        if(linkChanged){
          operations.push(sql(env,`DELETE FROM item_event_attachments WHERE item_id=? AND event_id=? AND attachment_id NOT IN(SELECT value FROM json_each(?))
            AND EXISTS(SELECT 1 FROM item_events WHERE id=? AND item_id=?) AND ${gate}`,iid,child,links,child,iid,...params),
            sql(env,`INSERT OR IGNORE INTO item_event_attachments(item_id,event_id,attachment_id) SELECT ?,?,value FROM json_each(?)
              WHERE EXISTS(SELECT 1 FROM item_events WHERE id=? AND item_id=?) AND ${gate}`,iid,child,links,child,iid,...params));
        }
        operations.push(sql(env,`UPDATE items SET updated_at=? WHERE id=? AND owner_id=? AND EXISTS(SELECT 1 FROM item_events WHERE id=? AND item_id=?) AND ${gate}`,
          nextStamp(base.updated_at),iid,uid,child,iid,...params),
          sql(env,`SELECT i.updated_at,EXISTS(SELECT 1 FROM item_events WHERE id=? AND item_id=i.id) AS alive,
            (SELECT count(*) FROM item_attachments a WHERE a.item_id=i.id AND a.state='ready' AND a.id IN (SELECT value FROM json_each(?))) AS ready_count
            FROM items i WHERE i.id=? AND i.owner_id=?`,child,links,iid,uid));
        const result=await env.DB.batch(operations);
        if(!changed(result[0])){
          const current=result.at(-1).results[0];if(!current)itemMissing();if(!current.alive)fail(404,"EVENT_REMOVED");
          if(current.updated_at!==base.updated_at)fail(412,"EVENT_REVISION_CONFLICT");
          if(Number(current.ready_count)!==ids.length)fail(422,"EVENT_ATTACHMENTS_INVALID");fail(412,"EVENT_REVISION_CONFLICT");
        }
      }
      return json({item:await itemDetail(env,uid,iid,null,relationships,actions)});
    }
    if(method==="DELETE"&&child){
      if(!validID(child))eventMissing();
      const expected=req.headers.get("If-Match");
      // Gate the destructive write itself; only a committed removal may
      // advance the parent revision or retire its original creation receipt.
      const result=await env.DB.batch([
        sql(env,`DELETE FROM item_events WHERE id=? AND item_id IN
          (SELECT id FROM items WHERE id=? AND owner_id=? AND (? IS NULL OR '"'||updated_at||'"'=?))`,
          child,iid,uid,expected,expected),
        sql(env,"UPDATE items SET updated_at="+bumpStamp+" WHERE changes()=1 AND id=? AND owner_id=?",now(),iid,uid),
        sql(env,`UPDATE item_import_batches SET digest='',result_json='{}' WHERE changes()=1 AND owner_id=?
          AND batch_id>='event:' AND batch_id<'event;' AND json_extract(result_json,'$.event')=?
          AND json_extract(result_json,'$.item')=? AND NOT EXISTS(SELECT 1 FROM item_events WHERE id=?)`,uid,child,iid,child),
        sql(env,"SELECT updated_at,EXISTS(SELECT 1 FROM item_events WHERE id=? AND item_id=?) AS event_exists FROM items WHERE id=? AND owner_id=?",child,iid,iid,uid)
      ]);
      if(!changed(result[0])){
        const current=result[3].results[0];
        if(!current)itemMissing();
        if(!current.event_exists)eventMissing();
        if(expected!==null&&expected!=='"'+current.updated_at+'"')fail(412,"EVENT_DELETE_REVISION_CONFLICT");
        eventMissing();
      }
      return json({item:await itemDetail(env,uid,iid,null,relationships,actions)});
    }
  }else if(bucket==="attachments"){
    if(method==="POST"&&!child)return attachmentUpload(req,env,uid,iid,relationships,actions);
    if(method==="GET"&&child){
      const {body,meta}=await getAttachment(env,uid,iid,child);
      return new Response(body,{headers:{"Content-Type":meta.mime,"Content-Length":String(meta.size),
        "Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff",
        "Content-Security-Policy":"default-src 'none'; sandbox",
        "Content-Disposition":"attachment; filename*=UTF-8''"+encodeURIComponent(meta.name).replace(/['()*]/g,c=>"%"+c.charCodeAt(0).toString(16).toUpperCase())}});
    }
    if(method==="DELETE"&&child){
      if(!validID(child))attachmentMissing();
      const expected=req.headers.get("If-Match");
      const result=await env.DB.batch([
        sql(env,"UPDATE items SET updated_at="+bumpStamp+` WHERE id=? AND owner_id=? AND (? IS NULL OR '"'||updated_at||'"'=?) AND EXISTS(SELECT 1 FROM item_attachments WHERE id=? AND item_id=? AND state='ready')`,now(),iid,uid,expected,expected,child,iid),
        sql(env,"DELETE FROM item_attachments WHERE changes()=1 AND id=? AND state='ready' AND item_id IN (SELECT id FROM items WHERE id=? AND owner_id=?)",child,iid,uid),
        sql(env,"SELECT updated_at,EXISTS(SELECT 1 FROM item_attachments WHERE id=? AND item_id=? AND state='ready') AS alive FROM items WHERE id=? AND owner_id=?",child,iid,iid,uid)
      ]);
      if(!changed(result[1])){
        const current=result[2].results[0];if(!current)itemMissing();if(!current.alive)attachmentMissing();
        if(expected!==null&&expected!=='"'+current.updated_at+'"')fail(412,"ATTACHMENT_DELETE_REVISION_CONFLICT");
        attachmentMissing();
      }await drain(env,[child]);return json({item:await itemDetail(env,uid,iid,null,relationships,actions)});
    }
  }
  fail(405,"METHOD_NOT_ALLOWED_AT_PATH");
}
function nextStamp(previous){const t=Date.now(),old=Date.parse(previous);return new Date(Number.isFinite(old)&&t<=old?old+1:t).toISOString();}


async function digestString(input){
  const b=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(input));
  return [...new Uint8Array(b)].map(x=>x.toString(16).padStart(2,"0")).join("");
}
async function importBatch(req,env,uid){
  const b=await jsonBody(req);
  if(Object.keys(b).some(k=>!["rows","import_id","require_empty","expected_ids","replay_only"].includes(k))||(Object.hasOwn(b,"require_empty")&&typeof b.require_empty!=="boolean")||(Object.hasOwn(b,"replay_only")&&typeof b.replay_only!=="boolean")||typeof b.import_id!=="string"||!validID(b.import_id)||!Array.isArray(b.rows)||b.rows.length<1||b.rows.length>100)
    fail(422,"IMPORT_BATCH_SIZE");
  const expectedIds=Object.hasOwn(b,"expected_ids")?idSetInput(b.expected_ids,MAX_ITEMS,"RESTORE_COLLECTION_INVALID"):null;
  const exact=restoreExact(req,b.import_id);
  const parse=mode=>{
    const normalized=[];
    for(let i=0;i<b.rows.length;i++){
      try{
        const v=b.rows[i];if(!v||typeof v!=="object"||Array.isArray(v))fail(422,"IMPORT_ROW_INVALID");
        const parsed=itemInput(v,mode);if(!parsed.name)fail(422,"ITEM_NAME_REQUIRED");checkDates(parsed);
        normalized.push(Object.fromEntries(Object.entries(parsed).sort(([a],[z])=>a<z?-1:a>z?1:0)));
      }catch(e){if(e instanceof Response)throw rowProblem(e,i+1);throw e;}
    }
    return normalized;
  };
  const current=attemptParse(()=>parse(exact?"exact":"new")),prior=exact?{value:null}:attemptParse(()=>parse("legacy"));
  return json(await saveRows(env,uid,current.value,b.import_id,b.require_empty,false,expectedIds,b.replay_only===true,prior.value,current.error));
}
async function saveRows(env,uid,normalized,batchId,requireEmpty,manual=false,expectedIds=null,replayOnly=false,priorRows=null,validationError=null){
  const digest=async v=>v===null?null:digestString((expectedIds===null?"":"expected_ids\n"+JSON.stringify(expectedIds)+"\n")+(requireEmpty?"require_empty\n":"")+JSON.stringify(v));
  const hash=await digest(normalized),priorHash=await digest(priorRows);
  const cleanup=manual?[sql(env,`DELETE FROM item_import_batches WHERE owner_id=? AND batch_id>='create:'
      AND batch_id<'create;' AND created_at<?`,uid,new Date(Date.now()-2*86400000).toISOString())]:[];
  if(replayOnly||normalized===null){
    const query=sql(env,"SELECT digest,result_json FROM item_import_batches WHERE owner_id=? AND batch_id=?",uid,batchId);
    const stored=cleanup.length?(await env.DB.batch([...cleanup,query])).at(-1).results[0]:await query.first();
    if(!stored){if(validationError)throw validationError;fail(409,"RESTORE_BATCH_RECEIPT_MISSING");}
    if(manual&&!stored.digest)fail(410,"ITEM_REMOVED");
    if(stored.digest!==hash&&stored.digest!==priorHash)fail(409,manual?"ITEM_INTENT_CONFLICT":"IMPORT_INTENT_CONFLICT");
    return {...JSON.parse(stored.result_json),replayed:true};
  }
  const stamp=now(),attempt=id(),ids=normalized.map(()=>id());
  const result={ids,imported:ids.length,...(expectedIds===null?{}:{revisions:ids.map(()=>stamp)})};
  const expectedJson=expectedIds===null?null:JSON.stringify(expectedIds);
  // An idempotency receipt and a single INSERT ... SELECT run in one D1 transaction.
  // json_each avoids one statement per row and the host-parameter maximum.
  const receipt=sql(env,`INSERT OR IGNORE INTO item_import_batches(owner_id,batch_id,digest,result_json,attempt,created_at)
     SELECT ?,?,?,?,?,? WHERE (SELECT count(*) FROM items WHERE owner_id=?)+?<=? AND (?=0 OR NOT EXISTS(SELECT 1 FROM items WHERE owner_id=?))
     AND (? IS NULL OR ((SELECT count(*) FROM items WHERE owner_id=?)=? AND NOT EXISTS(SELECT 1 FROM items WHERE owner_id=? AND id NOT IN(SELECT value FROM json_each(?)))))`,
     uid,batchId,hash,JSON.stringify(result),attempt,stamp,uid,ids.length,MAX_ITEMS,requireEmpty?1:0,uid,expectedJson,uid,expectedIds?.length??0,uid,expectedJson);
  const cols=["id",...itemKeys,"created_at","updated_at"];
  const records=normalized.map((r,i)=>({
    name:r.name,category:"",brand:"",model:"",purchased_on:null,return_until:null,warranty_until:null,
    merchant:"",notes:"",currency:"CNY",price:null,serial:"",archived_at:null,...r,id:ids[i],created_at:stamp,updated_at:stamp
  }));
  const insert=sql(env,`INSERT INTO items(owner_id,${cols.join(",")})
    SELECT ?,${cols.map(k=>"json_extract(value, '$."+k+"')").join(",")} FROM json_each(?)
    WHERE EXISTS(SELECT 1 FROM item_import_batches WHERE owner_id=? AND batch_id=? AND attempt=?)`,
    uid,JSON.stringify(records),uid,batchId,attempt);
  const out=await env.DB.batch([...cleanup,receipt,insert,
    sql(env,"SELECT digest,result_json,attempt FROM item_import_batches WHERE owner_id=? AND batch_id=?",uid,batchId),
    sql(env,`SELECT count(*) AS total,COUNT(CASE WHEN id NOT IN(SELECT value FROM json_each(?)) THEN 1 END) AS unknown FROM items WHERE owner_id=?`,expectedJson,uid)]);
  const stored=out.at(-2).results[0];
  if(!stored){const state=out.at(-1).results[0];if(requireEmpty&&Number(state.total)>0)fail(409,"RESTORE_NOT_EMPTY");
    if(expectedIds!==null&&(Number(state.total)!==expectedIds.length||Number(state.unknown)>0))fail(409,"RESTORE_COLLECTION_CONFLICT");
    fail(409,manual?"ITEM_CAPACITY_EDGE":requireEmpty?"RESTORE_NOT_EMPTY":"IMPORT_CAPACITY",{limit:MAX_ITEMS});}
  if(manual&&!stored.digest)fail(410,"ITEM_REMOVED");
  if(stored.digest!==hash&&stored.digest!==priorHash)fail(409,manual?"ITEM_INTENT_CONFLICT":"IMPORT_INTENT_CONFLICT");
  return {...JSON.parse(stored.result_json),replayed:stored.attempt!==attempt};
}

const sheetCols=[["name","物品名称"],["category","分类"],["brand","品牌"],["model","型号"],["purchased_on","购买日期"],["return_until","退货截止日"],["warranty_until","保修截止日"],["merchant","商家"],["currency","币种"],["price","实付金额"],["serial","序列号"],["notes","备注"],["archived_at","归档时间"]];
const csvToken=value=>'"'+String(value??"").replaceAll('"','""')+'"';
function sheetCell(value){const s=String(value??"");return s.startsWith("'")||spreadsheetFormulaRisk(s)?"'"+s:s;}
async function inventorySheet(env,uid,lang){
  const cols=sheetCols.map(x=>x[0]);
  const idx=await rows(sql(env,"SELECT id FROM items WHERE owner_id=? ORDER BY created_at,id",uid));
  const text=new TextEncoder(),line=c=>text.encode(c.map(csvToken).join(",")+"\r\n");
  async function* pieces(){
    yield text.encode("\uFEFF"+[...sheetCols.map(x=>message("documents.sheet."+x[0],lang)),message("documents.sheet.format",lang)].map(csvToken).join(",")+"\r\n");
    // Keep read batches small: many long service notes must not exhaust the Worker heap.
    for(let start=0;start<idx.length;start+=40){
      const ids=idx.slice(start,start+40).map(x=>x.id);
      const records=await rows(sql(env,`SELECT id,${cols.join(",")} FROM items WHERE owner_id=? AND id IN (${placeholders(ids)})`,uid,...ids));
      const byId=new Map(records.map(r=>[r.id,r]));
      for(const iid of ids){const r=byId.get(iid);if(r)yield line([...cols.map(k=>sheetCell(r[k])),"Foliorill CSV 1"]);}
    }
  }
  const it=pieces();
  return new Response(new ReadableStream({async pull(controller){try{const n=await it.next();if(n.done)controller.close();else controller.enqueue(n.value);}catch(e){controller.error(e);}},async cancel(){await it.return();}}),
    {headers:{"Content-Type":"text/csv; charset=utf-8","Content-Language":lang,"Content-Disposition":'attachment; filename="foliorill-inventory.csv"',"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"}});
}
