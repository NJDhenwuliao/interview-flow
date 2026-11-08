<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { liveApi, type SourcePage } from '@/services/liveApi'
import { useAuthStore } from '@/stores/auth'
import { learningApi, eventLabels, type LearningOverview, type LearningEvent } from '@/services/learningApi'
import { learningDate } from '@/composables/useLearning'
import { emptyFilters } from '@/services/libraryApi'
import { interviewApi, type InterviewSession } from '@/services/interviewApi'
import { memoryQuery } from '@/services/memoryQuery'
const auth = useAuthStore()
const data = ref<SourcePage | null>(null)
const error = ref('')
const learning = ref<LearningOverview>(), recent = ref<InterviewSession[]>([])
const study = ref<LearningEvent[]>([])
let active = true
onBeforeUnmount(() => { active=false })
async function load(force=false) {
  error.value = ''
  const results=await Promise.allSettled([
    memoryQuery('workspace:sources',()=>liveApi.sources(1,''),force).then(d=>{if(active)data.value=d}),
    memoryQuery('workspace:learning',()=>learningApi.overview(emptyFilters()),force).then(l=>{if(active)learning.value=l}),
    memoryQuery('workspace:training',()=>interviewApi.list(),force).then(i=>{if(active)recent.value=i.items.filter(s=>!['completed','cancelled'].includes(s.status)).slice(0,3)}),
    memoryQuery('workspace:events',()=>learningApi.events(),force).then(e=>{if(active)study.value=e.items.slice(0,5)}),
  ])
  if(active){const failure=results.find(r=>r.status==='rejected');if(failure?.status==='rejected')error.value=failure.reason instanceof Error?failure.reason.message:'部分内容读取失败'}
}
onMounted(()=>load())
</script>
<template><div class="page dashboard-page">
  <div class="page-title"><div><div class="eyebrow">YOUR WORKSPACE</div><h1>{{ auth.user?.display_name }}，欢迎回来</h1><p>先留住真实的面试经历，再逐步整理成可复用的知识。</p></div><span class="tag green">个人空间 · 仅自己可见</span></div>
  <section class="continue-section"><div><span class="eyebrow">START WITH A REAL EXPERIENCE</span><h2>从原文，到有据可查的问题</h2><p>保存文本原文 → 人工审核题目 → 添加技术参考资料 → 预览证据并生成参考答案。抽取、Embedding 与答案生成分别确认外发和费用。</p></div><RouterLink class="button primary" to="/materials?import=1">录入面经</RouterLink></section>
  <section v-if="learning" class="continue-section"><div><span class="eyebrow">YOUR NEXT PRACTICE</span><h2>{{learning.due}} 道题现在可复习</h2><p>今天稍后 {{learning.later_today}} 道 · 今日完成 {{learning.completed_today}} 次，覆盖 {{learning.completed_questions_today}} 道题。</p></div><RouterLink class="button primary" to="/learning">进入学习中心</RouterLink></section>
  <RouterLink v-for="s in recent" :key="s.id" class="reference-link" :to="'/training/'+s.id">继续训练 · {{s.settings.target.role}}</RouterLink>
  <template v-if="study.length"><div class="section-title"><h2>最近学习</h2><RouterLink to="/learning">全部学习记录</RouterLink></div><RouterLink v-for="e in study" :key="e.id" class="reference-link" :to="'/explore/questions/'+e.question_id">{{eventLabels[e.event_kind]||e.event_kind}} · {{e.title}}<small>{{learningDate(e.received_at)}}</small></RouterLink></template>
  <p v-if="error" class="error-text" role="alert">{{ error }} <button class="button secondary" @click="load(true)">重新加载</button></p>
  <p v-else-if="!data" role="status">正在加载资料…</p>
  <template v-else><div class="stats-band"><div><span>已保存资料</span><strong>{{ data.total }}<small>份</small></strong></div><div><span>存储方式</span><strong style="font-size:22px">个人资料库</strong></div></div>
    <div class="section-title"><h2>最近录入</h2><RouterLink to="/materials">查看全部</RouterLink></div>
    <div v-if="!data.items.length" class="empty-state"><h2>还没有面经资料</h2><p>添加第一篇获准使用的材料，开始积累。</p></div>
    <RouterLink v-for="source in data.items.slice(0,5)" :key="source.id" class="reference-link" :to="`/materials?source=${source.id}`">{{ source.title }}<small>版本 {{ source.version_no }}</small></RouterLink>
  </template>
</div></template>
