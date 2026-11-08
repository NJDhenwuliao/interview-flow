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
export const imageUrl = (id: string, original = false) => `/api/v1/image-assets/${encodeURIComponent(id)}${original ? '?original=true' : ''}`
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

export function imageErrorMessage(code: string): string {
  return ({
    OCR_PROTOCOL_MISMATCH: '此前所选 OCR 协议与服务不匹配。请按供应商文档编辑识别方式；图片对话接口选择“通用 OCR”。旧失败记录不会自动重试。',
    OCR_INVALID_RESPONSE: 'OCR 返回格式与所选协议不符，或转录超过 20000 字符。请检查 OCR 服务类型及接口地址。',
    OCR_REQUEST_FAILED: 'OCR 服务未接受请求，请检查接口协议、服务地址与供应商额度。',
    OCR_INPUT_INVALID: 'OCR 图片输入不符合要求，请重新选择图片或检查识别配置。',
    RECOGNITION_INVALID: '图片模型返回的内容未通过转录格式校验，旧记录未保存具体失败类型。请先检查图片模型的 JSON 输出能力，避免连续重试。',
    RECOGNITION_INVALID_JSON: '图片模型未返回完整有效的 JSON 转录。已兼容完整的 JSON 代码块；纯文本、说明文字或不完整的 JSON 仍无法入库，请检查模型的结构化输出能力。',
    RECOGNITION_INVALID_FIELDS: '模型返回了 JSON，但字段不符合要求：text 应为文字，warnings 应为文字数组，schema_version 应为 1，且不能包含额外字段。',
    RECOGNITION_TEXT_TOO_LONG: '单张图片转录超过 20000 字符，请分成较小的图片导入。',
    NO_RECOGNIZABLE_TEXT: '模型返回了空转录，请核对图片是否包含可辨认的文字。',
    MODEL_OUTCOME_UNKNOWN: '模型请求超时、中断或处理进程中断，结果未知，也可能已计费。请先检查连接或模型状态，系统不会自动重试。',
    MODEL_INVALID_RESPONSE: '供应商响应格式不符合要求，或生成结果被截断。请检查所选模型的接口兼容性。',
    MODEL_AUTH_FAILED: '供应商拒绝授权，请检查密钥及模型权限。',
    MODEL_RATE_LIMITED: '供应商限制了请求频率或额度，请检查平台控制台后再试。',
    SOURCE_OR_CONFIG_CHANGED: '来源或模型配置已变更，或重试次数已达上限，请重新导入并确认外发。',
    SOURCE_DUPLICATE: '识别内容与已有资料相同，可打开下方的相同资料。',
    TRANSCRIPT_TOO_LONG: '合并后的转录超过 20000 字符，已保存的各图转录可在下方核对。',
    AUTO_PUBLICATION_FAILED: '整理结果已保存，但入库失败，可重新尝试入库，不会再次调用模型。',
  } as Record<string, string>)[code] || '处理未完成，请核对下方图片与任务状态。'
}
