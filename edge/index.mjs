import {problem,localize,pageLanguage,explicitPageLanguage} from "./i18n.mjs";
import {authRoute,requireUser} from "./auth.mjs";
import {itemsRoute,drainDeletedAttachments} from "./items.mjs";
import {shareRoute} from "./passport.mjs";
import {serveAsset} from "./assets.generated.mjs";

const policy="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; media-src 'self' blob:; worker-src 'self'; object-src 'none'; frame-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'";
const fail=(status,key)=>problem(status,key);
function wrap(r,path){const out=new Response(r.body,{status:r.status,statusText:r.statusText,headers:r.headers});if(!out.headers.has("Content-Security-Policy"))out.headers.set("Content-Security-Policy",policy);out.headers.set("Referrer-Policy","no-referrer");out.headers.set("X-Content-Type-Options","nosniff");out.headers.set("X-Frame-Options","DENY");out.headers.set("Permissions-Policy","geolocation=(), camera=(), microphone=()");if(/^\/(?:p\/|api\/public\/|app$|account$|import$|backup$)/.test(path))out.headers.set("X-Robots-Tag","noindex, nofollow, noarchive");if(!path.startsWith("/assets/"))out.headers.set("Cache-Control","no-store");return out;}
async function route(request,env){
  const u=new URL(request.url),p=u.pathname,m=request.method;
  if(!["GET","HEAD","OPTIONS"].includes(m)){
    const origin=request.headers.get("Origin"),site=request.headers.get("Sec-Fetch-Site");
    if(site==="cross-site"||(origin&&origin!==u.origin))throw fail(403,"CROSS_SITE_REQUEST");
    const type=(request.headers.get("Content-Type")||"").split(";")[0].trim().toLowerCase();
    if(!["","application/json","multipart/form-data"].includes(type))throw fail(415,"UNSUPPORTED_REQUEST_FORMAT");
    const limit=type==="multipart/form-data"?13*1048576:131072;
    const length=request.headers.get("content-length");if(length!==null&&(!/^\d+$/.test(length)||Number(length)>limit))throw fail(413,"REQUEST_SIZE_LIMIT");
    // Verify actual stream length even if a client omits Content-Length.
    if(request.body){let bytes=0,chunks=[];const reader=request.body.getReader();
      try{for(;;){const r=await reader.read();if(r.done)break;bytes+=r.value.length;if(bytes>limit){await reader.cancel();throw fail(413,"REQUEST_SIZE_LIMIT")}chunks.push(r.value);}}
      finally{reader.releaseLock();}
      request=new Request(request.url,{method:m,headers:request.headers,body:new Blob(chunks)});
    }
  }
  if(p==="/api/health"&&m==="GET"){
    if(!env.DB||!env.BUCKET||typeof env.BUCKET.get!=="function")return fail(503,"SERVICE_NOT_READY");
    try{
      const r=await env.DB.prepare("SELECT COUNT(*) AS n FROM sqlite_schema WHERE (type='table' AND name IN ('users','auth_sessions','items','item_events','item_attachments','item_import_batches','passports','pass_receipts','calendar_links','item_receipt_uploads','calendar_timezones','calendar_locales','item_event_attachments','item_actions','item_action_receipts')) OR (type='trigger' AND name IN ('item_remember_removed_upload','item_forget_unfinished_upload','item_event_attachments_ready','item_event_attachments_ready_update','item_linked_attachment_ready','item_actions_event_parent_insert','item_actions_event_parent_update','item_actions_event_parent_fixed','item_action_receipts_removed')) OR (type='index' AND name IN ('item_receipt_upload_attachment','item_receipt_upload_expiry','item_events_parent_id','item_attachments_parent_id','item_event_attachments_reverse','item_actions_by_item','item_actions_source','item_actions_completion','item_action_receipts_expiry','item_action_receipts_action','item_action_receipts_identity'))").first();
      await env.DB.prepare("SELECT i.archived_at,u.upload_key,u.upload_digest,u.expires_at,a.content_sha256 FROM items i JOIN item_receipt_uploads u ON u.item_id=i.id JOIN item_attachments a ON a.id=u.attachment_id LIMIT 0").all();
      await env.DB.prepare("SELECT owner_id,locale,changed_at FROM calendar_locales LIMIT 0").all();
      await env.DB.prepare("SELECT item_id,event_id,attachment_id FROM item_event_attachments LIMIT 0").all();
      await env.DB.prepare("SELECT identity_token,identity_abandoned,identity_committed_revision FROM item_receipt_uploads LIMIT 0").all();
      await env.DB.prepare("SELECT id,item_id,title,due_on,status,source_event_id,completion_event_id,completed_on,cancelled_on FROM item_actions LIMIT 0").all();
      await env.DB.prepare("SELECT item_id,request_key,action_id,digest,committed_revision,expires_at,result_event_id FROM item_action_receipts LIMIT 0").all();
      return r?.n===35?Response.json({status:"ok"}):fail(503,"SERVICE_NOT_READY");
    }catch{return fail(503,"SERVICE_UNAVAILABLE");}
  }
  if(p.startsWith("/api/auth/"))return await authRoute(request,env,p) || fail(404,"API_NOT_FOUND");
  if(p.startsWith("/calendar/"))return await shareRoute(request,env,p,null);
  if(p.startsWith("/api/public/")){const user=p.endsWith("/save")?await requireUser(request,env):null;return await shareRoute(request,env,p,user);}
  if(p.startsWith("/api/")){
    const user=await requireUser(request,env);
    const sh=await shareRoute(request,env,p,user);if(sh)return sh;
    const item=await itemsRoute(request,env,p,user);if(item)return item;
    return fail(404,"API_NOT_FOUND");
  }
  if(m!=="GET"&&m!=="HEAD")return fail(405,"METHOD_NOT_ALLOWED");
  if(["/app","/account","/import","/backup"].includes(p)){
    try{await requireUser(request,env);}catch(e){if(e instanceof Response&&e.status===401)return new Response(null,{status:303,headers:{Location:["/import","/backup"].includes(p)?"/login?next="+encodeURIComponent(p):"/login"}});throw e;}
  }
  const language=pageLanguage(request);
  const persist=(response)=>{
    const selected=explicitPageLanguage(request);
    if(m==="GET"&&selected&&response.headers.get("Content-Language")===selected){
      const headers=new Headers(response.headers);
      headers.append("Set-Cookie","foliorill_locale="+selected+"; Path=/; Max-Age=31536000; SameSite=Lax"+(u.protocol==="https:"?"; Secure":""));
      return new Response(response.body,{status:response.status,headers});
    }
    return response;
  };
  const found=serveAsset(p,request,language);if(found)return persist(found);
  if(!p.startsWith("/assets/")){
    const page=serveAsset("/assets/not-found.html",request,language);if(page)return persist(new Response(page.body,{status:404,headers:page.headers}));
  }
  return fail(404,"PAGE_NOT_FOUND");
}
export default {
  async scheduled(_event,env,ctx){
    ctx.waitUntil(drainDeletedAttachments(env,{globalBatches:12}).then(remaining=>{
      // Only aggregate counts appear in operational logs.
      if(remaining)console.warn("Private object cleanup pending",remaining);
    }));
  },
  async fetch(request,env){
  const p=new URL(request.url).pathname;
  try{return wrap(localize(await route(request,env),request),p);}
  catch(e){return wrap(localize(e instanceof Response?e:fail(500,"OPERATION_UNAVAILABLE"),request),p);}
}};
