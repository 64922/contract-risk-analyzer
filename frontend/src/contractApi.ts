export const contractTypes = ['sale', 'service', 'lease', 'other'] as const
export const reviewStances = ['party_a', 'party_b', 'neutral'] as const

export type Confirmation = {
 contract_type: typeof contractTypes[number]
 parties: [string, string]
 stance: typeof reviewStances[number]
}

export type UploadedContract = {
 id: string
 filename: string
 body: string
 suggested_parties: [string, string]
}

export type SavedSummary = Confirmation & {
 id: string
 filename: string
 created_at: string
}
export type SavedReview = SavedSummary & {body: string}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
 let response: Response
 try {
  response = await fetch('/api' + path, options)
 } catch {
  throw new Error('无法连接本机服务，请确认服务已启动后重试。')
 }
 if (!response.ok) {
  const error = await response.json().catch(() => null)
  const detail = error?.detail
  throw new Error(detail?.message ?? '本机服务暂时无法处理请求，请重试。')
 }
 return response.json()
}

export const uploadContract = (file: File) =>
 request<UploadedContract>('/documents', {
  method: 'POST',
  headers: {'Content-Type': 'application/octet-stream', 'X-Contract-Filename': encodeURIComponent(file.name)},
  body: file,
 })

export const saveConfirmation = (id: string, settings: Confirmation) =>
 request<SavedReview>(`/documents/${id}/confirmation`, {
  method: 'PUT',
  headers: {'Content-Type': 'application/json'},
  body: JSON.stringify(settings),
 })

export const listSaved = (signal: AbortSignal) => request<SavedSummary[]>('/reviews', {signal})
export const readReview = (id: string) => request<SavedReview>(`/reviews/${id}`)
