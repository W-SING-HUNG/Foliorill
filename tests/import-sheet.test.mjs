import {test} from "node:test";
import assert from "node:assert/strict";
import {autoMap,parseSheet,normalizeRow,prepareRows,markDuplicates,template} from "../web/import-core.js";
test("quoted comma, escaped quotes, newline and BOM; no external identifiers mapped",()=>{
  const v=parseSheet('\uFEFF物品名称,实付金额,备注,购买日期,额外列\r\n"杯子,青",23.00,"刻字""A""\n礼物",2026/12/1,x\r\n');
  const m=autoMap(v.headers);assert.deepEqual(m,["name","price","notes","purchased_on",""]);
  const r=prepareRows(v.data,m)[0];assert.deepEqual(r.errors,[]);assert.equal(r.value.purchased_on,"2026-12-01");
  assert.equal(r.value.name,"杯子,青");assert.equal(r.value.notes,'刻字"A"\n礼物');
  assert.equal(autoMap(["物品名称","商品名称","订单金额","实付金额"])[2],"");
  assert.ok(template().startsWith("\uFEFF物品名称,"));
  assert.deepEqual(autoMap(["退货截止","保修截止"]),["return_until","warranty_until"]);
});
test("clipboard TSV, quoted tab and period, date sanity and duplicate hints",()=>{
  const v=parseSheet('品名\t购买日期\t实付金额\t备注\n台灯\t2026年2月28日\t1,299.00\t"一\t二"\n台灯\t2026-02-28\t45\t一\n椅子\t2026-02-29\t¥99\t二');
  const r=prepareRows(v.data,autoMap(v.headers));markDuplicates(r,[]);
  assert.equal(r[0].value.price,"1299.00");assert.equal(r[0].selected,true);
  assert.match(r[1].similar,/第 2 行/);assert.equal(r[1].selected,false);assert.equal(r[2].errors.length,2);assert.equal(r[2].selected,false);
  markDuplicates(r,[r[0].value]);assert.match(r[0].similar,/档案内/);
  r[0].manual=true;r[0].selected=true;markDuplicates(r,[r[0].value]);assert.equal(r[0].selected,true);
});
test("unambiguous date fields, size/count limits, malformed rows",()=>{
  assert.throws(()=>parseSheet('物品名称,备注\n"未闭合,x'),/引号/);
  assert.throws(()=>parseSheet('物品名称\n椅子,椅背'),/多出/);
  assert.throws(()=>parseSheet('物品名称\n'+'x\n'.repeat(101)),/100/);
  assert.throws(()=>parseSheet('物品名称\n'+'a'.repeat(300000)),/256/);
  assert.equal(normalizeRow({name:"a",purchased_on:"03/04/26"}).errors.length,1);
  assert.equal(normalizeRow({name:"a",purchased_on:"2026-2-2",warranty_until:"2026-02-01"}).errors.length,1);
});

test("migration sheets paginate by item count and bytes, retain protected punctuation, and leave ordinary input untouched",async()=>{
  const {fields,splitBatches}=await import("../web/import-core.js");
  const header=fields.map(x=>x[1]).concat("清单格式").join(",");
  const rows=Array.from({length:121},(_,i)=>["item"+i,"","''literal","'+code","","","","","","","00012",'"第一行,\n""二"""',"","Foliorill CSV 1"].join(","));
  const data=parseSheet("\uFEFF"+header+"\r\n"+rows.join("\r\n"));
  assert.ok(data.exported);const parsed=prepareRows(data.data,autoMap(data.headers));
  assert.deepEqual(parsed[0].errors,[]);assert.equal(parsed[0].value.brand,"'literal");
  assert.equal(parsed[0].value.notes,'第一行,\n"二"');assert.equal(parsed[0].value.serial,'00012');
  assert.equal(parsed[0].value.model,'+code');assert.deepEqual(splitBatches(parsed).map(x=>x.length),[100,21]);
  const large=splitBatches(parsed.map(r=>({value:{...r.value,notes:"字".repeat(8000)}})));
  assert.ok(large.length>2);
  assert.ok(large.every(g=>new TextEncoder().encode(JSON.stringify({import_id:"a".repeat(32),rows:g.map(r=>r.value)})).length<=125*1024));
  assert.equal(parseSheet("物品名称\n'=literal").data[0][0],"'=literal");
  assert.throws(()=>parseSheet(header+"\r\n"),/没有物品/);
  assert.throws(()=>parseSheet(header+"\r\n"+rows[0].replace("Foliorill CSV 1","unknown")),/格式标记/);
  assert.throws(()=>parseSheet(header+"\n"+Array(1001).fill(rows[0]).join("\n")),/1000/);
});

test("both legacy and lifecycle migration sheets preserve fields, lifecycle status, and limits",async()=>{
  const {fields,splitBatches}=await import("../web/import-core.js");
  const headers=fields.map(x=>x[1]);
  const stamp="2026-12-27T10:15:30.042Z";
  for(const old of [true,false]){
    const cols=old?headers.filter(h=>h!=="归档时间"):headers;
    const row=["普通物品","摄影","'=真实品牌","+型号","2025-03-02","","2027-01-01","门店","CNY","20.01","000018","''备注",...(old?[]:[stamp]),"Foliorill CSV 1"];
    row[3]="'"+row[3];
    const sheet=parseSheet(cols.concat("清单格式").join(",")+"\n"+Array(121).fill(row.join(",")).join("\n"));
    assert.ok(sheet.exported);
    const parsed=prepareRows(sheet.data,autoMap(sheet.headers));
    assert.equal(parsed[0].errors.length,0);
    assert.equal(parsed[0].value.archived_at,old?undefined:stamp);
    assert.equal(parsed[0].value.serial,"000018");
    assert.equal(parsed[0].value.brand,"=真实品牌");
    assert.equal(parsed[0].value.model,"+型号");
    assert.equal(parsed[0].value.notes,"'备注");
    assert.deepEqual(splitBatches(parsed).map(b=>b.length),[100,21]);
    assert.throws(()=>parseSheet(cols.concat("清单格式").join(",")+"\n"+row.slice(0,-1).concat("unknown").join(",")),/格式标记/);
  }
  assert.deepEqual(autoMap(["物品名称","归档时间","archived_at"]),["name","archived_at",""]);
  const pasted=parseSheet("物品名称,archived_at\n原件,"+stamp+"\n现用,");
  const list=prepareRows(pasted.data,autoMap(pasted.headers));
  assert.deepEqual(list.map(r=>r.errors),[[],[]]);
  assert.equal(list[0].value.archived_at,stamp);assert.equal(list[1].value.archived_at,undefined);
  for(const v of ["2026-12-27","2026-12-27 10:15:30","2026-12-27T10:15:30.042+08:00","2026-02-29T00:00:00.000Z","2026-12-27T24:00:00.000Z","1899-12-27T00:00:00.000Z","9999-12-27T00:00:00.000Z"]) {
    const r=normalizeRow({name:"x",archived_at:v});assert.equal(r.errors.length,1,v);assert.equal(r.value.archived_at,undefined);
  }
  const stampEdge=normalizeRow({name:"x",archived_at:"2024-02-29T23:59:59.999Z"});
  assert.deepEqual(stampEdge.errors,[]);
});

test("same-day identical models with different complete serial labels remain selected",()=>{
  const raw="物品名称,品牌,型号,购买日期,序列号\n"+["AA-01588","BB-01588","ＢＢ‐０１５８８","","CC-01588"].map(v=>`投影仪,林间,X1,2025-06-09,${v}`).join("\n");
  const sheet=parseSheet(raw),rows=prepareRows(sheet.data,autoMap(sheet.headers));
  markDuplicates(rows,[]);
  assert.deepEqual(rows.map(r=>[r.selected,r.similar]),[[true,""],[true,""],[false,"与第 3 行相似"],[false,"与第 2 行相似"],[true,""]]);
  rows[1].manual=true;rows[1].selected=false;rows[2].manual=true;rows[2].selected=true;
  markDuplicates(rows,[]);
  assert.deepEqual(rows.map(r=>r.selected),[true,false,true,false,true]);
  markDuplicates(rows,[{...rows[0].value,serial:undefined}]);
  assert.ok(rows.every(r=>r.similar==="档案内已有相似物品"));
  const missingFirst=prepareRows([["物品",""],["物品","A-3"],["物品","B-3"]],["name","serial"]);
  markDuplicates(missingFirst,[]);assert.deepEqual(missingFirst.map(r=>r.selected),[false,true,true]);
  assert.equal(missingFirst[0].similar,"与第 3 行相似");
  const bad=prepareRows([["灯","invalid","SN-22"],["灯","","SN22"]],["name","price","serial"]);
  markDuplicates(bad,[]);assert.deepEqual(bad.map(r=>r.selected),[false,true]);
});

test("review uses spreadsheet row numbers across empty rows and line breaks within a cell",()=>{
  const sheet=parseSheet('物品名称,备注\r\n\r\n灯,"第一行\n第二行"\n,\n灯,备用');
  assert.deepEqual(sheet.positions,[3,5]);
  const rows=prepareRows(sheet.data,autoMap(sheet.headers),sheet.positions);
  markDuplicates(rows,[]); assert.equal(rows[1].similarRow,3);
  assert.throws(()=>parseSheet("物品名称,备注\n\n灯,备注,多出字段"),/第 3 行/);
});

test("currency previews match the application's accepted codes and aliases without guessing",()=>{
  for(const v of ["rmb","CNY","人民币"])assert.deepEqual(normalizeRow({name:"杯",currency:v}),{value:{name:"杯",currency:"CNY"},errors:[]});
  for(const v of ["NQQ","XXX","$","元"])assert.equal(normalizeRow({name:"杯",currency:v}).errors.length,1);
  for(const v of ["usn","jpy","eur"])assert.equal(normalizeRow({name:"杯",currency:v}).errors.length,0);
});

test("trusted inventory CSV reverses protection for every historical edge whitespace without changing ordinary cells",async()=>{
  const {spreadsheetFormulaRisk}=await import("../web/portable-values.js");
  const {fields}=await import("../web/import-core.js");
  const edges=[..."\t\n\v\f\r\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"];
  assert.equal(new Set(edges).size,30);
  const values=edges.flatMap(edge=>["=","+","-","@"].map(operator=>edge+operator+"1+1"));
  const row=cells=>cells.map(v=>'"'+v.replaceAll('"','""')+'"').join(",");
  const header=fields.map(x=>x[1]).concat("清单格式");
  const rows=values.map((v,n)=>{
    assert(spreadsheetFormulaRisk(v));assert(!spreadsheetFormulaRisk("plain"+v));
    const cells=Array(header.length).fill("");
    cells[0]="Sample "+n;cells[2]="'"+v;cells[3]="''"+v;cells[cells.length-1]="Foliorill CSV 1";
    return row(cells);
  });
  const sheet=parseSheet("\uFEFF"+row(header)+"\r\n"+rows.join("\r\n"));
  assert(sheet.exported);assert.equal(sheet.data.length,values.length);
  for(const [n,v] of values.entries()){
    // This checks parsing only: historical values are not promised admission by a new ordinary import.
    assert.equal(sheet.data[n][2],v);assert.equal(sheet.data[n][3],"'"+v);
  }
  // Legacy versioned exports without a protection marker remain exactly as they were.
  const old=Array(header.length).fill("");old[0]="Old item";old[2]="\ufeff=1+1";old[3]="\x85@value";old[old.length-1]="Foliorill CSV 1";
  assert.deepEqual(parseSheet(row(header)+"\r\n"+row(old)).data[0].slice(2,4),old.slice(2,4));
  for(const v of ["'\ufeff=1+1","'\x85@value","''literal","'=literal"]){
    const ordinary=parseSheet(row(["name","brand"])+"\r\n"+row(["Item",v]));
    assert(!ordinary.exported);assert.equal(ordinary.data[0][1],v);
  }
});
