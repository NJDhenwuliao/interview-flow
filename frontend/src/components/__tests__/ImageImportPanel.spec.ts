import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import ImageImportPanel from '../ImageImportPanel.vue'
import { imageApi } from '@/services/imageApi'
import { extractionApi } from '@/services/extractionApi'
import { ApiError, liveApi } from '@/services/liveApi'
vi.mock('@/services/liveApi', async original => ({
  ...await original<typeof import('@/services/liveApi')>(),
  liveApi: { create: vi.fn(), duplicates: vi.fn() },
}))
vi.mock('@/services/imageApi', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/services/imageApi')>(),
  imageApi: { list: vi.fn(), upload: vi.fn(), create: vi.fn(), detail: vi.fn(), removeAsset: vi.fn(), retry: vi.fn() },
  imageUrl: (id: string) => `/image/${id}`, imageStatus: () => '已登记' }))
vi.mock('@/services/extractionApi', () => ({ extractionApi: { models: vi.fn(), visionModels: vi.fn() } }))
async function render() {
  vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:test'), revokeObjectURL: vi.fn() }))
  vi.mocked(imageApi.list).mockResolvedValue({ items: [], has_more: false, page: 1 })
  const base = { id: 'chat', name: 'chat', model: 'test', base_url: 'https://api.test/v1', provider: 'openai_compatible',
    enabled: true, is_default: true, row_version: 1, key_hint: 'mask' }
  vi.mocked(extractionApi.models).mockResolvedValue([base])
  vi.mocked(extractionApi.visionModels).mockResolvedValue([{ ...base, id: 'vision', name: 'vision', purpose: 'vision' }])
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: ImageImportPanel }] })
  await router.push('/')
  const wrapper = mount(ImageImportPanel, { global: { plugins: [router] } })
  await flushPromises()
  return wrapper
}
afterEach(() => { vi.restoreAllMocks(); vi.clearAllMocks() })
describe('image import', () => {
  it('saves text without requiring images or a model and reuses the key after an unknown result', async () => {
    const wrapper = await render()
    await wrapper.find('input[maxlength="120"]').setValue('文字面经')
    await wrapper.find('textarea').setValue('1. 解释事务隔离')
    await wrapper.findAll('input[type=checkbox]')[1]!.setValue(true)
    expect(wrapper.find('.recognition-options').exists()).toBe(false)
    vi.mocked(liveApi.duplicates).mockResolvedValue({ items: [] })
    vi.mocked(liveApi.create).mockRejectedValue(new Error('response lost'))
    await wrapper.find('form').trigger('submit'); await flushPromises()
    expect(liveApi.create).toHaveBeenCalledWith(expect.objectContaining({
      title: '文字面经', raw_text: '1. 解释事务隔离', authorization_ack: true,
    }), expect.any(String))
    const key = vi.mocked(liveApi.create).mock.calls[0]![1]
    await wrapper.find('form').trigger('submit'); await flushPromises()
    expect(vi.mocked(liveApi.create).mock.calls[1]![1]).toBe(key)
    expect(liveApi.duplicates).toHaveBeenCalledTimes(1)
    expect(imageApi.upload).not.toHaveBeenCalled()
    expect(imageApi.create).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('requires text or images and preserves text when adding and removing optional images', async () => {
    const wrapper = await render()
    await wrapper.find('input[maxlength="120"]').setValue('原文加截图')
    await wrapper.findAll('input[type=checkbox]')[1]!.setValue(true)
    await wrapper.find('form').trigger('submit'); await flushPromises()
    expect(liveApi.create).not.toHaveBeenCalled()
    await wrapper.find('textarea').setValue('需要保留的原文')
    await wrapper.find('form').trigger('paste', { clipboardData: { items: [
      { kind: 'file', type: 'image/png', getAsFile: () => new File(['x'], 'test.png', { type: 'image/png' }) }] } })
    expect(wrapper.find('.recognition-options').exists()).toBe(true)
    expect(wrapper.find('textarea').element.value).toBe('需要保留的原文')
    await wrapper.findAll('.image-actions button').find(b => b.text() === '移除')!.trigger('click'); await flushPromises()
    expect(wrapper.find('.recognition-options').exists()).toBe(false)
    expect(wrapper.find('textarea').element.value).toBe('需要保留的原文')
    wrapper.unmount()
  })
  it('checks duplicate text before saving and requires explicit retention of a copy', async () => {
    const wrapper = await render()
    await wrapper.find('input[maxlength="120"]').setValue('副本')
    await wrapper.find('textarea').setValue('相同正文')
    await wrapper.findAll('input[type=checkbox]')[1]!.setValue(true)
    vi.mocked(liveApi.duplicates).mockResolvedValue({ items: [{ id: 'old', title: '已有面经' } as never] })
    await wrapper.find('form').trigger('submit'); await flushPromises()
    expect(liveApi.create).not.toHaveBeenCalled()
    expect(wrapper.find('.duplicate-notice').text()).toContain('已有面经')
    await wrapper.find('.duplicate-notice input').setValue(true)
    vi.mocked(liveApi.create).mockResolvedValue({ id: 'new' } as never)
    await wrapper.find('form').trigger('submit'); await flushPromises()
    expect(liveApi.create).toHaveBeenCalledWith(expect.objectContaining({ allow_duplicate: true }), expect.any(String))
    expect(wrapper.emitted('saved')?.[0]).toEqual(['new'])
    wrapper.unmount()
  })
  it('pastes images, sorts them, preserves explicit consent and retries upload without duplicate IDs', async () => {
    const wrapper = await render()
    const image1 = new File(['image'], 'one.png', { type: 'image/png' })
    const image2 = new File(['image'], 'two.png', { type: 'image/png' })
    await wrapper.find('form').trigger('paste', { clipboardData: { items: [
      { kind: 'file', type: 'image/png', getAsFile: () => image1 },
      { kind: 'file', type: 'image/png', getAsFile: () => image2 }] } })
    expect(wrapper.findAll('.image-card')).toHaveLength(2)
    await wrapper.findAll('.image-actions')[0]!.findAll('button')[1]!.trigger('click')
    expect(wrapper.findAll('.image-card small')).toHaveLength(0)
    expect(wrapper.text()).not.toContain('two.png')
    await wrapper.find('input[maxlength="120"]').setValue('test')
    for (const checkbox of wrapper.findAll('input[type="checkbox"]').slice(1)) await checkbox.setValue(true)
    vi.mocked(imageApi.upload).mockResolvedValueOnce({ id: 'asset2' }).mockRejectedValueOnce(new Error('network'))
    await wrapper.find('form').trigger('submit'); await flushPromises()
    expect(imageApi.create).not.toHaveBeenCalled()
    expect(wrapper.findAll('.image-card')).toHaveLength(2)
    const failedKey = vi.mocked(imageApi.upload).mock.calls[1]![1]
    vi.mocked(imageApi.upload).mockResolvedValueOnce({ id: 'asset1' })
    vi.mocked(imageApi.create).mockRejectedValueOnce(new Error('lost response'))
    await wrapper.find('form').trigger('submit'); await flushPromises()
    expect(vi.mocked(imageApi.upload).mock.calls[2]![1]).toBe(failedKey)
    const taskKey = vi.mocked(imageApi.create).mock.calls[0]![1]
    await wrapper.find('form').trigger('submit'); await flushPromises()
    expect(imageApi.upload).toHaveBeenCalledTimes(3)
    expect(vi.mocked(imageApi.create).mock.calls[1]![1]).toBe(taskKey)
    wrapper.unmount()
  })
  it('refuses non-image clipboard files and never starts paid work without consent', async () => {
    const wrapper = await render()
    await wrapper.find('form').trigger('paste', { clipboardData: { items: [
      { kind: 'file', type: 'text/plain', getAsFile: () => new File(['x'], 'x.txt') }] } })
    await wrapper.find('form').trigger('submit'); await flushPromises()
    expect(imageApi.upload).not.toHaveBeenCalled()
    expect(imageApi.create).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('clears an expanded private transcript when its source is removed', async () => {
    const wrapper = await render()
    const job = { id: 'j', title: 'private transcript', status: 'queued', mode: 'review' as const,
      row_version: 1, document_id: null, extraction_job_id: null, duplicate_document_id: null,
      extraction_status: null, review_origin: null, error_code: null, warnings: [], created_at: '', items: [] }
    vi.mocked(imageApi.list).mockResolvedValue({ items: [job], has_more: false, page: 1 })
    const refresh = wrapper.findAll('button').find(b => b.text() === '刷新')!
    await refresh.trigger('click'); await flushPromises()
    vi.mocked(imageApi.detail).mockResolvedValue(job)
    await wrapper.find('.import-row').trigger('click'); await flushPromises()
    expect(wrapper.find('.recognition-detail').exists()).toBe(true)
    vi.mocked(imageApi.detail).mockRejectedValue(new ApiError(404, 'SOURCE_REMOVED', 'removed'))
    await refresh.trigger('click'); await flushPromises()
    expect(wrapper.find('.recognition-detail').exists()).toBe(false)
    wrapper.unmount()
  })
  it('explains format failures without claiming an unavailable transcript was saved or retrying automatically', async () => {
    const wrapper = await render()
    const job = { id: 'j', title: 'failed transcript', status: 'failed', mode: 'review' as const,
      row_version: 1, document_id: null, extraction_job_id: null, duplicate_document_id: null,
      extraction_status: null, review_origin: null, error_code: 'RECOGNITION_INVALID_JSON', warnings: [], created_at: '',
      items: [{ id: 'i', asset_id: 'a', ordinal: 0, status: 'failed', attempt: 2,
        error_code: 'RECOGNITION_INVALID_JSON', text_content: null, warnings: [], width: 300, height: 500 }] }
    vi.mocked(imageApi.list).mockResolvedValue({ items: [job], has_more: false, page: 1 })
    const refresh = wrapper.findAll('button').find(b => b.text() === '刷新')!
    await refresh.trigger('click'); await flushPromises()
    vi.mocked(imageApi.detail).mockResolvedValue(job)
    await wrapper.find('.import-row').trigger('click'); await flushPromises()
    expect(wrapper.text()).toContain('模型未返回完整有效的 JSON')
    expect(wrapper.text()).toContain('当前没有通过校验的可用转录')
    expect(wrapper.text()).not.toContain('识别内容保留在下方，可核对原图')
    expect(wrapper.findAll('button').some(b => b.text() === '检查图片识别配置')).toBe(true)
    expect(imageApi.retry).not.toHaveBeenCalled()
    // A later refresh with one successful image must accurately retain partial results.
    vi.mocked(imageApi.detail).mockResolvedValue({ ...job, items: [...job.items, {
      id: 'i2', asset_id: 'a2', ordinal: 1, status: 'succeeded', attempt: 1,
      error_code: null, text_content: '1. 解释事务', warnings: [], width: 300, height: 500 }] })
    await refresh.trigger('click'); await flushPromises()
    expect(wrapper.text()).toContain('已保存的可用转录保留在下方')
    expect(wrapper.text()).toContain('1. 解释事务')
    expect(wrapper.text()).not.toContain('当前没有通过校验的可用转录')
    expect(imageApi.retry).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('shows a rejected retry beside the task and distinguishes an accepted retry waiting for a worker', async () => {
    const wrapper = await render()
    const job = { id: 'j', title: 'failed transcript', status: 'failed', mode: 'review' as const,
      row_version: 1, document_id: null, extraction_job_id: null, duplicate_document_id: null,
      extraction_status: null, review_origin: null, error_code: 'RECOGNITION_INVALID', warnings: [], created_at: '',
      items: [{ id: 'i', asset_id: 'a', ordinal: 0, status: 'failed', attempt: 2,
        error_code: 'RECOGNITION_INVALID', text_content: null, warnings: [], width: 300, height: 500 }] }
    vi.mocked(imageApi.list).mockResolvedValue({ items: [job], has_more: false, page: 1 })
    await wrapper.findAll('button').find(b => b.text() === '刷新')!.trigger('click'); await flushPromises()
    vi.mocked(imageApi.detail).mockResolvedValue(job)
    await wrapper.find('.import-row').trigger('click'); await flushPromises()
    vi.mocked(imageApi.retry).mockRejectedValueOnce(new ApiError(409, 'SOURCE_OR_CONFIG_CHANGED',
      '配置已变更或重试次数已达上限，请重新导入并确认外发'))
    await wrapper.find('.recognition-detail').findAll('button').find(b => b.text().startsWith('重试失败图片'))!.trigger('click')
    await wrapper.findAll('dialog').find(d => d.attributes('open') !== undefined)!.findAll('button').find(b => b.text() === '确认')!.trigger('click')
    await flushPromises()
    expect(wrapper.find('.recognition-detail').text()).toContain('SOURCE_OR_CONFIG_CHANGED')
    expect(wrapper.find('.recognition-detail').text()).toContain('请重新导入并确认外发')
    expect(imageApi.retry).toHaveBeenCalledTimes(1)
    vi.mocked(imageApi.retry).mockResolvedValueOnce(undefined)
    const queued = { ...job, status: 'queued', error_code: null,
      items: [{ ...job.items[0]!, status: 'queued', error_code: null }] }
    vi.mocked(imageApi.detail).mockResolvedValue(queued)
    await wrapper.find('.recognition-detail').findAll('button').find(b => b.text().startsWith('重试失败图片'))!.trigger('click')
    await wrapper.findAll('dialog').find(d => d.attributes('open') !== undefined)!.findAll('button').find(b => b.text() === '确认')!.trigger('click')
    await flushPromises()
    expect(wrapper.find('.recognition-detail').text()).toContain('重试请求已受理')
    expect(wrapper.find('.recognition-detail').text()).toContain('领取后尝试次数才会增加')
    expect(wrapper.find('.recognition-detail').text()).not.toContain('SOURCE_OR_CONFIG_CHANGED')
    expect(imageApi.retry).toHaveBeenCalledTimes(2)
    vi.mocked(imageApi.detail).mockResolvedValue({ ...queued, status: 'failed', error_code: 'RECOGNITION_INVALID_JSON' })
    await wrapper.findAll('button').find(b => b.text() === '刷新')!.trigger('click'); await flushPromises()
    expect(wrapper.find('.recognition-detail').text()).not.toContain('重试请求已受理')
    expect(imageApi.retry).toHaveBeenCalledTimes(2)
    wrapper.unmount()
  })
})
