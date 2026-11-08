<script setup lang="ts">
import { onBeforeUnmount, onMounted } from 'vue'
import { useTextSelection, type StudySelection } from '@/composables/useTextSelection'
import type { StudyAnchor, StudyIntent } from '@/services/studyApi'
import AnswerMarkdown from '@/components/AnswerMarkdown.vue'
const props = defineProps<{ text: string; anchor: StudyAnchor; code?: boolean; markdown?: boolean }>()
const emit = defineEmits<{ ask: [selection: StudySelection] }>()
const { toolbar, capture } = useTextSelection()
const labels: [StudyIntent, string][] = [['explain', '解释'], ['example', '举例'], ['compare', '比较'], ['custom', '问AI']]
function ask(intent: StudyIntent) {
  if (!toolbar.value) return
  emit('ask', { anchor: toolbar.value.anchor, text: toolbar.value.text, intent })
  toolbar.value = null
}
function hide() { toolbar.value = null }
function key(event: KeyboardEvent) { if (event.key === 'Escape') hide() }
onMounted(() => { window.addEventListener('scroll', hide, true); window.addEventListener('resize', hide); window.addEventListener('keydown', key) })
onBeforeUnmount(() => { window.removeEventListener('scroll', hide, true); window.removeEventListener('resize', hide); window.removeEventListener('keydown', key) })
</script>
<template>
  <div v-if="markdown" @pointerup="capture($event, anchor, text)" @keyup="capture($event, anchor, text)"><AnswerMarkdown :source="text" :code="code" /></div>
  <pre v-else class="study-text" :class="{ code }" @pointerup="capture($event, anchor, text)" @keyup="capture($event, anchor, text)">{{ text }}</pre>
  <Teleport to="body">
    <div v-if="toolbar" class="selection-tools" role="toolbar" aria-label="选段学习"
      :style="{ left: toolbar.x+'px', top: toolbar.y+'px' }" @pointerdown.prevent>
      <button v-for="[intent, label] in labels" :key="intent" @click="ask(intent)">{{ label }}</button>
    </div>
  </Teleport>
</template>
<style scoped>
.study-text{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit;line-height:1.85;margin:0;color:#293b37}
.code{font-family:monospace;background:#f5f7f8;padding:16px;border-radius:10px;overflow-x:auto}
.selection-tools{position:fixed;z-index:70;display:flex;gap:3px;padding:5px;background:#fff;border:1px solid #dce7e2;border-radius:11px;box-shadow:0 8px 28px #193b3024}
.selection-tools button{padding:9px 13px;border:0;background:transparent;border-radius:7px;font-size:13px;color:#176e60}
.selection-tools button:hover,.selection-tools button:focus-visible{background:#eaf5ef}
</style>
