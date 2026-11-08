<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { onBeforeRouteLeave, RouterLink, useRoute, useRouter } from 'vue-router'
import ExperienceInput from '@/components/ExperienceInput.vue'
import { interviewApi, type InterviewSettings, type ScopePreview } from '@/services/interviewApi'
import { extractionApi, type ModelConfig } from '@/services/extractionApi'
import { answerApi, type ReferenceSummary } from '@/services/answerApi'
import { libraryApi, parseLibraryQuery, libraryQuery, employments, recruitments, kinds, type Term } from '@/services/libraryApi'
import { retrievalApi, type EmbeddingConfig } from '@/services/retrievalApi'
import { useModelConfigUpdates, useModelSettings } from '@/composables/useModelSettings'
const route = useRoute(), router = useRouter(), settingsDialog = useModelSettings()
const selectedQuestions = typeof route.query.question_ids === 'string' ? route.query.question_ids.split(',') : []
const models = ref<ModelConfig[]>([]), embeddings = ref<EmbeddingConfig[]>([]), refs = ref<ReferenceSummary[]>([]), terms = ref<Term[]>([])
const selectedRefs = ref<string[]>([]), model = ref(''), embedding = ref(''), strategy = ref<'keyword' | 'hybrid'>('keyword')
const filters = reactive(parseLibraryQuery(route.query).filters)
filters.topic = ''
const form = reactive({ role: '题库训练', company: '', employment: 'unknown', recruitment: 'unknown', required: null as number | null,
  experience: null as number | null, description: '', salary: '', topics: '', mode: 'training' as 'simulation' | 'training',
  count: typeof route.query.question_id === 'string' ? 1 : Math.min(10,selectedQuestions.length) || 6, followups: 2, minutes: 30, automatic: true, demo: true, fallback: false })
const busy = ref(false), error = ref(''), preview = ref<ScopePreview | null>(null), edited = ref(false), refsMore = ref(false)
let active = true, generation = 0, refPage = 1, retry: { signature: string; key: string } | null = null
const scope = computed(() => ({
  filters: Object.fromEntries(Object.entries(libraryQuery(filters)).filter(([k]) => k !== 'page').map(([k, v]) => [k, k === 'demo' ? v === 'true' : v])),
  question_id: typeof route.query.question_id === 'string' ? route.query.question_id : null,
  ...(selectedQuestions.length ? { question_ids: selectedQuestions } : {}),
  include_automatic: form.automatic, include_demo: form.demo,
}))
const previewBody = computed(() => ({ scope: scope.value, reference_ids: selectedRefs.value, strategy: strategy.value,
  embedding_config_id: strategy.value === 'hybrid' ? embedding.value || null : null,
  embedding_config_version: strategy.value === 'hybrid' ? embeddings.value.find(e => e.id === embedding.value)?.row_version || null : null }))
watch([previewBody, () => form], () => { preview.value = null; generation++; edited.value = true }, { deep: true })
async function configs() {
  const [m, e] = await Promise.all([extractionApi.models(), retrievalApi.configs()])
  if (!active) return
  models.value = m.filter(x => x.enabled); embeddings.value = e.filter(x => x.enabled)
  model.value = models.value.find(x => x.is_default)?.id || models.value[0]?.id || ''
  embedding.value = embeddings.value.find(x => x.is_default)?.id || ''
  preview.value = null; generation++
}
useModelConfigUpdates('chat', () => { void configs().catch(e => { if (active) error.value = String(e) }) })
useModelConfigUpdates('embedding', () => { void configs().catch(e => { if (active) error.value = String(e) }) })
async function loadRefs() {
  const r = await answerApi.references(refPage)
  if (active) { refs.value.push(...r.items); refsMore.value = r.has_more }
}
onMounted(async () => {
  try { const [, t] = await Promise.all([configs(), libraryApi.terms(), loadRefs()]); if (active) { terms.value = t; edited.value = false } }
  catch (e) { if (active) error.value = e instanceof Error ? e.message : '加载配置失败' }
})
onBeforeUnmount(() => { active = false; generation++ })
onBeforeRouteLeave(to => to.path === '/login' || !edited.value || confirm('离开将丢弃当前训练设置，是否继续？'))
async function check() {
  const revision = generation
  busy.value = true; error.value = ''
  try { const value = await interviewApi.preview(previewBody.value); if (active && revision === generation) preview.value = value }
  catch (e) { if (active) error.value = e instanceof Error ? e.message : '范围检查失败' }
  finally { if (active) busy.value = false }
}
async function create() {
  if (!preview.value) await check()
  if (!preview.value) return
  if (preview.value.candidate_count < 1) { error.value = '当前筛选下没有可用题目，请放宽范围或包含自动整理 / 演示来源'; return }
  form.count = Math.min(form.count, preview.value.candidate_count)
  await nextTick()
  if (!preview.value) await check()
  if (!preview.value) return
  const m = models.value.find(x => x.id === model.value)
  if (!m) { error.value = '请选择可用聊天配置'; return }
  const body: InterviewSettings = {
    ...previewBody.value, target: { role: form.role.trim(), company: form.company, employment: form.employment,
      recruitment: form.recruitment, required_experience_months: form.required === null || String(form.required) === '' ? null : Number(form.required),
      candidate_experience_months: form.experience === null || String(form.experience) === '' ? null : Number(form.experience),
      description: form.description, salary_context: form.salary, topics: form.topics.split(/[,，]/).map(x => x.trim()).filter(Boolean) },
    mode: form.mode, question_limit: form.count, followup_limit: form.followups, minutes: form.minutes,
    allow_keyword_fallback: form.fallback, model_config_id: m.id, model_config_version: m.row_version, scope_hash: preview.value.scope_hash,
  }
  const signature = JSON.stringify(body)
  if (retry?.signature !== signature) retry = { signature, key: crypto.randomUUID() }
  busy.value = true; error.value = ''
  try { const s = await interviewApi.create(body, retry.key); if (active) { edited.value = false; await router.push('/training/'+s.id) } }
  catch (e) { if (active) error.value = e instanceof Error ? e.message : '创建失败，请保留设置重试' }
  finally { if (active) busy.value = false }
}
</script>
<template>
  <div class="page setup">
    <RouterLink to="/training" class="back-link">← 训练记录</RouterLink>
    <div class="page-title"><div><div class="eyebrow">DESIGN YOUR PRACTICE</div><h1>创建题库训练</h1><p>从题库选择范围，按题作答、接受追问和反馈。选题按规则完成，不调用模型。</p></div></div>
    <form @submit.prevent="create">
      <fieldset :disabled="busy">
        <section class="panel"><div class="panel-heading"><span class="step">01</span><div><h2>本次题库范围</h2><p>同一条面经来源须同时满足筛选条件。默认包含个人题库可见的全部来源，可按需收窄。最多从最近200道候选题中选题。</p></div></div>
          <p v-if="scope.question_id" class="notice">从指定题目开始单题练习，可在来源策略中显式纳入自动整理或演示材料。</p>
          <p v-if="selectedQuestions.length" class="notice">严格限定在所选 {{selectedQuestions.length}} 道题内。来源许可仍需满足，可减少主问题数，不会扩大到全题库。</p>
          <div v-else class="grid"><label class="field"><span>严格限定公司</span><select v-model="filters.company_id"><option value="">全部公司</option><option v-for="t in terms.filter(t => t.kind === 'company')" :key="t.id" :value="t.id">{{ t.name }}</option></select></label><label class="field"><span>岗位分类</span><select v-model="filters.role_id"><option value="">全部岗位</option><option v-for="t in terms.filter(t => t.kind === 'role')" :key="t.id" :value="t.id">{{ t.name }}</option></select></label><label class="field"><span>题型</span><select v-model="filters.kind"><option value="">全部</option><option v-for="(label, key) in kinds" :key="key" :value="key">{{ label }}</option></select></label></div>
          <div class="checks"><label><input v-model="form.automatic" type="checkbox" /> 包含 AI 自动整理的来源</label><label><input v-model="form.demo" type="checkbox" /> 包含演示 / 自编材料</label></div>
        </section>
        <section class="panel"><div class="panel-heading"><span class="step">02</span><div><h2>练习方式与边界</h2><p>每个主题最多两次追问；你可以随时暂停或结束。</p></div></div>
          <div class="mode-grid"><label :class="{ selected: form.mode === 'simulation' }"><input v-model="form.mode" type="radio" value="simulation" /><strong>集中测验</strong><p>作答期间隐藏评分，结束后统一复盘。</p></label><label :class="{ selected: form.mode === 'training' }"><input v-model="form.mode" type="radio" value="training" /><strong>逐题反馈</strong><p>完成每组主问题及追问后查看反馈。</p></label></div>
          <div class="grid"><label class="field"><span>主问题数（1–10）</span><input v-model.number="form.count" :readonly="!!scope.question_id" type="number" min="1" max="10" required /></label><label class="field"><span>每题追问上限（0–2）</span><input v-model.number="form.followups" type="number" min="0" max="2" required /></label><label class="field"><span>练习时间上限（分钟）</span><input v-model.number="form.minutes" type="number" min="5" max="90" required /></label></div>
        </section>
        <details class="panel" open><summary>本次求职岗位与岗位要求（可选）</summary><div class="panel-heading"><span class="step">03</span><div><h2>求职目标</h2><p>结合右上角“个人信息”中已保存的技术栈、工作、实习、项目和开源经历，生成针对性评价与改进答案。公司背景不自动限制题库范围。</p></div></div>
          <div class="grid"><label class="field"><span>训练名称 / 岗位</span><input v-model="form.role" required maxlength="500" placeholder="例如：Agent 开发工程师" /></label><label class="field"><span>目标公司</span><input v-model="form.company" maxlength="500" placeholder="可选，仅作为背景" /></label>
          <label class="field"><span>用工类型</span><select v-model="form.employment"><option v-for="(label, key) in employments" :key="key" :value="key">{{ label }}</option></select></label><label class="field"><span>招聘类型</span><select v-model="form.recruitment"><option v-for="(label, key) in recruitments" :key="key" :value="key">{{ label }}</option></select></label>
          <ExperienceInput v-model="form.required" label="岗位要求经验" @edited="edited = true" /><ExperienceInput v-model="form.experience" label="你的实际经验" @edited="edited = true" /></div>
          <label class="field"><span>岗位要求 / 岗位职责 / 希望侧重</span><textarea v-model="form.description" maxlength="2000" rows="4" placeholder="可以粘贴招聘JD的核心要求，例如：Java/Spring、数据库并发、项目落地，或希望加强的能力" /></label><div class="grid"><label class="field"><span>期望知识点（逗号分隔，最多8个）</span><input v-model="form.topics" maxlength="480" /></label><label class="field"><span>薪资背景（可选）</span><input v-model="form.salary" maxlength="500" placeholder="不以薪资直接决定难度" /></label></div>
        </details>
        <section class="panel"><div class="panel-heading"><span class="step">04</span><div><h2>模型与技术参考</h2><p>参考资料可选；不选也会由AI按自身知识评分。十分制评价，低于8分时给出具体不足与改进答案。</p></div><button type="button" class="button secondary" @click="settingsDialog">模型设置</button></div>
          <p v-if="!model" class="error-text">请先在设置中添加可用模型。</p>
          <div class="reference-list"><label v-for="r in refs" :key="r.id"><input v-model="selectedRefs" type="checkbox" :value="r.id" :disabled="selectedRefs.length >= 10 && !selectedRefs.includes(r.id)" /><span>{{ r.title }} <small class="muted">v{{ r.version_no }}</small></span></label><p v-if="!refs.length" class="muted">尚无技术参考，可以直接练习；AI将依据模型知识评分并标注判断来源。</p><button v-if="refsMore" type="button" class="button secondary" @click="refPage++; loadRefs()">更多参考资料</button></div>
          <label class="field"><span>评价检索方式</span><select v-model="strategy"><option value="keyword">关键词检索 · 无查询 Embedding 费用</option><option value="hybrid">关键词 + 向量 · 需要资料索引与查询费用</option></select></label>
          <template v-if="strategy === 'hybrid'"><p class="active-model"><strong>默认 Embedding</strong><span>{{ embeddings.find(e => e.id === embedding) ? `${embeddings.find(e => e.id === embedding)!.name} · ${embeddings.find(e => e.id === embedding)!.model}` : '尚未设置默认 Embedding' }}</span><button class="button secondary" type="button" @click="settingsDialog">模型设置</button></p><label><input v-model="form.fallback" type="checkbox" /> 允许本次在索引或 Embedding 不可用时明确降级关键词</label></template>
        </section>
        <section class="panel preview"><h2>检查范围并保存</h2><p>本次最多 {{ 1 + form.count * (1 + form.followups) }} 次聊天调用，主动重试另限两次；实际用量与费用由供应商返回和账单确定。</p>
          <button type="button" class="button secondary" @click="check">无费用检查范围</button>
          <div v-if="preview" class="preview-result" role="status"><strong>{{ preview.candidate_count }} 道有效候选题</strong><span>{{ preview.reference_count }} 份参考资料{{ preview.missing_indexes ? ` · ${preview.missing_indexes} 份缺少索引` : '' }}</span><p>{{ preview.topics.join(' · ') || '暂无知识点标签' }}</p></div>
          <p v-if="error" class="error-text" role="alert">{{ error }}</p><div class="form-actions"><RouterLink to="/training" class="button secondary">返回</RouterLink><button class="button primary" :disabled="busy || !model">创建训练</button></div>
        </section>
      </fieldset>
    </form>
  </div>
</template>
<style scoped>
.setup{max-width:1040px}.back-link{display:inline-block;margin-bottom:22px}.panel{background:white;border:1px solid var(--line);padding:28px;border-radius:8px;margin:20px 0}.panel-heading{display:flex;align-items:start;gap:16px;margin-bottom:20px}.panel-heading h2{margin:0;font-size:19px}.panel-heading p,.preview p{color:var(--muted);line-height:1.7}.panel-heading button{margin-left:auto;flex-shrink:0}.step{display:grid;place-items:center;width:36px;height:36px;border-radius:8px;background:#edf6f0;color:#34845c;font-weight:700;flex-shrink:0}.grid,.mode-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}.field{margin:14px 0}.mode-grid>label{padding:20px;border:1px solid var(--line);border-radius:8px;cursor:pointer}.mode-grid .selected{border-color:#3d9369;background:#f3f9f5}.mode-grid strong{margin-left:10px}.mode-grid p{color:var(--muted);line-height:1.7}.checks,.reference-list{display:flex;flex-direction:column;gap:16px;margin:18px 0}.reference-list{max-height:280px;overflow:auto}.reference-list label{display:flex;gap:10px;align-items:center}.preview-result{margin-top:20px;padding:20px;background:#f4f8f5;border-radius:8px}.preview-result strong,.preview-result span{display:block;margin-bottom:8px}.active-model{display:flex;align-items:center;gap:14px;padding:12px;background:#f1f6f2;border-radius:6px}.active-model span{flex:1;color:var(--muted);overflow-wrap:anywhere}fieldset{border:0;padding:0;margin:0;min-width:0}@media(max-width:600px){.grid,.mode-grid{grid-template-columns:1fr}.panel{padding:20px}.panel-heading{flex-wrap:wrap}.active-model{flex-wrap:wrap}}
</style>
