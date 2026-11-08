import { request } from './liveApi'

export type InterviewStatus = 'draft' | 'preparing' | 'awaiting_confirmation' | 'waiting_user' | 'processing' | 'paused' | 'blocked' | 'completed' | 'cancelled'
export const interviewLabels: Record<InterviewStatus, string> = {
  draft: '待确认外发', preparing: '正在准备题目', awaiting_confirmation: '待开始训练', waiting_user: '等待作答',
  processing: '正在分析回答', paused: '已暂停', blocked: '需要处理', completed: '已结束', cancelled: '已取消',
}
export const dimensions: Record<string, string> = { correctness: '正确性', coverage: '要点覆盖', understanding: '原理理解', tradeoffs: '工程取舍', expression: '表达结构' }
export interface InterviewTarget {
  role: string; company: string; employment: string; recruitment: string
  required_experience_months: number | null; candidate_experience_months: number | null
  description: string; salary_context: string; topics: string[]
}
export interface InterviewScope { filters: Record<string, string | boolean>; question_id: string | null; question_ids?: string[]; include_automatic: boolean; include_demo: boolean }
export interface InterviewSettings {
  target: InterviewTarget; scope: InterviewScope; mode: 'training' | 'simulation'
  question_limit: number; followup_limit: number; minutes: number; reference_ids: string[]
  strategy: 'keyword' | 'hybrid'; embedding_config_id: string | null; embedding_config_version: number | null
  allow_keyword_fallback: boolean; model_config_id: string; model_config_version: number; scope_hash: string
}
export interface Assessment {
  id: string; dimension: string; state: string; score: number | null; rationale: string; uncertainty: string
  answer_evidence?: { kind: string; char_start: number | null; char_end: number | null; quote: string }[]
  references?: { label: string; body: string; document_version_id: string }[]
  score_scale?: 4 | 10; basis?: 'legacy' | 'model_knowledge' | 'reference' | 'answer_text'
}
export interface TrainingEvaluation {
  id: string; limitations: string; assessments: Assessment[]; rubric_version?: string; score_scale?: 4 | 10
  overall_score?: number | null; overall_rationale?: string
  shortcomings?: { issue: string; why: string; improvement: string }[]
  improved_answer?: string
}
export interface InterviewItem {
  id: string; sequence_no: number; kind: string; status: string; prompt_text: string; available: boolean
  body?: string | null; question_id?: string | null; answer_version_id?: string; submission_key?: string
  evaluations?: TrainingEvaluation[]
}
export interface InterviewSession {
  id: string; status: InterviewStatus; mode: 'training' | 'simulation'; row_version: number
  settings: InterviewSettings; current_item_id: string | null; current_item?: InterviewItem | null
  question_limit: number; followup_limit: number; call_count: number; maximum_chat_calls?: number; retry_count: number
  plan_hash: string | null; plan_origin: string | null; report_status: string; error_code: string | null
  blocked_stage: string | null; model_available?: boolean; model_config_id: string; config_version: number; created_at: string
  rubric_version?: string; policy_version?: string
}
export interface ScopePreview { scope_hash: string; candidate_count: number; reference_count: number; missing_indexes: number; topics: string[] }
export interface Plan { items: { ordinal: number; depth: string; state: string; title?: string; reason?: string; topic_labels?: string[] }[]; plan_hash: string | null; origin: string }
export interface InterviewReport {
  status: string; error_code: string | null; facts: { asked: number; main_questions: number; followups: number; skipped: number; answered: number }
  report: { id: string; summary: Record<string, unknown>; result: { suggestions: { text: string; assessment_ids: string[] }[]; limitations: string } | null } | null
  usage: { attempts: number; unknown_attempts: number; known_tokens: number; unreported_usage: number; cost: null }
}
const path = (id: string) => `/interviews/${encodeURIComponent(id)}`
export const interviewApi = {
  preview: (body: unknown) => request<ScopePreview>('/interviews/scope-preview', { method: 'POST', body }),
  create: (body: InterviewSettings, key: string) => request<InterviewSession>('/interviews', { method: 'POST', body, key }),
  list: (page = 1) => request<{ items: InterviewSession[]; has_more: boolean }>('/interviews?page='+page),
  detail: (id: string) => request<InterviewSession>(path(id)),
  plan: (id: string) => request<Plan>(path(id)+'/plan'),
  items: (id: string) => request<{ items: InterviewItem[] }>(path(id)+'/items'),
  action: (id: string, action: string, body: unknown, key: string) =>
    request<InterviewSession>(path(id)+'/'+action, { method: 'POST', body, key }),
  answer: (id: string, item: string, body: unknown, key: string) =>
    request<InterviewSession>(path(id)+`/items/${encodeURIComponent(item)}/answers`, { method: 'POST', body, key }),
  draft: (id: string, item: string) => request<{ body: string; row_version: number }>(path(id)+`/items/${encodeURIComponent(item)}/draft`),
  saveDraft: (id: string, item: string, body: string, row_version: number) =>
    request<{ body: string; row_version: number }>(path(id)+`/items/${encodeURIComponent(item)}/draft`, { method: 'PUT', body: { body, row_version } }),
  report: (id: string) => request<InterviewReport>(path(id)+'/report'),
  remove: (id: string, version: number) => request<void>(path(id)+'?row_version='+version, { method: 'DELETE' }),
}

// Python/SQL offsets are Unicode code points; Array.from avoids splitting emoji.
export function answerSlice(body: string, start: number, end: number) { return Array.from(body).slice(start, end).join('') }
