import {request} from './contractApi'

export type AppSettings = {
 cloud_enhancement_default: boolean
 source: 'default'|'stored'|'safe_default'
 warning: string|null
}
export type ModelStatus = {
 id: string
 name: string
 available: boolean
 loaded: boolean
 reason: string|null
 source: string
}
export type GpuStatus = {
 status: 'available'|'unavailable'
 device: string|null
 cuda_version: string|null
 torch_version: string|null
 memory_total_bytes: number|null
 reason: string|null
 source: string
}
export type StorageStatus = {
 available: boolean
 total_bytes: number|null
 used_bytes: number|null
 free_bytes: number|null
 reason: string|null
 source: string
}
export type RecordsStatus = {
 available: boolean
 review_count: number|null
 pending_count: number|null
 reason: string|null
 source: string
}
export type SystemStatus = {
 gpu: GpuStatus
 models: ModelStatus[]
 storage: StorageStatus
 records: RecordsStatus
}
export type CloudTestResult = {status: string, message: string}

const object = (value: unknown): value is Record<string, unknown> =>
 typeof value === 'object' && value !== null
const nonempty = (value: unknown): value is string =>
 typeof value === 'string' && value.trim().length > 0
const nullableString = (value: unknown) => value === null || typeof value === 'string'
const nullableCount = (value: unknown) =>
 value === null || typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
const bool = (value: unknown): value is boolean => typeof value === 'boolean'
const modelIds = new Set(['macbert-crf', 'bilstm-crf', 'macbert', 'bge'])
const cloudStatuses = new Set([
 'ok', 'disabled', 'missing_key', 'unsafe_fragments', 'unknown_pricing',
 'timeout', 'request_failed', 'invalid_response', 'unavailable',
])

function isSettings(value: unknown): value is AppSettings {
 return object(value) && bool(value.cloud_enhancement_default)
  && ['default', 'stored', 'safe_default'].includes(String(value.source))
  && nullableString(value.warning)
}

function isModel(value: unknown): value is ModelStatus {
 return object(value) && typeof value.id === 'string' && modelIds.has(value.id)
  && nonempty(value.name) && bool(value.available) && bool(value.loaded)
  && nullableString(value.reason) && nonempty(value.source)
}

function isStatus(value: unknown): value is SystemStatus {
 if (!object(value) || !object(value.gpu) || !object(value.storage) || !object(value.records)) return false
 const {gpu, models, storage, records} = value
 if (!Array.isArray(models) || models.length !== modelIds.size || !models.every(isModel)) return false
 if (new Set(models.map(model => model.id)).size !== modelIds.size) return false
 if (!['available', 'unavailable'].includes(String(gpu.status))
  || !nullableString(gpu.device) || !nullableString(gpu.cuda_version) || !nullableString(gpu.torch_version)
  || !nullableCount(gpu.memory_total_bytes) || !nullableString(gpu.reason) || !nonempty(gpu.source)) return false
 if (!bool(storage.available) || !nullableCount(storage.total_bytes) || !nullableCount(storage.used_bytes)
  || !nullableCount(storage.free_bytes) || !nullableString(storage.reason) || !nonempty(storage.source)) return false
 return bool(records.available) && nullableCount(records.review_count) && nullableCount(records.pending_count)
  && nullableString(records.reason) && nonempty(records.source)
}

const isCloudTest = (value: unknown): value is CloudTestResult =>
 object(value) && typeof value.status === 'string' && cloudStatuses.has(value.status) && nonempty(value.message)

export const getSettings = (signal: AbortSignal) => request(
 '/settings', isSettings, {signal}, '本机服务返回的设置信息格式错误，请重试。',
)

export const saveSettings = (cloudEnhancementDefault: boolean, signal?: AbortSignal) => request(
 '/settings', isSettings, {
  method: 'PUT',
  headers: {'Content-Type': 'application/json'},
  body: JSON.stringify({cloud_enhancement_default: cloudEnhancementDefault}),
  signal,
 }, '本机服务返回的设置信息格式错误，请重试。',
)

export const getSystemStatus = (signal: AbortSignal) => request(
 '/system/status', isStatus, {signal}, '本机服务返回的运行状态格式错误，请重试。',
)

export const testCloudConnection = (signal?: AbortSignal) => request(
 '/cloud/test', isCloudTest, {method: 'POST', signal}, '本机服务返回的连接测试结果格式错误，请重试。',
)
