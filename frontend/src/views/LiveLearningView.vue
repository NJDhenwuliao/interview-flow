<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { learningApi, masteryLabels, gradeLabels, eventLabels, type LearningOverview, type ReviewTask, type LearningNote, type LearningEvent, type SelfAssessment } from '@/services/learningApi'
import { emptyFilters, libraryApi, libraryQuery, type LibraryQuestion, type Term, kinds, employments, recruitments } from '@/services/libraryApi'
import { useLearningCommand, useLearningUpdates, learningChanged, learningDate } from '@/composables/useLearning'
import ReviewScheduleDialog from '@/components/ReviewScheduleDialog.vue'
import LearningNoteEditor from '@/components/LearningNoteEditor.vue'
const router=useRouter()
const tab=ref('reviews'), view=ref('due'), page=ref(1), filters=reactive(emptyFilters()), applied=ref(emptyFilters())
const overview=ref<LearningOverview>(), tasks=ref<ReviewTask[]>([]), favorites=ref<(LibraryQuestion & { self_assessment: SelfAssessment })[]>([])
const notes=ref<LearningNote[]>([]), events=ref<LearningEvent[]>([]), terms=ref<Term[]>([])
const unavailable=ref<{ kind:'note'|'review'|'state';id:string;row_version:number;reason:string }[]>([])
const more=ref(false), loading=ref(false), loadError=ref(''), selected=ref<string[]>([])
const scheduling=ref<{ task:ReviewTask;action:'reschedule'|'resume'|'rebase' }>(), editing=ref<LearningNote>()
const choosing=ref<ReviewTask>(), choices=ref<{id:string;version_no:number;created_at:string}[]>([]), answer=ref('')
const { busy,error,errorCode,run }=useLearningCommand()
let active=true, generation=0, controller:AbortController|undefined
const cursors=ref<(number|undefined)[]>([undefined])
const columns=computed(()=>tab.value==='favorites'?favorites.value:tasks.value)
async function load() {
  const g=++generation; controller?.abort(); controller=new AbortController(); const signal=controller.signal
  loading.value=true;loadError.value=''
  try {
    const [o,list,b]=await Promise.all([
      learningApi.overview(applied.value,signal),
      tab.value==='reviews'?learningApi.reviews(applied.value,view.value,page.value,signal):
        tab.value==='favorites'?learningApi.questions(applied.value,page.value,signal):
          tab.value==='notes'?learningApi.notes(applied.value,page.value,undefined,signal):
            learningApi.events(cursors.value[page.value-1],signal),
      tab.value==='reviews' && view.value==='blocked'?learningApi.unavailable(signal):Promise.resolve(null),
    ])
    if (!active || g!==generation) return
    overview.value=o; more.value=list.has_more; unavailable.value=b?.items || []
    if (tab.value==='reviews') tasks.value=list.items as ReviewTask[]
    else if (tab.value==='favorites') favorites.value=list.items as typeof favorites.value
    else if (tab.value==='notes') notes.value=list.items as LearningNote[]
    else { events.value=list.items as LearningEvent[]; cursors.value[page.value]=list.next_cursor || undefined }
  } catch (e) { if (active && g===generation && !signal.aborted) { loadError.value=e instanceof Error?e.message:'学习记录读取失败'; tasks.value=[];favorites.value=[];notes.value=[];events.value=[];overview.value=undefined } }
  finally { if (active && g===generation) loading.value=false }
}
watch([tab,view],()=>{ page.value=1;selected.value=[];cursors.value=[undefined];void load() },{immediate:true})
void libraryApi.terms().then(t=>{ if(active)terms.value=t }).catch(()=>{})
useLearningUpdates(()=>{ if(!busy.value)void load() })
onBeforeUnmount(()=>{active=false;generation++;controller?.abort()})
function closeEditor() {
  if(editing.value&&!confirm('切换列表会丢弃当前未保存的笔记，继续？'))return false
  editing.value=undefined
  return true
}
function filter() { if(!closeEditor())return;selected.value=[];applied.value={...filters};page.value=1;selected.value=[];void load() }
function chooseTab(value:string) {
  if(value===tab.value||!closeEditor())return
  tab.value=value
}
function changePage(delta:number) {
  if(!closeEditor())return
  page.value+=delta
  void load()
}
function select(id:string) { if(selected.value.includes(id))selected.value=selected.value.filter(q=>q!==id); else if(selected.value.length<200)selected.value.push(id) }
async function action(t:ReviewTask,kind:string) {
  if(kind==='cancel' && !confirm('取消当前复习任务？学习历史会保留。'))return
  const body={row_version:t.row_version,...(kind==='configure'?{auto_continue:!t.auto_continue}:{})}
  const r=await run([t.id,kind,body],key=>learningApi.write(`/reviews/${t.id}/${kind}`,body,key))
  if(r){learningChanged(r.learning_revision);await load()}
}
async function start(t:ReviewTask,aid?:string) {
  const body={row_version:t.row_version,...(aid?{answer_version_id:aid}:{})}
  const r=await run([t.id,'start',body],key=>learningApi.write(`/reviews/${t.id}/start`,body,key))
  if(r?.attempt)await router.push('/learning/reviews/'+r.attempt.id)
  else if(errorCode.value==='ANSWER_SELECTION_REQUIRED') {
    try { const list=await learningApi.answers(t.question_id);if(active){choices.value=list.items;choosing.value=t;answer.value=''} }
    catch(e){error.value=String(e)}
  }
}
async function remove(x:typeof unavailable.value[number]) {
  if(!confirm('清除此失效关联？笔记正文删除后无法恢复，学习历史保留。'))return
  const r=await run(['remove',x],key=>learningApi.write(`/unavailable/${x.kind}/${x.id}/remove`,{row_version:x.row_version},key))
  if(r)await load()
}
function itemQuestionId(item: typeof columns.value[number]) { return 'question_id' in item ? item.question_id : item.id }
function selectPage() { selected.value = [...new Set([...selected.value,...columns.value.map(itemQuestionId)])].slice(0,200) }
async function selectAll() {
  if (loading.value) return
  const g=generation, selectedTab=tab.value, selectedView=view.value
  loading.value = true
  try { const result = await learningApi.selection(applied.value,selectedTab,selectedView); if(active&&g===generation){selected.value=result.ids; if(result.has_more)error.value='已选择前200道题，可收窄筛选后再选择'} }
  catch(e) { if(active&&g===generation)error.value=e instanceof Error?e.message:'选择失败' }
  finally { if(active&&g===generation)loading.value=false }
}
function practice() { void router.push({path:'/training/new',query:{question_ids:selected.value.join(','),...libraryQuery(applied.value)}}) }
</script>
<template><div class="page learning-center">
  <div class="page-title"><div><div class="eyebrow">RECALL · REFLECT · RETURN</div><h1>学习中心</h1><p>把一次练习，变成持续积累。自评与回忆记录由你主动确认。</p></div><div class="specialty-links"><RouterLink to="/learning/practice" class="button secondary">专项补练</RouterLink><RouterLink to="/explore" class="button secondary">去题库学习</RouterLink></div></div>
  <div v-if="overview" class="learning-stats"><article><span>立即可复习</span><strong>{{overview.due}}</strong><small>其中逾期 {{overview.overdue}} 道</small></article><article><span>今天稍后</span><strong>{{overview.later_today}}</strong><small>{{overview.timezone}}</small></article><article><span>今日完成</span><strong>{{overview.completed_today}}</strong><small>覆盖 {{overview.completed_questions_today}} 道题</small></article><article><span>我的收藏</span><strong>{{overview.favorites}}</strong><small>当前筛选范围</small></article></div>
  <nav class="learning-tabs" aria-label="学习分类"><button v-for="(label,key) in {reviews:'复习计划',favorites:'我的收藏',notes:'学习笔记',events:'学习记录'}" :key="key" :class="{selected:tab===key}" @click="chooseTab(key)">{{label}}</button></nav>
  <form v-if="tab!=='events'" class="learning-filters" @submit.prevent="filter"><input v-model="filters.search" aria-label="搜索题目" placeholder="搜索题目 / 笔记关联题名" maxlength="120" /><select v-model="filters.company_id" aria-label="公司"><option value="">全部公司</option><option v-for="t in terms.filter(t=>t.kind==='company')" :key="t.id" :value="t.id">{{t.name}}</option></select><select v-model="filters.role_id" aria-label="岗位"><option value="">全部岗位</option><option v-for="t in terms.filter(t=>t.kind==='role')" :key="t.id" :value="t.id">{{t.name}}</option></select><select v-model="filters.kind" aria-label="题型"><option value="">全部题型</option><option v-for="(v,k) in kinds" :key="k" :value="k">{{v}}</option></select><input v-model="filters.topic" aria-label="知识点" placeholder="完整知识点标签" maxlength="60" /><select v-model="filters.employment" aria-label="用工"><option value="">全部用工</option><option v-for="(v,k) in employments" :key="k" :value="k">{{v}}</option></select><select v-model="filters.recruitment" aria-label="招聘"><option value="">全部招聘</option><option v-for="(v,k) in recruitments" :key="k" :value="k">{{v}}</option></select><button class="button secondary">应用筛选</button></form>
  <div v-if="tab==='reviews'" class="learning-tabs secondary-tabs"><button v-for="(label,key) in {due:'立即可复习',today:'今天稍后',future:'未来',paused:'已暂停',blocked:'需要处理'}" :key="key" :class="{selected:view===key}" @click="view=key">{{label}}</button></div>
  <div v-if="tab==='reviews'||tab==='favorites'" class="selection-bar"><span>已选 {{selected.length}} 道</span><button class="button secondary" :disabled="loading" @click="selectPage">全选本页</button><button class="button secondary" :disabled="loading" @click="selectAll">全选筛选结果</button><button class="button secondary" :disabled="!selected.length" @click="selected=[]">清空选择</button><button class="button primary" :disabled="!selected.length || loading" @click="practice">用所选题创建训练</button></div>
  <p v-if="loadError||error" class="error-text" role="alert">{{loadError||error}} <button class="button secondary" @click="load">刷新</button></p><p v-if="loading" role="status">正在读取学习记录…</p>
  <template v-else>
    <article v-for="item in (tab==='reviews'||tab==='favorites'?columns:[])" :key="item.id" class="learning-card">
      <div class="card-heading"><input type="checkbox" :checked="selected.includes('question_id' in item?item.question_id:item.id)" :disabled="selected.length>=200&&!selected.includes('question_id' in item?item.question_id:item.id)" :aria-label="'选择 '+item.title" @change="select('question_id' in item?item.question_id:item.id)" /><RouterLink :to="'/explore/questions/'+('question_id' in item?item.question_id:item.id)"><h2>{{item.title}}</h2></RouterLink></div>
      <div v-if="'due_at' in item" class="task-meta"><span>{{learningDate(item.due_at)}}</span><span>{{item.status==='paused'?'已暂停':'待复习'}}</span><span>{{item.auto_continue?'完成后继续排期':'本轮结束后停止'}}</span><span>{{item.origin==='manual'?'手动加入':item.origin==='spaced_review'?'规则排期':'训练复盘'}}</span></div>
      <p v-if="'due_at' in item" class="muted">{{masteryLabels[item.self_assessment||'unstudied']}} <template v-if="item.last_recall_grade">· 上次：{{gradeLabels[item.last_recall_grade]}}</template></p>
      <div v-if="'due_at' in item" class="card-actions"><template v-if="item.needs_reconfirmation"><span class="notice">题目已改版，需确认后开始</span><button class="button primary" @click="scheduling={task:item,action:'rebase'}">按新版重新安排</button></template><button v-else-if="item.status==='pending'" class="button primary" :disabled="busy" @click="start(item)">开始复习</button><button v-if="item.status==='paused'" class="button secondary" @click="scheduling={task:item,action:'resume'}">恢复</button><button v-else class="button secondary" :disabled="busy" @click="action(item,'pause')">暂停</button><button class="button secondary" @click="scheduling={task:item,action:'reschedule'}">改期</button><button class="button secondary" :disabled="busy" @click="action(item,'configure')">{{item.auto_continue?'关闭续排':'开启续排'}}</button><button class="button secondary" :disabled="busy" @click="action(item,'cancel')">移除</button></div>
      <p v-else class="muted">{{masteryLabels[item.self_assessment]}}</p>
    </article>
    <template v-if="tab==='notes'"><article v-for="n in notes" :key="n.id" class="learning-card"><RouterLink :to="'/explore/questions/'+n.question_id"><h2>{{n.title}}</h2></RouterLink><pre>{{n.body}}</pre><small v-if="n.stale" class="muted">笔记基于旧版本</small><LearningNoteEditor v-if="editing?.id===n.id" :note="editing" :question-id="n.question_id" :question-version-id="n.question_version_id||''" @cancel="editing=undefined" @saved="editing=undefined;load()" /><button v-else class="button secondary" @click="editing=n">编辑笔记</button></article></template>
    <template v-if="tab==='events'"><article v-for="e in events" :key="e.id" class="learning-card event-card"><span class="tag">{{eventLabels[e.event_kind]||e.event_kind}}</span><RouterLink :to="'/explore/questions/'+e.question_id">{{e.title}}</RouterLink><p class="muted">{{learningDate(e.received_at)}} <template v-if="e.recall_grade">· {{gradeLabels[e.recall_grade]}} · {{e.used_hint===null?'提示使用不确定':e.used_hint?'使用提示':'自报未用提示'}} <template v-if="e.details.reference_shown">· 曾展示参考</template></template></p></article></template>
    <article v-for="x in unavailable" :key="x.id" class="learning-card"><h2>关联已失效 · {{x.kind==='note'?'笔记':x.kind==='review'?'复习任务':'学习状态'}}</h2><p class="muted">{{x.reason}}；正文已隐藏。</p><button class="button secondary" :disabled="busy" @click="remove(x)">清除关联</button></article>
    <div v-if="!(tab==='reviews'?tasks.length+unavailable.length:tab==='favorites'?favorites.length:tab==='notes'?notes.length:events.length)" class="empty-state"><h2>这里还没有记录</h2><p>从题库收藏题目、写笔记或加入复习。筛选后为空时，可调整条件。</p><RouterLink to="/explore" class="button secondary">浏览题库</RouterLink></div>
    <div class="pagination"><button class="button secondary" :disabled="page===1||loading" @click="changePage(-1)">上一页</button><span>第 {{page}} 页</span><button class="button secondary" :disabled="!more||loading" @click="changePage(1)">下一页</button></div>
  </template>
  <ReviewScheduleDialog v-if="scheduling" :task="scheduling.task" :question-id="scheduling.task.question_id" :question-version-id="scheduling.task.current_question_version_id" :action="scheduling.action" @close="scheduling=undefined" @saved="scheduling=undefined;load()" />
  <section v-if="choosing" class="learning-card"><h2>选择本次参考答案</h2><p>有多个采用版本，请明确选择。这里不会生成新答案。</p><select v-model="answer" aria-label="参考答案"><option value="">请选择</option><option v-for="a in choices" :key="a.id" :value="a.id">版本 {{a.version_no}} · {{learningDate(a.created_at)}}</option></select><div class="card-actions"><button class="button primary" :disabled="!answer||busy" @click="start(choosing,answer)">确认并开始</button><button class="button secondary" @click="choosing=undefined">取消</button></div></section>
</div></template>
<style scoped>
.specialty-links{display:flex;flex-wrap:wrap;gap:8px}
.learning-stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:16px;margin:28px 0}.learning-stats article{background:#f0f7f2;border:1px solid #deebe1;border-radius:14px;padding:22px}.learning-stats span,.learning-stats small{display:block;color:var(--muted);font-size:13px}.learning-stats strong{display:block;font-size:34px;color:#347c55;margin:10px 0}.learning-tabs{display:flex;gap:8px;flex-wrap:wrap;margin:22px 0}.learning-tabs button{border:0;border-radius:8px;background:transparent;padding:10px 16px;color:var(--muted);cursor:pointer}.learning-tabs .selected{background:#e8f3eb;color:#286d47;font-weight:600}.learning-filters{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:22px 0}.learning-card{background:white;border:1px solid var(--line);border-radius:14px;padding:24px;margin:16px 0}.learning-card h2{font-size:18px;line-height:1.7;margin:0;overflow-wrap:anywhere}.card-heading{display:flex;align-items:start;gap:14px}.card-heading input{margin-top:8px}.card-actions,.task-meta,.selection-bar{display:flex;gap:12px;align-items:center;flex-wrap:wrap}.task-meta{color:var(--muted);font-size:12px;margin:14px 0}.selection-bar{justify-content:space-between;font-size:13px}.learning-card pre{font:inherit;white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.8}.card-actions{margin-top:18px}.event-card .tag{margin-right:12px}.pagination{display:flex;align-items:center;justify-content:center;gap:16px;margin:28px 0}.muted{line-height:1.8;font-size:13px}.page-title{flex-wrap:wrap}@media(max-width:750px){.learning-stats,.learning-filters{grid-template-columns:repeat(2,minmax(0,1fr))}.learning-card{padding:18px}}@media(max-width:400px){.learning-filters{grid-template-columns:1fr}}
</style>
