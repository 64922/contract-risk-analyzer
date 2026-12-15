import {useMemo,useRef,useState,useLayoutEffect} from 'react'
import * as Dialog from '@radix-ui/react-dialog'
import {Download,Sparkles,FileSearch,Send,Check,BookOpen,X,Search} from 'lucide-react'
import {fileFormat,type SavedReview} from './contractApi'
import {contracts,stance,analyze,numeral,status,type Task} from './samples'

type Props={task:Task,selected:number,select:(i:number)=>void,edit:boolean,decide:(i:number,v:number)=>void,go:(v:string)=>void,imported?:SavedReview}
export function Reader({task,selected,select,edit,decide,go,imported}:Props){
 const {id,side,cloud}=task
 const demo=imported?null:analyze(task)
 const documentRows=useMemo(()=>{
  if(!imported)return []
  const source=Array.from(imported.body)
  return imported.parsed.segments.map(({kind,chapter,page,paragraph,original:[start,end]},i):[string,string,string,string]=>{
   const anchor=page===null?`第${paragraph??i+1}段`:`第${page}页`
   const name=[anchor,chapter,kind==='table'?'表格':null].filter(Boolean).join(' · ')
   return [name,source.slice(start,end).join(''),'','']
  })
 },[imported])
 const rows=demo?.rows??documentRows
 const findings=demo?.findings??[]
 const score=demo?.score??0
 const pending=demo?.pending??0
 const title=imported?.filename??contracts[id][0]
 const f=findings[selected]
 const initialRow=f?.row??0
 const [tab,switchTab]=useState(0)
 const [focus,setFocus]=useState(initialRow)
 const [question,ask]=useState('')
 const [asked,answer]=useState('')
 const [original,view]=useState(false)
 const [zoom,scale]=useState(100)
 const [query,search]=useState('')
 const [level,filter]=useState('')
 const [state,setStatus]=useState('')
 const [sort,order]=useState(false)
 const [left,setLeft]=useState(165)
 const [right,setRight]=useState(360)
 const container=useRef<HTMLDivElement>(null)
 const paper=useRef<HTMLDivElement>(null)
 const keywords=['甲方 乙方 谁','标的','金额 多少钱','日期 何时','风险 付款 验收 押金','保密','争议','违约','变更']
 const hit=asked?rows.findIndex(([name],i)=>[name,...(keywords[i]?.split(' ')??[])].some(w=>asked.includes(w))):-1
 function locate(i:number){
  setFocus(i);view(false)
  const node=document.getElementById('section'+i)
  const el=paper.current
  if(node&&el)el.scrollTop+=node.getBoundingClientRect().top-el.getBoundingClientRect().top-(el.clientHeight-node.clientHeight)/2
 }
 useLayoutEffect(()=>{locate(initialRow)},[initialRow,imported?.id])
 const results=rows.map(([name,text],i)=>query.trim()&&(name+text).includes(query.trim())?i:-1).filter(i=>i>=0)
 function openOriginal(){
  if(!imported){view(!original);return}
  const url='/api/documents/'+imported.document_id+'/original'
  if(fileFormat(imported.filename)==='PDF')window.open(url,'_blank','noopener,noreferrer')
  else window.location.assign(url)
 }
 function resize(first:boolean){
  const adjust=(x:number)=>first?setLeft(Math.max(132,Math.min(235,x))):setRight(Math.max(316,Math.min(480,x)))
  return <div role="separator" aria-label={first?'目录宽度':'面板宽度'} aria-orientation="vertical" tabIndex={0}
   onKeyDown={e=>{if(['ArrowLeft','ArrowRight'].includes(e.key))adjust((first?left:right)+(first===(e.key==='ArrowRight')?12:-12))}}
   onPointerDown={e=>e.currentTarget.setPointerCapture(e.pointerId)}
   onPointerMove={e=>{
    if(!e.currentTarget.hasPointerCapture(e.pointerId))return
    const rect=container.current!.getBoundingClientRect()
    adjust(first?e.clientX-rect.left:rect.right-e.clientX)
   }}/>
 }
 const shown=findings.filter(r=>(!level||level===r.level)&&(!state||state===status[r.state])).sort((a,b)=>sort?a.row-b.row:b.points-a.points)
 return <>
  <div className="bar readerHead"><b>{title}</b>{imported?<span>已保存 · 合同原文</span>:
   <span>{stance[side]}视角 · {cloud?'增强审查':'仅本地 · 未执行语义核验'} · 已处理 {findings.length-pending}/{findings.length}</span>}
   <button className="primary" disabled={!!imported} onClick={()=>go('report')}><Download size={16}/>{imported?'导出报告（未就绪）':'导出报告'}</button></div>
  <div className="reader" ref={container} style={{gridTemplateColumns:left+'px 14px minmax(0,1fr) 14px '+right+'px'}}>
   <div className="index sheet">
    <h3><BookOpen size={16}/>合同目录</h3>
    {rows.map(([name],i)=><button key={i} aria-pressed={focus===i} onClick={()=>locate(i)}>{'0'+(i+1)}　{name}{findings.some(r=>r.row===i)?' •':''}</button>)}
   </div>
   {resize(true)}
   <div className="document">
    <div className="bar"><form onSubmit={e=>{e.preventDefault();if(results.length)locate(results[(results.indexOf(focus)+1)%results.length])}}>
      <button aria-label="搜索下一处"><Search size={15}/></button><input placeholder="查找原文" aria-label="查找原文" value={query} onChange={e=>search(e.target.value)}/>{query&&results.length+' 处'}</form>
     <button aria-label="缩小" onClick={()=>scale(Math.max(80,zoom-10))}>−</button>{zoom}%
     <button aria-label="放大" onClick={()=>scale(Math.min(150,zoom+10))}>＋</button>
     <button onClick={openOriginal}>
      {imported?'查看原件':original?'返回标注':'原件样张'}<FileSearch size={16}/></button></div>
    <div ref={paper} className="paper" style={{fontSize:17*zoom/100}}>
    <h2>{title}</h2>
    {rows.map(([name,text,value],i)=>{
     const [before,after]=value?text.split(value):[text,'']
     const finding=findings.find(r=>r.row===i)
     return <button key={i} id={'section'+i} className={'paragraph '+(!original&&focus===i?'selected':'')}
      onClick={()=>{setFocus(i);view(false)
       if(finding){select(finding.i);switchTab(0);filter('');setStatus('')
        requestAnimationFrame(()=>document.getElementById('risk'+i)?.scrollIntoView({block:'nearest'}))}
       else if(!imported)switchTab(1)}}>
      <b>{imported?name:`第${numeral[i]}条　${name}`}</b>
      {imported?<span className="whitespace-pre-wrap break-words">{text}</span>:original?text:<>{before}<span className={tab===1?'entity':finding?'flag':''}>{value}</span>{after}</>}
     </button>
    })}
    </div>
   </div>
   {resize(false)}
   <div className="sheet inspector">
    <div className="choices">{['风险审查','要素透视','AI 问答'].map((n,i)=><button key={n} aria-pressed={tab===i} onClick={()=>{switchTab(i);view(false)}}>{n}</button>)}</div>
    {imported?<p>{['尚无风险审查结果。','要素透视尚未就绪。','合同问答尚未就绪。'][tab]}</p>:<>
    {tab===0&&<>
     <details className="scorebox"><summary><strong>{score}</strong> 综合风险指数　/ 100</summary>
      <p>演示权重 · 每项高 32、中 16、低 6，合计上限 100。处理状态不改变原始评分。</p>
      {findings.map(r=><p key={r.i}>{r.title}　+{r.points}</p>)}</details>
     <div className="filters">
      <select aria-label="风险级别" value={level} onChange={e=>filter(e.target.value)}><option value="">所有级别</option>{['高','中','低'].map(n=><option key={n} value={n}>{n}风险</option>)}</select>
      <select aria-label="处理状态" value={state} onChange={e=>setStatus(e.target.value)}><option value="">全部状态</option>{status.map(n=><option key={n}>{n}</option>)}</select>
      <button onClick={()=>order(!sort)}>{sort?'原文顺序':'风险优先'} ⇅</button>
     </div>
     {!shown.length&&<p>没有匹配的风险，请调整筛选。</p>}
     {shown.map(r=><div className="finding" id={'risk'+r.row} key={r.i} data-active={r.i===selected}>
       <button onClick={()=>{select(r.i);locate(r.row)}}>
        <mark data-level={r.level}>{r.level}风险</mark>　{r.source} · {status[r.state]}
        <h3>{r.title}</h3>第{numeral[r.row]}条 · {r.name} ↗
       </button>
       {selected===r.i&&<>
        <p>{r.reason}</p>
        <details><summary>审查依据 · {r.rule}</summary><p>示例业务检查 · 关注「{r.value}」。{cloud?'对照模拟审查清单。':'未执行云端核验。'}不构成法律意见。</p></details>
        <div className="bar"><button className="primary" onClick={()=>{locate(r.row);go('edit')}}><Sparkles size={16}/>修改建议</button>
        <button onClick={()=>decide(r.i,r.state?0:2)}>{r.state?'恢复待处理':'忽略'}</button></div>
       </>}
     </div>)}
    </>}
    {tab===1&&<>
      <h3>关键要素 · {rows.length}</h3>
      {rows.map(([, ,v,label],i)=><button className="datum" key={i} aria-pressed={focus===i} onClick={()=>locate(i)}>
       <span>{label}　/　第{numeral[i]}条</span>{v}
      </button>)}
    </>}
    {tab===2&&<>
     <h3><Sparkles size={17}/>询问这份合同</h3>
     <p>本地示例按关键词定位条款。</p>
     {['合同金额是多少？','保密期限有多久？','违约金怎么算？'].map(q=><button key={q} className="datum" onClick={()=>answer(q)}>{q}</button>)}
     {asked&&<div aria-live="polite" className="answer"><b>{asked}</b><p>{hit<0?'未找到对应条款，请换一个关键词。':rows[hit][1]}</p>
     {hit>=0&&<button className="link" onClick={()=>locate(hit)}>第{numeral[hit]}条 ↗</button>}</div>}
     <form className="bar" onSubmit={e=>{e.preventDefault();answer(question.trim());ask('')}}><input aria-label="合同问题" placeholder="输入问题" value={question} onChange={e=>ask(e.target.value)}/><button aria-label="发送"><Send size={17}/></button></form>
    </>}
    </>}
   </div>
  </div>
  {f&&<Dialog.Root open={edit} onOpenChange={v=>{if(!v)go('reader')}}>
   <Dialog.Overlay className="fixed inset-0 bg-slate-950/15"/>
   <Dialog.Content className="drawer fixed right-0 top-0">
    <Dialog.Close aria-label="关闭" className="float-right"><X/></Dialog.Close>
    <small>第{numeral[f.row]}条　/　{f.rule}</small><Dialog.Title>{f.title}</Dialog.Title>
    <Dialog.Description>{f.reason}</Dialog.Description>
    <div className="old">原文　{f.before}<del>{f.value}</del>{f.after}</div>
    <div className="new">建议　{f.before}<ins>{f.change}</ins>{f.after}</div>
    <p>采纳后写入审查报告，原文件保持不变。</p>
    <div className="bar"><button onClick={()=>{decide(selected,2);go('reader')}}>忽略建议</button>
    <button className="primary" onClick={()=>{decide(selected,1);go('reader')}}><Check size={16}/>采纳并记入报告</button></div>
   </Dialog.Content>
  </Dialog.Root>}
 </>
}