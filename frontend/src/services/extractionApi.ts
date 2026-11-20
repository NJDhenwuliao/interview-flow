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
export function extractionErrorMessage(code: string): string {
  return ({
    EXTRACTION_INVALID: '旧任务未记录具体校验类别，无法区分JSON、字段或证据错误。原文和已识别图片文字保留，可直接重新整理文字，无需再次获取图片或OCR。',
    EXTRACTION_INVALID_JSON: '模型未返回完整有效的JSON。已兼容完整JSON代码块；说明文字、不完整JSON或多个对象仍不接受。',
    EXTRACTION_INVALID_FIELDS: '模型返回的字段或取值不符合整理格式，例如缺少必填项、无效分类或超出数量/长度限制。',
    EXTRACTION_INVALID_EVIDENCE: '模型引用不在原文中、定位有歧义或不符合引用要求。已兼容可唯一定位的空白/换行差异，不能接受改写或虚构的证据。',
    MODEL_OUTPUT_TRUNCATED: '模型达到输出上限，整理结果未完成。请调整模型或缩小单次原文范围后主动重试。',
    MODEL_OUTCOME_UNKNOWN: '请求超时、断连或处理进程中断，结果未知，可能已经计费。系统不会自动重试。',
    MODEL_AUTH_FAILED: '模型服务拒绝授权，请检查密钥、模型权限及账户状态。',
    MODEL_RATE_LIMITED: '模型服务限制了请求频率或额度，请稍后处理或检查额度。',
    SOURCE_OR_CONFIG_CHANGED: '原文或模型配置在任务开始前发生变化，请查看当前来源后重新整理。',
  } as Record<string, string>)[code] || '整理未完成，请核对来源与模型配置后处理。'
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
