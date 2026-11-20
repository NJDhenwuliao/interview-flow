<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import AppDialog from './AppDialog.vue'
import LiveModelSettingsView from '@/views/LiveModelSettingsView.vue'
import SettingsView from '@/views/SettingsView.vue'
import { isMock } from '@/services/mode'
import { useModelSettingsStore } from '@/stores/modelSettings'

const settings = useModelSettingsStore()
const router = useRouter()
const liveForm = ref<InstanceType<typeof LiveModelSettingsView>>()
const mockForm = ref<InstanceType<typeof SettingsView>>()
const closingMessage = ref('')
const busy = computed(() => isMock ? !!mockForm.value?.busy : !!liveForm.value?.isBusy)
const dirty = computed(() => isMock ? !!mockForm.value?.dirty : !!liveForm.value?.hasDraft)
watch(busy, value => { if (!value) closingMessage.value = '' })
function canClose() {
  if (busy.value) {
    closingMessage.value = '正在处理配置，请等待操作完成后关闭。'
    return false
  }
  closingMessage.value = ''
  return !dirty.value || window.confirm('模型配置尚未保存，关闭将丢弃草稿并清空未保存的密钥。是否继续？')
}
function close() {
  if (canClose()) { settings.hide(); return true }
  return false
}
defineExpose({requestClose:close})
// Route changes also protect drafts; session expiry must always clear private forms.
let openedBeforeNavigation = false
const removeGuard = router.beforeEach(to => {
  openedBeforeNavigation = settings.visible
  if (to.path === '/login') { settings.hide(); return true }
  if (!canClose()) return false
  // Wait until navigation succeeds before discarding the form: another page may veto it.
  return true
})
const removeAfter = router.afterEach((_to, _from, failure) => {
  if (!failure && openedBeforeNavigation) settings.hide()
  openedBeforeNavigation = false
})
function beforeUnload(event: BeforeUnloadEvent) {
  if (busy.value || dirty.value) { event.preventDefault(); event.returnValue = '' }
}
onMounted(() => window.addEventListener('beforeunload', beforeUnload))
onBeforeUnmount(() => {
  removeGuard(); removeAfter()
  window.removeEventListener('beforeunload', beforeUnload)
})
</script>

<template>
  <AppDialog open title="模型设置" wide class="model-settings-dialog" @close="close">
    <p v-if="closingMessage" class="closing-message" role="status">{{ closingMessage }}</p>
    <SettingsView v-if="isMock" ref="mockForm" embedded />
    <LiveModelSettingsView v-else ref="liveForm" embedded @changed="settings.changed" />
  </AppDialog>
</template>

<style scoped>
.model-settings-dialog { width:min(1060px,calc(100vw - 32px)); border-radius:16px; }
.closing-message { background:#fff6de; padding:10px 14px; border-radius:8px; margin-bottom:16px; font-size:13px; }
@media(max-width:600px) { .model-settings-dialog { width:calc(100vw - 16px); max-height:94dvh; border-radius:12px; }.model-settings-dialog :deep(.dialog-body) { padding:16px; } }
</style>
