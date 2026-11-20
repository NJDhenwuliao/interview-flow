import { invalidateLibraryCache } from './libraryCache'

export interface CurrentUser {
  id: string
  workspace_id: string
  display_name: string
  locale: string
  timezone: string
}
export interface SourceSummary {
  id: string
  title: string
  status: 'saved'
  created_at: string
  updated_at: string
  row_version: number
  version_no: number
  is_demo: boolean
  source_type?: 'manual' | 'upload' | 'authorized_api' | 'permitted_web'
  source_platform?: string | null
  canonical_url?: string | null
}
export interface SourceDetail extends SourceSummary { raw_text: string }
export interface SourcePage {
  items: SourceSummary[]
  total: number
  page: number
  page_size: number
}
export interface VersionSummary {
  id: string
  version_no: number
  title_snapshot: string
  created_at: string
}
export interface SourceCreate {
  title: string
  raw_text: string
  is_demo: boolean
  authorization_ack: true
  allow_duplicate?: boolean
}
export interface SourceUpdate { title: string; raw_text: string; row_version: number }

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public requestId = '',
    public retryAfter: number | null = null) {
    super(message)
  }
}

export async function request<T>(
  path: string,
  options: { method?: string; body?: unknown; signal?: AbortSignal; key?: string; timeoutMs?: number } = {},
): Promise<T> {
  const method = options.method || 'GET'
  const headers: Record<string, string> = {}
  if (method !== 'GET') headers['X-InterviewFlow-Request'] = '1'
  const multipart = options.body instanceof FormData
  if (options.body !== undefined && !multipart) headers['Content-Type'] = 'application/json'
  if (options.key) headers['Idempotency-Key'] = options.key
  const timeout = AbortSignal.timeout(options.timeoutMs ?? 20000)
  const response = await fetch(`/api/v1${path}`, {
    method, headers, credentials: 'same-origin', cache: 'no-store',
    body: options.body === undefined ? undefined : multipart ? options.body as FormData : JSON.stringify(options.body),
    signal: options.signal ? AbortSignal.any([timeout, options.signal]) : timeout,
  })
  if (!response.ok) {
    const value = await response.json().catch(() => null)
    const retryHeader = response.headers.get('Retry-After')
    const retryAfter = retryHeader && /^\d+$/.test(retryHeader) ? Number(retryHeader) : null
    const error = new ApiError(
      response.status, value?.error?.code || 'HTTP_ERROR',
      value?.error?.message || `请求失败（${response.status}），请稍后重试`,
      value?.error?.request_id || response.headers.get('X-Request-ID') || '',
      retryAfter !== null && Number.isSafeInteger(retryAfter) && retryAfter > 0 ? retryAfter : null,
    )
    if (response.status === 401 && !['/auth/login', '/auth/register'].includes(path)) {
      invalidateLibraryCache()
      window.dispatchEvent(new Event('interviewflow:unauthorized'))
    }
    throw error
  }
  if (method !== 'GET') invalidateLibraryCache()
  return response.status === 204 ? undefined as T : response.json()
}

export const liveApi = {
  me: () => request<CurrentUser>('/auth/me'),
  login: (email: string, password: string) => request<CurrentUser>('/auth/login', { method: 'POST', body: { email, password } }),
  register: (display_name: string, email: string, password: string) =>
    request<CurrentUser>('/auth/register', { method: 'POST', body: { display_name, email, password } }),
  logout: () => request<void>('/auth/logout', { method: 'POST', body: {} }),
  sources: (page: number, search: string, signal?: AbortSignal) =>
    request<SourcePage>(`/sources?${new URLSearchParams({ page: String(page), page_size: '20', search })}`, { signal }),
  source: (id: string, signal?: AbortSignal) => request<SourceDetail>(`/sources/${encodeURIComponent(id)}`, { signal }),
  create: (body: SourceCreate, key: string) => request<SourceDetail>('/sources', { method: 'POST', body, key }),
  duplicates: (body: SourceCreate) => request<{ items: SourceSummary[] }>('/sources/check-duplicate', { method: 'POST', body }),
  update: (id: string, body: SourceUpdate, key: string) =>
    request<SourceDetail>(`/sources/${encodeURIComponent(id)}`, { method: 'PATCH', body, key }),
  remove: (id: string, version: number) =>
    request<void>(`/sources/${encodeURIComponent(id)}?row_version=${version}`, { method: 'DELETE' }),
  versions: (id: string, page: number) => request<{ items: VersionSummary[]; has_more: boolean; page: number }>(
    `/sources/${encodeURIComponent(id)}/versions?page=${page}`),
  version: (id: string, number: number) => request<VersionSummary & { raw_text: string }>(
    `/sources/${encodeURIComponent(id)}/versions/${number}`),
}
