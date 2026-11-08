import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import LiveAnswerPanel from '../LiveAnswerPanel.vue'
import { answerApi, type Answer } from '@/services/answerApi'
import { extractionApi } from '@/services/extractionApi'
import { ApiError } from '@/services/liveApi'
import { retrievalApi } from '@/services/retrievalApi'

vi.mock('@/services/answerApi', async original => {
  const actual = await original<typeof import('@/services/answerApi')>()
  return { ...actual, answerApi: {
    answers: vi.fn(), answer: vi.fn(), jobs: vi.fn(), references: vi.fn(), preview: vi.fn(),
    generate: vi.fn(), generateGeneral: vi.fn(), job: vi.fn(), revise: vi.fn(), action: vi.fn(), cancel: vi.fn(),
  } }
})
vi.mock('@/services/extractionApi', () => ({ extractionApi: { answerModels: vi.fn(), models: vi.fn().mockResolvedValue([]) } }))
vi.mock('@/services/retrievalApi', () => ({ retrievalApi: {
  configs: vi.fn().mockResolvedValue([]), createPreview: vi.fn(), preview: vi.fn(), previews: vi.fn(),
} }))
const metadata = { content_format: 'plain' as const, source_url: '', source_note: '自编', technology: '数据库', tech_version: '', license_note: '自编' }
const sample = (): Answer => ({
  id: 'a', version_no: 1, row_version: 1, review_state: 'pending', is_current: false, stale: false,
  references_updated: false, created_at: '', coverage: 'complete', limitations: '', revision_reason: null,
  sections: [{ id: 's', kind: 'summary', title: '口述版', body: '<img src=x onerror=alert(1)>事务原理',
    citations: [{ label: 'E1', verification_state: 'pending' }] }],
  evidence: [{ label: 'E1', chunk_id: 'c', body: '原文证据😀', document_id: 'r', version_no: 1, title: '参考文档',
    metadata, source_char_start: 0, source_char_end: 6 }],
})
async function render(withAnswer = true) {
  vi.mocked(answerApi.jobs).mockResolvedValue({ items: [], page: 1, has_more: false })
  vi.mocked(answerApi.answers).mockResolvedValue({ items: withAnswer ? [sample()] : [], page: 1, has_more: false })
  vi.mocked(answerApi.answer).mockResolvedValue(sample())
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/', component: LiveAnswerPanel }, { path: '/login', component: { template: '<p>login</p>' } },
  ] })
  await router.push('/')
  const wrapper = mount(LiveAnswerPanel, { props: { questionId: 'q', questionVersionId: 'qv' }, global: { plugins: [router] } })
  await flushPromises()
  return wrapper
}
afterEach(() => { vi.clearAllMocks(); vi.useRealTimers(); vi.unstubAllGlobals() })

describe('versioned reference answers', () => {
  it('shows adoption immediately without waiting for another list refresh', async () => {
    const wrapper=await render()
    await wrapper.findAll('button').find(b=>b.text()==='展开答案')!.trigger('click');await flushPromises()
    vi.mocked(answerApi.action).mockResolvedValue({status:'approved',answer:{...sample(),is_current:true,review_state:'approved'}})
    const listCalls=vi.mocked(answerApi.answers).mock.calls.length
    await wrapper.findAll('button').find(b=>b.text()==='设为当前学习答案')!.trigger('click');await flushPromises()
    expect(wrapper.text()).toContain('✓ 已设为当前学习答案')
    expect(wrapper.findAll('button').find(b=>b.text()==='当前学习答案')!.attributes('disabled')).toBeDefined()
    expect(vi.mocked(answerApi.answers).mock.calls.length).toBe(listCalls)
    wrapper.unmount()
  })
  it('opens Ask AI from a reference answer section with its source identity', async () => {
    const wrapper = await render()
    await wrapper.findAll('button').find(b => b.text() === '展开答案')!.trigger('click'); await flushPromises()
    expect(wrapper.find('.answer-markdown').text()).toContain('事务原理')
    await wrapper.find('.section-ask').trigger('click')
    expect(wrapper.emitted('ask')?.[0]?.[0]).toMatchObject({ anchor: {
      question_id: 'q', question_version_id: 'qv', answer_version_id: 'a', answer_section_id: 's', anchor_kind: 'answer_section_whole',
    } })
    wrapper.unmount()
  })
  it('generates a general answer without loading references or selecting a model', async () => {
    const wrapper = await render(false)
    vi.mocked(answerApi.generateGeneral).mockResolvedValue({ id: 'general-job' })
    await wrapper.findAll('button').find(b => b.text() === '生成答案')!.trigger('click')
    await wrapper.findAll('button').find(b => b.text() === '确认生成')!.trigger('click'); await flushPromises()
    expect(answerApi.generateGeneral).toHaveBeenCalledWith('q', 'qv', expect.any(String))
    expect(answerApi.references).not.toHaveBeenCalled()
    expect(extractionApi.answerModels).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('排队中')
    wrapper.unmount()
  })
  it('opens general generation while answer state loads without loading references', async () => {
    let finish!: (value: Awaited<ReturnType<typeof answerApi.answers>>) => void
    vi.mocked(answerApi.answers).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    vi.mocked(answerApi.references).mockResolvedValue({ items: [], page: 1, has_more: false })
    vi.mocked(extractionApi.answerModels).mockResolvedValue([])
    const wrapper = await render(false)
    await wrapper.findAll('button').find(b => b.text() === '生成答案')!.trigger('click')
    expect(wrapper.find('[aria-label="生成参考答案"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('通用参考答案')
    expect(answerApi.references).not.toHaveBeenCalled()
    finish({ items: [], page: 1, has_more: false }); await flushPromises()
    expect(answerApi.references).not.toHaveBeenCalled()
    expect(answerApi.generate).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('opens generation immediately and exposes loading failures with retry', async () => {
    const wrapper = await render(false)
    let reject!: (error: Error) => void
    vi.mocked(answerApi.references).mockImplementationOnce(() => new Promise((_, fail) => { reject = fail }))
    vi.mocked(extractionApi.answerModels).mockResolvedValue([])
    await wrapper.findAll('button').find(b => b.text() === '生成答案')!.trigger('click')
    await wrapper.find('input[type=checkbox]').setValue(true)
    expect(wrapper.find('[aria-label="生成参考答案"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('正在读取模型与参考资料')
    reject(new Error('参考资料暂不可用')); await flushPromises()
    expect(wrapper.text()).toContain('参考资料暂不可用')
    expect(wrapper.findAll('button').some(b => b.text() === '重新加载配置')).toBe(true)
    wrapper.unmount()
  })
  it('does not generate or fetch answer bodies on initial collapsed render', async () => {
    const wrapper = await render()
    expect(answerApi.generate).not.toHaveBeenCalled()
    expect(answerApi.answer).not.toHaveBeenCalled()
    await wrapper.findAll('button').find(b => b.text() === '展开答案')!.trigger('click')
    await flushPromises()
    expect(answerApi.answer).toHaveBeenCalledWith('a')
    expect(answerApi.generate).not.toHaveBeenCalled()
    expect(wrapper.find('img').exists()).toBe(false)
    await wrapper.find('.citation').trigger('click')
    expect(wrapper.find('[aria-label="引用原文"]').text()).toContain('原文证据😀')
    wrapper.unmount()
  })

  it('preserves a revision draft after CAS conflict', async () => {
    const wrapper = await render()
    await wrapper.findAll('button').find(b => b.text() === '展开答案')!.trigger('click'); await flushPromises()
    await wrapper.findAll('button').find(b => b.text() === '修订答案')!.trigger('click')
    await wrapper.find('input').setValue('解释更准确')
    const textareas = wrapper.findAll('textarea')
    await textareas[1]!.setValue('我的修订草稿')
    vi.mocked(answerApi.revise).mockRejectedValue(new ApiError(409, 'VERSION_CONFLICT', '版本冲突'))
    await wrapper.find('form.revision-form').trigger('submit'); await flushPromises()
    expect(wrapper.text()).toContain('版本冲突')
    expect(wrapper.findAll('textarea')[1]!.element.value).toBe('我的修订草稿')
    wrapper.unmount()
  })

  it('requires optional evidence preview and reuses key after lost response', async () => {
    const wrapper = await render(false)
    vi.mocked(answerApi.references).mockResolvedValue({ items: [{
      id: 'r', title: '参考文档', version_no: 1, version_id: 'v', row_version: 1, is_demo: true, metadata,
    }], has_more: false, page: 1 })
    vi.mocked(extractionApi.answerModels).mockResolvedValue([{ id: 'm', name: '模型', provider: 'deepseek',
      base_url:'https://api.deepseek.com', model: 'deepseek-chat',
      key_hint: '***', enabled: true, is_default: true, row_version: 1 }])
    vi.mocked(retrievalApi.createPreview).mockResolvedValue({ id: 'p' })
    vi.mocked(retrievalApi.preview).mockResolvedValue({ id: 'p', status: 'ready', question_id: 'q', question_version_id: 'v', preview_hash: 'abc',
      character_count: 6, evidence: sample().evidence, can_generate: true, requested_strategy: 'keyword',
      effective_strategy: 'keyword', fallback_reason: null, error_code: null, expires_at: new Date(Date.now()+1800000).toISOString() })
    await wrapper.findAll('button').find(b => b.text() === '生成答案')!.trigger('click'); await flushPromises()
    await wrapper.find('input[type=checkbox]').setValue(true)
    await flushPromises()
    expect(wrapper.text()).not.toContain('默认参考答案模型')
    await wrapper.findAll('input[type=checkbox]')[1]!.setValue(true)
    await wrapper.findAll('button').find(b => b.text().startsWith('预览参考片段'))!.trigger('click'); await flushPromises()
    const generate = () => wrapper.findAll('button').find(b => b.text() === '确认生成')!
    expect(generate().attributes('disabled')).toBeUndefined()
    vi.mocked(answerApi.generate).mockRejectedValue(new Error('响应中断'))
    await generate().trigger('click'); await flushPromises()
    expect(vi.mocked(answerApi.generate).mock.calls[0]![1]).toEqual({
      preview_id: 'p', preview_hash: 'abc', model_config_id: 'm', model_config_version: 1, consent: true,
    })
    const firstKey = vi.mocked(answerApi.generate).mock.calls[0]![2]
    await generate().trigger('click'); await flushPromises()
    expect(vi.mocked(answerApi.generate).mock.calls[1]![2]).toBe(firstKey)
    vi.useFakeTimers()
    vi.mocked(answerApi.generate).mockResolvedValue({ id: 'saved-job' })
    vi.mocked(answerApi.job).mockRejectedValue(new Error('状态请求中断'))
    await generate().trigger('click'); await flushPromises()
    expect(wrapper.text()).toContain('排队中')
    await vi.advanceTimersByTimeAsync(12000); await flushPromises()
    expect(answerApi.job).toHaveBeenCalledWith('saved-job')
    expect(wrapper.text()).toContain('状态请求中断')
    expect(wrapper.findAll('button').find(b => b.text() === '生成答案')!.attributes('disabled')).toBeDefined()
    expect(answerApi.generate).toHaveBeenCalledTimes(3)
    wrapper.unmount()
  })

  it('clears removed answer text and citation evidence when state is refreshed', async () => {
    const wrapper = await render()
    await wrapper.findAll('button').find(b => b.text() === '展开答案')!.trigger('click'); await flushPromises()
    await wrapper.find('.citation').trigger('click')
    vi.mocked(answerApi.answer).mockRejectedValueOnce(new ApiError(404, 'ANSWER_UNAVAILABLE', '资料已移除'))
    vi.mocked(answerApi.answers).mockResolvedValue({ items: [], page: 1, has_more: false })
    await wrapper.setProps({ questionVersion: 2 }); await flushPromises()
    expect(wrapper.text()).not.toContain('事务原理')
    expect(wrapper.find('[aria-label="引用原文"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('资料已移除')
    wrapper.unmount()
  })

  it('queues question changes during requests and preserves the revision CAS base', async () => {
    const wrapper = await render()
    await wrapper.findAll('button').find(b => b.text() === '展开答案')!.trigger('click'); await flushPromises()
    await wrapper.findAll('button').find(b => b.text() === '修订答案')!.trigger('click')
    await wrapper.find('input').setValue('我的修订')
    await wrapper.findAll('textarea')[1]!.setValue('保留我的草稿')
    let finish!: (value: Awaited<ReturnType<typeof answerApi.answers>>) => void
    vi.mocked(answerApi.answers).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    vi.mocked(answerApi.answer).mockResolvedValue({ ...sample(), row_version: 4, stale: true })
    await wrapper.setProps({ questionVersion: 2 })
    await wrapper.setProps({ questionVersion: 3 })
    const calls = vi.mocked(answerApi.answers).mock.calls.length
    finish({ items: [sample()], page: 1, has_more: false }); await flushPromises()
    expect(vi.mocked(answerApi.answers).mock.calls.length).toBeGreaterThan(calls)
    expect(wrapper.findAll('textarea')[1]!.element.value).toBe('保留我的草稿')
    vi.mocked(answerApi.revise).mockRejectedValue(new ApiError(409, 'VERSION_CONFLICT', '版本冲突'))
    await wrapper.find('form.revision-form').trigger('submit'); await flushPromises()
    expect(vi.mocked(answerApi.revise).mock.lastCall![0].row_version).toBe(1)
    await wrapper.findAll('button').find(b => b.text() === '保留草稿并读取最新状态')!.trigger('click'); await flushPromises()
    await wrapper.find('form.revision-form').trigger('submit'); await flushPromises()
    expect(vi.mocked(answerApi.revise).mock.lastCall![0].row_version).toBe(4)
    wrapper.unmount()
  })

  it('protects revisions on question-param navigation but allows expired-session login', async () => {
    vi.mocked(answerApi.jobs).mockResolvedValue({ items: [], page: 1, has_more: false })
    vi.mocked(answerApi.answers).mockResolvedValue({ items: [sample()], page: 1, has_more: false })
    vi.mocked(answerApi.answer).mockResolvedValue(sample())
    const router = createRouter({ history: createMemoryHistory(), routes: [
      { path: '/questions/:id', component: LiveAnswerPanel, props: route => ({ questionId: route.params.id }) },
      { path: '/login', component: { template: '<p>login</p>' } },
    ] })
    await router.push('/questions/q')
    const wrapper = mount(RouterView, { global: { plugins: [router] } }); await flushPromises()
    await wrapper.findAll('button').find(b => b.text() === '展开答案')!.trigger('click'); await flushPromises()
    await wrapper.findAll('button').find(b => b.text() === '修订答案')!.trigger('click')
    const confirm = vi.fn().mockReturnValue(false)
    vi.stubGlobal('confirm', confirm)
    await router.push('/questions/other'); await flushPromises()
    expect(router.currentRoute.value.path).toBe('/questions/q')
    expect(confirm).toHaveBeenCalledTimes(1)
    await router.push('/login'); await flushPromises()
    expect(router.currentRoute.value.path).toBe('/login')
    expect(confirm).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })
})
