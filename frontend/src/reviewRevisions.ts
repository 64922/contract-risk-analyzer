import {useEffect,useRef,useState} from 'react'
import {request} from './contractApi'
import {record,span} from './reviewEvidence'
import {isCitation,type Citation,type Suggestion} from './reviewRisks'

export type RevisionBasis={
 status:'sufficient'|'pending_review'|'insufficient'
 sufficient:boolean
 note:string
 contract_evidence:{start:number,end:number,text:string}[]
 risk_sources:{source:string,identifier:string|null,title:string,status:string,note:string,citation_ids:string[]}[]
 citations:Citation[]
 retrieval:{status:string,version:string|null,note:string}
}
export type RevisionDraft={
 source:string,generated_at:string,suggestion:Suggestion,reason:string,impact:string,basis:RevisionBasis
 model_calls?:number,tool_calls?:number
}
export type RevisionError={code:string,detail?:string|null,message:string,retryable:boolean}
export type RevisionEntry={
 risk_id:string,risk_title:string,risk_severity:string|null,risk_category:string|null,
 local_suggestion:Suggestion|null,status:'none'|'completed'|'failed',draft:RevisionDraft|null,
 error:RevisionError|null,attempts:number,updated_at:string|null,
 state:'pending'|'ignored'|'adopted',revision:number,adoption:null|Record<string,unknown>,
 audit?:unknown[],model_calls?:number,tool_calls?:number,
}
type Revisions=
 |{status:'pending'|'unavailable',message:string,revisions:RevisionEntry[]}
 |{status:'available',message:string,revisions:RevisionEntry[]}

const suggestion=(item:unknown,source:string[]):item is Suggestion=>record(item)
 &&span(item,source)&&typeof item.replacement==='string'
export const isBasis=(value:unknown,source:string[]):value is RevisionBasis=>record(value)
 &&['sufficient','pending_review','insufficient'].includes(String(value.status))
 &&typeof value.sufficient==='boolean'&&typeof value.note==='string'
 &&Array.isArray(value.contract_evidence)
 &&value.contract_evidence.every(anchor=>record(anchor)&&span(anchor,source))
 &&Array.isArray(value.risk_sources)&&value.risk_sources.every(item=>record(item)
  &&typeof item.source==='string'
  &&(item.identifier===null||typeof item.identifier==='string')
  &&typeof item.title==='string'&&typeof item.status==='string'
  &&typeof item.note==='string'&&Array.isArray(item.citation_ids)
  &&item.citation_ids.every(id=>typeof id==='string'))
 &&Array.isArray(value.citations)&&value.citations.every(isCitation)
 &&record(value.retrieval)&&typeof value.retrieval.status==='string'
 &&(value.retrieval.version===null||typeof value.retrieval.version==='string')
 &&typeof value.retrieval.note==='string'
export const isDraft=(value:unknown,source:string[]):value is RevisionDraft=>record(value)
 &&typeof value.source==='string'&&typeof value.generated_at==='string'
 &&suggestion(value.suggestion,source)
 &&typeof value.reason==='string'&&typeof value.impact==='string'
 &&isBasis(value.basis,source)
 &&(value.model_calls===undefined||typeof value.model_calls==='number')
 &&(value.tool_calls===undefined||typeof value.tool_calls==='number')
const isError=(value:unknown):value is RevisionError=>record(value)
 &&typeof value.code==='string'&&typeof value.message==='string'
 &&typeof value.retryable==='boolean'&&(value.detail===undefined||value.detail===null||typeof value.detail==='string')
const isDecision=(value:unknown)=>['pending','ignored','adopted'].includes(String(value))
export const revisionEntryValid=(value:unknown,source:string[]):value is RevisionEntry=>record(value)
 &&typeof value.risk_id==='string'&&typeof value.risk_title==='string'
 &&(value.risk_severity===null||typeof value.risk_severity==='string')
 &&(value.risk_category===null||typeof value.risk_category==='string')
 &&(value.local_suggestion===null||suggestion(value.local_suggestion,source))
 &&['none','completed','failed'].includes(String(value.status))
 &&(value.draft===null||isDraft(value.draft,source))
 &&(value.error===null||isError(value.error))
 &&typeof value.attempts==='number'&&Number.isSafeInteger(value.attempts)&&value.attempts>=0
 &&(value.updated_at===null||typeof value.updated_at==='string')
 &&isDecision(value.state)&&typeof value.revision==='number'
 &&Number.isSafeInteger(value.revision)&&value.revision>=0
 &&(value.adoption===null||record(value.adoption))
const validRevisions=(value:unknown,source:string[]):value is Revisions=>record(value)
 &&['pending','unavailable','available'].includes(String(value.status))
 &&typeof value.message==='string'&&Array.isArray(value.revisions)
 &&value.revisions.every(entry=>revisionEntryValid(entry,source))

export function useRevisions(id:string|undefined, source:string[]){
 const [entries,setEntries]=useState<Record<string,RevisionEntry>>({})
 const [loadError,setLoadError]=useState('')
 const [actionError,setActionError]=useState('')
 const [generating,setGenerating]=useState<string|null>(null)
 const [attempt,setAttempt]=useState(0)
 const active=useRef<AbortController|null>(null)
 const generatingRef=useRef(false)
 useEffect(()=>{
  if(!id)return
  const controller=new AbortController()
  active.current=controller
  setLoadError('')
  request('/reviews/'+id+'/revisions',(value):value is Revisions=>validRevisions(value,source),{signal:controller.signal})
   .then(value=>{
    if(controller.signal.aborted)return
    const next:Record<string,RevisionEntry>={}
    if(value.status==='available')for(const entry of value.revisions)next[entry.risk_id]=entry
    setEntries(next)
   })
   .catch(reason=>{
    if(!controller.signal.aborted)setLoadError(reason instanceof Error?reason.message:'无法读取修订记录。')
   })
  return ()=>controller.abort()
 },[id,source,attempt])

 async function refresh(reviewId:string){
  try{
   const value=await request('/reviews/'+reviewId+'/revisions',(value):value is Revisions=>validRevisions(value,source))
   if(value.status==='available'){
    const next:Record<string,RevisionEntry>={}
    for(const entry of value.revisions)next[entry.risk_id]=entry
    setEntries(next)
   }
  }catch{}
 }
 async function generate(riskId:string){
  if(!id||generatingRef.current)return false
  generatingRef.current=true
  setGenerating(riskId)
  setActionError('')
  const signal=active.current?.signal
  try{
   const entry=await request('/reviews/'+id+'/risks/'+riskId+'/revision',
    (value):value is RevisionEntry=>revisionEntryValid(value,source),{method:'POST',signal})
   if(signal?.aborted)return false
   setEntries(previous=>({...previous,[riskId]:entry}))
   return true
  }catch(reason){
   if(!signal?.aborted){
    setActionError(reason instanceof Error?reason.message:'无法生成修订草案。')
    await refresh(id)
   }
   return false
  }finally{
   generatingRef.current=false
   if(!signal?.aborted)setGenerating(null)
  }
 }
 return {
  entries,loadError,actionError,generating,generate,
  retry:()=>setAttempt(value=>value+1),
  clearActionError:()=>setActionError(''),
 }
}
