import {useEffect,useState} from 'react'
import {request,savedReview,type SavedReview} from './contractApi'
import {record,isExtraction,type Extraction} from './reviewEvidence'
import {isRisks,type Risk,type Risks} from './reviewRisks'
import {isBasis,isDraft,type RevisionBasis,type RevisionDraft} from './reviewRevisions'

type Adoption = NonNullable<Risk['adoption']> & {
 source?:string,reason?:string,impact?:string,basis?:RevisionBasis|null,
}
export type ReportRisk=Risk & {adoption:Adoption|null}
type ReportRisks=Exclude<Risks,{status:'available'}> | (Extract<Risks,{status:'available'}> & {
 risks:ReportRisk[],rule_version?:string|null,rule_coverage?:'full'|'reduced',rule_message?:string,
})
export type ReportData = {
 status:'available',review:SavedReview,workflow_status:string|null,
 extraction:Extraction,risks:ReportRisks,
 enhancement:string|null,drafts:Record<string,RevisionDraft>,
}
type Response=ReportData|{status:'pending'|'unavailable',message:string}

function isReportAdoption(value:unknown,source:string[]){
 return value===null||record(value)
  &&(value.source===undefined||typeof value.source==='string')
  &&(value.reason===undefined||typeof value.reason==='string')
  &&(value.impact===undefined||typeof value.impact==='string')
  &&(value.basis==null||isBasis(value.basis,source))
}

function isReport(value:unknown,id:string):value is Response{
 if(!record(value))return false
 if(value.status==='pending'||value.status==='unavailable')return typeof value.message==='string'
 if(value.status!=='available'||!savedReview(id)(value.review))return false
 const source=Array.from(value.review.body)
 const {extraction,risks,enhancement,drafts}=value
 const {rule_version,rule_coverage,rule_message}=record(risks)?risks:{}
 return (value.workflow_status===null||typeof value.workflow_status==='string')
  &&isExtraction(extraction,source)&&isRisks(risks,source)
  &&(rule_version==null||typeof rule_version==='string')
  &&(rule_coverage===undefined||rule_coverage==='full'||rule_coverage==='reduced')
  &&(rule_message===undefined||typeof rule_message==='string')
  &&(risks.status!=='available'||risks.risks.every(({adoption})=>isReportAdoption(adoption,source)))
  &&(enhancement===null||typeof enhancement==='string')
  &&record(drafts)&&Object.values(drafts).every(draft=>isDraft(draft,source))
}

export function useReport(id:string){
 const [data,setData]=useState<Response>()
 const [error,setError]=useState('')
 const [attempt,setAttempt]=useState(0)
 useEffect(()=>{
  const abort=new AbortController()
  let timer:ReturnType<typeof setTimeout>|undefined
  async function load(){
   try{
    const result=await request('/reviews/'+id+'/report',(value):value is Response=>isReport(value,id),{signal:abort.signal})
    if(abort.signal.aborted)return
    setData(result)
    if(result.status==='pending')timer=setTimeout(()=>void load(),1000)
   }catch(reason){
    if(!abort.signal.aborted)setError(reason instanceof Error?reason.message:'无法读取报告，请重试。')
   }
  }
  void load()
  return ()=>{abort.abort();clearTimeout(timer)}
 },[id,attempt])
 const retry=()=>{setError('');setData(undefined);setAttempt(value=>value+1)}
 return {data,error,retry}
}
