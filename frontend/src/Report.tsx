import {useState,type ReactNode} from 'react'
import {ArrowLeft,Download} from 'lucide-react'
import {analyze,contracts,stance,status,numeral,type Task} from './samples'

export function ReportPreview({titles,back,children}:{
 titles:string[],back:()=>void,children:(page:number,zoom:number)=>ReactNode,
}){
 const [index,set]=useState(0)
 const page=Math.min(index,titles.length-1)
 const [zoom,scale]=useState(.7)
 const directory=titles.map((t,i)=><button className="datum" key={i} aria-pressed={page===i} onClick={()=>set(i)}>{String(i+1).padStart(2,'0')}　{t}</button>)
 return <div className="report">
  <div className="sheet">
   <button className="link" onClick={back}><ArrowLeft size={16}/>返回审查</button>
   <h2>报告预览</h2>
   {titles.length>7?<div className="reportDirectory">{directory}</div>:directory}
   <div className="bar"><button disabled={page===0} onClick={()=>set(page-1)}>上一页</button>{page+1} / {titles.length}<button disabled={page===titles.length-1} onClick={()=>set(page+1)}>下一页</button></div>
   <label className="bar">预览比例<select value={zoom} onChange={e=>scale(+e.target.value)}>{[.5,.7,.85,1,1.2].map(z=><option value={z} key={z}>{z*100}%</option>)}</select></label>
   <button className="primary" onClick={()=>window.print()}><Download size={16}/>打印 / 另存为 PDF</button>
   <p>请选择 A4 纸张，关闭浏览器页眉页脚。打印包含全部页面。</p>
  </div>
  <div className="pages" key={page}>{children(page,zoom)}</div>
 </div>
}

export function Report({task,back}:{task:Task,back:()=>void}){
 const {rows,score,findings,pending}=analyze(task)
 const sorted=[...findings].sort((a,b)=>b.points-a.points)
 const titles=['审查摘要','关键条款',...sorted.map(f=>f.title)]
 return <ReportPreview titles={titles} back={back}>{(page,zoom)=>
   titles.map((title,i)=>{
    const f=sorted[i-2]
    return <section className="a4" data-active={i===page} style={{zoom}} key={i}>
     <div className="bar"><b>契衡　 /　 合同审查报告</b>QH-{String(task.key).padStart(5,'0')}</div>
     <h1>{i?title:contracts[task.id][0]}</h1>
     {!i&&<>
      <p>{task.date}　·　{stance[task.side]}视角　·　{task.cloud?'增强模式':'本地模式，未核验语义'}</p>
      <h3>签约主体</h3>{task.parties.map((v,j)=><p key={j}>{stance[j]}　{v}</p>)}
      <div className="summary"><strong>{score} / 100</strong>　综合风险指数　 ·　 待处理 {pending} 项</div>
      <p>高风险每项 32 分，中风险 16 分，低风险 6 分，上限 100 分。</p>
      <h3>风险分布与处理顺序</h3>
      <p>{['高','中','低'].map(l=>l+'风险 '+findings.filter(r=>r.level===l).length+' 项').join('　　 ')}</p>
      {sorted.map(r=><div className="bar" key={r.i}>{r.title}<span>{r.level}风险　 /　{status[r.state]}</span></div>)}
     </>}
     {i===1&&<table><thead><tr><th>原文位置</th><th>条款要素</th><th>抽取内容</th></tr></thead><tbody>
      {rows.map(([n,,,label],j)=><tr key={n}><td>第{numeral[j]}条 · {n}</td><td>{label}</td><td>{rows[j][2]}</td></tr>)}</tbody></table>}
     {f&&<>
      <p>第{numeral[f.row]}条　{f.name}　·　{f.level}风险　·　{status[f.state]}</p>
      <h3>合同原文</h3><div className="old">{f.before}<del>{f.value}</del>{f.after}</div>
      <h3>风险解释</h3><p>{f.reason}</p>
      <h3>依据与来源</h3><p>{f.source}　/　契衡示例审查清单 {f.rule}　/　关注「{f.value}」</p>
      <h3>{f.state===1?'已采纳的建议':'备选表述（未采纳）'}</h3><div className="new">{f.before}<ins>{f.change}</ins>{f.after}</div>
     </>}
     <footer>示例数据，仅供演示，不构成法律意见。原件未修改。<span>{i+1} / {titles.length}</span></footer>
    </section>
   })}
 </ReportPreview>
}
