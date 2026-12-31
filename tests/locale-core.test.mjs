import {test} from "node:test";
import assert from "node:assert/strict";
import {t,tn,formatCivilDate,formatAmount,normalizeLocale,timestampParts} from "../web/locale.js";
import {parseSheet,autoMap,prepareRows,localizedFields,normalizeRow} from "../web/import-core.js";
test("date-only formatting is regional and currency values retain precision",()=>{
  assert.equal(formatCivilDate("2026-03-04","","zh-CN"),"2026.03.04");
  assert.equal(formatCivilDate("2026-03-04","","en-US"),"Mar 4, 2026");
  assert.equal(formatCivilDate("2026-03-04","","en-GB"),"4 Mar 2026");
  assert.equal(formatCivilDate("2026-02-30","invalid","en-US"),"invalid");
  assert.match(formatAmount("999999999999.9999","KWD",{},"en-US"),/999,999,999,999\.9999/);
  assert.equal(normalizeLocale("en-GB"),"en");
  assert.equal(normalizeLocale("unknown"),"zh-CN");
  assert.equal(tn("app.dateCount",1,{},"en"),"1 date");
  assert.equal(tn("app.dateCount",2,{},"en"),"2 dates");
  assert.equal(t("common.close",{},"zh-CN"),"关闭");
});
test("English and Chinese exact versioned CSV recover the same formula-safe data",()=>{
  const values=["Camera","自定义类别","'=Vendor","'+model","2026-03-04","","","Seller","KRW","12.3456","00001","''note","2026-12-01T08:00:00.000Z","Foliorill CSV 1"];
  function exported(language){
    const heads=localizedFields(language).map(x=>x[1]).concat(language==="en"?"Foliorill format":"清单格式");
    const sheet=parseSheet(heads.join(",")+"\n"+values.join(","),language);
    assert.equal(sheet.exported,true);
    return prepareRows(sheet.data,autoMap(sheet.headers),sheet.positions,language)[0].value;
  }
  const english=exported("en"),chinese=exported("zh-CN");
  assert.deepEqual(english,chinese);
  assert.equal(english.brand,"=Vendor");
  assert.equal(english.model,"+model");
  assert.equal(english.notes,"'note");
  assert.equal(english.serial,"00001");
  assert.equal(english.category,"自定义类别");
  assert.equal(english.archived_at,values[12]);
  const raw=parseSheet("Item name,Brand\nCamera,'=Vendor","en");
  assert.equal(raw.exported,false);
  assert.equal(prepareRows(raw.data,autoMap(raw.headers),raw.positions,"en")[0].value.brand,"'=Vendor");
  assert.match(normalizeRow({name:"Camera",warranty_until:"03/04/26"},"en").errors[0],/year, month and day/);
});

import {selectItems,categoryOptions} from "../web/collection-model.js";
test("localized name sort changes presentation, not collection membership or values",()=>{
  const items=[{id:"1",name:"北京",category:"北京"},{id:"2",name:"Alpha",category:"Alpha"},{id:"3",name:"Ångström",category:"Ångström"},{id:"4",name:"Zulu",category:"Zulu"}];
  for(const language of ["zh-CN","en"]){
    const expected=items.slice().sort((a,b)=>a.name.localeCompare(b.name,language)).map(i=>i.id);
    const actual=selectItems(items,{sort:"name"},"2026-01-01",language);
    assert.deepEqual(actual.map(i=>i.id),expected);
    assert.deepEqual(categoryOptions(items,"active",language),items.map(i=>i.category).sort((a,b)=>a.localeCompare(b,language)));
    assert.deepEqual(actual.map(i=>i.id).sort(),["1","2","3","4"]);
  }
});

test("shared handoff time presentation preserves the instant and gives an explicit local offset",()=>{
  const before=process.env.TZ;
  try{
    process.env.TZ="Pacific/Kiritimati";
    const value="2027-01-07T13:26:00.000Z";
    const owner=timestampParts(value,"en-GB","short"),guest=timestampParts(value,"en-GB");
    assert.equal(owner.iso,guest.iso);
    assert.equal(owner.day,"8 Jan 2027");assert.equal(guest.day,"8 January 2027");
    assert.equal(owner.clock,guest.clock);assert.equal(owner.zone,"UTC+14");
    process.env.TZ="Etc/GMT+12";
    const other=timestampParts(value,"en-GB","short");
    assert.equal(other.iso,owner.iso);assert.equal(other.day,"7 Jan 2027");assert.equal(other.zone,"UTC-12");
  }finally{if(before===undefined)delete process.env.TZ;else process.env.TZ=before;}
});
