<script setup lang="ts">
import { ref, watch, onBeforeUnmount } from 'vue'
import { learningApi, type ReviewTask } from '@/services/learningApi'
import { learningChanged, useLearningCommand } from '@/composables/useLearning'
const props = defineProps<{ questionId: string; questionVersionId: string; task?: ReviewTask | null; action?: 'reschedule' | 'resume' | 'rebase' }>()
const emit = defineEmits<{ saved: []; close: [] }>()
const dialog = ref<HTMLDialogElement>(), date = ref(''), mode = ref('now'), auto = ref(true)
const { busy, error, run } = useLearningCommand()
let active = true
onBeforeUnmount(() => { active = false })
watch(dialog, d => { if (d && !d.open) d.showModal() })
function close() { if (!busy.value) emit('close') }
async function save() {
  const body = props.task ? {
    row_version: props.task.row_version, date: mode.value === 'now' ? null : date.value,
    ...(props.action === 'rebase' ? { question_version_id: props.questionVersionId } : {}),
  } : { question_id: props.questionId, question_version_id: props.questionVersionId,
    date: mode.value === 'now' ? null : date.value, auto_continue: auto.value }
  const path = props.task ? `/reviews/${props.task.id}/${props.action || 'reschedule'}` : '/reviews'
  const result = await run([path,body], key => learningApi.write(path,body,key))
  if (result && active) { learningChanged(result.learning_revision); emit('saved') }
}
</script>
<template>
  <dialog ref="dialog" class="schedule-dialog" @cancel.prevent="close">
    <form @submit.prevent="save"><div class="section-title"><h2>{{ task ? '调整复习' : '加入复习' }}</h2><button type="button" class="button secondary" :disabled="busy" @click="close">关闭</button></div>
      <p class="muted">收藏、自评与复习安排分别保存。排期不会调用模型。</p>
      <fieldset :disabled="busy"><label class="field"><span>何时复习</span><select v-model="mode"><option value="now">立即</option><option value="date">指定未来日期 · 当地09:00</option></select></label>
        <label v-if="mode === 'date'" class="field"><span>明天至未来365天内</span><input v-model="date" type="date" required /></label>
        <label v-if="!task"><input v-model="auto" type="checkbox" /> 每次完成后按规则安排下一次，可随时关闭</label>
        <p v-if="action === 'rebase'" class="notice">采用新题目版本会重置连续独立回忆次数，原记录继续保留。</p>
      </fieldset><p v-if="error" class="error-text" role="alert">{{ error }}</p>
      <div class="form-actions"><button class="button primary" :disabled="busy">{{ busy ? '正在保存…' : '保存安排' }}</button></div>
    </form>
  </dialog>
</template>
<style scoped>
.schedule-dialog{border:1px solid var(--line);border-radius:16px;padding:26px;width:min(520px,calc(100% - 32px));max-height:85dvh;overflow:auto;color:var(--text)}
.schedule-dialog::backdrop{background:#15271e70}fieldset{border:0;padding:0;min-width:0}.section-title{gap:12px}.section-title h2{font-size:20px}.muted{line-height:1.8}
</style>
