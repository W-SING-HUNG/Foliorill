import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {createHash} from "node:crypto";
import {crc32} from "node:zlib";
import {originalEnvelope} from "../web/portable-values.js";

const fixtures=JSON.parse(readFileSync(new URL("./portable-original-fixtures.json",import.meta.url),"utf8")).images;
const tail=Buffer.from("synthetic historical notesÿÙ\x00IEND\x00RIFFWEBP","latin1");
const bytes=row=>Buffer.from(row.bytes_base64,"base64");
test("real common image encodings and historical tails",()=>{
  for(const row of fixtures){
    const data=bytes(row);
    assert.equal(createHash("sha256").update(data).digest("hex"),row.sha256,row.name);
    assert.equal(originalEnvelope(data,row.mime),data.length,row.name);
    assert.equal(originalEnvelope(Buffer.concat([data,tail]),row.mime),data.length,row.name+" historical tail");
    assert.equal(originalEnvelope(data.subarray(0,data.length-2),row.mime),null,row.name+" truncated");
  }
});
test("reject corrupt envelopes, oversize dimensions and wrong MIME",()=>{
  const get=name=>bytes(fixtures.find(r=>r.name===name));
  const corrupted=get("png-rgb-metadata.png");corrupted[29]^=1;
  assert.equal(originalEnvelope(corrupted,"image/png"),null);
  const oversized=get("png-rgb-metadata.png");oversized.writeUInt32BE(100000,16);oversized.writeUInt32BE(100000,20);
  oversized.writeUInt32BE(crc32(oversized.subarray(12,29)),29);
  assert.equal(originalEnvelope(oversized,"image/png"),null);
  assert.equal(originalEnvelope(Buffer.from("ffd86e6f7420616e20696d616765ffd9","hex"),"image/jpeg"),null);
  assert.equal(originalEnvelope(get("jpeg-baseline.jpg"),"image/png"),null);
  assert.equal(originalEnvelope(get("webp-lossy.webp"),"image/jpeg"),null);
  assert.equal(originalEnvelope(new Uint8Array(0),"image/png"),null);
});
