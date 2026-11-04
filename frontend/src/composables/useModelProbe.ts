import { computed, onBeforeUnmount, ref } from 'vue'
import { extractionApi } from '@/services/extractionApi'
import { ApiError } from '@/services/liveApi'

/** A rejected probe never automatically schedules another potentially billed call. */
export function useModelProbe() {
  const remaining = ref(0)
  const result = ref<{ state: 'running' | 'success' | 'error'; message: string } | null>(null)
  let timer: ReturnType<typeof setInterval> | undefined
  let alive = true

  function stop() {
    if (timer !== undefined) clearInterval(timer)
    timer = undefined
  }

  async function probe(id: string) {
    if (remaining.value > 0) {
      throw new ApiError(429, 'RATE_LIMITED', `请在 ${remaining.value} 秒后重新测试`, '', remaining.value)
    }
    try {
      result.value = { state: 'running', message: '正在连接模型服务，请稍候…' }
      await extractionApi.probe(id)
      if (alive) result.value = { state: 'success', message: '模型已成功响应，可以使用此配置。' }
    } catch (error) {
      if (alive) result.value = { state: 'error', message: error instanceof Error ? error.message : '测试未完成，请检查配置后重试。' }
      if (alive && error instanceof ApiError && error.status === 429 && error.retryAfter) {
        stop()
        const deadline = Date.now() + error.retryAfter * 1000
        remaining.value = error.retryAfter
        timer = setInterval(() => {
          remaining.value = Math.max(0, Math.ceil((deadline - Date.now()) / 1000))
          if (!remaining.value) stop()
        }, 1000)
      }
      throw error
    }
  }

  onBeforeUnmount(() => { alive = false; stop() })
  return { probe, remaining: computed(() => remaining.value), result }
}
