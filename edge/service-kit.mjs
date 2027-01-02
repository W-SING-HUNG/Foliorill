import {problem,message,recordKindLabel} from "./i18n.mjs";
/** Printable, private service documents containing only the selected item data. */
import layout from "../app/service_kit_layout.json" with {type:"json"};
import {checkOriginalHead,readOriginal} from "./items.mjs";
import {documentRefs,selectedLinks,documentLink,linkedBlock} from "./document-refs.mjs";
import {zipStream} from "./archive.mjs";

const fieldLabels=layout.fields, purposes=layout.purposes;
const keys=["purpose","description","request","fields","event_ids","attachment_ids","expected_updated_at"];
const changed="SERVICE_REVISION_CONFLICT";
const fail=(status,key,options)=>{throw problem(status,key,options);};
const invalid=()=>fail(422,"SERVICE_SELECTION_INVALID");
const esc=x=>String(x).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));

function select(value,max,ok){
  if(!Array.isArray(value)||value.length>max||value.some(x=>typeof x!=="string"||!ok(x))||new Set(value).size!==value.length)invalid();
  return value;
}
function prose(s,max){
  if(typeof s!=="string"||[...s].length>max)invalid();
  s=s.replace(/\r\n?/g,"\n").normalize("NFC").trim();
  if(/[\x00-\x08\x0b-\x1f\x7f]/u.test(s))invalid();
  return s;
}
function selection(o){
  if(!o||typeof o!=="object"||Array.isArray(o)||Object.keys(o).some(k=>!["tz_offset","lang","include_relationships"].includes(k)&&!keys.includes(k))||keys.some(k=>!Object.hasOwn(o,k)))invalid();
  const {purpose,expected_updated_at,tz_offset=0,lang="zh-CN",include_relationships=false}=o;
  if(typeof include_relationships!=="boolean")invalid();
  if(!["zh-CN","en"].includes(lang))invalid();
  if(!Number.isInteger(tz_offset)||Math.abs(tz_offset)>840)invalid();
  if(typeof purpose!=="string"||!purposes.includes(purpose)||typeof expected_updated_at!=="string"||!expected_updated_at||expected_updated_at.length>64)invalid();
  const id=s=>/^[a-f0-9]{32}$/.test(s);
  return {purpose,expected_updated_at,tz_offset,lang,include_relationships,description:prose(o.description,2000),request:prose(o.request,1000),
    fields:select(o.fields,fieldLabels.length,s=>fieldLabels.includes(s)),
    event_ids:select(o.event_ids,500,id),attachment_ids:select(o.attachment_ids,12,id)};
}
function ordered(rows,ids){
  const index=new Map(rows.map(r=>[r.id,r]));
  if(ids.some(id=>!index.has(id)))fail(409,changed);
  return ids.map(id=>index.get(id));
}
function documents(name,s,pairs,events,entries,links){
  const date=new Date(Date.now()+s.tz_offset*60000).toISOString().slice(0,10),purpose=message("service.purpose."+s.purpose,s.lang),t=(key,values={})=>message("service.document."+key,s.lang,values);
  const lines=[t("titlePurpose",{purpose}),name,t("date",{date})],sections=[];
  const section=(title,body,txt)=>{sections.push("<section><h2>"+esc(title)+"</h2>"+body+"</section>");lines.push("",title,...txt);};
  for(const [title,value] of [[t("description"),s.description],[t("request"),s.request]]){
    if(value)section(title,"<p>"+esc(value)+"</p>",[value]);
  }
  if(pairs.length)section(t("facts"),"<dl>"+pairs.map(([k,v])=>"<div><dt>"+esc(k)+"</dt><dd>"+esc(v)+"</dd></div>").join("")+"</dl>",pairs.map(([k,v])=>t("fact",{label:k,value:v})));
  if(events.length){
    const text=[],html=[];
    for(const r of events){
      const line=[r.date,recordKindLabel(r.kind,s.lang),r.title].join(" · "),related=links.get(r.id)||[];
      text.push(line);
      if(related.length)text.push("  "+message("documents.report.linked",s.lang),...related.map(f=>"    "+f.label));
      html.push("<li>"+esc(line)+linkedBlock(related,s.lang)+"</li>");
    }
    section(t("records"),"<ol>"+html.join("")+"</ol>",text);
  }
  if(entries.length){
    const numbered=links.size>0||entries.length>1;
    section(t("files"),'<ul class="packet-files">'+entries.map(f=>"<li>"+documentLink(f,numbered)+"</li>").join("")+"</ul>",
      entries.map(f=>numbered?f.label:f.name));
  }
  const substitutions={date:esc(date),name:esc(name),purpose:esc(purpose),sections:sections.join(""),lang:esc(s.lang),pageTitle:esc(t("pageTitle")),brand:s.lang==="en"?"":esc(t("brand")),packetTitle:esc(t("title"))};
  const template=entries.length?layout.html.replace("</style>",layout.files_css+"</style>"):layout.html;
  return {html:template.replace(/\{\{(date|name|purpose|sections|lang|pageTitle|brand|packetTitle)\}\}/g,(_,k)=>substitutions[k]),plain:lines.join("\n")+"\n"};
}
export async function serviceKit(req,env,iid,uid,safeLeaf){
  if(req.method!=="POST")fail(405,"METHOD_NOT_ALLOWED");
  const s=selection(await req.json().catch(()=>null)), cols=["name","updated_at",...s.fields];
  if(s.fields.includes("price"))cols.push("currency");
  // All projections share one snapshot; unrelated fields and event notes are never read.
  const byOwner="item_id IN (SELECT id FROM items WHERE id=? AND owner_id=?) AND id IN (SELECT value FROM json_each(?))";
  const sql=(q,...args)=>env.DB.prepare(q).bind(...args);
  const withLinks=s.include_relationships&&s.event_ids.length&&s.attachment_ids.length;
  const [items,ev,att,edges]=await env.DB.batch([
    sql("SELECT "+cols.join(",")+" FROM items WHERE id=? AND owner_id=?",iid,uid),
    sql("SELECT id,date,kind,title FROM item_events WHERE "+byOwner,iid,uid,JSON.stringify(s.event_ids)),
    sql("SELECT id,name,size,content_sha256 FROM item_attachments WHERE state='ready' AND "+byOwner,iid,uid,JSON.stringify(s.attachment_ids)),
    ...(withLinks?[sql(`SELECT event_id,attachment_id FROM item_event_attachments
        WHERE item_id IN (SELECT id FROM items WHERE id=? AND owner_id=?)
          AND event_id IN (SELECT value FROM json_each(?)) AND attachment_id IN (SELECT value FROM json_each(?))`,
      iid,uid,JSON.stringify(s.event_ids),JSON.stringify(s.attachment_ids))]:[])
  ]);
  const row=items.results[0];
  if(!row)fail(404,"ITEM_NOT_FOUND");
  if(row.updated_at!==s.expected_updated_at)fail(409,changed);
  const events=ordered(ev.results,s.event_ids);
  const files=ordered(att.results,s.attachment_ids).map((f,i)=>({...f,path:"files/"+String(i+1).padStart(2,"0")+"-"+safeLeaf(f.name)}));
  const pairs=s.fields.filter(k=>row[k]!=null&&row[k]!=="").map(k=>[message("service.field."+k,s.lang),String(row[k])+(k==="price"?" "+row.currency:"")]);
  // HEAD checks each immutable object before download begins. Only one object body is
  // opened at a time, even for a twelve-document packet. R2 enforces strong consistency.
  for(const f of files)await checkOriginalHead(env,f);
  const refs=documentRefs(files,s.lang),links=selectedLinks(edges?.results||[],refs);
  const {html,plain}=documents(row.name,s,pairs,events,refs,links);
  const entries=[{name:"index.html",read:()=>html},{name:"request.txt",read:()=>"\uFEFF"+plain},...files.map(f=>({
    name:f.path,expectedSize:f.size,read:()=>readOriginal(env,f)
  }))];
  return new Response(zipStream(entries),{headers:{"Content-Type":"application/zip","Content-Language":s.lang,"Content-Disposition":'attachment; filename="Foliorill-service-kit.zip"',"Cache-Control":"private, no-store"}});
}
