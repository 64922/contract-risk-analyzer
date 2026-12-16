import {useEffect,useState} from 'react'
import {Search, Trash2, BookOpen, Cpu, ExternalLink} from 'lucide-react'
import {analyze,amounts,stance,contracts,type Task} from './samples'
import {contractTypes,reviewStances,fileFormat,listArchive,deleteReview,type SavedSummary} from './contractApi'
import {listKnowledge,readKnowledge,searchKnowledge,knowledgeModes,type KnowledgeItem,type KnowledgeMode} from './knowledgeApi'
import {getSettings,saveSettings,getSystemStatus,testCloudConnection,type AppSettings,type SystemStatus} from './settingsApi'
import {safeSourceUrl} from './safeUrl'

const categoryChoices=[['','全部知识'],['law','法规索引'],['model_clause','示范条款'],['rule','审查规则']] as const
const kindChoices=[['','全部'],['sale','买卖'],['service','服务'],['lease','租赁'],['common','通用']] as const
const categoryLabels:Record<string,string>={law:'法规索引',model_clause:'示范条款',rule:'审查规则'}
const typeLabels:Record<string,string>={sale:'买卖',service:'服务',lease:'租赁',common:'通用'}
const modeLabels=['关键词','向量','混合检索']

export function LibraryPage(){
 const [query,set]=useState('付款')
 const [category,choose]=useState('')
 const [kind,filter]=useState('')
 const [method,mode]=useState(2)
 const [selected,pick]=useState('')
 const [items,load]=useState<KnowledgeItem[]>([])
 const [version,setVersion]=useState('')
 const [message,notice]=useState('')
 const [loading,setLoading]=useState(true)
 const [searchError,setSearchError]=useState('')
 const [attempt,retry]=useState(0)
 const [detail,setDetail]=useState<KnowledgeItem|null>(null)
 const [detailLoading,setDetailLoading]=useState(false)
 const [detailError,setDetailError]=useState('')
 const [detailAttempt,detailRetry]=useState(0)
 const [detailId,setDetailId]=useState('')
 const current=items.find(item=>item.id===selected)??items[0]
 const activeId=current?.id??''
 const searchMode:KnowledgeMode=knowledgeModes[method]
 useEffect(()=>{
  const controller=new AbortController()
  setLoading(true)
  setSearchError('')
  const trimmed=query.trim()
  const pending=trimmed
   ?searchKnowledge({query:trimmed,mode:searchMode,category:category||undefined,contract_type:kind||undefined,limit:8},controller.signal)
   :listKnowledge({category:category||undefined,contract_type:kind||undefined},controller.signal)
  pending.then(data=>{
   if(controller.signal.aborted)return
   load(data.items)
   setVersion(data.version)
   notice('message'in data&&typeof data.message==='string'?data.message:'')
  }).catch(error=>{
   if(controller.signal.aborted)return
   load([])
   notice('')
   setSearchError(error instanceof Error?error.message:'无法读取知识资料，请稍后重试。')
  }).finally(()=>{if(!controller.signal.aborted)setLoading(false)})
  return ()=>controller.abort()
 },[query,category,kind,method,attempt])
 useEffect(()=>{
  if(!activeId){
   setDetail(null)
   setDetailError('')
   setDetailId('')
   setDetailLoading(false)
   return
  }
  const controller=new AbortController()
  setDetail(null)
  setDetailError('')
  setDetailLoading(true)
  readKnowledge(activeId,controller.signal).then(data=>{
   if(controller.signal.aborted)return
   setDetail(data.item)
   setDetailId(activeId)
  }).catch(error=>{
   if(controller.signal.aborted)return
   setDetailError(error instanceof Error?error.message:'无法读取知识条目，请稍后重试。')
  }).finally(()=>{if(!controller.signal.aborted)setDetailLoading(false)})
  return ()=>controller.abort()
 },[activeId,detailAttempt])
 const markers=(item:KnowledgeItem)=>{
  if(!query.trim()||!('matched_by'in item))return ''
  const hit=(item as KnowledgeItem&{matched_by:string[]}).matched_by
  const parts:string[]=[]
  if(hit.includes('keyword'))parts.push('关键词')
  if(hit.includes('vector'))parts.push('语义相关')
  return parts.join(' ')
 }
 const emptyText=message||'未找到资料，请修改关键词或清除筛选。'
 const detailUrl=safeSourceUrl(detail?.source.url)
 return <div className="tools">
  <h2><BookOpen/>知识检索</h2>
  <div className="sheet bar"><Search size={18}/><input aria-label="检索知识" placeholder="输入付款、验收、押金或规则编号" value={query} onChange={e=>set(e.target.value)}/>
  <div className="choices">{['关键词','向量','混合检索'].map((n,i)=><button key={n} aria-pressed={method===i} onClick={()=>mode(i)}>{n}</button>)}</div></div>
  <p>{version?`知识库 ${version} · ${modeLabels[method]} · 结果按相关度排序，标记表示命中路径。`:`知识库检索 · ${modeLabels[method]} · 仅展示本机可核验来源，未命中时不虚构依据。`}</p>
  <div className="knowledge">
   <div className="sheet"><h3>知识分类</h3>
    {categoryChoices.map(([value,label])=><button key={value} className="datum" aria-pressed={value===category} onClick={()=>choose(value)}>{label}</button>)}
    <label>合同类型<select value={kind} onChange={e=>filter(e.target.value)}><option value="">全部</option>{kindChoices.slice(1).map(([value,label])=><option key={value} value={value}>{label}</option>)}</select></label>
    <button className="link" onClick={()=>{set('');choose('');filter('')}}>清除筛选</button></div>
   <div className="sheet"><h3>检索结果 · {loading||searchError?'—':items.length}</h3>
    {loading&&<p role="status">正在检索本机知识库…</p>}
    {searchError&&<p role="alert">{searchError} <button onClick={()=>retry(value=>value+1)}>重试</button></p>}
    {!loading&&!searchError&&items.map((item,i)=><button className="datum" key={item.id} aria-pressed={activeId===item.id} onClick={()=>pick(item.id)}>
     {String(i+1).padStart(2,'0')}　{item.title}<span>{categoryLabels[item.category]}{markers(item)?'　'+markers(item):''}</span></button>)}
    {!loading&&!searchError&&!items.length&&<p>{emptyText}</p>}</div>
   <div className="paper">{detailLoading?<p role="status">正在读取知识条目…</p>:
    detailError?<p role="alert">{detailError} <button onClick={()=>detailRetry(value=>value+1)}>重试</button></p>:
    detail&&detailId===activeId?<><small>{categoryLabels[detail.category]}　/　{detail.contract_types.map(kind=>typeLabels[kind]??kind).join('、')}</small>
     <h2>{detail.title}</h2>{detail.body.split('\n').map((line,i)=><p key={i}>{line}</p>)}
     <hr className="my-6"/>
     <p>来源 · {detail.source.publisher} · {detail.source.title}</p>
     <p>版本 · {detail.version}</p>
     <p>条款锚点 · {detail.clause_anchor}</p>
     <p>适用条件 · {detail.applicable_conditions}</p>
     <p>来源摘要 · {detail.source.summary}</p>
     <p>获取日期 · {detail.source.retrieved_at} · 快照 {detail.source.snapshot} · 摘要 {detail.source.snapshot_sha256.slice(0,12)}…</p>
     {detailUrl
      ?<a className="link" href={detailUrl} target="_blank" rel="noreferrer">查看公开来源 <ExternalLink size={14}/></a>
      :<p>来源快照 · {detail.source.snapshot}</p>}</>:
    <p>{searchError||(!loading&&!items.length&&!!query.trim())?'暂无资料可显示。':'请选择一条资料'}</p>}</div>
  </div>
 </div>
}

type ArchiveSource={
 busy:boolean,
 open:(id:string,again:boolean)=>void,
}
const sortOptions=['time','score','pending'] as const
const riskOptions=[
 ['high','高风险'],['medium','中风险'],['low','低风险'],
] as const

export function Archive({tasks,remove,open,local}:{
 tasks:Task[],remove:(i:number)=>void,open:(t:Task,again:boolean)=>void,local?:ArchiveSource,
}){
 const [q,set]=useState('')
 const [risk,filter]=useState('')
 const [kind,choose]=useState('')
 const [pending,confirm]=useState<string|null>(null)
 const [sort,order]=useState(0)
 const [records,load]=useState<SavedSummary[]>([])
 const [loading,setLoading]=useState(!!local)
 const [readError,setReadError]=useState('')
 const [deleteError,setDeleteError]=useState('')
 const [deleting,setDeleting]=useState(false)
 const [attempt,retry]=useState(0)
 const live=!!local
 useEffect(()=>{
  if(!live)return
  const controller=new AbortController()
  setLoading(true)
  setReadError('')
  listArchive({name:q,contract_type:kind,risk,sort:sortOptions[sort]},controller.signal)
   .then(rows=>{if(!controller.signal.aborted)load(rows)})
   .catch(error=>{if(!controller.signal.aborted)setReadError(error instanceof Error?error.message:'无法读取档案。')})
   .finally(()=>{if(!controller.signal.aborted)setLoading(false)})
  return ()=>controller.abort()
 },[live,q,risk,kind,sort,attempt])
 async function removeRow(key:string){
  if(!live){
   remove(Number(key))
   confirm(null)
   return
  }
  setDeleting(true)
  setDeleteError('')
  try{
   await deleteReview(key)
   load(rows=>rows.filter(row=>row.id!==key))
   confirm(null)
   retry(value=>value+1)
  }catch(error){
   setDeleteError(error instanceof Error?error.message:'无法删除记录，请重试。')
  }finally{
   setDeleting(false)
  }
 }
 const demoRisk=riskOptions.find(([value])=>value===risk)?.[1].charAt(0)??''
 const demoItems=local?[]:tasks.filter(t=>contracts[t.id][0].includes(q.trim())&&
  (!kind||contractTypes[t.id]===kind)&&analyze(t).level.includes(demoRisk))
 demoItems.sort((a,b)=>sort===0?b.key-a.key:sort===1?analyze(b).score-analyze(a).score:analyze(b).pending-analyze(a).pending)
 const items=local?(loading||readError?[]:records.map(row=>({
  key:row.id,title:row.filename,format:fileFormat(row.filename),
  amount:'未就绪',side:stance[reviewStances.indexOf(row.stance)],
  date:new Date(row.created_at).toLocaleString('zh-CN',{hour12:false}),
  level:row.risk_level?riskOptions.find(([value])=>value===row.risk_level)?.[1].charAt(0):undefined,
  coverage:row.risk_coverage,total:row.risk_count,
  done:row.risk_count===null||row.pending_count===null?null:row.risk_count-row.pending_count,
  open:(again:boolean)=>local.open(row.id,again),
 }))):demoItems.map(t=>{
  const {level,findings,pending:todo}=analyze(t)
  return {
   key:String(t.key),title:contracts[t.id][0],format:contracts[t.id][2],
   amount:amounts[t.id],side:stance[t.side],date:t.date,level,total:findings.length,
   coverage:null,done:findings.length-todo,open:(again:boolean)=>open(t,again),
  }
 })
 const busy=deleting||local?.busy
 return <div className="tools"><h2>合同档案　<small>{local&&(loading||readError)?'—':items.length} 份记录</small></h2>
  <div className="sheet">
  <div className="bar"><input placeholder="搜索合同名称" aria-label="合同名称" value={q} onChange={e=>set(e.target.value)}/>
   <select aria-label="合同类型" onChange={e=>choose(e.target.value)}><option value="">全部类型</option>{contracts.map((c,i)=><option value={contractTypes[i]} key={c[1]}>{c[1]}</option>)}{local&&<option value="other">其他</option>}</select>
   <select aria-label="风险筛选" onChange={e=>filter(e.target.value)}><option value="">全部风险</option>{riskOptions.map(([value,label])=><option key={value} value={value}>{label}</option>)}{local&&<option value="unavailable">风险未就绪</option>}</select>
   <select aria-label="排序" onChange={e=>order(e.target.selectedIndex)}><option>最新审查</option><option>风险指数优先</option><option>待处理优先</option></select></div>
  {loading&&<p role="status">正在读取本机审查记录…</p>}
  {readError&&<p role="alert">{readError} <button onClick={()=>retry(value=>value+1)}>重试</button></p>}
  {deleteError&&<p role="alert">{deleteError}</p>}
  <table><thead><tr>{['合同名称','金额 / 元','立场','风险','已处理','审查时间','操作'].map(n=><th key={n}>{n}</th>)}</tr></thead>
  <tbody>{items.map(row=><tr key={row.key}>
    <td><button className="link" disabled={busy} onClick={()=>row.open(false)}>{row.title}</button><em>{row.format}</em>　#{local?row.key.slice(0,8):row.key}</td>
    <td>{row.amount}</td><td>{row.side}</td>
    <td>{row.level?<mark data-level={row.level}>{row.total===null?row.level+'风险':row.level+' · '+row.total+' 项'}{row.coverage==='reduced'?' · 部分覆盖':''}</mark>:'未就绪'}</td>
    <td>{row.done===null?'未就绪':<>{row.done}/{row.total}{!!row.total&&<progress max={row.total} value={row.done}/>}</>}</td><td>{row.date}</td>
    <td><div className="bar">{pending===row.key?<><button disabled={busy} onClick={()=>{confirm(null);setDeleteError('')}}>取消</button><button disabled={busy} onClick={()=>void removeRow(row.key)}>{deleting?'正在删除…':local?'确认删除':'确认移除示例'}</button></>:<>
    <button disabled={busy} onClick={()=>row.open(true)}>重新审查</button><button disabled={busy} aria-label={'删除'+row.title} onClick={()=>{confirm(row.key);setDeleteError('')}}><Trash2 size={17}/></button></>}</div></td></tr>)}</tbody></table>
  {!loading&&!readError&&!items.length&&<p>{local?(q.trim()||risk||kind?'未找到匹配的合同。':'暂无本机审查记录。'):'未找到合同。刷新页面可恢复全部示例。'}</p>}</div>
 </div>
}

type SettingsLoad =
 |{status:'loading'}
 |{status:'ready',settings:AppSettings,data:SystemStatus}
 |{status:'error',message:string}
type ConnectionResult={status:string,message:string}
const modelNames=['MacBERT-CRF','BiLSTM-CRF','MacBERT','BGE 中文向量模型']
const formatBytes=(bytes:number)=>`${(bytes/1024**3).toFixed(1)} GB`

export function Settings({cloud,onCloudChange,count,manage,offlinePreview}:{
 cloud:boolean,onCloudChange:(value:boolean)=>void,count:number|null,manage:()=>void,offlinePreview:boolean,
}){
 const [tab,select]=useState(0)
 const [load,setLoad]=useState<SettingsLoad>({status:'loading'})
 const [attempt,retry]=useState(0)
 const [saving,setSaving]=useState(false)
 const [saveError,setSaveError]=useState('')
 const [testing,setTesting]=useState(false)
 const [connection,setConnection]=useState<ConnectionResult|null>(null)
 const [testError,setTestError]=useState('')
 useEffect(()=>{
  if(offlinePreview)return
  const controller=new AbortController()
  setLoad({status:'loading'})
  Promise.all([getSettings(controller.signal),getSystemStatus(controller.signal)])
   .then(([settings,status])=>{
    if(controller.signal.aborted)return
    setLoad({status:'ready',settings,data:status})
    onCloudChange(settings.cloud_enhancement_default)
   })
   .catch(error=>{
    if(!controller.signal.aborted)setLoad({
     status:'error',message:error instanceof Error?error.message:'无法读取本机设置与运行状态，请重试。',
    })
   })
  return ()=>controller.abort()
 },[offlinePreview,attempt,onCloudChange])
 async function updateCloud(next:boolean){
  if(load.status!=='ready')return
  const previous=load.settings
  setSaving(true)
  setSaveError('')
  setLoad({...load,settings:{...previous,cloud_enhancement_default:next}})
  try{
   const saved=await saveSettings(next)
   setLoad(current=>current.status==='ready'?{...current,settings:saved}:current)
   onCloudChange(saved.cloud_enhancement_default)
  }catch(error){
   setLoad(current=>current.status==='ready'?{...current,settings:previous}:current)
   setSaveError(error instanceof Error?error.message:'无法保存本机设置，请重试。')
  }finally{
   setSaving(false)
  }
 }
 async function checkConnection(){
  setTesting(true)
  setTestError('')
  setConnection(null)
  try{
   setConnection(await testCloudConnection())
  }catch(error){
   setTestError(error instanceof Error?error.message:'无法完成连接测试，请重试。')
  }finally{
   setTesting(false)
  }
 }
 const state=load.status==='ready'?load:null
 return <div className="tools"><h2>系统设置</h2><div className="prefs">
  <div className="sheet">{['模型服务','云端与隐私','本机存储'].map((n,i)=><button className="datum" key={n} aria-pressed={tab===i} onClick={()=>select(i)}>{n}</button>)}</div>
  <div className="sheet tools">
   {!offlinePreview&&load.status==='loading'&&<p role="status">正在读取本机设置与运行状态…</p>}
   {!offlinePreview&&load.status==='error'&&<p role="alert">{load.message} <button className="link" onClick={()=>retry(value=>value+1)}>重试</button></p>}
   {(offlinePreview||state)&&tab===0&&(offlinePreview?<><h3><Cpu/>本地推理环境</h3>
    <p>离线预览 · 无法连接本机服务，GPU、CUDA 与模型状态未接入。</p>
    {modelNames.map(n=><div className="bar record" key={n}>{n}<span>未接入</span></div>)}</>:state&&<><h3><Cpu/>本地推理环境</h3>
    <p>{state.data.gpu.status==='available'
     ?`GPU 可用 · ${state.data.gpu.device} · CUDA ${state.data.gpu.cuda_version}${state.data.gpu.memory_total_bytes?` · ${formatBytes(state.data.gpu.memory_total_bytes)}`:''}`
     :`GPU/CUDA 不可用 · ${state.data.gpu.reason}`}</p>
    <p>状态来源 · {state.data.gpu.source}</p>
    {state.data.models.map(model=><div className="bar record" key={model.id}>{model.name}
     <span>{model.available?(model.loaded?'已加载 · 当前进程':'已就绪 · 尚未加载'):`不可用 · ${model.reason}`}</span>
    </div>)}
    <p>模型状态来源 · 锁定摘要与模型文件；加载状态仅统计当前服务进程。</p></>)}
   {(offlinePreview||state)&&tab===1&&(offlinePreview?<>
    <label className="cloud">默认启用云端增强<input type="checkbox" checked={cloud} onChange={()=>onCloudChange(!cloud)}/></label>
    <p>离线预览 · 无法连接本机服务，设置不会保存，也不会发送任何内容。</p>
    <button className="primary" onClick={()=>setConnection({status:'offline',message:'离线预览无法连接本机服务，无法发起连接测试。'})}>检查 DeepSeek 连接</button>
    {(connection||testError)&&<p role={testError?'alert':'status'}>{testError||connection?.message}</p>}</>:state&&<>
    <label className="cloud">默认启用云端增强<input type="checkbox" checked={state.settings.cloud_enhancement_default} disabled={saving} onChange={e=>void updateCloud(e.target.checked)}/></label>
    <p>开启后仅发送经本地脱敏的必要片段；无法安全脱敏时停止外发。默认关闭，历史审查记录不受影响。</p>
    {state.settings.warning&&<p role="alert">{state.settings.warning}</p>}
    {saveError&&<p role="alert">{saveError}</p>}
    {saving&&<p role="status">正在保存设置…</p>}
    <button className="primary" disabled={testing} onClick={()=>void checkConnection()}>{testing?'正在检查连接…':'检查 DeepSeek 连接'}</button>
    {(connection||testError)&&<p role={testError?'alert':'status'}>{testError||connection?.message}</p>}</>)}
   {(offlinePreview||state)&&tab===2&&(offlinePreview?<>
    <h3>审查记录 · {count??'—'} 份</h3>
    <p>离线预览 · 数据仅保留在当前页面，刷新即恢复；磁盘与本机记录状态未接入。</p>
    <button className="primary" onClick={manage}>管理记录</button></>:state&&<>
    <h3>审查记录 · {state.data.records.available?state.data.records.review_count??'—':'—'} 份</h3>
    {state.data.records.available
     ?<p>待处理风险 · {state.data.records.pending_count??0} 项　·　来源 · {state.data.records.source}</p>
     :<p role="alert">{state.data.records.reason}　·　来源 · {state.data.records.source}</p>}
    {state.data.storage.available
     ?<p>本机存储盘 · 可用 {formatBytes(state.data.storage.free_bytes??0)} / 共 {formatBytes(state.data.storage.total_bytes??0)}（已用 {formatBytes(state.data.storage.used_bytes??0)}）　·　来源 · {state.data.storage.source}</p>
     :<p role="alert">{state.data.storage.reason}　·　来源 · {state.data.storage.source}</p>}
    <button className="primary" onClick={manage}>管理记录</button></>)}
  </div>
 </div></div>
}