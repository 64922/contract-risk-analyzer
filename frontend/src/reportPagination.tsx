import {Fragment,useLayoutEffect,useRef,useState,type ReactNode} from 'react'

export type ReportBlock={content:ReactNode}|{
 text:string,render:(text:ReactNode)=>ReactNode,
}
export type ReportSection={title:string,heading?:string,blocks:ReportBlock[],table?:boolean}
export type ReportPage=ReportSection & {label:string}

export function ReportBody({blocks,table}:{blocks:ReportBlock[],table?:boolean}){
 const items=blocks.map((block,i)=><Fragment key={i}>{'text' in block
  ?block.render(<span data-report-text>{block.text}</span>):block.content}</Fragment>)
 return <div className="reportBody">{table?<table className="reportElements">
  <thead><tr><th>原文位置</th><th>条款要素</th><th>抽取内容</th></tr></thead><tbody>{items}</tbody>
 </table>:items}</div>
}

export const reportFooter='供合同审查参考，不构成法律意见。原件未修改。'

export function ReportPaper({heading,number,children,footer,active,zoom}:{
 heading:string,number:string,children:ReactNode,footer?:string,active?:boolean,zoom?:number,
}){
 return <section className="a4 savedReportPaper" data-active={active} style={{zoom}}>
  <div className="bar"><b>契衡　 /　 合同审查报告</b><span>{number}</span></div>
  <h1>{heading}</h1>
  {children}
  <footer>{reportFooter}<span>{footer}</span></footer>
 </section>
}

export function useReportPages(sections:ReportSection[]){
 const templates=useRef<HTMLDivElement>(null)
 const [layout,setLayout]=useState<{sections:ReportSection[],pages:ReportPage[]} | null>(null)
 useLayoutEffect(()=>{
  const container=templates.current
  if(!container||!sections.length)return
  const paginate=()=>{
   const paper=container.querySelector('.savedReportPaper')!
   const body=paper.querySelector('.reportBody')!
   const heading=paper.querySelector('h1')!
   const bottom=paper.querySelector('footer')!.getBoundingClientRect().top-12
   const pages:ReportPage[]=[]
   sections.forEach((section,sectionIndex)=>{
    const template=container.children[sectionIndex+1]
    const table=section.table?template.querySelector('table')!:null
    const originals=Array.from(table?table.querySelector('tbody')!.children:template.querySelector('.reportBody')!.children)
    let blocks:ReportBlock[]=[]
    let continuation=false
    const start=()=>{
     heading.textContent=(section.heading??section.title)+(continuation?'（续）':'')
     body.replaceChildren()
     if(table){
      const copy=table.cloneNode(false) as HTMLTableElement
      copy.append(table.querySelector('thead')!.cloneNode(true),document.createElement('tbody'))
      body.append(copy)
     }
    }
    const save=()=>{
     pages.push({...section,heading:heading.textContent!,label:section.title+(continuation?'（续）':''),blocks})
     blocks=[]
     continuation=true
     start()
    }
    const target=()=>body.querySelector('tbody')??body
    const fits=()=>body.getBoundingClientRect().bottom<=bottom
    start()
    section.blocks.forEach((block,index)=>{
     const probe=originals[index].cloneNode(true) as HTMLElement
     target().append(probe)
     if(fits()){blocks.push(block);return}
     if(blocks.length){
      save()
      target().append(probe)
     }
     if(fits()||!('text' in block)){blocks.push(block);return}
     const chars=Array.from(block.text)
     const field=probe.querySelector('[data-report-text]')!
     let offset=0
     while(offset<chars.length){
      let low=0,high=chars.length-offset
      while(low<high){
       const length=Math.ceil((low+high)/2)
       field.textContent=chars.slice(offset,offset+length).join('')
       if(fits())low=length
       else high=length-1
      }
      if(!low&&blocks.length){
       save()
       target().append(probe)
       continue
      }
      // 在空页中保证字符始终前移。
      const end=offset+Math.max(1,low)
      const text=chars.slice(offset,end).join('')
      field.textContent=text
      blocks.push({...block,text})
      offset=end
      if(offset<chars.length){
       save()
       target().append(probe)
      }
     }
    })
    if(blocks.length||!section.blocks.length)save()
   })
   setLayout({sections,pages})
  }
  paginate()
  let disposed=false
  if(document.fonts.status==='loading')void document.fonts.ready.then(()=>{if(!disposed)paginate()})
  return ()=>{disposed=true}
 },[sections])
 return {templates,pages:layout?.sections===sections?layout.pages:[]}
}
