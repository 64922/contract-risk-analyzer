import {useEffect,useState} from 'react'
import {Search, Trash2, BookOpen, Cpu, ExternalLink} from 'lucide-react'
import {analyze,amounts,stance,contracts,type Task} from './samples'
import {contractTypes,reviewStances,fileFormat,listArchive,deleteReview,type SavedSummary} from './contractApi'

const knowledge=[
 ['审查规则','买卖','PAY-001 · 回款周期','核对付款期限和起算条件。示例中收款方等待 180 日，需确认是否影响资金安排。','付款 回款 账期 资金'],
 ['示范条款','买卖','分期支付安排','甲方应在验收后 30 日内支付尾款，并在转账后提供银行回单。','付款 回款 账期 支付'],
 ['法规索引','买卖','合同编 · 买卖合同','这是法规索引样张。正式版本须核验来源、版本与适用条件，当前不提供条文结论。','付款 买卖'],
 ['示范条款','服务','服务成果交付','双方应依据附件列明的功能清单进行验收。','验收 服务 交付'],
 ['审查规则','服务','ACC-001 · 验收标准','检查验收是否有双方可核对的明确条件。','验收 服务 交付'],
 ['审查规则','租赁','DEP-001 · 押金返还','核对退租后的押金退还期限、收款账户和扣款条件。','租赁 押金 退租'],
 ['审查规则','通用','BRE-002 · 违约金','核对计费基数、计费期间及累计上限。','违约金 逾期'],
 ['审查规则','通用','SEM-003 · 合同变更','检查单方变更是否影响工期及费用。','修改 变更 调整']
]

export function LibraryPage(){
 const [query,set]=useState('付款')
 const [category,choose]=useState('')
 const [kind,filter]=useState('')
 const [method,mode]=useState(2)
 const [selected,pick]=useState('')
 const q=query.trim().toLowerCase()
 const items=knowledge.map(item=>{
  const exact=(item[2]+item[3]).toLowerCase().includes(q)
  const semantic=item[4].includes(q)
  return {item,exact,semantic,weight:[+exact,+semantic,+exact + +semantic][method]}
 }).filter(({item,weight})=>weight&&item[0].includes(category)&&item[1].includes(kind)).sort((a,b)=>b.weight-a.weight)
 const current=items.find(r=>r.item[2]===selected)?.item??items[0]?.item
 return <div className="tools">
  <h2><BookOpen/>知识检索</h2>
  <div className="sheet bar"><Search size={18}/><input aria-label="检索知识" placeholder="输入付款、验收、押金或规则编号" value={query} onChange={e=>set(e.target.value)}/>
  <div className="choices">{['关键词','向量','混合检索'].map((n,i)=><button key={n} aria-pressed={method===i} onClick={()=>mode(i)}>{n}</button>)}</div></div>
  <p>演示检索 · 关键词匹配原文，向量模式用预设关联词模拟，混合模式优先展示两路均命中的资料。</p>
  <div className="knowledge">
   <div className="sheet"><h3>知识分类</h3>
    {['','法规索引','示范条款','审查规则'].map(t=><button key={t} className="datum" aria-pressed={t===category} onClick={()=>choose(t)}>{t||'全部知识'}</button>)}
    <label>合同类型<select value={kind} onChange={e=>filter(e.target.value)}><option value="">全部</option>{['买卖','服务','租赁','通用'].map(n=><option key={n}>{n}</option>)}</select></label>
    <button className="link" onClick={()=>{set('');choose('');filter('')}}>清除筛选</button></div>
   <div className="sheet"><h3>检索结果 · {items.length}</h3>
    {items.map(({item,semantic,exact},i)=><button className="datum" key={item[2]} aria-pressed={current===item} onClick={()=>pick(item[2])}>
     0{i+1}　{item[2]}<span>{item[0]}　{exact&&method!==1?'关键词 ':''}{semantic&&method!==0?'语义相关':''}</span></button>)}
    {!current&&<p>未找到资料，请修改关键词或清除筛选。</p>}</div>
   <div className="paper">{current?<><small>{current[0]}　/　{current[1]}</small><h2>{current[2]}</h2>{current[3]}
   <hr className="my-6"/><p>来源 · 契衡演示资料 V2</p>
   <a className="link" href={current[0]==='法规索引'?'https://flk.npc.gov.cn/':'https://htsfwb.samr.gov.cn/'} target="_blank" rel="noreferrer">前往公开资料库检索 <ExternalLink size={14}/></a></>:'请选择一条资料'}</div>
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

export function Settings({cloud,toggle,count,manage,offlinePreview}:{cloud:boolean,toggle:()=>void,count:number|null,manage:()=>void,offlinePreview:boolean}){
 const [tab,select]=useState(0)
 const [tested,test]=useState(false)
 return <div className="tools"><h2>系统设置</h2><div className="prefs">
  <div className="sheet">{['模型服务','云端与隐私','本机存储'].map((n,i)=><button className="datum" key={n} aria-pressed={tab===i} onClick={()=>select(i)}>{n}</button>)}</div>
  <div className="sheet tools">
   {tab===0&&<><h3><Cpu/>本地推理环境</h3><p>设备记录 · RTX 4060 Laptop / 8 GB　实时 GPU 状态未连接</p>
    {['MacBERT-CRF','BiLSTM-CRF','MacBERT','BGE 中文向量模型'].map(n=><div className="bar record" key={n}>{n}<span>尚未加载</span></div>)}</>}
   {tab===1&&<><label className="cloud">默认启用云端增强演示<input type="checkbox" checked={cloud} onChange={toggle}/></label>
    <p>仅模拟脱敏和调用流程。当前没有发送任何合同内容。</p>
    <button className="primary" onClick={()=>test(true)}>检查 DeepSeek 连接</button>
    {tested&&<p role="status">原型未连接后端，无法发起真实连接测试。</p>}</>}
   {tab===2&&<><h3>审查记录 · {count??'—'} 份</h3><p>{offlinePreview?'数据仅保留在当前页面，刷新即恢复。磁盘可用空间待接入本地服务。':'审查记录存储在本机。'}</p><button className="primary" onClick={manage}>管理记录</button></>}
  </div>
 </div></div>
}