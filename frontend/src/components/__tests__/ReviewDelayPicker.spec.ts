import { mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { afterEach, expect, it, vi } from 'vitest'
import ReviewDelayPicker from '../ReviewDelayPicker.vue'

afterEach(() => vi.useRealTimers())
it('offers review presets and rejects invalid custom days instead of scheduling immediately', async () => {
  vi.useFakeTimers(); vi.setSystemTime(new Date('2026-11-03T18:00:00Z'))
  const wrapper = mount(ReviewDelayPicker, { global: { plugins: [createPinia()] } })
  expect(wrapper.findAll('option').map(o => o.text())).toEqual(['立即', '一天后', '三天后', '一周后', '一个月后', '指定天数后'])
  await wrapper.find('select').setValue('1')
  expect(wrapper.emitted('update:modelValue')?.slice(-1)[0]).toEqual(['2026-11-05'])
  await wrapper.find('select').setValue('custom')
  await wrapper.find('input').setValue('0')
  expect(wrapper.emitted('update:valid')?.slice(-1)[0]).toEqual([false])
  await wrapper.find('input').setValue('5')
  expect(wrapper.emitted('update:modelValue')?.slice(-1)[0]).toEqual(['2026-11-09'])
  wrapper.unmount()
})
