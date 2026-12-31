export const RECORD_PAGE_SIZE = 8;
export const recordSearchState = () => ({ query: "", kind: "", page: 0 });
const text = value => String(value ?? "").normalize("NFKC").toLowerCase().replace(/\s+/gu," ").trim();
export const eventKind = record => record.kind || "记录";

export function matchingRecords(records, {query="",kind=""}={}) {
  const terms=text(query).trim().split(/\s+/u).filter(Boolean);
  const phrase=terms.join(" "),matches=[];
  for (const record of records) {
    if (kind && eventKind(record)!==kind) continue;
    const day=String(record.date ?? "");
    const fields=[record.title,eventKind(record),record.notes,day,
      day.replaceAll("-","."),day.replaceAll("-","/")].map(text);
    if (!terms.every(term => fields.some(field=>field.includes(term)))) continue;
    // A full title or phrase should precede incidental separate terms in
    // dates and notes. Equal relevance preserves the chronological order.
    const rank=!phrase ? 0 : fields[0]===phrase ? 0 :
      fields[0].includes(phrase) ? 1 : fields.slice(1).some(field=>field.includes(phrase)) ? 2 : 3;
    matches.push({record,rank});
  }
  return matches.sort((a,b)=>a.rank-b.rank).map(entry=>entry.record);
}
