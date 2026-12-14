import {useEffect,useRef,useState} from 'react'
import {FlaskConical,Play} from 'lucide-react'
import {init,use} from 'echarts/core'
import {BarChart,LineChart} from 'echarts/charts'
import {GridComponent,TooltipComponent,LegendComponent} from 'echarts/components'
import {SVGRenderer} from 'echarts/renderers'
use([BarChart,LineChart,GridComponent,TooltipComponent,LegendComponent,SVGRenderer])

const names=['规则','BiLSTM-CRF','MacBERT','MacBERT-CRF']
const colors=['#8aa2c3','#18a89d','#e0a246','#6953e3']
const preset='甲方应在十五个工作日内支付人民币伍万元整。'
const parts=['甲方','应在','十五个工作日','内支付','人民币伍万元整','。']
const tags=['主体','','期限','','金额','']
const labels=['合同金额','日期','期限','比例','主体','标的']
const graphs=[
 ['训练损失',['1','2','3','4','5'],names.slice(1),[[2.2,1.7,1.3,1,.8],[1.9,1.3,.7,.52,.36],[1.7,.9,.54,.32,.21]]],
 ['验证集 F1 · %',['1','2','3','4','5'],names.slice(1),[[38,52,63,70,74],[48,65,76,80,83],[52,68,80,84,86]]],
 ['模型指标 · %',names,['P','R','F1'],[[70,78,85,88],[48,70,81,84],[57,74,83,86]]],
 ['分实体 F1 · %',labels,['MacBERT-CRF'],[[94,91,86,89,77,79]]],
 ['合同类型',['买卖','服务','租赁'],['片段数'],[[2100,1600,1300]]],
 ['标签分布',labels,['实体数'],[[2800,1500,1800,650,2300,900]]],
 ['数据来源',['示范文本','程序生成','语义增强'],['片段数'],[[500,3200,1300]]],
 ['数据划分',['训练集','验证集','测试集'],['片段数'],[[4500,200,300]]]
] as const
function Chart({index}:{index:number}){
 const ref=useRef<HTMLDivElement>(null)
 const [title,x,series,values]=graphs[index]
 useEffect(()=>{
  const chart=init(ref.current!,undefined,{renderer:'svg'})
  chart.setOption({animation:false,color:index<2?colors.slice(1):[colors[3],colors[1],colors[2]],
   tooltip:{trigger:'axis'},legend:{right:0,top:2,itemWidth:12,itemHeight:8},
   grid:{left:46,right:32,bottom:30,top:45},xAxis:{type:'category',data:x,axisLabel:{fontSize:11}},
   yAxis:{type:'value',splitLine:{lineStyle:{color:'#edf0f8'}}},
   series:series.map((name,i)=>({name,type:index<2?'line':'bar',data:values[i],barMaxWidth:34,smooth:.25,itemStyle:{borderRadius:[4,4,0,0]}}))})
  const observer=new ResizeObserver(()=>chart.resize())
  observer.observe(ref.current!)
  return ()=>{observer.disconnect();chart.dispose()}
 },[index])
 return <div className="sheet"><h3>{title}</h3><div className="plot" ref={ref}/></div>
}

function Arena(){
 const [text,set]=useState(preset)
 const [input,run]=useState(preset)
 const [diff,only]=useState(false)
 const demo=input===preset
 const predictions=[[4],[2,4],[0,4],[0,2,4]]
 return <>
  <div className="sheet bar"><input aria-label="对比文本" value={text} onChange={e=>set(e.target.value)}/>
   <button className="link" onClick={()=>{set(preset);run(preset)}}>重置样例</button>
   <button className="primary" disabled={!text.trim()} onClick={()=>run(text.trim())}><Play size={15}/>运行对比</button></div>
  <div className="bar"><p>{demo?'预设标注样张 · 高亮显示实体，耗时为示意值。':'自定义输入仅演示数字规则，神经网络待训练。'}</p>
   {demo&&<label><input type="checkbox" checked={diff} onChange={()=>only(!diff)}/> 仅显示差异</label>}</div>
  <div className="chartgrid">{names.map((name,i)=><div className="sheet arena" key={i}>
   <div className="bar"><h3>{name}</h3><small>{demo?predictions[i].length+' 个实体　/　'+[1,12,36,41][i]+' ms':'—'}</small></div>
   {demo?parts.map((s,j)=>diff&&predictions.every(v=>v.includes(j)===predictions[0].includes(j))?null:
   predictions[i].includes(j)?<span key={j} className={'tag tag'+j}>{s} · {tags[j]}</span>:s):
    i?'尚未接入模型权重':(input.match(/[\d,]+\s*(?:元|日|天|%)/g)||['无匹配项']).join(' · ')}
  </div>)}</div>
 </>
}
function Bio(){
 const [sample,select]=useState(0)
 const [words,labels]=[[parts,tags],[['乙方','应在','2026年12月20日','前交付。'],['主体','','日期','']],[['甲方','应于退租后','7日','内退还押金。'],['主体','','期限','']]][sample]
 return <div className="sheet"><div className="bar"><h3>BIO 标注样本 · {words.join('')}</h3>
 <select aria-label="标注样本" onChange={e=>select(e.target.selectedIndex)}><option>付款示例</option><option>交付示例</option><option>退租示例</option></select></div>
 <div className="bio">{words.map((s,j)=>[...s].map((ch,i)=><div key={j+'-'+i}>{ch}<p>{labels[j]?(i?'I-':'B-')+labels[j]:'O'}</p></div>))}</div></div>
}

export function Lab(){
 const [tab,select]=useState(0)
 return <div className="tools lab">
  <div className="bar"><h2><FlaskConical/>NLP 实验中心</h2>
   <div className="choices">{['实验总览','数据集分析','模型竞技场'].map((t,i)=><button key={i} aria-pressed={tab===i} onClick={()=>select(i)}>{t}</button>)}</div>
  </div>
  <p className="notice">模拟数据 · 模型尚未训练，以下数值只展示界面布局，请勿用作实验结果。</p>
  {tab===2?<Arena/>:<>
   {!tab&&<div className="metrics">{['示例最佳模型','实体 F1','关键条款召回率','平均推理耗时'].map((t,i)=><div className="sheet" key={t}>{t}<strong>{['MacBERT-CRF','86%','82%','41 ms'][i]}</strong></div>)}</div>}
   <div className="chartgrid">{(tab?[4,5,6,7]:[0,1,2,3]).map(i=><Chart key={i} index={i}/>)}</div>
   {tab?<Bio/>:
    <div className="sheet"><h3>资源开销 · 示意</h3><table><thead><tr><th>模型</th><th>参数量</th><th>峰值显存</th><th>单段推理</th></tr></thead><tbody>
    {names.map((n,i)=><tr key={n}><td>{n}</td><td>{['—','3 M','102 M','102 M'][i]}</td><td>{['—','1 GB','4 GB','4.2 GB'][i]}</td><td>{[1,12,36,41][i]} ms</td></tr>)}</tbody></table></div>}
  </>}
 </div>
}