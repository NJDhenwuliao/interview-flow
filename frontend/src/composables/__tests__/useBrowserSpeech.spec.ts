import { defineComponent, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useBrowserSpeech } from '../useBrowserSpeech'

class Recognition {
  static latest: Recognition
  lang = ''; continuous = false; interimResults = false
  onstart: (() => void) | null = null; onend: (() => void) | null = null
  onerror: ((event: { error: string }) => void) | null = null
  onresult: ((event: { resultIndex: number; results: { isFinal: boolean; 0: { transcript: string } }[] }) => void) | null = null
  start = vi.fn(() => this.onstart?.()); stop = vi.fn(); abort = vi.fn()
  constructor() { Recognition.latest = this }
}
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers() })
function render(supported = true) {
  vi.stubGlobal('SpeechRecognition', supported ? Recognition : undefined)
  vi.stubGlobal('webkitSpeechRecognition', undefined)
  vi.stubGlobal('isSecureContext', true)
  const disabled = ref(false), append = vi.fn()
  let voice!: ReturnType<typeof useBrowserSpeech>
  const wrapper = mount(defineComponent({ setup() { voice = useBrowserSpeech(disabled, append); return () => null } }))
  return { wrapper, voice, disabled, append }
}
describe('browser speech input', () => {
  it('appends final text once, displays interim text and never submits', () => {
    const { wrapper, voice, append } = render()
    expect(voice.supported).toBe(true)
    voice.start()
    const engine = Recognition.latest
    const event = { resultIndex: 0, results: [{ isFinal: true, 0: { transcript: '事务隔离' } }, { isFinal: false, 0: { transcript: '正在' } }] }
    engine.onresult?.(event); engine.onresult?.(event)
    expect(append).toHaveBeenCalledExactlyOnceWith('事务隔离')
    expect(voice.interim.value).toBe('正在')
    expect(engine.lang).toBe('zh-CN')
    voice.stop()
    engine.onresult?.({ resultIndex: 1, results: [event.results[0]!, { isFinal: true, 0: { transcript: '数据库' } }] })
    expect(append).toHaveBeenLastCalledWith('数据库')
    engine.onend?.()
    expect(voice.active.value).toBe(false)
    wrapper.unmount()
  })
  it('reports permission failures and rejects late results after disabled/unmount', () => {
    const { wrapper, voice, append, disabled } = render()
    voice.start(); Recognition.latest.onerror?.({ error: 'not-allowed' })
    expect(voice.error.value).toContain('麦克风权限')
    expect(voice.active.value).toBe(false)
    voice.start()
    const late = Recognition.latest.onresult
    disabled.value = true
    late?.({ resultIndex: 0, results: [{ isFinal: true, 0: { transcript: '过期' } }] })
    expect(append).not.toHaveBeenCalled()
    wrapper.unmount()
    expect(Recognition.latest.abort).toHaveBeenCalled()
  })
  it('falls back when unsupported and bounds recording time', () => {
    let result = render(false)
    expect(result.voice.supported).toBe(false)
    result.wrapper.unmount()
    vi.useFakeTimers(); result = render()
    result.voice.start(); vi.advanceTimersByTime(120000)
    expect(Recognition.latest.stop).toHaveBeenCalledOnce()
    vi.advanceTimersByTime(3000)
    expect(result.voice.active.value).toBe(false)
    result.wrapper.unmount()
  })
})
