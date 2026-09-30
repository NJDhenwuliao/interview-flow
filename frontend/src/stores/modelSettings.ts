import { ref } from 'vue'
import { defineStore } from 'pinia'

export const useModelSettingsStore = defineStore('model-settings', () => {
  const visible = ref(false)
  const chatRevision = ref(0)
  const embeddingRevision = ref(0)
  function show() { visible.value = true }
  function hide() { visible.value = false }
  function changed(kind: 'chat' | 'embedding') {
    if (kind === 'chat') chatRevision.value++
    else embeddingRevision.value++
  }
  return { visible, chatRevision, embeddingRevision, show, hide, changed }
})
