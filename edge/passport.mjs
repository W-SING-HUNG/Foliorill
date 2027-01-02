import {problem,apiLanguage,message,exportLanguage,recordKindLabel} from "./i18n.mjs";
import layout from "../app/item_report_layout.json" with {type:"json"};
import {itemDetail,readOriginal,checkOriginalHead} from "./items.mjs";
import {zipStream} from "./archive.mjs";
import {spreadsheetFormulaRisk} from "../web/portable-values.js";
import {documentRefs,documentLink,linkedBlock,selectedLinks,relationshipIndex} from "./document-refs.mjs";
import {serviceKit} from "./service-kit.mjs";
const fieldLabels={category:"类别",brand:"品牌",model:"型号",purchased_on:"购入日期",warranty_until:"保修截止日"};
const metaLabels={...fieldLabels,return_until:"退换截止日",merchant:"购买渠道",serial:"序列号",price:"购入金额",currency:"币种",notes:"备注",archived_at:"归档时间"};
function json(o,s=200){return Response.json(o,{status:s});}
function err(status,key,options){throw problem(status,key,options)}
function token(){const bytes=crypto.getRandomValues(new Uint8Array(24));return btoa(String.fromCharCode(...bytes)).replaceAll("+","-").replaceAll("/","_").replaceAll("=","");}
const passInfo=r=>({id:r.id,url:"/p/"+r.token,fields:JSON.parse(r.fields),created_at:r.created_at,expires_at:r.expires_at});
const esc=s=>String(s??"").replace(/[&<>"']/g,ch=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
function fileName(value){
  const name=String(value||"attachment").replace(/[\u0000-\u001f\u007f/\\:*?"<>|\u202a-\u202e\u2066-\u2069]/gu,"_").replace(/^[. ]+|[. ]+$/g,"");
  const slash=name.lastIndexOf("."),ext=(slash>0&&enc.encode(name.slice(slash)).length<=12)?name.slice(slash):"";
  const stem=ext?name.slice(0,slash):name;let result="",used=0,limit=120-enc.encode(ext).length;
  for(const ch of stem){const bytes=enc.encode(ch).length;if(used+bytes>limit)break;used+=bytes;result+=ch;}
  return (result.replace(/[. ]+$/g,"")||"attachment")+ext;
}
const cell=s=>{s=String(s??"");return spreadsheetFormulaRisk(s)?"'"+s:s;};
const csv=rows=>"\uFEFF"+rows.map(row=>row.map(val=>'"'+cell(val).replaceAll('"','""')+'"').join(",")).join("\r\n")+"\r\n";
const icSafe=s=>String(s||"").replaceAll("\\","\\\\").replace(/\r\n|\r|\n/g,"\\n").replaceAll(",","\\,").replaceAll(";","\\;");
const enc=new TextEncoder();
function fold(s){let bytes=0,chunk="",out=[];for(const ch of s){let n=enc.encode(ch).length;if(bytes+n>75){out.push(chunk);chunk=" ";bytes=1;}chunk+=ch;bytes+=n;}return out.concat(chunk).join("\r\n");}
function report(i,entries,links,lang){
  const t=key=>message("documents.report."+key,lang);
  const m=Object.entries(metaLabels).filter(([k])=>i[k]!==null&&i[k]!==undefined&&i[k]!=="").map(([k])=>"<div><dt>"+esc(t(k))+"</dt><dd>"+esc(i[k])+"</dd></div>").join("");
  const events=i.events.map(e=>"<li><time>"+esc(e.date)+"</time> · "+esc(recordKindLabel(e.kind,lang))+"<b>"+esc(e.title)+"</b><p>"+esc(e.notes)+"</p>"+linkedBlock(links.get(e.id),lang)+"</li>").join("")||"<li>"+esc(t("no_events"))+"</li>";
  const numbered=links.size>0||entries.length>1;
  const files=entries.map(f=>"<li>"+documentLink(f,numbered)+"</li>").join("")||"<li>"+esc(t("no_documents"))+"</li>";
  const parts={name:esc(i.name),date:new Date().toISOString().slice(0,10),style:layout.css.join("\n"),metadata:m,events,attachments:files,lang:esc(lang),titleSuffix:esc(t("title_suffix")),brandline:esc(t("brandline")),prepared:esc(t("prepared")),facts:esc(t("facts")),history:esc(t("events")),documents:esc(t("documents"))};
  return layout.document.join("\n").replace(/\{\{(name|date|style|metadata|events|attachments|lang|titleSuffix|brandline|prepared|facts|history|documents)\}\}/g,(_,key)=>parts[key]);
}
function subsOrigin(env){
  if(String(env.FOLIORILL_CALENDAR_SUBSCRIPTIONS||"")!=="1")return "";
  try{const u=new URL(env.FOLIORILL_PUBLIC_ORIGIN);return u.protocol==="https:"&&!u.username&&!u.password&&!u.search&&!u.hash&&u.pathname==="/"?u.origin:"";}catch{return "";}
}
async function tokenDigest(t){return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",enc.encode(t))),b=>b.toString(16).padStart(2,"0")).join("");}
function feedToken(){return btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(32)))).replaceAll("+","-").replaceAll("/","_").replaceAll("=","");}
function zoneFormat(name){
  if(typeof name!=="string"||name.length>96||!/^[A-Za-z][A-Za-z0-9_+\-]*(\/[A-Za-z0-9_+\-]+)*$/.test(name)||/^(posix\/|right\/|localtime$|posixrules$)/.test(name))err(422,"TIMEZONE_INVALID");
  try{return new Intl.DateTimeFormat("en-US",{timeZone:name,calendar:"gregory",numberingSystem:"latn",year:"numeric",month:"2-digit",day:"2-digit"});}
  catch{err(422,"TIMEZONE_INVALID");}
}
function calendarToday(offset,zone){
  if(!zone)return new Date(Date.now()+Number(offset)*60000).toISOString().slice(0,10);
  const parts=Object.fromEntries(zoneFormat(zone).formatToParts(new Date(Date.now())).map(({type,value})=>[type,value]));
  return parts.year+"-"+parts.month+"-"+parts.day;
}
async function calendarFor(env,uid,offset,subscribed=false,zone=null,lang="zh-CN",languageChanged=null){
    const data=await env.DB.prepare("SELECT id,name,return_until,warranty_until,updated_at FROM items WHERE owner_id=? AND archived_at IS NULL ORDER BY id").bind(uid).all();
    const now=new Date().toISOString();
    const today=calendarToday(offset,zone),v=["BEGIN:VCALENDAR","VERSION:2.0","PRODID:-//Foliorill//Calendar//ZH-CN","CALSCALE:GREGORIAN","METHOD:PUBLISH","X-WR-CALNAME:"+icSafe(message("documents.calendar.name",lang))];
    if(subscribed)v.push("REFRESH-INTERVAL;VALUE=DURATION:PT12H","X-PUBLISHED-TTL:PT12H");
    for(const row of data.results){const stamp=Math.max(Date.parse(row.updated_at),languageChanged===null?0:Date.parse(languageChanged));const changed=new Date(stamp).toISOString().replace(/[-:]/g,"").replace(/\.\d+Z$/,"Z");for(const [key,lab] of [["return_until",message("documents.calendar.return",lang)],["warranty_until",message("documents.calendar.warranty",lang)]]){const d=row[key];if(!d||d<today)continue;const next=new Date(d+"T00:00:00.000Z");next.setUTCDate(next.getUTCDate()+1);v.push("BEGIN:VEVENT","UID:"+row.id+"-"+key+"@foliorill.local","DTSTAMP:"+changed,"LAST-MODIFIED:"+changed,"DTSTART;VALUE=DATE:"+d.replaceAll("-",""),...(d==="9999-12-31"?[]:["DTEND;VALUE=DATE:"+next.toISOString().slice(0,10).replaceAll("-","")]),"SUMMARY:"+icSafe(row.name+" · "+lab),"TRANSP:TRANSPARENT","BEGIN:VALARM","ACTION:DISPLAY","TRIGGER:-P3D","DESCRIPTION:"+icSafe(row.name+" · "+lab),"END:VALARM","END:VEVENT");}}
    v.push("END:VCALENDAR");return new Response(v.map(fold).join("\r\n")+"\r\n",{headers:{"Content-Type":"text/calendar; charset=utf-8","Content-Disposition":(subscribed?'inline':'attachment')+'; filename="foliorill-dates.ics"',"Cache-Control":"private, no-store","X-Robots-Tag":"noindex, nofollow, noarchive","Content-Language":lang}});
}
function method(){err(405,"METHOD_NOT_ALLOWED")}
export async function shareRoute(req,env,path,user){
  const db=env.DB,m=req.method,now=new Date().toISOString();
  if(path.startsWith("/api/public/")){
    if(path.endsWith("/save")){
      if(m!=="POST")method();
      const key=path.slice(12,-5);
      if(!user||!(/^[A-Za-z0-9_-]{32}$/.test(key)))err(404,"PASS_UNAVAILABLE");
      const row=await db.prepare("SELECT p.*,i.owner_id FROM passports p JOIN items i ON p.item_id=i.id WHERE p.token=? AND p.expires_at>?").bind(key,now).first();
      if(!row)err(404,"PASS_UNAVAILABLE");
      if(row.owner_id===user.id)return json({item_id:row.item_id,created:false});
      const value=JSON.parse(row.snapshot),copy=crypto.randomUUID().replaceAll("-","");
      const res=await db.batch([
        db.prepare("INSERT INTO items(id,owner_id,name,category,brand,model,purchased_on,warranty_until,created_at,updated_at) SELECT ?,?,?,?,?,?,?,?,?,? WHERE EXISTS(SELECT 1 FROM passports WHERE id=? AND expires_at>?) AND NOT EXISTS(SELECT 1 FROM pass_receipts WHERE pass_id=? AND user_id=?) AND (SELECT COUNT(*) FROM items WHERE owner_id=?)<1000").bind(copy,user.id,value.name,value.category||"",value.brand||"",value.model||"",value.purchased_on||null,value.warranty_until||null,now,now,row.id,now,row.id,user.id,user.id),
        db.prepare("INSERT INTO pass_receipts(pass_id,user_id,copy_id) SELECT ?,?,? WHERE EXISTS(SELECT 1 FROM items WHERE id=? AND owner_id=?)").bind(row.id,user.id,copy,copy,user.id),
        db.prepare("SELECT copy_id FROM pass_receipts WHERE pass_id=? AND user_id=?").bind(row.id,user.id)
      ]);
      if(!res[2].results.length)err(409,"PASS_SAVE_FAILED");
      return json({item_id:res[2].results[0].copy_id,created:!!res[0].meta.changes});
    }
    if(m!=="GET")method();
    const token=path.slice(12);
    const row=/^[A-Za-z0-9_-]{32}$/.test(token)&&await db.prepare("SELECT created_at,expires_at,snapshot FROM passports WHERE token=? AND expires_at>?").bind(token,now).first();
    if(!row)err(404,"PASS_UNAVAILABLE");
    return json({item:JSON.parse(row.snapshot),created_at:row.created_at,expires_at:row.expires_at});
  }
  if(path.startsWith("/calendar/")){
    if(m!=="GET"&&m!=="HEAD")method();
    const t=/^\/calendar\/([A-Za-z0-9_-]{43})\.ics$/.exec(path);
    const x=t&&subsOrigin(env)&&await db.prepare("SELECT l.owner_id,l.tz_offset,z.zone_name,g.locale,g.changed_at FROM calendar_links l LEFT JOIN calendar_timezones z ON z.owner_id=l.owner_id LEFT JOIN calendar_locales g ON g.owner_id=l.owner_id WHERE l.digest=?").bind(await tokenDigest(t[1])).first();
    if(!x)err(404,"CALENDAR_LINK_UNAVAILABLE");
    const r=await calendarFor(env,x.owner_id,x.tz_offset,true,x.zone_name,x.locale||"zh-CN",x.changed_at);
    return m==="HEAD"?new Response(null,{headers:r.headers}):r;
  }
  if(path==="/api/calendar/subscription"){
    const origin=subsOrigin(env),uid=user.id;
    if(m==="GET"){const row=await db.prepare("SELECT l.created_at,l.tz_offset,z.zone_name,g.locale FROM calendar_links l LEFT JOIN calendar_timezones z ON z.owner_id=l.owner_id LEFT JOIN calendar_locales g ON g.owner_id=l.owner_id WHERE l.owner_id=?").bind(uid).first();return json({available:!!origin,active:!!row,created_at:row?.created_at??null,...(row?{tz_offset:row.tz_offset,tz_name:row.zone_name,...(apiLanguage(req).explicit?{lang:row.locale||"zh-CN"}:{})}:{})});}
    if(m==="DELETE"){await db.prepare("DELETE FROM calendar_links WHERE owner_id=?").bind(uid).run();return new Response(null,{status:204});}
    if(m!=="POST"&&m!=="PATCH")method();if(!origin)err(409,"CALENDAR_DISABLED");
    const o=await req.json().catch(()=>null);if(!o||typeof o!=="object"||Array.isArray(o)||Object.keys(o).some(k=>!["tz_offset","tz_name","lang"].includes(k)))err(422,"CALENDAR_INPUT_INVALID");
    const n=o.tz_offset===undefined?0:o.tz_offset;if(!Number.isInteger(n)||Math.abs(n)>840)err(422,"TIMEZONE_INVALID_SHORT");
    const zone=o.tz_name??null;if(zone!==null)zoneFormat(zone);
    const lang=Object.hasOwn(o,"lang")?o.lang:undefined;
    if(lang!==undefined&&!["zh-CN","en"].includes(lang))err(422,"CALENDAR_INPUT_INVALID");
    const languageStatement=lang===undefined?[]:[db.prepare("INSERT INTO calendar_locales(owner_id,locale,changed_at) SELECT owner_id,?,? FROM calendar_links WHERE owner_id=? ON CONFLICT(owner_id) DO UPDATE SET locale=excluded.locale,changed_at=excluded.changed_at WHERE calendar_locales.locale<>excluded.locale").bind(lang,now,uid)];
    if(m==="PATCH"){
      if(!zone&&lang===undefined)err(422,"TIMEZONE_INVALID");
      const [updated]=await db.batch([
        zone?db.prepare("UPDATE calendar_links SET tz_offset=? WHERE owner_id=?").bind(n,uid):db.prepare("UPDATE calendar_links SET tz_offset=tz_offset WHERE owner_id=?").bind(uid),
        ...(zone?[db.prepare("INSERT INTO calendar_timezones(owner_id,zone_name) SELECT owner_id,? FROM calendar_links WHERE owner_id=? ON CONFLICT(owner_id) DO UPDATE SET zone_name=excluded.zone_name").bind(zone,uid)]:[]),
        ...languageStatement
      ]);
      if(!updated.meta.changes)err(404,"CALENDAR_NOT_SUBSCRIBED");
      return new Response(null,{status:204});
    }
    const t=feedToken();await db.batch([db.prepare("INSERT INTO calendar_links(owner_id,digest,created_at,tz_offset) VALUES(?,?,?,?) ON CONFLICT(owner_id) DO UPDATE SET digest=excluded.digest,created_at=excluded.created_at,tz_offset=excluded.tz_offset").bind(uid,await tokenDigest(t),now,n),
      zone ? db.prepare("INSERT INTO calendar_timezones(owner_id,zone_name) VALUES(?,?) ON CONFLICT(owner_id) DO UPDATE SET zone_name=excluded.zone_name").bind(uid,zone) : db.prepare("DELETE FROM calendar_timezones WHERE owner_id=?").bind(uid),...languageStatement]);
    const language=apiLanguage(req).explicit?await db.prepare("SELECT locale FROM calendar_locales WHERE owner_id=?").bind(uid).first():null;
    return json({url:origin+"/calendar/"+t+".ics",created_at:now,...(apiLanguage(req).explicit?{lang:language?.locale||"zh-CN"}:{})},201);
  }
  if(path==="/api/calendar.ics"){
    if(m!=="GET")method();
    const offset=new URL(req.url).searchParams.get("tz_offset")??"0";if(!/^[+-]?\d{1,3}$/.test(offset)||Math.abs(Number(offset))>840)err(422,"TIMEZONE_INVALID_SHORT");
    return await calendarFor(env,user.id,Number(offset),false,null,exportLanguage(req));
  }
  const kit=/^\/api\/items\/([a-f0-9]{32})\/service-kit\.zip$/.exec(path);
  if(kit)return serviceKit(req,env,kit[1],user.id,fileName);
  const match=/^\/api\/items\/([a-f0-9]{32})\/(passes(?:\/([a-zA-Z0-9_-]+))?|export\.zip)$/.exec(path);
  if(!match)return null;
  const [,id,kind,pid]=match;
  if(kind==="export.zip"){
    if(m!=="GET")method();
    const originals=new Map(),i=await itemDetail(env,user.id,id,originals,true),entries=(i.attachments||[]).map((f,j)=>({...f,path:"files/"+String(j+1).padStart(2,"0")+"-"+fileName(f.name)}));
    for(const f of originals.values())await checkOriginalHead(env,f);
    const lang=exportLanguage(req),t=key=>message("documents.report."+key,lang);
    const refs=documentRefs(entries,lang),links=selectedLinks(i.events.flatMap(e=>e.attachment_ids.map(attachment_id=>({event_id:e.id,attachment_id}))),refs);
    // inventory.v1 remains unchanged; the optional sidecar references its IDs and the actual ZIP members.
    const inventory={...i,events:i.events.map(({attachment_ids,...record})=>record)};
    const files=[{name:"index.html",read:()=>report(i,refs,links,lang)},{name:"inventory.json",read:()=>JSON.stringify({format:"foliorill.inventory.v1",exported_at:now,item:inventory},null,2)},{name:"item.csv",read:()=>csv([[t("csv_item"),t("csv_content")],[t("name"),i.name],...Object.keys(metaLabels).map(k=>[t(k),i[k]])])},{name:"timeline.csv",read:()=>csv([[t("csv_date"),t("csv_kind"),t("csv_title"),t("csv_notes")],...i.events.map(e=>[e.date,e.kind,e.title,e.notes])])},...entries.map(f=>({name:f.path,expectedSize:f.size,read:()=>readOriginal(env,originals.get(f.id))}))];
    if(links.size)files.push({name:"relationships.json",read:()=>JSON.stringify(relationshipIndex(links,refs),null,2)});
    return new Response(zipStream(files),{headers:{"Content-Type":"application/zip","Content-Language":lang,"Cache-Control":"private, no-store","Content-Disposition":'attachment; filename="Foliorill-'+id.slice(0,8)+'.zip"'}});
  }
  const item=await db.prepare("SELECT * FROM items WHERE id=? AND owner_id=?").bind(id,user.id).first();
  if(!item)err(404,"ITEM_NOT_FOUND_ALT");
  if(!pid && m==="GET"){
    const rs=await db.prepare("SELECT id,token,fields,created_at,expires_at FROM passports WHERE item_id=? AND expires_at>? ORDER BY created_at DESC,rowid DESC").bind(id,now).all();
    return json({passes:rs.results.map(passInfo)});
  }
  if(!pid&&m==="POST"){
    const b=await req.json().catch(()=>null);if(!b||typeof b!=="object"||Array.isArray(b)||Object.keys(b).some(k=>!["fields","expires_days"].includes(k)))err(422,"PASS_INPUT_INVALID");
    const names=b.fields===undefined?[]:b.fields,days=b.expires_days===undefined?7:b.expires_days;
    if(!Array.isArray(names)||names.length>5||names.some(k=>typeof k!=="string"||!Object.hasOwn(fieldLabels,k))||!Number.isInteger(days)||days<1||days>90)err(422,"PASS_FIELDS_OR_EXPIRY_INVALID");
    const requestKey=req.headers.get("Idempotency-Key");
    if(requestKey!==null&&!/^[a-f0-9]{32}$/.test(requestKey))err(422,"PASS_KEY_INVALID");
    const keys=[...new Set(names)],snap={name:item.name};for(const k of keys)if(item[k])snap[k]=item[k];
    const p={id:crypto.randomUUID().replaceAll("-",""),token:token(),created_at:now,expires_at:new Date(Date.parse(now)+days*86400000).toISOString(),fields:JSON.stringify(keys)};
    const expected=req.headers.get("If-Match"),reviewed=expected===null||expected==='"'+item.updated_at+'"';
    // The snapshot came from the initial read. Gate its first insertion on
    // that exact revision within the same D1 transaction, even for old clients
    // that have no explicit version header. Confirmed receipts still replay.
    const gate="EXISTS(SELECT 1 FROM items WHERE id=? AND owner_id=? AND updated_at=?) AND ?=1";
    const gateArgs=[id,user.id,item.updated_at,reviewed?1:0];
    const current=()=>db.prepare("SELECT updated_at FROM items WHERE id=? AND owner_id=?").bind(id,user.id);
    function rejectNewShare(latest){
      if(!latest)err(404,"ITEM_NOT_FOUND_ALT");
      if(!reviewed||latest.updated_at!==item.updated_at)err(412,"PASS_REVISION_CONFLICT");
      err(409,"PASS_CAPACITY");
    }
    if(requestKey!==null){
      const batch="pass:"+id+":"+requestKey;
      const digest=await tokenDigest(JSON.stringify([[...keys].sort(),days]));
      const cutoff=new Date(Date.now()-2*86400000).toISOString();
      const result=await db.batch([
        db.prepare("DELETE FROM passports WHERE item_id=? AND expires_at<=?").bind(id,now),
        db.prepare("DELETE FROM item_import_batches WHERE owner_id=? AND batch_id>='pass:' AND batch_id<'pass;' AND created_at<?").bind(user.id,cutoff),
        db.prepare(`INSERT OR IGNORE INTO item_import_batches(owner_id,batch_id,digest,result_json,attempt,created_at)
          SELECT ?,?,?,?,?,? WHERE ${gate}
          AND (SELECT COUNT(*) FROM passports WHERE item_id=?)<20`).bind(user.id,batch,digest,JSON.stringify({id:p.id}),p.id,now,...gateArgs,id),
        db.prepare(`INSERT INTO passports(id,item_id,token,fields,snapshot,created_at,expires_at)
          SELECT ?,?,?,?,?,?,? WHERE EXISTS(SELECT 1 FROM item_import_batches WHERE owner_id=? AND batch_id=? AND attempt=?)
          AND ${gate}`).bind(p.id,id,p.token,p.fields,JSON.stringify(snap),now,p.expires_at,user.id,batch,p.id,...gateArgs),
        db.prepare(`SELECT r.digest,r.attempt,p.id,p.token,p.fields,p.created_at,p.expires_at
          FROM item_import_batches r LEFT JOIN passports p ON p.id=json_extract(r.result_json,'$.id') AND p.item_id=? AND p.expires_at>?
          WHERE r.owner_id=? AND r.batch_id=? AND EXISTS(SELECT 1 FROM items WHERE id=? AND owner_id=?)`).bind(id,now,user.id,batch,id,user.id),
        current()
      ]);
      const receipt=result[4].results[0];
      if(!receipt)rejectNewShare(result[5].results[0]);
      if(!receipt.id)err(410,"PASS_REMOVED");
      if(receipt.digest!==digest)err(409,"PASS_INTENT_CONFLICT");
      return json({pass:passInfo(receipt),replayed:receipt.attempt!==p.id},201);
    }
    const results=await db.batch([
      db.prepare("DELETE FROM passports WHERE item_id=? AND expires_at<=?").bind(id,now),
      db.prepare(`INSERT INTO passports(id,item_id,token,fields,snapshot,created_at,expires_at)
        SELECT ?,?,?,?,?,?,? WHERE ${gate} AND (SELECT COUNT(*) FROM passports WHERE item_id=?)<20`)
        .bind(p.id,id,p.token,p.fields,JSON.stringify(snap),now,p.expires_at,...gateArgs,id),
      current()
    ]);
    if(!results[1].meta.changes)rejectNewShare(results[2].results[0]);
    return json({pass:passInfo(p)},201);
  }
  if(pid && m==="DELETE"){const r=await db.prepare("DELETE FROM passports WHERE id=? AND item_id=? AND EXISTS(SELECT 1 FROM items WHERE id=? AND owner_id=?)").bind(pid,id,id,user.id).run();if(!r.meta.changes)err(404,"PASS_NOT_FOUND");return new Response(null,{status:204});}
  method();
}
