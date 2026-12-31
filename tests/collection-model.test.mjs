import test from 'node:test';
import assert from 'node:assert/strict';
import {days,limits,best,attachmentN,eventN,scopeItems,categoryOptions,selectItems,deadlineEntries,summary,collectionFingerprint} from '../web/collection-model.js';
const today='2027-03-01';
const items=[
  {id:'a',name:'相机 F３５－Ｓ',brand:'拾光',category:'数码',merchant:'山间器物店',warranty_until:'2027-03-31',return_until:'2027-02-28',attachment_count:2,event_count:0,updated_at:'2027-01-03'},
  {id:'b',name:'耳机',brand:'听岬',category:'数码',warranty_until:'2027-03-01',attachment_count:0,updated_at:'2027-01-02'},
  {id:'c',name:'台灯',category:'家居',attachments:[],events:[{}],updated_at:'2027-01-01'},
  {id:'d',name:'旧相机',category:'数码',warranty_until:'2027-03-02',attachment_count:0,archived_at:'2027-01-01',updated_at:'2027-01-04'},
  {id:'e',name:'历史镜头',category:'数码',return_until:'2027-02-15',warranty_until:'2027-02-20',attachment_count:1,updated_at:'2027-01-05'},
];
test('civil days are deterministic across month lengths, leap days and invalid dates',()=>{
  assert.equal(days('2027-03-01',today),0);assert.equal(days('2027-03-31',today),30);
  assert.equal(days('2027-02-28',today),-1);assert.equal(days('2028-02-29','2028-03-01'),-1);
  assert.equal(days('2027-02-29',today),null);assert.equal(days('2027-01-32',today),null);
  assert.equal(days('',today),null);assert.equal(limits(items[2],today).length,0);
});
test('collection summary and filters agree about upcoming and missing receipts',()=>{
  const s=summary(items,today);assert.equal(s.active.length,4);assert.equal(s.archived,1);assert.equal(s.near,2);assert.equal(s.files,3);assert.equal(s.missing,2);assert.equal(s.upcoming.item.id,'b');
  const ids=query=>selectItems(items,query,today).map(x=>x.id);
  assert.deepEqual(ids({filter:'missing-files'}),['b','c']);
  assert.deepEqual(ids({filter:'missing-files',scope:'archived'}),['d']);
  assert.deepEqual(ids({filter:'missing-files',category:'数码'}),['b']);
  assert.deepEqual(ids({filter:'soon'}).sort(),['a','b']);assert.deepEqual(ids({filter:'none'}),['c']);
  assert.deepEqual(ids({filter:'files',query:'山间器物店 f35-s'}),['a']);
  assert.deepEqual(ids({sort:'date'}),['b','a','e','c']);
  assert.equal(best(items[4],today).date,'2027-02-20');
  assert.deepEqual(deadlineEntries(scopeItems(items),'soon',today).map(x=>x.item.id),['b','a']);
  assert.deepEqual(categoryOptions(items,'archived'),['数码']);
});
test('a list and detail of same revision have the same collection identity',()=>{
  const detail={...items[0],attachment_count:undefined,event_count:undefined,attachments:[{},{}],events:[],serial:'sensitive',notes:'private'};
  assert.equal(attachmentN(detail),2);assert.equal(eventN(detail),0);
  assert.equal(collectionFingerprint([detail]),collectionFingerprint([items[0]]));
  assert.equal(collectionFingerprint([...items].reverse()),collectionFingerprint(items));
  assert.notEqual(collectionFingerprint([{...detail,name:'新名字'}]),collectionFingerprint([detail]));
  assert.notEqual(collectionFingerprint([{...detail,attachments:[]}]),collectionFingerprint([detail]));
});
test('hundreds of same-model records remain deterministic under combined filters',()=>{
  const large=Array.from({length:1000},(_,i)=>({id:String(i),name:'摄像机 '+i,category:i%2?'数码':'实验',brand:'青砚',attachment_count:i%3,warranty_until:i%5?'2027-03-08':null,updated_at:String(i).padStart(4,'0'),archived_at:i%7===0?'2027-01-01':null}));
  const expected=large.filter((v,i)=>!v.archived_at&&v.category==='数码'&&i%3===0).reverse().map(v=>v.id);
  assert.deepEqual(selectItems(large,{category:'数码',filter:'missing-files',query:'青砚'},today).map(v=>v.id),expected);
});
