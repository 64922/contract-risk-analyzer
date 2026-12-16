import {useState,useEffect,type ReactNode} from 'react'
import {ArrowRight, Check, FileText, ShieldCheck} from 'lucide-react'
import {ReactFlow,Position,Background,useReactFlow,useStoreApi} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import {Art} from './Art'
import {fileFormat,contractTypes,reviewStances,limitPartyField,type Confirmation} from './contractApi'
import {useReviewWorkflow,workflowNodes,type WorkflowNode} from './reviewWorkflow'
import {contracts,roles,stance,analyze,numeral,type Task} from './samples'

type Imported = {
 filename:string
 body:string
 settings:Confirmation
 saved:boolean
 pending:boolean
 returnLabel?:string
 openReader:()=>void
 openProgress?:()=>void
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
   <p>{imported?(imported.saved?'合同已保存':'请核对合同类型、签约主体、业务角色与审查立场。'):'已预填示例信息。切换类型可同步预览其他示例。'}</p>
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
    {name} {imported?(imported.settings.party_roles?.[i]??'审查'):(roles[id]?.[i]??'审查')}{side===i&&<Check size={16}/>}</button>)}</div>
   {parties.map((v,i)=><label className="field" key={i}>{stance[i]}
    <input readOnly={locked} value={v} onChange={e=>{
     if(imported){
      const next:[string,string]=[...imported.settings.parties]
      next[i]=limitPartyField(e.target.value)
      imported.update({...imported.settings,parties:next})
     }else set({...task,parties:parties.map((p,j)=>i===j?limitPartyField(e.target.value):p)})
    }}/></label>)}
   {imported&&parties.map((_,i)=><label className="field" key={i}>{stance[i]}业务角色
    <input readOnly={locked} placeholder="按合同填写（选填）" value={imported.settings.party_roles?.[i]??''}
     onChange={e=>{
      const next:[string|null,string|null]=[...(imported.settings.party_roles??[null,null])]
      next[i]=limitPartyField(e.target.value)||null
      imported.update({...imported.settings,party_roles:next})
     }}/></label>)}
   <label className="cloud"><ShieldCheck size={20}/>云端增强分析<input type="checkbox" checked={imported?imported.settings.cloud_enabled??false:cloud}
    disabled={locked} onChange={e=>{
     if(imported)imported.update({...imported.settings,cloud_enabled:e.target.checked})
     else set({...task,cloud:!cloud})
    }}/></label>
   <p>{imported?(imported.saved
     ?(imported.settings.cloud_enabled?'此记录已固定开启云端增强；重审时可重新选择。':'此记录已固定关闭云端增强；重审时可重新选择。')
     :(imported.settings.cloud_enabled?'开启后仅发送本地脱敏后的必要片段；无密钥、计价未核验、脱敏失败或调用失败时保留本地规则结果并标明未完成检查。':'仅执行本地规则检查，跳过语义审查、依据检索与依据核验。'))
    :cloud?'模拟主体脱敏后检索及语义核验，原型不外发数据。':'仅执行本地规则检查，跳过语义分析及检索。'}</p>
   {imported?.saved&&<div className="bar"><button onClick={imported.openReader}>查看正文</button>
    {imported.openProgress&&<button onClick={imported.openProgress}>查看审查进度</button>}
   </div>}
   <button className="primary" disabled={imported?.pending||(!imported?.saved&&parties.some(p=>!p.trim()))} onClick={start}>
    {imported?(imported.saved?(imported.returnLabel??'返回工作台'):imported.pending?'正在保存…':'确认并保存'):'开始模拟审查'} <ArrowRight size={18}/>
   </button>
  </div>
 </div>
}

const stages=[
 ['document','文档解析','9 条正文',0,0,110],
 ['elements','要素抽取','MacBERT-CRF',1,175,110],
 ['rules','风险规则','2 条命中',2,350,28],
 ['semantics','语义审查','1 条候选',2,350,192],
 ['merge','风险融合','合并同类证据',3,525,110],
 ['retrieval','混合检索','BM25 + BGE',4,700,28],
 ['verification','依据核验','核对引用',5,700,192],
 ['result','生成结果','整理清单',6,875,110]
] as const
function FitGraph(){
 const store=useStoreApi()
 const {fitView}=useReactFlow()
 useEffect(()=>{
  let timers:ReturnType<typeof setTimeout>[]=[]
  const schedule=()=>{
   timers.forEach(clearTimeout)
   // 等待浏览器布局与节点测量完成后重新适配，避免大窗口切至笔记本尺寸时节点被裁切。
   timers=[50,200,500].map(delay=>setTimeout(()=>void fitView({padding:.06}),delay))
  }
  const unsubscribe=store.subscribe((state,previous)=>{
   if(state.width!==previous.width||state.height!==previous.height)schedule()
  })
  window.addEventListener('resize',schedule)
  schedule()
  return ()=>{timers.forEach(clearTimeout);unsubscribe();window.removeEventListener('resize',schedule)}
 },[store,fitView])
 return null
}

export function Scan({task,finish,cancel}:{task:Task,finish:(cloud:boolean)=>void,cancel:()=>void}){
 const [step,set]=useState(0)
 const [failed,fail]=useState(false)
 const {cloud,id}=task
 const done=step===7
 const skip=(id:WorkflowNode)=>!cloud&&['semantics','retrieval','verification'].includes(id)
 useEffect(()=>{
  if(done||failed)return
  const t=setTimeout(()=>set(s=>!cloud&&s===3?6:s+1),1400)
  return ()=>clearTimeout(t)
 },[step,failed,done,cloud])
 const state=(id:WorkflowNode)=>{
  const phase=stages.find(([key])=>key===id)![3]
  return skip(id)?'跳过':phase<step?'完成':phase>step?'等待':failed?'中断':'运行'
 }
 return <Pipeline title={failed?'云端核验中断':done?'审查完成':stages.filter(([key,,,phase])=>phase===step&&!skip(key)).map(([,name])=>name).join(' + ')}
  mode="模拟审查" caption={`${contracts[id][0]}　·　${stance[task.side]}视角　·　${cloud?'增强模式':'本地模式'}`}
  cloud={cloud} state={state} duration={i=>state(i)==='完成'?'1.4 s':''}
  summary={i=>state(i)==='完成'?stages.find(([key])=>key===i)![2]:state(i)==='跳过'?'本地模式未执行':state(i)==='中断'?'可重试此节点':'尚无输出'}
  simulated actions={<>
   <button onClick={cancel}>{done?'回到首页':'取消审查'}</button>
   {cloud&&!done&&!failed&&<button onClick={()=>{set(5);fail(true)}}>模拟核验失败</button>}
   {failed&&<><button onClick={()=>finish(false)}>查看本地结果</button><button className="primary" onClick={()=>fail(false)}>重试核验</button></>}
   {!failed&&<button className="primary" disabled={step<3} onClick={()=>finish(done&&cloud)}>{done?'查看审查结果':step<3?'本地检查中…':'跳过演示，仅看本地结果'}<ArrowRight size={16}/></button>}
  </>}/>
}

type PipelineProps={
 title:string,mode:string,caption:string,cloud:boolean,simulated?:boolean,actions:ReactNode
 state:(id:WorkflowNode)=>string,duration:(id:WorkflowNode)=>string,summary:(id:WorkflowNode)=>string
}
function Pipeline({title,mode,caption,cloud,simulated,actions,state,duration,summary}:PipelineProps){
 const nodes=stages.map(([id,name,,,x,y])=>({
  id,position:{x,y},className:'phase-'+state(id),
  targetPosition:Position.Left,sourcePosition:Position.Right,
  data:{label:<><b>{name}</b><div>{state(id)==='完成'?(simulated?summary(id):'完成　'+duration(id)):state(id)}</div></>}
 }))
 const links:[WorkflowNode,WorkflowNode][]=[['document','elements'],['elements','rules'],['rules','merge']]
 if(cloud)links.push(['elements','semantics'],['semantics','merge'],['merge','retrieval'],['retrieval','verification'],['verification','result'])
 else links.push(['merge','result'])
 const edges=links.map(([source,target])=>({
  id:source+'-'+target,source,target,animated:state(target)==='运行',style:{stroke:state(source)==='完成'?'#41ded5':'#485572',strokeWidth:2}
 }))
 return <div className="pipeline">
  <div className="B"><div className="hero">
   <Art mode="B"/><small>契衡　/　{mode}</small>
   <h1 aria-live="polite">{title}</h1>
   <p>{caption}</p>
  </div></div>
  <div className="bar">{actions}</div>
  <div className="graph"><ReactFlow minZoom={0.3} fitView fitViewOptions={{padding:.08}} nodes={nodes} edges={edges} nodesDraggable={false} nodesConnectable={false} zoomOnScroll={false} panOnDrag={false}>
   <FitGraph/><Background color="#37496c"/></ReactFlow></div>
  <div className="sheet logs"><h3>{simulated?'执行记录 · 模拟耗时':'执行记录'}</h3>
  {stages.map(([id,name])=><details key={id}><summary>{name}　{state(id)}　{duration(id)}</summary>
   <p>{summary(id)}</p></details>)}</div>
 </div>
}

export function ScanReview({id,filename,settings,metadataError,retryMetadata,back,backLabel,finish}:{
 id:string,filename?:string,settings?:Confirmation,metadataError:string,retryMetadata:()=>void,
 back:()=>void,backLabel:string,finish:()=>void
}){
 const {snapshot,connection,message,busy,reconnect,control}=useReviewWorkflow(id)
 const status=snapshot?.status
 const active=status==='queued'||status==='running'||status==='cancelling'
 const queued=status==='queued'
 const labels={waiting:'等待',running:'运行',completed:'完成',failed:'中断',skipped:'跳过',cancelled:'已取消'}
 const stage=(id:WorkflowNode)=>snapshot?.nodes[id]
 const running=stages.find(([id])=>stage(id)?.status==='running')?.[1]
 const titles={queued:'等待本机执行',running:running??'审查进行中',cancelling:'正在取消',
  completed:'审查完成',partial:'审查部分完成',failed:'审查失败',cancelled:'审查已取消'}
 const streamStatus={open:'',loading:'正在连接进度…',reconnecting:'连接中断，正在恢复进度…',error:'暂时无法连接进度。'}
 const side=settings?stance[reviewStances.indexOf(settings.stance)]:undefined
 const caption=[filename,side&&side+'视角',settings&&(settings.cloud_enabled?'增强模式 · 云端检查按节点执行':'本地模式'),
  snapshot&&`已完成 ${snapshot.completed} / ${workflowNodes.length} 个节点`].filter(Boolean).join('　·　')
 const failedChecks=settings?.cloud_enabled
  ?workflowNodes.filter(id=>['semantics','retrieval','verification'].includes(id)&&stage(id)?.status==='failed')
  :[]
 return <Pipeline title={status?titles[status]:'读取审查任务'} mode="本机审查" caption={caption} cloud={!!settings?.cloud_enabled}
  state={i=>status==='failed'&&stage(i)?.status==='waiting'?'未执行':labels[stage(i)?.status??'waiting']}
  duration={i=>{const ms=stage(i)?.elapsed_ms;return ms==null?'':`${ms} ms`}}
  summary={i=>stage(i)?.summary||(queued?'等待执行':'尚无输出')}
  actions={<>
   <button disabled={busy||status==='cancelling'} onClick={active?()=>void control('cancel'):back}>{active?'取消审查':backLabel}</button>
   {failedChecks.length>0&&<span role="alert">云端检查未完成：{failedChecks.map(id=>stages.find(([key])=>key===id)![1]).join('、')}。已保留本地规则结果。</span>}
   {!settings&&(metadataError?<><span role="alert">{metadataError}</span><button onClick={retryMetadata}>重试读取合同</button></>:<span role="status">正在读取合同信息…</span>)}
   {streamStatus[connection]&&<span role="status">{streamStatus[connection]}</span>}
   {message&&<span role="alert">{message}</span>}
   {(connection==='error'||connection==='reconnecting')&&<button onClick={reconnect}>重新连接</button>}
   {snapshot?.retryable&&<button className="primary" disabled={busy} onClick={()=>void control('retry')}>重试失败步骤</button>}
   {snapshot?.result_available&&<button className="primary" onClick={finish}>{status==='completed'?'查看审查结果':'查看本地结果'}<ArrowRight size={16}/></button>}
  </>}/>
}
