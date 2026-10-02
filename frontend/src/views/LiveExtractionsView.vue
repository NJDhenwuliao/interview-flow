<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, RouterLink, useRoute, useRouter } from 'vue-router'
import ExtractionEditor from '@/components/ExtractionEditor.vue'
import { ApiError, liveApi, type SourceDetail } from '@/services/liveApi'
import { extractionApi, jobLabels, type ExtractionResult, type Job, type JobDetail, type ModelConfig } from '@/services/extractionApi'
import { useModelConfigUpdates, useModelSettings } from '@/composables/useModelSettings'
const openModelSettings = useModelSettings()
const route = useRoute()
const router = useRouter()
const models = ref<ModelConfig[]>([])
const source = ref<SourceDetail | null>(null)
const selectedModel = ref('')
const consent = ref(false)
const jobs = ref<Job[]>([])
const page = ref(1)
const hasMore = ref(false)
const detail = ref<JobDetail | null>(null)
const draft = ref<ExtractionResult | null>(null)
const snapshot = ref('')
const dirty = computed(() => !!draft.value && JSON.stringify(draft.value) !== snapshot.value)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const conflict = ref(false)
const canReview = computed(() => detail.value?.status === 'awaiting_review' && !detail.value.stale && !conflict.value)
let active = true
let generation = 0
let timer: ReturnType<typeof setTimeout> | undefined
let attempt: { fingerprint: string; key: string } | null = null
let modelSequence = 0
async function refreshModels() {
  const sequence = ++modelSequence
  const configs = await extractionApi.models()
  if (!active || sequence !== modelSequence) return
  const previous = models.value.find(m => m.id === selectedModel.value)
  models.value = configs.filter(m => m.enabled)
  const current = models.value.find(m => m.id === selectedModel.value)
  if (!current) selectedModel.value = models.value.find(m => m.is_default)?.id || models.value[0]?.id || ''
  if (!current || previous?.row_version !== current.row_version) { consent.value = false; attempt = null }
}
useModelConfigUpdates('chat', () => {
  void refreshModels().catch(e => { if (active) error.value = message(e) })
})
const sourceId = () => typeof route.query.source === 'string' ? route.query.source : ''
const jobId = () => typeof route.query.job === 'string' ? route.query.job : ''
const message = (e: unknown) => e instanceof Error ? e.message : '操作失败，请重试'
function leave() { return !dirty.value || confirm('审核草稿尚未保存，确定离开并丢弃修改？') }
onBeforeRouteLeave(() => leave())
onBeforeRouteUpdate((to, from) => to.query.job === from.query.job && to.query.source === from.query.source ? true : leave())
function unload(e: BeforeUnloadEvent) { if (dirty.value) { e.preventDefault(); e.returnValue = '' } }
async function list() {
  const g = generation
  const result = await extractionApi.jobs(page.value, sourceId())
  if (active && g === generation) { jobs.value = result.items; hasMore.value = result.has_more }
}
async function loadDetail(preserve = false) {
  const g = generation
  const id = jobId()
  if (!id) return
  const value = await extractionApi.job(id)
  if (!active || g !== generation) return
  detail.value = value
  if (!preserve) {
    draft.value = JSON.parse(JSON.stringify(value.approved_result || value.draft_result))
    snapshot.value = JSON.stringify(draft.value)
  }
}
async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true; error.value = ''; notice.value = ''
  try { await action() } catch (e) {
    if (active) { error.value = message(e); conflict.value = e instanceof ApiError && ['VERSION_CONFLICT', 'SOURCE_STALE'].includes(e.code) }
  } finally { busy.value = false }
}
async function load() {
  const g = ++generation
  clearTimeout(timer)
  detail.value = null; draft.value = null; source.value = null
  consent.value = false; conflict.value = false; snapshot.value = ''; error.value = ''
  busy.value = true
  try {
    const [, original] = await Promise.all([refreshModels(), sourceId() ? liveApi.source(sourceId()) : Promise.resolve(null)])
    if (!active || g !== generation) return
    source.value = original
    await Promise.all([list(), loadDetail()])
  } catch (e) { if (active && g === generation) error.value = message(e) }
  finally { if (active && g === generation) { busy.value = false; schedule() } }
}
function schedule() {
  clearTimeout(timer)
  timer = setTimeout(async () => {
    if (!active) return
    if (!busy.value && !dirty.value && (jobs.value.some(j => ['queued', 'running'].includes(j.status)) || ['queued', 'running'].includes(detail.value?.status || ''))) {
      try { await list(); if (detail.value && ['queued', 'running'].includes(detail.value.status)) await loadDetail() }
      catch (e) { if (active) error.value = message(e) }
    }
    if (active) schedule()
  }, 4000)
}
function create() {
  if (!source.value || !consent.value || !selectedModel.value) return
  void run(async () => {
    const original = source.value!
    const body = { model_config_id: selectedModel.value, source_row_version: original.row_version, consent: true as const }
    const fingerprint = JSON.stringify([original.id, body])
    if (!attempt || attempt.fingerprint !== fingerprint) attempt = { fingerprint, key: crypto.randomUUID() }
    const result = await extractionApi.create(original.id, body, attempt.key)
    attempt = null; consent.value = false
    await router.replace({ query: { source: original.id, job: result.id } })
  })
}
function review(action: 'draft' | 'approve' | 'reject') {
  if (!detail.value || !draft.value) return
  if (action === 'approve' && !confirm('已核对问题、分类及原文证据？确认后将原子写入个人题库。')) return
  if (action === 'reject' && !confirm('拒绝本次抽取结果？不会删除原文，也不会将题目入库。')) return
  void run(async () => {
    await extractionApi.review(detail.value!.id, detail.value!.row_version, action, draft.value!)
    snapshot.value = JSON.stringify(draft.value)
    await loadDetail(); await list()
    notice.value = action === 'draft' ? '审核草稿已保存。' : action === 'approve' ? '已确认入库，可到题库查看问题和来源。' : '已拒绝此次结果。'
  })
}
function cancel() {
  if (!detail.value || !confirm('取消此任务？已发给模型的请求可能仍会计费，返回结果将被丢弃。')) return
  void run(async () => { await extractionApi.cancel(detail.value!); snapshot.value = JSON.stringify(draft.value); await loadDetail(); await list() })
}
function withdraw() {
  if (!detail.value) return
  const reason = prompt('撤回后，这次抽取提供的来源将退出题库；归并题若还有其他有效来源则保留。请输入撤回理由（最多500字）：')
  if (!reason?.trim() || reason.length > 500) return
  void run(async () => {
    await extractionApi.withdraw(detail.value!, reason.trim())
    await loadDetail(); await list()
    notice.value = '已撤回发布；原文仍保留，可重新创建抽取任务。'
  })
}
function confirmAutomatic() {
  if (!detail.value || !confirm('我已核对来源图片、转录、每个问题与分类，确认本次自动整理内容正确。是否记录人工核对？')) return
  void run(async () => { await extractionApi.confirmAutomatic(detail.value!); await loadDetail(); await list() })
}
function refreshConflict() {
  void run(async () => { await loadDetail(true); conflict.value = false; notice.value = '服务器状态已更新，本地草稿仍保留；请核对下方服务器草稿后再提交。' })
}
function changePage(n: number) { page.value = n; void run(list) }
watch(() => [route.query.source, route.query.job], () => { page.value = 1; void load() })
onMounted(() => { window.addEventListener('beforeunload', unload); void load() })
onBeforeUnmount(() => { active = false; generation++; clearTimeout(timer); window.removeEventListener('beforeunload', unload) })
</script>
<template>
  <div class="page">
    <div class="page-title"><div><div class="eyebrow">EXTRACT · REVIEW · PUBLISH</div><h1>面经整理与审核</h1><p>核对问题与真实来源。图片自动入库结果会标明“未经人工核对”。</p></div><button class="button secondary" @click="openModelSettings">模型设置</button></div>
    <p v-if="error" class="error-text" role="alert">{{ error }}</p><p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <section v-if="source" class="extraction-panel">
      <h2>{{ source.title }}</h2><p class="muted">原文 v{{ source.version_no }} · {{ source.raw_text.length }} 字符 · {{ source.is_demo ? '演示材料' : '私人资料' }}</p>
      <details><summary>查看将发送的完整原文</summary><pre>{{ source.raw_text }}</pre></details>
      <label class="field"><span>使用模型</span><select v-model="selectedModel" :disabled="busy"><option value="" disabled>请选择模型</option><option v-for="m in models" :key="m.id" :value="m.id">{{ m.name }} · {{ m.model }}</option></select></label>
      <p v-if="!models.length"><button class="button link" @click="openModelSettings">先添加可用的模型配置</button></p>
      <label class="check-label"><input v-model="consent" type="checkbox" :disabled="busy" />我同意将此版本完整原文发送给所选模型供应商，并承担可能产生的费用。超时不自动重试。</label>
      <div class="form-actions"><button class="button primary" :disabled="busy || !consent || !selectedModel || dirty" @click="create">确认发送并创建任务</button></div>
    </section>
    <div class="section-heading"><h2>整理任务</h2><div class="form-actions"><RouterLink v-if="sourceId()" to="/extractions" class="button secondary">全部任务</RouterLink><button class="button secondary" :disabled="busy" @click="run(list)">刷新列表</button></div></div>
    <p class="muted text-small">排队任务需要独立 Worker。最多同时排队/执行 5 个任务，24 小时内最多 30 次；失败和取消也计入额度。</p>
    <div class="job-list">
      <RouterLink v-for="job in jobs" :key="job.id" :to="{ query: { ...(sourceId() ? { source: sourceId() } : {}), job: job.id } }" class="job-row" :class="{ selected: detail?.id === job.id }">
        <span><strong>{{ job.source_title }}</strong><small>{{ new Date(job.created_at).toLocaleString() }} · {{ job.model }}</small></span><span class="tag" :class="{ green: job.status === 'approved' }">{{ jobLabels[job.status] }}</span><span v-if="job.stale" class="tag orange">原文已更新</span>
      </RouterLink>
      <div v-if="!jobs.length" class="empty-state"><p>暂无整理任务。从面经详情中选择“AI 整理”开始。</p><RouterLink to="/materials" class="button secondary">前往面经资料</RouterLink></div>
    </div>
    <div class="pagination"><span>第 {{ page }} 页</span><div><button class="button secondary" :disabled="busy || page <= 1" @click="changePage(page - 1)">上一页</button><button class="button secondary" :disabled="busy || !hasMore" @click="changePage(page + 1)">下一页</button></div></div>
    <section v-if="detail" class="review-area">
      <div class="section-heading"><h2>{{ jobLabels[detail.status] }} · {{ detail.source_title }}</h2><RouterLink :to="{ path: '/materials', query: { source: detail.document_id } }" class="button secondary">查看来源</RouterLink></div>
      <p v-if="detail.status === 'approved' && detail.review_origin === 'automatic'" class="live-notice">AI 自动整理入库 · 未经人工核对。请核对原图与证据；有误可撤回并修正转录。</p>
      <button v-if="detail.status === 'approved' && detail.review_origin === 'automatic'" class="button secondary" :disabled="busy || detail.stale" @click="confirmAutomatic">我已人工核对全部结果</button>
      <p v-if="detail.stale" class="error-text">原文已有新版本，此结果不能继续保存或入库；旧版派生题目已从题库隐藏。请为当前版本重新抽取。</p>
      <p v-if="detail.status === 'queued' || detail.status === 'running'" role="status">后台处理中，页面将自动更新。离开页面不会取消任务。</p>
      <p v-if="detail.error_code" class="error-text">任务失败：{{ detail.error_code }}。未自动重试；请核对配置与原文后自行创建新任务。请求结果未知时可能已经计费。</p>
      <p class="muted text-small">提示词：{{ detail.prompt_version }} · 尝试次数：{{ detail.attempts }} · Token：{{ detail.usage.total_tokens ?? '未知' }}（不是账单）</p>
      <button v-if="conflict" class="button secondary" :disabled="busy" @click="refreshConflict">保留草稿并获取服务器最新状态</button>
      <div v-if="draft" class="review-grid">
        <aside class="source-evidence"><h3>本次抽取使用的原文</h3><pre>{{ detail.raw_text }}</pre></aside>
        <div class="extraction-panel">
          <ExtractionEditor v-model="draft" :disabled="busy || !canReview" />
          <p v-if="dirty" class="notice">本地草稿尚未保存。</p>
          <div class="form-actions"><button class="button secondary" :disabled="busy || !canReview" @click="review('draft')">保存审核草稿</button><button class="button danger" :disabled="busy || detail.status !== 'awaiting_review' || conflict" @click="review('reject')">拒绝结果</button><button class="button primary" :disabled="busy || !canReview" @click="review('approve')">确认并入库</button></div>
          <details><summary>查看服务器草稿（冲突核对）</summary><pre>{{ JSON.stringify(detail.draft_result, null, 2) }}</pre></details>
          <details><summary>查看模型原始结果（只读）</summary><pre>{{ JSON.stringify(detail.model_result, null, 2) }}</pre></details>
        </div>
      </div>
      <button v-if="['queued', 'running', 'awaiting_review'].includes(detail.status)" class="button danger" :disabled="busy" @click="cancel">取消任务</button>
      <RouterLink v-if="detail.status === 'approved'" to="/explore" class="button primary">查看个人题库</RouterLink>
      <button v-if="detail.status === 'approved'" class="button danger" :disabled="busy" @click="withdraw">撤回此批发布</button>
    </section>
  </div>
</template>
<style scoped>
.extraction-panel { border: 1px solid var(--line); border-radius: 12px; padding: 24px; background: var(--surface, white); margin: 20px 0; }.field { margin: 16px 0; }.notice { color: var(--primary); }
.section-heading { display: flex; justify-content: space-between; align-items: center; gap: 16px; margin-top: 26px; }.job-list { border: 1px solid var(--line); border-radius: 10px; overflow: hidden; }
.job-row { display: flex; gap: 16px; padding: 18px; align-items: center; border-bottom: 1px solid var(--line); color: inherit; }.job-row > span:first-child { flex: 1; }.job-row small { display: block; margin-top: 6px; color: var(--muted); }.job-row.selected { background: var(--soft); }
.review-grid { display: grid; grid-template-columns: minmax(230px, .7fr) minmax(0, 1.3fr); gap: 22px; align-items: start; }.source-evidence { position: sticky; top: 20px; max-height: 80vh; overflow: auto; background: var(--soft); padding: 20px; border-radius: 10px; margin-top: 20px; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; line-height: 1.85; }summary { cursor: pointer; padding: 12px 0; }
@media(max-width:950px) { .review-grid { grid-template-columns: 1fr; }.source-evidence { position: static; max-height: 45vh; }.job-row { flex-wrap: wrap; } }
</style>
