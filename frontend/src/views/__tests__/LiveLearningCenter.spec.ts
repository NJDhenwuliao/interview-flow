import { describe, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import LiveLearningView from '../LiveLearningView.vue'
import { learningApi, type LearningNote } from '@/services/learningApi'
import { libraryApi } from '@/services/libraryApi'

describe('learning center note navigation', () => {
  it('keeps an unsaved note when filtering or pagination is declined', async () => {
    vi.spyOn(libraryApi, 'terms').mockResolvedValue([])
    vi.spyOn(learningApi, 'overview').mockResolvedValue({
      due: 0, overdue: 0, later_today: 0, favorites: 0, completed_today: 0,
      completed_questions_today: 0, learning_revision: 1, timezone: 'Asia/Shanghai',
      next_due_at: null, server_now: '2026-10-03T00:00:00Z',
    })
    vi.spyOn(learningApi, 'reviews').mockResolvedValue({ items: [], has_more: false })
    const note: LearningNote = {
      id: 'n', question_id: 'q', question_version_id: 'v', answer_version_id: null,
      body: 'original', title: '事务隔离', row_version: 1, note_kind: 'question',
    }
    const notes = vi.spyOn(learningApi, 'notes').mockImplementation(async (_filters, page) =>
      ({ items: page === 1 ? [note] : [], has_more: page === 1 }))
    const confirmation = vi.spyOn(window, 'confirm').mockReturnValue(false)
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: '/learning', component: LiveLearningView }],
    })
    await router.push('/learning')
    const wrapper = mount(LiveLearningView, { global: { plugins: [router, createPinia()] } })
    try {
      await flushPromises()
      await wrapper.findAll('button').find(b => b.text() === '学习笔记')!.trigger('click')
      await flushPromises()
      await wrapper.findAll('button').find(b => b.text() === '编辑笔记')!.trigger('click')
      await wrapper.find('textarea').setValue('my unsaved draft')
      await wrapper.findAll('button').find(b => b.text() === '下一页')!.trigger('click')
      await wrapper.find('form.learning-filters').trigger('submit')
      await flushPromises()
      expect(confirmation).toHaveBeenCalledTimes(2)
      expect(wrapper.find('textarea').element.value).toBe('my unsaved draft')
      expect(wrapper.text()).toContain('第 1 页')
      expect(notes).toHaveBeenCalledTimes(1)
      confirmation.mockReturnValue(true)
      await wrapper.findAll('button').find(b => b.text() === '下一页')!.trigger('click')
      await flushPromises()
      expect(wrapper.find('textarea').exists()).toBe(false)
      expect(wrapper.text()).toContain('第 2 页')
      expect(notes).toHaveBeenCalledTimes(2)
    } finally {
      wrapper.unmount()
      vi.restoreAllMocks()
    }
  })
})
