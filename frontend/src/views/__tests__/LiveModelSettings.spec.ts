import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import LiveModelSettingsView from '../LiveModelSettingsView.vue'
import { extractionApi } from '@/services/extractionApi'
import TextModelSettings from '@/components/TextModelSettings.vue'

vi.mock('@/services/extractionApi', () => ({
  extractionApi: { models: vi.fn(), answerModels: vi.fn(), saveModel: vi.fn(), deleteModel: vi.fn(), probe: vi.fn() },
}))
vi.mock('@/components/EmbeddingSettings.vue', () => ({ default: { template: '<div />' } }))

afterEach(() => vi.clearAllMocks())

describe('chat configuration', () => {
  it('shows the probe result in a dialog', async () => {
    vi.mocked(extractionApi.models).mockResolvedValue([{
      id: 'm', name: '我的模型', enabled: true, is_default: true, row_version: 1,
      base_url: 'https://api.example.com', model: 'test', provider: 'openai_compatible', key_hint: '***',
    }])
    vi.mocked(extractionApi.probe).mockResolvedValue({ ok: true })
    const wrapper = mount(TextModelSettings, { props: { purpose: 'chat' } }); await flushPromises()
    await wrapper.findAll('button').find(b => b.text().includes('测试连接'))!.trigger('click')
    await wrapper.findAll('button').find(b => b.text() === '开始测试')!.trigger('click'); await flushPromises()
    const dialog = wrapper.findAll('dialog').find(d => d.attributes('open') !== undefined)!
    expect(dialog.text()).toContain('连接测试成功')
    expect(dialog.text()).toContain('模型已成功响应')
    wrapper.unmount()
  })
  it('saves a dedicated default answer model and preserves its draft across tabs', async () => {
    vi.mocked(extractionApi.models).mockResolvedValue([])
    vi.mocked(extractionApi.answerModels).mockResolvedValue([])
    vi.mocked(extractionApi.saveModel).mockResolvedValue({} as never)
    const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: LiveModelSettingsView }] })
    await router.push('/')
    const wrapper = mount(LiveModelSettingsView, { global: { plugins: [router] } })
    await flushPromises()
    const tab = wrapper.findAll('[role=tab]').find(t => t.text().includes('参考答案'))!
    await tab.trigger('click'); await flushPromises()
    const panel = () => wrapper.findAll('[role=tabpanel]')[1]!
    await panel().find('input[maxlength="80"]').setValue('我的答案模型')
    await panel().find('input[type=password]').setValue('offline-answer-key')
    await wrapper.findAll('[role=tab]')[0]!.trigger('click')
    await tab.trigger('click')
    expect(panel().find<HTMLInputElement>('input[maxlength="80"]').element.value).toBe('我的答案模型')
    await panel().find('form').trigger('submit'); await flushPromises()
    expect(extractionApi.saveModel).toHaveBeenCalledWith(expect.objectContaining({
      purpose: 'answer', name: '我的答案模型', is_default: true,
    }), undefined)
    expect(extractionApi.probe).not.toHaveBeenCalled()
    wrapper.unmount()
  })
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
      purpose: 'chat', name: '面经分析', provider: 'openai_compatible', base_url: 'https://api.example.com/v1',
      model: 'my-chat-model', api_key: 'offline-secret', is_default: false,
    }, undefined)
    expect(wrapper.find<HTMLInputElement>('input[type=password]').element.value).toBe('')
    expect(wrapper.find<HTMLInputElement>('input[type=url]').element.value).toBe('https://api.example.com/v1')
    expect(extractionApi.probe).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})
