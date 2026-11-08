<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { Sparkles, X, Send, BookOpen, Trash2, RotateCcw, ArrowLeft } from 'lucide-vue-next'
import MarkdownContent from '@/components/MarkdownContent.vue'
import AppDialog from '@/components/AppDialog.vue'
import { studyApi, studyJobLabels, type StudyIntent, type StudyThread, type StudyMessage, type StudyPreview, type StudyJob } from '@/services/studyApi'
import { answerApi, type ReferenceSummary } from '@/services/answerApi'
import { extractionApi, type ModelConfig } from '@/services/extractionApi'
import { useModelSettings, useModelConfigUpdates } from '@/composables/useModelSettings'
import { learningChanged } from '@/composables/useLearning'
import type { StudySelection } from '@/composables/useTextSelection'
import { ApiError } from '@/services/liveApi'
import { useAuthStore } from '@/stores/auth'
import { readPendingStudy, storePendingStudy, type PendingStudySend } from '@/composables/studyPending'
const props = defineProps<{ questionId: string }>()
const emit = defineEmits<{ closed: [] }>()
const openSettings = useModelSettings()
const auth = useAuthStore()
const ownerId = auth.user?.id || ''
const pending = ref<PendingStudySend | null>(readPendingStudy(ownerId))
const visible = ref(false), panel = ref<HTMLElement | null>(null)
const thread = ref<StudyThread | null>(null), threads = ref<StudyThread[]>([]), messages = ref<StudyMessage[]>([])
const models = ref<ModelConfig[]>([]), modelId = ref(''), references = ref<ReferenceSummary[]>([])
const referenceIds = ref<string[]>([]), refPage = ref(1), refMore = ref(false), refSearch = ref('')
const question = ref(''), intent = ref<StudyIntent>('custom'), mode = ref<'grounded' | 'general'>('general')
const preview = ref<StudyPreview | null>(null), job = ref<StudyJob | null>(null)
const streamingText = ref('')
const reasoningSummary = ref('')
const publicSummary = computed(() => {
  const summary = reasoningSummary.value.trim()
  if (!summary || /^[{\[]|^```/.test(summary) || /"(?:sections|body|status)"\s*:/.test(summary)
    || (summary.length > 30 && streamingText.value.includes(summary))) return ''
  return summary
})
function discussionTitle(value?: string) {
  const characters = Array.from((value || '来源已不可用').replace(/\s+/g, ' ').trim())
  return characters.slice(0, 28).join('') + (characters.length > 28 ? '…' : '')
}
function composerKey(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
    event.preventDefault()
    void submitMessage()
  }
}
const panelWidth = ref(Math.min(520, window.innerWidth - 40))
let stopResize: (() => void) | undefined
function resizePanel(event: PointerEvent) {
  if (window.innerWidth < 760) return
  event.preventDefault()
  stopResize?.()
  const start = event.clientX, width = panelWidth.value
  const move = (e: PointerEvent) => { panelWidth.value = Math.max(360, Math.min(window.innerWidth-48, width+start-e.clientX)) }
  const stop = () => { window.removeEventListener('pointermove',move); window.removeEventListener('pointerup',stop); window.removeEventListener('pointercancel',stop); document.body.style.cursor=''; document.body.style.userSelect='' }
  stopResize = stop
  document.body.style.cursor='ew-resize'; document.body.style.userSelect='none'
  window.addEventListener('pointermove',move); window.addEventListener('pointerup',stop); window.addEventListener('pointercancel',stop)
}
const busy = ref(false), error = ref(''), notice = ref(''), historyOpen = ref(false)
const confirmation = ref('')
let resolveConfirmation: ((confirmed: boolean) => void) | null = null
const noteMessage = ref<StudyMessage | null>(null), noteBody = ref('')
const overlay = ref(window.innerWidth < 1400)
const windowWidth = ref(window.innerWidth)
let alive = true, sequence = 0, timer: ReturnType<typeof setTimeout> | undefined, refreshFailures = 0
let closeStream: (() => void) | null = null
let streamedJobId = ''
let opener: HTMLElement | null = null
const keys = new Map<string, string>()
const activity = computed(() => ['queued', 'running', 'publishing'].includes(job.value?.status || ''))
const dirty = computed(() => !!noteMessage.value || !!question.value.trim())
const missingReply = computed(() => messages.value[messages.value.length - 1]?.role === 'user')
const jobError = computed(() => {
  const code = job.value?.error_code
  if (!code) return ''
  return ({
    MODEL_RESPONSE_LIMIT: '这次回答触及旧版大小或时间限制。更新服务后可主动重试。',
    MODEL_RESPONSE_TOO_LARGE: '模型返回内容过大。请缩小问题范围后主动重试。',
    MODEL_RESPONSE_TIMEOUT: '模型生成用时过长。请缩短问题，或换用响应更快的模型。',
    MODEL_OUTCOME_UNKNOWN: '模型连接中断或超时，结果未知；不会自动重试。',
    MODEL_INVALID_RESPONSE: '模型未返回完整的回答结构，请主动重试或更换模型。',
    STUDY_INVALID: '回答结构未通过校验，请尝试更具体的问题。',
  } as Record<string, string>)[code] || `生成未完成（${code}），请检查模型配置。`
})
const canPrepare = computed(() => !pending.value && !!thread.value?.can_continue && !activity.value && !!modelId.value
  && !!question.value.trim() && (!missingReply.value || job.value?.can_retry))
function ask(message: string) {
  confirmation.value = message
  return new Promise<boolean>(resolve => { resolveConfirmation = resolve })
}
function settleConfirmation(value: boolean) {
  confirmation.value = ''
  resolveConfirmation?.(value)
  resolveConfirmation = null
}
function keyFor(value: unknown) {
  const signature = JSON.stringify(value)
  if (!keys.has(signature)) keys.set(signature, crypto.randomUUID())
  return keys.get(signature)!
}
async function run(fn: () => Promise<void>) {
  if (busy.value) return
  const ticket = sequence
  busy.value = true; error.value = ''
  try { await fn() } catch (e) {
    if (alive && ticket === sequence) {
      error.value = e instanceof Error ? e.message : '操作暂未完成'
      if (e instanceof ApiError && [404, 410].includes(e.status)) {
        messages.value = []; preview.value = null
      }
    }
  } finally {
    if (alive && ticket === sequence) {
      busy.value = false
      if (modelsPending && visible.value) {
        modelsPending = false
        void run(loadModels)
      }
    }
  }
}
function invalidate() { preview.value = null }
function setPending(value: PendingStudySend | null) {
  pending.value = value
  storePendingStudy(ownerId, value)
}
async function resolvePending(replay = false) {
  const command = pending.value, ticket = sequence
  if (!command) return false
  let receipt
  try { receipt = await studyApi.receipt(command.key) } catch (e) {
    if (!(e instanceof ApiError) || e.status !== 404) throw e
    if (!replay) {
      notice.value = '上次发送尚未确认。请核对原请求，恢复时会沿用同一请求标识。'
      return false
    }
    try {
      const result = command.retryJobId
        ? await studyApi.retry(command.retryJobId, command.body, command.key)
        : await studyApi.send(command.threadId, command.body, command.key)
      receipt = result.receipt
    } catch (error) {
      // A definite rejected transaction has no paid task to recover.
      if (error instanceof ApiError && [400, 404, 409, 410, 422, 429].includes(error.status)) setPending(null)
      throw error
    }
  }
  if (!alive || ticket !== sequence) return false
  setPending(null)
  if (command.questionId === props.questionId) {
    const restored = await studyApi.thread(receipt.thread_id)
    if (!alive || ticket !== sequence) return true
    thread.value = restored
    question.value = ''; invalidate()
    await refresh(); schedule()
    notice.value = '已恢复上次发送的任务，未创建重复请求。'
  }
  return true
}
watch([question, mode, modelId, referenceIds, intent], invalidate, { deep: true, flush: 'sync' })
let modelsPending = false
let modelSequence = 0
async function loadModels() {
  const ticket = sequence, modelTicket = ++modelSequence
  const all = await extractionApi.models()
  if (!alive || ticket !== sequence || modelTicket !== modelSequence) return
  const previous = models.value.find(m => m.id === modelId.value)
  models.value = all.filter(m => m.enabled && (m.purpose ?? 'chat') === 'chat')
  if (models.value.find(m => m.id === modelId.value)?.row_version !== previous?.row_version) invalidate()
  modelId.value = models.value.find(m => m.is_default)?.id || models.value[0]?.id || ''
}
useModelConfigUpdates('chat', () => {
  invalidate()
  if (visible.value && !busy.value) void run(loadModels)
  else modelsPending = true
})
async function list() {
  const ticket = sequence
  const [all, unavailable] = await Promise.all([studyApi.threads(props.questionId), studyApi.unavailable()])
  if (!alive || ticket !== sequence) return
  threads.value = [...all.items, ...unavailable.items.filter(t => t.question_id === props.questionId)]
}
async function loadReferences(more = false) {
  const ticket = sequence
  const result = await answerApi.references(more ? refPage.value + 1 : 1, refSearch.value)
  if (!alive || ticket !== sequence) return
  references.value = more ? [...references.value, ...result.items] : result.items
  refPage.value = result.page; refMore.value = result.has_more
}
async function refresh() {
  if (!thread.value) return
  const id = thread.value.id, ticket = sequence
  const [current, page] = await Promise.all([studyApi.thread(id), studyApi.messages(id)])
  if (!alive || ticket !== sequence || thread.value?.id !== id) return
  if (current.row_version !== thread.value.row_version) invalidate()
  const oldCount = messages.value.length
  thread.value = current; messages.value = page.available ? page.items : []
  job.value = current.job ?? null
  syncStream()
  if (!current.available) { invalidate(); noteMessage.value = null; noteBody.value = ''; error.value = '来源已不可用，旧正文已隐藏。' }
  if (!activity.value && job.value?.status === 'succeeded' && !question.value) notice.value = '回答已保存，可继续追问或整理为笔记。'
  if (messages.value.length > oldCount) await nextTick(() => {
    const scroll = panel.value?.querySelector('.study-scroll')
    if (scroll) scroll.scrollTop = scroll.scrollHeight
  })
}
function schedule() {
  if (timer) clearTimeout(timer)
  if (alive && visible.value && thread.value) timer = setTimeout(async () => {
    if (!busy.value) {
      try { await refresh(); refreshFailures = 0 } catch (e) {
        refreshFailures++
        if (alive) error.value = e instanceof Error ? e.message+'；查询失败不会重新发送模型请求。' : '状态暂不可确认'
      }
    }
    schedule()
  }, Math.min(30000, (document.hidden ? 12000 : activity.value ? 2500 : 15000) * 2 ** Math.min(refreshFailures, 3)))
}
async function open(selection: StudySelection) {
  if (busy.value || (dirty.value && !await ask('切换选段会丢弃未发送问题或笔记草稿。'))) return
  opener = document.activeElement as HTMLElement
  visible.value = true; historyOpen.value = false; thread.value = null; messages.value = []; job.value = null
  noteMessage.value = null; noteBody.value = ''; question.value = ''; invalidate(); notice.value = ''
  await nextTick(); panel.value?.focus()
  await run(async () => {
    if (pending.value) { await resolvePending(); historyOpen.value = !thread.value; return }
    const ticket = sequence
    const result = await studyApi.create(selection.anchor, keyFor(['thread', selection.anchor]))
    if (!alive || ticket !== sequence) return
    keys.delete(JSON.stringify(['thread', selection.anchor]))
    thread.value = result.thread
    intent.value = selection.intent
    question.value = selection.intent === 'compare' ? '' : selection.intent === 'example' ? '请用一个具体例子说明这段内容。' : selection.intent === 'explain' ? '请解释这段内容，并说明在面试里应如何表达。' : ''
    referenceIds.value = (result.thread.suggested_reference_ids || []).slice(0, 10)
    await Promise.all([loadModels(), loadReferences(), list(), refresh()])
    schedule()
  })
}
async function openRecent() {
  if (!visible.value) opener = document.activeElement as HTMLElement
  visible.value = true; historyOpen.value = true
  await nextTick(); panel.value?.focus()
  await run(async () => { await resolvePending(); await Promise.all([loadModels(), loadReferences(), list()]); schedule() })
}
async function resume(t: StudyThread) {
  if (busy.value || pending.value) return
  if (dirty.value && !await ask('丢弃当前未发送问题或笔记草稿？')) return
  thread.value = t; question.value = ''; noteMessage.value = null; noteBody.value = ''
  referenceIds.value = (t.suggested_reference_ids || []).slice(0, 10); invalidate(); historyOpen.value = false
  await run(async () => { await refresh(); schedule() })
}
async function close() {
  if (busy.value || (dirty.value && !await ask('关闭将丢弃未保存草稿，已提交任务会继续。'))) return
  visible.value = false; question.value = ''; noteMessage.value = null; noteBody.value = ''; invalidate()
  stopResize?.()
  stopStream()
  if (timer) clearTimeout(timer)
  emit('closed'); opener?.focus()
}
async function prepare() {
  if (!canPrepare.value || !thread.value) return
  await run(async () => {
    const current = models.value.find(m => m.id === modelId.value)
    if (!current) return
    const tid = thread.value!.id, ticket = sequence
    const body = { row_version: thread.value!.row_version, question: question.value, intent: intent.value, mode: mode.value,
      reference_ids: mode.value === 'general' ? [] : referenceIds.value, model_config_id: current.id,
      model_config_version: current.row_version, retry_job_id: missingReply.value ? job.value!.id : null }
    const result = await studyApi.prepare(tid, body, keyFor(['preview', tid, body]))
    if (alive && ticket === sequence) { preview.value = result.preview; keys.delete(JSON.stringify(['preview',tid,body])) }
  })
}
async function send() {
  if (pending.value || !preview.value?.can_send || !thread.value) return
  await run(async () => {
    const ticket = sequence, tid = thread.value!.id
    const retrying = missingReply.value
    const body = { row_version: retrying ? job.value!.row_version : thread.value!.row_version,
      preview_id: preview.value!.id, preview_hash: preview.value!.preview_hash, consent: true as const }
    const requestKey = keyFor([retrying ? 'retry' : 'send', retrying ? job.value!.id : tid, body])
    setPending({ key: requestKey, questionId: props.questionId, threadId: tid,
      retryJobId: retrying ? job.value!.id : null, body })
    let result
    try {
      result = retrying ? await studyApi.retry(job.value!.id, body, requestKey)
        : await studyApi.send(tid, body, requestKey)
    } catch (error) {
      if (error instanceof ApiError && [400, 404, 409, 410, 422, 429].includes(error.status)) setPending(null)
      throw error
    }
    if (!alive || ticket !== sequence) return
    setPending(null)
    // Retain the returned durable identity even if the first refresh fails.
    job.value = { id: result.receipt.job_id!, thread_id: tid, row_version: 1, status: 'queued',
      available: true, can_retry: false, error_code: null, usage: {}, model_name: '' }
    startStream(job.value.id)
    question.value = ''; invalidate()
    schedule(); await refresh()
  })
}
async function submitMessage() {
  if (busy.value || !canPrepare.value) return
  if (missingReply.value && !await ask('上次生成未完成，主动重试可能再次计费。继续？')) return
  if (!preview.value) await prepare()
  if (preview.value?.can_send && !busy.value) await send()
}
function startStream(id: string) {
  if (streamedJobId === id) return
  closeStream?.()
  streamedJobId = id
  streamingText.value = ''
  reasoningSummary.value = ''
  closeStream = studyApi.stream(id, progress => {
    if (!alive || job.value?.id !== id || !progress.available) return
    const scroll = panel.value?.querySelector('.study-scroll')
    const follow = scroll && scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 100
    streamingText.value = progress.text
    reasoningSummary.value = progress.reasoning_summary || ''
    if (follow) void nextTick(() => { if (scroll) scroll.scrollTop = scroll.scrollHeight })
  }, () => {
    if (!alive || job.value?.id !== id) return
    void run(async () => { await refresh(); streamingText.value = '' })
  })
}
function stopStream() {
  closeStream?.()
  closeStream = null
  streamedJobId = ''
  streamingText.value = ''
  reasoningSummary.value = ''
}
function syncStream() {
  if (visible.value && activity.value && job.value?.id) startStream(job.value.id)
  else stopStream()
}
async function cancel() {
  if (!job.value || !await ask('取消不能保证撤回供应商已收到的内容或费用。')) return
  await run(async () => { await studyApi.cancel(job.value!, keyFor(['cancel', job.value!.id, job.value!.row_version])); await refresh() })
}
async function startNote(m: StudyMessage) {
  if (noteMessage.value && !await ask('丢弃当前笔记草稿？')) return
  noteMessage.value = m
  noteBody.value = m.result?.sections.map(s => `${s.title}\n${s.body}`).join('\n\n') || ''
  if (m.result?.mode === 'general') noteBody.value = 'AI通用解释，未经资料核对\n\n'+noteBody.value
  void nextTick(() => panel.value?.querySelector('.study-note')?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' }))
}
async function cancelNote() {
  if (!noteBody.value || await ask('丢弃笔记草稿？')) { noteMessage.value = null; noteBody.value = '' }
}
async function saveNote() {
  if (!noteMessage.value || !noteBody.value.trim()) return
  await run(async () => {
    const ticket = sequence
    await studyApi.saveNote(noteMessage.value!, noteBody.value, keyFor(['note', noteMessage.value!.id, noteBody.value]))
    if (!alive || ticket !== sequence) return
    noteMessage.value = null; noteBody.value = ''; notice.value = '已保存到我的笔记；重复导出会定位同一笔记。'
    learningChanged()
  })
}
async function remove(t: StudyThread) {
  await run(async () => {
    const ticket = sequence
    const impact = await studyApi.impact(t.id)
    if (!alive || ticket !== sequence) return
    if (!await ask(`删除讨论将清空正文及 ${impact.linked_notes} 条仍关联的导出笔记。已转为独立的笔记保留。`)) return
    await studyApi.remove(t.id, { row_version: impact.row_version, impact_revision: impact.impact_revision }, keyFor(['delete', t.id, impact]))
    if (!alive || ticket !== sequence) return
    if (thread.value?.id === t.id) { thread.value = null; messages.value = []; job.value = null; invalidate(); question.value = ''; noteMessage.value = null }
    await list(); learningChanged()
  })
}
function retryDraft() {
  question.value = messages.value[messages.value.length - 1]?.body || ''; invalidate()
  notice.value = '主动重试会产生一次新的模型请求；先重新查看发送内容并确认。'
}
function escape(event: KeyboardEvent) {
  if (event.key === 'Escape' && visible.value && !(event.target as HTMLElement)?.closest('dialog')) close()
  if (event.key === 'Tab' && visible.value && overlay.value && !document.querySelector('dialog[open]')) {
    const nodes = panel.value?.querySelectorAll<HTMLElement>('button:not(:disabled),input,select,textarea,a[href],[tabindex="0"]')
    if (!nodes?.length) return
    const first = nodes[0]!, last = nodes[nodes.length - 1]!
    if (event.shiftKey && (document.activeElement === first || document.activeElement === panel.value)) { event.preventDefault(); last.focus() }
    else if (!event.shiftKey && (document.activeElement === last || document.activeElement === panel.value)) { event.preventDefault(); first.focus() }
  }
}
function beforeUnload(event: BeforeUnloadEvent) { if (dirty.value || busy.value) { event.preventDefault(); event.returnValue = '' } }
function focused() { if (visible.value && !busy.value) void run(refresh) }
function resized() { windowWidth.value=window.innerWidth; overlay.value = window.innerWidth < 1400; panelWidth.value=Math.max(360,Math.min(panelWidth.value,window.innerWidth-48)) }
const inertSections = new Map<HTMLElement, boolean>()
let previousBodyOverflow: string | null = null
function restoreBackground() {
  for (const [section, original] of inertSections) section.inert = original
  inertSections.clear()
  if (previousBodyOverflow !== null) {
    document.body.style.overflow = previousBodyOverflow
    previousBodyOverflow = null
  }
}
watch([visible, overlay], () => {
  restoreBackground()
  if (!visible.value || !overlay.value) return
  previousBodyOverflow = document.body.style.overflow
  document.body.style.overflow = 'hidden'
  // Keep the side panel interactive while making the covered reading area inert.
  const main = document.getElementById('main-content')
  if (!main) return
  for (const child of Array.from(main.children)) {
    if (child instanceof HTMLElement && child.classList.contains('reading-workspace')) {
      for (const section of Array.from(child.children)) {
        if (section instanceof HTMLElement && !section.classList.contains('study-assistant')) {
          inertSections.set(section, section.inert)
          section.inert = true
        }
      }
    }
  }
}, { flush: 'post' })
watch(() => props.questionId, () => {
  sequence++; visible.value = false; thread.value = null; messages.value = []; question.value = ''; noteMessage.value = null
  job.value = null; busy.value = false; invalidate(); keys.clear(); stopStream(); if (timer) clearTimeout(timer)
})
onBeforeRouteLeave(async to => to.path === '/login' || (!busy.value && (!dirty.value || await ask('离开将丢弃未保存学习草稿。'))))
onBeforeRouteUpdate(async to => to.path === '/login' || (!busy.value && (!dirty.value || await ask('切换题目将丢弃学习草稿。'))))
onMounted(() => { window.addEventListener('keydown', escape); window.addEventListener('beforeunload', beforeUnload); window.addEventListener('focus', focused); window.addEventListener('resize', resized) })
onBeforeUnmount(() => { alive = false; sequence++; stopResize?.(); stopStream(); restoreBackground(); if (timer) clearTimeout(timer); window.removeEventListener('keydown', escape); window.removeEventListener('beforeunload', beforeUnload); window.removeEventListener('focus', focused); window.removeEventListener('resize', resized) })
defineExpose({ open, openRecent, visible, panelWidth })
</script>
<template>
  <AppDialog :open="!!confirmation" title="确认操作" @close="settleConfirmation(false)">
    <p>{{ confirmation }}</p><div class="form-actions"><button class="button secondary" @click="settleConfirmation(false)">保留</button><button class="button primary" @click="settleConfirmation(true)">继续</button></div>
  </AppDialog>
  <Teleport to="body"><div v-if="visible" class="study-backdrop" @click="close" /></Teleport>
  <aside v-if="visible" ref="panel" class="study-assistant" :style="{ '--assistant-width': panelWidth+'px' }" tabindex="-1" :role="overlay ? 'dialog' : 'complementary'" :aria-modal="overlay ? true : undefined" aria-label="AI学习助手">
    <div class="resize-handle" role="separator" aria-label="调整学习助手宽度" aria-orientation="vertical" tabindex="0" :aria-valuenow="panelWidth" :aria-valuemin="360" :aria-valuemax="Math.max(360, windowWidth-48)" @pointerdown="resizePanel" @keydown.left.prevent="panelWidth=Math.min(windowWidth-48,panelWidth+40)" @keydown.right.prevent="panelWidth=Math.max(360,panelWidth-40)" />
    <header class="study-header"><div class="assistant-mark"><Sparkles :size="19" /></div><div><h2>学习助手</h2><span>围绕当前题目，理解每个细节</span></div><button class="icon-button" aria-label="关闭学习助手" :disabled="busy" @click="close"><X :size="20" /></button></header>
    <div class="study-navigation"><button :disabled="busy" @click="historyOpen = !historyOpen; run(list)"><BookOpen :size="15" /> 最近讨论</button><span>仅自己可见</span></div>
    <div class="study-scroll">
      <section v-if="pending" class="study-notice" role="status">上次发送的结果尚待确认，确认前暂停新的发送。<button :disabled="busy" @click="run(() => resolvePending(true).then(() => {}))">恢复上次发送</button></section>
      <p v-if="error" class="study-error" role="alert">{{ error }}</p>
      <p v-if="notice" class="study-notice" role="status">{{ notice }}</p>
      <section v-if="historyOpen" class="study-history">
        <h3>这道题的讨论</h3><p v-if="!threads.length" class="study-muted">还没有讨论。选中题干或答案内容开始。</p>
        <div v-for="t in threads" :key="t.id" class="history-row"><button :disabled="busy" :title="t.selected_text" @click="resume(t)"><span class="discussion-title">{{ discussionTitle(t.selected_text) }}</span><small>{{ t.status === 'active' ? '讨论' : '历史 / 失效' }} · {{ t.last_sequence || 0 }}条消息</small></button><button class="icon-button" aria-label="删除讨论" :disabled="busy" @click="remove(t)"><Trash2 :size="15" /></button></div>
      </section>
      <template v-if="thread && !historyOpen">
        <section class="study-context"><span class="study-eyebrow">围绕这段内容提问</span><p>{{ thread.selected_text || '来源已不可用' }}</p><details v-if="thread.context_text && thread.context_text !== thread.selected_text"><summary>已带入附近语境</summary><pre>{{ thread.context_text }}</pre></details><small v-if="!thread.can_continue">此讨论已只读，请重新选择新版内容。</small></section>
        <div v-for="m in messages" :key="m.id" class="study-message" :class="m.role">
          <p v-if="m.role === 'user'" class="user-question">{{ m.body }}</p>
          <template v-else-if="m.result">
            <div class="reply-label"><Sparkles :size="14" /> AI学习解释 <span>{{ m.result.mode === 'general' ? '未核对' : '引用待核对' }}</span></div>
            <section v-for="s in m.result.sections" :key="s.title" class="reply-section"><h3>{{ s.title }}</h3><MarkdownContent :source="s.body" />
              <details v-for="label in s.evidence" :key="label" class="study-citation"><summary>[{{ label }}] 查看依据</summary><template v-for="e in m.evidence.filter(e => e.label === label)" :key="e.label"><strong>{{ e.title }} · v{{ e.version_no }}</strong><pre>{{ e.body }}</pre><small>字符 {{ e.source_char_start }}–{{ e.source_char_end }} · 引用存在不等于论断已核实</small><RouterLink :to="'/references?reference='+e.document_id">打开参考资料</RouterLink></template></details>
            </section>
            <p v-if="m.result.limitations" class="study-muted">{{ m.result.limitations }}</p>
            <button class="save-note-button" :disabled="busy || !thread.available" @click="startNote(m)"><BookOpen :size="14" /> 整理为笔记</button>
            <div v-if="!activity" class="suggested-questions"><button v-for="s in m.result.suggested_questions" :key="s" @click="question = s">{{ s }}</button></div>
          </template>
        </div>
        <section v-if="job" class="study-job" role="status"><span :class="{ 'working-dot': activity }" /><strong>{{ studyJobLabels[job.status] || job.status }}</strong><p v-if="jobError" class="study-muted">{{ jobError }}</p><small v-if="job.usage.total_tokens != null">{{ job.usage.total_tokens }} tokens</small><button v-if="activity" :disabled="busy" @click="cancel">取消任务</button><button v-if="job.can_retry && missingReply" :disabled="busy" @click="retryDraft"><RotateCcw :size="13" /> 准备主动重试</button></section>
        <details v-if="publicSummary && !streamingText" class="thinking-summary"><summary>模型提供的推理摘要</summary><MarkdownContent :source="publicSummary" /></details>
        <section v-if="streamingText" class="study-stream" aria-busy="true"><div class="reply-label"><Sparkles :size="14" /> AI 正在回答 <span class="stream-indicator">生成中</span></div><MarkdownContent :source="streamingText" /><span class="stream-caret" aria-hidden="true" /></section>
        <section v-if="noteMessage" class="study-note"><h3>整理自己的理解</h3><p class="study-muted">保留助手来源；删除讨论或撤回依据时，关联笔记也会失效。可稍后在笔记编辑中转为独立笔记。</p><textarea v-model="noteBody" rows="7" maxlength="8000" aria-label="助手笔记内容" :disabled="busy" /><div class="study-actions"><button :disabled="busy" @click="cancelNote">取消</button><button class="study-primary" :disabled="busy || !noteBody.trim()" @click="saveNote">保存笔记</button></div></section>
      </template>
    </div>
    <footer v-if="thread?.can_continue && !historyOpen" class="study-composer">
      <div class="intent-buttons"><button v-for="[value, label] in [['explain','解释'],['example','举例'],['compare','比较']]" :key="value" :disabled="busy || missingReply || !!pending" :class="{ selected: intent === value }" @click="intent = value as StudyIntent; question = value === 'compare' ? '请比较这段内容与：' : value === 'example' ? '请举一个具体例子。' : '请解释这段内容。'">{{ label }}</button></div>
      <div class="model-choice"><span>默认聊天模型</span><strong>{{ models.find(m => m.id === modelId)?.name || '尚未设置默认模型' }}</strong><button @click="openSettings()">模型设置</button></div>
      <details class="reference-choice"><summary>{{ mode === 'grounded' ? '依据资料回答' : '通用解释 · 未核对' }} · {{ referenceIds.length }}份资料</summary><label><input v-model="mode" value="grounded" type="radio" :disabled="busy" /> 依据资料回答</label><label><input v-model="mode" value="general" type="radio" :disabled="busy" /> 通用解释（未由资料核对）</label>
        <template v-if="mode === 'grounded'"><div class="ref-search"><input v-model="refSearch" placeholder="查找参考资料" aria-label="查找参考资料" /><button :disabled="busy" @click="run(() => loadReferences())">搜索</button></div><label v-for="r in references" :key="r.id"><input v-model="referenceIds" type="checkbox" :value="r.id" :disabled="busy || (!referenceIds.includes(r.id) && referenceIds.length >= 10)" />{{ r.title }} · v{{ r.version_no }}</label><button v-if="refMore" :disabled="busy" @click="run(() => loadReferences(true))">更多资料</button></template>
      </details>
      <textarea v-model="question" rows="3" maxlength="1200" :placeholder="intent === 'compare' ? '填写比较对象，以及想了解的差异…' : '关于这段内容，你想进一步了解什么？'" aria-label="学习提问" :disabled="busy || !!pending || (missingReply && !job?.can_retry)" @keydown="composerKey" />
      <section v-if="preview" class="send-preview"><details><summary>本次发送内容 · {{ preview.model_name }}</summary><strong>{{ preview.title }}</strong><pre>{{ preview.context_text }}</pre><p>{{ preview.question }}</p><p>同题历史 {{ preview.history.length }} 条，参考片段 {{ preview.evidence.length }} 个</p><details v-for="e in preview.evidence" :key="e.label"><summary>[{{ e.label }}] {{ e.title }}</summary><pre>{{ e.body }}</pre></details><details v-if="preview.history.length"><summary>查看发送的历史</summary><pre v-for="(h, i) in preview.history" :key="i">{{ h.role }}：{{ h.content }}</pre></details></details>
        <p v-if="!preview.can_send" class="study-error">未检索到相关资料。补充资料，或主动选择通用解释。</p>
        <p v-else class="study-muted">点击发送，将使用上述模型处理本次内容。</p>
      </section>
      <div class="composer-actions"><button class="preview-button" :disabled="busy || !canPrepare" @click="prepare">查看发送内容（可选）</button><span>Enter 发送 · Shift + Enter 换行</span><button class="study-primary" :disabled="busy || !canPrepare || (!!preview && !preview.can_send)" @click="submitMessage"><Send :size="14" />{{ busy ? '处理中…' : missingReply ? '重试' : '发送' }}</button></div>
    </footer>
  </aside>
</template>
<style scoped>
.discussion-title{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.history-row>button:first-child{min-width:0;flex:1;text-align:left}.study-context pre{font:inherit;white-space:pre-wrap;line-height:1.7;max-height:180px;overflow:auto}.study-context summary{font-size:12px;color:#537d6a;cursor:pointer}.study-stream{background:linear-gradient(145deg,#f5faf7,#fff);border:1px solid #dfece5;border-radius:14px;padding:18px 20px;margin:16px 0}.stream-caret{display:inline-block;width:6px;height:16px;background:#348b6e;border-radius:3px;animation:stream-blink 1s ease-in-out infinite}.stream-indicator{color:#659280}@keyframes stream-blink{50%{opacity:.2}}@media(prefers-reduced-motion:reduce){.stream-caret{animation:none}}

.study-assistant{position:fixed;right:24px;top:88px;bottom:24px;width:var(--assistant-width,520px);max-width:calc(100vw - 40px);background:#fff;border:1px solid #dde7e2;border-radius:18px;box-shadow:0 16px 60px #183b3012;z-index:45;display:flex;flex-direction:column;overflow:hidden;outline:none;color:#293b37}.resize-handle{position:absolute;left:0;top:0;bottom:0;width:9px;cursor:ew-resize;touch-action:none;z-index:2}.resize-handle:hover,.resize-handle:focus-visible{background:#8bb9a655;outline:none}.preview-button{border:0;background:transparent;color:#57766b;font-size:11px;padding:4px}.thinking-summary{color:#6a7d73;font-size:13px;padding:12px;border:1px solid #e3ece6;border-radius:10px}
.study-header{display:flex;align-items:center;gap:12px;padding:20px 22px;border-bottom:1px solid #edf1ee}.study-header h2{font-size:17px;font-weight:650}.study-header span{font-size:12px;color:#657b71}.assistant-mark{display:grid;place-items:center;background:#eaf5ef;color:#087f70;width:38px;height:38px;border-radius:12px}.icon-button{display:grid;place-items:center;border:0;background:transparent;padding:7px;border-radius:8px}.study-header .icon-button{margin-left:auto}
.study-navigation{display:flex;justify-content:space-between;align-items:center;padding:10px 22px;color:#698075;font-size:12px}.study-navigation button{display:flex;gap:7px;align-items:center;border:0;background:transparent;color:#087f70}.study-scroll{flex:1;overflow:auto;padding:8px 22px 20px;min-height:100px}.study-context{background:#f4f8f5;border-left:3px solid #9fcaba;padding:14px 16px;border-radius:4px 10px 10px 4px;margin-bottom:20px}.study-context p{white-space:pre-wrap;font-size:14px;max-height:130px;overflow:auto}.study-eyebrow{display:block;font-size:11px;color:#647d6e;margin-bottom:8px}
.study-message{margin:20px 0}.user-question{background:#ecf4f0;padding:12px 16px;border-radius:12px;white-space:pre-wrap}.reply-label{display:flex;align-items:center;gap:7px;color:#087f70;font-size:12px;margin-bottom:14px}.reply-label span{margin-left:auto;color:#6b7b72;font-size:11px}.reply-section{margin:16px 0}.reply-section h3{font-size:14px;font-weight:650;margin-bottom:7px}.reply-section pre,.study-citation pre,.send-preview pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit;font-size:14px;line-height:1.85}.reply-code{font-family:monospace!important;background:#f4f6f5;padding:12px;border-radius:8px;overflow:auto}.study-citation{font-size:12px;color:#167363;padding:6px 0}.study-citation[open]{padding:12px;background:#f7f9f7;border-radius:8px}.study-citation pre{font-size:13px;color:#344c3e;margin:10px 0}.study-citation small,.study-citation a{display:block}.study-citation a{margin-top:8px;text-decoration:underline}
.study-muted{font-size:12px;color:#65796f;line-height:1.75}.study-error{padding:12px;background:#fff2ed;color:#9d4028;border-radius:9px;font-size:13px;margin:8px 0}.study-notice{padding:10px;background:#edf7f1;color:#216b4c;border-radius:9px;font-size:12px;margin:8px 0}.save-note-button{display:flex;align-items:center;gap:6px;padding:8px 10px;color:#087f70;background:#fff;border:1px solid #d9e7df;border-radius:8px;margin-top:12px;font-size:12px}.suggested-questions{display:grid;gap:6px;margin-top:12px}.suggested-questions button{text-align:left;background:#fafcfb;border:1px solid #e3eae5;padding:8px 10px;border-radius:8px;font-size:12px;color:#4f695b}.study-job{background:#f5f8f6;border-radius:10px;padding:12px;font-size:13px}.study-job button{display:inline-flex;gap:5px;align-items:center;margin-top:8px;margin-right:10px;border:0;background:transparent;color:#087f70}.study-stream{padding:12px;margin:10px 0;border-left:2px solid #68a98c;background:#f8fbf9}.study-stream>.study-muted{display:block;margin-bottom:8px}.working-dot{display:inline-block;width:6px;height:6px;background:#087f70;border-radius:50%;margin-right:8px}
.study-composer{padding:14px 20px 18px;border-top:1px solid #e4ece6;background:#fbfdfb;flex-shrink:0;max-height:54%;overflow:auto}.intent-buttons{display:flex;gap:8px;margin-bottom:12px}.intent-buttons button{border:1px solid #e0e9e3;background:white;padding:5px 12px;border-radius:7px;font-size:12px}.intent-buttons .selected{color:#087f70;background:#eaf5ef;border-color:#c5e0d2}.model-choice{display:flex;gap:7px;align-items:center;font-size:12px}.model-choice select{min-width:0;flex:1;border:0;color:#3c6652;background:transparent}.model-choice button{border:0;color:#087f70;background:transparent}.reference-choice{font-size:12px;margin:10px 0;color:#56715f}.reference-choice label,.send-preview label{display:flex;align-items:flex-start;gap:7px;margin:8px 0;line-height:1.7}.reference-choice input[type=checkbox],.reference-choice input[type=radio],.send-preview input{width:auto;flex-shrink:0}.ref-search{display:flex;gap:5px;margin:10px 0}.ref-search input{min-width:0;width:100%;padding:6px;border:1px solid #dce7df;border-radius:6px}.ref-search button,.reference-choice>button{border:0;background:transparent;color:#087f70;flex-shrink:0}
textarea{width:100%;resize:vertical;border:1px solid #d7e4da;border-radius:11px;padding:12px;background:#fff;color:#293b37;font:inherit;font-size:14px;min-height:80px}textarea:focus{outline:2px solid #98c5b3;outline-offset:2px}.composer-actions,.study-actions{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-top:10px}.composer-actions>span{font-size:11px;color:#6b7d70}.study-primary{display:flex;gap:7px;align-items:center;border:0;background:#087f70;color:#fff;padding:10px 14px;border-radius:9px;font-size:13px}.send-preview{font-size:12px;padding:10px 0;max-height:220px;overflow:auto}.send-preview pre{font-size:12px}.history-row{display:flex;border-bottom:1px solid #edf1ee;padding:10px 0;gap:10px}.history-row>button:first-child{flex:1;min-width:0;text-align:left;background:transparent;border:0;overflow-wrap:anywhere;font-size:13px}.history-row small{display:block;color:#698075;margin-top:5px}.study-note{background:#f5f9f5;border:1px solid #dfebe0;border-radius:12px;padding:14px;margin-top:16px}.study-note textarea{margin-top:10px}.study-actions>button:first-child{background:transparent;border:0;color:#65796f}.study-backdrop{display:none}
@media(max-width:1399px){.study-backdrop{display:block;position:fixed;inset:0;background:#1c342c33;z-index:44;backdrop-filter:blur(2px)}.study-assistant{top:20px;bottom:20px;right:20px;box-shadow:0 20px 80px #16362830}}
@media(max-width:759px){.study-assistant{inset:0;width:100%;max-width:100%;height:100dvh;border:0;border-radius:0}.resize-handle{display:none}.study-composer{padding-bottom:max(16px,env(safe-area-inset-bottom));max-height:50%}.study-scroll{padding:8px 18px 20px}.composer-actions>span{display:none}}
@media(prefers-reduced-motion:no-preference){.study-assistant{animation:study-in .18s ease-out}@keyframes study-in{from{opacity:0;transform:translateX(12px)}to{opacity:1;transform:none}}}
</style>
