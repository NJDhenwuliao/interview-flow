import { onBeforeUnmount, ref } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { ApiError } from '@/services/liveApi'

export function learningDate(value: string) {
  return new Date(value).toLocaleString('zh-CN', { timeZone: useAuthStore().user?.timezone || 'Asia/Shanghai' })
}
export function learningChanged(revision?: number) {
  window.dispatchEvent(new Event('interviewflow:learning'))
  const channel = new BroadcastChannel('interviewflow-learning')
  channel.postMessage({ user: useAuthStore().user?.id, revision })
  channel.close()
}
export function useLearningUpdates(refresh: () => void) {
  const auth = useAuthStore()
  const listener = () => refresh()
  const channel = new BroadcastChannel('interviewflow-learning')
  channel.onmessage = e => { if (e.data?.user === auth.user?.id) refresh() }
  window.addEventListener('interviewflow:learning', listener)
  onBeforeUnmount(() => { channel.close(); window.removeEventListener('interviewflow:learning', listener) })
}
export function useLearningCommand() {
  const busy = ref(false), error = ref(''), errorCode = ref(''), uncertain = ref(false)
  let pending: { signature: string; key: string } | null = null, active = true
  onBeforeUnmount(() => { active = false })
  async function run<T>(signature: unknown, fn: (key: string) => Promise<T>): Promise<T | undefined> {
    if (busy.value) return
    const value = JSON.stringify(signature)
    if (pending?.signature !== value) pending = { signature: value, key: crypto.randomUUID() }
    busy.value = true; error.value = ''; errorCode.value = ''; uncertain.value = false
    try {
      const result = await fn(pending.key)
      if (!active) return
      pending = null
      return result
    } catch (e) {
      if (active) {
        error.value = e instanceof Error ? e.message : '提交未确认，请保留页面并重试'
        errorCode.value = e instanceof ApiError ? e.code : 'OUTCOME_UNKNOWN'
        uncertain.value = !(e instanceof ApiError) || e.status >= 500
        if (e instanceof ApiError && e.status < 500) pending = null
      }
    } finally { if (active) busy.value = false }
  }
  return { busy, error, errorCode, uncertain, run }
}
