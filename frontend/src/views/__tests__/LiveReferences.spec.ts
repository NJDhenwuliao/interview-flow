import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import LiveReferencesView from '../LiveReferencesView.vue'
import { answerApi } from '@/services/answerApi'

vi.mock('@/services/answerApi', () => ({ answerApi: {
  references: vi.fn(), reference: vi.fn(), versions: vi.fn(), chunks: vi.fn(), saveReference: vi.fn(), importWord: vi.fn(),
} }))
vi.mock('@/services/retrievalApi', () => ({ retrievalApi: {
  configs: vi.fn().mockResolvedValue([]),
  indexStatus: vi.fn().mockResolvedValue({ indexes: [], latest_job_id: null }),
} }))
afterEach(() => { vi.clearAllMocks(); vi.unstubAllGlobals() })
const metadata = { content_format: 'plain' as const, source_url: '', source_note: '',
  technology: '', tech_version: '', license_note: '自编' }
async function render() {
  vi.mocked(answerApi.references).mockResolvedValue({ items: [], page: 1, has_more: false })
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/references', component: LiveReferencesView }, { path: '/login', component: { template: '<p>login</p>' } },
  ] })
  await router.push('/references')
  const wrapper = mount(RouterView, { global: { plugins: [router] } })
  await flushPromises()
  await wrapper.findAll('button').find(b => b.text() === '添加参考资料')!.trigger('click')
  return { wrapper, router }
}
describe('technical reference drafts', () => {
  it('imports Word into an editable draft without requiring metadata fields', async () => {
    const { wrapper } = await render()
    expect(wrapper.findAll('button').some(b => b.text() === '导入 Word 文档（.docx）')).toBe(true)
    vi.mocked(answerApi.importWord).mockResolvedValue({ raw_text: 'Word正文', content_format: 'plain', notice: '请核对后保存' })
    const file = new File(['stub'], '事务.docx')
    const input = wrapper.find('input[type=file]')
    Object.defineProperty(input.element, 'files', { configurable: true, value: [file] })
    await input.trigger('change'); await flushPromises()
    expect(answerApi.importWord).toHaveBeenCalledWith(file)
    expect(wrapper.find('textarea').element.value).toBe('Word正文')
    expect(wrapper.find('.reference-form').text()).not.toContain('授权说明')
    expect(wrapper.find('.reference-form').text()).not.toContain('技术名称')
    expect(answerApi.saveReference).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('locks editing and saving while reading a local UTF-8 file', async () => {
    const { wrapper } = await render()
    let finish!: (buffer: ArrayBuffer) => void
    const file = { name: 'notes.md', size: 12, arrayBuffer: () => new Promise<ArrayBuffer>(resolve => { finish = resolve }) }
    const input = wrapper.find('input[type=file]')
    Object.defineProperty(input.element, 'files', { configurable: true, value: [file] })
    await input.trigger('change')
    expect(wrapper.find('fieldset').attributes('disabled')).toBeDefined()
    expect(wrapper.findAll('button').find(b => b.text() === '添加参考资料')!.attributes('disabled')).toBeDefined()
    expect(answerApi.saveReference).not.toHaveBeenCalled()
    finish(new TextEncoder().encode('事务\r\n隔离').buffer); await flushPromises()
    expect(wrapper.find('textarea').element.value).toBe('事务\n隔离')
    expect(wrapper.find('fieldset').attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })

  it('confirms a query-based reference switch exactly once before discarding the draft', async () => {
    const { wrapper, router } = await render()
    await wrapper.find('textarea').setValue('未保存的草稿')
    const confirm = vi.fn().mockReturnValue(true)
    vi.stubGlobal('confirm', confirm)
    const id = '00000000-0000-4000-8000-000000000001'
    vi.mocked(answerApi.reference).mockResolvedValue({
      id, title: '目标资料', raw_text: '新的资料正文', version_no: 1, version_id: 'v', row_version: 1, is_demo: true, metadata,
    })
    vi.mocked(answerApi.versions).mockResolvedValue({ items: [], page: 1, has_more: false })
    vi.mocked(answerApi.chunks).mockResolvedValue({ items: [], page: 1, has_more: false })
    await router.push(`/references?reference=${id}`); await flushPromises()
    expect(confirm).toHaveBeenCalledTimes(1)
    expect(wrapper.text()).toContain('新的资料正文')
    expect(wrapper.find('textarea').exists()).toBe(false)
    wrapper.unmount()
  })
})
