import { request } from './liveApi'
import type { AnswerPreview } from './answerApi'

export type RetrievalStrategy = 'keyword' | 'vector' | 'hybrid'
export interface EmbeddingConfig {
  id: string; name: string; provider: string; model: string; base_url: string
  dimensions: number; request_dimensions: boolean; embedding_space_id: string
  key_hint: string; enabled: boolean; is_default: boolean; row_version: number
}
export interface IndexJob {
  id: string; status: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled' | 'invalidated'
  row_version: number; completed: number; total: number; error_code: string | null
}
export interface IndexStatus {
  reference_id: string; row_version: number; version_id: string; latest_job_id: string | null
  indexes: { id: string; embedding_space_id: string; current_version: boolean; generation_no: number }[]
}
export interface RetrievalPreview extends AnswerPreview {
  id: string; status: 'queued' | 'running' | 'ready' | 'failed' | 'invalidated'
  requested_strategy: RetrievalStrategy; effective_strategy: RetrievalStrategy
  fallback_reason: string | null; error_code: string | null; expires_at: string
}
export interface PreviewRequest {
  reference_ids: string[]; technology: string; tech_version: string; strategy: RetrievalStrategy
  embedding_config_id?: string; config_version?: number; consent?: boolean; allow_keyword_fallback?: boolean
}
export const retrievalApi = {
  setDefault: (config: EmbeddingConfig) => request<{ id: string; row_version: number; is_default: boolean }>(`/embedding-configs/${config.id}/default`, { method: 'POST', body: { row_version: config.row_version } }),
  configs: () => request<EmbeddingConfig[]>('/embedding-configs'),
  saveConfig: (body: { name: string; provider: string; base_url: string; model: string; dimensions: number;
    request_dimensions: boolean; api_key?: string; row_version?: number; enabled?: boolean }, id?: string) =>
    request<EmbeddingConfig>(`/embedding-configs${id ? '/'+id : ''}`, { method: id ? 'PATCH' : 'POST', body }),
  removeConfig: (config: EmbeddingConfig) => request<void>(`/embedding-configs/${config.id}?row_version=${config.row_version}`, { method: 'DELETE' }),
  indexStatus: (id: string) => request<IndexStatus>(`/references/${id}/index-status`),
  createIndex: (id: string, body: { embedding_config_id: string; config_version: number; source_row_version: number; consent: true }, key: string) =>
    request<{ id: string }>(`/references/${id}/embedding-jobs`, { method: 'POST', body, key }),
  indexJob: (id: string) => request<IndexJob>(`/embedding-jobs/${id}`),
  cancelIndex: (job: IndexJob) => request<void>(`/embedding-jobs/${job.id}/cancel`, { method: 'POST', body: { row_version: job.row_version } }),
  createPreview: (id: string, body: PreviewRequest, key: string) =>
    request<{ id: string }>(`/questions/${id}/retrieval-previews`, { method: 'POST', body, key }),
  preview: (id: string) => request<RetrievalPreview>(`/retrieval-previews/${id}`),
  previews: (id: string) => request<{ items: RetrievalPreview[] }>(`/questions/${id}/retrieval-previews`),
}
