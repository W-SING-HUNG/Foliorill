import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { makeZip, csvCell, esc, simpleDoc } from '../web/showcase/files.js';

test('CSV cells quote embedded punctuation, preserve Unicode and neutralize spreadsheet formulas', () => {
  assert.equal(csvCell('左，"右"'), '"左，""右"""');
  assert.equal(csvCell(null), '""');
  for (const value of ['=25*2', ' +2', '@SUM(1)', '-2', '\tx', '\ny']) assert.equal(csvCell(value), '"\'' + value + '"');
  assert.equal(csvCell('普通记录'), '"普通记录"');
});

test('exported document treats user data as text', () => {
  assert.equal(esc(['<', '>', '"', "'", '&'].join('')), '&lt;&gt;&quot;&#39;&amp;');
  const doc = simpleDoc('A < B', '<p>' + esc('快门 & 光圈') + '</p>');
  assert.ok(doc.includes('<title>A &lt; B</title>'));
  assert.ok(doc.includes('<p>快门 &amp; 光圈</p>'));
  assert.ok(doc.includes('lang="zh-CN"'));
});

test('download is a UTF-8 ZIP with valid directory and original receipt bytes', async () => {
  const png = await readFile(new URL('../web/showcase/field35-receipt.png', import.meta.url));
  const file = makeZip([['index.html', '123456789'], ['凭证/示例收据.png', png]]);
  assert.equal(file.type, 'application/zip');
  const bytes = Buffer.from(await file.arrayBuffer());
  let cursor=0, records=[];
  while(bytes.readUInt32LE(cursor)===0x04034b50) {
    assert.equal(bytes.readUInt16LE(cursor+6), 0x0800);
    assert.equal(bytes.readUInt16LE(cursor+8),0);
    const size=bytes.readUInt32LE(cursor+18), n=bytes.readUInt16LE(cursor+26);
    const name=bytes.subarray(cursor+30,cursor+30+n).toString('utf8');
    records.push({name,crc:bytes.readUInt32LE(cursor+14),data:bytes.subarray(cursor+30+n,cursor+30+n+size),at:cursor});
    cursor+=30+n+size;
  }
  assert.equal(records.length,2);
  assert.equal(records[0].crc,0xcbf43926); // Known CRC-32 for "123456789"
  assert.equal(records[1].name,'凭证/示例收据.png');
  assert.deepEqual(records[1].data,png);
  const centralStart=cursor;
  for(const record of records){
    assert.equal(bytes.readUInt32LE(cursor),0x02014b50);
    const n=bytes.readUInt16LE(cursor+28);
    assert.equal(bytes.readUInt32LE(cursor+42),record.at);
    assert.equal(bytes.subarray(cursor+46,cursor+46+n).toString('utf8'),record.name);
    cursor+=46+n;
  }
  assert.equal(bytes.readUInt32LE(cursor),0x06054b50);
  assert.equal(bytes.readUInt16LE(cursor+10),records.length);
  assert.equal(bytes.readUInt32LE(cursor+12),cursor-centralStart);
  assert.equal(bytes.readUInt32LE(cursor+16),centralStart);
  assert.equal(cursor+22,bytes.length);
});
