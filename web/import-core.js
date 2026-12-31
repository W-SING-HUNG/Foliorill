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
const fold=v=>String(v??"").trim().normalize("NFKC").toLowerCase();
const aliases=new Map(fields.flatMap(([k,label,others])=>[k,label,...others.split(",")].map(x=>[fold(x),k])));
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
export function parseSheet(raw){
  raw=String(raw??"").replace(/^\uFEFF/,"");
  if(!raw.trim())throw Error("请粘贴含表头的表格，或选择一个文件。");
  const delim=delimiterOf(raw);
  const firstLine=raw.split(/[\r\n]/,1)[0].split(delim).map(v=>v.trim().replace(/^"(.*)"$/,"$1"));
  const exportHeaders=fields.map(x=>x[1]);
  const versioned=[exportHeaders,exportHeaders.filter(x=>x!=="归档时间")].some(h=>firstLine.join("|")===[...h,"清单格式"].join("|"));
  const sizeCap=versioned?40*1024*1024:256*1024,maxRows=versioned?1000:100;
  if(new TextEncoder().encode(raw).length>sizeCap)throw Error(versioned?"物续笺清单超过 40 MiB，请分开整理。":"普通表格最多 256 KiB，请拆成几批导入。");
  if(raw.includes("\x00"))throw Error("请另存为 UTF-8 CSV，或在表格里复制后粘贴。");
  let line=[],val="",quote=false,endQuote=false,row=1;
  const all=[],positions=[];function closeCell(){line.push(val);val="";endQuote=false;if(line.length>30)throw Error("最多支持 30 列，请仅保留需要导入的列。");}
  function closeRow(){closeCell();if(line.some(x=>x.trim())){all.push(line);positions.push(row);}line=[];row++;
    if(all.length>maxRows+1)throw Error("这类表格最多 "+maxRows+" 件物品，请拆分表格。");}
  for(let i=0;i<raw.length;i++){
    const ch=raw[i];
    if(quote){if(ch==='"'){if(raw[i+1]==='"'){val+='"';i++;}else{quote=false;endQuote=true;}}else val+=ch;continue;}
    if(ch===delim){closeCell();continue;}
    if(ch==="\n"||ch==="\r"){if(ch==="\r"&&raw[i+1]==="\n")i++;closeRow();continue;}
    if(ch==='"'&&val===""&&!endQuote){quote=true;continue;}
    if(endQuote){if(ch===" "||ch==="\t")continue;throw Error(`第 ${row} 行引号后的内容无法识别。`);}
    if(ch==='"')throw Error(`第 ${row} 行的引号不完整。可改用粘贴表格。`);
    val+=ch;
  }
  if(quote)throw Error("有一个带引号的单元格没有结束，请检查表格。");
  closeRow();
  if(all.length<2)throw Error(versioned?"这份清单没有物品可以导入。":"表格需要一行表头和至少一行物品。");
  const [head,...list]=all;
  for(let i=0;i<list.length;i++)if(list[i].length>head.length)throw Error(`第 ${positions[i+1]} 行比表头多出字段，请检查分隔符或引号。`);
  if(versioned&&list.every(r=>r.length===head.length&&r.at(-1)==="Foliorill CSV 1")){
    const unescape=v=>{
      if(!v.startsWith("'"))return v;
      const rest=v.slice(1);
      return rest.startsWith("'")||/^[=+@-]/.test(rest.trimStart())||/^[\r\n\t]/.test(rest)?rest:v;
    };
    return {positions:positions.slice(1),headers:head.slice(0,-1).map(x=>x.trim()),data:list.map(r=>r.slice(0,-1).map(unescape)),exported:true};
  }
  if(versioned)throw Error("物续笺清单的格式标记不完整。可恢复原始导出文件，或删除「清单格式」列后作为普通表格导入。");
  return {positions:positions.slice(1),headers:head.map(x=>x.trim()),data:list,exported:false};
}
const textMax={name:160,category:48,brand:120,model:160,merchant:200,notes:8000,serial:180};
const currencyNames={"RMB":"CNY","人民币":"CNY","美元":"USD","欧元":"EUR","港币":"HKD","日元":"JPY","英镑":"GBP"};
export function normalizeRow(raw){
  const value={},errors=[];
  for(const [key,label] of fields){
    let v=String(raw[key]??"").replace(/\r\n?/g,"\n").trim();if(!v)continue;
    if(["purchased_on","return_until","warranty_until"].includes(key)){
      const match=/^(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?$/.exec(v);
      if(!match){errors.push(label+"需明确到年月日");continue;}
      const [,ys,ms,ds]=match,y=+ys,m=+ms,d=+ds,dt=new Date(Date.UTC(y,m-1,d));
      if(y<1900||y>9998||dt.getUTCFullYear()!==y||dt.getUTCMonth()!==m-1||dt.getUTCDate()!==d){errors.push(label+"不是有效日期");continue;}
      v=ys+"-"+ms.padStart(2,"0")+"-"+ds.padStart(2,"0");
    }else if(key==="archived_at"){
      // Round-trip the exact UTC timestamp; never infer retirement from a local date.
      const iso=/^([0-9]{4})-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z$/.exec(v);
      const dt=new Date(v);
      if(!iso||+iso[1]<1900||+iso[1]>9998||!Number.isFinite(dt.getTime())||dt.toISOString()!==v){errors.push("归档时间需为完整 UTC 时间，例如 2026-12-01T08:00:00.000Z；未归档请留空");continue;}
    }else if(key==="currency"){
      v=v.toUpperCase();v=Object.hasOwn(currencyNames,v)?currencyNames[v]:v;
      if(!supportedCurrencies.has(v))errors.push("币种不受支持，请使用 CNY、USD 等货币代码");
    }else if(key==="price"){
      if(/^\d{1,3}(,\d{3})+(\.\d{1,4})?$/.test(v))v=v.replaceAll(",","");
      if(!/^\d{1,12}(\.\d{1,4})?$/.test(v))errors.push("实付金额需为非负数字，不含货币符号");
    }else{
      if([...v].length>textMax[key]||/[\x00-\x08\x0b-\x1f\x7f]/.test(v)||(key!=="notes"&&/[\n\t]/.test(v)))errors.push(label+"过长或含不支持字符");
    }
    value[key]=v;
  }
  if(!value.name)errors.unshift("缺少物品名称");
  if(value.purchased_on&&[value.return_until,value.warranty_until].some(v=>v&&v<value.purchased_on))errors.push("截止日早于购买日");
  return {value,errors};
}
export function signature(v){return JSON.stringify(["name","brand","model","purchased_on"].map(k=>fold(v[k])));}
export function prepareRows(data,mapping,positions){
  return data.map((cells,i)=>{const raw={};mapping.forEach((key,col)=>{if(key)raw[key]=cells[col]??"";});return {num:positions?.[i]??i+2,raw,...normalizeRow(raw),selected:true,manual:false};});
}
// Compare complete labels within this sheet. Existing inventory summaries omit
// serial numbers, so matching a library entry still requires manual review.
const serialKey=v=>String(v??"").trim().normalize("NFKC").replace(/[ ‐‑‒–—-]/g,"").toUpperCase();
export function markDuplicates(records,existing){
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
    r.similar=already.has(k)?"档案内已有相似物品":hit!=null&&hit!==r.num?`与第 ${hit} 行相似`:"";
    if(!r.manual)r.selected=!r.similar&&!r.errors.length;
  }
}
export const template=()=> "\uFEFF"+fields.map(([,label])=>label).join(",")+"\r\n";

export function splitBatches(records){
  const out=[];let current=[],bytes=128;
  for(const r of records){
    const len=new TextEncoder().encode(JSON.stringify(r.value)).length+1;
    if(len+128>125*1024)throw Error("有一行资料过长，请缩短备注再导入。");
    if(current.length&&(current.length>=100||bytes+len>125*1024)){out.push(current);current=[];bytes=128;}
    current.push(r);bytes+=len;
  }
  if(current.length)out.push(current);return out;
}
