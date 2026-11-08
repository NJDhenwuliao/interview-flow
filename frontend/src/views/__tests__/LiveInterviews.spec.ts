import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import LiveInterviewSession from '../LiveInterviewSessionView.vue'
import LiveInterviewSetup from '../LiveInterviewSetupView.vue'
import { interviewApi, answerSlice, type InterviewSession } from '@/services/interviewApi'
import { extractionApi } from '@/services/extractionApi'
import { retrievalApi } from '@/services/retrievalApi'
import { answerApi } from '@/services/answerApi'
import { libraryApi } from '@/services/libraryApi'
import { ApiError } from '@/services/liveApi'
vi.mock('@/services/interviewApi', async original => ({ ...await original<typeof import('@/services/interviewApi')>(),
  interviewApi: { detail: vi.fn(), items: vi.fn(), plan: vi.fn(), draft: vi.fn(), saveDraft: vi.fn(), answer: vi.fn(), action: vi.fn(), preview: vi.fn(), create: vi.fn() } }))
vi.mock('@/services/extractionApi', () => ({ extractionApi: { models: vi.fn() } }))
vi.mock('@/services/retrievalApi', () => ({ retrievalApi: { configs: vi.fn() } }))
vi.mock('@/services/answerApi', () => ({ answerApi: { references: vi.fn() } }))
vi.mock('@/services/libraryApi', async original => ({ ...await original<typeof import('@/services/libraryApi')>(), libraryApi: { terms: vi.fn() } }))
const model = { id: 'model', name: '我的聊天模型', model: 'chat', provider: 'openai_compatible', base_url: 'https://api.example.com/v1', enabled: true, is_default: true, row_version: 1, key_hint: 'mask' }
function session(): InterviewSession {
  return { id: 'session', status: 'waiting_user', mode: 'simulation', row_version: 7, question_limit: 1, followup_limit: 0, call_count: 1, retry_count: 0,
    settings: { target: { role: '后端开发', company: '', employment: 'unknown', recruitment: 'unknown', required_experience_months: null, candidate_experience_months: null, description: '', salary_context: '', topics: [] },
      scope: { filters: {}, question_id: null, include_automatic: false, include_demo: false }, mode: 'simulation', question_limit: 1, followup_limit: 0, minutes: 30, reference_ids: [], strategy: 'keyword',
      embedding_config_id: null, embedding_config_version: null, model_config_id: model.id, model_config_version: 1, scope_hash: '0'.repeat(64), allow_keyword_fallback: false },
    current_item_id: 'item', current_item: { id: 'item', sequence_no: 1, kind: 'main', status: 'waiting', prompt_text: '解释事务隔离', available: true },
    plan_hash: null, plan_origin: null, report_status: 'not_requested', error_code: null, blocked_stage: null, model_config_id: model.id, config_version: 1, model_available: true, created_at: '2026-10-01' }
}
async function render(component: typeof LiveInterviewSession | typeof LiveInterviewSetup, path: string) {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/interviews/:id', component }, { path: '/interviews', component: { template: '<div>records</div>' } }, { path: '/settings', component: { template: '<div>settings</div>' } }] })
  await router.push(path)
  const w = mount(component, { global: { plugins: [router] } }); await flushPromises(); return w
}
beforeEach(() => {
  vi.useFakeTimers()
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
  vi.mocked(extractionApi.models).mockResolvedValue([model])
  vi.mocked(retrievalApi.configs).mockResolvedValue([])
  vi.mocked(libraryApi.terms).mockResolvedValue([])
  vi.mocked(answerApi.references).mockResolvedValue({ items: [], has_more: false, page: 1 })
  vi.mocked(interviewApi.detail).mockResolvedValue(session())
  vi.mocked(interviewApi.items).mockResolvedValue({ items: [session().current_item!] })
  vi.mocked(interviewApi.plan).mockResolvedValue({ items: [], plan_hash: null, origin: '' })
  vi.mocked(interviewApi.draft).mockResolvedValue({ body: '', row_version: 0 })
})
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); vi.clearAllMocks(); vi.unstubAllGlobals() })
describe('live interviews', () => {
  it('offers editable voice transcription without automatically submitting an answer', async () => {
    let recognition: { onstart?: () => void; onresult?: (event: unknown) => void; onend?: () => void; start: () => void; stop: () => void; abort: () => void }
    class Speech {
      onstart?: () => void; onresult?: (event: unknown) => void; onend?: () => void
      start = vi.fn(() => this.onstart?.()); stop = vi.fn(() => this.onend?.()); abort = vi.fn()
      constructor() { recognition = this }
    }
    vi.stubGlobal('SpeechRecognition', Speech); vi.stubGlobal('isSecureContext', true)
    const w = await render(LiveInterviewSession, '/interviews/session')
    const voice = w.findAll('button').find(b => b.text().includes('开始语音输入'))!
    await voice.trigger('click')
    recognition!.onresult?.({ resultIndex: 0, results: [{ isFinal: true, 0: { transcript: '事务需要考虑隔离级别。' } }] })
    await flushPromises()
    expect(w.find('textarea').element.value).toBe('事务需要考虑隔离级别。')
    expect(w.findAll('button').some(b => b.text() === '请先结束语音输入' && b.attributes('disabled') !== undefined)).toBe(true)
    expect(interviewApi.answer).not.toHaveBeenCalled()
    await voice.trigger('click')
    expect(w.findAll('button').some(b => b.text().includes('正式提交'))).toBe(true)
    w.unmount(); vi.unstubAllGlobals()
  })
  it('submits years and months in canonical months for both experience fields', async () => {
    const w = await render(LiveInterviewSetup, '/interviews/new')
    await w.find('input[maxlength="500"]').setValue('后端开发')
    const fields = w.findAll('.experience-field')
    await fields[0]!.find('input').setValue('3')
    await fields[1]!.find('select').setValue('month')
    await fields[1]!.find('input').setValue('18')
    vi.mocked(interviewApi.preview).mockResolvedValue({ scope_hash: '0'.repeat(64), candidate_count: 7, reference_count: 0, missing_indexes: 0, topics: [] })
    await w.findAll('button').find(b => b.text() === '无费用检查范围')!.trigger('click'); await flushPromises()
    vi.mocked(interviewApi.create).mockRejectedValue(new Error('offline'))
    await w.find('form').trigger('submit'); await flushPromises()
    expect(interviewApi.create).toHaveBeenCalledWith(expect.objectContaining({
      target: expect.objectContaining({ required_experience_months: 36, candidate_experience_months: 18 }),
    }), expect.any(String))
    w.unmount()
  })
  it('uses Unicode code point counts and preserves formal submission key on unknown response', async () => {
    const w = await render(LiveInterviewSession, '/interviews/session')
    expect(answerSlice('A😀中B', 1, 3)).toBe('😀中')
    await w.find('textarea').setValue('😀回答')
    vi.mocked(interviewApi.saveDraft).mockResolvedValue({ body: '😀回答', row_version: 1 })
    vi.mocked(interviewApi.answer).mockRejectedValue(new Error('response lost'))
    const button = w.findAll('button').find(b => b.text().includes('正式提交'))!
    await button.trigger('click'); await flushPromises()
    expect(w.find('textarea').element.value).toBe('😀回答')
    const key = vi.mocked(interviewApi.answer).mock.calls[0]![3]
    await button.trigger('click'); await flushPromises()
    expect(vi.mocked(interviewApi.answer).mock.calls[1]![3]).toBe(key)
    expect(w.text()).toContain('3 / 8000')
    w.unmount()
  })
  it('keeps local draft on CAS conflict and requires explicit merge', async () => {
    const w = await render(LiveInterviewSession, '/interviews/session')
    vi.mocked(interviewApi.saveDraft).mockRejectedValue(new ApiError(409, 'DRAFT_CONFLICT', '另一个页面已修改草稿'))
    await w.find('textarea').setValue('本地文字')
    await vi.advanceTimersByTimeAsync(1100); await flushPromises()
    expect(w.find('textarea').element.value).toBe('本地文字')
    expect(w.text()).toContain('草稿冲突')
    expect(interviewApi.answer).not.toHaveBeenCalled()
    w.unmount()
  })
  it('ignores a late draft response after private page is unmounted', async () => {
    let resolve: (v: { body: string; row_version: number }) => void = () => {}
    vi.mocked(interviewApi.draft).mockReturnValue(new Promise(r => { resolve = r }))
    const w = await render(LiveInterviewSession, '/interviews/session')
    w.unmount()
    resolve({ body: '旧账号草稿', row_version: 1 }); await flushPromises()
    expect(interviewApi.saveDraft).not.toHaveBeenCalled()
  })
  it('does not create or call prepare before explicit scope preview', async () => {
    const w = await render(LiveInterviewSetup, '/interviews/new')
    await w.find('input[maxlength="500"]').setValue('Agent开发')
    expect(interviewApi.preview).not.toHaveBeenCalled()
    expect(interviewApi.create).not.toHaveBeenCalled()
    const button = w.findAll('button').find(b => b.text() === '无费用检查范围')!
    vi.mocked(interviewApi.preview).mockResolvedValue({ scope_hash: '0'.repeat(64), candidate_count: 7, reference_count: 0, missing_indexes: 0, topics: ['RAG'] })
    await button.trigger('click'); await flushPromises()
    expect(w.text()).toContain('7 道有效候选题')
    expect(w.text()).not.toContain('知识点（完整标签）')
    const input = w.find('input[maxlength="500"]')
    await input.setValue('新的训练名称')
    expect(w.text()).not.toContain('7 道有效候选题')
    expect(interviewApi.action).not.toHaveBeenCalled()
    w.unmount()
  })
})
