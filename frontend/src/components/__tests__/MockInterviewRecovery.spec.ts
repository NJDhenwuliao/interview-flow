import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createRouter, createMemoryHistory } from 'vue-router'
import SessionView from '@/views/LiveMockInterviewSessionView.vue'
import { mockInterviewApi as api, type MockSession, type MockReport } from '@/services/mockInterviewApi'

vi.mock('@/services/mockInterviewApi', () => ({ mockInterviewApi: {
  detail: vi.fn(), report: vi.fn(), action: vi.fn(), draft: vi.fn(), retryReview: vi.fn(),
} }))
const snapshot = (changes: Partial<MockSession> = {}): MockSession => ({
  id: 's', role: '后端实习', company: '', minutes: 30, status: 'needs_attention', row_version: 2,
  turn_count: 1, current_question_id: 'q', current_job_id: 'j', elapsed_seconds: 1, waiting_since: null,
  error_code: 'COACHING_INVALID_RESPONSE', report_status: 'not_requested', created_at: '', event_cursor: 3,
  messages: [], progress: '这段未确认的生成不应一直显示', draft: { body: '', question_id: 'q', row_version: 0 },
  can_retry: false, retry_blocked_reason: '已达到本次生成的重试上限，可以结束面试并保留回答。', job_status: 'failed',
  ...changes,
})
beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('EventSource', class { close() {} })
  vi.stubGlobal('confirm', vi.fn(() => true))
  HTMLElement.prototype.scrollTo = vi.fn()
})
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); vi.resetAllMocks() })
async function render(value = snapshot()) {
  vi.mocked(api.detail).mockResolvedValue(value)
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/mock-interviews/:id', component: SessionView }] })
  await router.push('/mock-interviews/s')
  const w = mount(SessionView, { global: { plugins: [router], stubs: { AnswerMarkdown: true } } })
  await flushPromises()
  return w
}
describe('mock interview recovery', () => {
  it('removes failed provisional text and hides exhausted retry actions', async () => {
    const w = await render()
    expect(w.find('.provisional').exists()).toBe(false)
    expect(w.text()).not.toContain('这段未确认')
    expect(w.text()).toContain('重试上限')
    expect(w.find('.recovery button').exists()).toBe(false)
    w.unmount()
  })
  it('stops the generation cursor when polling observes a failure', async () => {
    const w = await render(snapshot({ status: 'generating', job_status: 'running' }))
    expect(w.find('.provisional').exists()).toBe(true)
    vi.mocked(api.detail).mockResolvedValue(snapshot({ can_retry: true }))
    await vi.advanceTimersByTimeAsync(5000); await flushPromises()
    expect(w.find('.provisional').exists()).toBe(false)
    expect(w.get('.recovery button').text()).toBe('重试本次生成')
    w.unmount()
  })
  it('shows truncation as the real review failure and reflects a queued retry', async () => {
    const report: MockReport = { status: 'partial', score: null, limitations: 'AI练习评价', competencies: [],
      reviews: [{ root_id: 'r', job_id: 'review', question: '缓存如何更新？', topic: '缓存', status: 'failed',
        error_code: 'MODEL_OUTPUT_TRUNCATED', can_retry: true, result: null, sources: [] }] }
    vi.mocked(api.report).mockResolvedValue(report)
    vi.mocked(api.retryReview).mockResolvedValue({ id: 'new-review' })
    const w = await render(snapshot({ status: 'ended' }))
    expect(w.text()).toContain('模型达到输出上限')
    vi.mocked(api.report).mockResolvedValue({ ...report, status: 'running', reviews: [{ ...report.reviews[0]!, status: 'queued', can_retry: false }] })
    await w.get('.review-card button').trigger('click'); await flushPromises()
    expect(api.retryReview).toHaveBeenCalledTimes(1)
    expect(w.text()).toContain('评价已排队')
    expect(w.text()).not.toContain('重试该话题评价')
    w.unmount()
  })
})
