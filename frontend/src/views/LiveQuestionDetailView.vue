<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, RouterLink, useRoute } from 'vue-router'
import { ApiError } from '@/services/liveApi'
import LiveAnswerPanel from '@/components/LiveAnswerPanel.vue'
import QuestionLearningPanel from '@/components/QuestionLearningPanel.vue'
import StudyAssistantPanel from '@/components/study/StudyAssistantPanel.vue'
import StudySelectableText from '@/components/study/StudySelectableText.vue'
const assistant = ref<InstanceType<typeof StudyAssistantPanel> | null>(null)
import { imageUrl } from '@/services/imageApi'
import { employments, kinds, libraryApi, origins, recruitments, type Change, type LibraryQuestion, type QuestionDetail, type QuestionSource, type Term } from '@/services/libraryApi'
const route = useRoute()
const qid = String(route.params.id)
const detail = ref<QuestionDetail | null>(null)
const terms = ref<Term[]>([])
const history = ref<Change[]>([])
const historyPage = ref(1)
const moreHistory = ref(false)
const sourcePage = ref(1)
const candidates = ref<LibraryQuestion[]>([])
const candidatePreview = ref<QuestionDetail | null>(null)
const moreCandidates = ref(false)
const managementLoaded = ref(false), managementBusy = ref(false), managementError = ref('')
const managementOpen = ref(false)
const editing = ref(false)
const classifying = ref<QuestionSource | null>(null)
const editForm = reactive({ title: '', question_kind: 'concept', topics: '', reason: '' })
const classifyForm = reactive({ company_id: '', role_id: '', employment: 'unknown', recruitment: 'unknown', reason: '' })
const termName = ref('')
const termKind = ref<'company' | 'role'>('company')
const busy = ref(false)
const error = ref('')
const notice = ref('')
const conflict = ref(false)
const dirty = computed(() => editing.value || !!classifying.value)
const changeNames: Record<string, string> = { edit: '题目修正', classify: '分类修正', merge: '人工归并' }
let active = true
let retry: { signature: string; key: string } | null = null
const keyFor = (body: unknown) => {
  const signature = JSON.stringify(body)
  if (!retry || retry.signature !== signature) retry = { signature, key: crypto.randomUUID() }
  return retry.key
}
function leave() { return !busy.value && (!dirty.value || confirm('离开将丢弃尚未保存的编辑，是否继续？')) }
onBeforeRouteLeave(to => to.path === '/login' || leave())
onBeforeRouteUpdate(leave)
function unload(e: BeforeUnloadEvent) { if (dirty.value || busy.value) { e.preventDefault(); e.returnValue = '' } }
async function load() {
  const q = await libraryApi.detail(qid, false)
  if (!active) return
  detail.value = q
  managementLoaded.value = false
  if (dirty.value || managementOpen.value) await loadManagement()
}
async function loadManagement() {
  if (managementBusy.value || managementLoaded.value) return
  managementBusy.value = true; managementError.value = ''
  try {
    const [sources, vocabulary, changes, duplicates] = await Promise.all([
      libraryApi.sources(qid), libraryApi.terms(), libraryApi.history(qid), libraryApi.duplicates(qid),
    ])
    if (!active || !detail.value) return
    detail.value.sources = sources.items; detail.value.sources_has_more = sources.has_more
    terms.value = vocabulary; history.value = changes.items
    historyPage.value = 1; moreHistory.value = changes.has_more; sourcePage.value = 1
    candidates.value = duplicates.items; moreCandidates.value = duplicates.has_more
    managementLoaded.value = true
  } catch (e) { if (active) managementError.value = e instanceof Error ? e.message : '来源加载失败，请重试' }
  finally { if (active) managementBusy.value = false }
}
function toggleManagement(e: Event) {
  managementOpen.value = (e.target as HTMLDetailsElement).open
  if (managementOpen.value) void loadManagement()
}
async function run(fn: () => Promise<void>) {
  if (busy.value) return
  busy.value = true; error.value = ''; notice.value = ''
  try { await fn() } catch (e) {
    if (active) { error.value = e instanceof Error ? e.message : '操作未完成'; conflict.value = e instanceof ApiError && e.code === 'VERSION_CONFLICT' }
  } finally { if (active) busy.value = false }
}
function startEdit() {
  if (!detail.value) return
  Object.assign(editForm, { title: detail.value.title, question_kind: detail.value.question_kind, topics: detail.value.topic_labels.join('，'), reason: '' })
  editing.value = true; classifying.value = null; conflict.value = false; retry = null
}
function startClassification(source: QuestionSource) {
  if (dirty.value && !confirm('丢弃当前未保存的修改？')) return
  classifying.value = source; editing.value = false; conflict.value = false; retry = null
  Object.assign(classifyForm, { company_id: source.company_id || '', role_id: source.role_id || '', employment: source.employment, recruitment: source.recruitment, reason: '' })
}
function saveEdit() {
  if (!detail.value) return
  const body = { row_version: detail.value.row_version, title: editForm.title, question_kind: editForm.question_kind,
    topic_labels: editForm.topics.split(/[,，]/).map(t => t.trim()).filter(Boolean), reason: editForm.reason }
  void run(async () => {
    await libraryApi.edit(qid, body, keyFor(['edit', body])); retry = null; editing.value = false
    await load(); notice.value = '标准题新版本已保存；原始提问与证据未改变。'
  })
}
function saveClassification() {
  if (!detail.value || !classifying.value) return
  const body = { row_version: detail.value.row_version, occurrence_id: classifying.value.occurrence_id,
    classification_version: classifying.value.classification_version || 0, ...classifyForm,
    company_id: classifyForm.company_id || null, role_id: classifyForm.role_id || null }
  void run(async () => {
    await libraryApi.classify(qid, body, keyFor(['classify', body])); retry = null; classifying.value = null
    await load(); notice.value = '该来源的分类已追加修正版本。其他来源未被修改。'
  })
}
function createTerm() {
  if (!termName.value.trim()) return
  void run(async () => {
    const value = await libraryApi.createTerm(termKind.value, termName.value.trim())
    terms.value = await libraryApi.terms()
    classifyForm[termKind.value === 'company' ? 'company_id' : 'role_id'] = value.id; termName.value = ''
  })
}
function reloadPreserving() {
  void run(async () => {
    const savedOccurrence = classifying.value?.occurrence_id
    const oldSourcePage = sourcePage.value
    await load()
    if (savedOccurrence) {
      const sourceResult = await libraryApi.sources(qid, oldSourcePage)
      const current = sourceResult.items.find(s => s.occurrence_id === savedOccurrence)
      if (!current) { conflict.value = true; notice.value = '原来源已不可用；草稿保留，但不能提交。'; return }
      classifying.value = current
    }
    conflict.value = false; retry = null; notice.value = '已读取最新状态，草稿仍保留。请先对照服务器题干和来源，再决定是否覆盖。'
  })
}
function preview(candidate: LibraryQuestion) {
  void run(async () => { candidatePreview.value = await libraryApi.detail(candidate.id) })
}
function merge() {
  if (!candidatePreview.value || !detail.value) return
  const sourceId = candidatePreview.value.id
  void run(async () => {
    const info = await libraryApi.mergeLearning(qid, sourceId)
    if (!active || !confirm(`确认题干含义相同并归并？涉及 ${info.note_count} 条笔记、${info.active_reviews} 个活动复习任务。一般笔记移到当前题目；收藏合并，自评保留当前题目设置。`)) return
    if (info.answer_note_count && !confirm(`${info.answer_note_count} 条答案关联笔记将因原题归并失效，正文会隐藏。可先取消归并并将笔记转为一般笔记。仍然继续？`)) return
    const body = { row_version: info.target_row_version, source_question_id: sourceId,
      source_row_version: info.source_row_version, reason: '人工对照来源后确认相同题干归并',
      learning_revision: info.learning_revision, allow_unavailable_answer_notes: info.answer_note_count > 0 }
    await libraryApi.merge(qid, body, keyFor(['merge', body])); retry = null; candidatePreview.value = null
    await load(); notice.value = '归并完成。各条来源仍独立保留，不代表已去重面试场次。'
  })
}
function nextSources(page: number) {
  void run(async () => {
    const result = await libraryApi.sources(qid, page)
    if (detail.value) { detail.value.sources = result.items; detail.value.sources_has_more = result.has_more; sourcePage.value = page }
  })
}
function nextHistory(page: number) {
  void run(async () => {
    const result = await libraryApi.history(qid, page)
    history.value = result.items; historyPage.value = page; moreHistory.value = result.has_more
  })
}
onMounted(() => { window.addEventListener('beforeunload', unload); void run(load) })
onBeforeUnmount(() => { active = false; window.removeEventListener('beforeunload', unload) })
</script>
<template>
  <div class="page reading-workspace" :class="{ 'assistant-open': assistant?.visible }" :style="{ '--assistant-space': (assistant?.panelWidth || 520)+48+'px' }">
    <RouterLink :to="{ path: '/explore', query: route.query }" class="back-link">← 返回筛选结果</RouterLink>
    <p v-if="error" role="alert" class="error-text">{{ error }}</p><p v-if="notice" role="status" class="notice">{{ notice }}</p>
    <button v-if="!detail" class="button secondary" :disabled="busy" @click="run(load)">{{ busy ? '读取中…' : '重新加载' }}</button>
    <template v-if="detail">
      <div class="page-title"><div><div class="eyebrow">QUESTION STUDY · v{{ detail.version_no }}</div><h1>题目学习</h1><div class="tag-row"><span class="tag green">{{ kinds[detail.question_kind] }}</span><span v-for="topic in detail.topic_labels" :key="topic" class="tag">{{ topic }}</span></div></div><div class="form-actions"><RouterLink :to="{ path: '/training/new', query: { question_id: qid } }" class="button primary">单题练习</RouterLink><button class="button secondary" @click="assistant?.openRecent()">最近讨论</button></div></div>
      <section class="question-reading-card"><div class="question-reading-heading"><span class="eyebrow">先独立思考</span><button class="question-ask" :disabled="busy || dirty"
        @click="assistant?.open({ anchor: { question_id: qid, question_version_id: detail.question_version_id, anchor_kind: 'question_whole' }, text: detail.title, intent: 'custom' })">✦ 问AI</button></div>
        <StudySelectableText :text="detail.title" :anchor="{ question_id: qid, question_version_id: detail.question_version_id, anchor_kind: 'question_title' }" @ask="assistant?.open($event)" />
        <p class="reading-hint">选中题干或参考答案中的词句，即可解释、举例或继续追问。</p>
      </section>
      <button v-if="conflict" class="button secondary" :disabled="busy" @click="reloadPreserving">保留草稿并读取最新状态</button>
      <form v-if="editing" class="detail-panel" @submit.prevent="saveEdit">
        <h2>修正题目 · 追加版本</h2><fieldset :disabled="busy">
          <label class="field"><span>题干</span><textarea v-model="editForm.title" required maxlength="2000" rows="4" /></label>
          <label class="field"><span>题型</span><select v-model="editForm.question_kind"><option v-for="(label, key) in kinds" :key="key" :value="key">{{ label }}</option></select></label>
          <label class="field"><span>知识点（逗号分隔，最多20个，每个60字）</span><input v-model="editForm.topics" maxlength="1220" placeholder="数据库，事务" /></label>
          <label class="field"><span>修改理由</span><input v-model="editForm.reason" required maxlength="500" /></label>
          <div class="form-actions"><button type="button" class="button secondary" @click="editing = false">取消</button><button class="button primary" :disabled="conflict">保存新版本</button></div>
        </fieldset>
      </form>
      <LiveAnswerPanel :question-id="qid" :question-version="detail.version_no" :question-version-id="detail.question_version_id" :assistant-open="assistant?.visible" @ask="assistant?.open($event)" />
      <QuestionLearningPanel :question-id="qid" :question-version-id="detail.question_version_id" />
      <details class="source-management" :open="dirty || managementOpen" @toggle="toggleManagement"><summary>来源与管理 <small>原始面经 · 分类 · 归并 · 历史</small></summary>
      <p v-if="managementBusy" role="status">正在加载来源与记录…</p>
      <p v-if="managementError" role="alert" class="error-text">{{ managementError }} <button class="button secondary" @click="loadManagement">重试</button></p>
      <button class="button secondary" :disabled="busy || dirty" @click="startEdit">修正标准题</button>
      <section><h2>有效来源与分类</h2><p class="muted text-small">公司、岗位初始来自审核标签；统一别名需人工选择同一分类。未知不等于正式或社招。</p>
        <article v-for="source in detail.sources" :key="source.occurrence_id" class="detail-panel">
          <div class="tag-row"><span class="tag">{{ origins[source.question_origin] }}</span><span class="tag">{{ source.is_demo ? '演示材料' : '非演示材料' }}</span></div>
          <h3>{{ source.source_title }}</h3><span class="tag" :class="{ orange: source.review_origin === 'automatic' }">{{ source.review_origin === 'automatic' ? 'AI 自动整理 · 未经人工核对' : '已人工核对' }}</span><p>原始提问：{{ source.raw_question }}</p><blockquote>{{ source.evidence }}</blockquote>
          <div v-if="source.images?.length || source.asset_id" class="source-images" aria-label="面经原图">
            <a v-for="img in source.images?.length ? source.images : [{ asset_id: source.asset_id!, ordinal: (source.page_no || 1)-1 }]"
              :key="img.asset_id" :href="imageUrl(img.asset_id, true)" target="_blank" rel="noopener">
              <img :src="imageUrl(img.asset_id)" :alt="`面经原图 · 第${img.ordinal+1}张`" loading="lazy" />
              <span>第{{ img.ordinal+1 }}张 · 点击查看原图{{ img.asset_id === source.asset_id ? ' · 本题证据' : '' }}</span>
            </a>
          </div>
          <p class="muted">原始公司：{{ source.company_raw || '未知' }} · 原始岗位：{{ source.role_raw || '未知' }}</p>
          <div class="tag-row"><span class="tag">{{ source.company || '公司未分类' }}</span><span class="tag">{{ source.role || '岗位未分类' }}</span><span class="tag">{{ employments[source.employment] }}</span><span class="tag">{{ recruitments[source.recruitment] }}</span></div>
          <details><summary>核对原文分类与证据</summary><pre>{{ JSON.stringify(source.raw_fields, null, 2) }}</pre></details>
          <div class="form-actions"><RouterLink :to="{ path: '/materials', query: { source: source.document_id } }" class="button secondary">查看原文</RouterLink><RouterLink :to="{ path: '/extractions', query: { job: source.extraction_job_id } }" class="button secondary">审核记录 / 撤回发布</RouterLink><button class="button secondary" :disabled="busy" @click="startClassification(source)">修正此来源分类</button></div>
        </article>
        <div class="form-actions"><button class="button secondary" :disabled="busy || dirty || sourcePage <= 1" @click="nextSources(sourcePage-1)">上一页来源</button><span>第 {{ sourcePage }} 页</span><button class="button secondary" :disabled="busy || dirty || !detail.sources_has_more" @click="nextSources(sourcePage+1)">下一页来源</button></div>
      </section>
      <section v-if="classifying" class="detail-panel">
        <h2>修正来源分类</h2><p>{{ classifying.source_title }} · 分类 v{{ classifying.classification_version || 0 }}</p>
        <form @submit.prevent="saveClassification"><fieldset :disabled="busy">
          <div class="two-columns"><label class="field"><span>规范公司</span><select v-model="classifyForm.company_id"><option value="">未知 / 清除</option><option v-for="t in terms.filter(t => t.kind === 'company')" :key="t.id" :value="t.id">{{ t.name }}</option></select></label>
          <label class="field"><span>规范岗位</span><select v-model="classifyForm.role_id"><option value="">未知 / 清除</option><option v-for="t in terms.filter(t => t.kind === 'role')" :key="t.id" :value="t.id">{{ t.name }}</option></select></label>
          <label class="field"><span>用工类型</span><select v-model="classifyForm.employment"><option v-for="(label, key) in employments" :key="key" :value="key">{{ label }}</option></select></label>
          <label class="field"><span>招聘类型</span><select v-model="classifyForm.recruitment"><option v-for="(label, key) in recruitments" :key="key" :value="key">{{ label }}</option></select></label></div>
          <label class="field"><span>修改理由（请说明原文依据）</span><input v-model="classifyForm.reason" maxlength="500" required /></label>
          <div class="form-actions"><button type="button" class="button secondary" @click="classifying = null">取消</button><button class="button primary" :disabled="conflict">保存分类修正</button></div>
        </fieldset></form>
        <details><summary>添加私人公司 / 岗位分类</summary><form class="add-term" @submit.prevent="createTerm"><select v-model="termKind" aria-label="分类类型"><option value="company">公司</option><option value="role">岗位</option></select><input v-model="termName" maxlength="500" required aria-label="新分类名称" placeholder="规范名称" /><button class="button secondary" :disabled="busy">添加并选中</button></form></details>
      </section>
      <section class="detail-panel"><h2>相同题干候选</h2><p class="muted">只列出当前个人空间内题干相同的有效题目；不自动做语义合并。</p>
        <p v-if="!candidates.length">没有相同题干候选。</p>
        <button v-for="candidate in candidates" :key="candidate.id" class="candidate-row" :disabled="busy || dirty" @click="preview(candidate)">{{ candidate.title }} · v{{ candidate.version_no }} · {{ candidate.id.slice(0,8) }} → 对照来源</button>
        <p v-if="moreCandidates" class="muted">仅显示前20个候选，归并后可重新查看余下候选。</p>
        <div v-if="candidatePreview"><h3>候选题来源预览</h3><p>候选题型：{{ kinds[candidatePreview.question_kind] }} · 知识点：{{ candidatePreview.topic_labels.join('、') || '未标记' }}</p><blockquote v-for="s in candidatePreview.sources" :key="s.occurrence_id">{{ s.source_title }}：{{ s.evidence }}</blockquote><p v-if="candidatePreview.sources_has_more" class="error-text">候选来源超过50条，请先进入该题查看全部来源；本页暂不允许归并。</p><button class="button primary" :disabled="busy || dirty || candidatePreview.sources_has_more" @click="merge">保留当前标准题，归并候选来源</button></div>
      </section>
      <section class="detail-panel"><h2>修改历史</h2><p v-if="!history.length" class="muted">暂无题库修正。初次发布记录见来源审核页面。</p>
        <details v-for="change in history" :key="change.id"><summary>{{ new Date(change.created_at).toLocaleString() }} · {{ changeNames[change.operation] }} · {{ change.reason }}</summary><h4>修改前</h4><pre>{{ JSON.stringify(change.before_snapshot, null, 2) }}</pre><h4>修改后</h4><pre>{{ JSON.stringify(change.after_snapshot, null, 2) }}</pre></details>
        <div class="form-actions"><button class="button secondary" :disabled="busy || historyPage <= 1" @click="nextHistory(historyPage-1)">上一页记录</button><button class="button secondary" :disabled="busy || !moreHistory" @click="nextHistory(historyPage+1)">下一页记录</button></div>
      </section>
      </details>
    </template>
    <StudyAssistantPanel ref="assistant" :question-id="qid" />
  </div>
</template>
<style scoped>
.source-images{display:flex;gap:14px;overflow-x:auto;padding:8px 0 16px}.source-images a{flex:0 0 auto;display:grid;gap:8px;font-size:12px;color:var(--primary)}.source-images img{display:block;max-width:min(520px,72vw);height:280px;object-fit:contain;object-position:left;border:1px solid var(--line);border-radius:8px;background:#f5f7f6}
.back-link { display: inline-block; margin-bottom: 24px; }.page-title h1 { overflow-wrap: anywhere; }.detail-panel { padding: 24px; background: white; border: 1px solid var(--line); border-radius: 12px; margin: 20px 0; }fieldset { border: 0; margin: 0; padding: 0; min-width: 0; }.field { margin: 16px 0; }.two-columns { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.reading-workspace{max-width:1200px;margin:auto}.question-reading-card{padding:28px 30px;background:#fff;border:1px solid #e0e8e3;border-radius:16px;margin-top:22px;font-size:20px;font-weight:600}.question-reading-heading{display:flex;align-items:center;justify-content:space-between;margin-bottom:18px}.question-ask{border:1px solid #d1e4d9;background:#f2f8f4;color:#087f70;padding:8px 13px;border-radius:8px;font-size:13px}.reading-hint{font-size:12px;color:#6c8075;font-weight:400;margin-top:20px}.source-management{margin-top:28px;border-top:1px solid #e0e8e3;padding-top:12px}.source-management>summary{font-size:15px;font-weight:600}.source-management small{font-size:12px;color:#698075;margin-left:10px;font-weight:400}
@media(min-width:1400px){.reading-workspace.assistant-open{margin-right:var(--assistant-space,568px);max-width:900px}}
@media(max-width:650px){.question-reading-card{padding:20px;font-size:18px}}
blockquote { border-left: 3px solid var(--primary); background: var(--soft); padding: 18px; margin: 16px 0; white-space: pre-wrap; overflow-wrap: anywhere; }pre { white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; font-size: 13px; line-height: 1.8; }summary { cursor: pointer; padding: 12px 0; }.notice { color: var(--primary); }.add-term { display: flex; gap: 12px; flex-wrap: wrap; }.candidate-row { display: block; width: 100%; border: 1px solid var(--line); background: var(--soft); padding: 14px; text-align: left; border-radius: 8px; margin: 8px 0; }
@media(max-width:650px) { .two-columns { grid-template-columns: 1fr; }.detail-panel { padding: 16px; } }
</style>
