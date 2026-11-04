import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import RetrievalPreviewPanel from '../RetrievalPreviewPanel.vue'
import { retrievalApi, type RetrievalPreview } from '@/services/retrievalApi'
import { ApiError } from '@/services/liveApi'

vi.mock('@/services/retrievalApi', () => ({ retrievalApi: {
  configs: vi.fn(), createPreview: vi.fn(), preview: vi.fn(), previews: vi.fn(),
} }))
const ready = (): RetrievalPreview => ({ id:'p', status:'ready', question_id:'q', question_version_id:'v',
  requested_strategy:'hybrid', effective_strategy:'hybrid', preview_hash:'hash', can_generate:true,
  character_count:3, evidence:[], error_code:null, fallback_reason:null, expires_at:new Date(Date.now()+1800000).toISOString() })
async function render() {
  vi.mocked(retrievalApi.configs).mockResolvedValue([{ id:'e', name:'索引模型', provider:'siliconflow', model:'Qwen',
    base_url:'https://api.siliconflow.cn/v1', dimensions:1024, request_dimensions:true,
    embedding_space_id:'s', key_hint:'***', enabled:true, is_default:true, row_version:3 }])
  const wrapper = mount(RetrievalPreviewPanel, { props:{ questionId:'q', referenceIds:['r'], technology:'', techVersion:'' } })
  await flushPromises()
  return wrapper
}
const submitButton = (w: Awaited<ReturnType<typeof render>>) => w.findAll('button').find(b => b.text().startsWith('预览参考片段'))!
afterEach(() => { vi.clearAllMocks(); vi.useRealTimers() })
describe('durable retrieval preview', () => {
  it('uses the configured embedding version without a repeated consent checkbox', async () => {
    const wrapper = await render()
    expect(retrievalApi.createPreview).not.toHaveBeenCalled()
    await wrapper.find('select').setValue('vector')
    expect(submitButton(wrapper).attributes('disabled')).toBeUndefined()
    expect(wrapper.find('input[type=checkbox]').exists()).toBe(false)
    vi.mocked(retrievalApi.createPreview).mockResolvedValue({ id:'p' })
    vi.mocked(retrievalApi.preview).mockResolvedValue(ready())
    await submitButton(wrapper).trigger('click'); await flushPromises()
    expect(retrievalApi.createPreview).toHaveBeenCalledWith('q', expect.objectContaining({
      strategy:'vector', embedding_config_id:'e', config_version:3, consent:true,
    }), expect.any(String))
    expect(wrapper.emitted('ready')?.slice(-1)[0]?.[0]).toMatchObject({ id:'p' })
    wrapper.unmount()
  })

  it('retains the idempotency key if submission response is lost', async () => {
    const wrapper = await render()
    vi.mocked(retrievalApi.createPreview).mockRejectedValue(new Error('网络中断'))
    await submitButton(wrapper).trigger('click'); await flushPromises()
    const first = vi.mocked(retrievalApi.createPreview).mock.calls[0]![2]
    await submitButton(wrapper).trigger('click'); await flushPromises()
    expect(vi.mocked(retrievalApi.createPreview).mock.calls[1]![2]).toBe(first)
    wrapper.unmount()
  })

  it('polls the saved identity after status failure without creating a new paid task', async () => {
    vi.useFakeTimers()
    const wrapper = await render()
    vi.mocked(retrievalApi.createPreview).mockResolvedValue({ id:'p' })
    vi.mocked(retrievalApi.preview).mockRejectedValueOnce(new Error('查询中断')).mockResolvedValue(ready())
    await submitButton(wrapper).trigger('click'); await flushPromises()
    expect(submitButton(wrapper).attributes('disabled')).toBeDefined()
    await vi.advanceTimersByTimeAsync(12000); await flushPromises()
    expect(retrievalApi.createPreview).toHaveBeenCalledTimes(1)
    expect(wrapper.emitted('ready')?.slice(-1)[0]?.[0]).toMatchObject({ id:'p' })
    wrapper.unmount()
  })

  it('discards late responses after selected references change', async () => {
    const wrapper = await render()
    let finish!: (v: RetrievalPreview) => void
    vi.mocked(retrievalApi.createPreview).mockResolvedValue({ id:'p' })
    vi.mocked(retrievalApi.preview).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    await submitButton(wrapper).trigger('click'); await flushPromises()
    await wrapper.setProps({ referenceIds:['other'] })
    finish(ready()); await flushPromises()
    expect(wrapper.emitted('ready')?.slice(-1)[0]?.[0]).toBeNull()
    wrapper.unmount()
  })

  it('clears removed previews and expires accepted snapshots', async () => {
    vi.useFakeTimers()
    const wrapper = await render()
    vi.mocked(retrievalApi.createPreview).mockResolvedValue({ id:'p' })
    vi.mocked(retrievalApi.preview).mockResolvedValue({ ...ready(), expires_at:new Date(Date.now()+1000).toISOString() })
    await submitButton(wrapper).trigger('click'); await flushPromises()
    await vi.advanceTimersByTimeAsync(1001)
    expect(wrapper.emitted('ready')?.slice(-1)[0]?.[0]).toBeNull()
    vi.mocked(retrievalApi.preview).mockRejectedValue(new ApiError(410,'REMOVED','资料已移除'))
    await wrapper.findAll('button').find(b => b.text()==='刷新预览状态')!.trigger('click'); await flushPromises()
    expect(wrapper.emitted('ready')?.slice(-1)[0]?.[0]).toBeNull()
    wrapper.unmount()
  })

  it('does not invalidate keyword results when the unused embedding config changes', async () => {
    let finish!: (configs: Awaited<ReturnType<typeof retrievalApi.configs>>) => void
    vi.mocked(retrievalApi.configs).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const wrapper = mount(RetrievalPreviewPanel, { props:{ questionId:'q', referenceIds:['r'], technology:'', techVersion:'' } })
    vi.mocked(retrievalApi.createPreview).mockResolvedValue({ id:'p' })
    vi.mocked(retrievalApi.preview).mockResolvedValue({ ...ready(), requested_strategy:'keyword', effective_strategy:'keyword' })
    await submitButton(wrapper).trigger('click'); await flushPromises()
    const events = wrapper.emitted('ready')!.length
    expect(wrapper.emitted('ready')?.slice(-1)[0]?.[0]).toMatchObject({ id:'p' })
    finish([{ id:'e', name:'迟到的配置', provider:'siliconflow', model:'Qwen',
      base_url:'https://api.siliconflow.cn/v1', dimensions:1024, request_dimensions:true,
      embedding_space_id:'s', key_hint:'***', enabled:true, is_default:true, row_version:1 }])
    await flushPromises()
    expect(wrapper.emitted('ready')!.length).toBe(events)
    expect(wrapper.emitted('ready')?.slice(-1)[0]?.[0]).toMatchObject({ id:'p' })
    expect(retrievalApi.createPreview).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })
})
