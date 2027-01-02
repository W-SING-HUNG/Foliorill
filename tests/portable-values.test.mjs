import assert from "node:assert/strict";
import test from "node:test";
import {crc32} from "node:zlib";
import {canonicalText,canonicalTextValid,historicalText,exactTextRequired,historicalFilename,exactFilenameRequired,normalizeFilename,ordinaryFilename,stagedFilename,originalEnvelope,spreadsheetFormulaRisk} from "../web/portable-values.js";

test("portable normalization preserves historical scalar boundaries and identifies old target risks",()=>{
  for(const v of ["A\u0897\u0323","Ạ\u0897","x\u0378\u0301","🫩"]){
    assert.equal(canonicalText(v),v);assert(historicalText(v,160,false,true));assert(canonicalTextValid(v,160,false,true));assert(exactTextRequired(v));
  }
  assert.equal(canonicalText("\ufeffCafe\u0301\x85"),"Café");
  assert(!historicalText("Cafe\u0301",160,false,true));
  assert(historicalText("\ufeff",160,false,true));assert(historicalText("\x85",160,false,true));
  assert(exactTextRequired("\ufeff"));assert(exactTextRequired("a\x85b"));
  assert.equal(canonicalText("👩\u200d🔧"),"👩\u200d🔧");assert(!exactTextRequired("👩\u200d🔧"));
  for(const v of ["Repair-🫩.png","a\u0301.png","a\u2028b\u2029c.png","\xa0.png"]){
    assert(historicalFilename(v));assert(exactFilenameRequired(v));
  }
  for(const v of ["X\u0378.png","X\ufeff.png","X\u202e.png","X\ue000.png","X\ud800.png","../x.png","CON.png"])assert(!historicalFilename(v));
  assert.equal(normalizeFilename("A\u0897\u0323.png"),"A\u0897\u0323.png");
  for(const lead of [""," ","\ufeff","\x85","\u2028","\x1c","\u202f","\t"])for(const prefix of ["=","+","-","@"])assert(spreadsheetFormulaRisk(lead+prefix+"1"));
  for(const original of ["safe","'literal","\ufeffsafe","\x85safe","中"])assert(!spreadsheetFormulaRisk(original));
});

test("PNG CRC and envelope agree with independent libz across chunk sizes and offsets",()=>{
  const base=Buffer.from("iVBORw0KGgoAAAANSUhEUgAAABIAAAAVCAIAAADEqSm4AAAAHElEQVR4nGPUTahmIB0wkaFnVNuotlFto9rQAQAIRwEyaXJGCQAAAABJRU5ErkJggg==","base64");
  let state=0x825a381b;
  const random=()=>{state=(Math.imul(state,1664525)+1013904223)>>>0;return state>>>24;};
  function chunk(length){
    const out=Buffer.alloc(length+12);out.writeUInt32BE(length,0);out.write("raNd",4,"ascii");
    for(let i=8;i<8+length;i++)out[i]=random();
    out.writeUInt32BE(crc32(out.subarray(4,out.length-4)),out.length-4);
    return out;
  }
  for(let i=0;i<1000;i++){
    const a=chunk(i%17),b=chunk((i*137)%4096),image=Buffer.concat([base.subarray(0,33),a,b,base.subarray(33)]);
    assert.equal(originalEnvelope(image,"image/png"),image.length,"valid sequence "+i);
    const tail=Buffer.concat([image,Buffer.from([0,0,0,0,73,69,78,68,0,0,0,0])]);
    assert.equal(originalEnvelope(tail,"image/png"),image.length,"first complete envelope "+i);
    const bad=Buffer.from(image);bad[33+a.length+b.length-1]^=1;
    assert.equal(originalEnvelope(bad,"image/png"),null,"wrong CRC "+i);
  }
});

test("ordinary saved-name projection shares upload rules without changing historical names",()=>{
  const pairs=[
    ["Cafe\u0301.PDF","Café.pdf"],[" Service.pdf ...","Service.pdf"],
    ["a?b.Pdf","a_b.pdf"],["one\\two/CON.PDF","_CON.pdf"],
    ["保".repeat(66)+"A.pdf","保".repeat(65)+".pdf"],
    ["A\u0897\u0323.PNG","A\u0897\u0323.png"],
    ["repair\u202E.pdf","repair.pdf"],
    ["... .pdf",null],["a.txt",null],[".pdf",null],
  ];
  for(const [original,name] of pairs)assert.equal(ordinaryFilename(original),name,original);
  assert.equal(stagedFilename('a"b.pdf'),'a%22b.pdf');
  assert.equal(stagedFilename('a\r\nb.pdf'),'a%0D%0Ab.pdf');
  assert(historicalFilename("Cafe\u0301.pdf"));
});
