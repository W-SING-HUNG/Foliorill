import { test } from 'node:test';
import assert from 'node:assert/strict';
import { matchingRecords, recordSearchState, RECORD_PAGE_SIZE, canonicalRecordKind, recordKindLabel } from '../web/event-search-core.js';

test('long history search supports mixed terms, dates, case and original private notes',()=>{
  const records=[
    {id:'a',title:'Inspection',date:'2026-01-04',kind:'年度检查',notes:'维修编号 D-621-04'},
    {id:'b',title:'清洁',date:'2025-12-24',kind:'保养',notes:'D-621-04'},
    {id:'c',title:'小修',date:'2026-03-14',kind:'维修'},
  ];
  const find=(query,kind='')=>matchingRecords(records,{query,kind}).map(record=>record.id);
  assert.deepEqual(find('ｄ-６２１-０４ 2026.01'),['a']);
  assert.deepEqual(find('inspection 2026/01/04'),['a']);
  assert.deepEqual(find('D-621-04','保养'),['b']);
  assert.deepEqual(find('   '),['a','b','c']);
  assert.deepEqual(find('日常检查'),[]);
  assert.equal(RECORD_PAGE_SIZE,8);
  assert.notEqual(recordSearchState(),recordSearchState());
});

test('an exact older title precedes incidental matches of words in dates',()=>{
  const records=[
    {id:"recent",title:"镜头维护 11",date:"2026-12-10"},
    {id:"other",title:"镜头维护 50",date:"2026-10-01"},
    {id:"exact",title:"镜头维护 1",date:"2026-01-01"},
  ];
  assert.deepEqual(matchingRecords(records,{query:"镜头维护 1"}).map(r=>r.id),["exact","recent","other"]);
  assert.deepEqual(matchingRecords(records).map(r=>r.id),["recent","other","exact"]);
});

test("legacy and current system kinds are bilingual search aliases, while custom text remains original",()=>{
  const records=[
    {id:"zh",kind:"维修",date:"2026-11-22",title:"更换快门"},
    {id:"en",kind:"Repair",date:"2026-11-21",title:"Cable"},
    {id:"custom",kind:"Repair follow-up",date:"2026-11-22",title:"User category"}
  ];
  assert.deepEqual(matchingRecords(records,{kind:"Repair"}).map(r=>r.id),["zh","en"]);
  assert.deepEqual(matchingRecords(records,{query:"维修"}).map(r=>r.id),["zh","en"]);
  assert.deepEqual(matchingRecords(records,{query:"Nov 22"}).map(r=>r.id),["zh","custom"]);
  assert.equal(records[1].kind,"Repair");
  assert.equal(records[2].kind,"Repair follow-up");
});

test("fixed machine aliases never depend on translated labels",()=>{
  for(const [alias,raw] of Object.entries({Purchase:"购入",Maintenance:"保养",Repair:"维修",Service:"售后",Handoff:"转手",Other:"其他",Record:"记录"})){
    assert.equal(canonicalRecordKind(alias),raw);
    assert.equal(recordKindLabel(raw,"en"),alias);
    assert.equal(recordKindLabel(alias,"zh-CN"),raw);
  }
  for(const raw of ["Transfer","maintenance","维护","Repair follow-up"]){
    assert.equal(canonicalRecordKind(raw),raw);
    assert.equal(recordKindLabel(raw,"en"),raw);
    assert.equal(recordKindLabel(raw,"zh-CN"),raw);
  }
});
