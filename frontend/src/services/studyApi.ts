import { request } from './liveApi'
import type { Evidence } from './answerApi'

export type StudyIntent = 'explain' | 'example' | 'compare' | 'custom'
export interface StudyAnchor {
  question_id: string; question_version_id: string
  anchor_kind: 'question_title' | 'answer_section' | 'question_whole' | 'answer_section_whole'
  answer_version_id?: string; answer_section_id?: string
  start_cp?: number; end_cp?: number; selected_text?: string
}
export interface StudyThread {
  id: string; question_id: string; question_version_id: string; row_version: number
  available: boolean; can_continue: boolean; status: string; last_sequence: number
  selected_text?: string; context_text?: string; created_at: string
  suggested_reference_ids?: string[]; job?: StudyJob | null
}
export interface StudySection { kind: string; title: string; body: string; evidence: string[] }
export interface StudyResult {
  status: 'answered' | 'partial' | 'insufficient'; mode: 'grounded' | 'general'
  sections: StudySection[]; limitations: string; suggested_questions: string[]
}
export interface StudyMessage {
  id: string; sequence_no: number; row_version: number; role: 'user' | 'assistant'
  body: string; result: StudyResult | null; evidence: Evidence[]
}
export interface StudyJob {
  id: string; thread_id: string; row_version: number; status: string; error_code: string | null
  available: boolean; can_retry: boolean; usage: Record<string, number>; model_name: string
}
export interface StudyProgress { status: string; available: boolean; text: string; reasoning_summary?: string }
export interface StudyPreview {
  id: string; thread_id: string; thread_version: number; preview_hash: string
  question: string; intent: StudyIntent; mode: 'grounded' | 'general'; expires_at: string
  history: { role: string; content: string }[]; evidence: Evidence[]; can_send: boolean
  title: string; selected_text: string; context_text: string; model_name: string
}
export interface StudyReceipt { thread_id: string; job_id?: string; note_id?: string; preview_id?: string }
export const studyJobLabels: Record<string, string> = {
  queued: '排队中', running: '正在生成', publishing: '正在保存结果', succeeded: '回答已保存',
  failed: '生成失败', outcome_unknown: '结果未知，可能已计费', cancelled: '任务已取消',
  context_invalid: '上下文已失效', insufficient_evidence: '参考资料不足',
}
export const studyApi = {
  threads: (qid: string, before?: string) => request<{ items: StudyThread[]; has_more: boolean; next_cursor: string | null }>(
    `/study/threads?question_id=${qid}${before ? '&before='+before : ''}`),
  thread: (id: string) => request<StudyThread>(`/study/threads/${id}`),
  create: (body: StudyAnchor, key: string) => request<{ thread: StudyThread; receipt: StudyReceipt }>('/study/threads', { method: 'POST', body, key }),
  messages: (id: string) => request<{ items: StudyMessage[]; available: boolean }>(`/study/threads/${id}/messages`),
  prepare: (id: string, body: unknown, key: string) => request<{ preview: StudyPreview; receipt: StudyReceipt }>(`/study/threads/${id}/previews`, { method: 'POST', body, key }),
  send: (id: string, body: unknown, key: string) => request<{ receipt: StudyReceipt }>(`/study/threads/${id}/messages`, { method: 'POST', body, key }),
  retry: (id: string, body: unknown, key: string) => request<{ receipt: StudyReceipt }>(`/study/jobs/${id}/retry`, { method: 'POST', body, key }),
  job: (id: string) => request<StudyJob>(`/study/jobs/${id}`),
  stream: (id: string, onProgress: (progress: StudyProgress) => void, onDone?: () => void) => {
    const source = new EventSource(`/api/v1/study/jobs/${id}/stream`, { withCredentials: true })
    source.onmessage = event => {
      try {
        const value = JSON.parse(event.data) as StudyProgress
        onProgress(value)
        if (!['queued', 'running', 'publishing'].includes(value.status)) {
          source.close()
          onDone?.()
        }
      } catch { /* Ignore malformed progress events; durable job polling remains active. */ }
    }
    return () => source.close()
  },
  cancel: (job: StudyJob, key: string) => request(`/study/jobs/${job.id}/cancel`, { method: 'POST', body: { row_version: job.row_version }, key }),
  saveNote: (msg: StudyMessage, body: string, key: string) => request<{ receipt: StudyReceipt }>(`/study/messages/${msg.id}/note`, { method: 'POST', body: { row_version: msg.row_version, body }, key }),
  independent: (id: string, row_version: number, body: string, key: string) => request(`/study/notes/${id}/independent`, { method: 'POST', body: { row_version, body }, key }),
  impact: (id: string) => request<{ row_version: number; linked_notes: number; impact_revision: string }>(`/study/threads/${id}/delete-preview`, { method: 'POST', body: {} }),
  remove: (id: string, body: unknown, key: string) => request(`/study/threads/${id}`, { method: 'DELETE', body, key }),
  unavailable: () => request<{ items: StudyThread[] }>('/study/unavailable'),
  receipt: (key: string) => request<StudyReceipt>(`/study/commands/${key}`),
}
