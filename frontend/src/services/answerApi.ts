import { request } from './liveApi'
import type { Page } from './extractionApi'

export interface ReferenceMetadata {
  content_format: 'plain' | 'markdown'; source_url: string; source_note: string
  technology: string; tech_version: string; license_note: string
}
export interface ReferenceInput extends ReferenceMetadata {
  title: string; raw_text: string; authorization_ack: true; is_demo: boolean
}
export interface ReferenceSummary {
  id: string; title: string; row_version: number; version_id: string; version_no: number
  metadata: ReferenceMetadata; is_demo: boolean
}
export interface Reference extends ReferenceSummary { raw_text: string }
export interface ReferenceVersion { id: string; version_no: number; title_snapshot: string; raw_text?: string; metadata: ReferenceMetadata }
export interface Chunk { id: string; body: string; source_char_start: number; source_char_end: number; version_no: number }
export interface Evidence {
  label: string; chunk_id: string; body: string; document_id: string; version_no: number
  title: string; metadata: ReferenceMetadata; source_char_start: number; source_char_end: number
}
export interface AnswerPreview {
  question_id: string; question_version_id: string; preview_hash: string
  character_count: number; evidence: Evidence[]; can_generate: boolean
}
export type SectionKind = 'summary' | 'explanation' | 'key_points' | 'pitfall' | 'follow_up' | 'code' | 'limitations'
export interface AnswerSection { kind: SectionKind; title: string; body: string; evidence: string[] }
export interface AnswerResult { coverage: 'complete' | 'partial'; limitations: string; sections: AnswerSection[] }
export interface AnswerSummary {
  id: string; version_no: number; row_version: number; review_state: string
  is_current: boolean; stale: boolean; references_updated: boolean; created_at: string
  answer_mode?: 'general' | 'grounded'
}
export interface Answer extends AnswerSummary {
  coverage: 'complete' | 'partial'; limitations: string; revision_reason: string | null
  evidence: Evidence[]; sections: (Omit<AnswerSection, 'evidence'> & {
    id: string; citations: { label: string; verification_state: string }[]
  })[]
}
export interface AnswerJob {
  id: string; status: 'queued' | 'running' | 'succeeded' | 'insufficient_evidence' | 'failed' | 'cancelled' | 'invalidated'
  row_version: number; error_code: string | null; answer_id?: string | null
  dependencies_visible?: boolean; usage: Record<string, number>; model: string
}
export const answerJobLabels: Record<AnswerJob['status'], string> = {
  queued: '排队中', running: '生成中', succeeded: '已保存 AI 草稿', insufficient_evidence: '资料不足',
  failed: '生成失败', cancelled: '已取消', invalidated: '输入已失效',
}
export const answerApi = {
  importWord: (file: File) => {
    const body = new FormData(); body.append('file', file)
    return request<{ raw_text: string; content_format: 'plain'; notice: string }>('/references/import-word', { method: 'POST', body })
  },
  generateBatch: (items: { question_id: string; question_version_id: string }[], key: string) =>
    request<{ items: { question_id: string; job_id?: string; status: string; message?: string; error_code?: string }[] }>('/answer-jobs/batch', { method:'POST', key, body:{items,consent:true}, timeoutMs:60000 }),
  jobsStatus: (ids:string[]) => request<{items:AnswerJob[]}>(`/answer-jobs/status?${new URLSearchParams(ids.map(id=>['ids',id]))}`),
  references: (page = 1, search = '') => request<Page<ReferenceSummary>>(`/references?${new URLSearchParams({ page: String(page), search })}`),
  reference: (id: string) => request<Reference>(`/references/${id}`),
  saveReference: (body: ReferenceInput & { row_version?: number }, key: string, id?: string) =>
    request<Reference>(`/references${id ? '/'+id : ''}`, { method: id ? 'PATCH' : 'POST', body, key }),
  removeReference: (ref: Reference) => request<void>(`/references/${ref.id}?row_version=${ref.row_version}`, { method: 'DELETE' }),
  versions: (id: string, page = 1) => request<Page<ReferenceVersion>>(`/references/${id}/versions?page=${page}`),
  version: (id: string, number: number) => request<ReferenceVersion>(`/references/${id}/versions/${number}`),
  chunks: (id: string, page = 1, version?: number) => request<Page<Chunk>>(`/references/${id}/chunks?page=${page}${version ? '&version='+version : ''}`),
  preview: (id: string, reference_ids: string[], technology = '', tech_version = '') => request<AnswerPreview>(`/questions/${id}/answer-preview`, { method: 'POST', body: { reference_ids, technology, tech_version } }),
  generate: (id: string, body: { preview_id: string; preview_hash: string; model_config_id: string; model_config_version: number; consent: true }, key: string) =>
    request<{ id: string }>(`/questions/${id}/answer-jobs`, { method: 'POST', body, key }),
  generateGeneral: (id: string, question_version_id: string, key: string) =>
    request<{ id: string }>(`/questions/${id}/answer-jobs`, { method:'POST', body:{ mode:'general', question_version_id, consent:true }, key }),
  jobs: (id: string, page = 1) => request<Page<AnswerJob>>(`/questions/${id}/answer-jobs?page=${page}`),
  job: (id: string) => request<AnswerJob>(`/answer-jobs/${id}`),
  cancel: (job: AnswerJob) => request<{ status: string }>(`/answer-jobs/${job.id}/cancel`, { method: 'POST', body: { row_version: job.row_version } }),
  answers: (id: string, page = 1) => request<Page<AnswerSummary>>(`/questions/${id}/answers?page=${page}`),
  answer: (id: string) => request<Answer>(`/answers/${id}`),
  revise: (answer: Answer, result: AnswerResult, reason: string, key: string) =>
    request<Answer>(`/answers/${answer.id}/revisions`, { method: 'POST', body: { row_version: answer.row_version, result, reason }, key }),
  action: (answer: Answer, action: 'adopt' | 'withdraw') => request<{ status: string; answer?: Answer | null }>(`/answers/${answer.id}/${action}`, {
    method: 'POST', body: { row_version: answer.row_version },
  }),
}
