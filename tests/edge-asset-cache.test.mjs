import { strict as assert } from 'node:assert';
import { createHash } from 'node:crypto';
import { test } from 'node:test';
import site from '../edge/index.mjs';

const base='https://foliorill.example';
const fetchAsset=(path,method='GET',headers={})=>site.fetch(new Request(base+path,{method,headers}),{});
test('repeat visits validate presentation assets without fetching the bytes again',async()=>{
  for(const path of ['/assets/mark.svg','/assets/design.css','/assets/motion-runtime.js']){
    const r=await fetchAsset(path),bytes=Buffer.from(await r.arrayBuffer()),tag=r.headers.get('etag');
    assert.equal(r.status,200); assert.equal(tag,'"'+createHash('sha256').update(bytes).digest('hex')+'"');
    assert.equal(r.headers.get('cache-control'),'no-cache');
    const head=await fetchAsset(path,'HEAD');assert.equal(head.headers.get('content-length'),String(bytes.length));
    assert.equal((await head.arrayBuffer()).byteLength,0);
    for(const condition of [tag,'W/'+tag,'"different", W/'+tag,'*']){
      const reuse=await fetchAsset(path,'GET',{'If-None-Match':condition});
      assert.equal(reuse.status,304);assert.equal((await reuse.arrayBuffer()).byteLength,0);
      assert.equal(reuse.headers.get('ETag'),tag);
    }
    assert.equal((await fetchAsset(path,'GET',{'If-None-Match':'"older-release"'})).status,200);
  }
});
test('HTML entry points and private routes remain uncached',async()=>{
  for(const path of ['/','/assets/index.html','/api/items','/does-not-exist']){
    const r=await fetchAsset(path,'GET',{'If-None-Match':'*'});
    assert.notEqual(r.status,304);assert.equal(r.headers.get('Cache-Control'),'no-store');
  }
});
