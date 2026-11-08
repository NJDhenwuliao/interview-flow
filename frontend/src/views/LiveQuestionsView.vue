<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { Star, Clock3, ArrowUpRight } from 'lucide-vue-next'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { emptyFilters, employments, filterKeys, kinds, libraryApi, libraryQuery, origins, parseLibraryQuery, recruitments, type LibraryQuestion, type Term } from '@/services/libraryApi'
import { learningApi } from '@/services/learningApi'
import { learningChanged, useLearningCommand } from '@/composables/useLearning'
import ReviewScheduleDialog from '@/components/ReviewScheduleDialog.vue'
import BatchAnswerDialog from '@/components/BatchAnswerDialog.vue'
const route = useRoute()
const router = useRouter()
const filters = reactive(emptyFilters())
const questions = ref<LibraryQuestion[]>([])
const terms = ref<Term[]>([])
const page = ref(1)
const total = ref(0)
const more = ref(false)
const busy = ref(false)
const error = ref('')
const scheduling = ref<LibraryQuestion>()
const selectedIds = ref<string[]>([]), batchOpen = ref(false)
const selectedQuestions = computed(()=>questions.value.filter(q=>selectedIds.value.includes(q.id)))
function toggleAll() { selectedIds.value = selectedIds.value.length===questions.value.length?[]:questions.value.map(q=>q.id) }
const { busy: learningBusy, error: learningError, uncertain, run } = useLearningCommand()
const favoritePending = new Map<string, { row_version:number;question_version_id:string;is_favorite:boolean }>()
const favoriteLoading = ref('')
async function favorite(q: LibraryQuestion) {
  if(learningBusy.value || favoriteLoading.value)return
  favoriteLoading.value=q.id
  try {
  let body=favoritePending.get(q.id)
  if(!body){
    const s = await learningApi.state(q.id).catch(e => { learningError.value=String(e);return null })
    if (!s || !active) return
    body={row_version:s.row_version,question_version_id:s.question_version_id,is_favorite:!s.is_favorite}
    favoritePending.set(q.id,body)
  }
  const r=await run([q.id,body],key=>learningApi.write(`/questions/${q.id}/state`,body,key,'PUT'))
  if(r){q.is_favorite=r.state.is_favorite;favoritePending.delete(q.id);learningChanged(r.learning_revision);learningError.value=r.state.is_favorite?'已收藏，可在学习中心查看':'已取消收藏'}
  else if(!uncertain.value)favoritePending.delete(q.id)
  } finally { favoriteLoading.value='' }
}
let active = true
let controller: AbortController | undefined
let termsLoaded = false
async function loadTerms() {
  if (termsLoaded) return
  try {
    const vocabulary = await libraryApi.terms()
    if (active) { terms.value = vocabulary; termsLoaded = true }
  } catch { /* A vocabulary failure must not hide otherwise available questions. */ }
}
async function load(force = false) {
  controller?.abort()
  const requestController = new AbortController()
  controller = requestController
  const parsed = parseLibraryQuery(route.query)
  Object.assign(filters, parsed.filters); page.value = parsed.page
  selectedIds.value=[]
  busy.value = true; error.value = ''; questions.value = []
  try {
    void loadTerms()
    const result = await libraryApi.list(parsed.filters, parsed.page, requestController.signal, force)
    if (!active || requestController.signal.aborted) return
    questions.value = result.items; total.value = result.total; more.value = result.has_more
  } catch (e) {
    if (active && !requestController.signal.aborted) error.value = e instanceof Error ? e.message : '题库暂时不可用'
  } finally { if (active && !requestController.signal.aborted) busy.value = false }
}
function navigate(next = 1, paging = false) {
  const values = paging ? parseLibraryQuery(route.query).filters : filters
  const query = libraryQuery(values, next)
  if (JSON.stringify(query) === JSON.stringify(route.query)) void load(true)
  else void router.push({ query })
}
function reset() { Object.assign(filters, emptyFilters()); navigate() }
watch(() => route.fullPath, () => { if (route.path === '/explore') void load() }, { immediate: true })
onBeforeUnmount(() => { active = false; controller?.abort() })
</script>
<template>
  <div class="page">
    <BatchAnswerDialog v-if="batchOpen" :questions="selectedQuestions" @close="batchOpen=false" />
    <p v-if="learningError" role="status">{{learningError}}</p>
    <ReviewScheduleDialog v-if="scheduling" :question-id="scheduling.id" :question-version-id="scheduling.question_version_id || ''" @close="scheduling=undefined" @saved="scheduling=undefined" />
    <div class="page-title"><div><div class="eyebrow">YOUR TARGETED QUESTION LIBRARY</div><h1>目标化题库</h1><p>按求职目标筛选，保留每一条真实来源。</p></div><div class="form-actions"><RouterLink :to="{ path: '/training/new', query: route.query }" class="button secondary">按当前范围练习</RouterLink><RouterLink to="/extractions" class="button primary">整理面经</RouterLink></div></div>
    <form class="filter-panel" @submit.prevent="navigate()">
      <label class="field"><span>问题关键词</span><input v-model="filters.search" maxlength="120" placeholder="例如：事务隔离" /></label>
      <label class="field"><span>公司</span><select v-model="filters.company_id"><option value="">全部公司</option><option v-for="t in terms.filter(t => t.kind === 'company')" :key="t.id" :value="t.id">{{ t.name }}</option></select></label>
      <label class="field"><span>岗位</span><select v-model="filters.role_id"><option value="">全部岗位</option><option v-for="t in terms.filter(t => t.kind === 'role')" :key="t.id" :value="t.id">{{ t.name }}</option></select></label>
      <label class="field"><span>用工类型</span><select v-model="filters.employment"><option value="">全部</option><option v-for="(label, key) in employments" :key="key" :value="key">{{ label }}</option></select></label>
      <label class="field"><span>招聘类型</span><select v-model="filters.recruitment"><option value="">全部</option><option v-for="(label, key) in recruitments" :key="key" :value="key">{{ label }}</option></select></label>
      <label class="field"><span>题型</span><select v-model="filters.kind"><option value="">全部题型</option><option v-for="(label, key) in kinds" :key="key" :value="key">{{ label }}</option></select></label>
      <label class="field"><span>知识点（完整标签）</span><input v-model="filters.topic" maxlength="60" placeholder="例如：数据库" /></label>
      <label class="field"><span>提问来源</span><select v-model="filters.origin"><option value="">全部来源类型</option><option v-for="(label, key) in origins" :key="key" :value="key">{{ label }}</option></select></label>
      <label class="field"><span>样本类型</span><select v-model="filters.demo"><option value="">全部</option><option value="false">非演示材料</option><option value="true">演示材料</option></select></label>
      <div class="filter-actions"><button type="button" class="button secondary" @click="reset">重置</button><button class="button primary" :disabled="busy">应用筛选</button></div>
    </form>
    <p class="muted text-small">筛选条件须由同一条来源满足。来源记录数不是独立面试次数；非演示标记也不代表真实性认证。详情中可查看参考答案并开始单题练习。</p>
    <p v-if="error" role="alert" class="error-text">{{ error }} <button class="button secondary" @click="load(true)">重试</button></p>
    <p v-if="busy" role="status">正在查询…</p>
    <template v-else-if="!error">
      <div class="section-title"><h2>{{ total }} 道匹配标准题</h2><div class="form-actions"><span class="muted">{{ filterKeys.filter(k => parseLibraryQuery(route.query).filters[k]).length }} 项筛选已应用</span><button class="button secondary" @click="load(true)">刷新</button></div></div>
      <div v-if="questions.length" class="batch-toolbar"><label><input type="checkbox" :checked="selectedIds.length===questions.length" @change="toggleAll" />全选本页</label><span>已选 {{selectedIds.length}} 道</span><button class="button secondary" :disabled="!selectedIds.length" @click="batchOpen=true">批量生成答案</button></div>
      <article v-for="q in questions" :key="q.id" class="question-card">
        <div class="tag-row"><span class="tag green">{{ kinds[q.question_kind] }}</span><span v-for="topic in q.topic_labels" :key="topic" class="tag">{{ topic }}</span></div>
        <h2 class="selectable-title"><input v-model="selectedIds" type="checkbox" :value="q.id" :aria-label="'选择 '+q.title" /><RouterLink :to="{ path: `/explore/questions/${q.id}`, query: route.query }">{{ q.title }}</RouterLink></h2>
        <p v-if="q.source_titles?.length" class="source-titles">来源面经：<template v-for="(source,index) in q.source_titles" :key="source.id"><span v-if="index"> · </span><RouterLink :to="{path:'/extractions',query:{source:source.id}}">{{source.title}}</RouterLink></template><span v-if="(q.source_count||0)>q.source_titles.length"> 等 {{q.source_count}} 条来源</span></p>
      <div class="question-footer"><span class="muted">{{ q.matched_source_count }} / {{ q.source_count }} 条来源 · v{{ q.version_no }}</span><div class="question-actions"><button class="card-action" :class="{ favorited:q.is_favorite }" :disabled="learningBusy || !!favoriteLoading" :aria-pressed="!!q.is_favorite" :aria-label="q.is_favorite?'取消收藏':'收藏'" @click="favorite(q)"><Star :size="16" :fill="q.is_favorite?'currentColor':'none'" />{{ favoriteLoading===q.id?'保存中…':q.is_favorite?'已收藏':'收藏' }}</button><button class="card-action" @click="scheduling=q"><Clock3 :size="16" />加入复习</button><RouterLink class="button primary" :to="{ path: `/explore/questions/${q.id}`, query: route.query }">查看详情与证据<ArrowUpRight :size="15" /></RouterLink></div></div>
      </article>
      <div v-if="!questions.length" class="empty-state"><h2>暂无匹配问题</h2><p>可以放宽筛选，或整理新面经后确认入库。</p></div>
      <div class="pagination"><span>第 {{ page }} 页 · 共 {{ total }} 道</span><div><button class="button secondary" :disabled="page <= 1" @click="navigate(page-1, true)">上一页</button><button class="button secondary" :disabled="!more" @click="navigate(page+1, true)">下一页</button></div></div>
    </template>
  </div>
</template>
<style scoped>
.batch-toolbar{display:flex;gap:14px;align-items:center;margin:14px 0;font-size:13px}.batch-toolbar label{display:flex;align-items:center;gap:7px}.selectable-title{display:flex;gap:10px;align-items:baseline}.source-titles{font-size:12px;color:#74867c;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin:7px 0 12px}.source-titles a{color:#648475;text-decoration:underline;text-underline-offset:3px}

.filter-panel { display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 18px; background: white; padding: 24px; border: 1px solid var(--line); border-radius: 12px; margin-bottom: 18px; }.filter-actions { grid-column: 1/-1; display: flex; justify-content: flex-end; gap: 12px; }
.question-card { background:white;border:1px solid #e3eae6;border-radius:12px;margin:10px 0;padding:16px 20px;transition:border-color .15s }.question-card:hover{border-color:#9dbdb1}.question-card h2 { font-size:16px;font-weight:600;line-height:1.6;overflow-wrap:anywhere;margin:8px 0 12px }.question-card h2 a { color:inherit }.question-card .tag{font-size:11px;padding:3px 8px}.question-footer{display:flex;gap:12px;justify-content:space-between;align-items:center;font-size:12px}.question-actions{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.card-action{display:inline-flex;gap:5px;align-items:center;border:0;background:transparent;padding:7px;color:#60776a;font-size:12px;cursor:pointer}.card-action.favorited{color:#a66c17}.question-actions .button{padding:8px 12px;font-size:12px;display:inline-flex;align-items:center;gap:5px}
@media(max-width:800px) { .filter-panel { grid-template-columns: repeat(2,minmax(0,1fr)); }.question-footer { align-items: start; flex-direction: column; } }
@media(max-width:500px) { .filter-panel { grid-template-columns: 1fr; } }
</style>
