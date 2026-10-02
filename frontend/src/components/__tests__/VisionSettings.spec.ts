import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import VisionSettings from '../VisionSettings.vue'
import { extractionApi } from '@/services/extractionApi'
vi.mock('@/services/extractionApi', () => ({ extractionApi: { visionModels: vi.fn(), saveModel: vi.fn() } }))
describe('vision settings', () => {
  it('submits independent purpose and JSON capability, clears failed key and keeps the draft', async () => {
    vi.mocked(extractionApi.visionModels).mockResolvedValue([])
    vi.mocked(extractionApi.saveModel).mockRejectedValue(new Error('save failed'))
    const wrapper = mount(VisionSettings); await flushPromises()
    await wrapper.find('input[maxlength="80"]').setValue('截图配置')
    await wrapper.find('input[type="url"]').setValue('https://api.test/v1')
    await wrapper.find('input[maxlength="200"]').setValue('vision-model')
    await wrapper.find('input[type="password"]').setValue('offline-test-key')
    await wrapper.find('input[type="checkbox"]').setValue(false)
    await wrapper.find('form').trigger('submit'); await flushPromises()
    expect(extractionApi.saveModel).toHaveBeenCalledWith(expect.objectContaining({ purpose: 'vision',
      provider: 'openai_compatible', json_mode: false, model: 'vision-model' }), undefined)
    expect((wrapper.find('input[type="password"]').element as HTMLInputElement).value).toBe('')
    expect((wrapper.find('input[maxlength="80"]').element as HTMLInputElement).value).toBe('截图配置')
    wrapper.unmount()
  })
})
