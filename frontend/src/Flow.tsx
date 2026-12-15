import {useState,useEffect} from 'react'
import {ArrowRight, Check, FileText, ShieldCheck} from 'lucide-react'
import {ReactFlow,Position,Background,useReactFlow,useStore} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import {Art} from './Art'
import {fileFormat,contractTypes,reviewStances,type Confirmation} from './contractApi'
import {contracts,roles,stance,analyze,numeral,type Task} from './samples'

type Imported = {
 filename:string
 body:string
 settings:Confirmation
 saved:boolean
 pending:boolean
 returnLabel?:string
 openReader:()=>void
 update:(settings:Confirmation)=>void
}

export function Confirm({task,set,start,imported}:{task:Task,set:(t:Task)=>void,start:()=>void,imported?:Imported}){
 const selectedType=imported?.settings.contract_type
 const id=imported?contractTypes.indexOf(imported.settings.contract_type):task.id
 const parties=imported?.settings.parties??task.parties
 const side=imported?reviewStances.indexOf(imported.settings.stance):task.side
 const {cloud}=task
 const title=imported?.filename??contracts[id][0]
 const format=imported?fileFormat(imported.filename):contracts[id][2]
 const locked=imported?.saved||imported?.pending
 return <div className="setup">
  <div className="paper">
   <small>{imported?'合同原文':'示例原文'}　 /　 {format}</small>
   <h2>{title}</h2>
   {imported?<div className="whitespace-pre-wrap break-words">{imported.body}</div>:
    analyze(task).rows.map(([name,text],i)=><div key={i} className="mb-4"><b>第{numeral[i]}条　{name}</b><br/>{text}</div>)}
  </div>
  <div className="sheet confirm">
   <div className="fileHead"><FileText/>{title} · {format}{!imported&&' · 9 条'}</div>
   <h2>{imported?.saved?'已确认的审查信息':'确认审查信息'}</h2>
   <p>{imported?(imported.saved?'合同已保存':'请核对合同类型、签约主体与审查立场。'):'已预填示例信息。切换类型可同步预览其他示例。'}</p>
   <label className="field">合同类型<select disabled={locked} value={selectedType??id} onChange={e=>{
    if(imported)imported.update({...imported.settings,contract_type:e.target.value as Confirmation['contract_type']})
    else set({...task,id:+e.target.value})
   }}>
     {contracts.map((c,i)=><option value={imported?contractTypes[i]:i} key={i}>{c[1]}合同</option>)}
     {imported&&<option value="other">其他合同</option>}
   </select></label>
   <h3>签约主体与审查立场</h3>
   <div className="choices">{stance.map((name,i)=><button disabled={locked} aria-pressed={side===i} key={i} onClick={()=>{
    if(imported)imported.update({...imported.settings,stance:reviewStances[i]})
    else set({...task,side:i})
   }}>
    {name} {roles[id]?.[i]??'审查'}{side===i&&<Check size={16}/>}</button>)}</div>
   {parties.map((v,i)=><label className="field" key={i}>{stance[i]}
    <input readOnly={locked} maxLength={60} value={v} onChange={e=>{
     if(imported){
      const next:[string,string]=[...imported.settings.parties]
      next[i]=e.target.value
      imported.update({...imported.settings,parties:next})
     }else set({...task,parties:parties.map((p,j)=>i===j?e.target.value:p)})
    }}/></label>)}
   <label className="cloud"><ShieldCheck size={20}/>云端增强分析<input type="checkbox" checked={imported?imported.settings.cloud_enabled??false:cloud}
    disabled={!!imported} onChange={()=>set({...task,cloud:!cloud})}/></label>
   <p>{imported?'真实合同的云端分析尚未接入。':cloud?'模拟主体脱敏后检索及语义核验，原型不外发数据。':'仅执行本地规则检查，跳过语义分析及检索。'}</p>
   {imported?.saved&&<button onClick={imported.openReader}>查看正文</button>}
   <button className="primary" disabled={imported?.pending||(!imported?.saved&&parties.some(p=>!p.trim()))} onClick={start}>
    {imported?(imported.saved?(imported.returnLabel??'返回工作台'):imported.pending?'正在保存…':'确认并保存'):'开始模拟审查'} <ArrowRight size={18}/>
   </button>
  </div>
 </div>
}

const stages=[
 ['文档解析','9 条正文',0,0,110],
 ['要素抽取','MacBERT-CRF',1,175,110],
 ['风险规则','2 条命中',2,350,28],
 ['语义审查','1 条候选',2,350,192],
 ['风险融合','合并同类证据',3,525,110],
 ['混合检索','BM25 + BGE',4,700,28],
 ['依据核验','核对引用',5,700,192],
 ['生成结果','整理清单',6,875,110]
] as const
function FitGraph(){
 const width=useStore(s=>s.width)
 const {fitView}=useReactFlow()
 useEffect(()=>{if(width)void fitView({padding:.06})},[width,fitView])
 return null
}

export function Scan({task,finish,cancel}:{task:Task,finish:(cloud:boolean)=>void,cancel:()=>void}){
 const [step,set]=useState(0)
 const [failed,fail]=useState(false)
 const {cloud,id}=task
 const done=step===7
 const skip=(i:number)=>!cloud&&[3,5,6].includes(i)
 useEffect(()=>{
  if(done||failed)return
  const t=setTimeout(()=>set(s=>!cloud&&s===3?6:s+1),1400)
  return ()=>clearTimeout(t)
 },[step,failed,done,cloud])
 const state=(i:number)=>skip(i)?'跳过':stages[i][2]<step?'完成':stages[i][2]>step?'等待':failed?'中断':'运行'
 const nodes=stages.map(([name,info,,x,y],i)=>({
  id:String(i),position:{x,y},className:'phase-'+state(i),
  targetPosition:Position.Left,sourcePosition:Position.Right,
  data:{label:<><b>{name}</b><div>{state(i)==='完成'?info:state(i)}</div></>}
 }))
 const edges=[[0,1],[1,2],[2,4],[4,7],...(cloud?[[1,3],[3,4],[4,5],[5,6],[6,7]]:[])].map(([a,b])=>({
  id:a+'-'+b,source:String(a),target:String(b),animated:state(b)==='运行',style:{stroke:state(a)==='完成'?'#41ded5':'#485572',strokeWidth:2}
 })).filter(e=>!(cloud&&e.id==='4-7'))
 return <div className="pipeline">
  <div className="B"><div className="hero">
   <Art mode="B"/><small>契衡　/　模拟审查</small>
   <h1 aria-live="polite">{failed?'云端核验中断':done?'审查完成':stages.filter((s,i)=>s[2]===step&&!skip(i)).map(s=>s[0]).join(' + ')}</h1>
   <p>{contracts[id][0]}　·　{stance[task.side]}视角　·　{cloud?'增强模式':'本地模式'}</p>
  </div></div>
  <div className="bar">
   <button onClick={cancel}>{done?'回到首页':'取消审查'}</button>
   {cloud&&!done&&!failed&&<button onClick={()=>{set(5);fail(true)}}>模拟核验失败</button>}
   {failed&&<><button onClick={()=>finish(false)}>查看本地结果</button><button className="primary" onClick={()=>fail(false)}>重试核验</button></>}
   {!failed&&<button className="primary" disabled={step<3} onClick={()=>finish(done&&cloud)}>{done?'查看审查结果':step<3?'本地检查中…':'跳过演示，仅看本地结果'}<ArrowRight size={16}/></button>}
  </div>
  <div className="graph"><ReactFlow minZoom={0.3} fitView fitViewOptions={{padding:.08}} nodes={nodes} edges={edges} nodesDraggable={false} nodesConnectable={false} zoomOnScroll={false} panOnDrag={false}>
   <FitGraph/><Background color="#37496c"/></ReactFlow></div>
  <div className="sheet logs"><h3>执行记录 · 模拟耗时</h3>
  {stages.map(([name,detail],i)=><details key={name}><summary>{name}　{state(i)}　{state(i)==='完成'?'1.4 s':''}</summary>
   <p>{state(i)==='完成'?detail:state(i)==='跳过'?'本地模式未执行':state(i)==='中断'?'可重试此节点':'尚无输出'}</p></details>)}</div>
 </div>
}
