import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import { defineComponent, ref } from 'vue'
import ExperienceInput from '../ExperienceInput.vue'
function render(value: number | null = null) {
  return mount(defineComponent({
    components: { ExperienceInput },
    setup: () => ({ months: ref(value) }),
    template: '<ExperienceInput v-model="months" label="岗位要求经验" /><output>{{ months === null ? "未知" : months }}</output>',
  }))
}
describe('experience duration', () => {
  it('defaults to years and preserves duration through repeated unit changes', async () => {
    const w = render()
    expect(w.find('select').element.value).toBe('year')
    await w.find('input').setValue('3')
    expect(w.find('output').text()).toBe('36')
    await w.find('select').setValue('month')
    expect(w.find('input').element.value).toBe('36')
    await w.find('input').setValue('17')
    for (let n = 0; n < 3; n++) {
      await w.find('select').setValue('year')
      await w.find('select').setValue('month')
    }
    expect(w.find('input').element.value).toBe('17')
    expect(w.find('output').text()).toBe('17')
    w.unmount()
  })
  it('distinguishes unknown and zero, accepts half years and rejects fractional months and overflow', async () => {
    const w = render()
    expect(w.find('output').text()).toBe('未知')
    await w.find('input').setValue('0')
    expect(w.find('output').text()).toBe('0')
    await w.find('input').setValue('1.5')
    expect(w.find('output').text()).toBe('18')
    await w.find('input').setValue('1.1')
    expect(w.find('input').element.validity.valid).toBe(false)
    expect(w.text()).toContain('整月')
    await w.find('input').setValue('51')
    expect(w.find('input').element.validity.valid).toBe(false)
    await w.find('input').setValue('')
    expect(w.find('output').text()).toBe('未知')
    expect(w.find('input').element.validity.valid).toBe(true)
    w.unmount()
  })
})
