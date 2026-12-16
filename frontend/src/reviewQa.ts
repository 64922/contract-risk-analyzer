import {useEffect,useRef,useState} from 'react'
import {request,type ContractSegment} from './contractApi'
import {record,span} from './reviewEvidence'
import {rowAt} from './reviewRisks'

export type QaParagraph={
 row:number,label:string,chapter:string|null,kind:string,page:number|null,
 paragraph:number|null,start:number,end:number
}
export type QaContractCitation={
 kind:'contract',id:string,start:number,end:number,text:string,paragraph:QaParagraph
}
export type QaKnowledgeCitation={
 kind:'knowledge',id:string,item_id:string,title:string,category:string,version:string,
 clause_anchor:string,applicable_conditions:string,quote:string,source_verified:true,
 source:{
  publisher:string,title:string,url:string|null,snapshot:string,
  snapshot_sha256:string,retrieved_at:string,summary:string,
 }
}
export type QaCitation=QaContractCitation|QaKnowledgeCitation
export type QaError={code:string,message:string,retryable:boolean,detail?:string|null}
export type QaMessage={
 id:string,sequence:number,question:string,answer:string,
 status:'running'|'completed'|'failed'|'cancelled',
 mode:'cloud'|'local'|null,cloud_enabled:boolean,
 evidence_status:'sufficient'|'pending_review'|'insufficient'|null,
 review_required:boolean,notice:string,citations:QaCitation[],
 rejected_citations:{count:number,reasons:Record<string,number>},
 error:QaError|null,retrieval:null|{
  mode:string,version:string|null,status:string,
  contract_hits:number,knowledge_hits:number,note:string
 },
 created_at:string,updated_at:string,completed_at:string|null,
}
export type QaHistory={status:'available',review_id:string,cloud_enabled:boolean,messages:QaMessage[]}

const isInt=(value:unknown):value is number=>typeof value==='number'&&Number.isSafeInteger(value)
const nonnegative=(value:unknown):value is number=>isInt(value)&&value>=0
const nullableString=(value:unknown):value is string|null=>value===null||typeof value==='string'
const nullableInt=(value:unknown):value is number|null=>value===null||isInt(value)

function contractCitation(value:unknown,source:string[],segments:ContractSegment[]):value is QaContractCitation{
 if(!record(value)||value.kind!=='contract'||typeof value.id!=='string')return false
 const citationStart=value.start,citationEnd=value.end
 if(typeof citationStart!=='number'||typeof citationEnd!=='number')return false
 const item:Record<string,unknown>={...value,start:citationStart,end:citationEnd}
 if(!span(item,source))return false
 const row=rowAt(segments,citationStart)
 if(row<0)return false
 const [start,end]=segments[row].original
 if(citationStart<start||citationEnd>end)return false
 const paragraph=value.paragraph
 return record(paragraph)&&paragraph.row===row&&typeof paragraph.label==='string'
  &&nullableString(paragraph.chapter)&&typeof paragraph.kind==='string'
  &&nullableInt(paragraph.page)&&nullableInt(paragraph.paragraph)
  &&isInt(paragraph.start)&&isInt(paragraph.end)
}

function knowledgeCitation(value:unknown):value is QaKnowledgeCitation{
 if(!record(value)||value.kind!=='knowledge'||typeof value.id!=='string'||value.source_verified!==true)return false
 if(!['item_id','title','category','version','clause_anchor','applicable_conditions','quote']
  .every(key=>typeof value[key]==='string'))return false
 const source=value.source
 return record(source)
  &&['publisher','title','snapshot','snapshot_sha256','retrieved_at','summary']
   .every(key=>typeof source[key]==='string'&&String(source[key]).length>0)
  &&nullableString(source.url)
}

export function filterCitations(value:unknown,source:string[],segments:ContractSegment[]):QaCitation[]{
 if(!Array.isArray(value))return []
 const result:QaCitation[]=[]
 for(const item of value){
  if(record(item)&&item.kind==='contract'&&contractCitation(item,source,segments))result.push(item)
  else if(record(item)&&item.kind==='knowledge'&&knowledgeCitation(item))result.push(item)
 }
 return result
}

const isQaError=(value:unknown):value is QaError=>record(value)
 &&typeof value.code==='string'&&typeof value.message==='string'
 &&typeof value.retryable==='boolean'
 &&(value.detail===undefined||value.detail===null||typeof value.detail==='string')

function parseMessage(value:unknown,source:string[],segments:ContractSegment[]):QaMessage|null{
 if(!record(value))return null
 if(typeof value.id!=='string'||!value.id||!isInt(value.sequence)||value.sequence<1
  ||typeof value.question!=='string'||typeof value.answer!=='string'
  ||!['running','completed','failed','cancelled'].includes(String(value.status))
  ||!(value.mode===null||value.mode==='cloud'||value.mode==='local')
  ||typeof value.cloud_enabled!=='boolean'
  ||!(value.evidence_status===null||['sufficient','pending_review','insufficient'].includes(String(value.evidence_status)))
  ||typeof value.review_required!=='boolean'||typeof value.notice!=='string'
  ||!Array.isArray(value.citations)
  ||!(value.error===null||isQaError(value.error))
  ||!(value.retrieval===null||record(value.retrieval))
  ||typeof value.created_at!=='string'||typeof value.updated_at!=='string'
  ||!nullableString(value.completed_at))return null
 const rejected=record(value.rejected_citations)?value.rejected_citations:{}
 const reasons=record(rejected.reasons)?rejected.reasons:{}
 const cleanReasons:Record<string,number>={}
 for(const [key,count] of Object.entries(reasons)){
  if(nonnegative(count))cleanReasons[key]=count
 }
 const retrieval=record(value.retrieval)?value.retrieval:null
 const stringOr=(input:unknown,fallback:string)=>typeof input==='string'?input:fallback
 return {
  id:value.id,sequence:value.sequence,question:value.question,answer:value.answer,
  status:value.status as QaMessage['status'],mode:value.mode as QaMessage['mode'],
  cloud_enabled:value.cloud_enabled,
  evidence_status:value.evidence_status as QaMessage['evidence_status'],
  review_required:value.review_required,notice:value.notice,
  citations:filterCitations(value.citations,source,segments),
  rejected_citations:{count:nonnegative(rejected.count)?rejected.count:0,reasons:cleanReasons},
  error:value.error as QaError|null,
  retrieval:retrieval===null?null:{
   mode:stringOr(retrieval.mode,'hybrid'),
   version:typeof retrieval.version==='string'?retrieval.version:null,
   status:stringOr(retrieval.status,'completed'),
   contract_hits:nonnegative(retrieval.contract_hits)?retrieval.contract_hits:0,
   knowledge_hits:nonnegative(retrieval.knowledge_hits)?retrieval.knowledge_hits:0,
   note:stringOr(retrieval.note,''),
  },
  created_at:value.created_at,updated_at:value.updated_at,completed_at:value.completed_at,
 }
}

export function parseHistory(value:unknown,source:string[],segments:ContractSegment[]):QaHistory|null{
 if(!record(value)||value.status!=='available'||typeof value.review_id!=='string'
  ||typeof value.cloud_enabled!=='boolean'||!Array.isArray(value.messages))return null
 const messages:QaMessage[]=[]
 for(const item of value.messages){
  const parsed=parseMessage(item,source,segments)
  if(parsed)messages.push(parsed)
 }
 messages.sort((a,b)=>a.sequence-b.sequence)
 return {status:'available',review_id:value.review_id,cloud_enabled:value.cloud_enabled,messages}
}

async function consumeSse(response:Response,onEvent:(event:string,data:unknown)=>void){
 if(!response.body)throw new Error('本机服务未返回问答流，请重试。')
 const reader=response.body.getReader()
 const decoder=new TextDecoder()
 let buffer=''
 const emit=(block:string)=>{
  let event='message'
  const dataLines:string[]=[]
  for(const raw of block.split('\n')){
   const line=raw.endsWith('\r')?raw.slice(0,-1):raw
   if(!line||line.startsWith(':'))continue
   const index=line.indexOf(':')
   const field=index<0?line:line.slice(0,index)
   let fieldValue=index<0?'':line.slice(index+1)
   if(fieldValue.startsWith(' '))fieldValue=fieldValue.slice(1)
   if(field==='event')event=fieldValue
   else if(field==='data')dataLines.push(fieldValue)
  }
  if(!dataLines.length)return
  try{
   onEvent(event,JSON.parse(dataLines.join('\n')))
  }catch{
   // 单个损坏事件忽略；缺少终态由流结束后统一提示。
  }
 }
 try{
  while(true){
   const {done,value}=await reader.read()
   if(done)break
   buffer+=decoder.decode(value,{stream:true}).replace(/\r\n/g,'\n')
   let index
   while((index=buffer.indexOf('\n\n'))>=0){
    const block=buffer.slice(0,index)
    buffer=buffer.slice(index+2)
    emit(block)
   }
  }
  buffer+=decoder.decode().replace(/\r\n/g,'\n')
  if(buffer.trim())emit(buffer)
 }finally{
  reader.releaseLock()
 }
}

function upsert(messages:QaMessage[],message:QaMessage){
 const index=messages.findIndex(item=>item.id===message.id)
 const next=index>=0?messages.map((item,i)=>i===index?message:item):[...messages,message]
 return next.sort((a,b)=>a.sequence-b.sequence)
}

export function useQa(id:string|undefined,source:string[],segments:ContractSegment[]){
 const [loaded,setLoaded]=useState<{id:string,messages:QaMessage[]}|null>(null)
 const [historyError,setHistoryError]=useState('')
 const [actionError,setActionError]=useState('')
 const [attempt,setAttempt]=useState(0)
 const [draft,setDraft]=useState<QaMessage|null>(null)
 const [cancelling,setCancelling]=useState(false)
 const active=useRef<AbortController|null>(null)
 const streamId=useRef<string|null>(null)
 const streaming=useRef(false)

 useEffect(()=>{
  if(!id)return
  const controller=new AbortController()
  setHistoryError('')
  request('/reviews/'+id+'/qa',(value):value is Record<string,unknown>=>record(value),{signal:controller.signal})
   .then(raw=>{
    if(controller.signal.aborted)return
    const history=parseHistory(raw,source,segments)
    if(!history)throw new Error('本机服务返回的问答信息格式错误，请重试。')
    setLoaded({id,messages:history.messages})
   })
   .catch(reason=>{
    if(!controller.signal.aborted)setHistoryError(reason instanceof Error?reason.message:'无法读取问答历史，请重试。')
   })
  return ()=>controller.abort()
 },[id,source,segments,attempt])

 useEffect(()=>()=>{active.current?.abort()},[id])

 const messages=loaded&&loaded.id===id?loaded.messages:[]
 const loading=!!id&&!historyError&&(!loaded||loaded.id!==id)

 function storeMessage(message:QaMessage,reviewId:string){
  setLoaded(previous=>({
   id:reviewId,
   messages:upsert(previous&&previous.id===reviewId?previous.messages:[],message),
  }))
 }

 async function ask(questionInput:string){
  if(!id||streaming.current)return false
  const question=questionInput.trim()
  if(!question){setActionError('请输入合同问题。');return false}
  if(question.length>300){setActionError('请输入不超过 300 字的合同问题。');return false}
  streaming.current=true
  streamId.current=null
  setActionError('')
  const controller=new AbortController()
  active.current=controller
  setDraft({
   id:'pending',sequence:0,question,answer:'',status:'running',mode:null,cloud_enabled:false,
   evidence_status:null,review_required:false,notice:'',citations:[],
   rejected_citations:{count:0,reasons:{}},error:null,retrieval:null,
   created_at:new Date().toISOString(),updated_at:'',completed_at:null,
  })
  let terminal=false
  try{
   let response:Response
   try{
    response=await fetch('/api/reviews/'+id+'/qa/questions',{
     method:'POST',headers:{'Content-Type':'application/json'},
     body:JSON.stringify({question}),signal:controller.signal,
    })
   }catch{
    if(controller.signal.aborted)return false
    throw new Error('无法连接本机服务，请确认服务已启动后重试。')
   }
   if(!response.ok){
    const payload:unknown=await response.json().catch(()=>null)
    const detail=record(payload)&&record(payload.detail)?payload.detail:null
    const message=detail&&typeof detail.message==='string'&&detail.message.trim()
     ?detail.message:'合同问答请求失败，请重试。'
    throw new Error(message)
   }
   if(!response.headers.get('content-type')?.startsWith('text/event-stream')){
    throw new Error('本机服务返回的问答流格式错误，请重试。')
   }
   await consumeSse(response,(event,data)=>{
    if(controller.signal.aborted)return
    if(event==='start'&&record(data)){
     if(typeof data.message_id==='string'){
      streamId.current=data.message_id
      setDraft(previous=>previous?{...previous,
       id:data.message_id as string,
       sequence:typeof data.sequence==='number'?data.sequence:previous.sequence,
       mode:data.mode==='cloud'||data.mode==='local'?data.mode:previous.mode,
       cloud_enabled:typeof data.cloud_enabled==='boolean'?data.cloud_enabled:previous.cloud_enabled,
       created_at:typeof data.created_at==='string'?data.created_at:previous.created_at,
      }:previous)
     }
    }else if(event==='retrieval'&&record(data)){
     const retrieval={
      mode:typeof data.mode==='string'?data.mode:'hybrid',
      version:typeof data.version==='string'?data.version:null,
      status:typeof data.status==='string'?data.status:'completed',
      contract_hits:typeof data.contract_hits==='number'?data.contract_hits:0,
      knowledge_hits:typeof data.knowledge_hits==='number'?data.knowledge_hits:0,
      note:typeof data.note==='string'?data.note:'',
     }
     setDraft(previous=>previous?{...previous,retrieval}:previous)
    }else if(event==='citation'&&record(data)&&record(data.citation)){
     const citations=filterCitations([data.citation],source,segments)
     if(citations.length)setDraft(previous=>previous&&!previous.citations.some(item=>item.id===citations[0].id)
      ?{...previous,citations:[...previous.citations,...citations]}:previous)
    }else if(event==='delta'&&record(data)&&typeof data.delta==='string'){
     const delta=data.delta
     setDraft(previous=>previous?{...previous,answer:previous.answer+delta}:previous)
    }else if(event==='done'||event==='failed'||event==='cancelled'){
     terminal=true
     streamId.current=null
     const message=parseMessage(data,source,segments)
     if(message){
      storeMessage(message,id)
      setDraft(null)
     }else{
      setDraft(null)
      setActionError('本机服务返回的问答信息格式错误，请重试。')
      setAttempt(value=>value+1)
     }
    }
   })
   if(!terminal&&!controller.signal.aborted){
    setActionError('问答连接中断，请重试。')
    setDraft(null)
    setAttempt(value=>value+1)
   }
   return terminal
  }catch(reason){
   if(!controller.signal.aborted){
    setActionError(reason instanceof Error?reason.message:'合同问答失败，请重试。')
    setDraft(null)
    setAttempt(value=>value+1)
   }
   return false
  }finally{
   if(active.current===controller)active.current=null
   streaming.current=false
   streamId.current=null
   if(controller.signal.aborted)setDraft(null)
  }
 }

 async function cancel(){
  if(!id||cancelling||!draft)return
  setCancelling(true)
  const messageId=streamId.current
  const controller=active.current
  try{
   if(messageId){
    const raw=await request('/reviews/'+id+'/qa/messages/'+messageId+'/cancel',
     (value):value is Record<string,unknown>=>record(value),{method:'PUT'})
    const message=parseMessage(raw,source,segments)
    if(message){storeMessage(message,id);setDraft(null)}
    controller?.abort()
    if(!message){
     setActionError('本机服务返回的问答信息格式错误，请重试。')
     setAttempt(value=>value+1)
    }
   }else{
    controller?.abort()
    await new Promise(resolve=>setTimeout(resolve,250))
    const raw=await request('/reviews/'+id+'/qa',(value):value is Record<string,unknown>=>record(value))
    const history=parseHistory(raw,source,segments)
    const running=history?.messages.filter(item=>item.status==='running').at(-1)
    if(running){
     const latest=await request('/reviews/'+id+'/qa/messages/'+running.id+'/cancel',
      (value):value is Record<string,unknown>=>record(value),{method:'PUT'})
     const message=parseMessage(latest,source,segments)
     if(message)storeMessage(message,id)
    }else{
     setAttempt(value=>value+1)
    }
   }
  }catch(reason){
   controller?.abort()
   setActionError(reason instanceof Error?reason.message:'取消回答失败，请重试。')
   setAttempt(value=>value+1)
  }finally{
   setCancelling(false)
  }
 }

 return {
  messages: draft?[...messages,draft]:messages,draft,loaded,loading,historyError,actionError,cancelling,
  ask,cancel,retry:()=>setAttempt(value=>value+1),
  retryMessage:(message:QaMessage)=>ask(message.question),
  clearActionError:()=>setActionError(''),
 }
}
