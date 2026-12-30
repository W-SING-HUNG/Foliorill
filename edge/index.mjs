import {authRoute,requireUser} from "./auth.mjs";
import {itemsRoute,drainDeletedAttachments} from "./items.mjs";
import {shareRoute} from "./passport.mjs";
import {serveAsset} from "./assets.generated.mjs";

const policy="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; media-src 'self' blob:; worker-src 'self'; object-src 'none'; frame-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'";
const fail=(s,detail)=>Response.json({detail},{status:s});
function wrap(r,path){const out=new Response(r.body,{status:r.status,statusText:r.statusText,headers:r.headers});if(!out.headers.has("Content-Security-Policy"))out.headers.set("Content-Security-Policy",policy);out.headers.set("Referrer-Policy","no-referrer");out.headers.set("X-Content-Type-Options","nosniff");out.headers.set("X-Frame-Options","DENY");out.headers.set("Permissions-Policy","geolocation=(), camera=(), microphone=()");if(/^\/(?:p\/|api\/public\/|app$|account$|import$|backup$)/.test(path))out.headers.set("X-Robots-Tag","noindex, nofollow, noarchive");if(!path.startsWith("/assets/"))out.headers.set("Cache-Control","no-store");return out;}
async function route(request,env){
  const u=new URL(request.url),p=u.pathname,m=request.method;
  if(!["GET","HEAD","OPTIONS"].includes(m)){
    const origin=request.headers.get("Origin"),site=request.headers.get("Sec-Fetch-Site");
    if(site==="cross-site"||(origin&&origin!==u.origin))throw fail(403,"请从本站重新提交。");
    const type=(request.headers.get("Content-Type")||"").split(";")[0].trim().toLowerCase();
    if(!["","application/json","multipart/form-data"].includes(type))throw fail(415,"不支持此种提交格式。");
    const limit=type==="multipart/form-data"?13*1048576:131072;
    const length=request.headers.get("content-length");if(length!==null&&(!/^\d+$/.test(length)||Number(length)>limit))throw fail(413,"文件或内容超出大小限制。");
    // Verify actual stream length even if a client omits Content-Length.
    if(request.body){let bytes=0,chunks=[];const reader=request.body.getReader();
      try{for(;;){const r=await reader.read();if(r.done)break;bytes+=r.value.length;if(bytes>limit){await reader.cancel();throw fail(413,"文件或内容超出大小限制。")}chunks.push(r.value);}}
      finally{reader.releaseLock();}
      request=new Request(request.url,{method:m,headers:request.headers,body:new Blob(chunks)});
    }
  }
  if(p==="/api/health"&&m==="GET"){
    if(!env.DB||!env.BUCKET||typeof env.BUCKET.get!=="function")return fail(503,"服务尚未就绪。");
    try{
      const r=await env.DB.prepare("SELECT COUNT(*) AS n FROM sqlite_schema WHERE (type='table' AND name IN ('users','auth_sessions','items','item_events','item_attachments','item_import_batches','passports','pass_receipts','calendar_links','item_receipt_uploads','calendar_timezones')) OR (type='trigger' AND name IN ('item_remember_removed_upload','item_forget_unfinished_upload')) OR (type='index' AND name IN ('item_receipt_upload_attachment','item_receipt_upload_expiry'))").first();
      await env.DB.prepare("SELECT i.archived_at,u.upload_key,u.upload_digest,u.expires_at,a.content_sha256 FROM items i JOIN item_receipt_uploads u ON u.item_id=i.id JOIN item_attachments a ON a.id=u.attachment_id LIMIT 0").all();
      return r?.n===15?Response.json({status:"ok"}):fail(503,"服务尚未就绪。");
    }catch{return fail(503,"服务暂时不可用。");}
  }
  if(p.startsWith("/api/auth/"))return await authRoute(request,env,p) || fail(404,"接口不存在。");
  if(p.startsWith("/calendar/"))return await shareRoute(request,env,p,null);
  if(p.startsWith("/api/public/")){const user=p.endsWith("/save")?await requireUser(request,env):null;return await shareRoute(request,env,p,user);}
  if(p.startsWith("/api/")){
    const user=await requireUser(request,env);
    const sh=await shareRoute(request,env,p,user);if(sh)return sh;
    const item=await itemsRoute(request,env,p,user);if(item)return item;
    return fail(404,"接口不存在。");
  }
  if(m!=="GET"&&m!=="HEAD")return fail(405,"不支持此操作。");
  if(["/app","/account","/import","/backup"].includes(p)){
    try{await requireUser(request,env);}catch(e){if(e instanceof Response&&e.status===401)return new Response(null,{status:303,headers:{Location:["/import","/backup"].includes(p)?"/login?next="+encodeURIComponent(p):"/login"}});throw e;}
  }
  const found=serveAsset(p,request);if(found)return found;
  if(!p.startsWith("/assets/")){
    const page=serveAsset("/assets/not-found.html",request);if(page)return new Response(page.body,{status:404,headers:page.headers});
  }
  return fail(404,"页面不存在。");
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
  try{return wrap(await route(request,env),p);}
  catch(e){return wrap(e instanceof Response?e:fail(500,"暂时无法完成，请稍后再试。"),p);}
}};
