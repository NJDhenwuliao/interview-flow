<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { learningApi, masteryLabels, type LearningNote, type LearningState } from '@/services/learningApi'
import { emptyFilters } from '@/services/libraryApi'
import { learningChanged, useLearningCommand, useLearningUpdates, learningDate } from '@/composables/useLearning'
import LearningNoteEditor from './LearningNoteEditor.vue'
import ReviewScheduleDialog from './ReviewScheduleDialog.vue'
import type { AnswerSummary } from '@/services/answerApi'
const props = defineProps<{ questionId: string; questionVersionId?: string; compact?: boolean }>()
const state = ref<LearningState>(), notes = ref<LearningNote[]>([]), loadError = ref(''), editing = ref<LearningNote | null | undefined>()
const schedule = ref(false), notePage = ref(1), notesMore = ref(false)
const answers = ref<AnswerSummary[]>([]), answerId = ref('')
const { busy, error, run } = useLearningCommand()
let active = true, generation = 0
async function load() {
  const g = ++generation
  try {
    const [s,n,a] = await Promise.all([learningApi.state(props.questionId), props.compact ? Promise.resolve(null) : learningApi.notes(emptyFilters(),notePage.value,props.questionId),
      props.compact ? Promise.resolve(null) : learningApi.answers(props.questionId)])
    if (active && g === generation) {
      state.value=s; if (n) { notes.value=n.items; notesMore.value=n.has_more }
      if(a){answers.value=a.items;if(!a.items.some(x=>x.id===answerId.value))answerId.value=a.items.length===1?a.items[0]!.id:''}
      loadError.value=''
    }
  } catch (e) { if (active && g===generation) { state.value=undefined; notes.value=[]; loadError.value=String(e) } }
}
watch(() => props.questionId, () => { state.value=undefined; notes.value=[]; answers.value=[]; answerId.value='';editing.value=undefined; notePage.value=1; void load() }, { immediate: true })
useLearningUpdates(() => { void load() })
onBeforeUnmount(() => { active=false; generation++ })
async function change(values: Record<string,unknown>) {
  if (!state.value) return
  const payload={ row_version:state.value.row_version,question_version_id:state.value.question_version_id,...values }
  const result=await run(['state',props.questionId,payload],key=>learningApi.write(`/questions/${props.questionId}/state`,payload,key,'PUT'))
  if (result) { state.value=result.state; learningChanged(result.learning_revision) }
}
async function remove(note: LearningNote) {
  if (!confirm('删除会清空笔记正文，无法恢复。继续？')) return
  const path=`/notes/${note.id}?row_version=${note.row_version}`
  const result=await run([path],key=>learningApi.write(path,undefined,key,'DELETE'))
  if (result) { learningChanged(result.learning_revision); await load() }
}
</script>
<template><section class="learning-panel" :class="{ compact }">
  <div v-if="state" class="learning-actions">
    <button class="button secondary" :disabled="busy" :aria-pressed="state.is_favorite" @click="change({ is_favorite: !state.is_favorite })">{{ state.is_favorite ? '★ 已收藏' : '☆ 收藏' }}</button>
    <label v-if="!compact" class="self-assessment"><span>我的自评</span><select :value="state.self_assessment" :disabled="busy" @change="change({ self_assessment: ($event.target as HTMLSelectElement).value })"><option v-for="(label,key) in masteryLabels" :key="key" :value="key">{{ label }}</option></select></label>
    <button class="button secondary" :disabled="busy" @click="schedule=true">{{ state.review ? '调整复习' : '加入复习' }}</button>
    <button v-if="!compact" class="button secondary" :disabled="editing !== undefined" @click="editing=null">记笔记</button>
  </div>
  <template v-if="state && !compact"><p class="muted" v-if="state.self_assessment_stale">自评基于旧题目版本，请重新确认。</p><p v-if="state.review" class="muted">下次复习：{{ learningDate(state.review.due_at) }} · {{ state.review.status === 'paused' ? '已暂停' : '待复习' }} <RouterLink to="/learning">学习中心 →</RouterLink></p>
    <label v-if="editing===null && answers.length>1" class="field"><span>可选：关联的采用答案版本</span><select v-model="answerId"><option value="">不关联答案</option><option v-for="a in answers" :key="a.id" :value="a.id">版本 {{a.version_no}} · {{learningDate(a.created_at)}}</option></select></label>
    <LearningNoteEditor v-if="editing !== undefined" :key="editing?.id || 'new'" :question-id="questionId" :question-version-id="state.question_version_id" :answer-version-id="answerId||undefined" :note="editing || undefined" @cancel="editing=undefined" @saved="editing=undefined; load()" />
    <article v-for="note in notes" :key="note.id" class="learning-note"><pre>{{ note.body }}</pre><small v-if="note.stale" class="muted">笔记基于旧版本 / 归并后待确认</small><small v-if="note.answer_version_id" class="muted">关联答案版本</small><div class="learning-actions"><button class="text-button" :disabled="busy || editing !== undefined" @click="editing=note">编辑</button><button class="text-button" :disabled="busy" @click="remove(note)">删除</button></div></article>
    <div v-if="notesMore || notePage>1" class="learning-actions"><button :disabled="notePage===1" class="button secondary" @click="notePage--; load()">上一页笔记</button><button :disabled="!notesMore" class="button secondary" @click="notePage++; load()">下一页笔记</button></div>
  </template>
  <p v-if="error || loadError" class="error-text" role="alert">{{ error || loadError }} <button class="text-button" @click="load">刷新学习状态</button></p>
  <ReviewScheduleDialog v-if="schedule && state" :question-id="questionId" :question-version-id="state.question_version_id" :task="state.review" @close="schedule=false" @saved="schedule=false; load()" />
</section></template>
<style scoped>.learning-panel{margin:22px 0;padding:22px;background:white;border:1px solid var(--line);border-radius:12px}.learning-panel.compact{padding:0;margin:12px 0;border:0;background:transparent}.learning-actions{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.self-assessment{display:flex;align-items:center;gap:8px;font-size:13px}.self-assessment select{max-width:180px}.learning-note{border-top:1px solid var(--line);padding:15px 0;margin-top:12px}.learning-note pre{white-space:pre-wrap;font:inherit;font-size:14px;line-height:1.8;overflow-wrap:anywhere}.learning-note small{display:block}.text-button{border:0;background:transparent;color:#347d56;cursor:pointer;padding:5px}.muted{font-size:13px;line-height:1.8}</style>
