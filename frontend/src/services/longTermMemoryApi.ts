import { request } from './liveApi'

export interface MemoryItem {
  id: string; kind: 'fact'|'preference'|'goal'|'observation'; topic: string; content: string
  state: 'active'|'inactive'|'needs_review'|'superseded'; pinned: boolean; locked: boolean
  origin: 'manual'|'automatic'; row_version: number; updated_at: string; evidence_available?: boolean
}
export type MemoryForm = Pick<MemoryItem,'kind'|'topic'|'content'|'state'|'pinned'|'locked'>
export interface MemorySettings { revision: number; use_profile: boolean; use_memory: boolean; auto_record: boolean }
export interface MemoryDetail extends MemoryItem {
  evidence: { source_id: string; source_kind: string; parent_id: string; title: string; quote: string; created_at: string }[]
  history: { action: string; created_at: string }[]
}
export const longTermMemoryApi = {
  list: (q='', state='', kind='', before='') => request<{items:MemoryItem[];next_cursor:string|null}>(`/memory/items?${new URLSearchParams({q,state,kind,...(before?{before}:{})})}`),
  detail: (id:string) => request<MemoryDetail>(`/memory/items/${id}`),
  save: (id:string, body:MemoryForm, version?:number) => request<MemoryItem>(`/memory/items/${id}`, {method:version?'PATCH':'POST',body:{...body,...(version?{row_version:version}:{})}}),
  remove: (item:MemoryItem) => request<void>(`/memory/items/${item.id}?row_version=${item.row_version}`,{method:'DELETE'}),
  settings: () => request<MemorySettings>('/memory/settings'),
  saveSettings: (body:MemorySettings) => request<MemorySettings>('/memory/settings',{method:'PATCH',body}),
  clear: () => request<void>('/memory/forget-all',{method:'POST',body:{}}),
  jobs: () => request<{items:{id:string;status:string;error_code:string|null;created_at:string}[]}>('/memory/jobs'),
}
