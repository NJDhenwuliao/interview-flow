import { request } from '@/services/liveApi'

export type PracticeCriterion = 'recovery' | 'tradeoff' | 'measurement' | 'original'
export interface PracticeSource {
  root_id: string
  review_id: string
  criterion: PracticeCriterion
}
export interface PracticeSuggestion extends PracticeSource {
  title: string
  goal: string
  observation: string
  question: string
  quote: string
  saved: boolean
  practiced: boolean
}
interface Point { grade: 'shown' | 'partial' | 'missing' | 'unclear'; quote?: string }
export interface PracticeResult {
  comparison: 'standalone' | 'assisted' | 'incomparable' | 'improved' | 'less_evident' | 'same'
  before: Point | null
  after: Point
  feedback: string
  next_step: string
}
interface AttemptSummary {
  id: string
  job_id: string | null
  status: string | null
  created_at: string
}
export interface PracticeAttempt {
  id: string
  job_id: string | null
  status: string | null
  row_version: number
  assistance: number
  body: string
  attempt: number | null
  error_code: string | null
  result: PracticeResult | null
}
export interface PracticeDetail {
  id: string
  session_id: string
  event_cursor: number
  criterion: PracticeCriterion
  disposition: 'active' | 'saved' | 'archived' | 'dismissed'
  available: boolean
  title: string
  goal: string
  question: string | null
  old_quote: string | null
  messages: { id: string; role: 'assistant' | 'user'; body: string }[]
  attempt: PracticeAttempt | null
  attempts: AttemptSummary[]
}
export interface PracticeListItem {
  id: string
  title: string
  available: boolean
  disposition: PracticeDetail['disposition']
  attempt_id: string | null
  job_status: string | null
  attempt_status: 'draft' | 'submitted' | null
}
type DraftInput = { row_version: number; body: string; assistance: number }
const path = (id: string) => `/practice/${encodeURIComponent(id)}`
const attemptPath = (id: string, attempt: string) => `${path(id)}/attempts/${encodeURIComponent(attempt)}`
export const practiceApi = {
  choose: (sid: string, source: PracticeSource, action: 'open' | 'save' | 'dismiss') =>
    request<{ id: string }>(`/practice/from-review/${encodeURIComponent(sid)}`, {
      method: 'POST', body: { root_id: source.root_id, review_id: source.review_id, criterion: source.criterion, action },
    }),
  list: (before = '') => request<{ items: PracticeListItem[]; next_cursor: string | null }>(
    '/practice' + (before ? '?before=' + encodeURIComponent(before) : '')),
  detail: (id: string, attempt?: string) => request<PracticeDetail>(
    path(id) + (attempt ? '?attempt_id=' + encodeURIComponent(attempt) : '')),
  start: (id: string, key: string) => request<{ id: string }>(path(id) + '/attempts', { method: 'POST', key }),
  save: (id: string, attempt: string, body: DraftInput) =>
    request<{ row_version: number; assistance: number }>(attemptPath(id, attempt), { method: 'PUT', body }),
  hint: (id: string, attempt: string, level: number) =>
    request<{ text: string; assistance: number }>(attemptPath(id, attempt) + '/hints/' + level, { method: 'POST' }),
  reference: (id: string, attempt: string) =>
    request<{ sample: string }>(attemptPath(id, attempt) + '/reference', { method: 'POST' }),
  submit: (id: string, attempt: string, body: DraftInput & { retry: boolean }, key: string) =>
    request<{ id: string }>(attemptPath(id, attempt) + '/submit', { method: 'POST', body, key }),
  forget: (id: string, attempt: string) => request<void>(attemptPath(id, attempt), { method: 'DELETE' }),
  disposition: (id: string, state: 'save' | 'archive') => request<void>(path(id) + '/' + state, { method: 'PUT' }),
}
