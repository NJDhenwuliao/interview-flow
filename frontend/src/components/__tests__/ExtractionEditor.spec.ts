import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import ExtractionEditor from '../ExtractionEditor.vue'
import type { ExtractionResult } from '@/services/extractionApi'
vi.mock('@/services/libraryApi', () => ({ libraryApi: { terms: vi.fn().mockResolvedValue([]) } }))

function sample(): ExtractionResult {
  return { schema_version: 1, is_interview: true, reason: '', cases: [] }
}
describe('human review editor', () => {
  it('creates unknown fields without inventing facts, then adds a question', async () => {
    const result = sample()
    const wrapper = mount(ExtractionEditor, { props: { modelValue: result, disabled: false } })
    await wrapper.findAll('button').find(b => b.text() === '添加面试经历')!.trigger('click')
    expect(result.cases[0]!.company).toEqual({ value: null, evidence: '' })
    await wrapper.findAll('button').find(b => b.text() === '添加轮次')!.trigger('click')
    await wrapper.findAll('button').find(b => b.text() === '添加问题')!.trigger('click')
    expect(result.cases[0]!.rounds[0]!.questions[0]).toEqual({ text: '', evidence: '', kind: 'concept', origin: 'uncertain' })
    wrapper.unmount()
  })
  it('disables edits for approved or stale jobs and renders untrusted text as text', () => {
    const result = sample()
    result.reason = '<script>alert("untrusted")</script>'
    const wrapper = mount(ExtractionEditor, { props: { modelValue: result, disabled: true } })
    expect(wrapper.get('fieldset').attributes()).toHaveProperty('disabled')
    expect(wrapper.find('script').exists()).toBe(false)
    expect(wrapper.find('textarea').element.value).toBe(result.reason)
    wrapper.unmount()
  })
})
