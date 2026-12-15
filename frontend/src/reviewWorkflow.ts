import {useEffect,useState} from 'react'
import {request} from './contractApi'

export const workflowNodes=['document','elements','rules','semantics','merge','retrieval','verification','result'] as const
export type WorkflowNode=typeof workflowNodes[number]
const nodeStates=['waiting','running','completed','failed','skipped','cancelled'] as const
const workflowStates=['queued','running','cancelling','completed','partial','failed','cancelled'] as const
type NodeState=typeof nodeStates[number]
type Stage={status:NodeState,summary:string,elapsed_ms:number|null}
export type Workflow={
 sequence:number
 attempt:number
 status:typeof workflowStates[number]
 completed:number
 result_available:boolean
 retryable:boolean
 nodes:Record<WorkflowNode,Stage>
}

const isObject=(value:unknown):value is Record<string,unknown>=>typeof value==='object'&&value!==null
const oneOf=(values:readonly string[],value:unknown)=>typeof value==='string'&&values.includes(value)
const isCount=(value:unknown)=>typeof value==='number'&&Number.isSafeInteger(value)&&value>=0
function isWorkflow(value:unknown):value is Workflow{
 if(!isObject(value)||!isObject(value.nodes))return false
 const {nodes}=value
 return isCount(value.sequence)&&isCount(value.attempt)&&isCount(value.completed)
  &&oneOf(workflowStates,value.status)&&typeof value.retryable==='boolean'&&typeof value.result_available==='boolean'
  &&workflowNodes.every(name=>{
   const stage=nodes[name]
   return isObject(stage)&&oneOf(nodeStates,stage.status)&&typeof stage.summary==='string'
    &&(stage.elapsed_ms===null||isCount(stage.elapsed_ms))
  })
}

const path=(id:string)=>`/reviews/${id}/workflow`

export function useReviewWorkflow(id:string){
 const [snapshot,setSnapshot]=useState<Workflow|null>(null)
 const [connection,setConnection]=useState<'loading'|'open'|'reconnecting'|'error'>('loading')
 const [message,setMessage]=useState('')
 const [refresh,setRefresh]=useState(0)
 const [busy,setBusy]=useState(false)
 const update=(value:Workflow)=>setSnapshot(previous=>previous&&previous.sequence>value.sequence?previous:value)

 useEffect(()=>{
  const controller=new AbortController()
  let finished=false
  let receivedEvent=false
  let closed=false
  const source=new EventSource('/api'+path(id)+'/events')
  source.onopen=()=>setConnection('open')
  source.addEventListener('settled',()=>{
   if(closed)return
   finished=true
   source.close()
   setMessage('')
   setConnection('open')
  })
  source.addEventListener('workflow',event=>{
   try{
    const value:unknown=JSON.parse(event.data)
    if(isWorkflow(value)){
     receivedEvent=true
     update(value)
     setConnection('open')
     return
    }
   }catch{
    // 无效事件可通过重新读取任务快照恢复。
   }
   source.close()
   setConnection('error')
   setMessage('无法读取审查事件，请重新连接。')
  })
  source.onerror=()=>{
   if(!finished&&!closed)setConnection(source.readyState===EventSource.CLOSED?'error':'reconnecting')
  }
  void request(path(id),isWorkflow,{signal:controller.signal}).then(value=>{
   if(!closed)update(value)
  }).catch(error=>{
   if(!closed&&!receivedEvent){
    setMessage(error.message)
    setConnection('error')
   }
  })
  return ()=>{
   closed=true
   controller.abort()
   source.close()
  }
 },[id,refresh])

 const reconnect=()=>{
  setConnection('loading')
  setMessage('')
  setRefresh(value=>value+1)
 }
 const control=async(action:'cancel'|'retry')=>{
  if(busy||!snapshot)return
  setBusy(true)
  setMessage('')
  try{
   const value=await request(path(id)+(action==='cancel'?'/cancel':`/retries/${snapshot.attempt+1}`),isWorkflow,{method:'PUT'})
   update(value)
   if(action==='retry')reconnect()
  }catch(error){
   setMessage(error instanceof Error?error.message:'操作未完成，请重试。')
  }finally{
   setBusy(false)
  }
 }
 return {snapshot,connection,message,busy,reconnect,control}
}
