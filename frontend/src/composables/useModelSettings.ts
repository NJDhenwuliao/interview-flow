import { inject, provide, watch, type InjectionKey } from 'vue'
import { useRouter } from 'vue-router'
import { storeToRefs } from 'pinia'
import { useModelSettingsStore } from '@/stores/modelSettings'

type SettingsStore = ReturnType<typeof useModelSettingsStore>
const settingsKey: InjectionKey<SettingsStore> = Symbol('model-settings')

export function provideModelSettings(settings: SettingsStore) {
  provide(settingsKey, settings)
}

export function useModelSettings() {
  const settings = inject(settingsKey, null)
  const router = useRouter()
  return () => settings ? settings.show() : void router.push('/settings')
}

// Updating only the configuration list preserves the business page's unsaved work.
export function useModelConfigUpdates(kind: 'chat' | 'embedding' | 'vision' | 'answer', refresh: () => void) {
  const settings = inject(settingsKey, null)
  if (!settings) return
  const { chatRevision, embeddingRevision, visionRevision, answerRevision } = storeToRefs(settings)
  watch(kind === 'chat' ? chatRevision : kind === 'vision' ? visionRevision : kind === 'answer' ? answerRevision : embeddingRevision, refresh)
}
