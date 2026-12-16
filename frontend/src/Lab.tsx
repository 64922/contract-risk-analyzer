import {useEffect,useRef,useState} from 'react'
import {FlaskConical,Play} from 'lucide-react'
import {init,use} from 'echarts/core'
import {BarChart,LineChart} from 'echarts/charts'
import {GridComponent,TooltipComponent,LegendComponent} from 'echarts/components'
import {SVGRenderer} from 'echarts/renderers'
import {compareEntities,getDataset,getExperiment,methods,names} from './labApi'
import type {ArenaResponse,Dataset,Entity,Experiment} from './labApi'
import {safeSourceUrl} from './safeUrl'
use([BarChart,LineChart,GridComponent,TooltipComponent,LegendComponent,SVGRenderer])

const colors=['#8aa2c3','#18a89d','#e0a246','#6953e3']
const preset='甲方应在十五个工作日内支付人民币伍万元整。'
const labels:Record<string,string>={PARTY:'主体',AMOUNT:'合同金额',DATE:'日期',DURATION:'期限',RATIO:'比例',SUBJECT:'标的',LOCATION:'地点'}
const splits:Record<string,string>={train:'训练集',validation:'验证集',test:'测试集'}
const kinds:Record<string,string>={sales:'买卖',service:'服务',lease:'租赁'}
const clauseLabels:Record<string,string>={PAYMENT:'付款',PERFORMANCE:'履行',ACCEPTANCE:'验收',BREACH:'违约',
 CONFIDENTIALITY:'保密',TERMINATION:'解除',DISPUTE:'争议解决'}
const origins:Record<string,string>={official:'示范文本',synthetic:'程序生成',augmented:'语义增强'}
const percent=(value:number)=>value*100
const asPercent=(value:number)=>percent(value).toFixed(2)+'%'
const asMs=(value:number)=>value.toFixed(2)+' ms'
const asMiB=(bytes:number)=> (bytes/1024**2).toFixed(1)+' MiB'

type Graph={title:string,x:string[],series:string[],values:(number|null)[][],line?:boolean}
function Chart({graph}:{graph:Graph}){
 const ref=useRef<HTMLDivElement>(null)
 const {title,x,series,values,line}=graph
 useEffect(()=>{
  if(!ref.current)return
  const chart=init(ref.current,undefined,{renderer:'svg'})
  chart.setOption({animation:false,color:line?colors.slice(1):[colors[3],colors[1],colors[2]],
   tooltip:{trigger:'axis'},legend:{right:0,top:2,itemWidth:12,itemHeight:8},
   grid:{left:46,right:32,bottom:30,top:45},
   xAxis:{type:'category',data:x,axisLabel:{fontSize:11,interval:0,hideOverlap:true}},
   yAxis:{type:'value',splitLine:{lineStyle:{color:'#edf0f8'}}},
   series:series.map((name,i)=>({name,type:line?'line':'bar',data:values[i],barMaxWidth:34,smooth:.25,itemStyle:{borderRadius:[4,4,0,0]}}))})
  const observer=new ResizeObserver(()=>chart.resize())
  observer.observe(ref.current)
  return ()=>{observer.disconnect();chart.dispose()}
 },[x,series,values,line])
 return <div className="sheet"><h3>{title}</h3>
  {values.some(values=>values.some(value=>value!==null))?<div className="plot" ref={ref}/>:<p>暂无可用记录。</p>}
 </div>
}

function useLabData<T>(load:(signal:AbortSignal)=>Promise<T>,key:unknown):{value?:T,error?:string}{
 const [state,set]=useState<{key:unknown,value?:T,error?:string}>({key})
 useEffect(()=>{
  const controller=new AbortController()
  load(controller.signal).then(value=>{
   if(!controller.signal.aborted)set({key,value})
  },(error:Error)=>{
   if(!controller.signal.aborted)set({key,error:error.message})
  })
  return ()=>controller.abort()
 },[key,load])
 return state.key===key?state:{}
}

function Overview(){
 const [attempt,retry]=useState(0)
 const state=useLabData(getExperiment,attempt)
 return state.value?<ExperimentView data={state.value}/>:<LabStatus error={state.error} retry={()=>retry(attempt+1)}/>
}

function ExperimentView({data}:{data:Experiment}){
 const trained=methods.slice(1).filter(method=>data.training[method])
 const epochs=Math.max(0,...trained.map(method=>data.training[method]!.epochs.length))
 const rounds=Array.from({length:epochs},(_,i)=>String(i+1))
 const selected=data.entity_methods[data.selected_model]
 const categories=Object.keys(selected.by_category)
 const graphs:Graph[]=[
  {title:'训练损失',x:rounds,series:trained.map(method=>names[method]),line:true,
   values:trained.map(method=>rounds.map((_,i)=>data.training[method]!.epochs[i]?.train_loss??null))},
  {title:'验证集 F1 · %',x:rounds,series:trained.map(method=>names[method]),line:true,
   values:trained.map(method=>rounds.map((_,i)=>{
    const epoch=data.training[method]!.epochs[i]
    return epoch?percent(epoch.entity_f1):null
   }))},
  {title:'模型指标 · 独立测试集 · %',x:methods.map(method=>names[method]),series:['精确率','召回率','Micro-F1'],
   values:[methods.map(method=>percent(data.entity_methods[method].overall.entity_precision)),
    methods.map(method=>percent(data.entity_methods[method].overall.entity_recall)),
    methods.map(method=>percent(data.entity_methods[method].overall.entity_f1))]},
  {title:'分实体 F1 · 独立测试集 · %',x:categories.map(key=>labels[key]??key),series:[names[data.selected_model]],
   values:[categories.map(key=>percent(selected.by_category[key].entity_f1))]},
 ]
 return <>
  <p className="notice" title={'数据摘要 '+data.dataset_sha256+' · 报告摘要 '+data.report_sha256+' · 锁摘要 '+data.lock_sha256}>
   实验 {data.run_id} · 数据 {data.dataset_version} · 评估提交 {data.code_commit.slice(0,7)}
  </p>
  <div className="metrics">{[
   ['验证集选型',names[data.selected_model]],['实体 Micro-F1',asPercent(selected.overall.entity_f1)],
   ['关键条款召回率',asPercent(data.clause_recall)],['平均每份合同推理',asMs(selected.inference.mean_ms_per_document)],
  ].map(([title,value])=><div className="sheet" key={title}>{title}<strong>{value}</strong></div>)}</div>
  <div className="chartgrid">{graphs.map(graph=><Chart key={graph.title} graph={graph}/>)}</div>
  <div className="sheet"><h3>资源开销</h3>
   <p title={data.environment.cpu}>推理耗时来自独立测试集，每份合同 · {data.environment.device.toUpperCase()} · {data.environment.threads} 线程。</p>
   <table><thead><tr><th>模型</th><th>参数量</th><th>训练峰值显存</th><th>平均推理耗时</th></tr></thead><tbody>
    {methods.map(method=>{
     const run=data.training[method]
     return <tr key={method}><td>{names[method]}{run?<details><summary>{run.run_id}</summary>
      <small>提交 {run.code_commit.slice(0,7)} · 随机种子 {run.seed} · 最佳轮次 {run.best_epoch} · {run.hardware}</small>
      <p title={run.weights_sha256}>权重摘要 {run.weights_sha256.slice(0,12)}</p>
      <ul>{Object.entries(run.config).filter(([key])=>!['labels','encoder_sha256','model'].includes(key))
       .map(([key,value])=><li key={key}>{key} {String(value)}</li>)}</ul>
     </details>:method!=='rules'&&<p>训练记录不可用</p>}</td>
      <td>{run?.parameters?.toLocaleString('zh-CN')??'—'}</td>
      <td>{run?.peak_vram_bytes==null?'—':asMiB(run.peak_vram_bytes)}</td>
      <td>{asMs(data.entity_methods[method].inference.mean_ms_per_document)}</td></tr>
    })}
   </tbody></table>
  </div>
 </>
}

function DatasetView(){
 const [attempt,retry]=useState(0)
 const state=useLabData(getDataset,attempt)
 const data=state.value
 if(!data)return <LabStatus error={state.error} retry={()=>retry(attempt+1)}/>
 const splitKeys=Object.keys(splits)
 const kindsKeys=Object.keys(kinds)
 const entityTotals=data.entity_labels.map(key=>splitKeys.reduce((total,split)=>total+data.splits[split].entity_counts[key],0))
 const originKeys=Object.keys(data.origins)
 const graphs:Graph[]=[
  {title:'合同类型',x:kindsKeys.map(key=>kinds[key]),series:['合同数'],
   values:[kindsKeys.map(key=>splitKeys.reduce((total,split)=>total+(data.splits[split].contract_types[key]??0),0))]},
  {title:'标签分布',x:data.entity_labels.map(key=>labels[key]??key),series:['实体数'],values:[entityTotals]},
  {title:'数据来源',x:originKeys.map(key=>origins[key]??key),series:['合同数'],values:[originKeys.map(key=>data.origins[key])]},
  {title:'数据划分',x:splitKeys.map(key=>splits[key]),series:['合同数'],values:[splitKeys.map(key=>data.splits[key].documents)]},
 ]
 return <>
  <p className="notice" title={'语料摘要 '+data.manifest_sha256}>
   数据 {data.version} · 划分种子 {data.seed} · 程序校验 {data.review.program_validated_documents} 份 · 人工复核 {data.review.human_reviewed_documents} 份
  </p>
  <div className="chartgrid">{graphs.map(graph=><Chart key={graph.title} graph={graph}/>)}</div>
  <Bio samples={data.samples}/>
  <div className="sheet"><details><summary>来源与划分记录</summary>
   <p>条款标签数（同一条款可有多个标签）</p>
   <table><thead><tr><th>划分</th>{Object.values(clauseLabels).map(label=><th key={label}>{label}</th>)}</tr></thead>
    <tbody>{splitKeys.map(split=><tr key={split}><th>{splits[split]}</th>
     {Object.keys(clauseLabels).map(label=><td key={label}>{data.splits[split].clause_label_counts[label]}</td>)}
    </tr>)}</tbody>
   </table>
   <ul>{Object.entries(data.sources).map(([key,source])=>{
    const url=safeSourceUrl(source.url)
    return <li key={key}>
     {key} · {splits[source.split]} · {origins[source.method]??source.method} · {source.publisher} · 版本 {source.version}
     <p>{source.annotation_source} · {source.usage}{url&&
      <> · <a href={url} target="_blank" rel="noreferrer">来源原文</a></>}</p>
    </li>
   })}</ul>
  </details></div>
 </>
}

function Bio({samples}:{samples:Dataset['samples']}){
 const [index,select]=useState(0)
 const sample=samples[index]
 return <div className="sheet"><div className="bar"><h3>BIO 标注样本</h3>
  <select aria-label="标注样本" value={index} onChange={e=>select(Number(e.target.value))}>
   {samples.map((sample,i)=><option key={sample.id} value={i}>{splits[sample.split]} · {sample.source}</option>)}
  </select></div>
  {sample?<div className="bio">{Array.from(sample.text,(char,i)=><div key={i}>{char}<p>{sample.bio[i]}</p></div>)}</div>:<p>暂无标注样本。</p>}
 </div>
}

function LabStatus({error,retry}:{error?:string,retry:()=>void}){
 return <p className="notice" role={error?'alert':'status'}>
  {error??'正在读取本机记录…'} {error&&<button className="link" onClick={retry}>重试</button>}
 </p>
}

const spanKey=({start,end,label}:Entity)=>[start,end,label].join(':')
const tagColors:Record<string,string>={DURATION:'tag2',AMOUNT:'tag4'}
function Highlight({text,spans,differences}:{text:string,spans:Entity[],differences:Set<string>|null}){
 const chars=Array.from(text)
 let cursor=0
 return <>
  {spans.map(span=>{
   const prefix=chars.slice(cursor,span.start).join('')
   cursor=span.end
   const key=spanKey(span)
   if(differences&&!differences.has(key))return null
   return <span key={key}>{!differences&&prefix}
    <span className={'tag '+(tagColors[span.label]??'')}>{span.text} · {labels[span.label]??span.label}</span>
   </span>
  })}
  {!differences&&chars.slice(cursor).join('')}
 </>
}

function Arena(){
 const [text,set]=useState(preset)
 const [input,run]=useState({text:preset})
 const [diff,only]=useState(false)
 const [state,result]=useState<{input:typeof input,value?:ArenaResponse,error?:string}>({input})
 useEffect(()=>{
  const controller=new AbortController()
  compareEntities(input.text,controller.signal).then(value=>{
   if(!controller.signal.aborted)result({input,value})
  },(error:Error)=>{
   if(!controller.signal.aborted)result({input,error:error.message})
  })
  return ()=>controller.abort()
 },[input])
 const data=state.input===input?state.value:undefined
 const error=state.input===input?state.error:undefined
 const pending=!data&&!error
 const comparable=methods.flatMap(method=>{
  const item=data?.methods[method]
  return item&&'entities'in item?[item.entities]:[]
 })
 const totals=new Map<string,number>()
 for(const entities of comparable){
  for(const key of new Set(entities.map(spanKey)))totals.set(key,(totals.get(key)??0)+1)
 }
 const differences=diff&&comparable.length>1?new Set([...totals].filter(([,count])=>count<comparable.length).map(([key])=>key)):null
 const tooLong=Array.from(text).length>512
 return <>
  <div className="sheet bar"><input aria-label="对比文本" value={text} onChange={e=>set(e.target.value)}/>
   <button className="link" disabled={pending} onClick={()=>{set(preset);run({text:preset});only(false)}}>重置样例</button>
   <button className="primary" disabled={pending||!text.trim()||tooLong} onClick={()=>run({text})}><Play size={15}/>运行对比</button></div>
  <div className="bar"><p role="status">{tooLong?'最多输入 512 个字符。':pending?'正在本机加载模型并运行对比…':'高亮显示实体 · CPU 推理耗时'}</p>
   <label><input type="checkbox" disabled={comparable.length<2} checked={!!differences} onChange={e=>only(e.target.checked)}/> 仅显示差异</label></div>
  {error&&<p className="notice" role="alert">{error}</p>}
  <div className="chartgrid">{methods.map(method=>{
   const item=data?.methods[method]
   const success=item&&'entities'in item?item:null
   const visible=success&&(!differences||success.entities.some(span=>differences.has(spanKey(span))))
   return <div className="sheet arena" key={method}>
    <div className="bar"><h3 title={success?.provenance.entity_run??success?.provenance.run_id}>{names[method]}</h3>
     <small>{success?success.entities.length+' 个实体　/　'+asMs(success.ms):'—'}</small></div>
    {success?(visible?<Highlight text={data!.text} spans={success.entities} differences={differences}/>:<p>无差异实体</p>):
     <p>{item&&'error'in item?item.error:error?'未取得推理结果':'等待本机推理'}</p>}
   </div>
  })}</div>
 </>
}
export function Lab(){
 const [tab,select]=useState(0)
 return <div className="tools lab">
  <div className="bar"><h2><FlaskConical/>NLP 实验中心</h2>
   <div className="choices">{['实验总览','数据集分析','模型竞技场'].map((title,i)=><button key={i} aria-pressed={tab===i} onClick={()=>select(i)}>{title}</button>)}</div>
  </div>
  {tab===2?<Arena/>:tab===1?<DatasetView/>:<Overview/>}
 </div>
}
