import { ref } from 'vue'
import { defineStore } from 'pinia'
import { ApiError, liveApi, type CurrentUser } from '@/services/liveApi'
import { invalidateLibraryCache } from '@/services/libraryCache'

export const useAuthStore = defineStore('auth', () => {
  const user = ref<CurrentUser | null>(null)
  const checked = ref(false)
  const connectionError = ref('')
  let pending: Promise<void> | null = null
  let generation = 0
  function clear() {
    invalidateLibraryCache()
    generation++
    user.value = null
    checked.value = true
    connectionError.value = ''
  }
  async function ensure(force = false) {
    if (pending) return pending
    if (checked.value && !force) return
    const current = generation
    pending = (async () => {
      try {
        const result = await liveApi.me()
        if (current === generation) {
          user.value = result
          connectionError.value = ''
          checked.value = true
        }
      } catch (error) {
        if (current !== generation) return
        user.value = null
        checked.value = error instanceof ApiError && error.status === 401
        connectionError.value = checked.value ? '' : '无法连接后端，请检查服务后重试'
      } finally {
        pending = null
      }
    })()
    return pending
  }
  function accept(value: CurrentUser) {
    invalidateLibraryCache()
    generation++
    user.value = value
    checked.value = true
    connectionError.value = ''
  }
  return { user, checked, connectionError, clear, ensure, accept }
})
