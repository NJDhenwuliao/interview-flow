<script setup lang="ts">
import AnswerMarkdown from '@/components/AnswerMarkdown.vue'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { answerApi, answerJobLabels, type ReferenceSummary, type AnswerJob, type AnswerSummary,
  type Answer, type Evidence, type AnswerResult } from '@/services/answerApi'
import { extractionApi, type ModelConfig } from '@/services/extractionApi'
import { ApiError } from '@/services/liveApi'
import { libraryApi } from '@/services/libraryApi'
import RetrievalPreviewPanel from './RetrievalPreviewPanel.vue'
import type { RetrievalPreview } from '@/services/retrievalApi'
import { useModelConfigUpdates, useModelSettings } from '@/composables/useModelSettings'
import StudySelectableText from './study/StudySelectableText.vue'
import type { StudySelection } from '@/composables/useTextSelection'
const openModelSettings = useModelSettings()
const props = defineProps<{ questionId: string; questionVersion?: number; questionVersionId?: string; assistantOpen?: boolean }>()
const emit = defineEmits<{ ask: [selection: StudySelection] }>()
const summaries = ref<AnswerSummary[]>([]), answerPage = ref(1), answerMore = ref(false)
const answer = ref<Answer | null>(null), selectedEvidence = ref<Evidence | null>(null)
const expanded = ref(false), configuring = ref(false), editing = ref(false)
const configPanel = ref<HTMLElement>(), configLoading = ref(false), configReady = ref(false)
const references = ref<ReferenceSummary[]>([]), refPage = ref(1), refMore = ref(false), refSearch = ref('')
let appliedRefSearch = ''
const selected = ref<string[]>([]), models = ref<ModelConfig[]>([]), modelId = ref('')
const useReferences = ref(false)
const preview = ref<RetrievalPreview | null>(null), consent = ref(false), job = ref<AnswerJob | null>(null)
const technology = ref(''), techVersion = ref('')
const busy = ref(false), error = ref(''), notice = ref(''), reason = ref('')
const revision = ref<AnswerResult>({ coverage: 'complete', limitations: '', sections: [] })
let revisionBase: Answer | null = null
let refreshPending = false
let configurePending = false
const activity = computed(() => job.value?.status === 'queued' || job.value?.status === 'running')
let alive = true
let pollTimer: ReturnType<typeof setTimeout> | null = null
let retry: { signature: string; key: string } | null = null
let detailSequence = 0
let modelSequence = 0
async function refreshModels() {
  const sequence = ++modelSequence
  let configs = await extractionApi.answerModels()
  if (!configs.some(c => c.enabled)) configs = await extractionApi.models()
  if (!alive || sequence !== modelSequence) return
  const previous = models.value.find(m => m.id === modelId.value)
  models.value = configs.filter(c => c.enabled)
  const current = models.value.find(c => c.id === modelId.value)
  modelId.value = models.value.find(c => c.is_default)?.id ?? models.value[0]?.id ?? ''
  if (!current || current.row_version !== previous?.row_version) { consent.value = false; retry = null }
}
useModelConfigUpdates('answer', () => {
  if (configuring.value) void refreshModels().catch(e => { if (alive) error.value = e instanceof Error ? e.message : '模型配置刷新失败' })
})
watch(selected, () => { preview.value = null; consent.value = false }, { deep: true })
watch([technology, techVersion], () => { preview.value = null; consent.value = false })
watch(modelId, () => { consent.value = false })
watch(() => props.questionVersion, () => {
  preview.value = null; consent.value = false
  refreshPending = true
  if (!busy.value) void run(async () => {})
})
function canLeave() { return !busy.value && (!editing.value || confirm('离开将丢弃答案修订草稿，是否继续？')) }
onBeforeRouteLeave(to => to.path === '/login' || canLeave())
onBeforeRouteUpdate(canLeave)
function beforeUnload(e: BeforeUnloadEvent) { if (editing.value || busy.value) { e.preventDefault(); e.returnValue = '' } }
onMounted(() => { window.addEventListener('beforeunload', beforeUnload); void run(load) })
onBeforeUnmount(() => {
  alive = false; detailSequence++
  if (pollTimer) clearTimeout(pollTimer)
  window.removeEventListener('beforeunload', beforeUnload)
})
function keyFor(value: unknown) {
  const signature = JSON.stringify(value)
  if (!retry || retry.signature !== signature) retry = { signature, key: crypto.randomUUID() }
  return retry.key
}
async function run(fn: () => Promise<void>) {
  if (busy.value) return
  busy.value = true; error.value = ''; notice.value = ''
  try { await fn() } catch (e) { if (alive) error.value = e instanceof Error ? e.message : '操作失败' }
  finally {
    // Parent question changes must not get dropped while another request owns
    // the UI lock. Refresh metadata, but keep the revision's original CAS base.
    while (alive && refreshPending) {
      refreshPending = false
      preview.value = null; consent.value = false
      try { await loadAnswers() } catch (e) { if (alive) error.value = e instanceof Error ? e.message : '刷新失败' }
    }
    if (alive) {
      busy.value = false
      if (configurePending && configuring.value) { configurePending = false; configure() }
    }
  }
}
async function loadAnswers() {
  let page
  try {
    page = await answerApi.answers(props.questionId)
  } catch (e) {
    if (alive && e instanceof ApiError && [404, 410].includes(e.status)) {
      clearAnswer(); summaries.value = []; preview.value = null; consent.value = false
    }
    throw e
  }
  if (!alive) return
  summaries.value = page.items; answerPage.value = 1; answerMore.value = page.has_more
  // The selected version may be on a later page, so revalidate it directly.
  if (answer.value) await selectAnswer(answer.value.id)
}
async function load() {
  const [jobs] = await Promise.all([answerApi.jobs(props.questionId), loadAnswers()])
  if (!alive) return
  job.value = jobs.items.find(j => ['queued', 'running'].includes(j.status)) ?? jobs.items[0] ?? null
  if (activity.value) schedule()
}
function schedule() {
  if (pollTimer) clearTimeout(pollTimer)
  if (alive && activity.value) pollTimer = setTimeout(() => { void poll() }, document.hidden ? 12000 : 2500)
}
async function poll() {
  if (!alive || !job.value) return
  try {
    const result = await answerApi.job(job.value.id)
    if (!alive) return
    job.value = result
    if (!activity.value) { await loadAnswers(); notice.value = answerJobLabels[result.status] }
  } catch (e) { if (alive) error.value = e instanceof Error ? e.message : '状态查询失败；不会重新创建任务' }
  finally { schedule() }
}
async function selectAnswer(id: string) {
  const sequence = ++detailSequence
  try {
    const result = await answerApi.answer(id)
    if (alive && sequence === detailSequence) { answer.value = result; selectedEvidence.value = null }
  } catch (e) {
    if (alive && sequence === detailSequence && e instanceof ApiError && [404, 410].includes(e.status)) {
      clearAnswer()
    }
    throw e
  }
}
function clearAnswer() {
  detailSequence++
  answer.value = null; selectedEvidence.value = null; editing.value = false; revisionBase = null
  revision.value = { coverage: 'complete', limitations: '', sections: [] }; reason.value = ''
}
function expand() {
  expanded.value = !expanded.value
  if (expanded.value && !answer.value) {
    const first = summaries.value.find(a => a.is_current) ?? summaries.value[0]
    if (first) void run(() => selectAnswer(first.id))
  }
}
function configure() {
  if (!configuring.value) { configReady.value = false; preview.value = null; consent.value = false; retry = null }
  configuring.value = true
  void nextTick(() => configPanel.value?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' }))
  // General generation needs only the current question; references load on demand.
  if (!useReferences.value) return
  if (configReady.value || configLoading.value) return
  if (busy.value) { configurePending = true; notice.value = '正在读取答案状态，生成配置稍后自动展开。'; return }
  configLoading.value = true
  void run(async () => {
    try {
      const [refs] = await Promise.all([answerApi.references(), refreshModels()])
      if (!alive) return
      references.value = refs.items; refPage.value = 1; refMore.value = refs.has_more
      refSearch.value = ''; appliedRefSearch = ''
      configReady.value = true; preview.value = null; consent.value = false; retry = null
    } finally { configLoading.value = false }
  })
}
watch(useReferences, value => { preview.value = null; retry = null; if (value) configure() })
function searchReferences(more = false) {
  void run(async () => {
    if (!more) appliedRefSearch = refSearch.value
    const page = await answerApi.references(more ? refPage.value+1 : 1, appliedRefSearch)
    if (alive) { references.value = more ? [...references.value, ...page.items] : page.items
      refPage.value = page.page; refMore.value = page.has_more }
  })
}
function generate() {
  if (!useReferences.value) {
    void run(async () => {
      const version = props.questionVersionId || (await libraryApi.detail(props.questionId, false)).question_version_id
      const result = await answerApi.generateGeneral(props.questionId, version, keyFor(['general', props.questionId, version]))
      if (!alive) return
      retry = null; configuring.value = false
      job.value = { id:result.id,status:'queued',row_version:1,error_code:null,usage:{},model:'' }
      schedule(); notice.value = '正在生成参考答案…'
    })
    return
  }
  if (!preview.value?.can_generate || !modelId.value) return
  const model = models.value.find(m => m.id === modelId.value)
  if (!model) return
  const body = { preview_id: preview.value.id, preview_hash: preview.value.preview_hash, model_config_id: modelId.value,
    model_config_version: model.row_version, consent: true as const }
  void run(async () => {
    const result = await answerApi.generate(props.questionId, body, keyFor(['generate', body]))
    if (!alive) return
    retry = null; configuring.value = false; consent.value = false
    // Keep the durable identity even if the first status request fails.
    // Polling reconciles it without exposing a new generation action.
    job.value = { id: result.id, status: 'queued', row_version: 1, error_code: null, usage: {}, model: '' }
    schedule(); notice.value = '任务已保存。离开页面后仍可回来查看。'
  })
}
function cancel() {
  if (!job.value || !confirm('取消不会撤回已发送给模型的内容，也不能保证撤销计费。继续？')) return
  void run(async () => { await answerApi.cancel(job.value!); if (alive) { job.value = await answerApi.job(job.value!.id); schedule() } })
}
function startEdit() {
  if (!answer.value) return
  revisionBase = answer.value
  revision.value = { coverage: answer.value.coverage, limitations: answer.value.limitations,
    sections: answer.value.sections.map(s => ({ kind: s.kind, title: s.title, body: s.body, evidence: s.citations.map(c => c.label) })) }
  reason.value = ''; editing.value = true; retry = null
}
function saveRevision() {
  if (!answer.value || !revisionBase) return
  const original = revisionBase
  void run(async () => {
    const saved = await answerApi.revise(original, revision.value, reason.value, keyFor(['revision', original.id, original.row_version, revision.value, reason.value]))
    if (!alive) return
    retry = null; editing.value = false; answer.value = saved; await loadAnswers(); notice.value = '新版本已保存，引用仍需核对。'
  })
}
function reloadRevisionBase() {
  if (!answer.value) return
  void run(async () => {
    await selectAnswer(answer.value!.id)
    if (alive) revisionBase = answer.value
  })
}
function action(kind: 'adopt' | 'withdraw') {
  if (!answer.value || (kind === 'withdraw' && !confirm('撤回此答案版本？历史审计记录仍保留。'))) return
  const id = answer.value.id
  void run(async () => {
    const original = answer.value!
    const result = await answerApi.action(original, kind)
    if (!alive) return
    selectedEvidence.value = null
    if (kind === 'withdraw') answer.value = null
    else answer.value = result?.answer || { ...original, is_current: true, review_state: 'approved' }
    summaries.value = summaries.value.map(item => ({ ...item, is_current: kind === 'adopt' ? item.id === id : item.is_current && item.id !== id }))
    notice.value = kind === 'adopt' ? '已设为当前学习答案；这不表示其论断已全部验证。' : '该版本已撤回。'
    if (kind === 'withdraw') await loadAnswers()
  })
}
function moreAnswers() {
  void run(async () => { const page = await answerApi.answers(props.questionId, answerPage.value+1)
    if (alive) { summaries.value.push(...page.items); answerPage.value++; answerMore.value = page.has_more } })
}
function cite(label: string) { selectedEvidence.value = answer.value?.evidence.find(e => e.label === label) ?? null }
</script>

<template>
  <section class="answer-panel" aria-label="参考答案">
    <header class="answer-heading"><div><span class="eyebrow">REFERENCE ANSWER</span><h2>参考答案</h2>
      <p class="muted">先独立思考，再查看依据。AI 草稿不是公司官方答案。</p></div>
      <div class="actions"><button class="button secondary" :disabled="busy || !summaries.length" @click="expand">{{ expanded ? '折叠答案' : '展开答案' }}</button>
        <button class="button primary" :disabled="activity || editing" @click="configure">{{ configLoading ? '加载生成配置…' : summaries.length ? '重新生成' : '生成答案' }}</button></div></header>
    <p v-if="error" class="error-text" role="alert">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="!summaries.length && !activity" class="muted">还没有参考答案，可直接生成；也可以选择参考资料，让回答附带依据。</p>
    <div v-if="job" class="job-status" role="status">
      <strong>{{ answerJobLabels[job.status] }}</strong><span v-if="job.error_code"> · {{ job.error_code }}</span>
      <span v-if="job.usage.total_tokens != null"> · {{ job.usage.total_tokens }} tokens</span>
      <p v-if="job.error_code === 'MODEL_OUTCOME_UNKNOWN'">结果未知，可能已计费；不会自动重试。</p>
      <p v-if="job.error_code === 'MODEL_OUTPUT_TRUNCATED'">模型达到输出上限，答案尚未生成完整，未保存为学习答案。可重新生成；若持续发生，可在模型设置中换用更适合结构化回答的模型。不会自动重试。</p>
      <p v-if="job.error_code === 'MODEL_OUTPUT_TRUNCATED' && job.usage.output_token_limit">本次输出上限 {{ job.usage.output_token_limit }} tokens<span v-if="job.usage.reasoning_tokens != null">，其中推理消耗 {{ job.usage.reasoning_tokens }} tokens</span>。</p>
      <p v-if="job.status === 'insufficient_evidence'">证据不足以形成答案，请补充或更换参考资料。</p>
      <button v-if="activity" class="button secondary" :disabled="busy" @click="cancel">取消任务</button>
      <button class="button secondary" :disabled="busy" @click="run(load)">刷新状态</button>
    </div>
    <section v-if="configuring" ref="configPanel" class="generation-config" aria-label="生成参考答案">
      <h3>生成参考答案</h3>
      <p v-if="!useReferences" class="muted">根据当前题目生成通用参考答案，未经资料核验。</p>
      <button class="button secondary" @click="openModelSettings">模型设置</button>
      <label class="reference-option"><input v-model="useReferences" type="checkbox" />使用参考资料（可选）</label>
      <template v-if="useReferences">
      <p v-if="configLoading" role="status">正在读取模型与参考资料…</p>
      <button v-if="!configLoading && !configReady" class="button secondary" :disabled="busy" @click="configure">重新加载配置</button>
      <p v-if="configReady && !references.length" role="status">还没有参考资料。请先到“管理参考资料”添加技术文档，再回来生成有依据的答案。</p>
      <p v-if="configReady && !modelId" class="muted">请先配置可用模型。<button class="button secondary" @click="openModelSettings">模型设置</button></p>
      <form class="actions" @submit.prevent="searchReferences()"><input v-model="refSearch" placeholder="搜索参考资料" maxlength="120" /><button class="button secondary" :disabled="busy">搜索</button></form>
      <p class="muted">已选 {{ selected.length }}/10。<RouterLink to="/references">管理参考资料</RouterLink>。发送题目、来源中的公司/岗位等必要背景，以及预览中的资料片段。</p>
      <label v-for="ref in references" :key="ref.id" class="reference-option"><input v-model="selected" type="checkbox" :value="ref.id" :disabled="busy || (!selected.includes(ref.id) && selected.length >= 10)" />
        <span>{{ ref.title }} <small>v{{ ref.version_no }} · {{ ref.metadata.technology }} {{ ref.metadata.tech_version }}</small></span></label>
      <button v-if="refMore" class="button secondary" :disabled="busy" @click="searchReferences(true)">更多资料</button>
      <RetrievalPreviewPanel :question-id="questionId" :question-version="questionVersion" :reference-ids="selected"
        :technology="technology" :tech-version="techVersion" :disabled="busy"
        @ready="value => { preview = value; consent = false }" />
      <div v-if="preview" class="preview">
        <p>找到 {{ preview.evidence.length }} 个片段，共 {{ preview.character_count }} 字符；字符数不是精确 token 估算。</p>
        <p v-if="!preview.can_generate" class="error-text">未找到相关证据。请补充资料，本次不会调用模型。</p>
        <details v-for="e in preview.evidence" :key="e.label"><summary>{{ e.label }} · {{ e.title }} · v{{ e.version_no }}</summary><pre>{{ e.body }}</pre></details>
      </div>
      </template>
      <p class="muted">点击生成会发送题目及至多3份来源中的公司、岗位、招聘类型与岗位经验要求，使用已配置模型，可能产生费用。每题输出预算最多16384 tokens（含模型可能计入的推理消耗），实际以供应商账单为准。</p>
      <div class="actions"><button class="button primary" :disabled="busy || (useReferences && (!preview?.can_generate || !modelId))" @click="generate">确认生成</button>
        <button class="button secondary" :disabled="busy" @click="configuring = false">关闭配置</button></div>
    </section>
    <section v-if="expanded">
      <div class="actions version-tabs">
        <button v-for="item in summaries" :key="item.id" class="button secondary" :disabled="busy || editing" @click="run(() => selectAnswer(item.id))">
          v{{ item.version_no }}{{ item.is_current ? ' · 当前' : '' }}{{ item.stale || item.references_updated ? ' · 需更新' : '' }}</button>
        <button v-if="answerMore" class="button secondary" :disabled="busy" @click="moreAnswers">更多版本</button>
      </div>
      <template v-if="answer">
        <p v-if="answer.answer_mode==='general'" class="muted">通用参考 · 未经资料核验</p>
        <p class="muted">版本 {{ answer.version_no }} · {{ answer.review_state === 'approved' ? '个人已采用' : 'AI / 人工修订草稿' }} · {{ answer.coverage === 'partial' ? '部分覆盖' : '模型声称完整覆盖（未独立核验）' }}</p>
        <p v-if="answer.stale || answer.references_updated" class="error-text">题目或参考资料已有更新，此答案仅供历史对照，请重新生成。</p>
        <form v-if="editing" class="revision-form" @submit.prevent="saveRevision">
          <fieldset :disabled="busy">
          <label>修订原因<input v-model="reason" required maxlength="500" /></label>
          <label>覆盖情况<select v-model="revision.coverage"><option value="complete">完整</option><option value="partial">部分</option></select></label>
          <label>限制说明<textarea v-model="revision.limitations" maxlength="2000" /></label>
          <div v-for="(section, i) in revision.sections" :key="i"><label>段落标题<input v-model="section.title" required maxlength="120" /></label>
            <label>段落正文<textarea v-model="section.body" required maxlength="6000" rows="6" /></label>
            <div class="actions"><label v-for="e in answer.evidence" :key="e.label" class="reference-option"><input v-model="section.evidence" type="checkbox" :value="e.label" />{{ e.label }}</label></div>
          </div>
          <p class="muted">修改保存为新版本，引用核验状态重新标为待核对。</p>
          <div class="actions"><button class="button primary" :disabled="busy">保存修订</button>
            <button type="button" class="button secondary" :disabled="busy" @click="editing = false">取消</button>
            <button type="button" class="button secondary" :disabled="busy" @click="reloadRevisionBase">保留草稿并读取最新状态</button></div>
          </fieldset>
        </form>
        <div v-else class="answer-reading" :class="{ 'with-evidence': selectedEvidence && !assistantOpen }">
          <div><section v-for="section in [...answer.sections].sort((a,b) => Number(b.kind === 'summary')-Number(a.kind === 'summary'))" :key="section.id" class="answer-section" :class="{ 'interview-script': section.kind === 'summary' }"><h3>{{ section.kind === 'summary' ? '面试话术' : section.title }}</h3>
              <StudySelectableText v-if="questionVersionId && !answer.stale" :text="section.body" :code="section.kind === 'code'" markdown
                :anchor="{ question_id: questionId, question_version_id: questionVersionId, anchor_kind: 'answer_section', answer_version_id: answer.id, answer_section_id: section.id }"
                @ask="emit('ask', $event)" />
              <AnswerMarkdown v-else :source="section.body" :code="section.kind === 'code'" />
              <button v-if="questionVersionId && !answer.stale" class="section-ask"
                @click="emit('ask', { anchor: { question_id: questionId, question_version_id: questionVersionId, anchor_kind: 'answer_section_whole', answer_version_id: answer.id, answer_section_id: section.id }, text: section.body, intent: 'custom' })">问AI · 这段解释</button>
              <button v-for="citation in section.citations" :key="citation.label" class="citation" @click="cite(citation.label)">[{{ citation.label }}] 查看依据 · 待核对</button>
            </section>
            <p v-if="answer.limitations" class="limitations">{{ answer.limitations }}</p>
            <div class="actions"><span v-if="answer.is_current && answer.review_state === 'approved'" class="adopted-answer" role="status">✓ 已设为当前学习答案</span><button class="button primary" :disabled="busy || answer.stale || answer.references_updated || (answer.is_current && answer.review_state === 'approved')" @click="action('adopt')">{{ busy ? '正在保存…' : answer.is_current && answer.review_state === 'approved' ? '当前学习答案' : '设为当前学习答案' }}</button>
              <button class="button secondary" :disabled="busy" @click="startEdit">修订答案</button>
              <button class="button secondary" :disabled="busy" @click="action('withdraw')">撤回版本</button></div>
          </div>
          <aside v-if="selectedEvidence" class="evidence-panel" aria-label="引用原文"><button class="button secondary" @click="selectedEvidence = null">关闭引用</button>
            <h3>{{ selectedEvidence.title }}</h3><p>v{{ selectedEvidence.version_no }} · 字符 {{ selectedEvidence.source_char_start }}–{{ selectedEvidence.source_char_end }}</p>
            <p>{{ selectedEvidence.metadata.technology }} {{ selectedEvidence.metadata.tech_version }}</p>
            <pre>{{ selectedEvidence.body }}</pre><p class="muted">{{ selectedEvidence.metadata.source_note }}</p>
            <p v-if="selectedEvidence.metadata.source_url" class="muted">出处：{{ selectedEvidence.metadata.source_url }}</p>
            <RouterLink :to="'/references?reference='+selectedEvidence.document_id">打开参考资料</RouterLink>
            <p class="muted">引用存在不等于它支持全部论断，请结合原文核对。</p>
          </aside>
        </div>
      </template>
    </section>
  </section>
</template>

<style scoped>
.answer-section.interview-script{padding:20px 24px;border:1px solid #d0e7d9;border-radius:12px;background:#f3faf5;margin:18px 0 28px}.interview-script h3{color:#147455;font-size:17px}
.answer-model-summary{display:flex;justify-content:space-between;align-items:center;gap:16px;padding:16px 18px;background:#edf6f0;border:1px solid #d6e9df;border-radius:10px}.answer-model-summary strong,.answer-model-summary span,.answer-model-summary small{display:block}.answer-model-summary small,.answer-model-summary span{color:var(--muted);font-size:12px;line-height:1.8}.answer-model-summary strong{margin:4px 0;overflow-wrap:anywhere}.answer-model-summary button{flex-shrink:0}
.answer-panel { margin-top:24px; padding:24px; border:1px solid #dfe5ee; border-radius:16px; background:#fff; }
.answer-heading,.actions { display:flex; flex-wrap:wrap; gap:12px; align-items:center; }.answer-heading { justify-content:space-between; }
.job-status { padding:14px; border-radius:10px; background:#f4f6fc; margin:16px 0; }
.generation-config { border:1px solid #dce2f3; background:#fafbff; padding:20px; border-radius:12px; margin:18px 0; display:grid; gap:14px; }
label { display:grid; gap:8px; }.reference-option { display:flex; align-items:center; gap:10px; padding:6px 0; }.reference-option small { color:#64748b; }.reference-option input { width:auto; }
input,select,textarea { padding:10px; width:100%; border:1px solid #d8deea; border-radius:8px; background:#fff; color:inherit; }
.actions input:not([type=checkbox]) { width:auto; flex:1; }.version-tabs { margin:20px 0; }
.answer-reading.with-evidence { display:grid; grid-template-columns:minmax(0,1fr) minmax(250px,0.7fr); gap:24px; }
pre { white-space:pre-wrap; overflow-wrap:anywhere; line-height:1.8; font-family:inherit; }
.code { font-family:monospace; background:#f5f7fb; padding:14px; border-radius:8px; }
.answer-section { padding-bottom:18px; border-bottom:1px solid #edf0f5; margin-bottom:18px; }
.section-ask{background:transparent;border:0;color:var(--primary);font-size:12px;padding:8px 0;margin-right:12px}
.citation { border:0; color:#4459c9; background:#eef1ff; padding:5px 8px; border-radius:6px; margin:4px; cursor:pointer; }
.evidence-panel { background:#f6f8fc; border:1px solid #dfe5ee; padding:18px; border-radius:12px; align-self:start; overflow-wrap:anywhere; }
.revision-form { display:grid; gap:18px; }.limitations { padding:14px; background:#fff7e6; border-radius:8px; }
fieldset { border:0; padding:0; margin:0; min-width:0; display:grid; gap:16px; }
summary { cursor:pointer; }@media(max-width:850px) { .answer-reading.with-evidence { grid-template-columns:1fr; }.answer-panel { padding:16px; } }
</style>
