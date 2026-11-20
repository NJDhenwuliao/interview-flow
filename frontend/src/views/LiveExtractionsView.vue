<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, RouterLink, useRoute, useRouter } from 'vue-router'
import ExtractionEditor from '@/components/ExtractionEditor.vue'
import AppDialog from '@/components/AppDialog.vue'
import { ApiError, liveApi, type SourceDetail } from '@/services/liveApi'
import { extractionApi, extractionErrorMessage, jobLabels, type ExtractionResult, type Job, type JobDetail, type ModelConfig } from '@/services/extractionApi'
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
const decision = ref<'approve' | 'reject' | 'cancel' | 'withdraw' | 'confirmAutomatic' | null>(null)
const withdrawalReason = ref('')
const leaveDialog = ref(false)
let resolveLeave: ((value: boolean) => void) | null = null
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
  selectedModel.value = models.value.find(m => m.is_default)?.id || ''
  if (!current || previous?.row_version !== current.row_version) { consent.value = false; attempt = null }
}
useModelConfigUpdates('chat', () => {
  void refreshModels().catch(e => { if (active) error.value = message(e) })
})
const sourceId = () => typeof route.query.source === 'string' ? route.query.source : ''
const jobId = () => typeof route.query.job === 'string' ? route.query.job : ''
const message = (e: unknown) => e instanceof Error ? e.message : '操作失败，请重试'
function leave() {
  if (!dirty.value) return true
  leaveDialog.value = true
  return new Promise<boolean>(resolve => { resolveLeave = resolve })
}
function settleLeave(value: boolean) {
  leaveDialog.value = false
  resolveLeave?.(value)
  resolveLeave = null
}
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
  if (!source.value || !selectedModel.value) return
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
  if (action !== 'draft') { decision.value = action; return }
  void submitReview(action)
}
async function submitReview(action: 'draft' | 'approve' | 'reject') {
  void run(async () => {
    await extractionApi.review(detail.value!.id, detail.value!.row_version, action, draft.value!)
    snapshot.value = JSON.stringify(draft.value)
    await loadDetail(); await list()
    notice.value = action === 'draft' ? '审核草稿已保存。' : action === 'approve' ? '已确认入库，可到题库查看问题和来源。' : '已拒绝此次结果。'
  })
}
function cancel() {
  if (!detail.value) return
  decision.value = 'cancel'
}
function confirmAutomatic() {
  if (!detail.value) return
  decision.value = 'confirmAutomatic'
}
function withdraw() {
  if (!detail.value) return
  withdrawalReason.value = ''
  decision.value = 'withdraw'
}
function executeDecision() {
  const action = decision.value
  if (!detail.value || !action) return
  decision.value = null
  if (action === 'approve' || action === 'reject') { void submitReview(action); return }
  if (action === 'cancel') {
  void run(async () => { await extractionApi.cancel(detail.value!); snapshot.value = JSON.stringify(draft.value); await loadDetail(); await list() })
    return
  }
  if (action === 'confirmAutomatic') {
    void run(async () => { await extractionApi.confirmAutomatic(detail.value!); await loadDetail(); await list(); notice.value = '已记录人工核对。' })
    return
  }
  const reason = withdrawalReason.value.trim()
  if (!reason || reason.length > 500) return
  void run(async () => {
    await extractionApi.withdraw(detail.value!, reason)
    await loadDetail(); await list()
    notice.value = '已撤回发布；原文仍保留，可重新创建抽取任务。'
  })
}
function refreshConflict() {
  void run(async () => { await loadDetail(true); conflict.value = false; notice.value = '服务器状态已更新，本地草稿仍保留。请核对来源与任务状态后再提交。' })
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
      <p class="active-model"><strong>默认文本模型</strong><span>{{ models.find(m => m.id === selectedModel) ? `${models.find(m => m.id === selectedModel)!.name} · ${models.find(m => m.id === selectedModel)!.model}` : '尚未设置默认聊天模型' }}</span><button class="button secondary" @click="openModelSettings">模型设置</button></p>
      <p v-if="!models.some(m => m.is_default)"><button class="button link" @click="openModelSettings">先在模型设置中配置默认聊天模型</button></p>
      <p class="muted">开始整理会将当前原文发送给已配置模型，可能产生费用。</p>
      <div class="form-actions"><button class="button primary" :disabled="busy || !models.some(m => m.is_default) || dirty" @click="create">开始整理</button></div>
    </section>
    <div class="section-heading"><h2>整理任务</h2><div class="form-actions"><RouterLink v-if="sourceId()" to="/extractions" class="button secondary">全部任务</RouterLink><button class="button secondary" :disabled="busy" @click="run(list)">刷新列表</button></div></div>
    <p class="muted text-small">排队任务需要独立 Worker。最多同时排队/执行 5 个任务，24 小时内最多 30 次；失败和取消也计入额度。</p>
    <div class="task-workspace" :class="{ 'has-detail': !!detail }">
      <section class="task-pane">
        <div class="job-list">
          <RouterLink v-for="job in jobs" :key="job.id" :to="{ query: { ...(sourceId() ? { source: sourceId() } : {}), job: job.id } }" class="job-row" :class="{ selected: detail?.id === job.id }">
            <span><strong>{{ job.source_title }}</strong><small>{{ new Date(job.created_at).toLocaleString() }} · {{ job.model }}</small></span><span class="tag" :class="{ green: job.status === 'approved' }">{{ jobLabels[job.status] }}</span><span v-if="job.stale" class="tag orange">原文已更新</span>
          </RouterLink>
          <div v-if="!jobs.length" class="empty-state"><p>暂无整理任务。从面经详情中选择“AI 整理”开始。</p><RouterLink to="/materials" class="button secondary">前往面经资料</RouterLink></div>
        </div>
        <div class="pagination"><span>第 {{ page }} 页</span><div><button class="button secondary" :disabled="busy || page <= 1" @click="changePage(page - 1)">上一页</button><button class="button secondary" :disabled="busy || !hasMore" @click="changePage(page + 1)">下一页</button></div></div>
      </section>
      <section v-if="detail" class="review-area" aria-label="整理任务详情">
       <div class="review-scroll">
      <div class="section-heading"><h2>{{ jobLabels[detail.status] }} · {{ detail.source_title }}</h2><RouterLink :to="{ path: '/materials', query: { source: detail.document_id } }" class="button secondary">查看来源</RouterLink></div>
      <p v-if="detail.status === 'approved' && detail.review_origin === 'automatic'" class="live-notice">AI 自动整理入库 · 未经人工核对。请核对原图与证据；有误可撤回并修正转录。</p>
      <button v-if="detail.status === 'approved' && detail.review_origin === 'automatic'" class="button secondary" :disabled="busy || detail.stale" @click="confirmAutomatic">我已人工核对全部结果</button>
      <p v-if="detail.stale" class="error-text">原文已有新版本，此结果不能继续保存或入库；旧版派生题目已从题库隐藏。请为当前版本重新抽取。</p>
      <p v-if="detail.status === 'queued' || detail.status === 'running'" role="status">后台处理中，页面将自动更新。离开页面不会取消任务。</p>
      <div v-if="detail.error_code" class="error-text" role="alert">
        <p>整理失败：{{ extractionErrorMessage(detail.error_code) }}</p>
        <small>错误代码：{{ detail.error_code }} · 未自动重试</small>
        <div v-if="detail.status === 'failed' && !detail.stale" class="form-actions"><RouterLink class="button primary" :to="{ path: '/extractions', query: { source: detail.document_id } }">使用现有文字重新整理</RouterLink></div>
      </div>
      <p class="muted text-small">提示词：{{ detail.prompt_version }} · 尝试次数：{{ detail.attempts }} · Token：{{ detail.usage.total_tokens ?? '未知' }}（不是账单）</p>
      <button v-if="conflict" class="button secondary" :disabled="busy" @click="refreshConflict">刷新任务状态（保留本地草稿）</button>
      <div v-if="conflict" class="conflict-summary"><strong>任务状态已变化</strong><p>本地编辑内容仍已保留。请查看来源与任务状态后再决定是否继续。</p></div>
      <div v-if="draft" class="review-grid">
        <aside class="source-evidence"><h3>原始面经</h3><pre>{{ detail.raw_text }}</pre></aside>
        <ExtractionEditor v-model="draft" :disabled="busy || !canReview" />
        <p v-if="dirty" class="notice">本地草稿尚未保存。</p>
      </div>
      <button v-if="['queued', 'running', 'awaiting_review'].includes(detail.status)" class="button danger" :disabled="busy" @click="cancel">取消任务</button>
      <RouterLink v-if="detail.status === 'approved'" to="/explore" class="button primary">查看个人题库</RouterLink>
      <button v-if="detail.status === 'approved'" class="button danger" :disabled="busy" @click="withdraw">撤回此批发布</button>
       </div>
       <footer v-if="draft && detail.status === 'awaiting_review'" class="review-actions">
         <span>{{ canReview ? '逐题核对原文证据后再确认入库。' : '任务状态变化，当前不可提交。' }}</span>
         <div class="form-actions"><button v-if="conflict" class="button secondary" :disabled="busy" @click="refreshConflict">刷新</button><button class="button secondary" :disabled="busy || !canReview || !dirty" @click="review('draft')">保存草稿</button><button class="button danger" :disabled="busy || !canReview" @click="review('reject')">拒绝</button><button class="button primary" :disabled="busy || !canReview" @click="review('approve')">确认并入库</button></div>
       </footer>
      </section>
    </div>
    <AppDialog :open="!!decision" :title="decision === 'withdraw' ? '撤回已入库结果' : '确认任务操作'" @close="decision = null">
      <template v-if="decision === 'withdraw'"><p>撤回后，这批来源将退出题库；仍有其他有效来源的问题会保留。</p><label class="field"><span>撤回原因</span><textarea v-model="withdrawalReason" maxlength="500" rows="4" /></label><small>{{ withdrawalReason.length }} / 500</small></template>
      <p v-else-if="decision === 'approve'">确认已核对问题、分类和原文证据？确认后将写入个人题库。</p>
      <p v-else-if="decision === 'reject'">拒绝本次整理结果。原始面经会保留，不会写入题库。</p>
      <p v-else-if="decision === 'cancel'">取消后会拒绝迟到结果；已发送给模型的请求仍可能产生费用。</p>
      <p v-else-if="decision === 'confirmAutomatic'">确认你已核对来源图片、转录、每个问题及分类。</p>
      <div class="form-actions"><button class="button secondary" @click="decision = null">返回</button><button class="button primary" :disabled="decision === 'withdraw' && !withdrawalReason.trim()" @click="executeDecision">确认</button></div>
    </AppDialog>
    <AppDialog :open="leaveDialog" title="尚有未保存的审核修改" @close="settleLeave(false)">
      <p>离开此任务会丢弃本地修改。你可以先保存审核草稿。</p>
      <div class="form-actions"><button class="button secondary" @click="settleLeave(false)">留在此页</button><button class="button danger" @click="settleLeave(true)">丢弃并离开</button></div>
    </AppDialog>
  </div>
</template>
<style scoped>
.extraction-panel { border: 1px solid var(--line); border-radius: 8px; padding: 24px; background: var(--surface, white); margin: 20px 0; }.field { margin: 16px 0; }.notice { color: var(--primary); }.active-model{display:flex;align-items:center;gap:14px;padding:12px;background:var(--soft);border-radius:6px}.active-model span{flex:1;color:var(--muted);overflow-wrap:anywhere}
.section-heading { display: flex; justify-content: space-between; align-items: center; gap: 16px; margin-top: 20px; }.task-workspace{display:grid;grid-template-columns:minmax(0,1fr);gap:18px;align-items:start}.task-workspace.has-detail{grid-template-columns:minmax(250px,.75fr) minmax(0,1.5fr)}.task-pane{min-width:0}.job-list { border: 1px solid var(--line); border-radius: 8px; overflow: hidden; }
.job-row { display: flex; gap: 12px; padding: 14px; align-items: center; border-bottom: 1px solid var(--line); color: inherit; }.job-row > span:first-child { flex: 1;min-width:0;overflow-wrap:anywhere }.job-row small { display: block; margin-top: 6px; color: var(--muted); }.job-row.selected { background: var(--soft); }
.review-area{position:sticky;top:12px;min-width:0;height:min(78vh,900px);display:flex;flex-direction:column;border:1px solid var(--line);border-radius:8px;background:var(--surface,white);overflow:hidden}.review-scroll{overflow:auto;padding:18px;flex:1}.review-actions{border-top:1px solid var(--line);padding:12px 16px;background:white;box-shadow:0 -8px 18px #16261a0a}.review-actions>span{display:block;font-size:12px;color:var(--muted);margin-bottom:8px}.review-actions .form-actions{justify-content:flex-end;flex-wrap:wrap;margin:0}.review-grid { display: grid; grid-template-columns:minmax(0,1fr); gap: 14px; align-items: start; }.source-evidence { max-height:160px; overflow: auto; background: var(--soft); padding: 14px; border-radius: 6px; }.conflict-summary{background:#fff5e8;padding:12px;border-left:3px solid #c48122}.conflict-summary p{margin:4px 0 0}
pre { white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; line-height: 1.8; }summary { cursor: pointer; padding: 12px 0; }
@media(max-width:950px) { .task-workspace.has-detail{grid-template-columns:1fr}.review-area{position:fixed;z-index:60;inset:8px 8px 0 auto;width:min(720px,calc(100vw - 16px));height:calc(100dvh - 8px);box-shadow:-18px 0 60px #14231b24}.job-row { flex-wrap: wrap; } }
@media(max-width:620px){.review-actions .form-actions{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}.review-actions .button{justify-content:center}.review-scroll{padding:12px}}
</style>
