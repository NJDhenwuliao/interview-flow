import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import TextModelSettings from '../TextModelSettings.vue'
import VisionSettings from '../VisionSettings.vue'
import EmbeddingSettings from '../EmbeddingSettings.vue'
import { extractionApi, type ModelConfig } from '@/services/extractionApi'
import { retrievalApi, type EmbeddingConfig } from '@/services/retrievalApi'

vi.mock('@/services/extractionApi', () => ({ extractionApi: {
  models: vi.fn(), answerModels: vi.fn(), visionModels: vi.fn(), setDefault: vi.fn(), saveModel: vi.fn(), probe: vi.fn(),
} }))
vi.mock('@/services/retrievalApi', () => ({ retrievalApi: { configs: vi.fn(), setDefault: vi.fn(), saveConfig: vi.fn() } }))
afterEach(() => vi.resetAllMocks())

describe('one click default model selection', () => {
  it.each(['chat', 'answer', 'vision', 'embedding'] as const)('%s switches defaults and preserves the editing draft', async purpose => {
    const first: ModelConfig & EmbeddingConfig = { id: 'first', name: '原默认', is_default: true, enabled: true,
      row_version: 1, provider: 'openai_compatible', model: 'model', base_url: 'https://api.example.com/v1', key_hint: '***',
      dimensions: 1024, request_dimensions: true, embedding_space_id: 'space', recognition_mode: 'openai_ocr' }
    const second = { ...first, id: 'second', name: '另一个模型', is_default: false }
    const disabled = { ...second, id: 'disabled', name: '停用模型', enabled: false }
    let rows = [first, second, disabled]
    const list = purpose === 'embedding' ? retrievalApi.configs : purpose === 'vision' ? extractionApi.visionModels
      : purpose === 'answer' ? extractionApi.answerModels : extractionApi.models
    vi.mocked(list).mockImplementation(async () => rows)
    const setDefault = purpose === 'embedding' ? retrievalApi.setDefault : extractionApi.setDefault
    vi.mocked(setDefault).mockImplementation(async () => {
      rows = rows.map(row => ({ ...row, is_default: row.id === 'second', row_version: row.enabled ? 2 : 1 }))
      return { id: 'second', is_default: true, row_version: 2 }
    })
    const wrapper = purpose === 'embedding' ? mount(EmbeddingSettings, { props: { embedded: true } })
      : purpose === 'vision' ? mount(VisionSettings) : mount(TextModelSettings, { props: { purpose } })
    await flushPromises()
    const button = (text: string, index = 0) => wrapper.findAll('button').filter(b => b.text() === text)[index]!
    expect(button('当前默认').attributes('disabled')).toBeDefined()
    expect(button('设为默认', 1).attributes('disabled')).toBeDefined()
    await button('编辑').trigger('click')
    await wrapper.get('input[maxlength="80"]').setValue('尚未保存的名称')
    await wrapper.get('input[type=password]').setValue('offline-unsaved-key')
    await button('设为默认').trigger('click'); await flushPromises()
    expect(setDefault).toHaveBeenCalledWith(second)
    expect(wrapper.get('[role=status]').text()).toContain('另一个模型')
    expect(wrapper.get<HTMLInputElement>('input[maxlength="80"]').element.value).toBe('尚未保存的名称')
    expect(wrapper.get<HTMLInputElement>('input[type=password]').element.value).toBe('offline-unsaved-key')
    expect(wrapper.emitted('changed')).toHaveLength(1)
    expect((wrapper.vm as unknown as { dirty: boolean }).dirty).toBe(true)
    expect(extractionApi.probe).not.toHaveBeenCalled()
    const save = purpose === 'embedding' ? retrievalApi.saveConfig : extractionApi.saveModel
    expect(save).not.toHaveBeenCalled()
    vi.mocked(save).mockResolvedValue(first)
    await wrapper.get('form').trigger('submit'); await flushPromises()
    expect(save).toHaveBeenCalledWith(expect.objectContaining({ row_version: 2, is_default: false,
      name: '尚未保存的名称', api_key: 'offline-unsaved-key' }), 'first')
    wrapper.unmount()
  })

  it('reports a failed switch without changing badges or discarding the new-model draft', async () => {
    vi.mocked(extractionApi.models).mockResolvedValue([{ id: 'm', name: '模型', enabled: true, is_default: false, row_version: 1 } as ModelConfig])
    vi.mocked(extractionApi.setDefault).mockRejectedValue(new Error('模型配置已变化，请刷新列表后重试'))
    const wrapper = mount(TextModelSettings, { props: { purpose: 'chat' } }); await flushPromises()
    await wrapper.get('input[maxlength="80"]').setValue('新配置草稿')
    await wrapper.findAll('button').find(b => b.text() === '设为默认')!.trigger('click'); await flushPromises()
    expect(wrapper.get('[role=alert]').text()).toContain('请刷新列表')
    expect(wrapper.text()).not.toContain('当前默认')
    expect(wrapper.get<HTMLInputElement>('input[maxlength="80"]').element.value).toBe('新配置草稿')
    expect(wrapper.emitted('changed')).toBeUndefined()
    wrapper.unmount()
  })
})
