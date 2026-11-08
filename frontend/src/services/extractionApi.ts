import { request } from './liveApi'

export interface ModelConfig {
  id: string; name: string; provider: string; model: string; base_url: string; key_hint: string
  enabled: boolean; is_default: boolean; row_version: number
  purpose?: 'chat' | 'vision' | 'answer'; json_mode?: boolean
  recognition_mode?: 'multimodal' | 'openai_ocr' | 'paddleocr' | 'mistral_ocr'
  ocr_prompt?: string
}
export interface EvidenceField { value: string | null; evidence: string }
export interface ExtractedQuestion {
  text: string; evidence: string
  origin: 'directly_asked' | 'author_suggestion' | 'hearsay' | 'uncertain'
  kind: 'concept' | 'scenario' | 'coding' | 'system_design' | 'behavioral'
}
export interface ExtractedRound { label: EvidenceField; interview_date: EvidenceField; questions: ExtractedQuestion[] }
export const caseFields = ['company', 'role', 'employment', 'recruitment', 'candidate_experience', 'required_experience', 'salary'] as const
export type CaseField = typeof caseFields[number]
export type ExtractedCase = Record<CaseField, EvidenceField> & { rounds: ExtractedRound[] }
export interface ExtractionResult { schema_version: 1; is_interview: boolean; reason: string; cases: ExtractedCase[] }
export interface Job {
  id: string; document_id: string; source_title: string; document_version_id: string
  status: 'queued' | 'running' | 'awaiting_review' | 'approved' | 'failed' | 'rejected' | 'cancelled' | 'withdrawn'
  row_version: number; stale: boolean; error_code: string | null; created_at: string; model: string
  review_origin?: 'manual' | 'automatic'
  usage: Record<string, number>; prompt_version: string; attempts: number
}
export interface JobDetail extends Job {
  raw_text: string; model_result: ExtractionResult | null
  draft_result: ExtractionResult | null; approved_result: ExtractionResult | null
}
export interface Question {
  id: string; title: string; question_kind: string; source_title: string; document_id: string
  extraction_job_id: string; evidence: string; question_origin: string; is_demo: boolean
}
export interface Page<T> { items: T[]; page: number; has_more: boolean }
export const jobLabels: Record<Job['status'], string> = {
  queued: '排队中', running: '抽取中', awaiting_review: '待人工审核',
  approved: '已入库', failed: '失败', rejected: '已拒绝', cancelled: '已取消',
  withdrawn: '已撤回发布',
}
export const extractionApi = {
  setDefault: (model: ModelConfig) => request<{ id: string; row_version: number; is_default: boolean }>(`/model-configs/${model.id}/default`, { method: 'POST', body: { row_version: model.row_version } }),
  models: async () => (await request<ModelConfig[]>('/model-configs')).filter(m => !m.purpose || m.purpose === 'chat'),
  answerModels: async () => (await request<ModelConfig[]>('/model-configs')).filter(m => m.purpose === 'answer'),
  visionModels: async () => (await request<ModelConfig[]>('/model-configs')).filter(m => m.purpose === 'vision'),
  saveModel: (body: unknown, id?: string) => request<ModelConfig>(
    `/model-configs${id ? '/' + id : ''}`, { method: id ? 'PATCH' : 'POST', body }),
  deleteModel: (model: ModelConfig) => request<void>(`/model-configs/${model.id}?row_version=${model.row_version}`, { method: 'DELETE' }),
  probe: (id: string) => request<{ ok: boolean }>(`/model-configs/${id}/probe`, { method: 'POST', body: { consent: true }, timeoutMs: 90000 }),
  create: (source: string, body: { model_config_id: string; source_row_version: number; consent: true }, key: string) =>
    request<{ id: string }>(`/sources/${source}/extractions`, { method: 'POST', body, key }),
  jobs: (page = 1, source = '') => request<Page<Job>>(`/extractions?${new URLSearchParams({ page: String(page), ...(source ? { source } : {}) })}`),
  job: (id: string) => request<JobDetail>(`/extractions/${encodeURIComponent(id)}`),
  review: (id: string, row_version: number, action: 'draft' | 'approve' | 'reject', result: ExtractionResult) =>
    request<{ status: Job['status'] }>(`/extractions/${id}/review`, { method: 'POST', body: { row_version, action, result } }),
  cancel: (job: Job) => request<void>(`/extractions/${job.id}?row_version=${job.row_version}`, { method: 'DELETE' }),
  confirmAutomatic: (job: Job) => request<{ status: string }>(`/extractions/${job.id}/confirm-automatic`, {
    method: 'POST', body: { row_version: job.row_version },
  }),
  withdraw: (job: Job, reason: string) => request<{ status: string }>(`/extractions/${job.id}/withdraw`, {
    method: 'POST', body: { row_version: job.row_version, reason },
  }),
  questions: (page: number, search: string) =>
    request<Page<Question>>(`/questions?${new URLSearchParams({ page: String(page), search })}`),
}
