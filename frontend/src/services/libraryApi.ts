import { request } from './liveApi'
import type { ExtractedQuestion, Page } from './extractionApi'
import { libraryCacheRevision } from './libraryCache'
import { useAuthStore } from '@/stores/auth'

export interface Term { id: string; kind: 'company' | 'role'; name: string }
export interface LibraryQuestion {
  id: string; question_version_id: string; row_version: number; version_no: number; title: string
  question_kind: ExtractedQuestion['kind']; topic_labels: string[]; created_at: string
  source_count?: number; matched_source_count?: number
  is_favorite?: boolean
  source_titles?: { id: string; title: string }[]
}
export interface QuestionSource {
  occurrence_id: string; raw_question: string; question_origin: string; extraction_job_id: string
  document_id: string; source_title: string; evidence: string; is_demo: boolean; review_origin?: 'manual' | 'automatic'
  asset_id?: string | null; page_no?: number | null
  images?: { asset_id: string; ordinal: number }[]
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
type QuestionPage = Page<LibraryQuestion> & { total: number }
const pages = new Map<string, { revision: number; storedAt: number; value: QuestionPage }>()
let cachedOwner = ''
async function listQuestions(filters: LibraryFilters, page: number, signal?: AbortSignal, force = false) {
  const owner = useAuthStore().user?.id || ''
  if (owner !== cachedOwner) { pages.clear(); cachedOwner = owner }
  const query = new URLSearchParams(libraryQuery(filters, page)).toString()
  const revision = libraryCacheRevision()
  const cached = pages.get(query)
  // Bound staleness for changes published by background workers or another device.
  if (!force && owner && cached?.revision === revision && Date.now()-cached.storedAt < 300000) return structuredClone(cached.value)
  const value = await request<QuestionPage>(`/questions?${query}`, { signal })
  if (owner && cachedOwner === owner && revision === libraryCacheRevision() && !signal?.aborted) {
    if (pages.size >= 20) pages.delete(pages.keys().next().value!)
    pages.set(query, { revision, storedAt: Date.now(), value: structuredClone(value) })
  }
  return value
}
export const libraryApi = {
  list: listQuestions,
  terms: () => request<Term[]>('/library-terms'),
  createTerm: (kind: Term['kind'], name: string) => request<Term>('/library-terms', { method: 'POST', body: { kind, name } }),
  detail: (id: string, includeSources = true) => request<QuestionDetail>(`${path(id)}${includeSources ? '' : '?include_sources=false'}`),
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
