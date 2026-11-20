import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import PracticeDrawer from '../PracticeDrawer.vue'
import { practiceApi as api, type PracticeDetail } from '@/services/practiceApi'

vi.mock('@/services/practiceApi', () => ({
  practiceApi: { detail: vi.fn(), save: vi.fn(), submit: vi.fn(), start: vi.fn() },
}))

afterEach(() => { vi.unstubAllGlobals(); vi.resetAllMocks() })

it('saves a typed answer and reopens the same completed comparison without submitting again', async () => {
  let onEvent: ((event: { data: string }) => void) | undefined
  vi.stubGlobal('EventSource', class {
    set onmessage(handler: (event: { data: string }) => void) { onEvent = handler }
    close() { onEvent = undefined }
  })
  const draft: PracticeDetail = {
    id: 't', session_id: 's', event_cursor: 10, criterion: 'recovery', disposition: 'active',
    available: true, title: '讲清失败后的恢复与兜底', goal: '说明怎样恢复', question: '删缓存失败怎么办？',
    old_quote: '先更新数据库', attempts: [], messages: [],
    attempt: { id: 'a', body: '', job_id: null, status: null, row_version: 1, assistance: 0,
      attempt: null, error_code: null, result: null },
  }
  const submitted: PracticeDetail = { ...draft, attempt: { ...draft.attempt!, body: '我会按退避策略重试。',
    job_id: 'job', status: 'running', row_version: 3 } }
  const completed: PracticeDetail = { ...submitted, attempt: { ...submitted.attempt!, status: 'succeeded',
    result: { comparison: 'improved', before: { grade: 'missing' }, after: { grade: 'partial', quote: '按退避策略重试' },
      feedback: '补上了如何重试。', next_step: '说明重试耗尽后怎么兜底。' } } }
  vi.mocked(api.detail).mockResolvedValueOnce(draft).mockResolvedValueOnce(submitted).mockResolvedValue(completed)
  vi.mocked(api.save).mockResolvedValue({ row_version: 2, assistance: 0 })
  vi.mocked(api.submit).mockResolvedValue({ id: 'job' })
  const render = () => mount(PracticeDrawer, { props: { targetId: 't' }, global: { stubs: { Teleport: true } } })
  const first = render()
  await flushPromises()
  await first.get('textarea').setValue('我会按退避策略重试。')
  const button = first.findAll('button').find(x => x.text() === '提交并对照')!
  await button.trigger('click')
  await flushPromises()
  expect(api.submit).toHaveBeenCalledWith('t', 'a', expect.objectContaining({ row_version: 2, body: '我会按退避策略重试。' }), expect.any(String))
  expect(first.text()).toContain('正在对照作答')
  const event = onEvent
  event?.({ data: JSON.stringify({ kind: 'practice_ready', job_id: 'different' }) })
  expect(api.detail).toHaveBeenCalledTimes(2)
  first.unmount()
  const reopened = render()
  await flushPromises()
  expect(reopened.text()).toContain('先更新数据库')
  expect(reopened.text()).toContain('说明重试耗尽后怎么兜底。')
  expect(api.submit).toHaveBeenCalledTimes(1)
  reopened.unmount()
})
