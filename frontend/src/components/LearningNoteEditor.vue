<script setup lang="ts">
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { learningApi, type LearningNote } from '@/services/learningApi'
import { learningChanged, useLearningCommand } from '@/composables/useLearning'
import { studyApi } from '@/services/studyApi'
const props = defineProps<{ questionId: string; questionVersionId: string; note?: LearningNote; answerVersionId?: string }>()
const emit = defineEmits<{ saved: []; cancel: [] }>()
const body = ref(props.note?.body || ''), convert = ref(false), anchor = ref(false)
const original = props.note?.body || ''
const version = ref(props.note?.row_version), serverBody = ref<string>()
let active = true
const dirty = computed(() => body.value !== original || convert.value)
const { busy, error, run } = useLearningCommand()
function cancel() { if (!dirty.value || confirm('丢弃未保存的笔记？')) emit('cancel') }
async function save() {
  const payload = props.note ? { row_version: version.value, body: body.value, convert_to_question: convert.value }
    : { question_id: props.questionId, question_version_id: props.questionVersionId,
        body: body.value, answer_version_id: anchor.value ? props.answerVersionId : null }
  const path = '/notes'+(props.note ? '/'+props.note.id : '')
  if (props.note?.source_mode === 'linked' && convert.value) {
    const result = await run(['independent',props.note.id,version.value,body.value], key =>
      studyApi.independent(props.note!.id,version.value!,body.value,key))
    if (result) { body.value=original;learningChanged();emit('saved') }
  } else {
    const result = await run([path,payload], key => learningApi.write(path,payload,key,props.note ? 'PATCH' : 'POST'))
    if (result) { body.value = original; learningChanged(result.learning_revision); emit('saved') }
  }
}
async function reload() {
  if (!props.note || busy.value) return
  try {
    const latest = await learningApi.note(props.note.id)
    if (active) { version.value = latest.row_version; serverBody.value = latest.body }
  } catch (e) { if(active)error.value=String(e) }
}
function leave(e: BeforeUnloadEvent) { if (dirty.value) { e.preventDefault();e.returnValue='' } }
onMounted(() => window.addEventListener('beforeunload',leave))
onBeforeUnmount(() => { active=false;window.removeEventListener('beforeunload',leave) })
onBeforeRouteLeave(to => to.path === '/login' || !dirty.value || confirm('离开将丢弃未保存的笔记，是否继续？'))
onBeforeRouteUpdate(to => to.path === '/login' || !dirty.value || confirm('切换题目将丢弃未保存的笔记，是否继续？'))
</script>
<template><form class="note-editor" @submit.prevent="save"><label class="field"><span>{{ note ? '编辑笔记' : '记录自己的理解' }}</span><textarea v-model="body" rows="5" maxlength="8000" required :disabled="busy" placeholder="解释原理、整理易错点，或写下自己的工程例子…" /></label>
  <label v-if="!note && answerVersionId"><input v-model="anchor" type="checkbox" /> 关联当前采用的参考答案版本</label>
  <label v-if="note?.answer_version_id"><input v-model="convert" type="checkbox" /> 转为一般题目笔记，解除答案关联</label>
  <label v-if="note?.source_mode === 'linked'"><input v-model="convert" type="checkbox" /> 转为独立笔记，解除助手来源关联</label>
  <p v-if="note?.source_mode === 'linked'" class="muted">AI助手来源 · 引用仍需核对。保留关联时，删除讨论或撤回依据会使笔记失效。</p>
  <p class="muted">仅自己可见 · {{ body.length }}/8000 · 不会外发给模型</p>
  <p v-if="error" class="error-text" role="alert">{{ error }}；草稿已保留，请对照最新笔记再决定如何修改。</p>
  <button v-if="error && note" type="button" class="button secondary" :disabled="busy" @click="reload">保留草稿并读取服务器版本</button>
  <details v-if="serverBody !== undefined" open><summary>服务器最新笔记 · 请对照并手动合并到上方草稿</summary><pre>{{serverBody}}</pre></details>
  <div class="form-actions"><button type="button" class="button secondary" :disabled="busy" @click="cancel">取消</button><button class="button primary" :disabled="busy || !body.trim()">保存笔记</button></div>
</form></template>
<style scoped>.note-editor{background:#f6f8f5;padding:18px;border-radius:12px}.form-actions{flex-wrap:wrap}.muted{font-size:12px}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit;line-height:1.8}details{margin:16px 0}</style>
