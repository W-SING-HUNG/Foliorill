/** Real native output and trusted inventory parser round-trip, without using an exact archive for ordinary imports. */
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {fileURLToPath} from "node:url";
import {parseSheet,autoMap,prepareRows} from "../web/import-core.js";

const values={name:"Legacy\u2028case\u2029with\x91control",category:"'literal",brand:"\ufeff=1+1",
  model:"\x85+1+1",merchant:"\ufeff-1+1",serial:"\x85@serial",notes:"\ufeff-private item note",return_until:"2098-11-03",warranty_until:"2098-12-03"};
const event={date:"2026-12-01",kind:"\x85@type",title:"\ufeff=History",notes:"\x85+private record note"};
const name="Repair\u2028scan\u2029page.png",fileBytes=Buffer.concat([
  Buffer.from("iVBORw0KGgoAAAANSUhEUgAAABIAAAAVCAIAAADEqSm4AAAAHElEQVR4nGPUTahmIB0wkaFnVNuotlFto9rQAQAIRwEyaXJGCQAAAABJRU5ErkJggg==","base64"),Buffer.from([0,...Buffer.from("historical tail"),255,217,0])]);
const exact={"X-Foliorill-Archive-Values":"exact"};
export async function verifyPortableOutputCSV(client){
  const a=client(),b=client(),guest=client();
  for(const [c,n] of [[a,"portable-csv-owner"],[b,"portable-csv-reader"]])
    await c("POST","/api/auth/register",{name:n,email:n+"@example.test",password:"Portable CSV boundary 2027!"},201);
  const ack=await a("POST","/api/items/import",{import_id:"1".repeat(32),rows:[values],require_empty:true,expected_ids:[]},200,false,exact);
  const path="/api/items/"+ack.ids[0],full=async()=> (await a("GET",path+"?include=relationships,actions")).item;
  const heads=async(n,restore=true)=>({"If-Match":'"'+(await full()).updated_at+'"',"Idempotency-Key":n.toString(16).padStart(32,"0"),
    ...(restore?{...exact,"X-Foliorill-Response":"identity"}:{})});
  const source=await full();for(const [k,v] of Object.entries(values))assert.equal(source[k],v);
  const form=new FormData();form.set("file",new Blob([fileBytes],{type:"image/png"}),name);
  const file=await a("POST",path+"/attachments",form,201,false,{...await heads(2),"X-Foliorill-Archive-Name":Buffer.from(name,"utf8").toString("base64url")}),aid=file.entry_id;
  const history=await a("POST",path+"/events",{...event,attachment_ids:[aid]},201,false,await heads(3)),eid=history.entry_id;
  await a("POST",path+"/actions",{title:"PLAN-PRIVATE-CHECK",due_on:"2097-01-02",source_event_id:eid},201,false,await heads(4,false));
  assert((await full()).actions.some(x=>x.title==="PLAN-PRIVATE-CHECK"));
  const item=(await a("GET",path)).item;for(const [k,v] of Object.entries(values))assert.equal(item[k],v);
  assert.deepEqual(item.events,[{id:eid,...event}]);
  const original=await a("GET",path+"/attachments/"+aid,undefined,200,true);
  assert.deepEqual(Buffer.from(await original.arrayBuffer()),fileBytes);
  assert.equal(decodeURIComponent(original.headers.get("Content-Disposition").split("UTF-8''").at(-1)),name);
  const graph={format:"foliorill.item-relationships.v1",events:[{id:eid,attachment_ids:[aid]}],attachments:[{id:aid,entry:"files/01-"+name}]};
  const verify=async(response,kind,lang)=>execFileSync("python",[fileURLToPath(new URL("./portable_csv_output_checks.py",import.meta.url)),
    JSON.stringify({kind,lang,item,graph})],{input:Buffer.from(await response.arrayBuffer())});
  for(const lang of ["en","zh-CN"]){
    await verify(await a("GET","/api/items/export.csv?lang="+lang,undefined,200,true),"inventory",lang);
    await verify(await a("GET","/api/calendar.ics?lang="+lang,undefined,200,true),"calendar",lang);
    await verify(await a("GET",path+"/export.zip?lang="+lang,undefined,200,true),"private",lang);
    const selection={purpose:"repair",description:"",request:"",fields:["brand"],event_ids:[eid],attachment_ids:[aid],expected_updated_at:item.updated_at,lang,include_relationships:true};
    await verify(await a("POST",path+"/service-kit.zip",selection,200,true),"service",lang);
    await b("POST",path+"/service-kit.zip",selection,404,true);
  }
  const token="/calendar/"+(await a("POST","/api/calendar/subscription",{tz_name:"Etc/UTC",lang:"en"},201)).url.split("/").at(-1);
  await verify(await guest("GET",token,undefined,200,true),"calendar","en");
  const publicPath=(await a("POST",path+"/passes",{fields:["brand","model","category"],expires_days:7},201)).pass.url.replace("/p/","/api/public/");
  const snapshot=(await guest("GET",publicPath)).item;
  assert.deepEqual(snapshot,Object.fromEntries(["name","brand","model","category"].map(k=>[k,item[k]])));
  const copied=(await b("POST",publicPath+"/save")).item_id,copy=(await b("GET","/api/items/"+copied+"?include=relationships,actions")).item;
  assert.deepEqual(Object.fromEntries(Object.keys(snapshot).map(k=>[k,copy[k]])),snapshot);assert.deepEqual([copy.events,copy.attachments,copy.actions],[[],[],[]]);
  await b("GET",path+"/export.zip",undefined,404,true);await b("GET",path+"/attachments/"+aid,undefined,404,true);
  // An actual ordinary CSV round-trip uses the product's browser parser, not hand-decoded cells.
  const normal={name:"Ordinary CSV item",category:"'literal",brand:"=brand",model:"'=literal",serial:"+00042",notes:"@text"};
  const ordinary=(await a("POST","/api/items",normal,201)).item;
  const sheet=parseSheet(await(await a("GET","/api/items/export.csv?lang=en",undefined,200,true)).text(),"en");
  assert(sheet.exported);assert.equal(sheet.data.length,2);const mapping=autoMap(sheet.headers);
  const reviewed=prepareRows(sheet.data,mapping,sheet.positions,"en"),historical=reviewed.find(r=>r.raw.name===values.name),normalRow=reviewed.find(r=>r.raw.name===normal.name);
  // Historical bytes survive the parser. Ordinary admission of these old variants
  // is a different contract; only the deliberately ordinary row is submitted.
  for(const [k,v] of Object.entries(values))assert.equal(historical.raw[k],v);
  assert.deepEqual(normalRow.errors,[]);for(const [k,v] of Object.entries(normal))assert.equal(normalRow.value[k],v);
  const imported=await b("POST","/api/items/import",{import_id:"2".repeat(32),rows:[normalRow.value]},200);
  const restored=(await b("GET","/api/items/"+imported.ids[0])).item;
  for(const k of Object.keys(normal))assert.equal(restored[k],ordinary[k]);
  console.log("Passed portable CSV protects both historical edge prefixes in inventory/item/history reports, preserves exact data/bytes and old disclosure, and round-trips ordinary CSV via real parser and import.");
}
