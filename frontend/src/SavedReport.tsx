import {useMemo} from 'react'
import {ArrowLeft} from 'lucide-react'
import {ReportPreview} from './Report'
import {groupEvidence,type Span} from './reviewEvidence'
import {decisionNames,rowAt,severityNames,type Citation} from './reviewRisks'
import {useReport,type ReportData,type ReportRisk} from './reportApi'
import {ReportBody,ReportPaper,useReportPages,type ReportBlock,type ReportSection} from './reportPagination'

const sides={party_a:'甲方',party_b:'乙方',neutral:'中立',both:'双方'}
const types={sale:'买卖合同',service:'服务合同',lease:'租赁合同',other:'其他合同'}
const workflowNames:Record<string,string>={completed:'审查完成',partial:'审查部分完成',failed:'审查失败',cancelled:'审查已取消'}
const verificationNames={verified:'已核验',pending_review:'待复核',unverified:'未核验'}
const when=(date:string)=>new Date(date).toLocaleString('zh-CN',{hour12:false,timeZoneName:'short'})
const paragraph=(text:string):ReportBlock=>({text,render:value=><p>{value}</p>})
const subtitle=(text:string):ReportBlock=>({content:<h3>{text}</h3>})

function sectionsFor(data:ReportData):ReportSection[]{
 const {review,workflow_status,extraction,risks,enhancement,drafts}=data
 const {parsed:{segments}}=review
 const result=risks.status==='available'?risks:null
 const sorted=[...(result?.risks??[])].sort((a,b)=>b.points-a.points)
 const location=({start,end}:Pick<Span,'start'|'end'>,includeChapter=true)=>{
  const segment=segments[rowAt(segments,start)]
  const anchor=segment?.page!=null?`第${segment.page}页`:segment?.paragraph!=null?`第${segment.paragraph}段`:''
  const chapter=segment?.chapter
  return [anchor,includeChapter&&chapter&&chapter.length<=100?chapter:null,`原文第 ${start+1}–${end} 字符`].filter(Boolean).join(' · ')
 }
 const distribution={high:0,medium:0,low:0}
 for(const risk of sorted)distribution[risk.severity]++
 const summary:ReportSection={title:'审查摘要',heading:review.filename,blocks:[
  paragraph(`建立时间 ${when(review.created_at)}`),
  paragraph(`${types[review.contract_type]}　·　${sides[review.stance]}视角　·　${workflowNames[workflow_status??'']??'历史审查记录'}`),
  subtitle('签约主体'),
  ...review.parties.map((party,i)=>paragraph(`${i?'乙方':'甲方'}　${party}${review.party_roles?.[i]?'（'+review.party_roles[i]+'）':''}`)),
  subtitle('分析覆盖范围'),
  paragraph(extraction.status==='available'?'已抽取条款要素和关键条款。':extraction.message),
  paragraph(result
   ?[
     (result.rule_coverage??result.coverage)==='full'?'已执行适用的本地规则。':'本地规则部分覆盖。',
     result.rule_version?'规则版本 '+result.rule_version+'。':'',
     result.rule_message??result.message,
    ].filter(Boolean).join(' ')
   :risks.status!=='available'?risks.message:''),
  paragraph(review.cloud_enabled
   ?enhancement||'已开启云端增强，当前无语义审查与依据核验结果。'
   :'本地模式。未执行云端语义审查、依据检索与核验。'),
  {content:<div className="summary"><strong>{result?`${result.score} / 100`:'—'}</strong>
   　综合风险指数{result&&`　 ·　 待处理 ${result.pending_count} 项`}</div>},
  paragraph('高风险每项 32 分，中风险 16 分，低风险 6 分，上限 100 分。指数用于安排审查优先级。'),
  subtitle('风险分布与处理顺序'),
  paragraph(result
   ?(Object.keys(distribution) as Array<keyof typeof distribution>)
     .map(level=>`${severityNames[level]}风险 ${distribution[level]} 项`).join('　　 ')
   :'当前无风险分布数据。'),
  ...sorted.map((risk):ReportBlock=>({text:risk.title,render:text=><div className="bar">{text}<span>{severityNames[risk.severity]}风险　 /　{decisionNames[risk.state]}</span></div>})),
 ]}
 if(result&&!sorted.length)summary.blocks.push(paragraph('在本次审查覆盖范围内未发现风险点。'))
 const elements=groupEvidence(extraction,segments).sort((a,b)=>a.start-b.start||a.end-b.end)
 const table:ReportSection={title:'关键条款',table:elements.length>0,blocks:elements.length
  ?elements.map(item=>{
   // 规范值可能与整段原文等长，和原文使用同一个可分页字段。
   const longDetail=Array.from(item.detail).length>100
   const text=longDetail?`规范值及来源　${item.detail}\n原文　${item.text}`:item.text
   return {text,render:value=><tr><td>{location(item,false)}</td>
    <td>{item.name}{!longDetail&&<><br/>{item.detail}</>}</td><td>{value}</td></tr>}
  })
  :[paragraph(extraction.status==='available'?'本次审查未抽取到条款要素或关键条款。':extraction.message)]}
 function citationBlocks(citations:Citation[]){
  return citations.flatMap(citation=>[
   paragraph([citation.title,citation.clause_anchor,citation.category,citation.version,
    citation.source.publisher,citation.source.title].filter(Boolean).join(' · ')),
   paragraph(citation.quote),
   ...(citation.applicable_conditions?[paragraph(`适用条件　${citation.applicable_conditions}`)]:[]),
   paragraph(`来源　${citation.source.url??citation.source.snapshot}`),
  ])
 }
 function riskSection(risk:ReportRisk):ReportSection{
  const draft=drafts[risk.id]
  const adopted=risk.state==='adopted'?risk.adoption:null
  const suggestion=adopted?.suggestion??draft?.suggestion??risk.suggestion
  const details=adopted??draft
  const blocks:ReportBlock[]=[
   paragraph(`${severityNames[risk.severity]}风险 · ${risk.points} 分　·　影响${sides[risk.party]}　·　${decisionNames[risk.state]}`),
   subtitle('合同原文'),
   paragraph(risk.location.kind==='excerpt'?location(risk.location):'缺失条款。以下为核查范围与相关原文，供回查。'),
  ]
  const seen=new Set<string>()
  for(const {evidence} of risk.sources){
   if(evidence.kind==='missing'){
    const range=location(evidence.scope)
    if(!seen.has(range))blocks.push(paragraph(`核查范围　${range}`))
    seen.add(range)
   }
   for(const anchor of evidence.anchors){
    const key=anchor.start+'-'+anchor.end
    if(seen.has(key))continue
    seen.add(key)
    blocks.push(paragraph(location(anchor)),{text:anchor.text,render:text=><div className="old">{text}</div>})
   }
  }
  blocks.push(subtitle('风险解释'),...risk.sources.map(source=>paragraph(source.title+'　·　'+source.trigger)))
  blocks.push(subtitle('依据与来源'))
  for(const source of risk.sources){
   const {verification}=source
   blocks.push(paragraph([source.source,source.rule_id??source.source_id,source.title].filter(Boolean).join(' · ')))
   if(!verification){
    blocks.push(paragraph('依据为本地规则与合同原文，未核验外部依据。'))
    continue
   }
   blocks.push(paragraph(verificationNames[verification.status]+'　'+verification.note),...citationBlocks(verification.citations))
  }
  if(adopted&&risk.adoption)blocks.push(paragraph(`采纳时间　${when(risk.adoption.adopted_at)}`))
  blocks.push(subtitle(adopted?'已采纳的建议':'备选表述（未采纳）'))
  if(suggestion){
   blocks.push(
    paragraph(location(suggestion)),
    {text:suggestion.text,render:text=><div className="old"><del>{text}</del></div>},
    {text:suggestion.replacement,render:text=><div className="new"><ins>{text}</ins></div>},
   )
   if(details?.source)blocks.push(paragraph(`建议来源　${details.source}`))
   if(details?.reason)blocks.push(paragraph(`修改原因　${details.reason}`))
   if(details?.impact)blocks.push(paragraph(`潜在影响　${details.impact}`))
   if(details?.basis)blocks.push(paragraph(details.basis.note),...citationBlocks(details.basis.citations))
  }else blocks.push(paragraph('当前无已保存的修改建议。'))
  return {title:risk.title,blocks}
 }
 return [summary,table,...sorted.map(riskSection)]
}

function ReadyReport({data,back}:{data:ReportData,back:()=>void}){
 const sections=useMemo(()=>sectionsFor(data),[data])
 const {templates,pages}=useReportPages(sections)
 const number='QH-'+data.review.id
 return <>
  <div className="reportMeasure" ref={templates} aria-hidden="true">
   <ReportPaper number={number} heading=""><ReportBody blocks={[]}/></ReportPaper>
   {sections.map((section,i)=><div key={i}><ReportBody blocks={section.blocks} table={section.table}/></div>)}
  </div>
  {pages.length>0&&<ReportPreview titles={pages.map(page=>page.label)} back={back}>{(active,zoom)=>
   pages.map((page,i)=><ReportPaper key={i} heading={page.heading!} number={number}
    active={active===i} zoom={zoom} footer={`${i+1} / ${pages.length}`}>
    <ReportBody blocks={page.blocks} table={page.table}/>
   </ReportPaper>)
  }</ReportPreview>}
 </>
}

export function SavedReport({id,back}:{id:string,back:()=>void}){
 const {data,error,retry}=useReport(id)
 if(data?.status==='available')return <ReadyReport data={data} back={back}/>
 return <div className="report"><div className="sheet">
  <button className="link" onClick={back}><ArrowLeft size={16}/>返回审查</button>
  <h2>报告预览</h2>
  <p role={error?'alert':'status'}>{error||data?.message||'正在读取审查报告…'}</p>
  {(error||data)&&<button onClick={retry}>{data?.status==='pending'?'刷新':'重试'}</button>}
 </div></div>
}
