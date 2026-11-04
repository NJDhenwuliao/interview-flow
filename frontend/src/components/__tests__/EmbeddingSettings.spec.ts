import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import EmbeddingSettings from '../EmbeddingSettings.vue'
import { retrievalApi } from '@/services/retrievalApi'

vi.mock('@/services/retrievalApi', () => ({ retrievalApi: { configs:vi.fn(), saveConfig:vi.fn(), removeConfig:vi.fn() } }))
async function render() {
  vi.mocked(retrievalApi.configs).mockResolvedValue([])
  const router = createRouter({ history:createMemoryHistory(), routes:[{ path:'/', component:EmbeddingSettings }] })
  await router.push('/')
  const wrapper = mount(EmbeddingSettings, { global:{ plugins:[router] } })
  await flushPromises()
  return wrapper
}
afterEach(() => { vi.clearAllMocks() })
describe('independent embedding settings', () => {
  it('clears the secret even when saving fails, preserves the name draft', async () => {
    const wrapper = await render()
    await wrapper.find('input[type=password]').setValue('offline-secret')
    await wrapper.find('input:not([type=password])').setValue('我的配置')
    vi.mocked(retrievalApi.saveConfig).mockRejectedValue(new Error('版本冲突'))
    await wrapper.find('form').trigger('submit'); await flushPromises()
    expect(wrapper.find<HTMLInputElement>('input[type=password]').element.value).toBe('')
    expect(wrapper.find<HTMLInputElement>('input:not([type=password])').element.value).toBe('我的配置')
    expect(wrapper.text()).toContain('版本冲突')
    wrapper.unmount()
  })

  it('only saves credentials, never launches indexing implicitly', async () => {
    const wrapper = await render()
    await wrapper.find('input[type=password]').setValue('offline-secret')
    await wrapper.find('input:not([type=password])').setValue('我的配置')
    vi.mocked(retrievalApi.saveConfig).mockResolvedValue({
      id:'e', name:'我的配置', provider:'siliconflow', model:'Qwen', embedding_space_id:'s',
      base_url:'https://api.siliconflow.cn/v1', dimensions:1024, request_dimensions:true,
      key_hint:'***', enabled:true, is_default:true, row_version:1,
    })
    await wrapper.find('form').trigger('submit'); await flushPromises()
    expect(retrievalApi.saveConfig).toHaveBeenCalledWith({
      name:'我的配置', provider:'openai_compatible', base_url:'https://api.siliconflow.cn/v1',
      model:'Qwen/Qwen3-Embedding-0.6B', dimensions:1024, request_dimensions:true,
      is_default:true, api_key:'offline-secret',
    }, undefined)
    expect(wrapper.find<HTMLInputElement>('input[type=password]').element.value).toBe('')
    expect(wrapper.text()).toContain('未调用外部服务')
    wrapper.unmount()
  })
})
