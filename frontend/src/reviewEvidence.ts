import {useEffect,useState} from 'react'
import {request,type ContractSegment} from './contractApi'

const entityNames:Record<string,string>={
 PARTY:'主体',AMOUNT:'金额',DATE:'日期',DURATION:'期限',RATIO:'比例',SUBJECT:'标的',LOCATION:'地点',
}
const clauseNames:Record<string,string>={
 PAYMENT:'付款',PERFORMANCE:'履行',ACCEPTANCE:'验收',BREACH:'违约责任',
 CONFIDENTIALITY:'保密',TERMINATION:'解除',DISPUTE:'争议解决',
}
export type Span={start:number,end:number,text:string}
type Entity=Span&{label:string,source:string,normalized:{value:string,currency?:string}|null}
type Clause=Span&{labels:string[],sources:Record<string,string[]>}
export type Extraction={status:'available',entities:Entity[],clauses:Clause[]}|{status:'pending'|'unavailable',message:string}
export type Evidence=Span&{id:string,name:string,detail:string,kind:'entity'|'clause',row:number}

export const record=(value:unknown):value is Record<string,unknown>=>typeof value==='object'&&value!==null
const named=(names:Record<string,string>,key:unknown):key is string=>typeof key==='string'&&Object.prototype.hasOwnProperty.call(names,key)
export const span=(item:Record<string,unknown>,source:string[])=>typeof item.start==='number'
 &&typeof item.end==='number'&&Number.isSafeInteger(item.start)&&Number.isSafeInteger(item.end)
 &&item.start>=0&&item.end>item.start&&item.end<=source.length&&source.slice(item.start,item.end).join('')===item.text

export function isExtraction(value:unknown,source:string[]):value is Extraction{
 if(!record(value))return false
 if(value.status==='pending'||value.status==='unavailable')return typeof value.message==='string'
 return value.status==='available'&&Array.isArray(value.entities)&&Array.isArray(value.clauses)
  &&value.entities.every(item=>record(item)&&span(item,source)&&named(entityNames,item.label)&&typeof item.source==='string'
   &&(item.normalized===null||record(item.normalized)&&typeof item.normalized.value==='string'
    &&(item.normalized.currency===undefined||typeof item.normalized.currency==='string')))
  &&value.clauses.every(item=>{
   if(!record(item)||!span(item,source)||!Array.isArray(item.labels)||!item.labels.length||!record(item.sources))return false
   const {sources}=item
   return item.labels.every(label=>named(clauseNames,label)&&Array.isArray(sources[label])
    &&sources[label].every((entry:unknown)=>typeof entry==='string'))
  })
}

export function useEvidence(id:string|undefined,source:string[]){
 const [loaded,setLoaded]=useState<{id:string,data:Extraction}|null>(null)
 const [attempt,setAttempt]=useState(0)
 const [error,setError]=useState('')
 useEffect(()=>{
  if(!id)return
  const controller=new AbortController()
  let timer:ReturnType<typeof setTimeout>
  async function load(reviewId:string){
   try{
    const data=await request('/reviews/'+reviewId+'/extraction',(value):value is Extraction=>isExtraction(value,source),{signal:controller.signal})
    if(controller.signal.aborted)return
    setError('')
    setLoaded({id:reviewId,data})
    if(data.status==='pending')timer=setTimeout(()=>void load(reviewId),1000)
   }catch(reason){
    if(!controller.signal.aborted)setError(reason instanceof Error?reason.message:'无法读取要素，请重试。')
   }
  }
  void load(id)
  return ()=>{controller.abort();clearTimeout(timer)}
 },[id,source,attempt])
 return {data:loaded?.id===id?loaded?.data:undefined,error,retry:()=>{setError('');setAttempt(value=>value+1)}}
}

export function groupEvidence(data:Extraction|undefined,segments:ContractSegment[]){
 if(data?.status!=='available')return []
 function rowAt(start:number){
  let low=0,high=segments.length
  while(low<high){
   const middle=Math.floor((low+high)/2)
   if(segments[middle].original[1]<=start)low=middle+1
   else high=middle
  }
  return low
 }
 return [
  ...data.entities.map((item):Evidence=>({...item,
   id:'entity-'+item.label+'-'+item.start+'-'+item.end,kind:'entity',row:rowAt(item.start),name:entityNames[item.label],
   detail:[item.normalized?.value,item.normalized?.currency,item.source==='rule'?'格式规则':item.source].filter(Boolean).join(' · '),
  })),
  ...data.clauses.map((item):Evidence=>({...item,
   id:'clause-'+item.start+'-'+item.end,kind:'clause',row:rowAt(item.start),name:item.labels.map(label=>clauseNames[label]).join('、'),
   detail:Object.values(item.sources).flat().includes('semantic')?'条款语义模型':'条款规则',
  })),
 ]
}
