import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { libraryApi } from '@/services/libraryApi'
import LiveQuestionsView from '../LiveQuestionsView.vue'
import LiveQuestionDetailView from '../LiveQuestionDetailView.vue'
import { ApiError } from '@/services/liveApi'
vi.mock('@/services/libraryApi', async (original) => {
  const actual = await original<typeof import('@/services/libraryApi')>()
  return { ...actual, libraryApi: {
    list: vi.fn(), terms: vi.fn(), detail: vi.fn(), sources: vi.fn(), history: vi.fn(), duplicates: vi.fn(), edit: vi.fn(),
  } }
})
afterEach(() => { vi.clearAllMocks(); vi.unstubAllGlobals() })
const sample = () => ({
  id: 'q', question_version_id: 'qv', row_version: 2, version_no: 1, title: '原始标准题', question_kind: 'concept' as const,
  topic_labels: ['数据库'], created_at: '2026-09-19T00:00:00Z', sources: [], sources_has_more: false,
})
async function render(path: string) {
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/explore', component: LiveQuestionsView },
    { path: '/explore/questions/:id', component: LiveQuestionDetailView },
    { path: '/login', component: { template: '<p>登录</p>' } },
  ] })
  await router.push(path)
  await router.isReady()
  const wrapper = mount(RouterView, { global: { plugins: [router], stubs: { LiveAnswerPanel: true, QuestionLearningPanel: true, StudyAssistantPanel: true } } })
  await flushPromises()
  return { wrapper, router }
}
describe('live targeted library pages', () => {
  it('shows saved favorite state on each question card', async () => {
    vi.mocked(libraryApi.list).mockResolvedValue({ items: [{ ...sample(), is_favorite: true }], total: 1, page: 1, has_more: false })
    vi.mocked(libraryApi.terms).mockResolvedValue([])
    const { wrapper } = await render('/explore')
    expect(wrapper.find('[aria-label="取消收藏"]').attributes('aria-pressed')).toBe('true')
    expect(wrapper.find('[aria-label="取消收藏"]').text()).toBe('已收藏')
    wrapper.unmount()
  })
  it('renders the question without waiting for management data', async () => {
    vi.mocked(libraryApi.detail).mockResolvedValue(sample())
    const { wrapper } = await render('/explore/questions/q')
    expect(libraryApi.detail).toHaveBeenCalledWith('q', false)
    expect(wrapper.find('.question-reading-card').text()).toContain('原始标准题')
    expect(libraryApi.history).not.toHaveBeenCalled()
    expect(libraryApi.duplicates).not.toHaveBeenCalled()
    expect(libraryApi.sources).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('restores URL filters and does not apply draft filters when paging', async () => {
    vi.mocked(libraryApi.list).mockResolvedValue({ items: [], total: 25, page: 2, has_more: false })
    vi.mocked(libraryApi.terms).mockResolvedValue([])
    const { wrapper, router } = await render('/explore?employment=unknown&demo=false&page=2')
    expect(libraryApi.list).toHaveBeenLastCalledWith(expect.objectContaining({ employment: 'unknown', demo: 'false' }), 2, expect.any(AbortSignal), false)
    await wrapper.find('input').setValue('未应用的搜索')
    await wrapper.findAll('button').find(b => b.text() === '上一页')!.trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query).toMatchObject({ employment: 'unknown', demo: 'false', page: '1' })
    expect(router.currentRoute.value.query.search).toBeUndefined()
    wrapper.unmount()
  })
  it('keeps edit draft on conflict and reloads the server version separately', async () => {
    vi.mocked(libraryApi.detail).mockResolvedValue(sample())
    vi.mocked(libraryApi.terms).mockResolvedValue([])
    vi.mocked(libraryApi.history).mockResolvedValue({ items: [], page: 1, has_more: false })
    vi.mocked(libraryApi.duplicates).mockResolvedValue({ items: [], has_more: false })
    vi.mocked(libraryApi.edit).mockRejectedValue(new ApiError(409, 'VERSION_CONFLICT', '版本冲突'))
    const { wrapper } = await render('/explore/questions/q?employment=unknown')
    await wrapper.findAll('button').find(b => b.text() === '修正标准题')!.trigger('click')
    await wrapper.find('textarea').setValue('我的未保存草稿')
    const inputs = wrapper.findAll('input')
    await inputs[inputs.length - 1]!.setValue('核对表达')
    await wrapper.find('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('版本冲突')
    expect(wrapper.find('textarea').element.value).toBe('我的未保存草稿')
    vi.mocked(libraryApi.detail).mockResolvedValue({ ...sample(), row_version: 3, title: '服务器最新题干' })
    await wrapper.findAll('button').find(b => b.text() === '保留草稿并读取最新状态')!.trigger('click')
    await flushPromises()
    expect(wrapper.find('.question-reading-card').text()).toContain('服务器最新题干')
    expect(wrapper.find('textarea').element.value).toBe('我的未保存草稿')
    wrapper.unmount()
  })
  it('does not let dirty-draft confirmation block session-expiry redirection', async () => {
    vi.mocked(libraryApi.detail).mockResolvedValue(sample())
    vi.mocked(libraryApi.terms).mockResolvedValue([])
    vi.mocked(libraryApi.history).mockResolvedValue({ items: [], page: 1, has_more: false })
    vi.mocked(libraryApi.duplicates).mockResolvedValue({ items: [], has_more: false })
    const confirm = vi.fn().mockReturnValue(false)
    vi.stubGlobal('confirm', confirm)
    const { wrapper, router } = await render('/explore/questions/q')
    await wrapper.findAll('button').find(b => b.text() === '修正标准题')!.trigger('click')
    await router.push('/login')
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/login')
    expect(confirm).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})
