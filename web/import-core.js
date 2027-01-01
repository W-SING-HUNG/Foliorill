import {locale,t as translate} from "./locale.js";
import {spreadsheetFormulaRisk} from "./portable-values.js";
/** Spreadsheet migration helpers. No network or persistent storage. */
import currencyCodes from "./currencies.json" with {type:"json"};
const supportedCurrencies=new Set(currencyCodes);
export const fields=[
  ["name","物品名称","商品名称,品名,名称,物品,商品,产品名称,name,item,product"],
  ["category","分类","类别,物品分类,category"],["brand","品牌","brand"],
  ["model","型号","规格型号,model"],["purchased_on","购买日期","购买日,购入日期,下单日期,purchased_on,purchase date"],
  ["return_until","退货截止日","退货截止,退换截止,退货截止日期,退货到期日,return_until"],
  ["warranty_until","保修截止日","保修截止,保修截止日期,保修到期日,warranty_until"],
  ["merchant","商家","店铺,销售商,merchant"],["currency","币种","货币,货币代码,currency"],
  ["price","实付金额","购买金额,成交价,price,amount paid"],
  ["serial","序列号","机身编号,serial,serial number,s/n"],["notes","备注","说明,notes"],
  ["archived_at","归档时间","archived_at"]
];
export const titles=Object.fromEntries(fields.map(([key,label])=>[key,label]));
const englishHeaders=["Item name","Category","Brand","Model","Purchase date","Return deadline","Warranty deadline","Seller","Currency","Amount paid","Serial number","Notes","Archived at"];
const englishByKey=Object.fromEntries(fields.map(([key],index)=>[key,englishHeaders[index]]));
export const fieldTitle=(key,language=locale())=>language==="en"?englishByKey[key]:titles[key];
export const localizedFields=(language=locale())=>fields.map(([key,,aliases])=>[key,fieldTitle(key,language),aliases]);
const fold=v=>String(v??"").trim().normalize("NFKC").toLowerCase();
const aliases=new Map(fields.flatMap(([k,label,others])=>[k,label,englishByKey[k],...others.split(",")].map(x=>[fold(x),k])));
export function autoMap(headers){const seen=new Set();return headers.map(h=>{const v=aliases.get(fold(h))||"";if(!v||seen.has(v))return "";seen.add(v);return v;});}
export function delimiterOf(raw){
  const counts={",":0,"\t":0,";":0};let quoted=false;
  for(let i=0;i<raw.length;i++){
    const ch=raw[i];
    if(ch==='"'){if(quoted&&raw[i+1]==='"')i++;else quoted=!quoted;}
    else if(!quoted&&/[\r\n]/.test(ch))break;
    else if(!quoted&&Object.hasOwn(counts,ch))counts[ch]++;
  }
  return Object.entries(counts).sort((a,b)=>b[1]-a[1])[0][0];
}
export function parseSheet(raw,language=locale()){
  const t=(key,args)=>translate(key,args,language);
  raw=String(raw??"").replace(/^\uFEFF/,"");
  if(!raw.trim())throw Error(t("importCore.paste-a-table-with-column-headers-or-choose-a-file"));
  const delim=delimiterOf(raw);
  const firstLine=raw.split(/[\r\n]/,1)[0].split(delim).map(v=>v.trim().replace(/^"(.*)"$/,"$1"));
  const exportHeaders=fields.map(x=>x[1]);
  const trustedHeaders=[... [exportHeaders,exportHeaders.slice(0,-1)].map(h=>[...h,"清单格式"]),...[englishHeaders,englishHeaders.slice(0,-1)].map(h=>[...h,"Foliorill format"])];
  const versioned=trustedHeaders.some(h=>firstLine.length===h.length&&firstLine.every((v,i)=>v===h[i]));
  const sizeCap=versioned?40*1024*1024:256*1024,maxRows=versioned?1000:100;
  if(new TextEncoder().encode(raw).length>sizeCap)throw Error(versioned?t("importCore.the-foliorill-export-exceeds-40-mib-split-it-into-smaller-files"):t("importCore.ordinary-spreadsheets-are-limited-to-256-kib-split-the-import-into-s"));
  if(raw.includes("\x00"))throw Error(t("importCore.save-as-utf-8-csv-or-copy-and-paste-cells-from-your-spreadsheet"));
  let line=[],val="",quote=false,endQuote=false,row=1;
  const all=[],positions=[];function closeCell(){line.push(val);val="";endQuote=false;if(line.length>30)throw Error(t("importCore.up-to-30-columns-are-supported-keep-only-the-columns-to-import"));}
  function closeRow(){closeCell();if(line.some(x=>x.trim())){all.push(line);positions.push(row);}line=[];row++;
    if(all.length>maxRows+1)throw Error(t("importCore.maxRows",{count:maxRows}));}
  for(let i=0;i<raw.length;i++){
    const ch=raw[i];
    if(quote){if(ch==='"'){if(raw[i+1]==='"'){val+='"';i++;}else{quote=false;endQuote=true;}}else val+=ch;continue;}
    if(ch===delim){closeCell();continue;}
    if(ch==="\n"||ch==="\r"){if(ch==="\r"&&raw[i+1]==="\n")i++;closeRow();continue;}
    if(ch==='"'&&val===""&&!endQuote){quote=true;continue;}
    if(endQuote){if(ch===" "||ch==="\t")continue;throw Error(t("importCore.quoteAfter",{row}));}
    if(ch==='"')throw Error(t("importCore.quoteIncomplete",{row}));
    val+=ch;
  }
  if(quote)throw Error(t("importCore.a-quoted-cell-is-not-closed-check-the-spreadsheet"));
  closeRow();
  if(all.length<2)throw Error(versioned?t("importCore.this-export-has-no-items-to-import"):t("importCore.the-spreadsheet-needs-a-header-row-and-at-least-one-item-row"));
  const [head,...list]=all;
  for(let i=0;i<list.length;i++)if(list[i].length>head.length)throw Error(t("importCore.extraCells",{row:positions[i+1]}));
  if(versioned&&list.every(r=>r.length===head.length&&r.at(-1)==="Foliorill CSV 1")){
    const unescape=v=>{
      if(!v.startsWith("'"))return v;
      const rest=v.slice(1);
      return rest.startsWith("'")||spreadsheetFormulaRisk(rest)?rest:v;
    };
    return {positions:positions.slice(1),headers:head.slice(0,-1).map(x=>x.trim()),data:list.map(r=>r.slice(0,-1).map(unescape)),exported:true};
  }
  if(versioned)throw Error(t("importCore.the-foliorill-format-marker-is-incomplete-restore-the-original-expor"));
  return {positions:positions.slice(1),headers:head.map(x=>x.trim()),data:list,exported:false};
}
const textMax={name:160,category:48,brand:120,model:160,merchant:200,notes:8000,serial:180};
const currencyNames={"RMB":"CNY","人民币":"CNY","美元":"USD","欧元":"EUR","港币":"HKD","日元":"JPY","英镑":"GBP"};
export function normalizeRow(raw,language=locale()){
  const t=(key,args)=>translate(key,args,language);
  const value={},errors=[];
  for(const [key,label] of localizedFields(language)){
    let v=String(raw[key]??"").replace(/\r\n?/g,"\n").trim();if(!v)continue;
    if(["purchased_on","return_until","warranty_until"].includes(key)){
      const match=/^(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?$/.exec(v);
      if(!match){errors.push(t("importCore.dateRequired",{field:label}));continue;}
      const [,ys,ms,ds]=match,y=+ys,m=+ms,d=+ds,dt=new Date(Date.UTC(y,m-1,d));
      if(y<1900||y>9998||dt.getUTCFullYear()!==y||dt.getUTCMonth()!==m-1||dt.getUTCDate()!==d){errors.push(t("importCore.invalidDate",{field:label}));continue;}
      v=ys+"-"+ms.padStart(2,"0")+"-"+ds.padStart(2,"0");
    }else if(key==="archived_at"){
      // Round-trip the exact UTC timestamp; never infer retirement from a local date.
      const iso=/^([0-9]{4})-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z$/.exec(v);
      const dt=new Date(v);
      if(!iso||+iso[1]<1900||+iso[1]>9998||!Number.isFinite(dt.getTime())||dt.toISOString()!==v){errors.push(t("importCore.archived-at-requires-a-complete-utc-timestamp-for-example-2026-12-01"));continue;}
    }else if(key==="currency"){
      v=v.toUpperCase();v=Object.hasOwn(currencyNames,v)?currencyNames[v]:v;
      if(!supportedCurrencies.has(v))errors.push(t("importCore.unsupported-currency-use-a-currency-code-such-as-cny-or-usd"));
    }else if(key==="price"){
      if(/^\d{1,3}(,\d{3})+(\.\d{1,4})?$/.test(v))v=v.replaceAll(",","");
      if(!/^\d{1,12}(\.\d{1,4})?$/.test(v))errors.push(t("importCore.amount-paid-must-be-a-non-negative-number-without-currency-symbols"));
    }else{
      if([...v].length>textMax[key]||/[\x00-\x08\x0b-\x1f\x7f]/.test(v)||(key!=="notes"&&/[\n\t]/.test(v)))errors.push(t("importCore.invalidText",{field:label}));
    }
    value[key]=v;
  }
  if(!value.name)errors.unshift(t("importCore.item-name-is-missing"));
  if(value.purchased_on&&[value.return_until,value.warranty_until].some(v=>v&&v<value.purchased_on))errors.push(t("importCore.a-deadline-is-earlier-than-the-purchase-date"));
  return {value,errors};
}
export function signature(v){return JSON.stringify(["name","brand","model","purchased_on"].map(k=>fold(v[k])));}
export function prepareRows(data,mapping,positions,language=locale()){
  return data.map((cells,i)=>{const raw={};mapping.forEach((key,col)=>{if(key)raw[key]=cells[col]??"";});return {num:positions?.[i]??i+2,raw,...normalizeRow(raw,language),selected:true,manual:false};});
}
// Compare complete labels within this sheet. Existing inventory summaries omit
// serial numbers, so matching a library entry still requires manual review.
const serialKey=v=>String(v??"").trim().normalize("NFKC").replace(/[ ‐‑‒–—-]/g,"").toUpperCase();
export function markDuplicates(records,existing,language=locale()){
  const t=(key,args)=>translate(key,args,language);
  const already=new Set(existing.map(signature)),groups=new Map();
  // Rows without a serial cannot prove a second physical item. Prefer an
  // identified row even if an ambiguous one comes first in the sheet.
  for(const r of records){
    if(r.saved||r.errors.length)continue;
    const k=signature(r.value),serial=serialKey(r.value.serial);
    const g=groups.get(k)??{first:r.num,firstIdentified:null,bySerial:new Map(),count:0};
    g.count++;
    if(serial&&!g.bySerial.has(serial)){
      g.bySerial.set(serial,r.num);g.firstIdentified??=r.num;
    }
    groups.set(k,g);
  }
  for(const r of records){
    if(r.saved){r.selected=false;continue;}
    const k=signature(r.value),serial=serialKey(r.value.serial),g=groups.get(k);
    const hit=serial?g?.bySerial.get(serial):(g?.firstIdentified??g?.first);
    r.showIdentity=(g?.count??0)>1||already.has(k);
    r.similarRow=!already.has(k)&&hit!=null&&hit!==r.num?hit:null;
    r.similar=already.has(k)?t("importCore.a-similar-item-already-exists"):hit!=null&&hit!==r.num?t("importCore.similarRow",{row:hit}):"";
    if(!r.manual)r.selected=!r.similar&&!r.errors.length;
  }
}
export const template=(language=locale())=> "\uFEFF"+localizedFields(language).map(([,label])=>label).join(",")+"\r\n";

export function splitBatches(records,language=locale()){
  const t=(key,args)=>translate(key,args,language);
  const out=[];let current=[],bytes=128;
  for(const r of records){
    const len=new TextEncoder().encode(JSON.stringify(r.value)).length+1;
    if(len+128>125*1024)throw Error(t("importCore.one-row-is-too-long-shorten-its-notes-before-importing"));
    if(current.length&&(current.length>=100||bytes+len>125*1024)){out.push(current);current=[];bytes=128;}
    current.push(r);bytes+=len;
  }
  if(current.length)out.push(current);return out;
}
