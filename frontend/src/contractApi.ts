export const contractTypes = ['sale', 'service', 'lease', 'other'] as const
export const reviewStances = ['party_a', 'party_b', 'neutral'] as const

const partyFieldLimit = 60
export const limitPartyField = (value: string) => Array.from(value).slice(0,partyFieldLimit).join('')
const isPartyField = (value: unknown): value is string =>
 typeof value === 'string' && Array.from(value).length <= partyFieldLimit

export type Confirmation = {
 contract_type: typeof contractTypes[number]
 parties: [string, string]
 party_roles?: [string|null, string|null]
 stance: typeof reviewStances[number]
 cloud_enabled?: boolean
}

export type ContractSegment = {
 kind: 'paragraph'|'heading'|'table'
 chapter: string|null
 page: number|null
 paragraph: number|null
 original: [number,number]
}

export const fileFormat = (name: string) => name.split('.').pop()?.toUpperCase()

export type UploadedContract = {
 id: string
 filename: string
 body: string
 parsed: {segments: ContractSegment[]}
 suggested_parties: [string, string]
}

export type SavedSummary = Confirmation & {
 id: string
 filename: string
 created_at: string
 risk_level: 'high'|'medium'|'low'|null
 risk_count: number|null
 risk_coverage: 'full'|'reduced'|null
 score: number|null
 pending_count: number|null
 has_workflow: boolean
}
export type SavedReview = SavedSummary & {body: string,document_id: string,parsed: {segments: ContractSegment[]}}
export type ReviewList = {total: number, pending_count: number|null, high_count: number|null, recent: SavedSummary[]}

const object = (value: unknown): value is Record<string, unknown> =>
 typeof value === 'object' && value !== null
const nonempty = (value: unknown): value is string =>
 typeof value === 'string' && value.trim().length > 0
const identifier = (value: unknown): value is string =>
 typeof value === 'string' && /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(value)
const parties = (value: unknown): value is [string, string] =>
 Array.isArray(value) && value.length === 2 && value.every(isPartyField)

const metric = (value: unknown): value is number|null =>
 value===null||typeof value==='number'&&Number.isSafeInteger(value)&&value>=0

function savedSummary(value: unknown): value is SavedSummary {
 return object(value) && identifier(value.id) && nonempty(value.filename)
  && (contractTypes as readonly unknown[]).includes(value.contract_type)
  && (reviewStances as readonly unknown[]).includes(value.stance)
  && parties(value.parties) && value.parties.every(nonempty)
  && (value.party_roles===undefined||Array.isArray(value.party_roles)&&value.party_roles.length===2
   && value.party_roles.every(role=>role===null||isPartyField(role)))
  && typeof value.cloud_enabled==='boolean'
  && (value.risk_level===null||typeof value.risk_level==='string'&&['high','medium','low'].includes(value.risk_level))
  && metric(value.risk_count) && (value.risk_coverage===null||value.risk_coverage==='full'||value.risk_coverage==='reduced')
  && (value.score===null||typeof value.score==='number'&&Number.isFinite(value.score))
  && typeof value.has_workflow==='boolean' && metric(value.pending_count)
  && typeof value.created_at==='string' && Number.isFinite(Date.parse(value.created_at))
}

function parsedBody(value: Record<string, unknown>): boolean {
 if(!nonempty(value.body)||!object(value.parsed)||!Array.isArray(value.parsed.segments))return false
 const length=Array.from(value.body).length
 return value.parsed.segments.length>0&&value.parsed.segments.every(segment=>
  object(segment)&&['paragraph','heading','table'].includes(String(segment.kind))
  && (segment.chapter===null||typeof segment.chapter==='string')
  && [segment.page,segment.paragraph].every(anchor=>anchor===null||typeof anchor==='number'&&Number.isInteger(anchor)&&anchor>0)
  && Array.isArray(segment.original)&&segment.original.length===2
  && segment.original.every(Number.isInteger)
  && segment.original[0]>=0&&segment.original[0]<segment.original[1]&&segment.original[1]<=length)
}

export const savedReview = (id: string) => (value: unknown): value is SavedReview =>
 savedSummary(value) && value.id===id && 'document_id' in value && identifier(value.document_id) && parsedBody(value)

const uploadedContract = (value: unknown): value is UploadedContract =>
 object(value) && identifier(value.id) && nonempty(value.filename)
 && parsedBody(value) && parties(value.suggested_parties)

function reviewList(value: unknown): value is ReviewList {
 return object(value) && typeof value.total==='number' && Number.isSafeInteger(value.total) && value.total>=0
  && metric(value.pending_count) && metric(value.high_count)
  && Array.isArray(value.recent) && value.recent.length===Math.min(value.total,3)
  && value.recent.every(savedSummary)
}

export async function request<T>(path: string, valid: (value: unknown)=>value is T, options?: RequestInit,
 invalidMessage = '本机服务返回的合同信息格式错误，请重试。'): Promise<T> {
 let response: Response
 try {
  response = await fetch('/api' + path, options)
 } catch {
  throw new Error('无法连接本机服务，请确认服务已启动后重试。')
 }
 if (!response.ok) {
  const error: unknown = await response.json().catch(() => null)
  const detail = object(error)?error.detail:null
  throw new Error(object(detail)&&nonempty(detail.message)?detail.message:'本机服务暂时无法处理请求，请重试。')
 }
 const data: unknown = await response.json().catch(() => null)
 if(!valid(data))throw new Error(invalidMessage)
 return data
}

export const uploadContract = (file: File) =>
 request('/documents', uploadedContract, {
  method: 'POST',
  headers: {'Content-Type': 'application/octet-stream', 'X-Contract-Filename': encodeURIComponent(file.name)},
  body: file,
 })

export const saveConfirmation = (id: string, settings: Confirmation) =>
 request(`/documents/${id}/confirmation`, savedReview(id), {
  method: 'PUT',
  headers: {'Content-Type': 'application/json'},
  body: JSON.stringify(settings),
 })

export const listSaved = (signal: AbortSignal) => request('/reviews', reviewList, {signal})
export const readReview = (id: string, signal?: AbortSignal) => request(`/reviews/${id}`, savedReview(id), {signal})

type ArchiveFilters = {name:string, contract_type:string, risk:string, sort:string}

export const listArchive = (filters: ArchiveFilters, signal: AbortSignal) => {
 const params = new URLSearchParams(Object.entries(filters).filter(([,value])=>value))
 return request('/archive?' + params, (value): value is SavedSummary[] =>
  Array.isArray(value) && value.every(savedSummary), {signal})
}

export const rerunReview = (source: string, id: string, settings: Confirmation) =>
 request(`/reviews/${source}/reruns/${id}`, savedReview(id), {
  method: 'PUT',
  headers: {'Content-Type': 'application/json'},
  body: JSON.stringify(settings),
 })

export const deleteReview = (id: string) =>
 request(`/reviews/${id}`, (value): value is {id:string} =>
  object(value) && value.id===id, {method:'DELETE'})
