import { request } from './liveApi'
export interface LinkImport {
  id: string; platform: 'nowcoder' | 'xiaohongshu' | 'douyin'; title: string | null
  canonical_url: string; status: string; error_code: string | null; row_version: number
  image_count: number; image_status: string | null; extraction_status: string | null
  document_id: string | null; image_import_id: string | null; review_job_id: string | null
  duplicate_job_id: string | null; created_at: string; clear_requested: boolean
}
export const platformName = { nowcoder: '牛客', xiaohongshu: '小红书', douyin: '抖音' }
export const linkImportApi = {
  create: (share_text: string, key: string) => request<{ id: string }>('/link-imports', {
    method: 'POST', key, body: { share_text, mode: 'review', authorization_ack: true },
  }),
  list: (page = 1) => request<{ items: LinkImport[]; has_more: boolean; worker_online: boolean }>(`/link-imports?page=${page}`),
  action: (job: LinkImport, action: 'retry' | 'connect' | 'cancel' | 'disconnect') => request<void>(`/link-imports/${job.id}/actions`, {
    method: 'POST', body: { action, row_version: job.row_version },
  }),
}
export function linkStatus(job: LinkImport): string {
  if (job.clear_requested) return '正在清除专用浏览器登录状态'
  if (job.error_code === 'LINK_PLATFORM_DENIED') return '平台已阻止访问 · 获取已停止'
  if (job.status === 'submitted') {
    if (job.extraction_status === 'approved') return '已核对入库'
    if (job.extraction_status === 'awaiting_review') return '已抽取 · 待核对'
    if (job.extraction_status === 'failed') return '整理未完成 · 原始素材已保留'
    if (job.image_status === 'failed' || job.image_status === 'needs_review') return '图片需要处理 · 已完成结果保留'
    if (job.image_status === 'cancelled' || job.extraction_status === 'cancelled') return '识别或整理已取消'
    if (job.image_status === 'queued' || job.image_status === 'recognizing') return `正在识别 ${job.image_count} 张原图`
    return '素材已获取 · 后台整理中'
  }
  return ({ queued: '等待获取', acquiring: '正在获取原帖', waiting_login: '需要登录或在浏览器完成验证',
    failed: '获取未完成', duplicate: '已导入过 · 已复用已有记录', cancelled: '已取消获取' } as Record<string, string>)[job.status] || job.status
}
export function linkError(code: string | null): string {
  return ({
    LINK_NEEDS_LOGIN: '请点击“连接平台并继续”，在打开的专用浏览器里登录并打开原帖。成功后会自动继续，登录状态仅保存在本机。',
    LINK_BROWSER_NOT_INSTALLED: '专用浏览器尚未安装，请按启动说明安装 Playwright 和 Chromium。',
    LINK_VISION_REQUIRED: '图文帖子需要默认图片识别模型。请先在模型设置中配置，再重试获取；本次没有调用模型。',
    LINK_VIDEO_PHASE_TWO: '这是视频帖子，第一阶段暂只支持文字和图集。可先手工录入相关文字或截图。',
    LINK_UNAVAILABLE: '原帖已删除或无法访问，请核对链接。',
    LINK_RATE_LIMITED: '平台限制了访问频率，请稍后重试。',
    LINK_NETWORK_FAILED: '未取得可用内容，请检查网络，或连接平台后继续。不会自动重试收费任务。',
    LINK_PAGE_LOAD_FAILED: '平台页面或必要脚本未加载完成，登录窗口可能无法显示。请重启链接获取 Worker 后重新连接；反复失败时请检查网络并反馈。尚未调用模型。',
    LINK_PLATFORM_DENIED: '平台明确拒绝了这次专用浏览器访问，系统已停止获取，未启动识别或整理。请在日常浏览器正常查看后，录入你有权使用的原文或截图；重复点击登录不能保证解除限制。',
    LINK_IMAGE_LIMIT: '帖子超过10张图片，请选择所需图片手工录入；系统没有截断图集。',
    LINK_TEXT_LIMIT: '正文超过当前上限，请选择必要内容手工录入；系统没有截断正文。',
    LINK_IMAGES_INCOMPLETE: '图集未完整取得，请在浏览器加载原帖或手工补传图片。',
    LINK_SIZE_LIMIT: '素材超过大小限制，请选择所需图片手工录入。',
    IMAGE_STORAGE_LIMIT: '个人图片存储额度不足，请先清理不需要的资料。',
    SOURCE_OR_CONFIG_CHANGED: '模型配置已变化，本任务未调用模型。请取消后重新提交链接，以使用新配置。',
    LINK_PROFILE_PERMISSIONS: '无法保护专用浏览器目录，请检查本机目录权限。',
    INVALID_IMAGE: '平台返回的素材不是可解码的 PNG、JPEG 或 WebP 原图，请在浏览器完整加载或手工补传。',
    IMAGE_DIMENSION_LIMIT: '原图尺寸超过当前识别上限，请拆分长图后手工导入。',
    IMAGE_TILE_LIMIT: '原图过长，请拆分成较小的图片再导入。',
    LINK_CLEAR_FAILED: '登录状态尚未清除，请关闭专用浏览器后再次清除。',
  } as Record<string, string>)[code || ''] || ''
}
