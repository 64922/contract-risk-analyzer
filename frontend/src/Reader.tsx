import {useMemo,useRef,useState,useLayoutEffect} from 'react'
import * as Dialog from '@radix-ui/react-dialog'
import {Download,Sparkles,FileSearch,Send,Check,BookOpen,X,Search} from 'lucide-react'
import {fileFormat,type ContractSegment,type SavedReview} from './contractApi'
import {groupEvidence,useEvidence,type Evidence} from './reviewEvidence'
import {decisionNames,riskAnchors,rowAt,severityNames,useRisks,type Citation,type Risk,type RiskSource} from './reviewRisks'
import {useAgents} from './reviewAgents'
import {useRevisions} from './reviewRevisions'
import {RevisionDraftView} from './RevisionPanel'
import {QaPanel} from './QaPanel'
import {safeSourceUrl} from './safeUrl'
import type {QaContractCitation} from './reviewQa'
import {contracts,stance,analyze,numeral,status,type Task} from './samples'

type Props={task:Task,selected:number,select:(i:number)=>void,edit:boolean,decide:(i:number,v:number)=>void,go:(v:string)=>void,reportAvailable:boolean,imported?:SavedReview}
export function Reader({task,selected,select,edit,decide,go,reportAvailable,imported}:Props){
 const {id,side,cloud}=task
 const demo=imported?null:analyze(task)
 const source=useMemo(()=>Array.from(imported?.body??''),[imported?.body])
 const {data:extraction,error:extractionError,retry}=useEvidence(imported?.id,source)
 const evidence=useMemo(()=>groupEvidence(extraction,imported?.parsed.segments??[]),[extraction,imported?.parsed.segments])
 const evidenceByRow=useMemo(()=>{
  const index=new Map<number,Evidence[]>()
  for(const item of evidence){
   const group=index.get(item.row)??[]
   group.push(item)
   index.set(item.row,group)
  }
  return index
 },[evidence])
 const documentRows=useMemo(()=>{
  if(!imported)return []
  return imported.parsed.segments.map(({kind,chapter,page,paragraph,original:[start,end]},i):[string,string,string,string]=>{
   const anchor=page===null?`第${paragraph??i+1}段`:`第${page}页`
   const name=[anchor,chapter,kind==='table'?'表格':null].filter(Boolean).join(' · ')
   return [name,source.slice(start,end).join(''),'','']
  })
 },[imported,source])
 const rows=demo?.rows??documentRows
 const findings=demo?.findings??[]
 const score=demo?.score??0
 const risks=useRisks(imported?.id,source)
 const agents=useAgents(imported?.id)
 const revisions=useRevisions(imported?.id,source)
 const merged=risks.data?.status==='available'?risks.data:null
 const [activeRisk,setActiveRisk]=useState<string|null>(null)
 const [riskEdit,setRiskEdit]=useState(false)
 const linked=useMemo(()=>merged?.risks.map(risk=>{
  const segments=imported?.parsed.segments??[]
  const anchors=riskAnchors(risk,segments)
  const row=anchors[0]?.row??-1
  return {risk,anchors,row}
 })??[],[merged,imported?.parsed.segments])
 const risksByRow=useMemo(()=>{
  const index=new Map<number,typeof linked>()
  for(const item of linked){
   if(item.risk.location.kind==='missing')continue
   for(const row of new Set([item.row,...item.anchors.map(anchor=>anchor.row)])){
    if(row<0)continue
    const entries=index.get(row)??[]
    entries.push(item)
    index.set(row,entries)
   }
  }
  return index
 },[linked])
 const selectedRisk=linked.find(item=>item.risk.id===activeRisk)
 const revisionEntry=selectedRisk?revisions.entries[selectedRisk.risk.id]:undefined
 const draft=revisionEntry?.status==='completed'?revisionEntry.draft??undefined:undefined
 const localSuggestion=selectedRisk?.risk.suggestion??(draft?undefined:selectedRisk?.risk.adoption?.suggestion)
 const generating=!!selectedRisk&&revisions.generating===selectedRisk.risk.id
 const busy=risks.saving||revisions.generating!==null
 const revisionError=revisionEntry?.error?.message||revisions.actionError
 const pending=merged?.pending_count??demo?.pending??0
 const title=imported?.filename??contracts[id][0]
 const f=findings[selected]
 const initialRow=f?.row??0
 const [tab,switchTab]=useState(0)
 const [focus,setFocus]=useState(initialRow)
 const [activeEvidence,setActiveEvidence]=useState<string|null>(null)
 const [question,ask]=useState('')
 const [asked,answer]=useState('')
 const [qaHighlight,setQaHighlight]=useState<{row:number,start:number,end:number,id:string}|null>(null)
 const [original,view]=useState(false)
 const [zoom,scale]=useState(100)
 const [query,search]=useState('')
 const [level,filter]=useState('')
 const [state,setStatus]=useState('')
 const [sort,order]=useState(false)
 const [left,setLeft]=useState(165)
 const [right,setRight]=useState(360)
 const container=useRef<HTMLDivElement>(null)
 const paper=useRef<HTMLDivElement>(null)
 const keywords=['甲方 乙方 谁','标的','金额 多少钱','日期 何时','风险 付款 验收 押金','保密','争议','违约','变更']
 const hit=asked?rows.findIndex(([name],i)=>[name,...(keywords[i]?.split(' ')??[])].some(w=>asked.includes(w))):-1
 function locate(i:number){
  setFocus(i);setActiveEvidence(null);view(false)
  const node=document.getElementById('section'+i)
  const el=paper.current
  if(node&&el)el.scrollTop+=node.getBoundingClientRect().top-el.getBoundingClientRect().top-(el.clientHeight-node.clientHeight)/2
 }
 useLayoutEffect(()=>{locate(initialRow)},[initialRow,imported?.id])
 useLayoutEffect(()=>{
  if(activeEvidence)document.getElementById('datum-'+activeEvidence)?.scrollIntoView({block:'nearest'})
 },[activeEvidence])
 function chooseEvidence(item:Evidence){
  locate(item.row)
  setActiveEvidence(item.id)
  requestAnimationFrame(()=>paper.current?.querySelector('[data-active-evidence="true"]')?.scrollIntoView({block:'nearest'}))
 }
 function originalText(row:number,text:string){
  const segment=imported?.parsed.segments[row]
  if(!segment)return text
  if(tab===2){
   if(!qaHighlight||qaHighlight.row!==row)return text
   const [start,end]=segment.original
   if(qaHighlight.start<start||qaHighlight.end>end||qaHighlight.end<=qaHighlight.start)return text
   return <>{source.slice(start,qaHighlight.start).join('')}<span className="qaHighlight" data-qa-citation={qaHighlight.id}>{source.slice(qaHighlight.start,qaHighlight.end).join('')}</span>{source.slice(qaHighlight.end,end).join('')}</>
  }
  if(tab===0){
   const entries=risksByRow.get(row)??[]
   if(!entries.length)return text
   const active=entries.find(item=>item.risk.id===activeRisk)??entries[0]
   const [start,end]=segment.original
   const span=active.anchors.find(anchor=>anchor.row===row)
   const first=Math.max(start,span?.start??start)
   const last=Math.min(end,span?.end??end)
   return <>{source.slice(start,first).join('')}<span className="flag" data-risk={active.risk.id}>{source.slice(first,last).join('')}</span>{source.slice(last,end).join('')}</>
  }
  const [start,end]=segment.original
  const entries=evidenceByRow.get(row)??[]
  const selected=entries.find(entry=>entry.id===activeEvidence)
  const marks=(selected?.kind==='clause'?[selected]:entries.filter(item=>item.kind==='entity'))
   .sort((a,b)=>a.start-b.start||a.end-b.end)
  const pieces=[]
  let cursor=start
  for(const item of marks){
   if(item.start>=end||item.end<=cursor)continue
   const first=Math.max(cursor,item.start)
   const last=Math.min(end,item.end)
   pieces.push(source.slice(cursor,first).join(''))
   pieces.push(<span className="entity" key={item.id} data-evidence={item.id}
    data-active-evidence={item.id===activeEvidence}>{source.slice(first,last).join('')}</span>)
   cursor=last
  }
  pieces.push(source.slice(cursor,end).join(''))
  return pieces
 }
 const results=rows.map(([name,text],i)=>query.trim()&&(name+text).includes(query.trim())?i:-1).filter(i=>i>=0)
 function openOriginal(){
  if(!imported){view(!original);return}
  const url='/api/documents/'+imported.document_id+'/original'
  if(fileFormat(imported.filename)==='PDF')window.open(url,'_blank','noopener,noreferrer')
  else window.location.assign(url)
 }
 function resize(first:boolean){
  const adjust=(x:number)=>first?setLeft(Math.max(132,Math.min(235,x))):setRight(Math.max(316,Math.min(480,x)))
  return <div role="separator" aria-label={first?'目录宽度':'面板宽度'} aria-orientation="vertical" tabIndex={0}
   onKeyDown={e=>{if(['ArrowLeft','ArrowRight'].includes(e.key))adjust((first?left:right)+(first===(e.key==='ArrowRight')?12:-12))}}
   onPointerDown={e=>e.currentTarget.setPointerCapture(e.pointerId)}
   onPointerMove={e=>{
    if(!e.currentTarget.hasPointerCapture(e.pointerId))return
    const rect=container.current!.getBoundingClientRect()
    adjust(first?e.clientX-rect.left:rect.right-e.clientX)
   }}/>
 }
 const cards=imported?linked.map(({risk,row})=>({
  key:risk.id,row,level:severityNames[risk.severity],points:risk.points,title:risk.title,
  state:decisionNames[risk.state],active:risk.id===activeRisk,risk,demo:null,
  source:risk.sources.map(item=>item.source).filter((item,index,all)=>all.indexOf(item)===index).join('、'),
  name:risk.location.kind==='missing'?'缺失条款 · 核对相关原文':rows[row]?.[0]??'原文',
 })):findings.map(r=>({
  key:String(r.i),row:r.row,level:r.level,points:r.points,title:r.title,state:status[r.state],
  active:r.i===selected,risk:null,demo:r,source:r.source,name:`第${numeral[r.row]}条 · ${r.name}`,
 }))
 const shown=cards.filter(r=>(!level||level===r.level)&&(!state||state===r.state))
  .sort((a,b)=>sort?(a.row<0?rows.length:a.row)-(b.row<0?rows.length:b.row):b.points-a.points)
 function openRisk(id:string,row:number){
  setActiveRisk(id)
  if(row>=0)locate(row)
 }
 function locateQa(row:number,citation:QaContractCitation){
  setQaHighlight({row,start:citation.start,end:citation.end,id:citation.id})
  locate(row)
 }
 function openSuggestion(risk:Risk){
  if(!imported)return
  setRiskEdit(true)
  if(risk.suggestion||risk.adoption||revisions.entries[risk.id]?.status==='completed')return
  if(revisions.entries[risk.id]?.status==='failed')return
  if(!imported.cloud_enabled)return
  if(revisions.generating===null)void revisions.generate(risk.id)
 }
 async function decideRisk(risk:Risk,next:Risk['state'],close=false){
  if(await risks.decide(risk,next)&&close)setRiskEdit(false)
 }
 return <>
  <div className="bar readerHead"><b>{title}</b>{imported?<span>{merged?`已处理 ${cards.length-pending}/${cards.length} · ${merged.coverage==='reduced'?'本地规则 · 部分覆盖':'本地规则'}`:'已保存 · 合同原文'}</span>:
   <span>{stance[side]}视角 · {cloud?'增强审查':'仅本地 · 未执行语义核验'} · 已处理 {findings.length-pending}/{findings.length}</span>}
   <button className="primary" disabled={!reportAvailable} onClick={()=>go('report')}><Download size={16}/>导出报告</button></div>
  <div className="reader" ref={container} style={{gridTemplateColumns:left+'px 14px minmax(0,1fr) 14px '+right+'px'}}>
   <div className="index sheet">
    <h3><BookOpen size={16}/>合同目录</h3>
    {rows.map(([name],i)=><button key={i} aria-pressed={focus===i} onClick={()=>locate(i)}>{'0'+(i+1)}　{name}{(imported?risksByRow.has(i):cards.some(r=>r.row===i))?' •':''}</button>)}
   </div>
   {resize(true)}
   <div className="document">
    <div className="bar"><form onSubmit={e=>{e.preventDefault();if(results.length)locate(results[(results.indexOf(focus)+1)%results.length])}}>
      <button aria-label="搜索下一处"><Search size={15}/></button><input placeholder="查找原文" aria-label="查找原文" value={query} onChange={e=>search(e.target.value)}/>{query&&results.length+' 处'}</form>
     <button aria-label="缩小" onClick={()=>scale(Math.max(80,zoom-10))}>−</button>{zoom}%
     <button aria-label="放大" onClick={()=>scale(Math.min(150,zoom+10))}>＋</button>
     <button onClick={openOriginal}>
      {imported?'查看原件':original?'返回标注':'原件样张'}<FileSearch size={16}/></button></div>
    <div ref={paper} className="paper" style={{fontSize:17*zoom/100}}>
    <h2>{title}</h2>
    {rows.map(([name,text,value],i)=>{
     const [before,after]=value?text.split(value):[text,'']
     const finding=findings.find(r=>r.row===i)
     return <button key={i} id={'section'+i} className={'paragraph '+(!original&&focus===i?'selected':'')}
      onClick={event=>{setFocus(i);view(false)
       const riskId=(event.target as HTMLElement).closest<HTMLElement>('[data-risk]')?.dataset.risk
       const entries=risksByRow.get(i)??[]
       const risk=tab===0&&(riskId?entries.find(item=>item.risk.id===riskId):entries[0])
       if(risk){setActiveRisk(risk.risk.id);filter('');setStatus('')
        requestAnimationFrame(()=>document.getElementById('risk-'+risk.risk.id)?.scrollIntoView({block:'nearest'}))}
       else if(finding){select(finding.i);switchTab(0);filter('');setStatus('')
        requestAnimationFrame(()=>document.getElementById('risk-'+finding.i)?.scrollIntoView({block:'nearest'}))}
       else if(!imported)switchTab(1)
       else{
        const entries=evidenceByRow.get(i)??[]
        const id=(event.target as HTMLElement).closest<HTMLElement>('[data-evidence]')?.dataset.evidence
        setActiveEvidence(id??entries[0]?.id??null)
        switchTab(1)
       }}}>
      <b>{imported?name:`第${numeral[i]}条　${name}`}</b>
      {imported?<span className="whitespace-pre-wrap break-words">{originalText(i,text)}</span>:original?text:<>{before}<span className={tab===1?'entity':finding?'flag':''}>{value}</span>{after}</>}
     </button>
    })}
    </div>
   </div>
   {resize(false)}
   <div className="sheet inspector">
    <div className="choices">{['风险审查','要素透视','AI 问答'].map((n,i)=><button key={n} aria-pressed={tab===i} onClick={()=>{switchTab(i);view(false)}}>{n}</button>)}</div>
    {imported&&tab===2&&<QaPanel reviewId={imported.id} source={source}
     segments={imported.parsed.segments} locate={locateQa}/>}
    {imported&&tab===1&&<>
     {extractionError?<p role="alert">{extractionError} <button onClick={retry}>重试</button></p>:
      extraction?.status!=='available'?<p aria-live="polite">{extraction?.message??'正在读取要素。'}</p>:<>
       {imported.contract_type==='other'&&<p>其他合同使用通用要素和关键条款识别。</p>}
       {(['entity','clause'] as const).map(kind=>{
        const items=evidence.filter(item=>item.kind===kind)
        return <div key={kind}><h3>{kind==='entity'?'关键要素':'关键条款'} · {items.length}</h3>
         {!items.length&&<p>{kind==='entity'?'未识别到要素。':'未识别到关键条款。'}</p>}
         {items.map(item=><button className="datum" id={'datum-'+item.id} key={item.id}
          aria-pressed={activeEvidence===item.id||(!activeEvidence&&focus===item.row)} onClick={()=>chooseEvidence(item)}>
          <span>{item.name}　/　{rows[item.row]?.[0]}　/　{item.detail}</span>{item.text}
         </button>)}</div>
       })}
      </>}
    </>}
    {imported&&tab===0&&!merged&&(risks.error?
     <p role="alert">{risks.error} <button onClick={risks.retry}>重试</button></p>:
     <p aria-live="polite">{risks.data?.message??'正在读取风险。'}</p>)}
    {tab===0&&(!imported||merged)&&<>
     {merged?.coverage==='reduced'&&<p>{merged.message||'本地规则仅覆盖可独立检查的内容。'}</p>}
     {imported&&merged&&agents&&['disabled','available','partial'].includes(agents.status)&&
      <p className="agentState" role="status">{agents.message}</p>}
     <details className="scorebox"><summary><strong>{merged?.score??score}</strong> 综合风险指数　/ 100
      {merged&&` · 高风险 ${merged.high_count} 项`}</summary>
      <p>{merged?'每项高 32、中 16、低 6，合计上限 100。指数用于风险排序，不表示损失概率。':'演示权重 · 每项高 32、中 16、低 6，合计上限 100。'}处理状态不改变原始评分。</p>
      {merged&&<p>封顶前合计 {merged.uncapped_score} 分。</p>}
      {cards.map(r=><p key={r.key}>{r.title}　+{r.points}</p>)}</details>
     <div className="filters">
      <select aria-label="风险级别" value={level} onChange={e=>filter(e.target.value)}><option value="">所有级别</option>{['高','中','低'].map(n=><option key={n} value={n}>{n}风险</option>)}</select>
      <select aria-label="处理状态" value={state} onChange={e=>setStatus(e.target.value)}><option value="">全部状态</option>{status.map(n=><option key={n}>{n}</option>)}</select>
      <button onClick={()=>order(!sort)}>{sort?'原文顺序':'风险优先'} ⇅</button>
     </div>
     {risks.actionError&&<p role="alert">{risks.actionError} <button onClick={risks.retry}>重新读取</button></p>}
     {!shown.length&&<p>{merged&&!cards.length?'适用规则未检出风险。':'没有匹配的风险，请调整筛选。'}</p>}
     {shown.map(r=><div className="finding" id={'risk-'+r.key} key={r.key} data-active={r.active}>
       <button onClick={()=>{if(r.demo){select(r.demo.i);locate(r.row)}else openRisk(r.key,r.row)}}>
        <mark data-level={r.level}>{r.level}风险</mark>　{r.source} · {r.state}
        <h3>{r.title}</h3>{r.name}{r.row>=0?' ↗':''}
       </button>
       {r.active&&(r.risk?<RiskDetails risk={r.risk} rows={rows} segments={imported?.parsed.segments??[]}
        locate={locate} saving={risks.saving} decide={decideRisk} edit={()=>openSuggestion(r.risk)}/>:r.demo&&<>
        <p>{r.demo.reason}</p>
        <details><summary>审查依据 · {r.demo.rule}</summary><p>示例业务检查 · 关注「{r.demo.value}」。{cloud?'对照模拟审查清单。':'未执行云端核验。'}不构成法律意见。</p></details>
        <div className="bar"><button className="primary" onClick={()=>{locate(r.row);go('edit')}}><Sparkles size={16}/>修改建议</button>
        <button onClick={()=>r.demo&&decide(r.demo.i,r.demo.state?0:2)}>{r.demo.state?'恢复待处理':'忽略'}</button></div>
       </>)}
     </div>)}
    </>}
    {!imported&&tab===1&&<>
      <h3>关键要素 · {rows.length}</h3>
      {rows.map(([, ,v,label],i)=><button className="datum" key={i} aria-pressed={focus===i} onClick={()=>locate(i)}>
       <span>{label}　/　第{numeral[i]}条</span>{v}
      </button>)}
    </>}
    {!imported&&tab===2&&<>
     <h3><Sparkles size={17}/>询问这份合同</h3>
     <p>本地示例按关键词定位条款。</p>
     {['合同金额是多少？','保密期限有多久？','违约金怎么算？'].map(q=><button key={q} className="datum" onClick={()=>answer(q)}>{q}</button>)}
     {asked&&<div aria-live="polite" className="answer"><b>{asked}</b><p>{hit<0?'未找到对应条款，请换一个关键词。':rows[hit][1]}</p>
     {hit>=0&&<button className="link" onClick={()=>locate(hit)}>第{numeral[hit]}条 ↗</button>}</div>}
     <form className="bar" onSubmit={e=>{e.preventDefault();answer(question.trim());ask('')}}><input aria-label="合同问题" placeholder="输入问题" value={question} onChange={e=>ask(e.target.value)}/><button aria-label="发送"><Send size={17}/></button></form>
    </>}
   </div>
  </div>
  {selectedRisk&&riskEdit&&<Dialog.Root open={riskEdit} onOpenChange={v=>{setRiskEdit(v);if(!v)revisions.clearActionError()}}>
   <Dialog.Overlay className="fixed inset-0 bg-slate-950/15"/>
   <Dialog.Content className="drawer fixed right-0 top-0">
    <Dialog.Close aria-label="关闭" className="float-right"><X/></Dialog.Close>
    <small>{rows[selectedRisk.row]?.[0]}</small><Dialog.Title>{selectedRisk.risk.title}</Dialog.Title>
    <Dialog.Description>{selectedRisk.risk.sources[0].trigger}</Dialog.Description>
    <p className="revisionState">处理状态：{decisionNames[selectedRisk.risk.state]}</p>
    {localSuggestion&&<section className="revisionBlock">
     <h3>{selectedRisk.risk.suggestion?'本地规则建议':'已采纳建议'}</h3>
     <div className="old">原文　<del>{localSuggestion.text}</del></div>
     <div className="new">建议　<ins>{localSuggestion.replacement}</ins></div>
    </section>}
    {generating&&<p role="status">正在生成条款修订草案…</p>}
    {draft&&<div className="revisionBlock"><RevisionDraftView draft={draft} segments={imported?.parsed.segments??[]} locate={locate}/></div>}
    {!generating&&!draft&&!localSuggestion&&(
     !imported?.cloud_enabled
      ?<p role="alert">此审查任务未开启云端增强，无法生成修订草案。请重新审查并选择开启云端增强后再试。</p>
      :(revisionError||revisions.loadError)
       ?<div role="alert">
         <p>{revisionError||revisions.loadError}</p>
         {(revisionEntry?.status!=='failed'||revisionEntry.error?.retryable!==false)&&
          <button disabled={busy} onClick={()=>void revisions.generate(selectedRisk.risk.id)}>重试生成</button>}
         {revisions.loadError&&<button onClick={revisions.retry}>重新读取</button>}
        </div>
       :<button className="primary" disabled={busy} onClick={()=>void revisions.generate(selectedRisk.risk.id)}>生成修订草案</button>
    )}
    {!generating&&localSuggestion&&!draft&&(
     !imported?.cloud_enabled
      ?<p>此审查任务未开启云端增强，仅显示本地规则建议。</p>
      :revisionError
       ?<div role="alert"><p>{revisionError}</p>
         {revisionEntry?.error?.retryable!==false&&
          <button disabled={busy} onClick={()=>void revisions.generate(selectedRisk.risk.id)}>重试生成</button>}</div>
       :<button className="link" disabled={busy} onClick={()=>void revisions.generate(selectedRisk.risk.id)}>生成智能体草案</button>
    )}
    {risks.actionError&&!revisionEntry?.error&&<p role="alert">{risks.actionError}</p>}
    <p>{draft?'采纳将使用条款修订智能体草案并写入审查记录，原文件保持不变。':'采纳后写入审查记录，原文件保持不变。'}</p>
    <div className="bar">
     {selectedRisk.risk.state!=='pending'&&<button disabled={busy} onClick={()=>void decideRisk(selectedRisk.risk,'pending')}>恢复待处理</button>}
     <button disabled={busy} onClick={()=>void decideRisk(selectedRisk.risk,'ignored',true)}>忽略建议</button>
     <button className="primary" disabled={busy||(!draft&&!localSuggestion&&!selectedRisk.risk.adoption)} onClick={()=>void decideRisk(selectedRisk.risk,'adopted',true)}><Check size={16}/>采纳并记入报告</button></div>
   </Dialog.Content>
  </Dialog.Root>}
  {f&&<Dialog.Root open={edit} onOpenChange={v=>{if(!v)go('reader')}}>
   <Dialog.Overlay className="fixed inset-0 bg-slate-950/15"/>
   <Dialog.Content className="drawer fixed right-0 top-0">
    <Dialog.Close aria-label="关闭" className="float-right"><X/></Dialog.Close>
    <small>第{numeral[f.row]}条　/　{f.rule}</small><Dialog.Title>{f.title}</Dialog.Title>
    <Dialog.Description>{f.reason}</Dialog.Description>
    <div className="old">原文　{f.before}<del>{f.value}</del>{f.after}</div>
    <div className="new">建议　{f.before}<ins>{f.change}</ins>{f.after}</div>
    <p>采纳后写入审查报告，原文件保持不变。</p>
    <div className="bar"><button onClick={()=>{decide(selected,2);go('reader')}}>忽略建议</button>
    <button className="primary" onClick={()=>{decide(selected,1);go('reader')}}><Check size={16}/>采纳并记入报告</button></div>
   </Dialog.Content>
  </Dialog.Root>}
 </>
}

function RiskDetails({risk,rows,segments,locate,saving,decide,edit}:{
 risk:Risk,rows:string[][],segments:ContractSegment[],locate:(row:number)=>void,saving:boolean,
 decide:(risk:Risk,state:Risk['state'])=>Promise<void>,edit:()=>void,
}){
 return <>
  <p>{risk.party==='both'?'涉及双方':risk.party==='party_a'?'涉及甲方':'涉及乙方'} · {risk.sources[0].trigger}</p>
  <details><summary>审查依据 · {risk.sources.map(item=>item.rule_id??item.title).join('、')}</summary>
   {risk.sources.map((item,index)=><div key={(item.rule_id??item.source_id??item.source)+'-'+index}>
    <p>{item.title} · {item.source} · {item.trigger}</p>
    {item.verification&&<VerificationBlock source={item}/>}
    {item.evidence.kind==='missing'&&<>
     <p>核查范围 · 原文第 {item.evidence.scope.start+1}–{item.evidence.scope.end} 字符</p>
     <p>{item.evidence.anchors.length?'相关章节 · 核对入口':'暂无相关章节'}</p>
    </>}
    {item.evidence.anchors.map(anchor=>{
     const row=rowAt(segments,anchor.start)
     return row<0?<p key={anchor.start}>{anchor.text}</p>:
      <button key={anchor.start} className="datum" onClick={()=>locate(row)}>
       <span>{rows[row]?.[0]} ↗</span>{anchor.text}
      </button>
    })}
   </div>)}
  </details>
  <div className="bar">
   <button className="primary" onClick={edit}><Sparkles size={16}/>修改建议</button>
   <button disabled={saving} onClick={()=>void decide(risk,risk.state==='pending'?'ignored':'pending')}>
    {risk.state==='pending'?'忽略':'恢复待处理'}
   </button>
  </div>
 </>
}

const verificationNames={verified:'已核验',pending_review:'待复核',unverified:'未核验'} as const
function VerificationBlock({source}:{source:RiskSource}){
 const verification=source.verification!
 return <>
  <p className="verification" data-status={verification.status}>
   依据核验 · {verificationNames[verification.status]} · {verification.note}
  </p>
  {verification.citations.map((citation:Citation)=>{
   const url=safeSourceUrl(citation.source.url)
   return <div className="citation" key={citation.item_id}>
    <p>引用依据 · {citation.title} · {citation.source.title}{citation.clause_anchor?` · ${citation.clause_anchor}`:''}</p>
    <p>{citation.quote}</p>
    {url&&<a href={url} target="_blank" rel="noreferrer">查看官方来源</a>}
   </div>
  })}
 </>
}