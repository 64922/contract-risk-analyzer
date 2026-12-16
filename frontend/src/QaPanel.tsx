import {useState,type FormEvent} from 'react'
import {Send,Sparkles} from 'lucide-react'
import type {ContractSegment} from './contractApi'
import {request} from './contractApi'
import {record} from './reviewEvidence'
import {safeSourceUrl} from './safeUrl'
import {
 useQa,type QaContractCitation,type QaKnowledgeCitation,type QaMessage,
} from './reviewQa'

const quickQuestions=['合同金额是多少？','保密期限有多久？','违约金怎么算？']
const statusNames={running:'生成中',completed:'已完成',failed:'失败',cancelled:'已取消'} as const
const evidenceNames={
 sufficient:'依据充分',pending_review:'证据不足 · 待复核',insufficient:'证据不足',
} as const
type SourceCheck={status:'loading'|'ok'|'error',title?:string,version?:string,message?:string}

type Props={
 reviewId:string,source:string[],segments:ContractSegment[],
 locate:(row:number,citation:QaContractCitation)=>void,
}

export function QaPanel({reviewId,source,segments,locate}:Props){
 const qa=useQa(reviewId,source,segments)
 const [question,setQuestion]=useState('')
 const [sourceChecks,setSourceChecks]=useState<Record<string,SourceCheck>>({})
 const busy=!!qa.draft
 const disabled=busy||qa.loading

 async function verifySource(itemId:string){
  setSourceChecks(previous=>({...previous,[itemId]:{status:'loading'}}))
  try{
   const raw=await request('/knowledge/items/'+itemId,(value):value is {version:string,item:Record<string,unknown>}=>
    record(value)&&typeof value.version==='string'&&record(value.item)
    &&value.item.id===itemId&&value.item.source_verified===true)
   const item=raw.item
   setSourceChecks(previous=>({...previous,[itemId]:{
    status:'ok',
    title:typeof item.title==='string'?item.title:'',
    version:typeof item.version==='string'?item.version:raw.version,
   }}))
  }catch(reason){
   setSourceChecks(previous=>({...previous,[itemId]:{
    status:'error',
    message:reason instanceof Error?reason.message:'知识来源回查失败，请重试。',
   }}))
  }
 }

 function submit(event:FormEvent){
  event.preventDefault()
  const text=question.trim()
  if(!text||disabled)return
  setQuestion('')
  void qa.ask(text)
 }

 return <div className="qaPanel">
  <h3><Sparkles size={17}/>询问这份合同</h3>
  <p>仅围绕当前审查任务的合同提问；引用可定位原文并回查知识来源。</p>
  <div className="qaQuick" role="group" aria-label="快捷提问">
   {quickQuestions.map(item=><button key={item} type="button" className="datum"
    disabled={disabled} onClick={()=>void qa.ask(item)}>{item}</button>)}
  </div>
  {qa.loading&&<p role="status">正在读取问答历史…</p>}
  {qa.historyError&&<p role="alert">{qa.historyError}{' '}
   <button type="button" onClick={qa.retry}>重试读取</button></p>}
  {qa.actionError&&<p role="alert">{qa.actionError}{' '}
   <button type="button" onClick={qa.clearActionError}>关闭提示</button></p>}
  {!qa.loading&&!qa.historyError&&!qa.messages.length&&
   <p role="status">还没有问答记录。可点击上方快捷问题或输入问题。</p>}
  <div className="qaHistory" aria-live="polite">
   {qa.messages.map(message=><QaMessageCard key={message.id} message={message}
    busy={busy} sourceChecks={sourceChecks} verifySource={verifySource}
    locate={locate} retry={()=>void qa.retryMessage(message)}/>)}
  </div>
  <form className="bar qaForm" onSubmit={submit}>
   <input aria-label="合同问题" placeholder="输入问题" maxLength={300} value={question}
    disabled={disabled} onChange={event=>setQuestion(event.target.value)}/>
   {busy&&<button type="button" className="qaCancel" disabled={qa.cancelling}
    onClick={()=>void qa.cancel()}>{qa.cancelling?'正在取消…':'取消回答'}</button>}
   <button type="submit" aria-label="发送" disabled={disabled||!question.trim()}><Send size={17}/></button>
  </form>
 </div>
}

function QaMessageCard({message,busy,sourceChecks,verifySource,locate,retry}:{
 message:QaMessage,busy:boolean,sourceChecks:Record<string,SourceCheck>,
 verifySource:(itemId:string)=>Promise<void>,
 locate:(row:number,citation:QaContractCitation)=>void,retry:()=>void,
}){
 const evidence=message.evidence_status
 const badge=message.status==='failed'&&evidence==='sufficient'?'本机检索线索':evidence?evidenceNames[evidence]:null
 const errorText=message.error?.message&&!message.notice.includes(message.error.message)?message.error.message:''
 return <article className="qaMessage" id={'qa-'+message.id} data-status={message.status}>
  <p className="qaQuestion">{message.question}</p>
  <p className="qaMeta">
   <span>{statusNames[message.status]}</span>
   {message.mode==='local'&&message.status==='completed'&&<span>仅本机检索</span>}
   {badge&&<span>{badge}</span>}
   {message.sequence>0&&<span>第 {message.sequence} 条</span>}
  </p>
  {message.status==='running'&&message.retrieval&&
   <p className="qaProgress">已检索 {message.retrieval.contract_hits} 处原文、{message.retrieval.knowledge_hits} 条知识依据。</p>}
  {message.notice&&<p className="qaNotice" role={message.status==='failed'?'alert':'status'}>{message.notice}</p>}
  {errorText&&<p className="qaNotice" role="alert">{errorText}</p>}
  {message.answer&&<div className="answer qaAnswer"><p>{message.answer}</p></div>}
  {message.citations.length>0&&<div className="qaCitations">
   {message.citations.map(citation=>citation.kind==='contract'
    ?<button key={citation.id} type="button" className="datum qaCitationButton"
      onClick={()=>locate(citation.paragraph.row,citation)}>
      <span>合同原文 · {citation.paragraph.label} ↗</span>{citation.text}
     </button>
    :<KnowledgeView key={citation.id} citation={citation}
      check={sourceChecks[citation.item_id]} verify={()=>void verifySource(citation.item_id)}/>)}
  </div>}
  {message.status==='failed'&&message.error?.retryable!==false&&message.id!=='pending'&&
   <button type="button" className="qaRetry" disabled={busy} onClick={retry}>重试</button>}
 </article>
}

function KnowledgeView({citation,check,verify}:{
 citation:QaKnowledgeCitation,check?:SourceCheck,verify:()=>void,
}){
 const url=safeSourceUrl(citation.source.url)
 return <div className="qaCitation qaKnowledge" data-item-id={citation.item_id}>
  <p><b>知识依据 · {citation.title}</b></p>
  <p className="qaSourceLine">
   {citation.version}{citation.clause_anchor?` · ${citation.clause_anchor}`:''} · {citation.source.title}
  </p>
  <p className="qaQuote">{citation.quote}</p>
  <p className="qaSourceSummary">来源摘要：{citation.source.summary}</p>
  <div className="bar">
   {url&&<a href={url} target="_blank" rel="noreferrer">查看官方来源</a>}
   <button type="button" onClick={verify} disabled={check?.status==='loading'}>
    {check?.status==='loading'?'正在回查…':check?.status==='ok'?'重新回查来源':'回查来源'}
   </button>
  </div>
  {check?.status==='ok'&&<p role="status">来源已核验 · {check.title}（{check.version}）</p>}
  {check?.status==='error'&&<p role="alert">{check.message}</p>}
 </div>
}
