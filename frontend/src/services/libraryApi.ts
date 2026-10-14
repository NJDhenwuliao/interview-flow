import { request } from './liveApi'
import type { ExtractedQuestion, Page } from './extractionApi'

export interface Term { id: string; kind: 'company' | 'role'; name: string }
export interface LibraryQuestion {
  id: string; question_version_id: string; row_version: number; version_no: number; title: string
  question_kind: ExtractedQuestion['kind']; topic_labels: string[]; created_at: string
  source_count?: number; matched_source_count?: number
}
export interface QuestionSource {
  occurrence_id: string; raw_question: string; question_origin: string; extraction_job_id: string
  document_id: string; source_title: string; evidence: string; is_demo: boolean; review_origin?: 'manual' | 'automatic'
  asset_id?: string | null; page_no?: number | null
  company_raw: string | null; role_raw: string | null
  company_id: string | null; role_id: string | null; company: string | null; role: string | null
  employment: string; recruitment: string; classification_version: number | null
  raw_fields: unknown
}
export interface QuestionDetail extends LibraryQuestion { sources: QuestionSource[]; sources_has_more: boolean }
export interface Change { id: string; operation: string; reason: string; created_at: string; before_snapshot: unknown; after_snapshot: unknown }
export const filterKeys = ['search', 'company_id', 'role_id', 'employment', 'recruitment', 'kind', 'topic', 'origin', 'demo'] as const
export type LibraryFilters = Record<typeof filterKeys[number], string>
export function emptyFilters(): LibraryFilters {
  return Object.fromEntries(filterKeys.map(k => [k, ''])) as LibraryFilters
}
export function libraryQuery(filters: LibraryFilters, page = 1): Record<string, string> {
  return { ...Object.fromEntries(filterKeys.filter(k => filters[k] !== '').map(k => [k, filters[k]])), page: String(page) }
}
export function parseLibraryQuery(query: Record<string, unknown>): { filters: LibraryFilters; page: number } {
  const filters = emptyFilters()
  for (const key of filterKeys) if (typeof query[key] === 'string') filters[key] = query[key] as string
  const page = Number(query.page)
  return { filters, page: Number.isInteger(page) && page >= 1 && page <= 100000 ? page : 1 }
}
export const kinds: Record<string, string> = { concept: '概念原理', scenario: '场景题', coding: '编程算法', system_design: '系统设计', behavioral: '行为问题' }
export const origins: Record<string, string> = { directly_asked: '真实被问', author_suggestion: '作者推荐', hearsay: '转述', uncertain: '不确定' }
export const employments: Record<string, string> = { internship: '实习', regular: '正式', unknown: '未知' }
export const recruitments: Record<string, string> = { campus: '校招', social: '社招', unknown: '未知' }
const path = (id: string) => `/questions/${encodeURIComponent(id)}`
export const libraryApi = {
  list: (filters: LibraryFilters, page: number, signal?: AbortSignal) =>
    request<Page<LibraryQuestion> & { total: number }>(`/questions?${new URLSearchParams(libraryQuery(filters, page))}`, { signal }),
  terms: () => request<Term[]>('/library-terms'),
  createTerm: (kind: Term['kind'], name: string) => request<Term>('/library-terms', { method: 'POST', body: { kind, name } }),
  detail: (id: string) => request<QuestionDetail>(path(id)),
  sources: (id: string, page = 1) => request<Page<QuestionSource>>(`${path(id)}/sources?page=${page}`),
  history: (id: string, page = 1) => request<Page<Change>>(`${path(id)}/history?page=${page}`),
  duplicates: (id: string) => request<{ items: LibraryQuestion[]; has_more: boolean }>(`${path(id)}/duplicates`),
  edit: (id: string, body: unknown, key: string) => request<LibraryQuestion>(path(id), { method: 'PATCH', body, key }),
  classify: (id: string, body: unknown, key: string) =>
    request<LibraryQuestion>(`${path(id)}/classifications`, { method: 'POST', body, key }),
  merge: (id: string, body: unknown, key: string) =>
    request<LibraryQuestion>(`${path(id)}/merge`, { method: 'POST', body, key }),
  mergeLearning: (id: string, source: string) => request<{learning_revision:number;answer_note_count:number;note_count:number;active_reviews:number;source_row_version:number;target_row_version:number}>(`${path(id)}/merge-learning-preview?source_question_id=${source}`),
}
