import {useEffect,useRef,useState} from 'react'
import {createRoot} from 'react-dom/client'
import * as Dialog from '@radix-ui/react-dialog'
import {domAnimation, LazyMotion, m, MotionConfig} from 'motion/react'
import {PanelLeft, LayoutDashboard, FolderOpen, Library, FlaskConical, Settings2, Upload, ArrowUpRight, FileText, ChevronRight, LockKeyhole, X, ChevronDown, Check} from 'lucide-react'
import {Art} from './Art'
import './style.css'

import {contracts,create,analyze,clauses,companies,numeral,roles,stance,type Task} from './samples'
import {getSettings} from './settingsApi'
import {Confirm,Scan,ScanReview} from './Flow'
import {contractTypes,fileFormat,listSaved,readReview,rerunReview,saveConfirmation,uploadContract,type Confirmation,type SavedReview,type ReviewList,type UploadedContract} from './contractApi'
import {Reader} from './Reader'
import {Report} from './Report'
import {SavedReport} from './SavedReport'
import {Lab} from './Lab'
import {LibraryPage,Archive,Settings} from './Tools'
import './review.css'
import './desktop.css'

const nav = [['工作台',LayoutDashboard],['合同档案',FolderOpen],['知识库',Library],['实验中心',FlaskConical],['设置',Settings2]] as const
const pages=['home','archive','library','lab','settings','confirm','scan','reader','edit','report']
const titles=['工作台','合同档案','知识库','实验中心','系统设置','审查信息','分析进度','审查工作台','修改建议','报告预览']
type Detail = {title:string,body:string,tag?:string}
type Imported = {settings:Confirmation,returnPage?:'home'|'archive'} & (
 {document:UploadedContract,saved:false,rerunId?:never}|
 {document:SavedReview,saved:false,rerunId:string}|
 {document:SavedReview,saved:true,rerunId?:never}
)
type SavedList = {status:'loading'}|{status:'ready',data:ReviewList}|{status:'error',message:string}

function Home(){
 const mode='C'
 const [initialPage,initialReview]=location.hash.slice(1).split('/')
 const offlinePreview=location.protocol==='file:'
 const restoredReview=!offlinePreview&&['scan','reader','report'].includes(initialPage)
  &&/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(initialReview??'')?initialReview:null
 const initialPageAvailable=offlinePreview||nav.length>pages.indexOf(initialPage)||initialPage==='report'||restoredReview
 const [page,setPage]=useState(pages.includes(initialPage)&&initialPageAvailable?initialPage:'home')
 const [reviewRoute,setReviewRoute]=useState(restoredReview)
 const [collapsed,collapse]=useState(false)
 const [cloud,setCloud]=useState(offlinePreview)
 const [tasks,save]=useState(()=>[0,1,2].map(i=>create(i,3-i)))
 const next=useRef(4)
 const [task,set]=useState(tasks[0])
 const [selected,select]=useState(0)
 const [imported,setImported]=useState<Imported|null>(null)
 const [reviewRestore,setReviewRestore]=useState({attempt:0,error:''})
 const [savedList,setSavedList]=useState<SavedList>({status:'loading'})
 const [listAttempt,setListAttempt]=useState(0)
 const [pending,setPending]=useState(false)
 const activeImport=useRef<symbol|null>(null)
 const [filter,setFilter]=useState('')
 const savedReviews=savedList.status==='ready'?savedList.data.recent:[]
 const riskKeys:Record<string,string>={高:'high',中:'medium',低:'low'}
 const recent=savedReviews.filter(row=>!filter||row.risk_level===riskKeys[filter])
 const go=(v:string,reviewId:string|null=null)=>{
  activeImport.current=null
  setPending(false)
  location.replace('#'+v+(reviewId?'/'+reviewId:''))
  setReviewRoute(reviewId)
  setPage(v)
  window.scrollTo(0,0)
 }
 useEffect(()=>{
  if(offlinePreview||(page!=='home'&&page!=='settings'))return
  const controller=new AbortController()
  setSavedList({status:'loading'})
  listSaved(controller.signal).then(data=>{
   if(!controller.signal.aborted)setSavedList({status:'ready',data})
  }).catch(error=>{
   if(!controller.signal.aborted)setSavedList({
    status:'error',message:error instanceof Error?error.message:'无法读取审查记录，请重试。',
   })
  })
  return ()=>controller.abort()
 },[page,offlinePreview,listAttempt])
 useEffect(()=>{
  if(offlinePreview)return
  const controller=new AbortController()
  getSettings(controller.signal).then(settings=>{
   if(!controller.signal.aborted)setCloud(settings.cloud_enhancement_default)
  }).catch(()=>{})
  return ()=>controller.abort()
 },[offlinePreview])
 const routeDocument=imported?.saved&&imported.document.id===reviewRoute?imported.document:null
 const {attempt:restoreAttempt}=reviewRestore
 useEffect(()=>{
  if(!reviewRoute||routeDocument||page==='report')return
  const controller=new AbortController()
  setReviewRestore({attempt:restoreAttempt,error:''})
  void readReview(reviewRoute,controller.signal).then(document=>{
   if(!controller.signal.aborted)setImported({document,settings:document,saved:true})
  }).catch(error=>{
   if(!controller.signal.aborted)setReviewRestore({attempt:restoreAttempt,error:error.message})
  })
  return ()=>controller.abort()
 },[page,reviewRoute,routeDocument,restoreAttempt])
 function open(t:Task,again=false){
  setImported(null)
  set(again?{...t,cloud,decisions:[0,0,0]}:t)
  select(0)
  go(again?'confirm':'reader')
 }
 function finish(enhanced:boolean){
  const t={...task,key:next.current++,date:new Date().toLocaleString('zh-CN',{hour12:false}),cloud:enhanced}
  save([t,...tasks]);set(t);go('reader')
 }
 function decide(i:number,v:number){
  const t={...task,decisions:task.decisions.map((d,j)=>i===j?v:d)}
  set(t);save(tasks.map(old=>old.key===t.key?t:old))
 }
 const data=tasks.map(analyze)
 const [detail,show]=useState<Detail|null>(null)
 const [drag,setDrag]=useState(false)
 const input=useRef<HTMLInputElement>(null)
 async function runImport(title:string,action:(current:()=>boolean)=>Promise<void>){
  if(activeImport.current)return
  const request=Symbol()
  const current=()=>activeImport.current===request
  activeImport.current=request
  setPending(true)
  try{
   await action(current)
  }catch(error){
   if(current())show({title,tag:'本机合同',body:error instanceof Error?error.message:'请重试。'})
  }finally{
   if(current()){
    activeImport.current=null
    setPending(false)
   }
  }
 }
 function pick(files:FileList|null){
  const file=files?.[0]
  if(!file||activeImport.current)return
  if(offlinePreview){
   if(files.length!==1||!file.size||!/[.](pdf|docx|txt)$/i.test(file.name)){
    show({title:'无法选择合同',body:'请一次选择一份非空的文本型 PDF、DOCX 或 TXT 文件。'})
   }else show({title:file.name,tag:'已选择文件',body:'原型仅检查文件名与大小，未读取或上传正文。请点击下方示例合同体验审查流程。'})
   return
  }
  if(files.length!==1||!file.size||!/[.](pdf|docx|txt)$/i.test(file.name)){
   show({title:'无法选择合同',tag:'本机合同',body:'请一次选择一份非空的文本型 PDF、DOCX 或 TXT 合同。'})
   return
  }
  importFile(file)
 }
 function openExample(id:number){
  if(offlinePreview){open(create(id,0),true);return}
  const name='仿真示例-'+contracts[id][0]
  const body=[name,...clauses(id,companies).map(([heading,text],i)=>'第'+numeral[i]+'条 '+heading+'\n'+text)].join('\n')
  importFile(new File([body],name+'.txt',{type:'text/plain'}),{
   contract_type:contractTypes[id],parties:[companies[0],companies[1]],
   party_roles:[roles[id][0],roles[id][1]],stance:'party_b',
  })
 }
 function importFile(file:File,example?:Omit<Confirmation,'cloud_enabled'>){
  void runImport('无法选择合同',async current=>{
   const document=await uploadContract(file)
   if(!current())return
   setImported({document,saved:false,settings:{...(example??{contract_type:'other',parties:document.suggested_parties,stance:'neutral'}),cloud_enabled:cloud}})
   go('confirm')
  })
 }
 function showSaved(document:SavedReview,returnPage:'home'|'archive'='home'){
  setImported({document,settings:document,saved:true,returnPage})
  go('confirm')
 }
 function openSaved(id:string,again:boolean,returnPage:'home'|'archive'){
  void runImport('无法读取合同',async current=>{
   const document=await readReview(id)
   if(!current())return
   if(again){
    const {contract_type,parties,party_roles,stance,cloud_enabled}=document
    setImported({document,settings:{contract_type,parties,stance,cloud_enabled,...(party_roles?.some(Boolean)?{party_roles}:{})},saved:false,rerunId:crypto.randomUUID(),returnPage})
    go('confirm')
   }else showSaved(document,returnPage)
  })
 }
 function confirmImported(){
  if(!imported)return
  if(imported.saved){go(imported.returnPage??'home');return}
  void runImport('无法保存合同',async current=>{
   const {document,settings,rerunId,returnPage}=imported
   const [a,b]=settings.party_roles??[]
   const confirmation:Confirmation=settings.party_roles
    ?{...settings,party_roles:[a?.trim()||null,b?.trim()||null]}
    :settings
   const saved=rerunId?await rerunReview(document.id,rerunId,confirmation):await saveConfirmation(document.id,confirmation)
   if(current()){
    setImported({document:saved,settings:saved,saved:true,returnPage})
    go('scan',saved.id)
   }
  })
 }
 return <div className={'app C desktop '+(collapsed?'compact':'')}>
  <nav>
   <div className="brand"><svg width="38" height="38" viewBox="0 0 40 40" aria-label="契衡"><rect width="40" height="40" rx="12" fill="#604be6"/><path d="M26 27A11 11 0 1 1 30 17M15 20h10m-5-5v10m4 0 8 7" fill="none" stroke="white" strokeWidth="3" strokeLinecap="round"/></svg><strong>契衡</strong></div>
   {nav.map(([name,Icon],i)=><button key={name} title={name} aria-label={name} aria-current={i===(pages.indexOf(page)>4?0:pages.indexOf(page))?'page':undefined}
     onClick={()=>go(pages[i])}>
     <Icon size={18}/><span>{name}</span></button>)}
  </nav>
  <main className={page==='reader'?'wide':''}>
   <header className="flex items-center justify-between">
    <div className="flex items-center gap-3"><button aria-label="切换导航" onClick={()=>collapse(!collapsed)}><PanelLeft size={18}/></button><button onClick={()=>go('home')}>契衡</button> / <b>{titles[pages.indexOf(page)]}</b></div>
    <div className="flex items-center gap-2"><LockKeyhole size={14}/>{offlinePreview?'本机原型　·　示例数据　 |　模型未连接':'本机工作台'}</div>
   </header>
   {page==='confirm'&&<Confirm task={task} set={set} start={imported?confirmImported:()=>go('scan')} imported={imported?{
    ...imported.document,settings:imported.settings,saved:imported.saved,pending,
    openReader:()=>go('reader',imported.saved?imported.document.id:null),
    openProgress:imported.saved&&imported.document.has_workflow?()=>go('scan',imported.document.id):undefined,
    returnLabel:imported.returnPage==='archive'?'返回合同档案':undefined,
    update:settings=>setImported({...imported,settings}),
   }:undefined}/>}
   {page==='scan'&&(reviewRoute
    ?<ScanReview key={reviewRoute} id={reviewRoute} filename={routeDocument?.filename} settings={routeDocument??undefined}
      metadataError={reviewRestore.error} retryMetadata={()=>setReviewRestore({attempt:restoreAttempt+1,error:''})}
      back={()=>go(imported?.returnPage??'home')} backLabel={imported?.returnPage==='archive'?'返回合同档案':'返回工作台'}
      finish={()=>go('reader',reviewRoute)}/>
    :<Scan task={task} cancel={()=>go('home')} finish={finish}/>)}
   {page==='reader'&&reviewRoute&&!routeDocument&&<div className="bar">
    {reviewRestore.error?<><span role="alert">{reviewRestore.error}</span><button onClick={()=>setReviewRestore({attempt:restoreAttempt+1,error:''})}>重试</button></>:<span role="status">正在读取合同…</span>}
    <button onClick={()=>go('home')}>返回工作台</button>
   </div>}
   {((page==='reader'&&(!reviewRoute||routeDocument))||page==='edit')&&<Reader key={imported?.saved?imported.document.id:task.key} {...{task,selected,select,decide}} go={view=>go(view,view==='report'?routeDocument?.id??null:null)} reportAvailable={offlinePreview||!!routeDocument} edit={page==='edit'} imported={imported?.saved ? imported.document : undefined}/>}
   {page==='report'&&(reviewRoute
    ?<SavedReport key={reviewRoute} id={reviewRoute} back={()=>go('reader',reviewRoute)}/>
    :offlinePreview?<Report task={task} back={()=>go('reader')}/>:<div className="bar">
     <span role="alert">缺少有效的审查任务编号，请从合同档案或审查工作台打开报告。</span>
     <button onClick={()=>go('home')}>返回工作台</button>
    </div>)}
   {page==='archive'&&<Archive tasks={tasks} remove={n=>save(tasks.filter(v=>v.key!==n))} open={open} local={offlinePreview?undefined:{busy:pending,open:(id,again)=>openSaved(id,again,'archive')}}/>}
   {page==='library'&&<LibraryPage/>}
   {page==='lab'&&<Lab/>}
   {page==='settings'&&<Settings cloud={cloud} onCloudChange={setCloud} count={tasks.length} offlinePreview={offlinePreview} manage={()=>go('archive')}/>}
   {page==='home'&&<>
   <m.section key={mode} initial={{opacity:.65,y:6}} animate={{opacity:1,y:0}} className={'hero '+(drag?'drag':'')}
    onDragOver={e=>{e.preventDefault();setDrag(true)}} onDragLeave={e=>{if(!e.currentTarget.contains(e.relatedTarget as Node))setDrag(false)}}
    onDrop={e=>{e.preventDefault();setDrag(false);pick(e.dataTransfer.files)}}>
    <Art mode={mode}/>
    <div className="relative">
     <small>AI 合同助手</small>
     <h1>{drag?'松开以选择合同':'今天，审查哪份合同？'}</h1>
     <p>识别关键条款，定位风险原文，生成修改建议。</p>
     <div className="actions flex items-center gap-4 flex-wrap">
      <button className="primary" disabled={pending} onClick={()=>input.current?.click()}><Upload size={18}/> {pending?'正在读取合同…':'上传合同'}</button>
      <span>或拖拽文件至此<br/>文本型 PDF、DOCX、TXT</span>
     </div>
    </div>
   </m.section>
   <input hidden type="file" ref={input} accept=".txt,.pdf,.docx" onChange={e=>{pick(e.target.files);e.target.value=''}}/>
   <div className="samples">
    <b>体验示例</b>
    {contracts.map(([title,type,,Icon],i)=><button key={title} disabled={pending||undefined} onClick={()=>openExample(i)}>
     <Icon size={19}/>{type}合同 <ArrowUpRight size={15}/></button>)}
   </div>
   <div className="lower">
    <aside>
     <h2>审查概览</h2>
     {[
      [offlinePreview?'审查记录':'本机已保存',offlinePreview?tasks.length:savedList.status==='ready'?savedList.data.total:'—'],
      ['待处理风险',offlinePreview?data.reduce((sum,r)=>sum+r.pending,0):(savedList.status==='ready'?savedList.data.pending_count:null)??'未就绪'],
      ['高风险合同',offlinePreview?data.filter(r=>r.level==='高').length:(savedList.status==='ready'?savedList.data.high_count:null)??'未就绪'],
     ].map(([name,value])=><div className="stat" key={name}>
       <span>{name}</span><strong>{value}</strong>
     </div>)}
    </aside>
    <article>
     <div className="flex items-center justify-between">
       <h2>最近审查</h2>
       <label className="relative"><select aria-label="风险等级" value={filter} onChange={e=>setFilter(e.target.value)}>
        <option value="">全部风险</option>{['高','中','低'].map(r=><option key={r} value={r}>{r}风险</option>)}
       </select><ChevronDown size={14} className="absolute right-2 top-3 pointer-events-none"/></label>
     </div>
     {!offlinePreview&&savedList.status==='loading'&&<p role="status">正在读取本机审查记录…</p>}
     {!offlinePreview&&savedList.status==='error'&&<p role="alert">{savedList.message}
      <button onClick={()=>setListAttempt(value=>value+1)}>重试</button>
     </p>}
     {recent.map(row=>{
      const format=fileFormat(row.filename)
      return <button className="row" disabled={pending} key={row.id}
       aria-label={row.filename+' '+format+' 已保存'} onClick={()=>openSaved(row.id,false,'home')}>
         <FileText size={19}/><b>{row.filename}</b><em>{format}</em><span>{row.risk_coverage==='reduced'?'本地规则 · 部分覆盖':row.risk_level?'已审查':'风险未就绪'}</span>
         <mark>已保存</mark><time>{new Date(row.created_at).toLocaleString('zh-CN',{hour12:false})}</time>{row.has_workflow?'继续审查':'查看正文'}<ChevronRight size={16}/>
        </button>
     })}
     {offlinePreview&&tasks.filter(t=>!filter||analyze(t).level===filter).slice(0,3).map(t=>{
       const [title,,format]=contracts[t.id]
       const {level,pending}=analyze(t)
       return <button className="row" key={t.key} onClick={()=>open(t)}>
        <FileText size={19}/><b>{title}</b><em>{format}</em><span>{stance[t.side]} · 待处理 {pending}</span>
        <mark data-level={level}>{level}风险</mark><time>{t.date}</time>继续审查<ChevronRight size={16}/>
       </button>})}
     {(!offlinePreview&&savedList.status==='ready'&&!filter&&!savedReviews.length)&&<p>暂无本机审查记录</p>}
     {!!filter&&(offlinePreview?!data.some(t=>t.level===filter):
      savedList.status==='ready'&&!recent.length)&&<p>暂无匹配的审查记录</p>}
    </article>
   </div>
   </>}
  </main>
  <Dialog.Root open={!!detail} onOpenChange={v=>{if(!v)show(null)}}>
    <Dialog.Overlay className="fixed inset-0 bg-black/40 backdrop-blur-sm"/>
    <Dialog.Content className="modal fixed left-1/2 top-1/2 -translate-1/2">
      <Dialog.Close aria-label="关闭" className="absolute right-3 top-3 p-3"><X size={18}/></Dialog.Close>
      <small>{detail?.tag??'首页原型'}</small>
      <Dialog.Title>{detail?.title}</Dialog.Title>
      <Dialog.Description>{detail?.body}</Dialog.Description>
      <Dialog.Close className="primary"><Check size={17}/>返回工作台</Dialog.Close>
    </Dialog.Content>
  </Dialog.Root>
 </div>
}
createRoot(document.getElementById('root')!).render(<MotionConfig reducedMotion="user"><LazyMotion features={domAnimation}><Home/></LazyMotion></MotionConfig>)
