import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import StudyAssistantPanel from '../StudyAssistantPanel.vue'
import { studyApi, type StudyThread, type StudyPreview } from '@/services/studyApi'
import { useAuthStore } from '@/stores/auth'
import { ApiError } from '@/services/liveApi'
import { readPendingStudy } from '@/composables/studyPending'

vi.mock('@/services/studyApi', async original => {
  const actual = await original<typeof import('@/services/studyApi')>()
  return { ...actual, studyApi: Object.fromEntries(Object.keys(actual.studyApi).map(k => [k, vi.fn()])) }
})
vi.mock('@/services/extractionApi', () => ({ extractionApi: { models: vi.fn(async () => [
  { id: 'model', row_version: 1, name: '离线模型', model: 'test', enabled: true },
  { id: 'vision', row_version: 1, name: '仅图片识别', model: 'vision', enabled: true, purpose: 'vision' },
] ) } }))
vi.mock('@/services/answerApi', () => ({ answerApi: { references: vi.fn(async () => ({ items: [], page: 1, has_more: false })) } }))
const qid = '00000000-0000-4000-8000-000000000001'
const tid = '00000000-0000-4000-8000-000000000002'
const pid = '00000000-0000-4000-8000-000000000003'
const thread = { id: tid, question_id: qid, question_version_id: qid, available: true, can_continue: true,
  row_version: 1, status: 'active', selected_text: '事务', last_sequence: 0, created_at: '' } as StudyThread
const preview = { id: pid, thread_id: tid, thread_version: 1, preview_hash: 'a'.repeat(64),
  can_send: true, evidence: [], history: [], title: '事务', question: '解释', context_text: '事务', model_name: '离线模型',
  intent: 'explain', mode: 'general', expires_at: '2030-01-01T00:00:00Z', selected_text: '事务' } as StudyPreview
const wrappers: ReturnType<typeof mount>[] = []
afterEach(() => {
  wrappers.forEach(w => w.unmount()); wrappers.length = 0
  sessionStorage.clear(); vi.clearAllMocks(); vi.unstubAllGlobals()
})
async function render() {
  const pinia = createPinia()
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: { template: '<p />' } }] })
  await router.push('/')
  useAuthStore(pinia).accept({ id: 'owner', workspace_id: 'w', display_name: '测试', locale: 'zh-CN', timezone: 'Asia/Shanghai' })
  const wrapper = mount(StudyAssistantPanel, { props: { questionId: qid }, global: { plugins: [router, pinia] } })
  wrappers.push(wrapper)
  vi.mocked(studyApi.create).mockResolvedValue({ thread: { ...thread }, receipt: { thread_id: tid } })
  vi.mocked(studyApi.thread).mockResolvedValue({ ...thread })
  vi.mocked(studyApi.messages).mockResolvedValue({ items: [], available: true })
  vi.mocked(studyApi.threads).mockResolvedValue({ items: [thread], has_more: false, next_cursor: null })
  vi.mocked(studyApi.unavailable).mockResolvedValue({ items: [] })
  vi.mocked(studyApi.prepare).mockResolvedValue({ preview, receipt: { thread_id: tid, preview_id: pid } })
  return wrapper
}
function button(wrapper: ReturnType<typeof mount>, label: string) {
  return wrapper.findAll('button').find(b => b.text().includes(label))!
}
async function open(wrapper: ReturnType<typeof mount>) {
  await (wrapper.vm as unknown as { open: (s: unknown) => Promise<void> }).open({
    anchor: { question_id: qid, question_version_id: qid, anchor_kind: 'question_whole' }, intent: 'explain',
  })
  await flushPromises()
}
describe('study send recovery and draft protection', () => {
  it('retains an uncertain command across remount and resolves its receipt without a new send', async () => {
    const wrapper = await render(); await open(wrapper)
    expect(wrapper.find('.model-choice').text()).not.toContain('仅图片识别')
    await button(wrapper, '查看发送内容').trigger('click'); await flushPromises()
    await wrapper.find('.send-preview input').setValue(true)
    vi.mocked(studyApi.send).mockRejectedValue(new TypeError('connection lost'))
    await button(wrapper, '发送').trigger('click'); await flushPromises()
    const command = readPendingStudy('owner')
    expect(command?.body.preview_id).toBe(pid)
    expect(JSON.stringify(command)).not.toContain('事务')
    expect(readPendingStudy('another-owner')).toBeNull()
    const key = vi.mocked(studyApi.send).mock.calls[0]![2]
    wrapper.unmount(); wrappers.pop()
    const restored = await render()
    vi.mocked(studyApi.receipt).mockResolvedValue({ thread_id: tid, job_id: qid })
    await (restored.vm as unknown as { openRecent: () => Promise<void> }).openRecent()
    expect(studyApi.receipt).toHaveBeenCalledWith(key)
    expect(studyApi.send).toHaveBeenCalledTimes(1)
    expect(readPendingStudy('owner')).toBeNull()
  })
  it('replays the same immutable command only after an explicit recovery action', async () => {
    const wrapper = await render(); await open(wrapper)
    await button(wrapper, '查看发送内容').trigger('click'); await flushPromises()
    await wrapper.find('.send-preview input').setValue(true)
    vi.mocked(studyApi.send).mockRejectedValueOnce(new TypeError('connection lost'))
    await button(wrapper, '发送').trigger('click'); await flushPromises()
    const call = vi.mocked(studyApi.send).mock.calls[0]!
    vi.mocked(studyApi.receipt).mockRejectedValue(new ApiError(404, 'RESOURCE_NOT_FOUND', '无回执'))
    vi.mocked(studyApi.send).mockResolvedValue({ receipt: { thread_id: tid, job_id: qid } })
    await button(wrapper, '恢复上次发送').trigger('click'); await flushPromises()
    expect(vi.mocked(studyApi.send).mock.calls[1]).toEqual(call)
    expect(readPendingStudy('owner')).toBeNull()
  })
  it('protects unsent follow-up drafts while a submitted task runs', async () => {
    const wrapper = await render()
    vi.mocked(studyApi.thread).mockResolvedValue({ ...thread, job: {
      id: qid, thread_id: tid, row_version: 1, status: 'running', available: true,
      can_retry: false, error_code: null, usage: {}, model_name: 'test',
    } })
    await open(wrapper)
    const confirm = vi.fn(() => false); vi.stubGlobal('confirm', confirm)
    await wrapper.find('textarea').setValue('下一条尚未发送')
    await wrapper.find('[aria-label="关闭学习助手"]').trigger('click')
    expect(confirm).toHaveBeenCalled()
    expect(wrapper.find('aside').exists()).toBe(true)
  })
})
