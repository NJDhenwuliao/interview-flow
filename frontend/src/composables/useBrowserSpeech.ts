import { computed, onBeforeUnmount, onMounted, ref, watch, type Ref } from 'vue'

interface SpeechResult { isFinal: boolean; 0: { transcript: string } }
interface SpeechEvent { resultIndex: number; results: ArrayLike<SpeechResult> }
interface BrowserSpeech {
  lang: string; continuous: boolean; interimResults: boolean
  onstart: (() => void) | null; onend: (() => void) | null
  onerror: ((event: { error: string }) => void) | null
  onresult: ((event: SpeechEvent) => void) | null
  start(): void; stop(): void; abort(): void
}
type SpeechConstructor = new () => BrowserSpeech
type SpeechWindow = Window & { SpeechRecognition?: SpeechConstructor; webkitSpeechRecognition?: SpeechConstructor }

/** User-initiated browser transcription only; no application audio upload or auto-submit. */
export function useBrowserSpeech(disabled: Ref<boolean>, append: (text: string) => void) {
  const constructor = (window as SpeechWindow).SpeechRecognition || (window as SpeechWindow).webkitSpeechRecognition
  const supported = !!constructor && window.isSecureContext !== false
  const state = ref<'idle' | 'starting' | 'listening' | 'stopping'>('idle')
  const interim = ref(''), error = ref(''), notice = ref('')
  const active = computed(() => state.value !== 'idle')
  let current: BrowserSpeech | null = null, deadline: ReturnType<typeof setTimeout> | undefined
  let stopDeadline: ReturnType<typeof setTimeout> | undefined

  function cancel() {
    const previous = current; current = null
    clearTimeout(deadline); clearTimeout(stopDeadline)
    state.value = 'idle'; interim.value = ''
    if (previous) {
      previous.onstart = previous.onresult = previous.onerror = previous.onend = null
      try { previous.abort() } catch { /* already stopped */ }
    }
  }
  function stop() {
    if (!current || state.value === 'stopping') return
    if (state.value === 'starting') { cancel(); return }
    state.value = 'stopping'; clearTimeout(deadline)
    try { current.stop() } catch { cancel(); return }
    // A wedged browser must not keep the submission button locked forever.
    stopDeadline = setTimeout(() => { cancel(); notice.value = '语音已结束，已识别的文字保留在回答框中。' }, 3000)
  }
  function start() {
    if (!constructor || disabled.value || active.value || !supported) return
    error.value = ''; notice.value = ''; interim.value = ''
    const speech = new constructor(), finalized = new Set<number>()
    current = speech; state.value = 'starting'
    speech.lang = 'zh-CN'; speech.continuous = true; speech.interimResults = true
    speech.onstart = () => { if (current === speech) state.value = 'listening' }
    speech.onresult = event => {
      if (current !== speech || disabled.value) return
      const pending: string[] = []
      for (let i = 0; i < event.results.length; i++) {
        if (current !== speech || disabled.value) break
        const result = event.results[i]!, text = result[0]?.transcript || ''
        if (result.isFinal) {
          if (!finalized.has(i)) { finalized.add(i); if (text.trim()) append(text.trim()) }
        } else pending.push(text)
      }
      interim.value = pending.join('')
    }
    speech.onerror = event => {
      if (current !== speech) return
      error.value = ({
        'not-allowed': '麦克风权限被拒绝。请在浏览器地址栏的站点权限中允许使用麦克风。',
        'service-not-allowed': '浏览器未允许语音识别服务，请检查浏览器设置或换用 Chrome / Edge。',
        'audio-capture': '没有可用的麦克风，请检查设备连接和系统权限。',
        'network': '浏览器语音服务连接失败，请检查网络；也可以继续键盘输入。',
        'no-speech': '没有听到清晰语音，已识别文字保留，可重新开始。',
        'language-not-supported': '当前浏览器语音服务不支持中文，请使用其他浏览器。',
        'aborted': '',
      } as Record<string, string>)[event.error] ?? '语音识别未完成，已识别文字保留，可重新开始。'
      cancel()
    }
    speech.onend = () => {
      if (current !== speech) return
      notice.value = '语音输入已结束，请核对文字后提交。'
      cancel()
    }
    try {
      speech.start()
      deadline = setTimeout(() => { notice.value = '本段语音已达2分钟，请核对文字后再继续。'; stop() }, 120000)
    } catch { cancel(); error.value = '无法启动语音输入，请检查麦克风权限或换用 Chrome / Edge。' }
  }
  const visibility = () => { if (document.hidden) stop() }
  watch(disabled, value => { if (value) cancel() }, { flush: 'sync' })
  onMounted(() => document.addEventListener('visibilitychange', visibility))
  onBeforeUnmount(() => { cancel(); document.removeEventListener('visibilitychange', visibility) })
  return { supported, state, active, interim, error, notice, start, stop, cancel }
}
