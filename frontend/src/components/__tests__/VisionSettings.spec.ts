import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import VisionSettings from '../VisionSettings.vue'
import { extractionApi } from '@/services/extractionApi'
import { ApiError } from '@/services/liveApi'
vi.mock('@/services/extractionApi', () => ({ extractionApi: { visionModels: vi.fn(), saveModel: vi.fn(), probe: vi.fn() } }))
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks() })
describe('vision settings', () => {
  it('saves generic OCR on a user-selected provider without asking for JSON', async () => {
    vi.mocked(extractionApi.visionModels).mockResolvedValue([])
    vi.mocked(extractionApi.saveModel).mockResolvedValue({} as never)
    const wrapper = mount(VisionSettings); await flushPromises()
    expect(wrapper.get('select').element.value).toBe('openai_ocr')
    expect(wrapper.text()).toContain('系统追加 /chat/completions')
    expect(wrapper.text()).not.toContain('供应商支持 JSON 输出参数')
    await wrapper.find('input[maxlength="80"]').setValue('我的 OCR')
    await wrapper.find('input[type=url]').setValue('https://api.example.com/v1')
    await wrapper.find('input[maxlength="200"]').setValue('organization/ocr-model')
    await wrapper.find('input[type=password]').setValue('offline-key')
    await wrapper.find('textarea').setValue('Read all text.')
    await wrapper.find('form').trigger('submit'); await flushPromises()
    expect(extractionApi.saveModel).toHaveBeenLastCalledWith(expect.objectContaining({
      purpose: 'vision', recognition_mode: 'openai_ocr', base_url: 'https://api.example.com/v1',
      model: 'organization/ocr-model', ocr_prompt: 'Read all text.',
    }), undefined)
    wrapper.unmount()
  })
  it('shows cooldown, allows editing, and never automatically retries a paid probe', async () => {
    vi.useFakeTimers()
    vi.mocked(extractionApi.visionModels).mockResolvedValue([{
      id: 'vision', name: '图片模型', model: 'test', enabled: true,
    } as never])
    vi.mocked(extractionApi.probe).mockRejectedValue(new ApiError(429, 'RATE_LIMITED', '本站测试限额', '', 3))
    vi.mocked(extractionApi.probe).mockClear()
    const browserConfirm = vi.spyOn(window, 'confirm')
    const wrapper = mount(VisionSettings); await flushPromises()
    const button = wrapper.findAll('button').find(b => b.text().includes('测试图片识别'))!
    await button.trigger('click'); await flushPromises()
    expect(wrapper.text()).toContain('测试图片识别？')
    expect(browserConfirm).not.toHaveBeenCalled()
    await wrapper.findAll('button').find(b => b.text() === '开始测试')!.trigger('click')
    await flushPromises()
    expect(wrapper.get('[role=alert]').text()).toContain('本站测试限额')
    expect(button.text()).toBe('等待 3 秒后测试')
    expect(button.attributes('disabled')).toBeDefined()
    expect(wrapper.findAll('button').find(b => b.text() === '编辑')!.attributes('disabled')).toBeUndefined()
    await vi.advanceTimersByTimeAsync(3000)
    expect(button.text()).toContain('测试图片识别')
    expect(button.attributes('disabled')).toBeUndefined()
    expect(extractionApi.probe).toHaveBeenCalledTimes(1)
    wrapper.unmount()
    expect(vi.getTimerCount()).toBe(0)
  })
  it('saves dedicated OCR protocol and removes irrelevant JSON output controls', async () => {
    vi.mocked(extractionApi.visionModels).mockResolvedValue([])
    vi.mocked(extractionApi.saveModel).mockResolvedValue({} as never)
    const wrapper = mount(VisionSettings); await flushPromises()
    await wrapper.find('select').setValue('paddleocr')
    expect(wrapper.text()).toContain('系统追加 /ocr')
    expect(wrapper.text()).not.toContain('供应商支持 JSON 输出参数')
    await wrapper.find('input[maxlength="80"]').setValue('快速 OCR')
    await wrapper.find('input[type=url]').setValue('https://ocr.example.com')
    await wrapper.find('input[maxlength="200"]').setValue('PP-OCRv5')
    await wrapper.find('input[type=password]').setValue('offline-key')
    await wrapper.find('form').trigger('submit'); await flushPromises()
    expect(extractionApi.saveModel).toHaveBeenLastCalledWith(expect.objectContaining({
      purpose: 'vision', recognition_mode: 'paddleocr', model: 'PP-OCRv5',
    }), undefined)
    wrapper.unmount()
  })
  it('submits independent purpose and JSON capability, clears failed key and keeps the draft', async () => {
    vi.mocked(extractionApi.visionModels).mockResolvedValue([])
    vi.mocked(extractionApi.saveModel).mockRejectedValue(new Error('save failed'))
    const wrapper = mount(VisionSettings); await flushPromises()
    await wrapper.find('select').setValue('multimodal')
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
