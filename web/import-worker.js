/** Keep CSV/TSV parsing and field normalization local, without blocking the interface. */
import {parseSheet,autoMap,prepareRows} from "./import-core.js";
const CHUNK=16;
async function readFile(file){
  try{return new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer());}
  catch{throw Error("请将表格另存为 UTF-8 CSV，或复制表格后直接粘贴。");}
}
self.onmessage=async({data})=>{
  try{
    if(data.operation==="parse"||data.operation==="parseFile"){
      const raw=data.operation==="parseFile"?await readFile(data.file):data.raw;
      const sheet=parseSheet(raw),mapping=autoMap(sheet.headers),total=sheet.data.length;
      self.postMessage({ok:true,kind:"header",headers:sheet.headers,exported:sheet.exported,mapping,total});
      for(let offset=0;offset<total;offset+=CHUNK){
        const part=sheet.data.slice(offset,offset+CHUNK);
        self.postMessage({ok:true,kind:"rows",offset,data:part,records:prepareRows(part,mapping,sheet.positions.slice(offset,offset+CHUNK))});
      }
      self.postMessage({ok:true,kind:"done"});
    }else if(data.operation==="map"){
      self.postMessage({ok:true,kind:"mapped",offset:data.offset,records:prepareRows(data.data,data.mapping,data.positions)});
    }else throw Error("无法识别表格处理步骤。");
  }catch(e){self.postMessage({ok:false,message:e?.message||"无法读取表格。"});}
};
