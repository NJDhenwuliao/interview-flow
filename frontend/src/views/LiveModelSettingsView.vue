<script setup lang="ts">
import { computed, ref, useId } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import TextModelSettings from '@/components/TextModelSettings.vue'
import EmbeddingSettings from '@/components/EmbeddingSettings.vue'
import VisionSettings from '@/components/VisionSettings.vue'
import AppDialog from '@/components/AppDialog.vue'
import SpeechSettings from '@/components/SpeechSettings.vue'
const props = defineProps<{ embedded?: boolean }>()
type Kind = 'chat' | 'answer' | 'vision' | 'embedding'
type Tab = Kind | 'speech'
const emit = defineEmits<{ changed: [kind: Kind] }>()
const chat = ref<InstanceType<typeof TextModelSettings>>()
const answer = ref<InstanceType<typeof TextModelSettings>>()
const vision = ref<InstanceType<typeof VisionSettings>>()
const embedding = ref<InstanceType<typeof EmbeddingSettings>>()
const speech = ref<InstanceType<typeof SpeechSettings>>()
const tab = ref<Tab>('chat'), visited = ref<Tab[]>(['chat']), tabId = useId()
const tabs: { key: Tab; label: string; hint: string }[] = [
  { key: 'chat', label: '聊天模型', hint: '整理面经 · 题库训练' },
  { key: 'answer', label: '参考答案', hint: '统一默认 · 各题复用' },
  { key: 'vision', label: '图片识别', hint: '多模态 · 专用 OCR' },
  { key: 'embedding', label: 'Embedding · 语义检索', hint: '向量空间 · 资料索引' },
  { key: 'speech', label: '实时语音', hint: '识别 · 面试官声音' },
]
const children = computed(() => [chat.value, answer.value, vision.value, embedding.value, speech.value])
const isBusy = computed(() => children.value.some(c => c?.busy))
const hasDraft = computed(() => children.value.some(c => c?.dirty))
const confirmLeave = ref(false)
let leaveDecision: ((allowed: boolean) => void) | null = null
defineExpose({ isBusy, hasDraft })
function select(kind: Tab) { tab.value = kind; if (!visited.value.includes(kind)) visited.value.push(kind) }
function canLeave() {
  if (isBusy.value) return false
  if (!hasDraft.value) return true
  confirmLeave.value = true
  return new Promise<boolean>(resolve => { leaveDecision = resolve })
}
function decideLeave(allowed: boolean) {
  confirmLeave.value = false
  leaveDecision?.(allowed)
  leaveDecision = null
}
if (!props.embedded) onBeforeRouteLeave(to => to.path === '/login' || canLeave())
function tabKey(event: KeyboardEvent) {
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
  event.preventDefault()
  const index = tabs.findIndex(t => t.key === tab.value)
  select(tabs[event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length-1 : (index + (event.key === 'ArrowLeft' ? tabs.length-1 : 1)) % tabs.length]!.key)
  document.getElementById(`${tabId}-${tab.value}`)?.focus()
}
</script>
<template>
  <div :class="['page', 'model-settings', { embedded }]">
    <div v-if="!embedded" class="page-title"><div><div class="eyebrow">MODEL CONNECTIONS</div><h1>模型与密钥</h1></div></div>
    <p class="settings-intro">按用途管理模型连接。密钥加密保存在个人空间；保存配置不会产生模型费用。</p>
    <div class="model-tabs" role="tablist" aria-label="模型类型" @keydown="tabKey">
      <button v-for="item in tabs" :id="`${tabId}-${item.key}`" :key="item.key" role="tab" :aria-label="item.label" :aria-selected="tab === item.key" :aria-controls="`${tabId}-${item.key}-panel`" :tabindex="tab === item.key ? 0 : -1" @click="select(item.key)"><strong>{{ item.label }}</strong><small>{{ item.hint }}</small></button>
    </div>
    <section v-show="tab === 'chat'" :id="`${tabId}-chat-panel`" role="tabpanel" :aria-labelledby="`${tabId}-chat`"><TextModelSettings ref="chat" purpose="chat" @changed="emit('changed', 'chat')" /></section>
    <section v-show="tab === 'answer'" :id="`${tabId}-answer-panel`" role="tabpanel" :aria-labelledby="`${tabId}-answer`"><TextModelSettings v-if="visited.includes('answer')" ref="answer" purpose="answer" @changed="emit('changed', 'answer')" /></section>
    <section v-show="tab === 'vision'" :id="`${tabId}-vision-panel`" role="tabpanel" :aria-labelledby="`${tabId}-vision`"><VisionSettings v-if="visited.includes('vision')" ref="vision" @changed="emit('changed', 'vision')" /></section>
    <section v-show="tab === 'embedding'" :id="`${tabId}-embedding-panel`" role="tabpanel" :aria-labelledby="`${tabId}-embedding`"><EmbeddingSettings v-if="visited.includes('embedding')" ref="embedding" @changed="emit('changed', 'embedding')" /></section>
    <AppDialog :open="confirmLeave" title="放弃未保存的模型配置？" @close="decideLeave(false)">
      <p>离开将丢弃尚未保存的配置和密钥。</p>
      <div class="form-actions"><button class="button secondary" @click="decideLeave(false)">继续编辑</button><button class="button danger" @click="decideLeave(true)">放弃并离开</button></div>
    </AppDialog>
    <section v-show="tab === 'speech'" :id="`${tabId}-speech-panel`" role="tabpanel" :aria-labelledby="`${tabId}-speech`"><SpeechSettings v-if="visited.includes('speech')" ref="speech" /></section>
  </div>
</template>
<style scoped>
.embedded{padding:0}.settings-intro{color:var(--muted);font-size:13px;line-height:1.8}.model-tabs{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:24px 0}.model-tabs button{text-align:left;padding:16px;border:1px solid var(--line);border-radius:12px;background:var(--surface,white);color:var(--muted)}.model-tabs strong,.model-tabs small{display:block}.model-tabs strong{font-size:14px}.model-tabs small{font-size:11px;margin-top:7px;font-weight:400}.model-tabs button[aria-selected=true]{border-color:var(--primary);background:#edf6f0;color:var(--primary);box-shadow:0 3px 12px #2670550a}.model-tabs button:focus-visible{outline:2px solid var(--primary);outline-offset:3px}@media(max-width:750px){.model-tabs{grid-template-columns:repeat(2,minmax(0,1fr))}.model-tabs button{padding:13px}}
</style>
