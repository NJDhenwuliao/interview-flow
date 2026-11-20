import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import LinkImportPanel from '../LinkImportPanel.vue'
import { linkImportApi, linkStatus, type LinkImport } from '@/services/linkImportApi'

vi.mock('@/services/linkImportApi', async importOriginal => ({
  ...await importOriginal<typeof import('@/services/linkImportApi')>(),
  linkImportApi: { create: vi.fn(), list: vi.fn(), action: vi.fn() },
}))
const mounted: ReturnType<typeof mount>[] = []
beforeEach(() => {
  vi.mocked(linkImportApi.list).mockResolvedValue({ items: [], worker_online: true, has_more: false })
})
afterEach(() => { mounted.forEach(w => w.unmount()); mounted.length = 0; vi.clearAllMocks() })
function render(props = {}) {
  const w = mount(LinkImportPanel, { props, global: { stubs: { AppDialog: true, RouterLink: true } } })
  mounted.push(w); return w
}
describe('link import', () => {
  it('uses one authorization and reuses request identity after a lost response', async () => {
    const w = render({ historyVisible: false })
    await w.find('textarea').setValue('分享 https://v.douyin.com/example/')
    await w.find('input[type=checkbox]').setValue(true)
    vi.mocked(linkImportApi.create).mockRejectedValueOnce(new Error('response lost')).mockResolvedValueOnce({ id: 'job' })
    await w.find('form').trigger('submit'); await flushPromises()
    const key = vi.mocked(linkImportApi.create).mock.calls[0]![1]
    expect(w.find('textarea').element.value).toContain('v.douyin.com')
    await w.find('form').trigger('submit'); await flushPromises()
    expect(vi.mocked(linkImportApi.create).mock.calls[1]![1]).toBe(key)
    expect(w.emitted('accepted')?.[0]).toEqual(['job'])
    expect(w.find('textarea').element.value).toBe('')
  })
  it('explains offline service and exposes a login action without charging', async () => {
    const job = { id: 'job', platform: 'douyin', status: 'waiting_login', canonical_url: 'https://www.douyin.com/note/1', row_version: 2, error_code: 'LINK_NEEDS_LOGIN' } as LinkImport
    vi.mocked(linkImportApi.list).mockResolvedValue({ items: [job], worker_online: false, has_more: false })
    vi.mocked(linkImportApi.action).mockResolvedValue()
    const w = render({ formVisible: false }); await flushPromises()
    expect(w.text()).toContain('link_worker')
    expect(w.text()).toContain('专用浏览器')
    const button = w.findAll('button').find(b => b.text() === '连接平台并继续')!
    await button.trigger('click'); await flushPromises()
    expect(linkImportApi.action).toHaveBeenCalledWith(job, 'connect')
    expect(linkImportApi.create).not.toHaveBeenCalled()
  })
  it('distinguishes acquisition completion from OCR/review completion', () => {
    const job = { status: 'submitted', image_status: 'recognizing', image_count: 3 } as LinkImport
    expect(linkStatus(job)).toContain('3 张原图')
    expect(linkStatus({ ...job, extraction_status: 'awaiting_review' })).toContain('待核对')
    expect(linkStatus({ ...job, extraction_status: 'failed' })).toContain('素材已保留')
  })
  it('stops prompting login on an explicit platform refusal and offers existing manual import', async () => {
    const job = { id: 'denied', platform: 'douyin', status: 'failed', canonical_url: 'https://www.douyin.com/note/1', row_version: 3, error_code: 'LINK_PLATFORM_DENIED' } as LinkImport
    vi.mocked(linkImportApi.list).mockResolvedValue({ items: [job], worker_online: true, has_more: false })
    const w = render({ formVisible: false }); await flushPromises()
    expect(w.text()).toContain('平台已阻止访问')
    expect(w.findAll('button').some(b => b.text() === '连接平台并继续')).toBe(false)
    expect(w.findAll('button').some(b => b.text() === '重试获取')).toBe(false)
    await w.findAll('button').find(b => b.text() === '改用文字 / 图片录入')!.trigger('click')
    expect(w.emitted('manual')).toHaveLength(1)
    expect(linkImportApi.action).not.toHaveBeenCalled()
  })
})
