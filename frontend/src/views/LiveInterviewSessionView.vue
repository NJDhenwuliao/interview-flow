<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, RouterLink, useRoute } from 'vue-router'
import { interviewApi, interviewLabels, type InterviewItem, type InterviewSession, type Plan } from '@/services/interviewApi'
import { ApiError } from '@/services/liveApi'
import { extractionApi, type ModelConfig } from '@/services/extractionApi'
import { useModelConfigUpdates, useModelSettings } from '@/composables/useModelSettings'
import InterviewFeedback from '@/components/InterviewFeedback.vue'
import { useBrowserSpeech } from '@/composables/useBrowserSpeech'
const sid = String(useRoute().params.id), settingsDialog = useModelSettings()
const s = ref<InterviewSession | null>(null), items = ref<InterviewItem[]>([]), plan = ref<Plan | null>(null)
const body = ref(''), savedBody = ref(''), draftVersion = ref(0), draftItem = ref(''), retained = ref('')
const error = ref(''), notice = ref(''), busy = ref(false), saving = ref(false), consent = ref(false), draftConflict = ref(false)
const remoteDraft = ref<{ body: string; row_version: number } | null>(null), models = ref<ModelConfig[]>([]), rebind = ref('')
const dirty = computed(() => body.value !== savedBody.value)
const recoveryMessage = computed(() => ({
  MODEL_OUTPUT_TRUNCATED: '模型达到输出上限，评价未完成。已扩大后续评价预算；当前回答已保留，可主动重试。',
  MODEL_EMPTY_RESPONSE: '模型没有返回正文，请检查当前模型是否支持结构化文字回答。',
  MODEL_RESPONSE_FILTERED: '供应商未返回可用回答，请调整回答内容或更换模型。',
  MODEL_INVALID_RESPONSE: '模型响应协议不符合要求（旧失败记录未保留具体原因）。请检查模型的聊天兼容接口；当前回答已保留。',
  INTERVIEW_MODEL_INVALID: '模型评价未通过结构或证据校验，当前回答已保留。可更换支持 JSON 输出的模型，或跳过本题评价。',
  MODEL_OUTCOME_UNKNOWN: '模型调用结果未知，可能已计费。本应用不会自动重试。',
} as Record<string, string>)[s.value?.error_code || ''] || s.value?.error_code || '当前聊天配置已修改或停用。')
const length = computed(() => Array.from(body.value).length)
const editable = computed(() => s.value?.status === 'waiting_user' && s.value.current_item?.available && !busy.value)
const voiceDisabled = computed(() => !editable.value || draftConflict.value || length.value >= 8000)
const voice = useBrowserSpeech(voiceDisabled, text => {
  const separator = body.value && !/\s$/.test(body.value) ? ' ' : ''
  const remaining = 8000-length.value-Array.from(separator).length
  const points = Array.from(text)
  body.value += separator+points.slice(0, Math.max(0, remaining)).join('')
  inputChanged()
  if (points.length > remaining) { voice.stop(); notice.value = '回答已达到8000字符，已结束语音输入，请编辑后提交。' }
})
watch(() => s.value?.current_item_id, () => voice.cancel(), { flush: 'sync' })
let active = true, fetching = false, timer: ReturnType<typeof setTimeout> | undefined, autosave: ReturnType<typeof setTimeout> | undefined
let generation = 0, saveTask: Promise<void> | null = null
let pending: { signature: string; key: string; payload: Record<string, unknown> } | null = null
watch(() => s.value?.model_available, (available, previous) => { if (available !== previous) consent.value = false })
async function modelList() { const result = await extractionApi.models(); if (active) models.value = result.filter(m => m.enabled) }
useModelConfigUpdates('chat', () => { consent.value = false; void modelList().catch(() => {}) })
async function loadDraft(iid: string) {
  const revision = ++generation
  const d = await interviewApi.draft(sid, iid)
  if (!active || generation !== revision) return
  if (dirty.value) retained.value = body.value
  draftItem.value = iid; body.value = savedBody.value = d.body; draftVersion.value = d.row_version
  draftConflict.value = false; remoteDraft.value = null
}
async function load() {
  if (fetching || busy.value || !active || document.hidden) return
  fetching = true
  try {
    const [session, timeline, coverage] = await Promise.all([interviewApi.detail(sid), interviewApi.items(sid), interviewApi.plan(sid)])
    if (!active) return
    s.value = session; items.value = timeline.items; plan.value = coverage
    if (pending?.signature.startsWith('answer:') && timeline.items.some(i => i.submission_key === pending?.key)) {
      body.value = savedBody.value = ''; draftVersion.value = 0; pending = null; notice.value = '已从服务器确认回答提交成功。'
    }
    const iid = session.current_item_id
    if (iid && iid !== draftItem.value && session.status === 'waiting_user') await loadDraft(iid)
    // Unavailable dependencies must also clear previously displayed feedback.
  } catch (e) {
    if (!active) return
    error.value = e instanceof Error ? e.message : '刷新失败，请稍后重试'
    if (e instanceof ApiError && [401, 404].includes(e.status)) {
      s.value = null; items.value = []; plan.value = null; body.value = savedBody.value = retained.value = ''; active = false
    }
  } finally { fetching = false }
}
async function poll() {
  await load()
  if (active) timer = setTimeout(poll, ['preparing', 'processing'].includes(s.value?.status || '') ? 1500 : 5000)
}
function inputChanged() {
  if (autosave) clearTimeout(autosave)
  autosave = setTimeout(() => { void save() }, 1000)
}
async function save() {
  if (saveTask) { await saveTask; return }
  if (!active || !dirty.value || draftConflict.value || !draftItem.value || length.value > 8000 ||
      !['waiting_user', 'paused'].includes(s.value?.status || '')) return
  const iid = draftItem.value, text = body.value, version = draftVersion.value, revision = generation
  saving.value = true
  saveTask = (async () => {
    try {
      const d = await interviewApi.saveDraft(sid, iid, text, version)
      if (active && revision === generation && draftItem.value === iid) { draftVersion.value = d.row_version; savedBody.value = text }
    } catch (e) {
      if (active && revision === generation) {
        error.value = e instanceof Error ? e.message : '草稿保存未确认'
        if (e instanceof ApiError && ['DRAFT_CONFLICT', 'ITEM_NOT_CURRENT'].includes(e.code)) draftConflict.value = true
      }
    } finally { if (active && revision === generation) saving.value = false }
  })()
  await saveTask; saveTask = null
}
async function inspectConflict() {
  try { const d = await interviewApi.draft(sid, draftItem.value); if (active) remoteDraft.value = d }
  catch (e) { if (active) error.value = String(e) }
}
async function acceptMerge() {
  if (!remoteDraft.value) return
  draftVersion.value = remoteDraft.value.row_version; draftConflict.value = false; remoteDraft.value = null
  await save()
}
function retryKey(signature: string, payload: Record<string, unknown>) {
  if (!pending || pending.signature !== signature) pending = { signature, key: crypto.randomUUID(), payload }
  return pending
}
async function submit() {
  if (!s.value || !body.value.trim() || length.value > 8000 || busy.value || voice.active.value) return
  if (autosave) clearTimeout(autosave)
  busy.value = true
  await save()
  if (!active || !s.value) { busy.value = false; return }
  const iid = draftItem.value, text = body.value
  const retry = retryKey('answer:'+iid+':'+text, { row_version: s.value.row_version, body: text })
  error.value = ''
  try {
    const result = await interviewApi.answer(sid, iid, retry.payload, retry.key)
    if (!active) return
    s.value = result; pending = null; body.value = savedBody.value = ''; draftVersion.value = 0; notice.value = '回答已正式提交，正在分析。'
  } catch (e) {
    if (active) {
      error.value = e instanceof Error ? e.message : '提交结果未知；文字和原请求标识已保留，可重试'
      if (e instanceof ApiError && e.status === 409) pending = null
    }
  } finally { if (active) { busy.value = false; await load() } }
}
async function action(kind: string) {
  if (!s.value || busy.value) return
  if (kind === 'finish' && !confirm('结束本次训练？尚未正式提交的草稿不会进入复盘。')) return
  if (autosave) clearTimeout(autosave)
  busy.value = true
  if (kind === 'pause') await save()
  if (!active || !s.value) { busy.value = false; return }
  const values: Record<string, unknown> = { row_version: s.value.row_version, consent: consent.value }
  if (kind === 'confirm-plan') values.plan_hash = s.value.plan_hash
  if (kind === 'rebind-model') {
    const m = models.value.find(x => x.id === rebind.value)
    if (!m) { busy.value = false; return }
    values.model_config_id = m.id; values.model_config_version = m.row_version
  }
  const signature = kind+':'+JSON.stringify({ consent: values.consent, model: values.model_config_id, plan: values.plan_hash })
  const retry = retryKey(signature, values)
  busy.value = true; error.value = ''
  try {
    const result = await interviewApi.action(sid, kind, retry.payload, retry.key)
    if (active) { s.value = result; pending = null; consent.value = false }
  } catch (e) {
    if (active) { error.value = e instanceof Error ? e.message : '操作未确认'; if (e instanceof ApiError && e.status === 409) pending = null }
  } finally { if (active) { busy.value = false; await load() } }
}
async function skip() {
  if (!s.value?.current_item_id || busy.value || !confirm('跳过本题？当前草稿不会成为正式回答。')) return
  if (autosave) clearTimeout(autosave)
  const iid = s.value.current_item_id
  const retry = retryKey('skip:'+iid, { row_version: s.value.row_version })
  busy.value = true
  try { const result = await interviewApi.action(sid, `items/${iid}/skip`, retry.payload, retry.key); if (active) { s.value = result; body.value = savedBody.value = ''; pending = null } }
  catch (e) { if (active) error.value = String(e) }
  finally { if (active) { busy.value = false; await load() } }
}
function unload(e: BeforeUnloadEvent) { if (dirty.value || busy.value) { e.preventDefault(); e.returnValue = '' } }
onBeforeRouteLeave(to => to.path === '/login' || (!busy.value && (!dirty.value || confirm('草稿尚未确认保存，离开可能丢失当前文字，是否继续？'))))
onMounted(() => { window.addEventListener('beforeunload', unload); void poll(); void modelList().catch(() => {}) })
onBeforeUnmount(() => { active = false; generation++; clearTimeout(timer); clearTimeout(autosave); window.removeEventListener('beforeunload', unload) })
</script>
<template>
  <div class="page interview-session">
    <RouterLink to="/training" class="back-link">← 训练记录</RouterLink>
    <p v-if="error" class="error-text" role="alert">{{ error }} <button class="button secondary" :disabled="busy" @click="load">刷新状态</button></p>
    <template v-if="s">
      <div class="page-title"><div><div class="eyebrow">{{ s.mode === 'training' ? 'TRAINING' : 'QUIZ' }} · QUESTION BANK TRAINING</div><h1>{{ s.settings.target.role }}</h1><p>{{ s.settings.target.company || '通用岗位练习' }} · {{ s.mode === 'training' ? '每组结束后反馈' : '结束后统一复盘' }}</p></div><span class="tag green">{{ interviewLabels[s.status] }}</span></div>
      <div class="session-layout">
        <div class="main-column">
          <section v-if="s.status === 'draft'" class="panel consent"><h2>确认本次训练外发</h2><p>将所选题干、本次岗位及要求、创建训练时保存的个人技术栈/工作/实习/项目/开源经历摘要、正式回答、同题必要历史与技术片段发送到所选聊天模型。年龄不发送。个人信息后续修改会在新训练中使用。混合检索会将题干发送到 Embedding 服务。草稿只保存在本应用。</p><p>最多 {{ s.maximum_chat_calls }} 次聊天调用，主动重试另限2次；实际价格未知，请以供应商账单为准。</p><label><input v-model="consent" type="checkbox" /> 我确认上述外发范围，并知悉第三方模型可能计费</label><div class="form-actions"><button class="button primary" :disabled="busy || !consent || !s.model_available" @click="action('prepare')">准备训练题目</button></div></section>
          <section v-if="s.status === 'awaiting_confirmation'" class="panel"><h2>本次覆盖计划</h2><p class="muted">确认这组题目后开始训练。题目均来自当前训练范围。</p><ol class="plan"><li v-for="p in plan?.items" :key="p.ordinal"><strong>{{ p.title || `主题 ${p.ordinal}` }}</strong><span>{{ p.depth === 'tradeoffs' ? '工程取舍' : p.depth === 'principles' ? '原理理解' : '基础概念' }}</span><small v-if="p.reason">{{ p.reason }}</small></li></ol><button class="button primary" :disabled="busy" @click="action('confirm-plan')">开始这组训练</button></section>
          <section v-if="['preparing', 'processing'].includes(s.status)" class="progress panel" role="status"><span class="pulse" /><div><strong>{{ s.status === 'preparing' ? '正在制定覆盖计划' : '正在检查资料、分析回答与准备下一题' }}</strong><p>你可以离开后再恢复。长时间排队时请检查答案 Worker 是否运行。</p></div></section>
          <article v-for="item in items" :key="item.id" class="panel turn"><div class="turn-title"><span class="tag">{{ item.kind === 'main' ? '主问题' : '追问' }} {{ item.sequence_no }}</span><span v-if="item.status === 'skipped'" class="muted">已跳过</span></div><h2>{{ item.available ? item.prompt_text : '题目来源已失效，内容已隐藏' }}</h2><div v-if="item.body" class="answer"><div class="eyebrow">YOUR ANSWER</div><p>{{ item.body }}</p></div><template v-for="evaluation in item.evaluations" :key="evaluation.id"><InterviewFeedback :assessments="evaluation.assessments" :body="item.body" :evaluation="evaluation" /><p v-if="evaluation.limitations" class="muted">{{ evaluation.limitations }}</p></template></article>
          <section v-if="s.status === 'waiting_user' || s.status === 'paused'" class="panel composer">
            <div class="voice-toolbar">
              <button v-if="voice.supported" type="button" class="button secondary" :disabled="voiceDisabled && !voice.active.value" :aria-pressed="voice.active.value" @click="voice.active.value ? voice.stop() : voice.start()">
                {{ voice.state.value === 'starting' ? '正在请求麦克风… · 点击取消' : voice.state.value === 'stopping' ? '正在结束识别…' : voice.active.value ? '■ 结束语音输入' : '🎙 开始语音输入' }}
              </button>
              <span v-else class="muted">当前浏览器不支持语音输入，请使用支持语音识别的 Chrome / Edge，在 localhost 或 HTTPS 页面打开。</span>
              <span v-if="voice.active.value" class="voice-listening" role="status">{{ voice.state.value === 'listening' ? '正在聆听…' : '语音服务处理中…' }}</span>
            </div>
            <p v-if="voice.supported" class="voice-hint">中文语音会转成可编辑文字，结束并核对后再提交。识别由浏览器提供，可能使用其在线语音服务；本应用不保存录音。</p>
            <p v-if="voice.interim.value" class="voice-interim" role="status">正在识别：{{ voice.interim.value }}</p>
            <p v-if="voice.error.value" class="error-text" role="alert">{{ voice.error.value }}</p>
            <p v-if="voice.notice.value" class="muted" role="status">{{ voice.notice.value }}</p>
            <label class="field"><span>你的回答</span><textarea v-model="body" :disabled="!editable" rows="8" placeholder="先解释核心思路，再补充适用条件和工程取舍…" @input="inputChanged" @keydown.ctrl.enter.prevent="submit" /></label>
            <div class="compose-info"><span>{{ length }} / 8000 字符</span><span role="status">{{ draftConflict ? '草稿冲突 · 当前文字已保留' : saving ? '正在保存草稿…' : dirty ? '尚未确认保存' : '草稿已保存（保留7天）' }}</span></div>
            <template v-if="draftConflict"><button class="button secondary" @click="inspectConflict">查看服务器草稿并合并</button><div v-if="remoteDraft" class="answer"><pre>{{ remoteDraft.body }}</pre><p>上方是另一页面保存的文字。请在输入框中手动合并后确认。</p><button class="button secondary" @click="acceptMerge">以当前输入框文字保存合并稿</button></div></template>
            <div class="form-actions"><button class="button secondary" :disabled="!editable || saving" @click="skip">跳过本题</button><button class="button secondary" :disabled="busy || saving || draftConflict || !dirty" @click="save">保存草稿</button><button class="button primary" :disabled="!editable || saving || !body.trim() || length > 8000 || voice.active.value" @click="submit">{{ voice.active.value ? '请先结束语音输入' : '正式提交 · Ctrl+Enter' }}</button></div>
          </section>
          <p v-if="notice" class="notice" role="status">{{ notice }}</p><details v-if="retained" class="panel"><summary>上题未确认保存的文字已保留，可复制</summary><pre>{{ retained }}</pre></details>
          <section v-if="s.status === 'blocked' || !s.model_available" class="panel recovery"><h2>需要处理后继续</h2><p>{{ recoveryMessage }}</p><button class="button secondary" @click="settingsDialog">打开模型设置</button><label class="field"><span>重新绑定聊天配置（历史记录保留）</span><select v-model="rebind"><option value="">请选择</option><option v-for="m in models" :key="m.id" :value="m.id">{{ m.name }} · {{ m.model }}</option></select></label><label><input v-model="consent" type="checkbox" /> 确认后续内容外发及主动重试可能再次计费</label><div class="form-actions"><button v-if="['paused','blocked'].includes(s.status)" class="button secondary" :disabled="busy || !rebind || !consent" @click="action('rebind-model')">确认模型绑定</button><button v-if="s.status === 'blocked'" class="button primary" :disabled="busy || !consent || s.retry_count >= 2" @click="action('retry')">主动重试（剩余 {{ 2 - s.retry_count }} 次）</button><button v-if="s.blocked_stage === 'evaluation'" class="button secondary" :disabled="busy" @click="action('continue-without-evaluation')">保留回答，不评价继续</button></div></section>
          <section v-if="s.status === 'completed'" class="panel"><h2>本次训练已结束</h2><p>复盘单独生成；即使汇总失败，已保存的回答和逐题评价仍可查看。</p><RouterLink :to="`/training/${sid}/report`" class="button primary">查看本次复盘</RouterLink></section>
        </div>
        <aside class="panel interview-sidebar"><h2>本次练习</h2><dl><dt>主问题上限</dt><dd>{{ s.question_limit }}</dd><dt>每题追问</dt><dd>最多 {{ s.followup_limit }} 次</dd><dt>聊天调用</dt><dd>{{ s.call_count }} / {{ s.maximum_chat_calls }}</dd><dt>时间上限</dt><dd>{{ s.settings.minutes }} 分钟</dd><dt>评价方式</dt><dd>{{ s.policy_version === 'training_policy_v1' ? '十分制 · 综合分与改进反馈' : '历史四级评价' }}</dd></dl><p class="muted">参考资料可选；无资料时按模型知识评价。综合分低于8分时提供具体不足与改进答案，AI评价仅供学习参考。</p><div class="side-actions"><button v-if="['preparing','processing','waiting_user','awaiting_confirmation'].includes(s.status)" class="button secondary" :disabled="busy" @click="action('pause')">暂停训练</button><button v-if="s.status === 'paused'" class="button primary" :disabled="busy || !s.model_available" @click="action('resume')">恢复训练</button><button v-if="!['completed','cancelled'].includes(s.status)" class="button secondary" :disabled="busy" @click="action('finish')">结束并复盘</button></div></aside>
      </div>
    </template>
  </div>
</template>
<style scoped>
.voice-toolbar{display:flex;gap:14px;align-items:center;flex-wrap:wrap;margin-bottom:12px}.voice-listening{font-size:13px;color:#087f70}.voice-hint{font-size:12px;color:var(--muted);margin-bottom:16px}.voice-interim{border-left:3px solid #6fa88d;background:#f0f7f2;padding:10px 14px;color:#536f60;font-size:14px}
.main-column{min-width:0}.form-actions{flex-wrap:wrap}.page-title{flex-wrap:wrap}.page-title>div{min-width:0}.eyebrow{overflow-wrap:anywhere}
.back-link{display:inline-block;margin-bottom:22px}.session-layout{display:grid;grid-template-columns:minmax(0,1fr) 270px;gap:24px;align-items:start}.panel{background:white;border:1px solid var(--line);border-radius:14px;padding:24px;margin-bottom:20px;min-width:0}.panel h2{font-size:19px;line-height:1.7;margin:0 0 16px;overflow-wrap:anywhere}.panel p{line-height:1.8}.interview-sidebar{position:sticky;top:90px}.interview-sidebar dl{display:grid;grid-template-columns:1fr auto;gap:16px;font-size:13px}.interview-sidebar dt{color:var(--muted)}.interview-sidebar dd{margin:0}.side-actions{display:flex;flex-direction:column;gap:12px;margin-top:24px}.answer{background:#f5f7f5;border-radius:10px;padding:18px;margin-top:20px}.answer p,pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit;line-height:1.8}.turn-title,.compose-info{display:flex;justify-content:space-between;gap:12px;margin-bottom:16px}.compose-info{font-size:12px;color:var(--muted);flex-wrap:wrap}.composer textarea{min-height:200px;resize:vertical}.progress{display:flex;gap:16px;align-items:start;background:#f4f8f5}.pulse{width:12px;height:12px;border-radius:50%;background:#5b9d75;flex-shrink:0;margin-top:6px;animation:breathe 2s infinite}.progress p{font-size:13px;color:var(--muted)}.plan{padding-left:22px}.plan li{padding:12px 0}.plan span,.plan small{display:block;margin-top:8px;color:var(--muted)}@keyframes breathe{50%{opacity:.3}}@media(prefers-reduced-motion:reduce){.pulse{animation:none}}@media(max-width:900px){.session-layout{grid-template-columns:1fr}.interview-sidebar{position:static;grid-row:1}.interview-sidebar dl{grid-template-columns:1fr auto 1fr auto}.side-actions{flex-direction:row;flex-wrap:wrap}}@media(max-width:550px){.interview-sidebar dl{grid-template-columns:1fr auto}.panel{padding:18px}}
</style>
