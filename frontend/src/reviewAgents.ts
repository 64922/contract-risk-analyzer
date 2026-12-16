import {useEffect,useState} from 'react'
import {request} from './contractApi'
import {record} from './reviewEvidence'

export type AgentRun={status:'pending'|'unavailable'|'disabled'|'available'|'partial',message:string}
const isAgentRun=(value:unknown):value is AgentRun=>{
 if(!record(value))return false
 return typeof value.message==='string'
  &&['pending','unavailable','disabled','available','partial'].includes(String(value.status))
}

export function useAgents(id:string|undefined){
 const [data,setData]=useState<AgentRun>()
 useEffect(()=>{
  if(!id)return
  const controller=new AbortController()
  request('/reviews/'+id+'/agents',isAgentRun,{signal:controller.signal})
   .then(value=>{if(!controller.signal.aborted)setData(value)})
   .catch(()=>{if(!controller.signal.aborted)setData(undefined)})
  return ()=>controller.abort()
 },[id])
 return data
}
