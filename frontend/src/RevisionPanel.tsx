import type {ContractSegment} from './contractApi'
import {rowAt,type Citation} from './reviewRisks'
import type {RevisionDraft} from './reviewRevisions'
import {safeSourceUrl} from './safeUrl'

const basisNames={sufficient:'依据充分',pending_review:'依据待复核',insufficient:'无充分依据 · 待复核'} as const
const sourceStatusNames:Record<string,string>={verified:'已核验',pending_review:'待复核',unverified:'未核验'}

export function RevisionDraftView({draft,segments,locate}:{
 draft:RevisionDraft,segments:ContractSegment[],locate:(row:number)=>void
}){
 const {suggestion,basis}=draft
 return <section className="revisionDraft" aria-label="条款修订智能体草案">
  <h3>条款修订智能体草案</h3>
  <div className="old">原文　<del>{suggestion.text}</del></div>
  <div className="new">建议　<ins>{suggestion.replacement}</ins></div>
  <p><b>修改原因：</b>{draft.reason}</p>
  <p><b>潜在影响：</b>{draft.impact}</p>
  <p className="verification" data-status={basis.status}>
   <b>依据 · {basisNames[basis.status]}</b> · {basis.note}
  </p>
  <details>
   <summary>审查依据与来源</summary>
   <p>合同原文锚点（已回查）</p>
   {basis.contract_evidence.map(anchor=>{
    const row=rowAt(segments,anchor.start)
    return row<0?<p key={anchor.start+'-'+anchor.end}>{anchor.text}</p>:
     <button key={anchor.start+'-'+anchor.end} className="datum" onClick={()=>locate(row)}>
      <span>原文定位 ↗</span>{anchor.text}
     </button>
   })}
   {!!basis.risk_sources.length&&<p>风险来源核验：{basis.risk_sources.map(item=>
    `${item.source}${item.identifier?` ${item.identifier}`:''} · ${sourceStatusNames[item.status]??item.status}`
   ).join('；')}</p>}
   {basis.citations.length?basis.citations.map((citation:Citation)=>{
    const url=safeSourceUrl(citation.source.url)
    return <div className="citation" key={citation.item_id}>
     <p>引用依据 · {citation.title} · {citation.source.title}{citation.clause_anchor?` · ${citation.clause_anchor}`:''}</p>
     <p>{citation.quote}</p>
     {url&&<a href={url} target="_blank" rel="noreferrer">查看官方来源</a>}
    </div>
   }):<p>未检索到可回查的示范条款依据，请人工复核。</p>}
  </details>
 </section>
}
