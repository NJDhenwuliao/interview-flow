import { request } from './liveApi'
export interface ImageItem {
  id: string; asset_id: string; ordinal: number; status: string; attempt: number; error_code: string | null
  text_content: string | null; warnings: string[]; width: number; height: number
}
export interface ImageImport {
  id: string; title: string; mode: 'automatic' | 'review'; status: string; row_version: number
  document_id: string | null; extraction_job_id: string | null; duplicate_document_id: string | null
  extraction_status: string | null; review_origin: string | null; error_code: string | null
  warnings: string[]; created_at: string; items?: ImageItem[]
}
export const imageUrl = (id: string) => `/api/v1/image-assets/${encodeURIComponent(id)}`
export const imageApi = {
  upload: (file: File, key: string) => {
    const body = new FormData(); body.append('file', file)
    return request<{ id: string }>('/image-assets', { method: 'POST', body, key, timeoutMs: 90000 })
  },
  removeAsset: (id: string) => request<void>(`/image-assets/${id}`, { method: 'DELETE' }),
  create: (body: unknown, key: string) => request<{ id: string }>('/image-imports', { method: 'POST', body, key }),
  list: (page = 1) => request<{ items: ImageImport[]; has_more: boolean; page: number }>(`/image-imports?page=${page}`),
  detail: (id: string) => request<ImageImport>(`/image-imports/${id}`),
  retry: (j: ImageImport) => request<void>(`/image-imports/${j.id}/retry`, { method: 'POST', body: { row_version: j.row_version, consent: true } }),
  cancel: (j: ImageImport, remove = false) => request<void>(`/image-imports/${j.id}?row_version=${j.row_version}&remove=${remove}`, { method: 'DELETE' }),
  sourceImages: (id: string) => request<{ asset_id: string; ordinal: number }[]>(`/sources/${id}/images`),
}
export function imageStatus(j: ImageImport) {
  if (j.status === 'cancelled') return '已取消'
  if (j.extraction_status === 'approved') return j.review_origin === 'automatic' ? 'AI 自动整理 · 未经人工核对' : '已人工核对 · 已入库'
  if (j.extraction_status === 'awaiting_review') return '待人工核对'
  if (j.extraction_status === 'failed') return '文本整理失败 · 识别内容已保留'
  return ({ queued: '排队中', recognizing: '图片识别中', extracting: '文本整理中', needs_review: '需要核对', failed: '识别失败 · 可主动重试' } as Record<string, string>)[j.status] || j.extraction_status || j.status
}
