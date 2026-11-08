<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { interviewApi, type InterviewReport, type InterviewItem, type InterviewSession } from '@/services/interviewApi'
import ReviewDelayPicker from '@/components/ReviewDelayPicker.vue'
import InterviewFeedback from '@/components/InterviewFeedback.vue'
import QuestionLearningPanel from '@/components/QuestionLearningPanel.vue'
import { learningApi } from '@/services/learningApi'
import { useLearningCommand, learningChanged } from '@/composables/useLearning'
import { ApiError } from '@/services/liveApi'
import { extractionApi, type ModelConfig } from '@/services/extractionApi'
import { useModelConfigUpdates, useModelSettings } from '@/composables/useModelSettings'
const sid = String(useRoute().params.id)
const report = ref<InterviewReport | null>(null), items = ref<InterviewItem[]>([]), s = ref<InterviewSession | null>(null)
const error = ref(''), busy = ref(false), consent = ref(false)
const selected = ref<string[]>([]), learningNotice = ref(''), reviewDate = ref<string | null>(null), autoContinue = ref(true)
const validReviewDate = ref(true)
const { busy: learningBusy, error: learningError, run: learningRun } = useLearningCommand()
async function addReviews(ids: string[]) {
  if (!validReviewDate.value) { learningError.value = '请填写 1–365 之间的整数天数'; return }
  const body={items:ids.map(item_id=>({item_id})),date:reviewDate.value||null,auto_continue:autoContinue.value}
  const r=await learningRun([sid,body],key=>learningApi.fromInterview(sid,body,key))
  if(r){learningChanged();learningNotice.value=`已保留或新增 ${r.items.length} 道题的复习安排；已存在任务不会重排。`}
}
function toggleItem(item: InterviewItem) {
  if (!item.question_id || !item.available) return
  if (selected.value.includes(item.id)) selected.value = selected.value.filter(id => id !== item.id)
  else if (selected.value.length < 10) selected.value = [...selected.value, item.id]
}
const models = ref<ModelConfig[]>([]), rebind = ref(''), settingsDialog = useModelSettings()
let active = true, timer: ReturnType<typeof setTimeout> | undefined, fetching = false
let retry: { key: string; row_version: number } | null = null
let binding: { key: string; row_version: number; model_config_id: string; model_config_version: number } | null = null
async function modelList() {
  const result = await extractionApi.models()
  if (active) models.value = result.filter(m => m.enabled)
}
useModelConfigUpdates('chat', () => { consent.value = false; void modelList().catch(() => {}) })
async function rebindModel() {
  const model = models.value.find(m => m.id === rebind.value)
  if (!s.value || busy.value || !consent.value || !model) return
  if (!binding || binding.model_config_id !== model.id || binding.model_config_version !== model.row_version) {
    binding = { key: crypto.randomUUID(), row_version: s.value.row_version,
      model_config_id: model.id, model_config_version: model.row_version }
  }
  const { key, ...payload } = binding
  busy.value = true
  try {
    const result = await interviewApi.action(sid, 'rebind-model', { ...payload, consent: true }, key)
    if (active) { s.value = result; binding = null; retry = null; consent.value = false }
  } catch (e) {
    if (active) { error.value = String(e); if (e instanceof ApiError && e.status === 409) binding = null }
  } finally { if (active) { busy.value = false; await load() } }
}
async function load() {
  if (fetching || busy.value || !active || document.hidden) return
  fetching = true
  try {
    const [r, i, session] = await Promise.all([interviewApi.report(sid), interviewApi.items(sid), interviewApi.detail(sid)])
    if (active) { report.value = r; items.value = i.items; s.value = session }
  } catch (e) {
    if (active) {
      error.value = e instanceof Error ? e.message : '复盘读取失败'
      if (e instanceof ApiError && [401,404].includes(e.status)) { report.value = null; items.value = []; s.value = null; active = false }
    }
  } finally { fetching = false }
}
async function poll() { await load(); if (active) timer = setTimeout(poll, ['queued','running'].includes(report.value?.status || '') ? 1500 : 10000) }
async function retryReport() {
  if (!s.value || busy.value || !consent.value) return
  retry ||= { key: crypto.randomUUID(), row_version: s.value.row_version }
  busy.value = true
  try { await interviewApi.action(sid, 'report/retry', { row_version: retry.row_version, consent: true }, retry.key); if (active) { retry = null; consent.value = false } }
  catch (e) { if (active) { error.value = String(e); if (e instanceof ApiError && e.status === 409) retry = null } }
  finally { if (active) { busy.value = false; await load() } }
}
onMounted(() => { void poll(); void modelList().catch(() => {}) }); onBeforeUnmount(() => { active = false; clearTimeout(timer) })
</script>
<template>
  <div class="page report">
    <RouterLink to="/training" class="back-link">← 训练记录</RouterLink>
    <div class="page-title"><div><div class="eyebrow">REFLECT · PRACTICE · IMPROVE</div><h1>本次训练复盘</h1><p>{{ s?.settings.target.role }} · {{ s?.settings.target.company || '通用岗位练习' }}</p></div><RouterLink to="/training/new" class="button primary">再练一次</RouterLink></div>
    <p v-if="error" class="error-text" role="alert">{{ error }} <button class="button secondary" @click="load">刷新</button></p>
    <template v-if="report">
      <div class="facts"><article><strong>{{ report.facts.main_questions }}</strong><span>已问主问题</span></article><article><strong>{{ report.facts.followups }}</strong><span>实际追问</span></article><article><strong>{{ report.facts.answered }}</strong><span>正式回答</span></article><article><strong>{{ report.facts.skipped }}</strong><span>跳过问题</span></article></div>
      <section class="panel"><h2>优先改进建议</h2><p v-if="['queued','running'].includes(report.status)" role="status">复盘汇总正在生成，已保存的问答和评价可先查看。</p><template v-else-if="report.report?.result"><ol class="suggestions"><li v-for="(suggestion, index) in report.report.result.suggestions" :key="index"><p>{{ suggestion.text }}</p><a v-for="id in suggestion.assessment_ids" :key="id" :href="'#assessment-'+id">查看对应评价依据 →</a></li></ol><p class="muted">{{ report.report.result.limitations }}</p></template><p v-else class="muted">{{ report.status === 'failed' ? '汇总生成失败，事实摘要和逐题记录已保留。' : '没有足够有效评价生成综合建议，以下展示实际问答记录。' }}</p>
        <div v-if="report.status === 'failed'"><p class="error-text">{{ report.error_code }}</p>
          <template v-if="!s?.model_available"><button class="button secondary" @click="settingsDialog">打开模型设置</button><label class="field"><span>选择新的复盘聊天配置</span><select v-model="rebind"><option value="">请选择</option><option v-for="m in models" :key="m.id" :value="m.id">{{ m.name }} · {{ m.model }}</option></select></label></template>
          <label><input v-model="consent" type="checkbox" /> 确认仅重新汇总本次已有评价，可能再次计费</label><div class="form-actions"><button v-if="!s?.model_available" class="button secondary" :disabled="busy || !consent || !rebind" @click="rebindModel">确认复盘模型绑定</button><button class="button secondary" :disabled="busy || !consent || !s?.model_available || (s?.retry_count || 0) >= 2" @click="retryReport">重试复盘汇总</button></div></div>
      </section>
      <div class="section-title"><h2>逐题回顾</h2><span class="muted">AI 练习评价 · 未人工校准</span></div>
      <div v-if="s?.status==='completed'" class="form-actions"><button class="button secondary" :disabled="!selected.length||learningBusy" @click="addReviews(selected)">将所选题加入复习（{{selected.length}}/10）</button><RouterLink to="/learning">查看学习中心 →</RouterLink></div>
      <div v-if="s?.status==='completed'" class="form-actions"><ReviewDelayPicker v-model="reviewDate" v-model:valid="validReviewDate" /><label><input v-model="autoContinue" type="checkbox" /> 每次完成后按规则安排下一次</label></div>
      <p v-if="learningError||learningNotice" role="status">{{learningError||learningNotice}}</p>
      <article v-for="item in items" :key="item.id" class="panel"><div class="tag-row"><label v-if="item.question_id && item.available"><input type="checkbox" :checked="selected.includes(item.id)" :disabled="selected.length>=10&&!selected.includes(item.id)" @change="toggleItem(item)" />加入复习</label><span class="tag">{{ item.kind === 'main' ? '主问题' : '追问' }} {{ item.sequence_no }}</span><RouterLink v-if="item.question_id && item.available" :to="'/explore/questions/'+item.question_id">回题库学习 →</RouterLink></div><h2>{{ item.available ? item.prompt_text : '题目来源已失效，内容已隐藏' }}</h2><details v-if="item.body"><summary>查看我的正式回答</summary><pre>{{ item.body }}</pre></details><p v-else class="muted">本题没有正式回答，不计为0分。</p><template v-for="e in item.evaluations" :key="e.id"><InterviewFeedback :assessments="e.assessments" :body="item.body" :evaluation="e" /><p v-if="e.limitations" class="muted">{{ e.limitations }}</p></template><p v-if="!item.evaluations?.length" class="muted">没有可展示的有效评价；可能未评价或依赖资料已失效。</p>
        <template v-if="s?.status==='completed' && item.available && item.question_id"><div class="form-actions"><button class="button secondary" :disabled="learningBusy" @click="addReviews([item.id])">从本次复盘加入复习</button><RouterLink :to="{path:'/training/new',query:{question_id:item.question_id}}" class="button secondary">单题再练</RouterLink></div><QuestionLearningPanel v-if="item.kind==='main'" :question-id="item.question_id" /></template>
      </article>
      <section class="panel usage"><h2>用量与局限</h2><p>{{ report.usage.attempts }} 次调用尝试 · {{ report.usage.known_tokens }} 个已知 Token · {{ report.usage.unknown_attempts }} 次结果未知 · {{ report.usage.unreported_usage }} 次未报告用量</p><p>费用未知，请以供应商账单为准。无资料时评分可依据模型知识，尚未独立核验；AI评价不是录取概率或长期能力判断。</p></section>
    </template>
  </div>
</template>
<style scoped>
.form-actions{flex-wrap:wrap}.page-title{flex-wrap:wrap}
.back-link{display:inline-block;margin-bottom:22px}.panel{background:white;border:1px solid var(--line);border-radius:14px;padding:26px;margin:22px 0}.panel h2{font-size:19px;line-height:1.7;overflow-wrap:anywhere}.panel p{line-height:1.8;overflow-wrap:anywhere}.facts{display:grid;grid-template-columns:repeat(4,1fr);gap:18px}.facts article{background:#f1f7f3;border:1px solid #dfeae2;border-radius:12px;padding:24px}.facts strong{display:block;font-size:32px;font-weight:650;color:#2d7950;margin-bottom:8px}.facts span{font-size:13px;color:var(--muted)}.suggestions{padding-left:22px}.suggestions li{padding:8px 0}.suggestions a{display:inline-block;font-size:13px;margin-right:16px}.panel details{margin:20px 0}.panel summary{cursor:pointer;color:#367b56}.panel pre{white-space:pre-wrap;font:inherit;line-height:1.8;overflow-wrap:anywhere;background:#f6f8f6;padding:18px;border-radius:10px}.usage{color:var(--muted);font-size:13px}@media(max-width:650px){.facts{grid-template-columns:repeat(2,1fr)}.panel{padding:20px}}
</style>
