import {Boxes, MonitorCog, Building2} from 'lucide-react'

export const contracts = [
 ['办公设备采购合同','买卖','PDF',Boxes],
 ['软件技术服务合同','服务','DOCX',MonitorCog],
 ['商业房屋租赁合同','租赁','TXT',Building2]
] as const

export const roles = [['采购方','供应商'],['委托方','服务方'],['出租方','承租方']]
export const companies = ['云舟科技有限公司','星河实业有限公司']
export const stance = ['甲方','乙方','中立']
export const status = ['待处理','已采纳','已忽略']
export const subjects = ['办公电脑 40 台及配套安装服务','企业门户网站设计与开发服务','云谷大厦 302 室办公空间']
export const sampleIssues = [
 ['付款周期过长','甲方应在验收合格后 180 日内支付全部合同款项。','180 日','30 日','回款等待期较长，可能占用供应商的流动资金。','期限'],
 ['验收标准不明确','服务成果以甲方满意为验收标准。','甲方满意','双方签署的功能清单','双方对交付质量的理解可能不同，影响验收进度。','验收条件'],
 ['押金退还方式待确认','甲方应于退租后 7 日内退还押金。','退还押金','将押金退回乙方原付款账户','建议确认押金收款账户，方便后续对账。','履行方式']
]
export const amounts=['128,000','86,000','240,000']
export type Task={
 key:number,id:number,side:number,parties:string[],cloud:boolean,decisions:number[],date:string
}
export function create(id:number,key:number):Task{
 return {id,key,parties:[...companies],side:1,cloud:true,decisions:[0,0,0],
 date:new Date(Date.now()-Math.max(0,4-key)*86400000).toLocaleString('zh-CN',{hour12:false})}
}
export function analyze({id,side,cloud,parties,decisions}:Task){
 const rows=clauses(id,parties)
 const [title,,,change,reason]=sampleIssues[id]
 const buyer=[
  ['付款凭证未约定','180 日内凭发票','采购方需核对开票要求，便于安排付款。'],
  ['验收标准难留证','甲方签署的书面验收单','委托方应明确验收记录，便于追踪交付。'],
  ['押金结算条件缺失','在确认费用结清后退还押金','出租方应明确退租结算条件。']
 ][id]
 const neutral=[
  ['付款节点待确认','双方确认的期限','双方应书面确认回款安排。'],
  ['验收程序不完整','双方签字的验收记录','双方需要一致的验收流程。'],
  ['押金返还路径不明','按双方书面确认的方式退还押金','双方应提前确认返还方式。']
 ][id]
 const primary=side===0?buyer:side===1?[title,change,reason]:neutral
 const findings=[
  {row:4,rule:['PAY-001','ACC-001','DEP-001'][id],source:cloud?'多来源验证':'规则引擎',level:side===1?['高','中','低'][id]:'中',note:primary},
  {row:7,rule:'BRE-002',source:'待复核',level:side===1&&id!==2?'中':'低',note:['违约金上限未明','每日 0.5%，累计不超过合同总额的 10%','应核对累计计费基数与上限。']},
  {row:8,rule:'SEM-003',source:'AI 语义分析',level:side===1?['高','中','低'][id]:'中',note:['单方变更范围过宽','经双方书面确认后调整','履约内容可能变化，建议同步确认费用与工期。']}
 ].slice(0,cloud?3:2).map((f,i)=>{
  const [name,text,value]=rows[f.row]
  const [before,after]=text.split(value)
  return {...f,i,name,text,value,before,after,title:f.note[0],change:f.note[1],reason:f.note[2],
    points:f.level==='高'?32:f.level==='中'?16:6,state:decisions[i]}
 })
 const score=Math.min(100,findings.reduce((s,f)=>s+f.points,0))
 const level=findings.some(f=>f.level==='高')?'高':findings.some(f=>f.level==='中')?'中':'低'
 return {rows,findings,score,level,pending:findings.filter(f=>!f.state).length}
}

export function clauses(id:number, parties:string[]){
 const issue=sampleIssues[id]
 return [
  ['签约主体','甲方：'+parties[0]+'　乙方：'+parties[1],parties[0],'主体'],
  ['合同标的','双方就'+subjects[id]+'达成如下约定。',subjects[id],'标的'],
  ['合同价款','双方确认合同总金额为人民币 '+amounts[id]+' 元（含税）。',amounts[id]+' 元','金额'],
  ['履行期限','双方约定于 2026 年 12 月 20 日起履行本合同。','2026 年 12 月 20 日','日期'],
  [['付款安排','交付验收','押金退还'][id],issue[1],issue[2],issue[5]],
  ['保密义务','双方应对履行中知悉的商业秘密保密，期限为合同终止后 2 年。','2 年','期限'],
  ['争议解决','双方因本合同发生争议时，应首先协商解决。','协商解决','解决方式'],
  ['违约责任','乙方逾期履行的，按合同总额每日 0.5% 支付违约金。','每日 0.5%','比例'],
  ['合同变更','甲方有权随时调整履约内容，乙方应予配合。','有权随时调整','变更条件']
 ]
}
export const numeral='一二三四五六七八九'
