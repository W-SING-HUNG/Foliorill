import {t,formatCivilDate,locale} from "./locale.js";
import recordKinds from "./record-kinds.json" with {type:"json"};
const {keys:kindKeys,aliases}=recordKinds;
export const RECORD_PAGE_SIZE = 8;
export const recordSearchState = () => ({ query: "", kind: "", page: 0 });
const text = value => String(value ?? "").normalize("NFKC").toLowerCase().replace(/\s+/gu," ").trim();
export const canonicalRecordKind=kind=>Object.hasOwn(aliases,kind)?aliases[kind]:kind||"记录";
export const eventKind=record=>canonicalRecordKind(record.kind);
export const recordKindLabel=(kind,language=locale())=>{const canonical=canonicalRecordKind(kind);return Object.hasOwn(kindKeys,canonical)?t(kindKeys[canonical],{},language):canonical;};



export function matchingRecords(records, {query="",kind=""}={}) {
  const terms=text(query).trim().split(/\s+/u).filter(Boolean);
  const phrase=terms.join(" "),matches=[],dateLabels=new Map();
  const englishDate=day=>{if(!/[a-z]/i.test(phrase))return [];if(!dateLabels.has(day))dateLabels.set(day,[formatCivilDate(day,"","en-US"),formatCivilDate(day,"","en-GB")]);return dateLabels.get(day);};
  for (const record of records) {
    if (kind && eventKind(record)!==canonicalRecordKind(kind)) continue;
    const day=String(record.date ?? "");
    const fields=[record.title,eventKind(record),record.notes,day,
      day.replaceAll("-","."),day.replaceAll("-","/"),recordKindLabel(eventKind(record),"zh-CN"),recordKindLabel(eventKind(record),"en"),...englishDate(day)].map(text);
    if (!terms.every(term => fields.some(field=>field.includes(term)))) continue;
    // A full title or phrase should precede incidental separate terms in
    // dates and notes. Equal relevance preserves the chronological order.
    const rank=!phrase ? 0 : fields[0]===phrase ? 0 :
      fields[0].includes(phrase) ? 1 : fields.slice(1).some(field=>field.includes(phrase)) ? 2 : 3;
    matches.push({record,rank});
  }
  return matches.sort((a,b)=>a.rank-b.rank).map(entry=>entry.record);
}
