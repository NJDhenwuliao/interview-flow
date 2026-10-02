import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import ImageImportPanel from '../ImageImportPanel.vue'
import { imageApi } from '@/services/imageApi'
import { extractionApi } from '@/services/extractionApi'
import { ApiError } from '@/services/liveApi'
vi.mock('@/services/imageApi', () => ({ imageApi: { list: vi.fn(), upload: vi.fn(), create: vi.fn(), detail: vi.fn(), removeAsset: vi.fn() },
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
  it('pastes images, sorts them, preserves explicit consent and retries upload without duplicate IDs', async () => {
    const wrapper = await render()
    const image1 = new File(['image'], 'one.png', { type: 'image/png' })
    const image2 = new File(['image'], 'two.png', { type: 'image/png' })
    await wrapper.find('form').trigger('paste', { clipboardData: { items: [
      { kind: 'file', type: 'image/png', getAsFile: () => image1 },
      { kind: 'file', type: 'image/png', getAsFile: () => image2 }] } })
    expect(wrapper.findAll('.image-card')).toHaveLength(2)
    await wrapper.findAll('.image-actions')[0]!.findAll('button')[1]!.trigger('click')
    expect(wrapper.findAll('.image-card small')[0]!.text()).toContain('two.png')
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
})
