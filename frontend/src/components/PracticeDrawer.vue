<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { useModelSettingsStore } from '@/stores/modelSettings'
import { ApiError } from '@/services/liveApi'
import { practiceApi as api, type PracticeDetail } from '@/services/practiceApi'
import { mockFailure } from '@/services/mockInterviewFeedback'

const props = defineProps<{ targetId: string }>()
const emit = defineEmits<{ close: [] }>()
const detail = ref<PracticeDetail>()
const panel = ref<HTMLElement>()
const composer = ref<HTMLTextAreaElement>()
const heading = ref<HTMLElement>()
const body = ref(''), saved = ref(''), version = ref(0), assistance = ref(0), hints = ref<string[]>([])
const sample = ref(''), sampleBusy = ref(false)
const error = ref(''), syncError = ref(false), busy = ref(false), loading = ref(true), conflict = ref(false)
const missingModel = ref(false), width = ref(555), viewport = ref(window.innerWidth)
const current = computed(() => detail.value?.attempt)
const dirty = computed(() => body.value !== saved.value)
const pending = computed(() => ['queued', 'running', 'saved'].includes(current.value?.status || ''))
const canRetry = computed(() => current.value && ['failed', 'outcome_unknown', 'invalidated'].includes(current.value.status || '')
  && (current.value.attempt || 0) < 3 && detail.value?.available)
const result = computed(() => current.value?.result)
const grades = { shown: '充分体现', partial: '部分体现', missing: '尚未体现', unclear: '无法判断' }
const outcomes = {
  improved: '这次回答补上了之前的一部分',
  same: '两次作答体现程度相近',
  less_evident: '这次对这一点的说明更少',
  assisted: '使用提示后的练习反馈',
  incomparable: '这两次回答不宜直接对照',
  standalone: '这次练习的反馈',
}
let autosave: ReturnType<typeof setTimeout> | undefined, poll: ReturnType<typeof setTimeout> | undefined
let alive = true, saving: Promise<boolean> | null = null, resizeStop: (() => void) | undefined, source: EventSource | undefined
let submitReceipt: { signature: string; key: string } | undefined, startKey = crypto.randomUUID()
let opener: HTMLElement | null = null, reading = false

function describe(e: unknown) { return e instanceof ApiError ? e.message : '连接暂时不可用。你的输入还在，请稍后重试。' }
function apply(value: PracticeDetail) {
  if (current.value?.id !== value.attempt?.id || !value.available) { sample.value = ''; hints.value = [] }
  detail.value = value
  const a = value.attempt
  saved.value = body.value = a?.body || ''
  version.value = a?.row_version || 0
  assistance.value = a?.assistance || 0
}
function schedule() {
  clearTimeout(poll)
  if (alive && (pending.value || syncError.value)) poll = setTimeout(() => void sync(), 3000)
}
async function sync(id = current.value?.id, reset = false) {
  if (!alive || reading) return
  reading = true
  try {
    const value = await api.detail(props.targetId, id)
    if (!alive) return
    if (reset || !dirty.value) apply(value)
    else if (!value.available) detail.value = { ...value, attempt: value.attempt?.id === current.value?.id ? current.value || null : null }
    syncError.value = false
  } catch (e) {
    if (alive && e instanceof ApiError && [401, 404].includes(e.status)) {
      detail.value = undefined; body.value = saved.value = ''; error.value = describe(e); syncError.value = false
      source?.close()
    } else if (alive) syncError.value = true
  } finally { reading = false; schedule() }
}
async function focusWork() {
  await nextTick()
  if (composer.value && detail.value?.available && !current.value?.job_id) composer.value.focus()
  else heading.value?.focus()
}
async function load() {
  error.value = ''; loading.value = true
  try {
    const value = await api.detail(props.targetId)
    if (!alive) return
    apply(value)
    if (!value.attempt && value.available) {
      const a = await api.start(props.targetId, startKey)
      await sync(a.id, true)
      startKey = crypto.randomUUID()
    }
    if (!alive) return
    if (value.available) {
      source?.close()
      source = new EventSource(`/api/v1/mock-interviews/${encodeURIComponent(value.session_id)}/stream?after_seq=${value.event_cursor}`)
      source.onmessage = event => {
        try {
          const data = JSON.parse(event.data)
          if (pending.value && data.kind === 'practice_ready' && data.job_id === current.value?.job_id) void sync()
        } catch { /* status polling remains available */ }
      }
    }
    schedule()
  } catch (e) { error.value = describe(e) }
  finally { loading.value = false; await focusWork() }
}
function changed() {
  clearTimeout(autosave)
  if (!conflict.value) autosave = setTimeout(() => { void save() }, 650)
}
async function save(): Promise<boolean> {
  if (saving) await saving
  if (conflict.value) return false
  const a = current.value
  if (!a || a.job_id || !dirty.value) return true
  const value = body.value
  const work = (async () => {
    try {
      const r = await api.save(props.targetId, a.id, { row_version: version.value, body: value, assistance: assistance.value })
      if (alive) { saved.value = value; version.value = r.row_version; assistance.value = Math.max(assistance.value, r.assistance); error.value = '' }
      return true
    } catch (e) {
      if (alive) { conflict.value = e instanceof ApiError && e.status === 409; error.value = describe(e) }
      return false
    }
  })()
  saving = work
  try { return await work } finally { if (saving === work) saving = null }
}
async function flush() {
  clearTimeout(autosave)
  if (!await save()) return false
  return !dirty.value || await save()
}
async function resolveDraft(keep: boolean) {
  if (busy.value || !current.value) return
  busy.value = true
  const local = body.value
  try {
    const value = await api.detail(props.targetId, current.value.id)
    if (keep && value.attempt?.job_id) {
      error.value = '另一页面已提交这次作答。请先复制这里的草稿，再读取已提交的版本。'
      return
    }
    apply(value); conflict.value = false; error.value = ''
    if (keep) { body.value = local; await flush() }
  } catch (e) { error.value = describe(e) }
  finally { busy.value = false }
}
async function hint(level: number) {
  if (busy.value || !current.value) return
  busy.value = true
  try {
    const r = await api.hint(props.targetId, current.value.id, level)
    assistance.value = r.assistance
    hints.value[level - 1] = r.text
  } catch (e) { error.value = describe(e) }
  finally { busy.value = false }
}
async function reveal() {
  if (!current.value || sampleBusy.value) return
  const id = current.value.id
  sampleBusy.value = true; error.value = ''
  try {
    const r = await api.reference(props.targetId, id)
    if (alive && current.value?.id === id) sample.value = r.sample
  } catch (e) { error.value = describe(e) }
  finally { sampleBusy.value = false }
}
async function submit(retry = false) {
  if (busy.value || pending.value || conflict.value || !current.value || !body.value.trim()) return
  if (retry && current.value.status === 'outcome_unknown' && !confirm('上次调用可能已计费。确定再次评估这份回答？')) return
  busy.value = true; error.value = ''; missingModel.value = false
  const id = current.value.id
  try {
    if (!await flush()) return
    const payload = { row_version: version.value, body: body.value, assistance: assistance.value, retry }
    const signature = JSON.stringify([id, payload])
    if (submitReceipt?.signature !== signature) submitReceipt = { signature, key: crypto.randomUUID() }
    const r = await api.submit(props.targetId, id, payload, submitReceipt.key)
    if (alive && detail.value?.attempt?.id === id) {
      detail.value.attempt = { ...detail.value.attempt, job_id: r.id, status: 'queued', result: null }
    }
    await sync(id)
  } catch (e) {
    error.value = describe(e)
    missingModel.value = e instanceof ApiError && e.code === 'MODEL_MISSING'
    if (!missingModel.value) await sync(id)
  } finally { busy.value = false; schedule() }
}
async function start() {
  if (busy.value) return
  busy.value = true; error.value = ''
  try {
    if (!await flush()) return
    const a = await api.start(props.targetId, startKey)
    startKey = crypto.randomUUID()
    hints.value = []
    await sync(a.id, true)
    await focusWork()
  } catch (e) { error.value = describe(e) }
  finally { busy.value = false }
}
async function select(id: string) {
  if (busy.value) return
  busy.value = true
  try { if (await flush()) { hints.value = []; await sync(id, true) } }
  finally { busy.value = false }
}
async function forget() {
  if (busy.value || !current.value || !confirm('删除这次练习的回答和反馈？原面试不会受影响。')) return
  busy.value = true
  try { await api.forget(props.targetId, current.value.id); conflict.value = false; hints.value = []; await sync(undefined, true) }
  catch (e) { error.value = describe(e) }
  finally { busy.value = false }
}
async function close() {
  if (busy.value) return
  if (await flush() || confirm('尚有未保存的修改，要离开这次练习吗？')) emit('close')
}
defineExpose({ flush, dirty, busy })
function unload(e: BeforeUnloadEvent) { if (dirty.value) { e.preventDefault(); e.returnValue = '' } }
function bounds(value: number) { return Math.min(Math.max(360, viewport.value - 36), Math.max(360, value)) }
function resize(e: PointerEvent) {
  if (viewport.value < 760 || e.button !== 0) return
  e.preventDefault(); resizeStop?.()
  const x = e.clientX, initial = width.value
  const move = (p: PointerEvent) => { width.value = bounds(initial + x - p.clientX) }
  const stop = () => {
    window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', stop); window.removeEventListener('pointercancel', stop)
    resizeStop = undefined
  }
  resizeStop = stop
  window.addEventListener('pointermove', move); window.addEventListener('pointerup', stop); window.addEventListener('pointercancel', stop)
}
function keyboardResize(e: KeyboardEvent) {
  if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { e.preventDefault(); width.value = bounds(width.value + (e.key === 'ArrowLeft' ? 32 : -32)) }
}
function viewportChanged() { viewport.value = window.innerWidth; width.value = bounds(width.value) }
onMounted(() => {
  opener = document.activeElement as HTMLElement
  window.addEventListener('beforeunload', unload); window.addEventListener('resize', viewportChanged)
  viewportChanged(); void load()
})
onBeforeUnmount(() => {
  alive = false; source?.close(); resizeStop?.(); clearTimeout(poll); clearTimeout(autosave)
  window.removeEventListener('beforeunload', unload); window.removeEventListener('resize', viewportChanged)
  opener?.focus({ preventScroll: true })
})
</script>

<template>
  <Teleport to="body">
    <aside ref="panel" class="practice-drawer" role="dialog" aria-labelledby="practice-heading" :style="{ width: width + 'px' }" @keydown.esc.stop="close">
      <button type="button" class="resize" aria-label="调整专项补练宽度，使用左右方向键" @pointerdown="resize" @keydown="keyboardResize" />
      <header>
        <div><small>专项补练 <template v-if="detail?.criterion !== 'original'">· 同题再答</template></small>
          <h2 id="practice-heading" ref="heading" tabindex="-1">{{ detail?.title || '专项补练' }}</h2></div>
        <button class="button secondary" @click="close">{{ pending ? '稍后看结果' : '关闭' }}</button>
      </header>
      <div class="practice-content">
        <p v-if="loading" role="status">正在准备练习…</p>
        <p v-if="error" class="problem" role="alert">{{ error }}</p>
        <button v-if="!detail && !loading" class="button secondary" @click="load">重新读取</button>
        <p v-if="syncError && detail" class="problem" role="status">暂时没能同步进度，作答不会重复提交。 <button class="button secondary" @click="sync()">刷新状态</button></p>
        <template v-if="detail && !loading">
          <div v-if="detail.available" class="practice-task"><small>面试原问</small><p>{{ detail.question }}</p><small>{{ detail.goal }}</small></div>
          <p v-else class="problem">原问答已不可用。你仍可以查看或删除自己的练习回答。</p>
          <details v-if="detail.messages.length" class="transcript"><summary>查看这段面试问答</summary>
            <div v-for="m in detail.messages" :key="m.id"><small>{{ m.role === 'assistant' ? '面试官' : '你的回答' }}</small><p>{{ m.body }}</p></div>
          </details>
          <label v-if="detail.attempts.length > 1" class="history">练习记录
            <select :value="current?.id" :disabled="busy" @change="select(($event.target as HTMLSelectElement).value)">
              <option v-for="a in detail.attempts" :key="a.id" :value="a.id">{{ a.job_id ? '作答 ' + new Date(a.created_at).toLocaleString() : '未提交的草稿' }}</option>
            </select>
          </label>
          <template v-if="result">
            <section class="practice-result" aria-live="polite">
              <h3>{{ outcomes[result.comparison] }}</h3><p>{{ result.feedback }}</p>
              <div v-if="result.before" class="comparison">
                <div><small>面试时 · {{ grades[result.before.grade] }}</small><blockquote v-if="result.before.quote || detail.old_quote">{{ result.before.quote || detail.old_quote }}</blockquote></div>
                <div><small>这次 · {{ grades[result.after.grade] }}</small><blockquote v-if="result.after.quote">{{ result.after.quote }}</blockquote></div>
              </div>
              <p class="practice-next"><strong>下次试着：</strong>{{ result.next_step }}</p>
              <button v-if="!sample" class="button secondary" :disabled="sampleBusy" @click="reveal">{{ sampleBusy ? '正在读取…' : '看参考话术' }}</button>
              <p v-else class="answer-copy">{{ sample }}</p>
              <small>{{ result.before ? '依据实际作答和模型知识' : '依据本次作答和模型知识' }}，技术结论未经独立核验。</small>
            </section>
          </template>
          <p v-else-if="pending" class="practice-progress" role="status">{{ current?.status === 'saved' ? '对照已生成，正在保存…' : current?.status === 'queued' ? '回答已保存，正在准备对照…' : '正在对照作答，可以先关闭抽屉。' }}</p>
          <p v-else-if="current?.job_id && detail.available" class="problem" role="status">{{ current.status === 'outcome_unknown' ? '暂未确认上次评估结果，回答已保留。' : mockFailure(current.error_code) + ' 回答已保留。' }}</p>
          <template v-if="current && !current.job_id">
            <label class="practice-label" for="practice-answer">你的回答</label>
            <textarea id="practice-answer" ref="composer" v-model="body" :disabled="busy" rows="7" maxlength="8000" placeholder="像在面试里一样，用自己的话回答…" @input="changed" />
            <div v-if="conflict" class="practice-actions"><button class="button secondary" @click="resolveDraft(true)">保留我的版本</button><button class="button secondary" @click="resolveDraft(false)">读取另一页面的版本</button></div>
            <div v-if="detail.available" class="practice-actions">
              <button v-if="!hints[0]" class="button secondary" :disabled="busy" @click="hint(1)">给我一点提示</button>
              <button v-if="hints[0] && !hints[1]" class="button secondary" :disabled="busy" @click="hint(2)">再具体一点</button>
            </div>
            <p v-for="hintText in hints.filter(Boolean)" :key="hintText" class="hint">{{ hintText }}</p>
            <small v-if="assistance">{{ assistance === 3 ? '此前已看过本题的参考话术。' : '本次练习已使用提示。' }}</small>
          </template>
          <details v-else-if="current" class="transcript"><summary>查看这次的完整回答</summary><p>{{ current.body }}</p></details>
          <button v-if="missingModel" class="button secondary" @click="useModelSettingsStore().show()">去模型设置</button>
        </template>
      </div>
      <footer v-if="detail && !loading">
        <div v-if="current && !current.job_id"><small role="status">{{ dirty ? '草稿待保存' : '草稿已保存' }}</small>
          <small v-if="detail.available">提交会将本题、必要的原问答和这次回答交给已配置的模型，可能产生费用。</small></div>
        <div class="practice-actions">
          <button v-if="current && !current.job_id && detail.available" class="button primary" :disabled="busy || conflict || !body.trim()" @click="submit()">{{ busy ? '正在处理…' : detail.criterion === 'original' ? '提交并查看反馈' : '提交并对照' }}</button>
          <button v-if="canRetry" class="button primary" :disabled="busy" @click="submit(true)">再次评估</button>
          <button v-if="detail.available && !pending && (!current || current.job_id)" class="button secondary" :disabled="busy" @click="start">{{ current ? '再练一次' : '开始作答' }}</button>
          <button v-if="current && !current.job_id" class="button secondary" :disabled="busy" @click="close">保存后退出</button>
          <button v-if="result" class="button primary" @click="close">完成</button>
          <button v-if="current" class="quiet" :disabled="busy" @click="forget">删除这次练习</button>
        </div>
      </footer>
    </aside>
  </Teleport>
</template>

<style scoped>
.practice-drawer{position:fixed;inset:80px 18px 18px auto;max-width:calc(100vw - 36px);z-index:50;display:flex;flex-direction:column;overflow:hidden;background:#fff;border:1px solid var(--line);border-radius:18px;box-shadow:0 18px 60px #173d3030;color:var(--ink,#263b35)}
.practice-drawer header,.practice-drawer footer{padding:16px 24px;border-bottom:1px solid var(--line);display:flex;align-items:center;gap:12px;justify-content:space-between}.practice-drawer footer{border-bottom:0;border-top:1px solid var(--line);display:grid}.practice-drawer footer small{display:block}.practice-drawer h2{font-size:20px;margin:4px 0}.practice-drawer small{color:var(--muted);font-size:12px;line-height:1.65}.resize{position:absolute;inset:0 auto 0 0;width:9px;background:transparent;border:0;cursor:ew-resize;touch-action:none}.resize:hover,.resize:focus-visible{background:#8bb9a655}.practice-content{flex:1;min-height:0;padding:18px 24px;overflow:auto;scrollbar-gutter:stable}.practice-content p,.practice-content blockquote{white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.7;margin:6px 0 12px}.practice-task,.practice-result,.hint,.practice-progress{background:#f0f6f2;border:1px solid #dbe9df;border-radius:12px;padding:13px 16px}.practice-task p{font-size:16px;font-weight:600}.practice-label{display:block;font-weight:600;margin:18px 0 7px}.practice-drawer textarea{box-sizing:border-box;width:100%;padding:12px;font:inherit;line-height:1.65;resize:vertical;min-height:125px;border:1px solid var(--line);border-radius:9px}.practice-actions{display:flex;align-items:center;flex-wrap:wrap;gap:8px;margin:8px 0 2px}.transcript,.history{margin:12px 0;display:block;font-size:13px}.transcript div,.comparison>div{margin-top:10px;border-left:3px solid #cfdfd5;padding:3px 10px}.practice-drawer summary{cursor:pointer;color:#245741;font-weight:600}.comparison{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px}.practice-result h3{margin:2px 0 8px}.practice-next{padding-top:10px}.answer-copy{padding:8px 0}.problem{color:#963d29}.quiet{border:0;background:transparent;text-decoration:underline;color:var(--muted);cursor:pointer}.history select{margin-left:10px;max-width:75%}
@media(max-width:759px){.practice-drawer{inset:0;width:100%!important;max-width:100%;height:100dvh;border-radius:0}.resize{display:none}.practice-drawer header,.practice-content,.practice-drawer footer{padding-left:16px;padding-right:16px}.practice-drawer footer{padding-bottom:max(16px,env(safe-area-inset-bottom))}}
</style>
