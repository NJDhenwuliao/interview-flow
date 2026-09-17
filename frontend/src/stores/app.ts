import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { api } from '@/services/api'
import type { AppData, StudyRecord } from '@/types/domain'

export const useAppStore = defineStore('interviewflow', () => {
  const data = ref<AppData>({ questions: [], sources: [], study: {}, sessions: [], model: null })
  const loading = ref(true)
  const error = ref('')
  const toast = ref('')
  let toastTimer: ReturnType<typeof setTimeout>
  const favoriteCount = computed(
    () => Object.values(data.value.study).filter((s) => s.favorite).length,
  )
  const reviewCount = computed(
    () => Object.values(data.value.study).filter((s) => s.mastery === '待复习').length,
  )
  function notify(message: string) {
    toast.value = message
    clearTimeout(toastTimer)
    toastTimer = setTimeout(() => (toast.value = ''), 3500)
  }
  async function load() {
    loading.value = true
    error.value = ''
    try {
      data.value = await api.load()
    } catch (e) {
      error.value = e instanceof Error ? e.message : '加载失败'
    } finally {
      loading.value = false
    }
  }
  async function refresh() {
    data.value = await api.load()
  }
  function study(id: string): StudyRecord {
    return data.value.study[id] || { favorite: false, mastery: '未学习', note: '' }
  }
  async function updateStudy(id: string, patch: Partial<StudyRecord>) {
    const record = { ...study(id), ...patch }
    await api.updateStudy(id, record)
    data.value.study[id] = record
  }
  async function toggleFavorite(id: string) {
    try {
      await updateStudy(id, { favorite: !study(id).favorite })
    } catch (e) {
      notify(String(e))
    }
  }
  return {
    data,
    loading,
    error,
    toast,
    favoriteCount,
    reviewCount,
    notify,
    load,
    refresh,
    study,
    updateStudy,
    toggleFavorite,
  }
})
