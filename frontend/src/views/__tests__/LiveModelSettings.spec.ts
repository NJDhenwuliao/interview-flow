import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import LiveModelSettingsView from '../LiveModelSettingsView.vue'
import { extractionApi } from '@/services/extractionApi'

vi.mock('@/services/extractionApi', () => ({
  extractionApi: { models: vi.fn(), saveModel: vi.fn(), deleteModel: vi.fn(), probe: vi.fn() },
}))
vi.mock('@/components/EmbeddingSettings.vue', () => ({ default: { template: '<div />' } }))

afterEach(() => vi.clearAllMocks())

describe('chat configuration', () => {
  it('saves a named custom endpoint and clears the key without invoking provider calls', async () => {
    vi.mocked(extractionApi.models).mockResolvedValue([])
    const router = createRouter({
      history: createMemoryHistory(), routes: [{ path: '/', component: LiveModelSettingsView }],
    })
    await router.push('/')
    const wrapper = mount(LiveModelSettingsView, { global: { plugins: [router] } })
    await flushPromises()
    await wrapper.find('input[placeholder="工作用模型"]').setValue('面经分析')
    await wrapper.find('input[type=url]').setValue('https://api.example.com/v1')
    await wrapper.find('input[placeholder="模型 ID"]').setValue('my-chat-model')
    await wrapper.find('input[type=password]').setValue('offline-secret')
    vi.mocked(extractionApi.saveModel).mockRejectedValue(new Error('配置冲突'))
    await wrapper.find('form').trigger('submit')
    await flushPromises()
    expect(extractionApi.saveModel).toHaveBeenCalledWith({
      name: '面经分析', provider: 'openai_compatible', base_url: 'https://api.example.com/v1',
      model: 'my-chat-model', api_key: 'offline-secret', is_default: false,
    }, undefined)
    expect(wrapper.find<HTMLInputElement>('input[type=password]').element.value).toBe('')
    expect(wrapper.find<HTMLInputElement>('input[type=url]').element.value).toBe('https://api.example.com/v1')
    expect(extractionApi.probe).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})
