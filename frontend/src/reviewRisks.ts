import {useEffect,useRef,useState} from 'react'
import {request,type ContractSegment} from './contractApi'
import {record,span,type Span} from './reviewEvidence'

export const severityNames={high:'高',medium:'中',low:'低'} as const
export const decisionNames={pending:'待处理',ignored:'已忽略',adopted:'已采纳'} as const
type Severity=keyof typeof severityNames
type Decision=keyof typeof decisionNames
type Evidence={kind:'excerpt',anchors:Span[]}
 |{kind:'missing',anchors:Span[],scope:{start:number,end:number,clause_label:string}}
export type Citation={
 item_id:string,title:string,category:string,version:string,clause_anchor:string,
 applicable_conditions:string,quote:string,
 source:{publisher:string,title:string,url:string|null,snapshot:string,snapshot_sha256:string,retrieved_at:string,summary:string},
}
export type Verification={status:'verified'|'pending_review'|'unverified',note:string,citations:Citation[]}
export type RiskSource={
 rule_id?:string,source_id?:string,source:string,title:string,trigger:string,evidence:Evidence,
 verification?:Verification,
}
export type Suggestion={start:number,end:number,text:string,replacement:string}
export type Risk={
 id:string,party:'party_a'|'party_b'|'both',title:string,severity:Severity,points:number,
 location:{kind:'excerpt',start:number,end:number}|{kind:'missing',clause_label:string},
 state:Decision,revision:number,sources:RiskSource[],suggestion?:Suggestion,
 adoption:null|{suggestion:Suggestion,adopted_at:string},
}
export type Risks={status:'pending'|'unavailable',message:string}|{
 status:'available',score:number,uncapped_score:number,high_count:number,pending_count:number,
 coverage:'full'|'reduced',message:string,risks:Risk[],
}

const count=(value:unknown):value is number=>typeof value==='number'&&Number.isSafeInteger(value)&&value>=0
const range=(value:Record<string,unknown>,source:string[])=>count(value.start)&&count(value.end)
 &&value.start<value.end&&value.end<=source.length
const nullableText=(value:unknown)=>value===null||typeof value==='string'
export const isCitation=(value:unknown)=>record(value)
 &&typeof value.item_id==='string'&&typeof value.title==='string'&&typeof value.category==='string'
 &&typeof value.version==='string'&&typeof value.clause_anchor==='string'
 &&typeof value.applicable_conditions==='string'&&typeof value.quote==='string'
 &&record(value.source)&&typeof value.source.publisher==='string'&&typeof value.source.title==='string'
 &&nullableText(value.source.url)&&typeof value.source.snapshot==='string'
 &&typeof value.source.snapshot_sha256==='string'&&typeof value.source.retrieved_at==='string'
 &&typeof value.source.summary==='string'
const isVerification=(value:unknown)=>record(value)
 &&['verified','pending_review','unverified'].includes(String(value.status))
 &&typeof value.note==='string'&&Array.isArray(value.citations)&&value.citations.every(isCitation)

export function isRisks(value:unknown,source:string[]):value is Risks{
 if(!record(value)||typeof value.message!=='string')return false
 if(value.status==='pending'||value.status==='unavailable')return true
 const suggestion=(item:unknown)=>record(item)&&span(item,source)&&typeof item.replacement==='string'
 return value.status==='available'&&(value.coverage==='full'||value.coverage==='reduced')
  &&count(value.score)&&value.score<=100&&count(value.uncapped_score)&&count(value.high_count)
  &&count(value.pending_count)&&Array.isArray(value.risks)&&value.risks.every(risk=>
   record(risk)&&typeof risk.id==='string'&&/^[a-f0-9]{64}$/.test(risk.id)
   &&typeof risk.title==='string'&&['party_a','party_b','both'].includes(String(risk.party))
   &&['high','medium','low'].includes(String(risk.severity))&&count(risk.points)
   &&['pending','ignored','adopted'].includes(String(risk.state))&&count(risk.revision)
   &&(risk.suggestion===undefined||suggestion(risk.suggestion))
   &&(risk.adoption===null||record(risk.adoption)&&suggestion(risk.adoption.suggestion)&&typeof risk.adoption.adopted_at==='string')
   &&record(risk.location)&&(risk.location.kind==='excerpt'&&range(risk.location,source)
    ||risk.location.kind==='missing'&&typeof risk.location.clause_label==='string')
   &&Array.isArray(risk.sources)&&risk.sources.length>0&&risk.sources.every(item=>
    record(item)&&typeof item.source==='string'&&typeof item.title==='string'&&typeof item.trigger==='string'
    &&(item.rule_id===undefined||typeof item.rule_id==='string')
    &&(item.source_id===undefined||typeof item.source_id==='string')
    &&(item.verification===undefined||isVerification(item.verification))
    &&record(item.evidence)&&Array.isArray(item.evidence.anchors)
    &&item.evidence.anchors.every(anchor=>record(anchor)&&span(anchor,source))
    &&(item.evidence.kind==='excerpt'&&item.evidence.anchors.length>0
     ||item.evidence.kind==='missing'&&record(item.evidence.scope)&&range(item.evidence.scope,source)
      &&typeof item.evidence.scope.clause_label==='string')))
}

export function useRisks(id:string|undefined, source:string[]){
 const [data,setData]=useState<Risks>()
 const [error,setError]=useState('')
 const [actionError,setActionError]=useState('')
 const [attempt,setAttempt]=useState(0)
 const [saving,setSaving]=useState(false)
 const writing=useRef(false)
 const active=useRef<AbortController|null>(null)
 useEffect(()=>{
  if(!id)return
  const controller=new AbortController()
  active.current=controller
  let timer:ReturnType<typeof setTimeout>
  async function load(reviewId:string){
   try{
    const result=await request('/reviews/'+reviewId+'/risks',(value):value is Risks=>isRisks(value,source),{signal:controller.signal})
    if(controller.signal.aborted)return
    setError('')
    setData(result)
    if(result.status==='pending')timer=setTimeout(()=>void load(reviewId),600)
   }catch(reason){
    if(!controller.signal.aborted)setError(reason instanceof Error?reason.message:'无法读取风险。')
   }
  }
  void load(id)
  return ()=>{controller.abort();clearTimeout(timer)}
 },[id,source,attempt])

 const retry=()=>{setError('');setActionError('');setAttempt(value=>value+1)}
 async function decide(risk:Risk,state:Decision){
  if(!id||writing.current)return false
  const signal=active.current?.signal
  writing.current=true
  setSaving(true)
  setActionError('')
  try{
   const result=await request('/reviews/'+id+'/risks/'+risk.id+'/state',(value):value is Risks=>isRisks(value,source),{
    signal,method:'PUT',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({state,expected_revision:risk.revision}),
   })
   if(signal?.aborted)return false
   setData(result)
   return true
  }catch(reason){
   if(!signal?.aborted)setActionError(reason instanceof Error?reason.message:'无法保存处理状态。')
   return false
  }finally{
   writing.current=false
   if(!signal?.aborted)setSaving(false)
  }
 }
 return {data,error,actionError,retry,decide,saving}
}

export function riskAnchors(risk:Risk,segments:ContractSegment[]){
 const unique=new Map<string,Span>()
 for(const finding of risk.sources){
  for(const anchor of finding.evidence.anchors)unique.set(anchor.start+'-'+anchor.end,anchor)
 }
 return [...unique.values()].map(anchor=>({...anchor,row:rowAt(segments,anchor.start)})).filter(anchor=>anchor.row>=0)
}

export function rowAt(segments:ContractSegment[],start:number){
 let low=0,high=segments.length
 while(low<high){
  const middle=Math.floor((low+high)/2)
  if(segments[middle].original[1]<=start)low=middle+1
  else high=middle
 }
 return low<segments.length&&segments[low].original[0]<=start?low:-1
}
