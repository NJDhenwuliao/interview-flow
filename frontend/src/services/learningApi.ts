import { request } from './liveApi'
import type { LibraryQuestion, LibraryFilters } from './libraryApi'
import { libraryQuery } from './libraryApi'
import type { Answer, AnswerSummary } from './answerApi'
export type SelfAssessment = 'unstudied' | 'review_needed' | 'basic_mastery'
export const masteryLabels = { unstudied: '尚未学习', review_needed: '需要复习', basic_mastery: '自评基本掌握' }
export const gradeLabels: Record<string, string> = { not_recalled: '没想起', partial: '想起部分', independent: '独立回忆' }
export interface ReviewTask {
  id: string; question_id: string; question_version_id: string; current_question_version_id: string
  title: string; status: 'pending' | 'paused' | 'completed' | 'cancelled'; row_version: number
  due_at: string; auto_continue: boolean; independent_streak: number; interval_days: number
  needs_reconfirmation: boolean; schedule_reason: string; origin: string
  self_assessment?: SelfAssessment; last_recall_grade?: string | null; last_used_hint?: boolean | null
  links?: { session_id: string; item_id: string; assessment_id: string | null }[]
}
export interface LearningState {
  question_id: string; question_version_id: string; row_version: number; is_favorite: boolean
  self_assessment: SelfAssessment; self_assessment_stale: boolean; last_studied_at: string | null; review: ReviewTask | null
}
export interface LearningNote {
  id: string; question_id: string; question_version_id: string | null; answer_version_id: string | null
  body: string; row_version: number; title?: string; stale?: boolean; note_kind: string
  source_study_message_id?: string | null; source_mode?: 'linked' | 'independent'
}
export interface Attempt {
  id: string; title: string; question_id: string; row_version: number; task_row_version: number
  status: 'active' | 'completed' | 'abandoned'; expires_at: string; answer_version_id: string | null
  answer_revealed_at: string | null; reference_available: boolean; review: ReviewTask; next_review: ReviewTask | null
  expired: boolean; context_changed: boolean
  result?: { recall_grade: string; used_hint: boolean | null; details: { interval_days: number; reference_shown: boolean; reference_available: boolean } }
}
export interface LearningOverview {
  due: number; overdue: number; later_today: number; favorites: number; completed_today: number
  completed_questions_today: number; learning_revision: number; timezone: string; next_due_at: string | null; server_now: string
}
export interface LearningEvent {
  id: string; event_sequence: number; event_kind: string; title: string; question_id: string
  received_at: string; recall_grade: string | null; used_hint: boolean | null; details: Record<string, unknown>
}
export interface LearningResponse {
  state: LearningState; review?: ReviewTask | null; note?: LearningNote | null; attempt?: Attempt
  answer?: Answer; learning_revision: number; receipt: { request_key: string; primary_event_id: string | null }
}
export interface LearningPage<T> { items: T[]; has_more: boolean; page?: number; next_cursor?: number | null }
const root = '/learning'
export const learningApi = {
  selection: (f: LibraryFilters, tab: string, view: string) => request<{ ids: string[]; has_more: boolean }>(`${root}/selection?${new URLSearchParams({ ...libraryQuery(f), tab, view })}`),
  overview: (f: LibraryFilters, signal?: AbortSignal) => request<LearningOverview>(`${root}/overview?${new URLSearchParams(libraryQuery(f))}`, { signal }),
  state: (q: string) => request<LearningState>(`${root}/questions/${q}/state`),
  questions: (f: LibraryFilters, page = 1, signal?: AbortSignal) => request<LearningPage<LibraryQuestion & { self_assessment: SelfAssessment }>>(`${root}/questions?${new URLSearchParams(libraryQuery(f,page))}`, { signal }),
  notes: (f: LibraryFilters, page = 1, q?: string, signal?: AbortSignal) => request<LearningPage<LearningNote>>(`${root}/notes?${new URLSearchParams({ ...libraryQuery(f,page), ...(q ? { question_id: q } : {}) })}`, { signal }),
  note: (id: string) => request<LearningNote>(`${root}/notes/${id}`),
  reviews: (f: LibraryFilters, view = 'due', page = 1, signal?: AbortSignal) => request<LearningPage<ReviewTask>>(`${root}/reviews?${new URLSearchParams({ ...libraryQuery(f,page), view })}`, { signal }),
  events: (before?: number, signal?: AbortSignal) => request<LearningPage<LearningEvent>>(`${root}/events${before ? '?before='+before : ''}`, { signal }),
  unavailable: (signal?: AbortSignal) => request<LearningPage<{ kind: 'note' | 'review' | 'state'; id: string; row_version: number; reason: string }>>(`${root}/unavailable`, { signal }),
  answers: (qid: string) => request<LearningPage<AnswerSummary>>(`${root}/questions/${qid}/answers`),
  attempt: (aid: string) => request<Attempt>(`${root}/attempts/${aid}`),
  write: (path: string, body: unknown, key: string, method = 'POST') => request<LearningResponse>(root+path, { method, body, key }),
  fromInterview: (sid: string, body: unknown, key: string) => request<{ items: ReviewTask[] }>(`${root}/interviews/${sid}/reviews`, { method: 'POST', body, key }),
  receipt: (key: string) => request<{ operation: string }>(`${root}/commands/${key}`),
}
export const eventLabels: Record<string, string> = {
  favorite_added: '收藏题目', favorite_removed: '取消收藏', self_assessment_changed: '更新自评',
  note_created: '添加笔记', note_updated: '修改笔记', note_deleted: '删除笔记',
  review_added: '加入复习', review_rescheduled: '调整排期', review_paused: '暂停复习',
  review_resumed: '恢复复习', review_cancelled: '取消复习', review_completed: '完成复习',
  review_rebased: '确认新版题目', review_configured: '调整续排', review_source_unlinked: '面试来源已移除',
  question_merged: '归并题目',
}
