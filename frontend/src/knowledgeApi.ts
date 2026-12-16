import {request} from './contractApi'
import {record} from './reviewEvidence'

export const knowledgeCategories=['law','model_clause','rule'] as const
export type KnowledgeCategory=typeof knowledgeCategories[number]
export const knowledgeContractTypes=['sale','service','lease','common'] as const
export type KnowledgeContractType=typeof knowledgeContractTypes[number]
export const knowledgeModes=['keyword','vector','hybrid'] as const
export type KnowledgeMode=typeof knowledgeModes[number]

export type KnowledgeSource={
 publisher:string,title:string,url:string|null,snapshot:string,snapshot_sha256:string,
 retrieved_at:string,summary:string,
}
export type KnowledgeItem={
 id:string,category:KnowledgeCategory,title:string,version:string,body:string,
 contract_types:KnowledgeContractType[],applicable_conditions:string,clause_anchor:string,
 source:KnowledgeSource,source_verified?:boolean,
}
export type KnowledgeHit=KnowledgeItem&{
 rank:number,score:number,keyword_rank:number|null,vector_rank:number|null,matched_by:string[],
}
export type KnowledgeSearchResponse={
 version:string,query:string,mode:KnowledgeMode,category:string|null,contract_type:string|null,
 limit:number,total:number,message?:string,items:KnowledgeHit[],
}
export type KnowledgeListResponse={
 version:string,category:string|null,contract_type:string|null,total:number,items:KnowledgeItem[],
}
export type KnowledgeDetailResponse={version:string,item:KnowledgeItem&{source_verified:boolean}}

const text=(value:unknown):value is string=>typeof value==='string'&&value.trim().length>0
const optionalText=(value:unknown):value is string|null=>value===null||typeof value==='string'
const integer=(value:unknown):value is number=>typeof value==='number'&&Number.isSafeInteger(value)
const hash=(value:unknown):value is string=>typeof value==='string'&&/^[0-9a-f]{64}$/.test(value)

function isSource(value:unknown):value is KnowledgeSource {
 return record(value)&&text(value.publisher)&&text(value.title)&&optionalText(value.url)
  &&text(value.snapshot)&&hash(value.snapshot_sha256)&&text(value.retrieved_at)&&text(value.summary)
}

function isItem(value:unknown):value is KnowledgeItem {
 return record(value)&&text(value.id)&&knowledgeCategories.includes(value.category as KnowledgeCategory)
  &&text(value.title)&&text(value.version)&&text(value.body)
  &&Array.isArray(value.contract_types)&&value.contract_types.length>0
  &&value.contract_types.every(kind=>knowledgeContractTypes.includes(kind as KnowledgeContractType))
  &&text(value.applicable_conditions)&&text(value.clause_anchor)&&isSource(value.source)
  &&(value.source_verified===undefined||typeof value.source_verified==='boolean')
}

function isHit(value:unknown):value is KnowledgeHit {
 if(!isItem(value))return false
 const hit:Record<string,unknown>={...value}
 return integer(hit.rank)&&hit.rank>=1&&typeof hit.score==='number'&&Number.isFinite(hit.score)
  &&(hit.keyword_rank===null||integer(hit.keyword_rank)&&hit.keyword_rank>=1)
  &&(hit.vector_rank===null||integer(hit.vector_rank)&&hit.vector_rank>=1)
  &&Array.isArray(hit.matched_by)&&hit.matched_by.length>0
  &&hit.matched_by.every(name=>name==='keyword'||name==='vector')
}

const isSearchResponse=(value:unknown):value is KnowledgeSearchResponse=>
 record(value)&&text(value.version)&&typeof value.query==='string'
 &&knowledgeModes.includes(value.mode as KnowledgeMode)
 &&(value.category===null||text(value.category))
 &&(value.contract_type===null||text(value.contract_type))
 &&integer(value.limit)&&integer(value.total)&&value.total>=0
 &&(value.message===undefined||typeof value.message==='string')
 &&Array.isArray(value.items)&&value.items.length===value.total&&value.items.every(isHit)

const isListResponse=(value:unknown):value is KnowledgeListResponse=>
 record(value)&&text(value.version)&&(value.category===null||text(value.category))
 &&(value.contract_type===null||text(value.contract_type))
 &&integer(value.total)&&value.total>=0&&Array.isArray(value.items)
 &&value.items.length===value.total&&value.items.every(isItem)

const isDetailResponse=(value:unknown):value is KnowledgeDetailResponse=>
 record(value)&&text(value.version)&&isItem(value.item)&&value.item.source_verified===true

type Query={query?:string,mode?:KnowledgeMode,category?:string,contract_type?:string,limit?:number}

function params(values:Query){
 const search=new URLSearchParams()
 for(const [key,value] of Object.entries(values))
  if(value!==undefined&&value!=='')search.set(key,String(value))
 return search.toString()
}

export const searchKnowledge=(values:Required<Pick<Query,'query'|'mode'>> & Query,signal:AbortSignal)=>
 request('/knowledge/search?'+params(values),isSearchResponse,{signal},
  '本机服务返回的知识检索结果格式错误，请重试。')

export const listKnowledge=(values:Pick<Query,'category'|'contract_type'>,signal:AbortSignal)=>
 request('/knowledge/items?'+params(values),isListResponse,{signal},
  '本机服务返回的知识列表格式错误，请重试。')

export const readKnowledge=(id:string,signal:AbortSignal)=>
 request('/knowledge/items/'+encodeURIComponent(id),isDetailResponse,{signal},
  '本机服务返回的知识条目格式错误，请重试。')
